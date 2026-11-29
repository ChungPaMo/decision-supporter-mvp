"""Freeze the transfer policy on prior failures, then score independent source families."""
import argparse
import csv
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from threadpoolctl import threadpool_limits

from evaluate_mapping_generalization import historical, legacy_judgement, model_input
from evaluate_mapping_hold_recall import ROOT
from evaluate_mapping_research import write
from mapping_generalization_data import DIRECT, NON, OUT as PARENT, TRANSFORM, UNKNOWN, freeze
from mapping_hold_followup_rank import evidence, variants
from mapping_research_data import csv_bytes, norm, sha
from mapping_transfer_data import OUT, build_packs
from mapping_transfer_rank import METHODS, SemanticTransfer, comparison, inspected, training_corpora

FINAL_GROUPS = ('public_observed','public_derived','company_synthetic')
KIND_ORDER = ('HIGH_CONFIDENCE','REVIEW_REQUIRED','TRANSFORM_REQUIRED','NO_MATCH','UNRESOLVED')


def read_panel(directory,name):
    rec = json.loads((directory/(name+'-panel.json')).read_bytes())
    if sha(rec['data'])!=rec['sha256']:
        raise ValueError(f'Frozen dataset changed: {name}')
    return rec['data']


def entered(audit):
    return sum(row['gold'] is not None for row in audit)


def audit_old(engine, groups):
    rows = []
    for group, docs in groups.items():
        precedent = engine.baseline.score(docs)
        for doc, orders, _ in precedent:
            source = model_input(doc)
            b = None
            if not doc.get('parse_blocked'):
                b = engine.material([doc])[0]
                frame = b.frame
                score = engine.baseline.predict(frame)
                ev = evidence(source,frame)
                _, matrices = variants(frame,ev,score,None,engine.baseline.models,[None]*len(doc['columns']))
                m = matrices[engine.baseline.policy['method']]
            for i,col in enumerate(doc['columns']):
                gold = col['expected']
                before = orders.get(engine.baseline.policy['method'],[[]]*len(doc['columns']))[i]
                if gold and before[:1]==[gold] or not gold and not before:
                    continue
                row = {'dataset':group,'document':doc['id'],'source_file':doc.get('source_file'),
                       'source_sha256':doc.get('source_sha256') or sha256(csv_bytes(doc)).hexdigest(),
                       'sheet':(doc.get('selection') or {}).get('sheet', doc.get('sheet') or ('CSV' if group!='erp_bom' else 'BOM header + items')),
                       'section':doc['title'],'column':i+((doc.get('selection') or {}).get('first_col') or 1),
                       'source_header':col['header'],'values':col['values'], 'context':[c['header'] for c in doc['columns'] if c is not col],
                       'gold':gold,'status':col['judgement'],'candidates':before}
                if gold:
                    row['bucket'] = 'rank_2_or_3' if gold in before[:3] else 'outside_top3' if before else 'empty_candidate'
                else:
                    row['bucket'] = 'unadjudicated_exposure' if col['judgement']==UNKNOWN else 'non_direct_exposure'
                if b is None:
                    row.update(stage='BEFORE_RANK_PARSER',reason=doc.get('parse_blocked'),scores=[])
                else:
                    fields = frame.item.fields
                    j = fields.index(gold) if gold else None
                    rank = np.argsort(-m[i],kind='stable')
                    reason = (ev.excluded[i] or str(frame.item.hard[i,j] or '') if j is not None
                              else 'Existing policy emitted a direct-field candidate')
                    stage = ('APPLICABILITY_OR_SCOPE' if j is None else 'CANDIDATE_ORDER' if gold in before[:3] else
                             'NATIVE_OR_BUSINESS_GUARD' if not ev.eligible[i,j] else
                             'SCORE_OR_DISPLAY_GATE' if not before else 'OUTSIDE_SHORTLIST')
                    row.update(stage=stage,reason=reason or 'No upstream block', raw_gold_rank=(
                        list(rank).index(j)+1 if j is not None else None), scores=[
                        {'field':fields[k],'legacy_final_score':float(m[i,k]),'legacy_pair_score':float(score['two_stage'][i,k]),
                         'embedding_definition':float(b.header[i,k]),'embedding_context':float(b.context[i,k]),
                         'legacy_hard':frame.item.hard[i,k],'legacy_eligible':bool(ev.eligible[i,k]),
                         'native_review_guard':b.hard[i,k]} for k in rank])
                rows.append(row)
    summary = Counter((r['dataset'],r['bucket']) for r in rows)
    if [summary['workbook',x] for x in ('rank_2_or_3','outside_top3','empty_candidate')] != [9,4,7]:
        raise ValueError('Prior failure split did not reproduce')
    write(OUT/'prior-failure-audit.json',rows)
    cols = ['dataset','document','source_file','source_sha256','sheet','section','column','source_header','values',
            'context','gold','status','candidates','bucket','stage','reason','raw_gold_rank','scores']
    with (OUT/'prior-failure-audit.csv').open('w',newline='',encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream,cols)
        writer.writeheader()
        for r in rows:
            writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,list) else v for k,v in r.items()})
    return dict(Counter(f'{a}/{b}' for a,b in summary for _ in range(summary[a,b])))


def freeze_isolation(groups, mem, train, dev):
    seen = {}
    for name, docs in [('reference',mem),('fit',train),('development',dev),*groups.items()]:
        seen[name] = ({d['id'] for d in docs},{sha256(csv_bytes(d)).hexdigest() for d in docs},
                      {norm(c['header']) for d in docs for c in d['columns']})
    overlap = {}
    for name in groups:
        for other,d in seen.items():
            if name==other:
                continue
            a=seen[name]
            ids,bytes_,heads=[len(x&y) for x,y in zip(a,d,strict=True)]
            if ids or bytes_:
                raise ValueError(f'Leaks into {name} from {other}')
            overlap[f'{name}/{other}'] = {'duplicate_ids':ids,'duplicate_table_bytes':bytes_,'overlapping_normalized_headers':heads}
    return overlap


def policies(current, matrix):
    # Selection uses only retired panels. This weighs recovered direct columns
    # against candidate leakage from known non-direct columns.
    penalty = .40
    ranks = {}
    for name in METHODS:
        x = [res[name] for res in matrix.values()]
        tp1 = sum(r['top1'] for r in x)
        tp3 = sum(r['top3'] for r in x)
        exposed = sum(r['non_visible'] + r['transform_visible'] for r in x)
        ranks[name] = (tp1 + .6*tp3 - penalty*exposed,tp3,tp1,-exposed)
    return max(ranks,key=ranks.get),ranks


def scored_metrics(engine, docs, scored, method):
    old = engine.baseline.score(docs)
    old_byid = {d['id']:(rs.get(engine.baseline.policy['method'],[[]]*len(d['columns'])),columns)
                for d,rs,columns in old}
    candidate = inspected(scored,method)
    high, review = Counter(), Counter()
    derived_rows=[]
    status = Counter(dict.fromkeys(KIND_ORDER,0))
    for doc,methods,matrices,probs,b in scored:
        base, rows = old_byid[doc['id']]
        ranked = methods.get(method,[[] for _ in doc['columns']])
        for i,(c,alts,base_row,old_r) in enumerate(zip(doc['columns'],ranked,base,rows,strict=True)):
            gold = c['expected']; label=c['judgement']; title=doc['id']
            assessment = probs[i] if probs else {}
            top = candidate.get((title,i+1))
            native = b is not None and top is not None and b.hard[i,b.frame.item.fields.index(top)] is None
            inherited = bool(old_r['legacy_high'] and base_row and base_row[0]==top and native and
                             assessment.get(NON,0)<.5 and assessment.get(TRANSFORM,0)<.5)
            if inherited:
                proposed='HIGH_CONFIDENCE'
                high['total'] += 1
                high['unadjudicated' if label==UNKNOWN else 'correct' if gold==top else 'wrong'] += 1
            elif assessment.get(TRANSFORM,0)>.85 and not alts:
                proposed='TRANSFORM_REQUIRED'
            elif assessment.get(NON,0)>.85 and not alts:
                proposed='NO_MATCH'
            elif alts:
                proposed='REVIEW_REQUIRED'
            else:
                proposed='UNRESOLVED'
            status[proposed]+=1
            review['direct_requires_confirmation_or_manual'] += bool(gold and not inherited)
            review['direct_requires_manual_search_top3_missing'] += bool(gold and gold not in alts[:3])
            review['direct_has_review_candidate'] += bool(gold and alts and not inherited)
            review['baseline_top1_preserved'] += bool(gold and base_row[:1]==[gold] and alts[:1]==[gold])
            review['baseline_top1_lost'] += bool(gold and base_row[:1]==[gold] and alts[:1]!=[gold])
            review['top3_recovered'] += bool(gold and gold not in base_row[:3] and gold in alts[:3])
            review['top3_lost'] += bool(gold and gold in base_row[:3] and gold not in alts[:3])
            derived_rows.append({'document':title,'source_file':doc.get('source_file'),'column':i+1,
                                 'header':c['header'],'gold':gold,'label':label,'baseline':base_row,'candidates':alts,
                                 'state':proposed,'applicability':assessment,'native':native,
                                 'candidate_scores':[{f:float(matrices[method][i,b.frame.item.fields.index(f)])} for f in alts],
                                 'approved':False})
    base_scored = [(doc,rs,{},[],None) for doc,rs,_ in old]
    baseline = comparison(base_scored,engine.baseline.policy['method'])
    baseline['high_correct'] = sum(bool(c['expected'] and r['legacy_high'] and a and c['expected']==a[0])
                                   for d in docs for c,a,r in zip(d['columns'],*old_byid[d['id']],strict=True))
    baseline['high_wrong'] = sum(bool(c['judgement']!=UNKNOWN and r['legacy_high'] and a and c['expected']!=a[0])
                                 for d in docs for c,a,r in zip(d['columns'],*old_byid[d['id']],strict=True))
    return {'baseline':baseline,'selected':comparison(scored,method),'states':status,'confidence':high,'user':review,
            'methods':{name:comparison(scored,name) for name in METHODS}},derived_rows


def run(stage):
    start=perf_counter()
    inputs = build_packs()
    if stage=='freeze':
        print(json.dumps(inputs))
        return
    engine=SemanticTransfer()
    retired={'workbook':read_panel(PARENT,'workbook'),'erp_bom':read_panel(PARENT,'public_erp')[:1],
             'previous_public':read_panel(PARENT,'public_actual')}
    final={k:read_panel(OUT,k) for k in FINAL_GROUPS}
    mem, train=training_corpora(engine,PARENT)
    separation=freeze_isolation(final,mem,train,[d for docs in retired.values() for d in docs])
    details=engine.fit(mem,train)
    dev={name:engine.score(docs) for name,docs in retired.items()}
    results={key:{m:comparison(value,m) for m in METHODS} for key,value in dev.items()}
    chosen, candidates=policies(engine.baseline.policy,results)
    checkpoint={'method':chosen,'criterion':'(Top1 + .6*Top3 - .4*known non-direct exposures) on retired groups',
                'training':details,'fit_sha256':sha(train),'memory_sha256':sha(mem),'development_sha256':sha(retired),
                'independent_sha256':inputs,'baseline_sha256':engine.baseline.policy['sha256'],
                'wire':'review only; preserve native agreement with prior high, never expand default selection',
                'code':{f:sha256((Path(__file__).with_name(f)).read_bytes()).hexdigest()
                        for f in ('evaluate_mapping_transfer.py','mapping_transfer_rank.py','mapping_transfer_data.py')}}
    path=OUT/'frozen-policy.json'
    if stage=='independent' and not path.exists():
        raise ValueError('Run development and freeze the transfer policy before evaluating independent forms')
    digest=freeze(checkpoint,path)
    write(OUT/'split-isolation.json',separation)
    write(OUT/'development-results.json',{'variants':results,'chosen':chosen,'selection':candidates,'policy_sha256':digest})
    if stage=='development':
        print(json.dumps({'chosen':chosen,'policy_sha256':digest,'seconds':perf_counter()-start,
                          'audit':audit_old(engine,retired)}))
        return
    reports, row_output={}, {}
    regressions=historical()
    for key in ('phase5_holdout','phase6_holdout','phase7_independent','frozen_100pct_confirmation'):
        final['regression_'+key]=[legacy_judgement(d) for d in regressions[key]]
    for name,docs in (*final.items(),*retired.items()):
        scored=engine.score(docs)
        reports[name], row_output[name]=scored_metrics(engine,docs,scored,chosen)
    write(OUT/'independent-results.json',{'chosen':chosen,'policy_sha256':digest,'datasets':reports,'seconds':perf_counter()-start})
    write(OUT/'column-results.json',row_output)
    print(json.dumps({'chosen':chosen,'policy_sha256':digest,'seconds':perf_counter()-start,
                      'independent':{k: reports[k]['selected'] for k in FINAL_GROUPS}}))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=('freeze','development','independent'))
    with threadpool_limits(limits=2):
        run(parser.parse_args().stage)

"""Ablate stock accounting, learned role verification and typed same-file review."""

import argparse
from collections import Counter, defaultdict
from pathlib import Path
from time import perf_counter

from evaluate_mapping_literature import score
from freeze_mapping_routing import file_sha
from mapping_classifier_corpus import DIRECT, NON, TRANSFORM
from mapping_hybrid_local import allowed
from mapping_literature_evidence import direct_decisions
from mapping_official_settlement import study_exposure
from mapping_research_data import sha
from mapping_solar_study_budget import OUT, read_json, store_new
from optimize_mapping_single_document import (OUT_OPT, PRIOR, apply_stock_relations, freeze, records,
                                               stock_relation, stock_replay)
from train_mapping_single_verifier import ROOT, partitions


FINAL = 'stock+typed-role-evidence'


def vote_sets(raw):
    return {k:v for k,v in raw.items() if k.startswith(('preview/','pro/'))}


def repeated_bom_key(row, role, peers):
    if role not in ('bom_id','product_id') or not allowed(row,role):
        return False
    own = partitions(row['sample'])
    count = len(set(own))
    # Shared repeated blocks support document/output granularity, not their direction.
    if not (1<count<len(own) and count==1+sum(a!=b for a,b in zip(own,own[1:]))):
        return False
    return any(own==partitions(p['sample']) for p in peers if p is not row)


def choices_at(typed, position):
    return {role:value for key,value in typed.items() for pos,_,role in (key.partition(':'),)
            if pos==str(position)}


def augment(rows, groups, base, raw, typed, evidence, *, strategy):
    output = list(base)
    distinct = vote_sets(raw)
    for doc,indices in groups.items():
        group = [rows[i] for i in indices]
        offered = []
        anchors = [base[i] for i in indices]
        for pos,i in enumerate(indices):
            statuses = choices_at(typed.get(doc,{}),pos)
            votes = Counter(v[i] for v in distinct.values() if v[i])
            independent = {f for f in votes if len({name.split('/')[0] for name,v in distinct.items()
                                                      if v[i]==f})>=2}
            posterior = evidence[i]
            old = anchors[pos]
            declared = {f for f,status in statuses.items() if status=='DIRECT'}
            contradicted = statuses.get(old) in ('CONTRADICTED','DERIVED')
            non_direct = max(posterior.get(NON,0),posterior.get(TRANSFORM,0))
            leads = {}
            if len(declared)==1:
                role, = declared
                if (allowed(rows[i],role) and (votes[role]>=2 or
                       posterior.get(role,0)>=.94 and role==max(posterior,key=posterior.get))):
                    leads[role] = 5+votes[role]+posterior.get(role,0)
            if strategy=='typed-only':
                offered.append(leads)
                continue
            if strategy in ('typed-role','typed-and-learned'):
                for role in independent:
                    # Reject an observed alternative decision and role collisions; never learn provider order.
                    if (votes[role]>=3 and not declared-{role}
                            and repeated_bom_key(rows[i],role,group)):
                        leads[role] = max(leads.get(role,0),votes[role]+posterior.get(role,0))
            if strategy=='typed-and-learned' and posterior:
                role = max(posterior,key=posterior.get)
                if allowed(rows[i],role) and posterior[role]>=.92 and votes[role]>=2 and not declared-{role}:
                    leads[role] = max(leads.get(role,0),2+posterior[role])
            if old and contradicted and (non_direct>=.90 or any(f!=old for f in leads)):
                anchors[pos] = None
                leads.pop(old,None)
            offered.append(leads)
        result = direct_decisions(group,offered,0.,anchors)
        for i,value in zip(indices,result,strict=True):
            output[i] = value
    return output


def classify_failure(row, old, gold, views, local, conflict, candidate_top):
    if old and not gold:
        return 'transform-recommended' if row['state']==TRANSFORM else 'non-mapping-recommended'
    if not allowed(row,gold):
        return 'registration-guard'
    if conflict:
        return 'document-assignment-conflict'
    votes = Counter(v for v in views.values() if v)
    if not votes[gold] and gold not in candidate_top:
        return 'candidate-search'
    if not votes[gold]:
        return 'provider-role-judgment'
    if old:
        return 'wrong-role-selected'
    if local!=gold:
        return 'local-and-provider-role-disagreement'
    if votes[gold]<2:
        return 'available-weak-evidence'
    return 'recommendation-gate'


def misses(rows, groups, before, after, raw, local, additional, typed):
    output = []
    restrict = Counter()
    for document,indices in groups.items():
        occupied = {before[i]:i for i in indices if before[i]}
        group = [rows[i] for i in indices]
        relation = stock_relation(group) if group[0]['scope']=='inventory' else None
        for position,i in enumerate(indices):
            row = rows[i]
            gold = row['gold'] if row['state']==DIRECT else None
            if gold==before[i]:
                continue
            probs = local[i]
            views = {key:v[i] for key,v in raw.items()}
            lead = max(probs,key=probs.get)
            guard = row['guard'].get(gold)
            conflict = gold in occupied and occupied[gold]!=i
            rank = sorted(probs,key=probs.get,reverse=True)
            reason = classify_failure(row,before[i],gold,views,lead,conflict,rank[:5])
            if guard:
                restrict[guard]+=1
            output.append({'id':row['id'],'document':document,'scope':row['scope'],'family':row['group'],
                'header':row['header'],'values':row['sample'],'gold':gold,'original':before[i],
                'final':after[i],'state':row['state'],'failure_bucket':'wrong' if before[i] else 'hold',
                'cause':reason,'local_rank':rank,'local_scores':probs,'new_verifier_scores':additional[i],
                'cached_provider_roles':views,'typed_same_file':choices_at(typed.get(document,{}),position),
                'registration_guard':guard,'occupied_source':rows[occupied[gold]]['id'] if conflict else None,
                'stock_equation_columns':[group[j]['id'] for j in relation] if relation else None,
                'same_row_partition':[p['id'] for p in group if p is not row and partitions(row['sample'])
                                      and partitions(row['sample'])==partitions(p['sample'])],
                'neighbors':[rows[j]['header'] for j in indices if j!=i]})
    return output,dict(restrict)


def family_counts(rows,predictions,base):
    families = defaultdict(list)
    for i,row in enumerate(rows):
        families[(row['scope'],row['group'])].append(i)
    return {scope+'/'+family:score([rows[i] for i in idx],[predictions[i] for i in idx],[base[i] for i in idx])
            for (scope,family),idx in sorted(families.items())}


def run(name, verifier=ROOT, *, freeze_policy=False):
    original = freeze()
    root = OUT_OPT/name
    root.mkdir()
    metrics,provider = {},{}
    training = read_json(verifier/'training.json')
    chosen = training['selection']
    for panel_name in ('H','I'):
        manifest,rows,groups,base,raw,local = records(panel_name)
        trained = read_json(verifier/(panel_name+'.json'))
        if trained['ids']!=[r['id'] for r in rows]:
            raise ValueError('Learned evidence does not match the frozen columns')
        evidence = trained['scores'][chosen['variant']]
        provider_file = read_json(OUT_OPT/(panel_name+'-pro-typed')/'result.json')
        typed = provider_file['typed']
        provider[panel_name] = {k:v for k,v in provider_file.items() if k not in ('typed','usage')}
        start = perf_counter()
        adjusted = stock_replay(rows,groups,base,raw)
        candidates = {'prior':base,'stock-exact':adjusted}
        for label,method in (('stock+typed-only','typed-only'),(FINAL,'typed-role'),
                             ('stock+learned-verification','typed-and-learned')):
            candidates[label] = augment(rows,groups,adjusted,raw,typed,evidence,strategy=method)
        standalone = read_json(PRIOR/'local'/(panel_name+'-outputs.json'))['predictions']
        candidates['free-archived-cold'] = standalone['g-cold']
        candidates['free-archived-chain'] = standalone['free-anchor']
        candidates['free-new-g-choice'] = direct_decisions(rows,evidence,chosen['floor'])
        candidates['free-preserve-chain'] = direct_decisions(rows,evidence,chosen['floor'],standalone['free-anchor'])
        free_signals = [direct_decisions(rows,local[name],0.) for name in ('robust','legacy-cold')]
        candidates['free-stock-exact'] = apply_stock_relations(rows,groups,standalone['free-anchor'],free_signals)
        for method,posterior in trained['scores'].items():
            candidates['free-'+method] = direct_decisions(rows,posterior,chosen['floor'])
        audits,limits = misses(rows,groups,base,candidates[FINAL],raw,local['robust'],evidence,typed)
        stats = {key:score(rows,vector,base) for key,vector in candidates.items()}
        if len(audits)!=stats['prior']['wrong']+stats['prior']['hold']:
            raise ValueError('Audit cardinality and frozen metrics disagree')
        full = {'panel_sha':manifest['sha256'],'metrics':stats,'restrictions':limits,
                'failure_causes':{kind:dict(Counter(v['cause'] for v in audits if v['failure_bucket']==kind))
                                  for kind in ('hold','wrong')},'seconds':perf_counter()-start,
                'baseline_families':family_counts(rows,base,base),
                'final_families':family_counts(rows,candidates[FINAL],base),
                'provider_affected_docs':len(typed),'document_count':len(groups)}
        for key,data in stats.items():
            print(panel_name,key,*[data[k] for k in ('correct','wrong','hold','retained','lost','recovered','new_errors')],flush=True)
        store_new(root/(panel_name+'-predictions.json'),{'ids':trained['ids'],'policies':candidates})
        store_new(root/(panel_name+'-baseline-failures.json'),audits)
        metrics[panel_name] = full
    accounting = study_exposure((OUT/'study-billing.jsonl').read_bytes())
    store_new(root/'summary.json',{'freeze':original,'training':training,'panels':metrics,'provider':provider,
                                  'study_exposure':{key:str(value) for key,value in accounting.items()}})
    if freeze_policy:
        for panel in metrics.values():
            outcome = panel['metrics'][FINAL]
            if not (outcome['precision']>=.98 and outcome['recall']>=.95 and outcome['hold_rate']<=.05):
                raise ValueError('Policy did not meet the three frozen development targets')
        paths = [*root.glob('*.json'),*verifier.glob('*'),*(OUT_OPT/'H-pro-typed').glob('*'),
                 *(OUT_OPT/'I-pro-typed').glob('*'),Path('contracts/mapping_review.py'),Path(__file__).resolve(),
                 Path('scripts/train_mapping_single_verifier.py'),Path('scripts/optimize_mapping_single_document.py')]
        for panel in ('H','I'):
            run_plan = read_json(OUT_OPT/(panel+'-pro-typed')/'plan.json')
            paths.extend(OUT/(row['request_sha256']+'.json') for row in run_plan['requests'])
        frozen = {'policy':FINAL,'prior_freeze':original,'inputs':{k:v['panel_sha'] for k,v in metrics.items()},
                  'files':{p.resolve().relative_to(Path.cwd()).as_posix():file_sha(p) for p in paths}}
        store_new(OUT_OPT/'selected-policy.json',frozen|{'sha':sha(frozen)})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--name',required=True)
    parser.add_argument('--verifier',default=ROOT.name)
    parser.add_argument('--freeze-policy',action='store_true')
    args = parser.parse_args()
    for name in (args.name,args.verifier):
        if name!=Path(name).name or name in ('','.','..'):
            parser.error('Choose an artifact directory name without a path')
    run(args.name,OUT_OPT/args.verifier,freeze_policy=args.freeze_policy)


if __name__=='__main__':
    main()

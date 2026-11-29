"""Shared candidate data, provenance, and evaluation for the offline training study."""
from collections import Counter
from hashlib import sha256
import json
import re
import shutil
from time import perf_counter

import numpy as np
import psutil
from evaluate_mapping_generalization import model_input, legacy_judgement
from evaluate_mapping_research import write
from mapping_generalization_data import NON, OUT as GENERALIZATION, TRANSFORM, UNKNOWN, freeze
from mapping_research_data import csv_bytes, sha
from mapping_phase5_local import ALL_FIELDS
from mapping_research_features import CATALOG, CONFLICTS, BUSINESS_WORDS
from mapping_training_data import OUT, holdout, read_panel
from mapping_transfer_data import OUT as TRANSFER
from mapping_transfer_rank import SemanticTransfer, select_sample, training_corpora

NONE='__NO_DIRECT__'


def hash_file(path):
    with path.open('rb') as stream:
        from hashlib import file_digest
        return file_digest(stream,'sha256').hexdigest()


class RunClock:
    def __init__(self):
        self.process=psutil.Process()
        self.start=perf_counter()
        self.cpu0=sum(self.process.cpu_times()[:2])
        self.peak=self.process.memory_info().rss

    def sample(self):
        mem=self.process.memory_info()
        self.peak=max(self.peak,mem.rss,getattr(mem,'peak_wset',0))

    def finish(self):
        self.sample()
        return {'seconds':perf_counter()-self.start,'process_cpu_seconds':sum(self.process.cpu_times()[:2])-self.cpu0,
                'peak_process_mib':self.peak/2**20}


def input_text(row, *, context=True):
    parts=[row['header'], f"samples: {'; '.join(x[:48] for x in row['samples'][:3])}",
           f"shape: {row['format_text']}"]
    if context:
        parts.extend([f"{row['entity']} / {row['sheet']} / {row['title']}",
                      'adjacent: '+', '.join(row['neighbors'][:4])])
    return ' | '.join(parts)


def target_text(entity, field):
    if field==NONE:
        return 'No directly registerable match. Transaction, rejected measure, ambiguity or conversion needs review.'
    entry=CATALOG[entity][field]
    examples={'code':'A-9872, FG-078', 'date':'2031-04-21', 'month':'2031-04',
              'unit':'EA, kg, g', 'number':'3.75, 24', 'ratio':'0.025', 'name':'Insulated pipe 30 mm'}
    kind=entry['kind']
    return ' | '.join([field, entry['description'], BUSINESS_WORDS.get(field,''), kind,
                      'sample: '+examples.get('code' if kind.endswith('code') else kind,'native contract value'),
                      'distinguish: '+CONFLICTS.get(field,'')])


def assemble(doc, bundle, *, tag='ordinary', teacher=None):
    """Gold is emitted only to the offline labels, never to the source features."""
    rows=[]
    matrices=[]
    if bundle is None:
        for i,col in enumerate(doc['columns']):
            rows.append({'id':doc['id'],'col':i,'gold':col['expected'],'kind':col['judgement'],
                         'fields':[NONE],'allowed':[True],'entity':doc['entity'],'sheet':doc.get('sheet','CSV'),
                         'header':col['header'],'samples':col['values'][:7],'neighbors':[],'title':doc['title'],
                         'format_text':'parse blocked','tag':tag,'teacher':False,'guard':['PARSE_BLOCKED'],
                         'reference_ranks':[]})
            matrices.append(np.zeros((1,FEATURE_WIDTH),np.float32))
        return rows,matrices
    item=bundle.frame.item
    fields=[*item.fields,NONE]
    observations=item.observations
    col_values=[set(v.strip().casefold() for v in c['values'] if v.strip()) for c in doc['columns']]
    for i,col in enumerate(doc['columns']):
        obs=observations[i]
        samples=list(obs.scalar_values)
        neigh=[j for j in range(max(0,i-2),min(len(observations),i+3)) if i!=j]
        spans=[len(re.findall(r'[^\W_]+',v)) for v in samples]
        n=max(1,len(samples))
        digit=sum(sum(c.isdigit() for c in v)/max(1,len(v)) for v in samples)/n
        code=sum(bool(any(c.isdigit() for c in v) and not re.search(r'\s',v)) for v in samples)/n
        spaces=sum(' ' in v for v in samples)/n
        uniq=len(col_values[i])/n
        other=max((len(col_values[i]&col_values[j])/max(1,len(col_values[i]|col_values[j])) for j in neigh),default=0)
        shape=np.array([digit,code,spaces,uniq,np.mean(spans) if spans else 0,
                        max((len(v) for v in samples),default=0),other,
                        np.mean([observations[j].ratio('code') for j in neigh]) if neigh else 0.],dtype=np.float32)
        block=bundle.features[i].astype(np.float32)
        assert block.shape[1]+17==FEATURE_WIDTH,block.shape
        extra=np.stack([shape * int(field.endswith('_id')) + shape[::-1] * int(field.endswith('_name')) for field in item.fields])
        m=np.concatenate([block,np.tile(shape,(len(block),1)),extra,np.zeros((len(block),1),np.float32)],axis=1)
        sentinel=np.concatenate([block.max(axis=0),shape,np.zeros(8),[1]]).astype(np.float32)
        matrices.append(np.concatenate([m,sentinel[None,:]],axis=0))
        fmt=', '.join(k for k in ('code','native_number','calendar_date','registration_period','recognized_unit') if obs.ratio(k)>=.6)
        rows.append({'id':doc['id'],'col':i,'gold':col['expected'],'kind':col['judgement'],'fields':fields,
                     'allowed':bundle.allowed[i].tolist()+[True],'entity':doc['entity'],
                     'sheet':(doc.get('selection') or {}).get('sheet',doc.get('sheet','CSV')),'header':col['header'],
                     'samples':col['values'][:7],'neighbors':[doc['columns'][j]['header'] for j in neigh],
                     'title':doc['title'],'format_text':fmt,'tag':tag,'teacher':bool(teacher and (doc['id'],i) in teacher),
                     'guard':bundle.hard[i].tolist()+[None],
                     'reference_ranks': {
                        'e5':np.argsort(-(.5*bundle.header[i]+.5*bundle.context[i]),kind='stable').tolist(),
                        'lexical':np.argsort(-block[:,12],kind='stable').tolist(),
                        'hgb':np.argsort(-bundle.legacy[i],kind='stable').tolist()}})
    return rows,matrices


FEATURE_WIDTH=9+17+len(ALL_FIELDS)+17


def label_vector(row):
    known=row['kind']!=UNKNOWN
    target=row['gold'] or NONE
    return np.array([int(known and field==target) for field in row['fields']],dtype='int8')


def load_groups(name):
    records=json.loads((OUT/(name+'-groups.json')).read_bytes())
    if sha(records['data'])!=records['sha256']:
        raise ValueError('Candidate metadata changed '+name)
    with np.load(OUT/(name+'-features.npz'),allow_pickle=False) as raw:
        return records['data'],raw['x'],raw['y'],raw['size']


def center_by_column(x, sizes):
    ends=np.cumsum(sizes)
    return np.split(x,ends[:-1])


def details(rows, predictions, *, gate=True):
    counts=Counter(direct=0,top1=0,top3=0,top5=0,empty=0,non=0,non_shown=0,trans=0,trans_shown=0,
                   unknown=0,unknown_shown=0,raw_top5=0,raw_top10=0,raw_all=0,ambiguous_hold=0)
    recorded=[]
    for r,score in zip(rows,predictions,strict=True):
        order=np.argsort(-score,kind='stable')
        raw=[r['fields'][i] for i in order if r['fields'][i]!=NONE]
        choices=[r['fields'][i] for i in order if r['fields'][i]!=NONE and r['allowed'][i]]
        direct=r['gold']
        winner=r['fields'][int(order[0])]
        # A learned no-direct win gives an explicit abstention vote. Retain native
        # alternatives for review without counting them as direct recommendations.
        considered=choices if not gate or winner!=NONE else []
        if direct:
            counts['direct']+=1
            for k in (1,3,5):
                counts[f'top{k}']+=direct in considered[:k]
            for k in (5,10):
                counts[f'raw_top{k}']+=direct in raw[:k]
            counts['raw_all']+=direct in raw
            counts['empty']+=not considered
            counts['ambiguous_hold']+=not considered and bool(choices)
        else:
            key={NON:'non',TRANSFORM:'trans',UNKNOWN:'unknown'}[r['kind']]
            counts[key]+=1
            counts[key+'_shown']+=bool(considered)
        by_field={r['fields'][i]:float(score[i]) for i in order}
        margin=by_field[considered[0]]-by_field[considered[1]] if len(considered)>1 else (
            by_field[considered[0]]-by_field[NONE] if considered else 0.)
        recorded.append({'id':r['id'],'col':r['col'],'entity':r['entity'],'gold':direct,'kind':r['kind'],
                         'predictions':considered[:5],'review_alternatives':choices[:5],'raw':raw[:10],
                         'scores':by_field,'margin':margin,'abstained':not considered,
                         'state':'REVIEW_REQUIRED' if considered else 'UNRESOLVED','approved':False})
    return dict(counts),recorded


def dev_key(counter):
    return counter['top1']+.65*counter['top3']-.65*(counter['non_shown']+counter['trans_shown'])


def write_groups(name,docs,bundles,*,tag='ordinary',teacher=None):
    rows,parts=[],[]
    for doc,b in zip(docs,bundles,strict=True):
        entries,matrix=assemble(doc,b,tag=tag,teacher=teacher)
        rows.extend(entries)
        parts.extend(matrix)
    path=OUT/(name+'-features.npz')
    sizes=np.array([len(x) for x in parts],dtype='int32')
    freeze(rows,OUT/(name+'-groups.json'))
    np.savez_compressed(path,x=np.concatenate(parts),y=np.concatenate([label_vector(r) for r in rows]),size=sizes)
    return {'documents':len(docs),'columns':len(rows),'pairs':int(sizes.sum()),
            'kinds':Counter(c['kind'] for c in rows),'matrix_sha256':hash_file(path)}


def solar_examples():
    """Only accept cached teacher choices that agree with independently recorded gold."""
    from mapping_research_phase3 import build_request, RECIPES, request_key, decode_response
    from mapping_transfer_llm import cache_read
    from evaluate_mapping_hold_recall import DATA
    from mapping_research_data import load_frozen
    from mapping_research_confirmatory import locked_panel, OUTPUT

    pool=load_frozen(DATA,'final')[0]+locked_panel(OUTPUT)[0]
    docs=select_sample(pool,20)
    positives=set()
    metrics=Counter()
    for doc in docs:
        for recipe in ('concept','pro-business'):
            endpoint,wire,allowed,vocab,keyed=build_request(doc,list(range(len(doc['columns']))),RECIPES[recipe])
            body=cache_read(request_key(endpoint,wire))
            if body is None:
                metrics['miss_'+recipe]+=1
                continue
            metrics['hit_'+recipe]+=1
            predictions,issues=decode_response(body,endpoint,allowed,vocab,keyed)
            metrics['contract_issues']+=sum(issues.values())
            for key,field in predictions.items():
                i=int(key)
                if field is None:
                    continue
                if field==doc['columns'][i]['expected']:
                    positives.add((doc['id'],i))
                    metrics['gold_agreement_'+recipe]+=1
                else:
                    metrics['teacher_disagreement_'+recipe]+=1
    metrics['unique_verified_columns']=len(positives)
    return [legacy_judgement(d) for d in docs],positives,metrics


def prepare():
    OUT.mkdir(parents=True,exist_ok=True)
    independent,test_sha=holdout()
    engine=SemanticTransfer()
    # Model stores and feature caches are write-isolated from the archived experiment.
    prior_cache=engine.cache
    engine.cache=OUT/'vectors'
    engine.cache.mkdir(exist_ok=True)
    for candidate in prior_cache.glob('*.npz'):
        target=engine.cache/candidate.name
        if not target.exists():
            shutil.copyfile(candidate,target)
    mem,original=training_corpora(engine,GENERALIZATION)
    calibration=read_panel(GENERALIZATION,'cal_risk')
    exclude={d['id'] for d in calibration}
    train=[d for d in original if d['id'] not in exclude]
    old=read_panel(TRANSFER,'company_synthetic')
    old_metrics=json.loads((TRANSFER/'independent-results.json').read_bytes())
    assert old_metrics['datasets']['company_synthetic']['selected']['top1']==84
    assert old_metrics['datasets']['company_synthetic']['selected']['top3']==109
    errors=json.loads((TRANSFER/'column-results.json').read_bytes())['company_synthetic']
    erroneous={r['document'] for r in errors if r['gold'] and r['candidates'][:1]!=[r['gold']]}
    # The error-learning documents are barred from the development score.
    error_docs=sorted((d for d in old if d['id'] in erroneous),key=lambda d:sha(d['id']))[:8]
    error_ids={d['id'] for d in error_docs}
    development=[d for d in old if d['id'] not in error_ids]+read_panel(GENERALIZATION,'workbook')
    augmented=[]
    for d in select_sample(train,4):
        c=[dict(column, header=re.sub(r'[^\w]+',' / ',column['header']).replace('_',' ').swapcase())
           for column in d['columns']]
        if c!=d['columns']:
            augmented.append(d | {'id':d['id']+'-aug','columns':c})
    teacher,accepted,teacher_stats=solar_examples()
    public=(read_panel(TRANSFER,'public_observed')+read_panel(TRANSFER,'public_derived')+
            read_panel(TRANSFER,'public_wms'))
    samps={'train':train,'errors':error_docs,'augmented':augmented,'teacher':teacher,
           'development':development,'calibration':calibration,'independent':independent,'public_regression':public}
    splits={}
    seen=set()
    for key in ('train','errors','teacher','development','calibration','independent','public_regression'):
        items=samps[key]
        ids={d['id'] for d in items}
        signatures={sha256(csv_bytes(d)).hexdigest() for d in items}
        tokens={(d['entity'],sha(model_input(d))) for d in items}
        if ({'id:'+i for i in ids}|{'csv:'+s for s in signatures}) & seen:
            raise ValueError('Duplicate original across research splits: '+key)
        seen.update({'id:'+i for i in ids}|{'csv:'+s for s in signatures})
        splits[key]={'docs':len(items),'sha256':sha(items),'input_signatures':len(tokens)}
    engine.fit(mem,original)
    audit=error_audit(old,errors,engine)
    write(OUT/'previous-failure-audit.json',audit)
    for key,docs in samps.items():
        bundles=engine.material(docs)
        engine.add_features(bundles)
        splits[key]=splits.get(key,{}) | write_groups(key,docs,bundles,tag=key,teacher=accepted if key=='teacher' else None)
        print(key,splits[key]['columns'], flush=True)
    write(OUT/'data-manifest.json',{'splits':splits,'teacher_replay':teacher_stats,'frozen_test_sha256':test_sha,
                                  'historical_train_engine':len(original)})


def error_audit(docs, persisted, engine):
    bundles=engine.material(docs)
    engine.add_features(bundles)
    records=[]
    replay={}
    for d,b in zip(docs,bundles,strict=True):
        orders,matrix,_=engine.weigh(b)
        replay[d['id']]=orders['staged_recovery']
        for i,c in enumerate(d['columns']):
            gold=c['expected']
            fields=list(b.frame.item.fields)
            previous=orders['staged_recovery'][i]
            if not gold or previous[:1]==[gold]:
                continue
            row=matrix['staged_recovery'][i]
            idx=np.argsort(-row,kind='stable')
            raw=[fields[k] for k in idx]
            j=fields.index(gold)
            stage=('CANDIDATE_ORDER' if gold in previous[:3] else
                   'FORMAT_GUARD' if not b.allowed[i,j] else 'DISPLAY_GATE' if not previous else 'RAW_RANK')
            records.append({'document':d['id'],'sheet':d.get('sheet','CSV'),'col':i+1,'header':c['header'],
                            'gold':gold,'candidates':previous,'values':c['values'],'neighbors':[x['header'] for x in d['columns'] if x is not c],
                            'native_guard':b.hard[i,j],'source_sha256':d.get('table_sha256'),'stage':stage,
                            'raw_top5':raw[:5],'raw_top10':raw[:10],'raw_all':raw,
                            'scores':{fields[k]:float(row[k]) for k in idx},
                            'embedding_scores':{fields[k]:float(b.context[i,k]) for k in idx},
                            'product_code_vs_name': bool(previous and {gold,previous[0]}=={'product_id','product_name'})})
    for entry in persisted:
        if replay[entry['document']][entry['column']-1]!=entry['candidates']:
            raise ValueError('Historical rankings failed to reproduce')
    bins=Counter('top3' if r['gold'] in r['candidates'][:3] else 'empty' if not r['candidates'] else 'outside' for r in records)
    assert bins=={'top3':25,'outside':3,'empty':9},bins
    return records


if __name__=='__main__':
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=2):
        prepare()

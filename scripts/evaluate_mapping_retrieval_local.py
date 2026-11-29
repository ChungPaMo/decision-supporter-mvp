"""Replay frozen panels to separate retrieval, adjudication, and registration safety."""

from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean
import sys
from time import perf_counter, process_time

from evaluate_mapping_candidate_selection import DIAG, DIAG_LEDGER, DIAG_SHA, load_models, phase9_records, xlsx_record
from evaluate_mapping_common_policy import offline
from evaluate_mapping_domain_generalization import OUTPUT as DOMAIN, REFERENCE, REFERENCE_SHA
from evaluate_mapping_independent_validation import FREEZE, PHASE, ROOT, SPLITS, digest, read, require, runtime, store, verify
from run_mapping_phase9_diagnostic import check_original
from score_mapping_independent_validation import measures, score_doc, timed
from train_mapping_retrieval_local import DENSE, KS, OUTPUT, PAIRS, free_picks, shortlist_rank


REPLAY_SHA='91fed8c2f99943f59f3f8713a41fbe9a57f680e8c09a61185b1a3a4bf2831e64'
CHECKS= {'H':(736,1,31), 'I':(682,0,8), 'phase9':(1028,1,11)}


def stage_paths(rows, values, previous, frozen, selected, floor):
    from mapping_candidate_selection import assign, observations, review
    from mapping_common_v2 import allowed
    from mapping_fixed_h_models import NONE,joint_choice
    from mapping_retrieval_local import IDS

    start=perf_counter()
    free=free_picks(rows,previous['exact'],selected,floor)
    free_elapsed=(perf_counter()-start)*1000
    scores=[{f:float(v[i]) for f,i in IDS.items() if v[i]>=0.} for v in selected]
    obs=observations(rows,previous['exact'],free,scores,previous['scores'],scoped=True)
    warm=[r['row'] for r in obs]
    locked=set(frozen['predictions'])-{None}
    additions=[{NONE:0.,p:float(selected[i,IDS[p]])} if p and p not in locked and allowed(warm[i],p) and not old
               else {NONE:0.} for i,(p,old) in enumerate(zip(free,frozen['predictions'],strict=True))]
    supplemented=[old or add for old,add in zip(frozen['predictions'],joint_choice(rows,additions,0.),strict=True)]
    providers=previous['providers']

    def bundle(names):
        return assign(obs,[providers[n]['claims'] for n in names if n in providers],mode='listwise',
                      local_floor=.96,provider_floor=.42)

    _,_,initial=bundle([])
    active=review(obs,free,initial)
    require(all(n in providers for n in ('preview','pro')),'archived paid route response missing')
    preview,_,offers=bundle(['preview'])
    routed_pro=['pro'] if active else []
    pro=bundle(routed_pro)[0] if active else free
    selective=['preview'] if active else []
    if active and review(obs,preview,offers,providers['preview']['claims']):
        selective.append('pro')
    paid_staged=bundle(selective)[0] if selective else free
    full=frozen['predictions'],frozen['calls'],frozen['usd']
    def ext(picks,names):
        return (picks,len(names),str(sum(Decimal(providers[n]['usd']) for n in names)))

    return {'free':(free,0,'0'),'free-plus-existing-evidence':(supplemented,*full[1:]),
            'free-preview':ext(preview,['preview']),'free-selective-pro':ext(pro,routed_pro),
            'free-preview-selective-pro':ext(paid_staged,selective),'frozen-full':full},obs,free_elapsed


def evaluate_one(rows, labels, previous, prior, staged, model_set, family, source):
    import numpy as np
    from mapping_retrieval_local import IDS, hybrid, prepare, predicted_dense, predicted_pairs, ranked

    begin=perf_counter()
    data=prepare(rows)
    prep_ms=(perf_counter()-begin)*1000
    index=list(range(len(rows)))
    train, models=model_set
    selected_name=train['selected']
    start=perf_counter()
    selected=predicted_pairs(models[selected_name],data,index,PAIRS[selected_name])
    pick_ms=(perf_counter()-start)*1000
    output={'schema-sparse':data.lexical,selected_name:selected}
    for key in DENSE:
        output[key]=predicted_dense(models[key],data,index)
    output['hybrid']=hybrid(output['schema-sparse'],output['dense-hard'])
    for key,mode in PAIRS.items():
        if key!=selected_name:
            output[key]=predicted_pairs(models[key],data,index,mode)
    output['hybrid-rerank']=shortlist_rank(output['pair-hard'],output['hybrid'])
    output['frozen-neural']=np.asarray([[d.get(f,-100.) for f in IDS] for d in previous['neural']])
    output['frozen-verifier']=np.asarray([[d.get(f,-100.) for f in IDS] for d in previous['scores']])
    frozen=prior['variants']['weighted']
    routes,obs,gate_ms=stage_paths(rows,output,previous,frozen,selected,train['selected_floor'])
    result={}
    for name,(picks,calls,cost) in routes.items():
        real=[f for f in picks if f]
        require(len(real)==len(set(real)),'duplicate direct assignment')
        counts,issues=score_doc(labels,picks,[()]*len(picks))
        result[name]={'metrics':counts,'issues':issues,'predictions':picks,'calls':calls,'cost':cost,
                      'retained':sum(p==before==l['expected'] and p is not None for p,before,l in
                                     zip(picks,frozen['predictions'],labels,strict=True))}
    standings={n:[ranked(row,v) for row,v in zip(rows,z,strict=True)] for n,z in output.items()}
    counts=defaultdict(Counter)
    audit=[]
    for pos,(label,row,col) in enumerate(zip(labels,rows,obs,strict=True)):
        if label['state']!='DIRECT_MAPPING_READY':
            continue
        target=label['expected']
        for mode,rankings in standings.items():
            order=rankings[pos]
            for k in KS:
                counts[mode][str(k)]+=target in order[:k]
        original_eligible=row['guard'].get(target) is None and target in row['guard']
        new_eligible=target in col['roles'] and not (col['nonmap'] or col['transform'])
        before_order=standings['frozen-neural'][pos]
        new_order=standings[selected_name][pos]
        old_guarded=[f for f in before_order if row['guard'].get(f) is None]
        new_guarded=[f for f in new_order if f in col['roles']] if not (col['nonmap'] or col['transform']) else []
        for mode,order in (('frozen-registerable',old_guarded),('learned-registerable',new_guarded)):
            for k in KS:
                counts[mode][str(k)]+=target in order[:k]
        alternatives=(prior['variants']['v2']['predictions'][pos],staged['predictions'][pos])
        counts['oracle']['initial_top10']+=target in standings['hybrid'][pos][:10]
        counts['oracle']['trained_top10']+=target in new_order[:10]
        counts['oracle']['raw_full_catalog']+=target in new_order
        counts['oracle']['guarded_catalog']+=new_eligible
        counts['oracle']['frozen_guarded_catalog']+=original_eligible
        counts['oracle']['two_frozen_picks']+=target in alternatives
        counts['oracle']['frozen_evidence_final']+=target==frozen['predictions'][pos]
        counts['oracle']['n']+=1
        if frozen['predictions'][pos]!=target or routes['free'][0][pos]!=target:
            audit.append({'column':pos+1,'expected':target,'frozen':frozen['predictions'][pos],'free':routes['free'][0][pos],
                          'raw_sparse_rank':1+standings['schema-sparse'][pos].index(target),
                          'raw_old_rank':1+before_order.index(target),'raw_hybrid_rank':1+standings['hybrid'][pos].index(target),
                          'raw_learned_rank':1+new_order.index(target),'old_guard':row['guard'].get(target),
                          'new_apply':new_eligible,'scoped_role_conflict':bool(col['nonmap'] or col['transform']),
                          'actual_pair_probability':float(selected[pos,IDS[target]]),'had_frozen_candidate':target in alternatives})
    return {'source':source,'family':family,'scope':rows[0]['scope'],'methods':result,'candidates':counts,
            'audit':audit,'selected_free_ms':prep_ms+pick_ms+gate_ms,'encoding_ms':prep_ms,
            'pair_inference_ms':pick_ms,'whole_experiment_ms':(perf_counter()-begin)*1000}


def group_metrics(docs):
    out={}
    for method in docs[0]['methods']:
        picks=[d['methods'][method] for d in docs]
        aggregate=sum((Counter(p['metrics']) for p in picks),Counter())
        out[method]={'metrics':dict(aggregate)|measures(aggregate),'retained':sum(p['retained'] for p in picks),
                     'paid_docs':sum(p['calls']>0 for p in picks),'calls':sum(p['calls'] for p in picks),
                     'cost':str(sum(Decimal(p['cost']) for p in picks)),
                     'perfect_free':sum(not p['calls'] and not (p['metrics']['wrong'] or p['metrics']['over_hold']) for p in picks)}
    candidates=defaultdict(Counter)
    for d in docs:
        for name,score in d['candidates'].items():
            candidates[name].update(score)
    return {'n_docs':len(docs),'routes':out,'candidates':candidates}


def aggregate(docs):
    by_group=defaultdict(list)
    for doc in docs:
        by_group[doc['family']].append(doc)
    note=group_metrics(docs)
    note['groups']={name:group_metrics(rows) for name,rows in by_group.items()}
    note['time']={field:timed([d[field] for d in docs]) for field in
                  ('selected_free_ms','encoding_ms','pair_inference_ms','whole_experiment_ms')}
    for method,value in note['routes'].items():
        worst=min(note['groups'],key=lambda n:note['groups'][n]['routes'][method]['metrics']['recall'])
        value['worst']=worst
        value['macro_recall']=mean(g['routes'][method]['metrics']['recall'] for g in note['groups'].values())
    return note


def model_files(training):
    import joblib
    import torch
    from mapping_retrieval_local import DualEncoder, characters

    torch.set_num_threads(2)
    loaded={}
    for key,(context,_) in DENSE.items():
        model=DualEncoder(context,characters(['a']).shape[1],18)
        model.load_state_dict(torch.load(OUTPUT/f'{key}.pt',map_location='cpu',weights_only=True))
        loaded[key]=model.eval()
    loaded.update({k:joblib.load(OUTPUT/f'{k}.joblib') for k in PAIRS})
    return training,loaded


def main(archive):
    sys.addaudithook(offline)
    plan,checkpoint,verifier_file=verify(archive)
    check_original()
    pins={DOMAIN/'replay.json':REPLAY_SHA,REFERENCE:REFERENCE_SHA,DIAG/'analysis.json':DIAG_SHA,DIAG/'billing.jsonl':DIAG_LEDGER}
    require(all(digest(f)==want for f,want in pins.items()),'frozen replay or ledger identity changed')
    runtime(archive)
    import psutil
    from evaluate_mapping_common_v2 import CheckedCache
    from evaluate_mapping_hold_reset import read_frozen
    from freeze_mapping_routing import I_BOOKS, verified_i
    from mapping_solar_study_panel import BOOKS, MANIFEST

    training=read(OUTPUT/'training.json')
    require(all(digest(OUTPUT/f)==want for f,want in training['weights'].items()),'research weights changed')
    require(all(digest(ROOT/'scripts'/f)==want for f,want in training['source_sha256'].items()),'research training source changed')
    now=perf_counter()
    models=model_files(training)
    model_load_ms=(perf_counter()-now)*1000
    old_model,verifier=load_models(checkpoint,verifier_file)
    frozen=read(DOMAIN/'replay.json')['documents']
    staged=read(REFERENCE)['predictions']
    docs={'H':[],'I':[],'phase9':[]}
    start,cpu=perf_counter(),process_time()
    for panel,files,path in (('H',read_frozen(MANIFEST),BOOKS),('I',verified_i(),I_BOOKS)):
        f=FREEZE.parent/f'{panel}-audit.json'
        require(digest(f)==read(FREEZE)['panels'][panel]['audit_file_sha256'],'frozen labels changed')
        audit=iter(read(f))
        for i,(doc,old,stage) in enumerate(zip(files['data'],frozen[panel],staged[panel],strict=True),1):
            rows,prev,v2=xlsx_record(doc,path,old_model,verifier,panel,CheckedCache())
            require(old['source_sha256']==doc['source_sha256'] and v2==old['variants']['v2']['predictions'],'frozen XLSX identity mismatch')
            labels=[dict(expected=r['gold'],state='DIRECT_MAPPING_READY' if r['state']=='DIRECT' else
                         'TRANSFORM_REQUIRED' if r['state']=='TRANSFORM' else 'HOLD') for r in (next(audit) for _ in rows)]
            docs[panel].append(evaluate_one(rows,labels,prev,old,stage['variants']['preview-selective-pro'],models,
                                           old['family'],doc['source_sha256']))
            print(f'{panel} {i}/{len(files["data"])} API=0',flush=True)
        require(next(audit,None) is None,'unused frozen labels')
    labels={d['id']:d['columns'] for split in SPLITS for d in read(PHASE/f'{split}.json')['documents']}
    for i,(record,old,stage) in enumerate(zip(phase9_records(plan),frozen['phase9'],staged['phase9'],strict=True),1):
        rows,prev,solar,_,d,_=record
        require(d['id']==stage['id'] and prev['source_sha256']==old['source_sha256'] and
                solar['predictions']==old['variants']['v2']['predictions'],'frozen CSV identity mismatch')
        docs['phase9'].append(evaluate_one(rows,labels[d['id']],prev,old,stage['variants']['preview-selective-pro'],models,
                                          old['family'],old['source_sha256']))
        print(f'PHASE9 {i}/100 API=0',flush=True)
    panels={name:aggregate(rows) for name,rows in docs.items()}
    for name,expected in CHECKS.items():
        values=panels[name]['routes']['frozen-full']['metrics']
        require(tuple(values.get(f,0) for f in ('correct','wrong','over_hold'))==expected and
                not (values.get('normal_hold_direct') or values.get('transform_direct')),'frozen scores do not reproduce')
    memory=psutil.Process().memory_info()
    store(OUTPUT/'replay.json',{'panels':panels,'docs':docs,'new_api_calls':0,'new_usd':'0',
          'weight_sha256':training['weights'],'pure_model_load_ms':model_load_ms,'replay_ms':(perf_counter()-start)*1000,
          'cpu_seconds':process_time()-cpu,'peak_working_set':getattr(memory,'peak_wset',memory.rss),
          'source_sha256':digest(Path(__file__))})
    check_original()
    require(all(digest(f)==want for f,want in pins.items()),'old evidence altered during replay')


if __name__=='__main__':
    main(Path(sys.argv[1]).resolve(strict=True))

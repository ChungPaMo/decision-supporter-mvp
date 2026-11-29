"""Compare free dense recommendation and guarded backfill on frozen panels."""

from collections import Counter, defaultdict
from pathlib import Path
import sys

from evaluate_mapping_candidate_selection import load_models, phase9_records, xlsx_record
from evaluate_mapping_common_policy import offline
from evaluate_mapping_domain_generalization import OUTPUT as DOMAIN, REFERENCE, REFERENCE_SHA
from evaluate_mapping_independent_validation import FREEZE, PHASE, SPLITS, digest, read, require, runtime, store, verify
from evaluate_mapping_retrieval_local import REPLAY_SHA, model_files
from run_mapping_phase9_diagnostic import check_original
from score_mapping_independent_validation import measures, score_doc
from train_mapping_retrieval_local import OUTPUT, deployment_gate, free_picks, ranking_report


PRELIMINARY='da269c15ab3ca29208a38e3d8525067aff5a85e5dd7485952f3190b587621b49'
TRAINING='19ff8549dde4287c56b190d7ff0e9da9013d600a8d1783ab57a64d1d2cddde11'


def probabilities(scores):
    import numpy as np

    values=np.exp(scores-scores.max(axis=1,keepdims=True))
    return values/values.sum(axis=1,keepdims=True)


def calibrate():
    import numpy as np
    from mapping_fixed_h_oof import ART, development_rows
    from mapping_retrieval_local import fit_dense, fit_pairs, predicted_dense, predicted_pairs, prepare, targets
    from train_mapping_target_optimization import teacher_examples

    dev=development_rows()
    archived=read(ART/'oof-predictions.json')
    require([r['id'] for r in dev]==archived['ids'],'development identity mismatch')
    teachers,*_=teacher_examples()
    data=prepare([*dev,*teachers])
    target=targets(data.rows)
    variants={'dense-context':False,'dense-hard':True}
    predictions={n:np.zeros_like(data.lexical[:len(dev)]) for n in variants}
    g_only=np.zeros_like(data.lexical[:len(dev)])
    for fold,entry in enumerate(archived['folds'],1):
        held=set(entry['held_families'])
        train=[i for i,d in enumerate(dev) if d['oof_group'] not in held]
        test=[i for i,d in enumerate(dev) if d['oof_group'] in held]
        for method,hard in variants.items():
            fit=fit_dense(data,target,train,context=True,hard=hard,seed=291129+fold)
            predictions[method][test]=probabilities(predicted_dense(fit,data,test))
            print(f'DENSE FREE CV {fold}/5 {method} held={len(test)} API=0',flush=True)
        control=fit_pairs(data,target,train+list(range(len(dev),len(data.rows))),mode='hard')
        g_only[test]=predicted_pairs(control,data,test,'hard')
        print(f'G CONTROL {fold}/5 held={len(test)} API=0',flush=True)
    results={}
    for mode,scores in predictions.items():
        floor,tests=deployment_gate(dev,scores)
        results[mode]={'floor':floor,'tests':{str(k):v for k,v in tests.items()}}
    floor,tests=deployment_gate(dev,g_only)
    return results,{'columns':len(teachers),'floor':floor,'ranking':ranking_report(dev,g_only),
                    'tests':{str(k):v for k,v in tests.items()}}


def replay(rows, labels, prev, reference, models, calibrations):
    from mapping_retrieval_local import prepare,predicted_dense

    data=prepare(rows)
    routes={'prior-free':reference}
    already=set(reference)-{None}
    for mode,config in calibrations.items():
        scores=probabilities(predicted_dense(models[mode],data,list(range(len(rows)))))
        picks=free_picks(rows,prev['exact'],scores,config['floor'])
        routes[mode]=picks
        routes['backfill-'+mode]=[a or (b if b not in already else None) for a,b in zip(reference,picks,strict=True)]
    return {name:dict(score_doc(labels,picks,[()]*len(picks))[0]) for name,picks in routes.items()}


def main(archive):
    sys.addaudithook(offline)
    plan,ckpt,verifier=verify(archive)
    check_original()
    pins={OUTPUT/'training.json':TRAINING,OUTPUT/'replay.json':PRELIMINARY,DOMAIN/'replay.json':REPLAY_SHA,
          REFERENCE:REFERENCE_SHA}
    require(all(digest(p)==v for p,v in pins.items()),'frozen evidence changed')
    runtime(archive)
    from evaluate_mapping_common_v2 import CheckedCache
    from evaluate_mapping_hold_reset import read_frozen
    from freeze_mapping_routing import I_BOOKS,verified_i
    from mapping_solar_study_panel import BOOKS,MANIFEST

    train=read(OUTPUT/'training.json')
    require(all(digest(OUTPUT/f)==fingerprint for f,fingerprint in train['weights'].items()),'weights changed')
    require(all(not p.exists() for p in (OUTPUT/'dense-free-gates.json',OUTPUT/'dense-free.json')),'results already exist')
    _,models=model_files(train)
    calibrations,g_control=calibrate()
    store(OUTPUT/'dense-free-gates.json',{'dense':calibrations,'existing_G_without_teacher_weights':g_control})
    predictions=read(DOMAIN/'replay.json')['documents']
    base_model,base_verifier=load_models(ckpt,verifier)
    out=defaultdict(lambda:defaultdict(lambda:defaultdict(Counter)))
    for panel,bundle,path in (('H',read_frozen(MANIFEST),BOOKS),('I',verified_i(),I_BOOKS)):
        audit=iter(read(FREEZE.parent/f'{panel}-audit.json'))
        for i,(doc,ref) in enumerate(zip(bundle['data'],predictions[panel],strict=True),1):
            require(doc['source_sha256']==ref['source_sha256'],'XLSX panel order differs')
            rows,prev,_=xlsx_record(doc,path,base_model,base_verifier,None,CheckedCache())
            labels=[{'expected':r['gold'],'state':'DIRECT_MAPPING_READY' if r['state']=='DIRECT' else
                     'TRANSFORM_REQUIRED' if r['state']=='TRANSFORM' else 'HOLD'} for r in (next(audit) for _ in rows)]
            for name,counts in replay(rows,labels,prev,ref['variants']['free-evidence']['predictions'],models,calibrations).items():
                out[panel][name][ref['family']].update(counts)
            print(f'DENSE FREE {panel} {i}/{len(bundle["data"])} API=0',flush=True)
    gold={d['id']:d['columns'] for split in SPLITS for d in read(PHASE/f'{split}.json')['documents']}
    for i,(item,ref) in enumerate(zip(phase9_records(plan),predictions['phase9'],strict=True),1):
        rows,prev,_,_,source,_=item
        require(ref['source_sha256']==prev['source_sha256'],'CSV panel order differs')
        for name,counts in replay(rows,gold[source['id']],prev,ref['variants']['free-evidence']['predictions'],models,calibrations).items():
            out['phase9'][name][ref['family']].update(counts)
        print(f'DENSE FREE PHASE9 {i}/100 API=0',flush=True)
    store(OUTPUT/'dense-free.json',{'panels':{p:{n:{'groups':g,'total':dict(m:=sum(g.values(),Counter()))|measures(m)}
                                               for n,g in v.items()} for p,v in out.items()},
                                    'new_api_calls':0,'new_usd':'0','source_sha256':digest(Path(__file__))})
    check_original()
    require(all(digest(p)==v for p,v in pins.items()),'frozen evidence changed during dense comparison')


if __name__=='__main__':
    main(Path(sys.argv[1]).resolve(strict=True))

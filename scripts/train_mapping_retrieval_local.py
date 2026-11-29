"""Train CPU retrieval/ranking ablations on the existing 99 development form families."""

from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean
import sys
from time import perf_counter, process_time

from evaluate_mapping_common_policy import offline
from evaluate_mapping_independent_validation import REG, ROOT, digest, read, require, runtime, store, verify


OUTPUT = REG/'retrieval-local-20261129'
DENSE = {'dense-header': (False,False), 'dense-context': (True,False), 'dense-hard': (True,True)}
PAIRS = {'pair-plain':'plain','pair-hard':'hard','pair-balanced':'balanced','pair-teacher':'hard'}
FLOORS = (.78,.85,.90,.93,.96,.98,.99,.995)
KS = (1,3,5,10)


def ranking_report(rows, scores):
    from mapping_classifier_corpus import DIRECT
    from mapping_retrieval_local import ranked

    groups = defaultdict(Counter)
    for row, values in zip(rows,scores,strict=True):
        if row['state']!=DIRECT:
            continue
        group = groups[row['oof_group']]
        group['n']+=1
        order=ranked(row,values)
        for k in KS:
            group[str(k)]+=row['gold'] in order[:k]
    totals=sum(groups.values(),Counter())
    return {'n':totals['n'], 'hits':{str(k):totals[str(k)] for k in KS},
            'macro':{str(k):mean(g[str(k)]/g['n'] for g in groups.values()) for k in KS},
            'worst':{str(k):min(g[str(k)]/g['n'] for g in groups.values()) for k in KS},
            'groups':groups}


def free_picks(rows, exact, values, floor, *, margin=.06):
    from mapping_candidate_selection import observations
    from mapping_fixed_h_models import NONE, joint_choice
    from mapping_retrieval_local import IDS, NON, TRANSFORM, ranked

    maps = [{f:float(v[ids]) for f,ids in IDS.items() if v[ids]>=0} for v in values]
    obs=observations(rows,exact,[None]*len(rows),maps,maps,scoped=True)
    occupied=set(exact)-{None}
    offers=[]
    for row,col,v in zip(rows,obs,values,strict=True):
        if col['exact'] or col['nonmap'] or col['transform'] or floor is None:
            offers.append({NONE:0.})
            continue
        order=ranked(row,v)
        winner=order[0]
        alternate=max(v[IDS[order[1]]],v[IDS[NON]],v[IDS[TRANSFORM]])
        if winner in col['roles'] and winner not in occupied and v[IDS[winner]]>=floor and v[IDS[winner]]-alternate>=margin:
            offers.append({NONE:0.,winner:float(v[IDS[winner]])})
        else:
            offers.append({NONE:0.})
    picks=joint_choice(rows,offers,0.)
    return [col['exact'] or pick for col,pick in zip(obs,picks,strict=True)]


def deployment_gate(rows, values):
    from mapping_classifier_corpus import DIRECT, TRANSFORM
    from mapping_fixed_h_models import doc_groups
    from score_mapping_independent_validation import measures, score_doc

    results={}
    docs=list(doc_groups(rows).values())
    labels=[dict(state='DIRECT_MAPPING_READY' if row['state']==DIRECT else 'TRANSFORM_REQUIRED'
                 if row['state']==TRANSFORM else 'HOLD', expected=row['gold'] if row['state']==DIRECT else None) for row in rows]
    for floor in FLOORS:
        tally=Counter()
        for idx in docs:
            picks=free_picks([rows[i] for i in idx],[None]*len(idx),values[idx],floor)
            counts,_=score_doc([labels[i] for i in idx],picks,[()]*len(picks))
            tally.update(counts)
        results[floor]=dict(tally)|measures(tally)
    feasible=[f for f,g in results.items() if (g['precision'] or 0.)>=.98 and
              not (g.get('normal_hold_direct') or g.get('transform_direct'))]
    return max(feasible,key=lambda f:(results[f]['correct'],f)) if feasible else None,results


def shortlist_rank(pair, retrieve):
    import numpy as np
    chosen=np.argsort(-retrieve[:,:-2],axis=1)[:,:10]
    out=np.full_like(pair,-100.)
    np.put_along_axis(out,chosen,np.take_along_axis(pair,chosen,axis=1),axis=1)
    return out


def train(archive):
    sys.addaudithook(offline)
    verify(archive)
    runtime(archive)
    import joblib
    import numpy as np
    import psutil
    import torch
    from mapping_fixed_h_oof import ART, development_rows
    from mapping_retrieval_local import fit_dense, fit_pairs, hybrid, predicted_dense, predicted_pairs, prepare, targets
    from train_mapping_target_optimization import OUT_TARGET, teacher_examples

    torch.set_num_threads(2)
    start,cpu=perf_counter(),process_time()
    dev=development_rows()
    dev_oof=read(ART/'oof-predictions.json')
    require([r['id'] for r in dev]==dev_oof['ids'],'unrecognized training data')
    families=[set(f['held_families']) for f in dev_oof['folds']]
    require(len(dev)==2311 and len(set.union(*families))==sum(map(len,families))==99,'group split mismatch')
    teacher_rows,_,confirmed,contradicted=teacher_examples()
    teacher_path,=OUT_TARGET.glob('teacher-*/predictions.json')
    lineage=read(REG/'provenance.json')['lineage']['files']
    require(len(teacher_rows)==132 and digest(teacher_path)==lineage[teacher_path.as_posix()] and
            not overlap_sources(dev,teacher_rows),'teacher provenance or leakage mismatch')
    data=prepare([*dev,*teacher_rows]); labels=targets(data.rows)
    names=('schema-sparse',*DENSE,'hybrid',*PAIRS,'hybrid-rerank')
    oof={name:np.zeros((len(dev),len(data.lexical[0]))) for name in names}
    oof['schema-sparse'][:]=data.lexical[:len(dev)]
    extra=list(range(len(dev),len(data.rows)))
    fold_notes=[]
    OUTPUT.mkdir(exist_ok=True)
    require(not any(OUTPUT.iterdir()),'research run would overwrite results')
    for fold,group in enumerate(families,1):
        valid=[i for i,r in enumerate(dev) if r['oof_group'] in group]
        training=[i for i,r in enumerate(dev) if r['oof_group'] not in group]
        require(not {dev[i]['oof_group'] for i in training}&{dev[i]['oof_group'] for i in valid},'form group leakage')
        for name,(context,hard) in DENSE.items():
            model=fit_dense(data,labels,training,context=context,hard=hard,seed=291129+fold)
            oof[name][valid]=predicted_dense(model,data,valid)
            print(f'CV fold={fold}/5 {name} held={len(valid)} API=0',flush=True)
        oof['hybrid'][valid]=hybrid(data.lexical[valid],oof['dense-hard'][valid])
        for name,mode in PAIRS.items():
            teacher=(confirmed,contradicted) if name=='pair-teacher' else None
            model=fit_pairs(data,labels,training+(extra if teacher is not None else []),mode=mode,teacher=teacher)
            oof[name][valid]=predicted_pairs(model,data,valid,mode)
            print(f'CV fold={fold}/5 {name} held={len(valid)} API=0',flush=True)
        # Retrieval pool and reranker are fixed before seeing this development fold.
        oof['hybrid-rerank'][valid]=shortlist_rank(oof['pair-hard'][valid],oof['hybrid'][valid])
        fold_notes.append({'held_columns':len(valid),'held_families':len(group),'outside_families':99-len(group)})
    results={name:ranking_report(dev,value) for name,value in oof.items()}
    choices={name:deployment_gate(dev,oof[name]) for name in PAIRS}
    feasible=[name for name,(floor,_) in choices.items() if floor is not None]
    name=max(feasible or PAIRS,key=lambda n:(results[n]['worst']['3'],results[n]['macro']['1'],results[n]['hits']['3']))
    floor=choices[name][0]
    print(f'CV complete: 5/5 groups; {name} floor={floor}; refit on development only',flush=True)
    full=list(range(len(dev)))
    for key,(context,hard) in DENSE.items():
        fitted=fit_dense(data,labels,full,context=context,hard=hard,seed=291129)
        torch.save(fitted.state_dict(),OUTPUT/f'{key}.pt')
    for key,mode in PAIRS.items():
        teacher=(confirmed,contradicted) if key=='pair-teacher' else None
        fitted=fit_pairs(data,labels,full+(extra if teacher is not None else []),mode=mode,teacher=teacher)
        joblib.dump(fitted,OUTPUT/f'{key}.joblib')
    weights={p.name:digest(p) for p in OUTPUT.iterdir()}
    memory=psutil.Process().memory_info()
    store(OUTPUT/'training.json',{'folds':fold_notes,'columns':len(dev),'families':99,'cv':results,'selected':name,
          'selected_floor':floor,'free_gates':{k:{'selected_floor':v[0],'tests':{str(f):g for f,g in v[1].items()}}
          for k,v in choices.items()},'weights':weights,'weight_sizes':{p:(OUTPUT/p).stat().st_size for p in weights},
          'selected_bytes':(OUTPUT/f'{name}.joblib').stat().st_size,'teachers':{'columns':len(teacher_rows),
          'confirmed_role_pairs':len(confirmed),'rejected_role_pairs':len(contradicted),'sha256':digest(teacher_path)},
          'source_sha256':{f:digest(ROOT/'scripts'/f) for f in ('mapping_retrieval_local.py','train_mapping_retrieval_local.py')},
          'train_ms':(perf_counter()-start)*1000,'cpu_seconds':process_time()-cpu,'peak_working_set':getattr(memory,'peak_wset',memory.rss)})


def overlap_sources(dev,teacher):
    from train_mapping_literature import observable

    return set(map(observable,dev)) & set(map(observable,teacher))


if __name__=='__main__':
    train(Path(sys.argv[1]).resolve(strict=True))

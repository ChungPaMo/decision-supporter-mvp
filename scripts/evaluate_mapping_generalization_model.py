"""Run whole-family CV, freeze the candidate, then evaluate new XLSX families."""
import argparse
from collections import defaultdict
import importlib.metadata
from pathlib import Path
from statistics import mean, pstdev
from time import perf_counter

import joblib
from threadpoolctl import threadpool_limits

from evaluate_mapping_hold_reset import read_frozen, read_json
from evaluate_mapping_research import write
from mapping_generalization_data import freeze
from mapping_generalization_model_data import final_rows, training_rows
from mapping_generalization_model_panel import OUT, panel, prepare
from mapping_generalization_model_rank import families, fit_gates, fit_rankers, make_predictions, score, summarize
from mapping_hold_resume_confirmation import sha_file


LOCK=OUT/'selected-policy.json'
WEIGHTS=OUT/'classical-weights.joblib'
SOURCE=('evaluate_mapping_generalization_model.py','mapping_generalization_model_rank.py',
        'mapping_generalization_model_data.py','mapping_generalization_model_neural.py','mapping_generalization_model_panel.py')


def settings(names):
    options={}
    for name in names:
        for mode in ('separate-gate','fallback','recover-only'):
            for cut in (.76,.86,.93,.97):
                options[f'{name}/{mode}/{cut}']={'model':name,'mode':mode,'cut':cut}
        options[f'{name}/rank-only']={'model':name,'mode':'rank-only','cut':0.}
    return options


def core_rows(data):
    return sum((data[k] for k in ('Lee-training','Lee-extra-seed','B','D','E')),[])


def family_stats(per):
    names={}
    for metric in ('precision','recall','hold_rate'):
        values={k:v[metric] for k,v in per.items() if v[metric] is not None}
        if values:
            worst=(max if metric=='hold_rate' else min)(values,key=values.get)
            names[metric]={'mean':mean(values.values()),'sd':pstdev(values.values()),'worst_family':worst,'worst':values[worst]}
    return names


def rank_quality(rows,scored,name):
    tally={'gold_with_candidates':0,'top1':0,'top3':0,'top5':0}
    for row in rows:
        target=row['gold']
        if target is None or name not in scored[row['id']]:
            continue
        ranking=sorted(zip(row['candidates'],scored[row['id']][name],strict=True),key=lambda pair:pair[1],reverse=True)
        guesses=[candidate['field'] for candidate,_ in ranking]
        tally['gold_with_candidates']+=target in guesses
        for k in (1,3,5):
            tally[f'top{k}']+=target in guesses[:k]
    return tally


def benchmark(row_order,scored,options,gates):
    out={'frozen-reference':[r['base'] for r in row_order]}
    for name,cfg in options.items():
        out[name]=make_predictions(row_order,scored,cfg['model'],gates[cfg['model']],cfg['cut'],cfg['mode'])
    return out


def evaluate_choices(rows,answers):
    overall=summarize(rows,answers)
    by_family=families(rows,answers)
    return {'metrics':overall,'families':by_family,'family_summary':family_stats(by_family)}


def model_priority(m):
    summary=m['metrics']
    worst=m['family_summary']['recall']['worst']
    return (summary['correct'],-summary['wrong'],worst,summary['precision'] or 0)


def choice(grid):
    baseline=grid['frozen-reference']['metrics']
    safe=[k for k,v in grid.items() if not k.endswith('/rank-only') and
          v['metrics']['correct']>=baseline['correct'] and v['metrics']['wrong']<=baseline['wrong'] and
          v['metrics']['lost']<=max(1,baseline['correct']//70)]
    high=[k for k in safe if (grid[k]['metrics']['precision'] or 0)>=.98]
    return max(high or safe,key=lambda name:model_priority(grid[name]))


def develop():
    local=training_rows()
    common=core_rows(local)
    calibration=local['A']+local['C']
    rows=local['F']
    group_names=sorted({r['group'] for r in rows})
    if len(group_names)!=12:
        raise ValueError('The prescribed F family split changed')
    if {r['id'] for r in calibration}&{r['id'] for r in rows+common}:
        raise ValueError('Calibration and ranking data overlap')
    out_of_fold=defaultdict(dict); ranking_oof={}; ledgers=[]
    opts=None
    for number in range(6):
        valid=set(group_names[number::6])
        fold=[r for r in rows if r['group'] in valid]
        train=common+[r for r in rows if r['group'] not in valid]
        if {r['id'] for r in fold}&{r['id'] for r in train}:
            raise ValueError('Held-out group appears in training')
        models,training=fit_rankers(train)
        cal_scores,cal_time=score(models,calibration)
        gates,gate_info=fit_gates(calibration,cal_scores,(*models,'ensemble'))
        scored,timing=score(models,fold)
        ranking_oof.update(scored)
        opts=settings(gates)
        for name,answer in benchmark(fold,scored,opts,gates).items():
            out_of_fold[name].update({r['id']:d for r,d in zip(fold,answer,strict=True)})
        ledgers.append({'fold':number+1,'held_families':sorted(valid),'trained_families':sorted(set(group_names)-valid),
                        'fit':training,'calibration':gate_info,'calibration_scoring':cal_time,'inference':timing})
        print('Grouped fold',number+1,sorted(valid),len(fold),flush=True)
    trials={name:evaluate_choices(rows,[predicted[r['id']] for r in rows]) for name,predicted in out_of_fold.items()}
    selected=choice(trials)
    per_model={model:max((k for k,v in opts.items() if v['model']==model and v['mode']!='rank-only'),
                        key=lambda k:(trials[k]['metrics']['wrong']<=trials['frozen-reference']['metrics']['wrong'],
                                      trials[k]['metrics']['lost']<=6,model_priority(trials[k])))
                        for model in {o['model'] for o in opts.values()}}
    qualities={name:rank_quality(rows,ranking_oof,name) for name in per_model}
    write(OUT/'group-cv.json',{'selected':selected,'results':trials,'model_defaults':per_model,'ranking':qualities,'folds':ledgers})
    models,fit=fit_rankers(common+rows)
    observed,elapsed=score(models,calibration)
    gates,gate_info=fit_gates(calibration,observed,(*models,'ensemble'))
    joblib.dump({'rankers':models,'gates':gates},WEIGHTS,compress=3)
    # Individual portable weights provide independent size and integrity evidence.
    fit['model_checkpoints']={}
    for name,model in models.items():
        path=OUT/(name+'.joblib')
        joblib.dump(model,path,compress=3)
        fit['model_checkpoints'][name]={'sha256':sha_file(path),'bytes':path.stat().st_size}
    write(OUT/'classical-training.json',{'fit':fit,'gates':gate_info,'calibration_scoring':elapsed,
          'shared_checkpoint_bytes':WEIGHTS.stat().st_size,
          'dependencies':{p:importlib.metadata.version(p) for p in ('numpy','scikit-learn','lightgbm','xgboost','catboost','torch','transformers')}})
    write(OUT/'policy-proposal.json',{'selected':selected,'defaults':per_model,'options':opts,'weights':sha_file(WEIGHTS),
         'panel':panel()['sha256'],'source':{p:sha_file(Path(__file__).with_name(p)) for p in SOURCE},
         'training_data':sha_file(OUT/'development-data.joblib')})
    print('CV choice',selected,summary(trials[selected]['metrics']),flush=True)


def lock():
    payload=read_json(OUT/'policy-proposal.json')
    features=OUT/'g-features.joblib'
    payload['g_features']=sha_file(features)
    learned=read_json(OUT/'neural-comparison.json')
    payload['neural']={key:entry['final_training']['checkpoint_sha256'] for key,entry in learned['models'].items()
                       if 'final_training' in entry}
    print('Locked',payload['selected'],freeze(payload,LOCK),flush=True)


def neural_before_after(config,rows,gated,classical,predictions):
    import torch
    from mapping_generalization_model_neural import evaluate_scores, load, restored
    torch.set_num_threads(2)
    results={}
    numbers={}
    for name,expected in config['neural'].items():
        if sha_file(OUT/f'{name}-full.safetensors')!=expected:
            raise ValueError('Neural delta changed')
        for state in ('pretrained','tuned'):
            if state=='pretrained':
                model,tok,_,flag=load(name)
            else:
                model,tok,flag=restored(name,'full')
            combined,elapsed=evaluate_scores(name,model,tok,gated+rows,flag)
            del model
            gate,stats=fit_gates(gated,combined,[name])
            key=name+'/'+state
            predictions[key]=make_predictions(rows,combined,name,gate[name],.88,'fallback')
            numbers[key]={'seconds':elapsed,'calibration':stats,'rank':rank_quality(rows,combined,name)}
            if state=='tuned':
                results[name]=combined
    # A predeclared low-complexity average uses per-column ranks rather than mixing incompatible logits.
    if 'cross-context' in results:
        gate_input={}
        for r in rows+gated:
            first=classical[r['id']].get('lambdarank'); second=results['cross-context'][r['id']].get('cross-context')
            gate_input[r['id']]={}
            if first is not None and second is not None:
                ordered=[sorted(range(len(vec)),key=lambda i:vec[i],reverse=True) for vec in (first,second)]
                gate_input[r['id']]['rank-cross']=[sum(1/(1+seq.index(i)) for seq in ordered)/2 for i in range(len(first))]
        gate,stats=fit_gates(gated,gate_input,['rank-cross'])
        predictions['rank-cross']=make_predictions(rows,gate_input,'rank-cross',gate['rank-cross'],.88,'fallback')
        numbers['rank-cross']={'calibration':stats,'rank':rank_quality(rows,gate_input,'rank-cross')}
    return numbers


def summary(m):
    return {k:m[k] for k in ('direct','correct','wrong','hold','precision','recall','retained','lost','new_errors')}


def evaluate():
    locked=read_frozen(LOCK); cfg=locked['data']
    checks={'weights':(WEIGHTS,cfg['weights']),'g_features':(OUT/'g-features.joblib',cfg['g_features']),
            'training_data':(OUT/'development-data.joblib',cfg['training_data'])}
    checks.update({n:(Path(__file__).with_name(n),v) for n,v in cfg['source'].items()})
    if panel()['sha256']!=cfg['panel'] or any(sha_file(path)!=expected for path,expected in checks.values()):
        raise ValueError('Frozen configuration changed')
    rows=final_rows(); d=training_rows()
    calibration=d['A']+d['C']
    state=joblib.load(WEIGHTS)
    scored,timing=score(state['rankers'],rows)
    options={cfg['selected']:cfg['options'][cfg['selected']]} if cfg['selected'] in cfg['options'] else {}
    options.update({v:cfg['options'][v] for v in cfg['defaults'].values()})
    predictions=benchmark(rows,scored,options,state['gates'])
    all_scores,_=score(state['rankers'],rows+calibration)
    neural=neural_before_after(cfg,rows,calibration,all_scores,predictions)
    stats={n:evaluate_choices(rows,prediction) for n,prediction in predictions.items()}
    winner=cfg['selected']; base=stats['frozen-reference']['metrics']; outcome=stats[winner]['metrics']
    write(OUT/'independent-g.json',{'selected':winner,'lock':locked['sha256'],'results':stats,'inference_by_classical_model':timing,
         'rank_quality':{n:rank_quality(rows,scored,n) for n in (*state['rankers'],'ensemble')},'neural':neural,
         'columns':[{'id':r['id'],'header':r['header'],'scope':r['scope'],'group':r['group'],'state':r['state'],'gold':r['gold'],
                     'before':r['base'].primary,'after':p.primary,'review':p.review,'semantic_only':r['meaning']}
                    for r,p in zip(rows,predictions[winner],strict=True)]})
    print('Independent G',winner,'baseline',summary(base),'new',summary(outcome),flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage',choices=('prepare','development','lock','evaluate'))
    with threadpool_limits(limits=2):
        {'prepare':prepare,'development':develop,'lock':lock,'evaluate':evaluate}[cli.parse_args().stage]()

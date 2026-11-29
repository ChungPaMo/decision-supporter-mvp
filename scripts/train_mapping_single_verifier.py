"""Train a file-local candidate verifier on observed relations and OOF mistakes."""

import argparse
from collections import Counter
from decimal import localcontext
from hashlib import sha256
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import GroupKFold

from evaluate_mapping_literature import score
from evaluate_mapping_low_cost_hybrid import split
from freeze_mapping_routing import file_sha
from mapping_classifier_corpus import DIRECT
from mapping_fixed_h_oof import development_rows
from mapping_literature_evidence import direct_decisions
from mapping_solar_study_budget import read_json, store_new
from optimize_mapping_single_document import OUT_OPT, STOCK, freeze, numbers, records, stock_relation
from train_mapping_literature import observable
from train_mapping_target_optimization import feature_matrix, teacher_examples


ROOT = OUT_OPT/'local-verifier'
PARAMETERS = {'max_iter':145,'max_leaf_nodes':20,'min_samples_leaf':18,'learning_rate':.09,
              'l2_regularization':.8,'random_state':261127}


def partitions(samples):
    values = [str(value).strip().casefold() for value in samples]
    if not values or any(not v or v=='none' for v in values):
        return ()
    codes = {}
    return tuple(codes.setdefault(v,len(codes)) for v in values)


def exact_features(rows):
    results = {}
    for indices in split(rows).values():
        samples = [rows[i]['sample'] for i in indices]
        parts = [partitions(v) for v in samples]
        numeric = [numbers(v) for v in samples]
        stock = stock_relation([rows[i] for i in indices]) if rows[indices[0]]['scope']=='inventory' else None
        with localcontext() as ctx:
            ctx.prec = 40
            for pos,i in enumerate(indices):
                own = parts[pos]
                clusters = len(set(own))
                peers = [p for j,p in enumerate(parts) if j!=pos and p and len(p)==len(own)]
                run_share = sum(a==b for a,b in zip(own,own[1:]))/max(1,len(own)-1)
                repeated_block = 1<clusters<len(own) and clusters==1+sum(a!=b for a,b in zip(own,own[1:]))
                scaled = [sum(y==k*x for x,y,k in zip(numeric[pos],p,r,strict=True))
                          for r in numeric for p in numeric if numeric[pos] and len(p)==len(r)==len(numeric[pos])
                          and r!=numeric[pos] and p!=r and p!=numeric[pos]
                          and all(k>=1 and k==k.to_integral_value() for k in r)]
                results[i] = (float(bool(own)),clusters/max(1,len(own)),run_share,float(repeated_block),
                              sum(p==own for p in peers)/max(1,len(peers)),
                              float(stock is not None and stock[0]==pos),
                              float(stock is not None and pos in stock[1:]),
                              max(scaled,default=0)/max(1,len(own)))
    return results


def matrix(rows):
    keys,_,features = feature_matrix(rows)
    observed = exact_features(rows)
    contextual = np.column_stack((features,np.asarray([observed[i] for i,_ in keys],dtype=np.float32)))
    return keys,features,contextual


def candidate_labels(rows,keys):
    return np.asarray([field==(rows[i]['gold'] if rows[i]['state']==DIRECT else rows[i]['state'])
                       for i,field in keys])


def maps(keys,values,count):
    result = [{} for _ in range(count)]
    for (i,f),p in zip(keys,values,strict=True):
        result[i][f] = float(p)
    return result


def fit(inputs,labels,weights):
    return HistGradientBoostingClassifier(**PARAMETERS).fit(inputs,labels,sample_weight=weights)


def train(root):
    freeze()
    root.mkdir()
    dev = development_rows()
    teachers,g,verified,rejected = teacher_examples()
    rows = dev+teachers
    digests = {observable(r) for r in rows}
    keys,plain,context = matrix(rows)
    y = candidate_labels(rows,keys)
    weights = np.where(y,2.,1.)
    start = perf_counter()
    folds, hard = [], set()
    dev_domain = [r['oof_group'] for r in dev]
    positions = np.asarray([i for i,_ in keys])
    for a,b in GroupKFold(3).split(dev,groups=dev_domain):
        if {dev_domain[i] for i in a} & {dev_domain[i] for i in b}:
            raise ValueError('A form family crossed the verification fold')
        train = np.flatnonzero(np.isin(positions,a))
        held = np.flatnonzero(np.isin(positions,b))
        posterior = fit(context[train],y[train],weights[train]).predict_proba(context[held])[:,1]
        by_source = {}
        for j,value in zip(held,posterior,strict=True):
            i,_ = keys[j]
            by_source.setdefault(i,[]).append((value,j))
        mistakes = {j for candidates in by_source.values()
                    for value,j in sorted(candidates,reverse=True)[:2] if not y[j] and value>=.30}
        hard.update(mistakes)
        folds.append({'families':len({dev_domain[i] for i in b}),'columns':len(b),
                      'top1':sum(y[max(v)[1]] for v in by_source.values()).item(),
                      'mined_hard_negatives':len(mistakes)})
    elapsed = perf_counter()-start
    variants = {}
    for name,inputs in (('typed-control',plain),('exact-relations',context),('oof-hard-negative',context)):
        keep = weights.copy()
        if name=='oof-hard-negative':
            for j,(i,f) in enumerate(keys):
                candidate = rows[i]['id'],f
                if j in hard or candidate in rejected:
                    keep[j] *= 1.75
                elif candidate in verified:
                    keep[j] *= 1.35
        before = perf_counter()
        model = fit(inputs,y,keep)
        path = root/(name+'.joblib')
        with path.open('xb') as stream:
            joblib.dump(model,stream,compress=3)
        variants[name] = (model,{'seconds':perf_counter()-before,'sha':file_sha(path),'bytes':path.stat().st_size})
    g_keys,g_plain,g_context = matrix(g)
    trial = []
    for name,(model,_) in variants.items():
        posterior = maps(g_keys,model.predict_proba(g_plain if name=='typed-control' else g_context)[:,1],len(g))
        for floor in (.60,.75,.85,.92,.97):
            result = score(g,direct_decisions(g,posterior,floor),[None]*len(g))
            trial.append({'variant':name,'floor':floor,'correct':result['correct'],'wrong':result['wrong']})
    selected = max(trial,key=lambda t:(t['correct']-4*t['wrong'],t['correct'],t['floor']))
    for panel in ('H','I'):
        _,held,_,_,_,_ = records(panel)
        if digests & {observable(r) for r in held}:
            raise ValueError('Model observations overlap evaluation data')
        before = perf_counter()
        h_keys,h_plain,h_context = matrix(held)
        outputs = {name:maps(h_keys,model.predict_proba(h_plain if name=='typed-control' else h_context)[:,1],len(held))
                   for name,(model,_) in variants.items()}
        store_new(root/(panel+'.json'),{'ids':[r['id'] for r in held],'scores':outputs,
                                       'seconds':perf_counter()-before})
    store_new(root/'training.json',{'models':{name:info for name,(_,info) in variants.items()},
          'parameters':PARAMETERS,'columns':len(rows),'candidate_pairs':len(keys),'positive_pairs':int(y.sum()),
          'roles':dict(Counter(r['gold'] if r['state']==DIRECT else r['state'] for r in rows)),
          'training_observation_sha256':sha256(''.join(sorted(digests)).encode()).hexdigest(),
          'folds':folds,'oof_seconds':elapsed,'selection':selected,'calibration_columns':len(g),'g_trials':trial,
          'verified_teacher_pairs':len(verified),'rejected_teacher_pairs':len(rejected)})
    print('fit',len(rows),len(keys),'G',selected,'folds',folds,flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--name',default=ROOT.name)
    args = parser.parse_args()
    if args.name!=Path(args.name).name or args.name in ('','.','..'):
        parser.error('Choose a new artifact directory name without a path')
    train(OUT_OPT/args.name)


if __name__=='__main__':
    main()

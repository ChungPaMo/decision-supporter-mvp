"""Replay the frozen benchmark, fit local recovery, and validate on held-out families."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from time import perf_counter

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from evaluate_mapping_hold_optimize import (
    OUT as OLD, attach_truth, can_promote, choose, development_folds, metrics, prior_lock, records, sha_file,
)
from evaluate_mapping_hold_reset import aggregate, panel_columns, read_frozen, read_json
from evaluate_mapping_research import write
from mapping_classifier_corpus import DIRECT, UNKNOWN
from mapping_generalization_data import freeze
from mapping_hold_final_panel import OUT, panel, prepare, previous_panel
from mapping_hold_final_policy import eligible, enrichment, is_human, policy, relative_winner
from mapping_hold_optimize_policy import MODELS
from mapping_hold_reset_data import make_panel
from mapping_hold_resume_confirmation import panel as panel_d
from mapping_hold_resume_data import frozen_panel as panel_c
from mapping_hold_resume_policy import header, table_groups
from mapping_training_common import NONE, RunClock


LOCK = OUT/'final-policy.json'
FILES = ('evaluate_mapping_hold_final.py','mapping_hold_final_policy.py','mapping_hold_final_panel.py')


def source_hashes():
    return {name:sha_file(Path(__file__).with_name(name)) for name in FILES}


def baseline():
    current = read_frozen(OLD/'policy-lock.json')
    if current['sha256'] != '282a572d69365ce61f940c1a10b53f8887e77be9ee82f609237205b9b511b389':
        raise ValueError('Unexpected previous policy')
    info = current['data']
    if sha_file(OLD/'external-features.joblib')!=info['features_sha256']:
        raise ValueError('Previous features changed')
    paths = list(p for p in OLD.rglob('*') if p.is_file())
    paths += [Path('scripts')/name for name in info['source_sha256']]
    paths += [Path('.artifacts/mapping-research/hold-redefinition/hgb-compact.joblib'),
              Path('.artifacts/mapping-research/classifier-corpus/scored.joblib')]
    manifest = {'policy':current['sha256'],'baseline_method':info['method'],
                'files':{p.as_posix():sha_file(p) for p in sorted(paths)}}
    freeze(manifest,OUT/'rollback-manifest.json')
    return info,prior_lock()


def build(cases,old,archive,bookmarks=None):
    rows = records(cases,archive)
    if bookmarks is not None:
        attach_truth(rows,cases,bookmarks)
    groups = table_groups(cases)
    for c,item in zip(cases,rows,strict=True):
        prior,meaning = choose(item,c.scope,old['configurations'][old['method']],old['thresholds'])
        item['previous'] = prior
        item['previous_semantic'] = meaning
        item['old'] = prior
        if c.record is not None:
            peers = groups[c.identifier.rsplit(':',1)[0]]
            item['candidates'] = enrichment(c,item,peers)
    return rows


def training(cases,items):
    x,y,w=[],[],[]
    hard = 0
    synthetic = 0
    for c,item in zip(cases,items,strict=True):
        if c.state==UNKNOWN:
            continue
        prior = item['previous']
        for candidate in item['candidates']:
            label = c.state==DIRECT and c.field==candidate['field']
            difficult = not label and (candidate['veto'] or candidate['field'] in prior.review[:2] or candidate['new_role'])
            hard += bool(difficult)
            x.append(candidate['features']); y.append(label)
            weight = 1.45 if prior.primary is None else 1.0
            w.append(weight*(2.2 if difficult else 1))
            if label and synthetic<144 and candidate['field'] in ('item_id','component_id','product_id','bom_id'):
                # Counterfactual hard negative with an explicit personnel role and identical
                # shape/context/archived scores. The input role overrides those confounders.
                clone = candidate['features'].copy()
                clone[-11],clone[-10],clone[-9],clone[-8],clone[-1] = 1.,1.,0.,0.,0.
                x.append(clone); y.append(False); w.append(2.2)
                synthetic += 1
    matrix,target,weights = np.asarray(x),np.asarray(y),np.asarray(w)
    configs = {}
    for value in (.22,.65,1.8):
        configs[f'lr-{value}'] = make_pipeline(StandardScaler(),LogisticRegression(C=value,max_iter=400,class_weight='balanced'))
    for leaves,iters,samples in ((7,70,20),(11,110,16),(19,145,12)):
        configs[f'hgb-{leaves}'] = HistGradientBoostingClassifier(max_leaf_nodes=leaves,max_iter=iters,
                 min_samples_leaf=samples,l2_regularization=3.,class_weight='balanced',random_state=112626)
    info = {'train_columns':len(cases),'pairs':len(y),'positives':int(target.sum()),'hard_negatives':hard,
            'synthetic_personnel_negatives':synthetic,'models':{}}
    for name,model in configs.items():
        clock = RunClock()
        kwargs = {'logisticregression__sample_weight':weights} if name.startswith('lr-') else {'sample_weight':weights}
        model.fit(matrix,target,**kwargs)
        time = clock.finish()
        path = OUT/(name+'.joblib')
        joblib.dump(model,path,compress=3)
        info['models'][name] = time|{'size':path.stat().st_size,'sha256':sha_file(path)}
    write(OUT/'training.json',info)
    return configs,info


def add_model_scores(items,models):
    candidates = [opt for item in items if not item['previous'].primary for opt in item['candidates']]
    if not candidates:
        return
    x = np.asarray([opt['features'] for opt in candidates])
    for key, model in models.items():
        for opt, score in zip(candidates,model.predict_proba(x)[:,1],strict=True):
            opt[key] = float(score)
    for opt in candidates:
        opt['ensemble'] = (opt['lr-0.65']+opt['hgb-11']+opt['hgb-19'])/3


def calibrate(cases,items):
    groups = defaultdict(list)
    for c,item in zip(cases,items,strict=True):
        options = [p for p in eligible(item) if p['role'] and p['role'].strength>=4 and p['field'] in item['previous'].review]
        winner,gap = relative_winner(options,lambda o:o['relative']+o['role'].strength/10)
        if winner and gap>=.06:
            observed = winner['relative'],winner['field']==c.field
            groups[c.scope].append(observed)
            groups[c.scope+':'+winner['field']].append(observed)
    outcome = {}
    for field, samples in groups.items():
        valid = []
        for cutoff in (-.80,-.60,-.40,-.20,0.,.15,.30):
            labels = [hit for score,hit in samples if score>=cutoff]
            if len(labels)>=6 and sum(labels)/len(labels)>=.97:
                valid.append((len(labels),cutoff))
        if valid:
            outcome[field] = max(valid)[1]
    return outcome


def grid(models):
    options = {'baseline':{'kind':'baseline'},'personnel-veto':{'kind':'veto'}}
    for score in (6,7,8):
        options[f'context-{score}']={'kind':'context','role':score}
    for scope in ('scope','field'):
        for a in (-.10,0.,.10):
            for g in (.06,.12):
                options[f'relative-{scope}-{a}-{g}']={'kind':'relative-'+scope,'adjustment':a,'gap':g}
    for name in (*models,'ensemble'):
        for cutoff in (.66,.78,.88,.94):
            for gap in (.06,.16):
                spec = {'model':name,'score':cutoff,'gap':gap,'support':2,'role':7}
                options[f'{name}-{cutoff}-{gap}']={'kind':'learned'}|spec
                options[f'hybrid-{name}-{cutoff}-{gap}']={'kind':'hybrid'}|spec
    return options


def outcome(cases,items,config,cuts):
    clock=perf_counter()
    decisions,meaning = zip(*(policy(row,c.scope,config,cuts) for c,row in zip(cases,items,strict=True)),strict=True)
    elapsed=perf_counter()-clock
    return metrics(cases,items,decisions,meaning)|{'policy_seconds':elapsed},decisions,meaning


def audit(cases,items):
    failures=[]
    groups=table_groups(cases)
    for c,item in zip(cases,items,strict=True):
        current = item['previous']
        if (c.state!=DIRECT or current.primary) and (not current.primary or current.primary==c.field):
            continue
        score_book={}
        for model in MODELS:
            vector=c.scores[model]
            order=np.argsort(-vector,kind='stable')
            score_book[model]={'no_map':float(vector[c.record['fields'].index(NONE)]),'candidates':[
                {'target':c.record['fields'][i],'score':float(vector[i]),'raw_rank':pos+1} for pos,i in enumerate(order)]}
        official=next((v for v in item['candidates'] if v['field']==c.field),None)
        explanation=(('personnel-vs-item' if is_human(header(c)) else 'wrong-existing-role') if current.primary else
                     ('unconfirmed-format' if not official or not can_promote(official,item) else
                      'legacy-veto-vs-document-relationship' if official['legacy_veto'] else
                      {'bom_id':'document-identity-needs-parent-alignment','product_id':'finished-item-role-conflict',
                       'component_id':'child-role-competes-with-assembly','base_qty':'constant-basis-needs-row-group',
                       'on_hand_qty':'physical-inventory-evidence-missing','line_no':'sequence-role-not-recognized',
                       'qty_per':'quantity-per-basis-wording','unit':'component-unit-role-not-recognized',
                       'valid_to':'end-of-validity-wording'}.get(c.field,'explicit-role-evidence-missing')))
        failures.append({'id':c.identifier,'header':header(c),'scope':c.scope,'gold':c.field,'previous':current.primary,
                         'reason':explanation,'source_values':c.record['aligned'][:14],'types':item.get('types',[])[:14],
                         'neighbors':[{'header':header(peer),'values':peer.record['aligned'][:8]} for peer in
                                      groups[c.identifier.rsplit(':',1)[0]] if peer is not c],
                         'review_rank':1+current.review.index(c.field) if c.field in current.review else None,
                         'raw_rank':1+current.raw.index(c.field) if c.field in current.raw else None,
                         'model_scores':score_book,'guard':dict(zip(c.record['fields'],c.record['guard'],strict=True)),
                         'role_checks':{v['field']:{'relative':v['relative'],'votes':v['support'],'prior_veto':v['legacy_veto'],
                                                   'row_relation':v['row_relation']} for v in item['candidates']},
                         'role_evidence':{v['field']:v['role'].__dict__ for v in item['candidates'] if v['role']}})
    assert len(failures)==17 and sum(r['previous'] is None for r in failures)==16
    write(OUT/'e-all-17-errors.json',failures)


def select(trials):
    baseline_metrics = trials['baseline']
    candidates = []
    for name,feeds in trials.items():
        if all(m['lost']==0 and m['wrong_total']<=baseline_metrics[fold]['wrong_total'] and
               m['normal_hold']>=baseline_metrics[fold]['normal_hold'] for fold,m in feeds.items()):
            if feeds['E']['precision']>=.98:
                candidates.append(name)
    if not candidates:
        return 'baseline'
    return max(candidates,key=lambda k:(trials[k]['E']['correct'],-trials[k]['E']['wrong_total'],
                                        k.startswith('context-'),trials[k]['C']['correct']))


def development():
    old,archive = baseline()
    saved=panel()
    folds,extra=development_folds()
    e=previous_panel()['data']
    folds['E']=panel_columns(e,joblib.load(OLD/'external-features.joblib'),'retired-e')
    sources={'A':make_panel(),'B':make_panel('validation'),'C':panel_c()['data'],'D':panel_d()['data'],'E':e}
    rows={name:build(cases,old,archive,sources.get(name)) for name,cases in folds.items()}
    preserved=aggregate(folds['E'],[r['previous'] for r in rows['E']])
    assert tuple(preserved[k] for k in ('correct','wrong_total','excess_hold'))==(99,1,16)
    freeze({name:[{'id':c.identifier,'primary':r['previous'].primary,'review':r['previous'].review,
                   'raw':r['previous'].raw,'semantic':r['previous_semantic']} for c,r in zip(cases,rows[name],strict=True)]
            for name,cases in folds.items()},OUT/'rollback-predictions.json')
    audit(folds['E'],rows['E'])
    train=[(c,r) for c,r in zip(folds['original'],rows['original'],strict=True) if c.partition=='train']
    train.extend(zip(extra,build(extra,old,archive),strict=True))
    for name in ('A','B','D'):
        train.extend(zip(folds[name],rows[name],strict=True))
    # Add the observed error as a negative without training on other E answers.
    train.extend((c,r) for c,r in zip(folds['E'],rows['E'],strict=True) if r['previous'].primary and
                 r['previous'].primary!=c.field and c.record and is_human(header(c)))
    cases,items=zip(*train,strict=True)
    models,training_info=training(cases,items)
    cuts=calibrate(folds['C'],rows['C'])
    for group in rows.values():
        add_model_scores(group,models)
    methods=grid(models)
    trials={name:{fold:outcome(cases,rows[fold],settings,cuts)[0] for fold,cases in folds.items()}
            for name,settings in methods.items()}
    winner=select(trials)
    write(OUT/'development.json',{'methods':trials,'proposed':winner,'calibrated':cuts})
    headings=sorted({header(c).casefold().strip() for cohort in (*folds.values(),extra) for c in cohort if c.record})
    headings_hash=freeze(headings,OUT/'development-headers.json')
    candidate={'policy':winner,'configs':methods,'source':source_hashes(),'thresholds':cuts,'data_sha256':saved['sha256'],
               'development_headers_sha256':headings_hash,
               'features_sha256':sha_file(OUT/'unseen-features.joblib'),'rollback_policy':
               read_frozen(OUT/'rollback-manifest.json')['sha256'],'weights':{k:x['sha256'] for k,x in training_info['models'].items()}}
    write(OUT/'policy-proposal.json',candidate)
    print('Proposed',winner,'E',compact(trials[winner]['E']),flush=True)


def lock():
    proposal=read_json(OUT/'policy-proposal.json')
    if source_hashes()!=proposal['source']:
        raise ValueError('Study code changed since development')
    print('Frozen',proposal['policy'],freeze(proposal,LOCK),flush=True)


def wilson(hits,total):
    if not total:
        return None
    p,z=hits/total,1.95996398454
    denominator=1+z*z/total
    center=(p+z*z/(2*total))/denominator
    span=z*((p*(1-p)+z*z/(4*total))/total)**.5/denominator
    return [max(0.,center-span),min(1.,center+span)]


def intervals(cases,choices,labels):
    families=defaultdict(lambda:Counter())
    for c,d,label in zip(cases,choices,labels,strict=True):
        row=families[label]
        row['correct']+=c.state==DIRECT and c.field==d.primary
        row['direct']+=c.state==DIRECT
        row['recommendations']+=bool(d.primary)
    group=list(families.values())
    rng=Random(112626)
    p,r=[],[]
    for _ in range(2500):
        selected=rng.choices(group,k=len(group))
        hits=sum(row['correct'] for row in selected)
        predicted=sum(row['recommendations'] for row in selected)
        direct=sum(row['direct'] for row in selected)
        if predicted:
            p.append(hits/predicted)
        if direct:
            r.append(hits/direct)
    hits=sum(row['correct'] for row in group)
    return {'precision_wilson':wilson(hits,sum(row['recommendations'] for row in group)),
            'recall_wilson':wilson(hits,sum(row['direct'] for row in group)),
            'precision_family_bootstrap':np.quantile(p,[.025,.975]).tolist() if p else None,
            'recall_family_bootstrap':np.quantile(r,[.025,.975]).tolist() if r else None,'families':len(group)}


def compact(m):
    return {k:m[k] for k in ('direct','correct','wrong_total','excess_hold','normal_hold','precision','recall','lost','new_errors','semantic_correct','native_gold')}


def independent():
    locked=read_frozen(LOCK)
    cfg=locked['data']; saved=panel(); path=OUT/'unseen-features.joblib'
    old,archive=baseline()
    if source_hashes()!=cfg['source'] or saved['sha256']!=cfg['data_sha256'] or sha_file(path)!=cfg['features_sha256']:
        raise ValueError('Independent inputs changed')
    models={}
    for name,digest in cfg['weights'].items():
        model=OUT/(name+'.joblib')
        if sha_file(model)!=digest:
            raise ValueError('Frozen recovery model changed')
        models[name]=joblib.load(model)
    cases=panel_columns(saved['data'],joblib.load(path),'independent-F')
    clock=RunClock()
    rows=build(cases,old,archive,saved['data'])
    context_time=clock.finish()
    clock=RunClock()
    add_model_scores(rows,models)
    model_time=clock.finish()
    table={name:outcome(cases,rows,opt,cfg['thresholds']) for name,opt in cfg['configs'].items()}
    families={d['family']:d for d in saved['data']}
    labels=[families[c.identifier.rsplit(':',1)[0]] for c in cases]
    selected=cfg['policy']
    chosen=['baseline',selected] if selected!='baseline' else ['baseline']
    slices=defaultdict(list)
    headings=read_frozen(OUT/'development-headers.json')
    if headings['sha256']!=cfg['development_headers_sha256']:
        raise ValueError('Development header manifest changed')
    old_headers=set(headings['data'])
    for i,(c,doc) in enumerate(zip(cases,labels,strict=True)):
        slices['scope:'+c.scope].append(i)
        slices['family:'+doc['source_family']].append(i)
        slices['scenario:'+doc['scenario']].append(i)
        if c.field:
            slices['field:'+c.scope+':'+c.field].append(i)
        if c.record:
            text=header(c)
            if text.casefold().strip() not in old_headers:
                slices['header:unseen-vs-development'].append(i)
            if any('\uac00'<=ch<='\ud7a3' for ch in text) and any('a'<=ch<='z' for ch in text.casefold()):
                slices['language:mixed-ko-en'].append(i)
            if is_human(text):
                slices['role:personnel'].append(i)
    details={key:{n:metrics([cases[i] for i in indexes],[rows[i] for i in indexes],
                         [table[n][1][i] for i in indexes],[table[n][2][i] for i in indexes]) for n in chosen}
             for key,indexes in slices.items()}
    pred=table[selected][1]
    hashes=[label['source_family'] for label in labels]
    result={'selected':selected,'policy_sha256':locked['sha256'],'variants':{n:t[0] for n,t in table.items()},'slices':details,
            'intervals':{n:intervals(cases,table[n][1],hashes) for n in chosen},
            'resources':{'shared_features_and_context':context_time,'all_six_models_scoring':model_time},
            'predictions':[{'id':c.identifier,'field':c.field,'state':c.state,'after':d.primary,'origin':d.source,
                            'semantic':sem,'previous':row['previous'].primary,'candidates':d.review}
                           for c,row,d,sem in zip(cases,rows,pred,table[selected][2],strict=True)]}
    write(OUT/'independent-results.json',result)
    print('Independent',selected,'old',compact(table['baseline'][0]),'new',compact(table[selected][0]),flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage',choices=('prepare','development','lock','evaluate'))
    with threadpool_limits(limits=2):
        {'prepare':prepare,'development':development,'lock':lock,'evaluate':independent}[cli.parse_args().stage]()

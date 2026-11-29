"""Disentangle ranking from no-match decisions after observing the first corpus comparison."""
from collections import Counter, defaultdict

import joblib
import numpy as np
from lightgbm import LGBMRanker
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from evaluate_mapping_classifier_corpus import SCOPES, predict_ranks, predictor, train_rows
from evaluate_mapping_research import write
from evaluate_mapping_training import normalized
from mapping_classifier_corpus import DIRECT, OUT, SEED
from mapping_classifier_neural import gate
from mapping_classifier_workflow import semantic_structure
from mapping_generalization_data import freeze
from mapping_training_common import NONE, RunClock, hash_file


def ranked_native(row,values):
    return [row['fields'][int(i)] for i in np.argsort(-values,kind='stable')
            if row['fields'][int(i)]!=NONE and row['allowed'][int(i)]]


def head_fit(train):
    direct=[(r,x) for r,x in train if r['gold']]
    model=LGBMRanker(objective='lambdarank',n_estimators=80,max_depth=4,learning_rate=.045,
                     min_child_samples=10,verbosity=-1,n_jobs=2,random_state=3120)
    model.fit(np.concatenate([x[:-1] for _,x in direct]),
              np.concatenate([np.array([int(f==r['gold']) for f in r['fields'][:-1]]) for r,_ in direct]),
              group=[len(x)-1 for _,x in direct])
    return model,len(direct)


def app_features(row,x):
    values=x[:-1]
    valid=np.asarray(row['allowed'][:-1],dtype=bool)
    valid_values=values[valid]
    local=valid_values if len(valid_values) else values
    return np.concatenate((local[:,:12].max(axis=0),[valid.mean(),float(len(row['samples'])>2)]))


def stack_input(row,prior,head,x):
    return np.stack((normalized(prior)[:-1],normalized(head),x[:-1,1],x[:-1,5],
                     np.asarray(row['allowed'][:-1],dtype=float)),axis=1)


def view_stack(entity,scene,refs,ranker):
    grouped=[]
    labels=[]
    from hashlib import sha256
    for ref in refs:
        if ref['seed']==SEED or ref['partition']!='development':
            continue
        if int(sha256(ref['file'].encode()).hexdigest()[:8],16)%2:
            continue
        key=ref['view_keys'].get('reference')
        if key not in scene:
            continue
        block=scene[key]
        truth={c['col']:c['target'].split('.')[1] for c in ref['columns']
               if c['state']==DIRECT and c['target'].startswith(entity+'.')}
        for i,(r,x) in enumerate(zip(block['rows'],block['matrix'],strict=True)):
            if r['physical'] not in truth:
                continue
            head=predictor(ranker,[x[:-1]])[0]
            grouped.append(stack_input(r,block['scores']['latest-model'][i],head,x))
            labels.extend(int(f==truth[r['physical']]) for f in r['fields'][:-1])
    if not grouped:
        return None,0
    return LogisticRegression(C=.6,max_iter=300).fit(np.concatenate(grouped),labels),len(grouped)


def evaluate(refs,views,blocks,enabled):
    telemetry={}
    dashboards=defaultdict(Counter)
    predictions={}
    for scope,scene in blocks.items():
        timer=RunClock()
        training=train_rows(refs,blocks,scope,'train',True)
        head,positives=head_fit(training)
        app=LogisticRegression(C=.6,max_iter=350,class_weight='balanced').fit(
            [app_features(r,x) for r,x in training],[bool(r['gold']) for r,_ in training])
        learner,trained_stack=view_stack(scope,scene,refs,head)
        path=OUT/f'{scope}-decomposed.joblib'
        joblib.dump((head,app,learner),path,compress=3)
        telemetry[scope]={'learn_columns':len(training),'positive_columns':positives,'stack_columns':trained_stack,
                          'sha256':hash_file(path),**timer.finish()}
        keys={r['view_keys'].get('reference') for r in refs if r['seed']!=SEED}
        for key in keys:
            block=scene.get(key)
            if not block or not block['rows']:
                continue
            rows=block['rows']
            head_scores=predictor(head,[x[:-1] for x in block['matrix']])
            inputs=[app_features(r,x) for r,x in zip(rows,block['matrix'],strict=True)]
            probs=app.predict_proba(inputs)[:,1]
            hierarchical=semantic_structure(views[key])=='BOM_HIERARCHY'
            for i,(r,x,alt,prob) in enumerate(zip(rows,block['matrix'],head_scores,probs,strict=True)):
                prior=block['scores']['latest-model'][i]
                latest=predict_ranks(r,prior)[0]
                lexical=block['exact'].get(r['physical'],[])
                review=ranked_native(r,np.append(alt,-100.))
                composed=.7*normalized(prior)[:-1]+.3*normalized(alt)
                if learner is not None:
                    comp=learner.predict_proba(stack_input(r,prior,alt,x))[:,1]
                    composed=.65*normalized(prior)[:-1]+.35*normalized(comp)
                composed=ranked_native(r,np.append(composed,-100.))
                tables=enabled.get(key)==scope
                # A nested row alone cannot supply a trustworthy parent, scoped
                # line order, component type, or basis quantity. Preserve those
                # in conversion review; verify identifier/unit with two scorers.
                overlap=[f for f in latest if f in lexical and f in ('component_id','unit')]
                if hierarchical and scope=='bom':
                    safety=overlap
                else:
                    safety=composed[:3] if tables and prob>=.56 else []
                proposals={
                    'latest':latest,'rank-only-review':review[:3],
                    'separated-scope':composed[:3] if tables and prob>=.56 else [],
                    'hierarchy-review-gate':safety,
                }
                predictions[scope,key,r['physical']]=(proposals,review)
    details=[]
    for ref in refs:
        if ref['seed']==SEED:
            continue
        key=ref['view_keys'].get('reference')
        for col in ref['columns']:
            trace={}
            for scope in SCOPES:
                p,review=predictions.get((scope,key,col['col']),({},[]))
                gold=col['target'].split('.')[1] if col['state']==DIRECT and col['target'].startswith(scope+'.') else None
                for method in ('latest','rank-only-review','separated-scope','hierarchy-review-gate'):
                    choices=p.get(method,[])
                    for group in ('all',ref['partition'],'template:'+ref['template']):
                        m=dashboards['|'.join((scope,group,method))]
                        if gold:
                            m['direct']+=1
                            m['top1']+=gold in choices[:1]
                            m['top3']+=gold in choices[:3]
                            m['empty']+=not choices
                            m['review_top3']+=gold in review[:3]
                        else:
                            state=col['state'].casefold() if col['state']!=DIRECT else 'other_scope'
                            m[state]+=1
                            m[state+'_shown']+=bool(choices)
                trace[scope]={'shown':p,'review':review}
            details.append({'case':ref['case'],'file':ref['file'],'column':col,'predictions':trace})
    write(OUT/'refinement-columns.json',details)
    return {'methods':dashboards,'training':telemetry,
            'observed_corpus':True,'adoption':'review analysis only; independent template validation pending'}


def run():
    views,refs,blocks=joblib.load(OUT/'scored.joblib')
    enabled=gate(views,refs)
    result=evaluate(refs,views,blocks,enabled)
    result['policy_sha256']=freeze({'methods':['latest','rank-only-review','separated-scope','hierarchy-review-gate'],
                                   'models':{k:v['sha256'] for k,v in result['training'].items()},
                                   'applicability_cutoff':.56,'after_first_corpus_observation':True},OUT/'refinement-policy.json')
    write(OUT/'refinement-results.json',result)
    print(result['methods']['bom|final|hierarchy-review-gate'],flush=True)


if __name__=='__main__':
    with threadpool_limits(limits=2):
        run()

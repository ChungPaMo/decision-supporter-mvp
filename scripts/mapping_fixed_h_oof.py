"""Out-of-family base predictions and candidate-level stacking for the fixed benchmark."""
from collections import Counter, defaultdict
from itertools import combinations
import json
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
from catboost import CatBoostClassifier
from lightgbm import LGBMRanker
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from evaluate_mapping_fixed_h import ART as PRIOR, CORE
from evaluate_mapping_solar_study import G_ROOT, final_rows, read_frozen, sha_file
from mapping_classifier_corpus import DIRECT, UNKNOWN
from mapping_fixed_h_models import (FIELD_CODE, NONE, Candidates, doc_groups, estimates, learn,
                                     make_candidates, truth, numeric, profile)
from mapping_hybrid_local import allowed
from mapping_research_features import CATALOG
from mapping_solar_study_budget import OUT, store_new


ART=OUT/'fixed-h-oof-v2'
BASES={'column':(False,'point'),'context':(True,'point'),'rank':(True,'rank')}
RELATIONS=(('product_id','component_id'),('bom_id','product_id'),('bom_id','bom_version'),
           ('product_id','qty_per'),('product_id','base_qty'),('base_qty','qty_per'),
           ('product_id','unit'),('component_id','unit'),('qty_per','scrap_rate'))


def development_rows():
    data=joblib.load(G_ROOT/'development-data.joblib')
    originals=Path('.artifacts/mapping-research/classifier-corpus')
    lookup={}
    for name in ('original','new-seed'):
        catalog=read_frozen(originals/(name+'-catalog.json'))['data']
        lookup.update({d['key']:d['template'] for d in catalog})
    output=[]
    for cohort in CORE:
        for row in data[cohort]:
            if not row.get('header') or row['scope'] not in CATALOG or row['state']==UNKNOWN:
                continue
            key=row['id']
            group = 'lee/'+lookup[key.rsplit(':',2)[0]] if cohort.startswith('Lee-') else cohort+'/'+row['group']
            output.append(row|{'id':cohort+'/'+key,'oof_group':group})
    if len({row['id'] for row in output})!=len(output):
        raise ValueError('Repeated development column ID')
    return output


def slice_candidates(candidates, indexes):
    offsets=np.r_[0,np.cumsum(candidates.groups)]
    mask=[p for i in indexes for p in range(offsets[i],offsets[i+1])]
    groups=[candidates.groups[i] for i in indexes]
    return Candidates([j for j,n in enumerate(groups) for _ in range(n)],
                      [candidates.fields[k] for k in mask],candidates.features[mask],groups)


def fold_predictions(rows):
    """Refit each base learner inside the fold. Archived in-sample scores are never used."""
    pools={flag:make_candidates(rows,flag) for flag in (False,True)}
    families=[r['oof_group'] for r in rows]
    predictions={name:{} for name in (*BASES,'bom')}
    folds=[]
    for a,b in GroupKFold(n_splits=5).split(rows,groups=families):
        train=[rows[i] for i in a]
        left,right={families[i] for i in a},{families[i] for i in b}
        if left&right:
            raise ValueError('Template family leakage')
        for name,(flag,kind) in BASES.items():
            fit=learn(train,slice_candidates(pools[flag],a),kind)
            test=estimates(fit,slice_candidates(pools[flag],b))
            predictions[name].update({i:test[k] for k,i in enumerate(b)})
        bom_train=[i for i in a if rows[i]['scope']=='bom']
        bom_test=[i for i in b if rows[i]['scope']=='bom']
        fitted=learn([rows[i] for i in bom_train],slice_candidates(pools[True],bom_train),'rank')
        values=estimates(fitted,slice_candidates(pools[True],bom_test))
        predictions['bom'].update({i:values[j] for j,i in enumerate(bom_test)})
        predictions['bom'].update({i:predictions['rank'][i] for i in b if rows[i]['scope']!='bom'})
        folds.append({'training_columns':len(a),'held_columns':len(b),'held_families':sorted(right)})
    if any(set(s)!=set(range(len(rows))) for s in predictions.values()):
        raise ValueError('Incomplete OOF scores')
    return predictions,folds


def archived_base():
    audit=json.loads((PRIOR/'training.json').read_bytes())
    path=PRIOR/'new-local-models.joblib'
    if sha_file(path)!=audit['weights_sha256']:
        raise ValueError('Changed reference models')
    return joblib.load(path)


def original_scores(rows,state):
    models=state['candidates']
    pools={flag:make_candidates(rows,flag) for flag in (False,True)}
    scores={}
    for name,method in zip(BASES,('column-point','context-point','context-rank'),strict=True):
        model,flag,_,_=models[method]
        scores[name]=estimates(model,pools[flag])
    indices=[i for i,row in enumerate(rows) if row['scope']=='bom']
    m,_=state['bom']
    scores['bom']=dict(scores['rank'])
    for j,values in estimates(m,slice_candidates(pools[True],indices)).items():
        scores['bom'][indices[j]]=values
    return scores


def score_profile(values, field):
    raw=values[field]
    high=max(values.values())
    scale=max(high-min(values.values()),1e-6)
    return [(raw-values[NONE])/scale,(raw-high)/scale,
            sum(v>raw for v in values.values())/len(values),float(raw==high)]


def meta_candidates(rows, base):
    original=make_candidates(rows,False)
    vector=[]
    for i,field,features in zip(original.indexes,original.fields,original.features,strict=True):
        signals=[score_profile(values[i],field) for values in base.values()]
        vector.append([*FIELD_CODE[field],float(rows[i]['scope']=='bom'),*features[len(FIELD_CODE):],
                       *(v for one in signals for v in one),sum(x[-1] for x in signals),
                       sum(x[0]>0 for x in signals)])
    return Candidates(original.indexes,original.fields,np.asarray(vector),original.groups)


def fit_linear(x,y):
    return make_pipeline(StandardScaler(),LogisticRegression(C=.5,max_iter=380)).fit(x,y)


def fit_meta(rows,candidate):
    x,y=candidate.features,truth(rows,candidate)
    linear=fit_linear(x,y)
    trees=CatBoostClassifier(iterations=100,depth=4,learning_rate=.07,thread_count=2,random_seed=261126,
                              verbose=False,allow_writing_files=False).fit(x,y)
    ranker=LGBMRanker(n_estimators=75, num_leaves=19, learning_rate=.07,n_jobs=2,
                    verbosity=-1,random_state=261126).fit(x,y,group=candidate.groups)
    scope_models={}
    for scope in ('bom','inventory'):
        mask=np.array([rows[i]['scope']==scope for i in candidate.indexes])
        scope_models[scope]=fit_linear(x[mask],y[mask])
    field_models={}
    for f in sorted(set(candidate.fields)):
        mask=np.array([field==f for field in candidate.fields])
        positive=int(y[mask].sum())
        if positive>=12 and int(mask.sum())-positive>=12:
            field_models[f]=fit_linear(x[mask],y[mask])
    return {'stack-logit':linear,'stack-catboost':trees,'stack-rank':ranker,
            'scope-specialist':scope_models,'field-specialist':field_models}


def grouped_probabilities(rows,candidate,models,by_field=False):
    group=[f if by_field else rows[i]['scope'] for i,f in zip(candidate.indexes,candidate.fields,strict=True)]
    estimates_=models['stack-logit'].predict_proba(candidate.features)[:,1]
    for key,trained in models['field-specialist' if by_field else 'scope-specialist'].items():
        mask=np.asarray([name==key for name in group])
        if mask.any():
            estimates_[mask]=trained.predict_proba(candidate.features[mask])[:,1]
    output=defaultdict(dict)
    for i,f,score in zip(candidate.indexes,candidate.fields,estimates_,strict=True):
        output[i][f]=float(score)
    return dict(output)


def weighted_choice(base):
    weights=(.60,.15,.125,.125)
    return {i:{field:sum(w*score_profile(s[i],field)[0] for w,s in zip(weights,base.values(),strict=True))
               for field in choices} for i,choices in base['column'].items()}


def all_meta(rows,base,models):
    candidates=meta_candidates(rows,base)
    result={k:estimates(models[k],candidates) for k in ('stack-logit','stack-catboost','stack-rank')}
    result['scope-specialist']=grouped_probabilities(rows,candidates,models)
    result['field-specialist']=grouped_probabilities(rows,candidates,models,True)
    result['weighted-vote']=weighted_choice(base)
    return result


def pair_samples(a,b):
    first,p=profile(a)
    second,q=profile(b)
    observed=[(x,y) for x,y in zip(first,second) if x and y]
    forward,back=defaultdict(set),defaultdict(set)
    for x,y in observed:
        forward[x].add(y)
        back[y].add(x)
    return [*p,*q,len(observed)/max(len(first),len(second),1),
            sum(len(v)>1 for v in forward.values())/max(len(forward),1),
            sum(len(v)>1 for v in back.values())/max(len(back),1),
            sum(x==y for x,y in observed)/max(len(observed),1),
            sum(numeric(x) is not None and numeric(y) is not None for x,y in observed)/max(len(observed),1)]


def learn_relations(rows):
    by_role={role:([],[]) for role in RELATIONS}
    for doc in doc_groups(rows).values():
        if rows[doc[0]]['scope']!='bom':
            continue
        for fields,(features,labels) in by_role.items():
            a,b=fields
            positive=[(i,j) for i in doc for j in doc if i!=j and
                      rows[i]['state']==rows[j]['state']==DIRECT and (rows[i]['gold'],rows[j]['gold'])==fields
                      and allowed(rows[i],a) and allowed(rows[j],b)]
            if not positive:
                continue
            for i,j in positive:
                negative=[(k,m) for k,m in combinations(doc,2) for k,m in ((k,m),(m,k))
                          if k!=m and allowed(rows[k],a) and allowed(rows[m],b) and
                          ((k==i and m!=j) or (m==j and k!=i) or (k,m)==(j,i))][:6]
                for s,t,y in [(i,j,1),*((k,m,0) for k,m in negative)]:
                    features.append(pair_samples(rows[s],rows[t]))
                    labels.append(y)
    return {role:fit_linear(x,y) for role,(x,y) in by_role.items() if len(set(y))==2}


def joint_with_relations(rows, score, cutoff, relations, weight, width=14):
    result=[None]*len(rows)
    for doc in doc_groups(rows).values():
        if rows[doc[0]]['scope']!='bom':
            from mapping_fixed_h_models import joint_choice
            sub={j:score[i] for j,i in enumerate(doc)}
            for i,field in zip(doc,joint_choice([rows[i] for i in doc],sub,cutoff),strict=True):
                result[i]=field
            continue
        evidence={}
        options={i:sorted((f for f in score[i] if f!=NONE and score[i][f]-score[i][NONE]>cutoff
                          and allowed(rows[i],f)),key=lambda f:-score[i][f])[:3] for i in doc}
        expected={(a,b):[(i,j) for i in doc for j in doc if i!=j and a in options[i] and b in options[j]]
                  for a,b in relations}
        for role,pairs in expected.items():
            if pairs:
                prob=relations[role].predict_proba([pair_samples(rows[i],rows[j]) for i,j in pairs])[:,1]
                for (i,j),p in zip(pairs,prob,strict=True):
                    evidence[(i,role[0],j,role[1])]=float(p-.5)
        beam=[(0.,{})]
        for i in sorted(doc,key=lambda j:(len(options[j]),j)):
            paths=[]
            for total,assigned in beam:
                paths.append((total,assigned))
                used={v for v in assigned.values()}
                for field in options[i]:
                    if field in used:
                        continue
                    delta=sum(evidence.get((i,field,j,f),0.)+evidence.get((j,f,i,field),0.)
                              for j,f in assigned.items())
                    point=score[i][field]-score[i][NONE]-cutoff+weight*delta
                    paths.append((total+point,assigned|{i:field}))
            beam=sorted(paths,key=lambda x:-x[0])[:width]
        for i,field in beam[0][1].items():
            result[i]=field
    return result


def train():
    ART.mkdir(parents=True,exist_ok=True)
    start=perf_counter()
    rows=development_rows()
    predictions,folds=fold_predictions(rows)
    candidates=meta_candidates(rows,predictions)
    stack=fit_meta(rows,candidates)
    relations=learn_relations(rows)
    output=ART/'oof-meta-weights.joblib'
    with output.open('xb') as stream:
        joblib.dump({'models':stack,'relations':relations},stream,compress=3)
    ordered={name:[values[i] for i in range(len(rows))] for name,values in predictions.items()}
    store_new(ART/'oof-predictions.json',{'ids':[r['id'] for r in rows],'scores':ordered,'folds':folds})
    details={'rows':len(rows),'pairs':len(candidates.fields),'families':len({r['oof_group'] for r in rows}),
             'folds':folds,'scopes':dict(Counter(r['scope'] for r in rows)),
             'weights_sha256':sha_file(output),'train_seconds':perf_counter()-start,
             'field_models':sorted(stack['field-specialist']),'pair_models':len(relations)}
    store_new(ART/'oof-training.json',details)
    print({k:v for k,v in details.items() if k!='folds'},flush=True)


if __name__=='__main__':
    train()

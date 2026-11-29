"""Fit candidate rankers and separate open-set recommendation gates."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from time import perf_counter

import numpy as np
from catboost import CatBoostClassifier
from lightgbm import LGBMClassifier, LGBMRanker
from scipy.optimize import minimize
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier, XGBRanker

from evaluate_mapping_hold_reset import Decision
from evaluate_mapping_hold_final import wilson
from mapping_classifier_corpus import DIRECT, NON, TRANSFORM, UNKNOWN


SEED=261126
POINT_NAMES=('logistic','hgb','hgb-wide','lightgbm','xgboost','catboost')
RANK_NAMES=('lambdarank','lambdamart','pairwise','listwise')


def packed(rows, include_unknown=False):
    x=[]; y=[]; lengths=[]; weights=[]; selected=[]
    for row in rows:
        if not row['candidates'] or (not include_unknown and row['state']==UNKNOWN):
            continue
        true=row['gold'] if row['state']==DIRECT else None
        missed=row['base'].primary!=true
        lengths.append(len(row['candidates']))
        selected.append(row)
        for candidate in row['candidates']:
            hit=candidate['field']==true
            x.append(candidate['x']); y.append(int(hit))
            weights.append((1.7 if missed else 1.)*(2. if not hit and candidate['hard'] else 1.))
    return np.asarray(x),np.asarray(y),np.asarray(lengths),np.asarray(weights),selected


def blocks(values, lengths):
    return np.split(values,np.cumsum(lengths)[:-1]) if len(lengths) else []


@dataclass
class LinearRanking:
    scaler: StandardScaler
    coefficients: np.ndarray

    def predict(self,x):
        return self.scaler.transform(x)@self.coefficients


def softmax_rank(features,labels,lengths):
    scaler=StandardScaler().fit(features)
    x=scaler.transform(features)
    keep=blocks(np.arange(len(labels)),lengths)
    target=np.array([g[np.argmax(labels[g])] for g in keep])
    starts=np.concatenate(([0],np.cumsum(lengths)[:-1]))
    membership=np.repeat(np.arange(len(lengths)),lengths)

    def loss(beta):
        point=x@beta
        maxima=np.maximum.reduceat(point,starts)
        exp=np.exp(point-maxima[membership])
        sums=np.add.reduceat(exp,starts)
        pairs=np.mean(np.log(sums)+maxima-point[target])+.015*(beta@beta)
        errors=exp/sums[membership]
        errors[target]-=1.
        return pairs,x.T@errors/len(target)+.03*beta

    result=minimize(loss,np.zeros(x.shape[1]),jac=True,method='L-BFGS-B',options={'maxiter':125})
    return LinearRanking(scaler,result.x)


def differences(features,labels,lengths,weights):
    scaler=StandardScaler().fit(features)
    x=scaler.transform(features)
    matrices=[]; target=[]; weighting=[]
    for group in blocks(np.arange(len(labels)),lengths):
        best=group[np.argmax(labels[group])]
        negative=group[labels[group]==0]
        D=x[best]-x[negative]
        matrices.extend(D); matrices.extend(-D)
        target.extend([1]*len(D)+[0]*len(D))
        weighting.extend(list(weights[negative])*2)
    lr=LogisticRegression(C=.35,fit_intercept=False,max_iter=160)
    lr.fit(matrices,target,sample_weight=weighting)
    return LinearRanking(scaler,lr.coef_[0])


def fit_rankers(rows):
    x,y,sizes,w,selected=packed(rows)
    valid_groups=[g for g in blocks(np.arange(len(y)),sizes) if y[g].sum()==1 and len(g)>1]
    relevant=np.concatenate(valid_groups)
    lengths=np.array([len(g) for g in valid_groups])
    boosted={'n_estimators':62,'max_depth':5,'learning_rate':.085,'n_jobs':2,'random_state':SEED}
    models={
        'logistic':LogisticRegression(C=.65,max_iter=350,class_weight='balanced'),
        'hgb':HistGradientBoostingClassifier(max_iter=92,max_leaf_nodes=11,l2_regularization=3.,class_weight='balanced',random_state=SEED),
        'hgb-wide':HistGradientBoostingClassifier(max_iter=125,max_leaf_nodes=19,min_samples_leaf=13,l2_regularization=4.,class_weight='balanced',random_state=SEED),
        'lightgbm':LGBMClassifier(**boosted,num_leaves=15,class_weight='balanced',verbosity=-1),
        'xgboost':XGBClassifier(**boosted,scale_pos_weight=max(1.,(len(y)-sum(y))/sum(y)),tree_method='hist'),
        'catboost':CatBoostClassifier(iterations=72,depth=5,learning_rate=.13,thread_count=2,auto_class_weights='Balanced',
                                      verbose=False,allow_writing_files=False,random_seed=SEED),
        'lambdarank':LGBMRanker(**boosted,objective='lambdarank',num_leaves=15,verbosity=-1),
        'lambdamart':XGBRanker(**boosted,objective='rank:ndcg',tree_method='hist',lambdarank_pair_method='topk'),
    }
    timing={}
    for name,model in models.items():
        start=perf_counter()
        if name in POINT_NAMES:
            # The scaler is fit on training candidates only.
            if name=='logistic':
                scale=StandardScaler().fit(x)
                model.fit(scale.transform(x),y,sample_weight=w)
                models[name]=(scale,model)
            else:
                model.fit(x,y,sample_weight=w)
        else:
            model.fit(x[relevant],y[relevant],group=lengths)
        timing[name]=perf_counter()-start
    for name,trainer in (('pairwise',lambda:differences(x[relevant],y[relevant],lengths,w[relevant])),
                         ('listwise',lambda:softmax_rank(x[relevant],y[relevant],lengths))):
        start=perf_counter()
        models[name]=trainer()
        timing[name]=perf_counter()-start
    return models,{'seconds_by_model':timing,'columns':len(selected),'candidate_pairs':len(x),'positives':int(sum(y)),
                   'rank_columns':len(valid_groups),'rank_pairs':len(relevant),
                   'hard_negative_pairs':int(sum(not label and weight>=2 for label,weight in zip(y,w,strict=True)))}


def score(models,rows):
    x,_,sizes,_,selected=packed(rows,True)
    inputs={r['id']:{} for r in rows}
    time={}
    for name,model in models.items():
        start=perf_counter()
        if name=='logistic':
            scale,predictor=model
            values=predictor.predict_proba(scale.transform(x))[:,1]
        elif name in POINT_NAMES:
            values=model.predict_proba(x)[:,1]
        else:
            values=model.predict(x)
        for row,logits in zip(selected,blocks(np.asarray(values),sizes),strict=True):
            inputs[row['id']][name]=list(map(float,logits))
        time[name]=perf_counter()-start
    for row in selected:
        target=inputs[row['id']]
        scales=[]
        for name in ('hgb','lightgbm','lambdarank','lambdamart','listwise'):
            vector=np.asarray(target[name]); scales.append((vector-vector.min())/(np.ptp(vector) or 1.))
        target['ensemble']=list(map(float,np.mean(scales,axis=0)))
    return inputs,time


def best(row, scores):
    if not row['candidates']:
        return None,0.,0.
    sorted_i=sorted(range(len(scores)),key=lambda j:scores[j],reverse=True)
    i=sorted_i[0]
    return row['candidates'][i],scores[i],scores[i]-scores[sorted_i[1]] if len(sorted_i)>1 else .35


def gate_vector(row,target,score,gap):
    return [score,gap,float(target['field']==row['base'].primary),target['relative'],float(target['support']/6),
            float(target['field'] in row['base'].review[:2]),float(row['scope']=='inventory'),
            float(target['field'] in ('bom_id','bom_version','product_id','component_id','item_id')),
            float(not row['base'].primary),*target['x'][-22:]]


def fit_gates(rows,scores,names):
    gates={}
    info={}
    for name in names:
        values=[]; labels=[]
        for row in rows:
            if row['state']==UNKNOWN or name not in scores[row['id']]:
                continue
            winner,score,gap=best(row,scores[row['id']][name])
            values.append(gate_vector(row,winner,score,gap))
            labels.append(winner['field']==row['gold'] and row['state']==DIRECT)
        if len(set(labels))!=2:
            continue
        start=perf_counter()
        scale=StandardScaler().fit(values)
        model=LogisticRegression(C=.26,max_iter=230).fit(scale.transform(values),labels)
        gates[name]=(scale,model)
        info[name]={'rows':len(labels),'correct':int(sum(labels)),'seconds':perf_counter()-start}
    return gates,info


def make_predictions(rows,scores,name,gate,cut,mode):
    probability={}
    leads={}
    gate_rows=[]
    for r in rows:
        if name not in scores[r['id']]:
            continue
        t,v,g=best(r,scores[r['id']][name]); leads[r['id']]=t['field']
        gate_rows.append((r['id'],gate_vector(r,t,v,g)))
    scaler,clf=gate
    if gate_rows:
        ids,matrix=zip(*gate_rows,strict=True)
        probability=dict(zip(ids,clf.predict_proba(scaler.transform(matrix))[:,1],strict=True))
    answers=[]
    for r in rows:
        active=r['base']
        new=leads.get(r['id'])
        confidence=probability.get(r['id'],0.)
        if mode=='rank-only':
            pick=new
        elif mode=='separate-gate':
            pick=new if confidence>=cut else None
        elif mode=='fallback':
            pick=new if confidence>=cut else active.primary
        else:
            pick=active.primary or (new if confidence>=cut else None)
        review=active.review if not pick or pick in active.review else (*active.review,pick)
        answers.append(Decision(pick,review,active.raw,name))
    return answers


def summarize(rows,answers):
    data=Counter()
    for r,p in zip(rows,answers,strict=True):
        base=r['base']; gold=r['gold']; kind=r['state']; f=p.primary
        data['columns']+=1
        data['direct']+=kind==DIRECT
        data['correct']+=kind==DIRECT and f==gold
        data['recommendations']+=bool(f)
        data['wrong_direct']+=kind==DIRECT and bool(f) and f!=gold
        data['wrong_non_match']+=kind==NON and bool(f)
        data['wrong_transform']+=kind==TRANSFORM and bool(f)
        data['unverified']+=kind==UNKNOWN and bool(f)
        data['hold']+=kind==DIRECT and not f
        data['non_match']+=kind==NON
        data['normal_hold']+=kind==NON and not f
        data['confirmation']+=bool(f or p.review)
        data['retained']+=kind==DIRECT and base.primary==gold and f==gold
        data['lost']+=kind==DIRECT and base.primary==gold and f!=gold
        data['recovered']+=kind==DIRECT and base.primary is None and f==gold
        data['fixed_errors']+=kind==DIRECT and base.primary is not None and base.primary!=gold and f==gold
        data['new_errors']+=bool(f) and f!=gold and f!=base.primary
        data['review_has_hold_gold']+=kind==DIRECT and not f and gold in p.review
        k=gold if kind==DIRECT else ('unit' if kind==TRANSFORM and r.get('annotation')=='linear_unit' else None)
        if k:
            data['semantic_total']+=1; data['semantic_correct']+=(f or r['meaning'])==k
            native=any(o['field']==k for o in r['candidates'])
            data['native_gold']+=native; data['native_correct']+=native and f==k
    output={k:data[k] for k in ('columns','direct','correct','recommendations','wrong_direct','wrong_non_match','wrong_transform',
            'unverified','hold','normal_hold','non_match','confirmation','retained','lost','recovered','fixed_errors','new_errors',
            'review_has_hold_gold','semantic_total','semantic_correct','native_gold','native_correct')}
    output['wrong']=sum(data[k] for k in ('wrong_direct','wrong_non_match','wrong_transform'))
    output['precision']=data['correct']/data['recommendations'] if data['recommendations'] else None
    output['recall']=data['correct']/data['direct'] if data['direct'] else None
    output['hold_rate']=data['hold']/data['direct'] if data['direct'] else None
    output['precision_ci95']=wilson(data['correct'],data['recommendations'])
    output['recall_ci95']=wilson(data['correct'],data['direct'])
    return output


def families(rows,decisions):
    scopes=defaultdict(list)
    for i,r in enumerate(rows):
        scopes[r['group']].append(i)
    return {name:summarize([rows[i] for i in ids],[decisions[i] for i in ids]) for name,ids in scopes.items()}

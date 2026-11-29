"""Train and tune ten classical estimators on grouped candidate pairs."""
from math import isfinite
import warnings

from catboost import CatBoostClassifier, CatBoostRanker
import joblib
from lightgbm import LGBMClassifier, LGBMRanker
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression, SGDClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits
from xgboost import XGBClassifier, XGBRanker

from evaluate_mapping_research import write
from mapping_training_common import NONE, RunClock, center_by_column, details, dev_key, hash_file, load_groups
from mapping_training_data import OUT


def matrix(names, cache, *, selection=None):
    rows, x, y, lengths=[],[],[],[]
    for name in names:
        examples, features, target, sizes=cache[name]
        for i,(row,block,labels) in enumerate(zip(examples,center_by_column(features,sizes),center_by_column(target,sizes),strict=True)):
            if row['kind']=='UNADJUDICATED' or selection and not selection(row,i):
                continue
            rows.append(row)
            x.append(block)
            y.append(labels)
            lengths.append(len(labels))
    return rows,np.concatenate(x),np.concatenate(y),np.asarray(lengths)


def example_weights(data, recipe):
    rows,features,labels,lengths=data
    result=[]
    for r, x, y in zip(rows,center_by_column(features,lengths),center_by_column(labels,lengths),strict=True):
        w=np.where(y,2.,1.)
        if recipe in ('hard','errors','augmented','teacher','combined'):
            real=np.array([f!=NONE for f in r['fields']])
            for j in np.argsort(-x[:,5],kind='stable')[:3]:
                if not y[j] and real[j]:
                    w[j] *= 2.4
            if r['gold']=='product_id' and 'product_name' in r['fields']:
                w[r['fields'].index('product_name')]*=1.8
            if r['gold']=='product_name' and 'product_id' in r['fields']:
                w[r['fields'].index('product_id')]*=1.8
        if r['tag']=='errors':
            w*=2.
        if r['teacher']:
            w[y==1]*=1.5
        result.extend(w)
    return np.array(result)


def estimators():
    common=dict(random_state=5407,n_jobs=2)
    xgb=common | {'tree_method':'hist','max_bin':96,'subsample':.9}
    cat=dict(random_seed=5407,thread_count=2,verbose=False,allow_writing_files=False,border_count=48)
    for i,(depth,size,rate,reg) in enumerate([(4,90,.08,2.),(6,150,.045,4.),(5,180,.065,8.)]):
        lgb=common|dict(max_depth=depth,num_leaves=2**depth-1,n_estimators=size,learning_rate=rate,
                        reg_lambda=reg,verbosity=-1,min_child_samples=14)
        cb=cat|dict(depth=depth,iterations=size,learning_rate=rate,l2_leaf_reg=reg)
        xc=xgb|dict(max_depth=depth,n_estimators=size,learning_rate=rate,reg_lambda=reg)
        yield 'LightGBM',i,LGBMClassifier(**lgb),'point','ordinary'
        yield 'LightGBM LambdaRank',i,LGBMRanker(objective='lambdarank',**lgb),'lgb','hard'
        yield 'CatBoost',i,CatBoostClassifier(**cb),'point','hard'
        yield 'CatBoost Ranker',i,CatBoostRanker(loss_function='YetiRankPairwise',**cb),'cat','hard'
        yield 'XGBoost',i,XGBClassifier(**xc),'point','ordinary'
        yield 'XGBoost Ranker',i,XGBRanker(objective='rank:pairwise' if i==0 else 'rank:ndcg',**xc),'xgb','hard'
        yield 'HistGradientBoosting',i,HistGradientBoostingClassifier(max_iter=size,max_leaf_nodes=2**depth-1,
                    max_depth=depth,learning_rate=rate,l2_regularization=reg,random_state=5407),'point','hard'
        if i<2:
            yield 'Logistic Regression',i,make_pipeline(StandardScaler(),LogisticRegression(
                    C=(.25,2.)[i],max_iter=450,random_state=5407)),'linear','ordinary'
            yield 'MLP',i,make_pipeline(StandardScaler(),MLPClassifier(hidden_layer_sizes=((40,),(56,20))[i],
                    alpha=(.002,.015)[i],learning_rate_init=(.003,.0015)[i],max_iter=45,random_state=5407)),'unweighted','ordinary'
            yield 'Random Forest',i,RandomForestClassifier(n_estimators=(72,110)[i],max_depth=(12,19)[i],
                    min_samples_leaf=(5,8)[i],class_weight='balanced_subsample',**common),'point','hard'


def fitted(estimator,mode,data,recipe):
    rows,x,y,lengths=data
    weights=example_weights(data,recipe)
    if mode=='lgb':
        estimator.fit(x,y,group=lengths,sample_weight=weights)
    elif mode=='cat':
        estimator.fit(x,y,group_id=np.repeat(np.arange(len(lengths)),lengths))
    elif mode=='xgb':
        estimator.fit(x,y,group=lengths)
    elif mode=='linear':
        estimator.fit(x,y,logisticregression__sample_weight=weights)
    elif mode=='unweighted':
        estimator.fit(x,y)
    else:
        estimator.fit(x,y,sample_weight=weights)


def prediction(estimator,mode,data):
    rows,x,y,lengths=data
    with warnings.catch_warnings():
        warnings.filterwarnings('ignore',message='X does not have valid feature names')
        scores=(estimator.predict_proba(x)[:,1] if mode in ('point','linear','unweighted')
                else estimator.decision_function(x) if mode=='sgd' else estimator.predict(x))
    return details(rows,center_by_column(scores,lengths))


def rank_ensemble(rows, scores, lengths, weights):
    merged=[]
    for group in zip(*(center_by_column(s,lengths) for s in scores),strict=True):
        vectors=[1.-np.argsort(np.argsort(-arr,kind='stable'),kind='stable')/max(1,len(arr)-1)
                 for arr in group]
        merged.append(np.average(vectors,axis=0,weights=weights))
    return details(rows,merged)


def as_scores(model,mode,features):
    with warnings.catch_warnings():
        warnings.filterwarnings('ignore',message='X does not have valid feature names')
        return model.predict_proba(features)[:,1] if mode in ('point','linear','unweighted') else (
            model.decision_function(features) if mode=='sgd' else model.predict(features))


def run():
    work=OUT/'classical'
    work.mkdir(exist_ok=True)
    names=('train','errors','augmented','teacher','development','calibration','independent','public_regression')
    data={name:load_groups(name) for name in names}
    train=matrix(('train',),data)
    variants=(('ordinary',('train',)),('hard',('train',)),('errors',('train','errors')),
              ('augmented',('train','augmented')),('teacher',('train','teacher')),
              ('combined',('train','errors','augmented','teacher')))
    stores={key:matrix(n,data,selection=lambda r,i:(r['tag']!='teacher' or r['teacher']))
            for key,n in variants}
    trials=[]
    best={}
    live=[]

    def record(name,index,model,mode,recipe,d,clock):
        metrics, predictions=prediction(model,mode,data['development'])
        path=work/f"trial-{len(trials):02}.joblib"
        joblib.dump(model,path,compress=3)
        trial={'family':name,'index':index,'mode':mode,'recipe':recipe,
               'columns':len(d[0]),'pairs':len(d[2]),'settings':model.get_params(deep=False),
               'development':metrics,'objective':dev_key(metrics), 'file':path.name,'sha256':hash_file(path),
               'size_bytes':path.stat().st_size,**clock.finish()}
        # Pipeline get_params returns estimator objects. Persist stable text for audit.
        trial['settings']={k:v if isinstance(v,(int,float,str,bool,list,dict,type(None))) and k!='steps'
                                and (not isinstance(v,float) or isfinite(v)) else repr(v)
                           for k,v in trial['settings'].items()}
        trials.append(trial)
        if name not in best or trial['objective']>best[name]['objective']:
            best[name]=trial
        write(work/'trials.json',trials)
        print(name,index,recipe, metrics['top1'],metrics['top3'],round(trial['seconds'],2),flush=True)

    for name,index,model,mode,recipe in estimators():
        timer=RunClock()
        with warnings.catch_warnings():
            warnings.simplefilter('ignore',ConvergenceWarning)
            fitted(model,mode,stores[recipe],recipe)
        record(name,index,model,mode,recipe,stores[recipe],timer)
    for index,recipe in enumerate(('errors','augmented','teacher','combined')):
        model=HistGradientBoostingClassifier(max_iter=150,max_leaf_nodes=23,learning_rate=.055,
                                            l2_regularization=3.,random_state=5407)
        timer=RunClock()
        fitted(model,'point',stores[recipe],recipe)
        record('HGB training-data variants',index,model,'point',recipe,stores[recipe],timer)
    scaler=StandardScaler().fit(train[1])
    xx=scaler.transform(train[1])
    schedule=(np.flatnonzero((train[1][:,5]>.65)==train[2].astype(bool)),np.arange(len(xx)))
    model=SGDClassifier(loss='log_loss',alpha=.01,average=True,random_state=5407)
    timer=RunClock()
    for idx in schedule:
        for _ in range(4):
            model.partial_fit(xx[idx],train[2][idx],classes=[0,1],sample_weight=example_weights(train,'hard')[idx])
    wrapped=make_pipeline(scaler,model)
    record('SGD easy→hard curriculum',0,wrapped,'sgd','hard',train,timer)
    # Choose ensembles and leaderboard positions on development only.
    leaders=sorted(best.values(),key=lambda t:-t['objective'])
    for info in leaders:
        live.append((info,joblib.load(work/info['file'])))
    experts={}
    timer=RunClock()
    for entity in ('bom','inventory','material','product','monthly_demand'):
        d=matrix(('train','errors'),data,selection=lambda r,i:r['entity']==entity)
        expert=HistGradientBoostingClassifier(max_iter=90,max_leaf_nodes=17,learning_rate=.07,l2_regularization=3,random_state=5407)
        fitted(expert,'point',d,'hard')
        experts[entity]=expert
    target=work/'entity-experts.joblib'
    joblib.dump(experts,target,compress=3)
    results={'trials':len(trials),'family_winners':leaders,'experts':{'sha256':hash_file(target),'bytes':target.stat().st_size,**timer.finish()},
             'datasets':{}}
    for split in ('development','calibration','independent','public_regression'):
        rows,x,y,lengths=data[split]
        score_arrays=[as_scores(model,info['mode'],x) for info,model in live]
        metrics={}
        for (info,_),array in zip(live,score_arrays,strict=True):
            m,p=details(rows,center_by_column(array,lengths))
            metrics[info['family']]=m
            if info==leaders[0]:
                write(work/(split+'-best-columns.json'),p)
        family_array=np.concatenate([experts[r['entity']].predict_proba(z)[:,1]
                                      for r,z in zip(rows,center_by_column(x,lengths),strict=True)])
        metrics['entity_experts']=details(rows,center_by_column(family_array,lengths))[0]
        metrics['weighted_rank_ensemble']=rank_ensemble(rows,score_arrays[:3],lengths,[3,2,1])[0]
        results['datasets'][split]=metrics
        light=next(s for (row,_),s in zip(live,score_arrays,strict=True) if row['family']=='LightGBM')
        np.savez_compressed(work/(split+'-rank-scores.npz'),best=score_arrays[0],experts=family_array,lightgbm=light,
                            ensemble=np.concatenate([np.average([1.-np.argsort(np.argsort(-s,kind='stable'),kind='stable')/max(1,len(s)-1)
                                                                  for s in grp],axis=0,weights=[3,2,1])
                                                    for grp in zip(*(center_by_column(s,lengths) for s in score_arrays[:3]),strict=True)]))
    write(work/'results.json',results)
    print(leaders[0]['family'], results['datasets']['independent'][leaders[0]['family']])


if __name__=='__main__':
    with threadpool_limits(limits=2):
        run()

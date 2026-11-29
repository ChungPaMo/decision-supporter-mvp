"""Offline BOM-aware candidate ranking, transfer comparison, and source-level error audit."""
import argparse
from collections import Counter, defaultdict
import json
import shutil
import warnings

import joblib
from lightgbm import LGBMRanker
import numpy as np
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits
from xgboost import XGBRanker

from evaluate_mapping_generalization import model_input
from evaluate_mapping_research import write
from evaluate_mapping_training import normalized
from mapping_bom_data import EXTRA, OUT, prepare as prepare_data
from mapping_generalization_data import OUT as GENERAL, UNKNOWN, freeze
from mapping_research_data import sha
from mapping_training_classical import as_scores
from mapping_training_common import NONE, RunClock, assemble, center_by_column, details, hash_file, input_text, label_vector, load_groups
from mapping_training_data import OUT as PAST, read_panel
from mapping_training_identity import apply_identity
from mapping_transfer_rank import SemanticTransfer, training_corpora

BOM_ROLES=('bom_id','product_id','component_id')
NEW=('augmentation','extension','holdout','challenge','public-sources')
EVAL=('development','independent','holdout','challenge','public-sources')


def read(path):
    return json.loads(path.read_bytes())


def prior_scores(docs,bundles,rows,engine):
    lookup={}
    for d,b in zip(docs,bundles,strict=True):
        orders,mats,_=engine.weigh(b)
        for i,rank in enumerate(orders['staged_recovery']):
            lookup[d['id'],i]=(rank,dict(zip(b.frame.item.fields,mats['staged_recovery'][i],strict=True)))
    result=[]
    for row in rows:
        rank,values=lookup[row['id'],row['col']]
        result.append(np.asarray([(1.18 if not rank else .12) if f==NONE else (
                     1.-.145*rank.index(f) if f in rank else .17*values.get(f,0.)) for f in row['fields']]))
    return result


def prepare():
    prepare_data()
    engine=SemanticTransfer()
    previous=engine.cache
    engine.cache=OUT/'vectors'
    engine.cache.mkdir(exist_ok=True)
    for path in previous.glob('*.npz'):
        target=engine.cache/path.name
        if not target.exists():
            shutil.copyfile(path,target)
    memory,training=training_corpora(engine,GENERAL)
    engine.fit(memory,training)
    seen={sha(model_input(d)) for d in memory+training+read_panel(PAST,'independent')}
    for name in NEW:
        docs=read_panel(OUT,name)
        signatures={sha(model_input(d)) for d in docs}
        if len(signatures)!=len(docs) or signatures & seen:
            raise ValueError(f'Duplicate model inputs across corpus in {name}')
        seen.update(signatures)
        blocks=engine.material(docs)
        engine.add_features(blocks)
        rows,features=[],[]
        for doc,bundle in zip(docs,blocks,strict=True):
            records,mats=assemble(doc,bundle,tag=name)
            for r,raw in zip(records,doc['columns'],strict=True):
                # aligned values remain positional, including blank cells
                r['aligned']=raw['values'][:32]
            rows.extend(records)
            features.extend(mats)
        freeze(rows,OUT/(name+'-groups.json'))
        np.savez_compressed(OUT/(name+'-features.npz'),x=np.concatenate(features),
                            sizes=[len(r['fields']) for r in rows],
                            prior=np.concatenate(prior_scores(docs,blocks,rows,engine)))
        print('prepared',name,len(rows),flush=True)
    audit()


def get_data(name):
    if name not in NEW:
        rows,x,_,sizes=load_groups(name)
        prior_path=PAST/(name+'-prior-scores.npz')
        if not prior_path.exists():
            return rows,center_by_column(x,sizes),None
        with np.load(prior_path,allow_pickle=False) as data:
            prior=center_by_column(data['scores'],data['sizes'])
        return rows,center_by_column(x,sizes),prior
    entry=read(OUT/(name+'-groups.json'))
    rows=entry['data']
    if sha(rows)!=entry['sha256']:
        raise ValueError(f'Feature group integrity check failed: {name}')
    with np.load(OUT/(name+'-features.npz'),allow_pickle=False) as data:
        return rows,center_by_column(data['x'],data['sizes']),center_by_column(data['prior'],data['sizes'])


def audit():
    scored=read(PAST/'combined/independent-columns.json')
    docs={d['id']:d for d in read_panel(PAST,'independent')}
    group=Counter()
    cases=[]
    for r in scored:
        gold=r['gold']
        if not gold or gold in r['predictions'][:1]:
            continue
        d=docs[r['id']]
        c=d['columns'][r['col']]
        stage=('TOP3_ORDER' if gold in r['predictions'][:3] else
               'REVIEW_ONLY' if gold in r['review_alternatives'][:3] else 'OUTSIDE_REVIEW_TOP3')
        group[stage]+=1
        group['BOM_TOP3_FAILURE']+=r['entity']=='bom' and stage!='TOP3_ORDER'
        guard=d['positions'][r['col']]
        cases.append({'document':d['id'],'entity':r['entity'],'sheet':d['sheet'],'origin':d['file'],
                      'source_sha256':d['source_sha256'],'header':c['header'],'values':c['values'],
                      'position':guard,'gold':gold,'stage':stage,'predictions':r['predictions'],
                      'review':r['review_alternatives'],'raw':r['raw'],'raw_gold_rank':
                      (r['raw'].index(gold)+1 if gold in r['raw'] else None),
                      'scores':r['scores'],'neighbors':[x['header'] for x in d['columns'] if x is not c]})
    assert group=={'TOP3_ORDER':13,'REVIEW_ONLY':7,'OUTSIDE_REVIEW_TOP3':3,'BOM_TOP3_FAILURE':9},group
    write(OUT/'previous-rank-errors.json',{'counts':group,'columns':cases})


def scalar_features(row):
    samples=row.get('aligned',row['samples'])
    values=[str(x).strip() for x in samples if str(x).strip()]
    n=max(len(values),1)
    nums=[]
    for value in samples:
        try:
            z=float(value)
        except (ValueError,TypeError):
            z=np.nan
        nums.append(z if np.isfinite(z) else np.nan)
    ar=np.asarray(nums)
    finite=ar[np.isfinite(ar)]
    repeats=1-len(set(values))/n
    transitions=sum(a==b for a,b in zip(values,values[1:]))/max(n-1,1)
    steps=np.diff(finite)
    scalar=np.array((len(finite)/n,repeats,transitions,
                     np.mean(finite%1==0) if len(finite) else 0.,
                     np.mean(finite>0) if len(finite) else 0.,
                     np.mean((finite>0)&(finite<1)) if len(finite) else 0.,
                     np.mean(steps>0) if len(steps) else 0.,
                     np.mean(steps==0) if len(steps) else 0.,
                     min(1.,max(map(len,values),default=0)/32)))
    return scalar,ar


def aligned_relation(a,b,c):
    n=min(len(a),len(b),len(c))
    a,b,c=a[:n],b[:n],c[:n]
    mask=np.isfinite(a+b+c)&(a>0)&(b>0)&(c>0)
    if mask.sum()<4 or len(np.unique(c[mask]))<2 or np.allclose(a[mask],1) or np.allclose(b[mask],1):
        return 0.
    return float(np.mean(np.isclose((a[mask]*b[mask]),c[mask],rtol=1e-5,atol=1e-6)))


def contexts(rows, matrices):
    """Whole-document competition and row-aligned consumption relationships."""
    indices=defaultdict(list)
    for i,row in enumerate(rows):
        indices[row['id']].append(i)
    local=[scalar_features(r) for r in rows]
    out=[None]*len(rows)
    for ids in indices.values():
        profiles=np.stack([local[i][0] for i in ids])
        triples=defaultdict(lambda:np.zeros(3))
        number=[i for i in ids if local[i][0][0]>=.6][:16]
        if rows[ids[0]]['entity']=='bom':
            for a in number:
                for b in number:
                    if a==b or local[b][0][2]<.25:
                        continue
                    for c in number:
                        if c in (a,b):
                            continue
                        strength=aligned_relation(local[a][1],local[b][1],local[c][1])
                        triples[a][0]=max(triples[a][0],strength)
                        triples[b][1]=max(triples[b][1],strength)
                        triples[c][2]=max(triples[c][2],strength)
        semantic=np.stack([matrices[i][:,1] for i in ids])
        for p,i in enumerate(ids):
            width=len(rows[i]['fields'])
            competitors=np.delete(semantic,p,axis=0)
            other=np.max(competitors,axis=0) if len(competitors) else np.zeros(width)
            summary=np.concatenate((local[i][0],profiles.mean(axis=0),local[i][0]-profiles.mean(axis=0),
                                    triples[i],[p/max(len(ids)-1,1),float(len(ids))/24]))
            candidates=np.stack((matrices[i][:,1]-other,other,
                                 (semantic>semantic[p]).mean(axis=0)),axis=-1)
            out[i]=np.concatenate((matrices[i],np.tile(summary,(width,1)),candidates),axis=1)
    return out


def base_policy(raw,roles,learner):
    rows,x,priors=raw
    scores=as_scores(learner,'sgd',np.concatenate(x))
    sgd=center_by_column(scores,[len(r['fields']) for r in rows])
    return apply_identity(rows,[.74*normalized(o)+.26*normalized(n) for o,n in zip(priors,sgd,strict=True)],roles)


def old_bom_policy(raw,previous_roles):
    rows,_,priors=raw
    vectorizer,model=previous_roles
    selected=[i for i,r in enumerate(rows) if r['entity']=='bom']
    result=[p.copy() for p in priors]
    if not selected:
        return result
    matrix=hstack((vectorizer.transform(input_text(rows[i]) for i in selected),
                   csr_matrix([scalar_shape(rows[i]) for i in selected]))).tocsr()
    other=list(model.classes_).index('OTHER')
    for i,probs in zip(selected,model.predict_proba(matrix),strict=True):
        row=rows[i]
        for f,p in zip(model.classes_,probs,strict=True):
            if f in BOM_ROLES and f in row['fields'] and row['allowed'][row['fields'].index(f)]:
                result[i][row['fields'].index(f)]+=.50*(p-probs[other])
    return result


def scalar_shape(row):
    from mapping_training_identity import ProductIdentity
    return ProductIdentity.value_shape(row)


def known_examples(sets):
    return [(r,m) for rows,x in sets for r,m in zip(rows,x,strict=True) if r['kind']!=UNKNOWN and len(r['fields'])>1]


def fit_rank(examples,method,setting,hard=False):
    rows,x=zip(*examples,strict=True)
    params=dict(n_estimators=setting[0],learning_rate=setting[1],max_depth=setting[2],random_state=7719,n_jobs=2)
    kwargs=dict(group=[len(r['fields']) for r in rows])
    y=np.concatenate([label_vector(r) for r in rows])
    if method=='pairwise':
        model=XGBRanker(objective='rank:pairwise',reg_lambda=3,**params)
        if hard:
            kwargs['sample_weight']=[1.6 if r['entity']=='bom' and r['gold'] in ('base_qty','qty_per','scrap_rate',*BOM_ROLES)
                                     else 1. for r in rows]
    else:
        model=LGBMRanker(objective='lambdarank',min_child_samples=14,reg_lambda=3,verbosity=-1,**params)
        if hard:
            weights=[]
            for r,m in examples:
                gold=r['fields'].index(r['gold'] or NONE)
                order=np.argsort(-m[:,1],kind='stable')
                priority=set(order[:4])-{gold}
                weights.extend(1.8 if j in priority or (j==gold and gold not in order[:2]) else 1.
                               for j in range(len(m)))
            kwargs['sample_weight']=weights
    return model.fit(np.concatenate(x),y,**kwargs)


def predictor(model,matrices):
    with warnings.catch_warnings():
        warnings.filterwarnings('ignore',message='X does not have valid feature names')
        predictions=model.predict(np.concatenate(matrices))
    return center_by_column(predictions,[len(m) for m in matrices])


def fit_roles(rows,docs):
    role={(d['id'], i):r for d in docs for i,r in enumerate(d['roles'])}
    targets=[role[r['id'],r['col']] for r in rows]
    roles={}
    for using_context in (False,True):
        v=TfidfVectorizer(analyzer='char',ngram_range=(2,5),min_df=2,max_features=7000)
        texts=[input_text(r,context=using_context) for r in rows]
        v.fit(texts)
        x=role_features(rows,v,using_context)
        model=LogisticRegression(C=1.6,max_iter=350,class_weight='balanced').fit(x,targets)
        roles['document' if using_context else 'column']=(v,model)
    return roles


def role_features(rows,vectorizer,using_context):
    texts=[input_text(r,context=using_context) for r in rows]
    numbers=[scalar_features(r)[0] for r in rows]
    if using_context:
        doc=defaultdict(list)
        for row, ps in zip(rows,numbers,strict=True):
            doc[row['id']].append(ps)
        numbers=[np.concatenate((p,p-np.mean(doc[r['id']],axis=0))) for r,p in zip(rows,numbers,strict=True)]
    return hstack((vectorizer.transform(texts),csr_matrix(np.asarray(numbers)))).tocsr()


def role_scores(rows,fit,context=True):
    vectorizer,model=fit
    probabilities=model.predict_proba(role_features(rows,vectorizer,context))
    classes=list(model.classes_)
    mapping=[]
    for r,prob in zip(rows,probabilities,strict=True):
        candidate=[]
        for f in r['fields']:
            if f==NONE:
                candidate.append(sum(prob[classes.index(k)] for k in EXTRA if k in classes))
            else:
                candidate.append(prob[classes.index(f)] if f in classes else 0.)
        mapping.append(np.asarray(candidate))
    return mapping


def score_kind(rows,scores):
    metrics,columns=details(rows,scores)
    metrics['review_top3']=sum(r['gold'] in r['review_alternatives'][:3] for r in columns if r['gold'])
    metrics['wrong_top1']=sum(bool(r['predictions']) and r['gold']!=r['predictions'][0]
                              for r in columns if r['gold'])
    return metrics


def blend(rows,prior,candidate,roles=None,weight=.5):
    adjusted=[]
    for i,(r,p,m) in enumerate(zip(rows,prior,candidate,strict=True)):
        a,b=normalized(p),normalized(m)
        x=(1-weight)*a+weight*b
        if roles is not None and r['entity']=='bom':
            x+=.24*roles[i]
        adjusted.append(x)
    return adjusted


def result_shift(rows,before,after):
    _,prior=details(rows,before)
    _,new=details(rows,after)
    c=Counter()
    for p,n in zip(prior,new,strict=True):
        if f:=p['gold']:
            c['top1_retained']+=f in p['predictions'][:1] and f in n['predictions'][:1]
            c['top1_lost']+=f in p['predictions'][:1] and f not in n['predictions'][:1]
            c['top1_recovered']+=f not in p['predictions'][:1] and f in n['predictions'][:1]
            c['top3_recovered']+=f not in p['predictions'][:3] and f in n['predictions'][:3]
            c['top3_lost']+=f in p['predictions'][:3] and f not in n['predictions'][:3]
    return c


def policy_key(metrics):
    return metrics['top1']+.8*metrics['top3']-.6*(metrics['non_shown']+metrics['trans_shown'])


def run():
    raw={name:get_data(name) for name in dict.fromkeys(('train','errors',*NEW,*EVAL))}
    sets={k:(r,contexts(r,x)) for k,(r,x,_) in raw.items()}
    previous=read(PAST/'classical/results.json')['family_winners'][0]
    old=joblib.load(PAST/'classical'/previous['file'])
    identity,_=joblib.load(PAST/'identity/expert.joblib')
    previous_roles=joblib.load(PAST/'identity/bom-role.joblib')
    bases={k:base_policy(raw[k],identity,old) for k in EVAL}
    archived=score_kind(raw['independent'][0],bases['independent'])
    assert (archived['top1'],archived['top3'],archived['review_top3'])==(120,133,140),archived
    specs=[
        ('historical-column',False,'pairwise',1.,False,False,(96,.055,4)),
        ('historical-document',True,'pairwise',1.,False,False,(96,.055,4)),
        ('pair-25',True,'pairwise',.25,False,True,(96,.055,4)),
        ('pair-50',True,'pairwise',.50,False,True,(96,.055,4)),
        ('pair-100',True,'pairwise',1.,False,True,(96,.055,4)),
        ('pair-curated',True,'pairwise',1.,True,True,(96,.055,4)),
        ('pair-curated-shallow',True,'pairwise',1.,True,True,(128,.035,3)),
        ('list-curated',True,'listwise',1.,True,True,(110,.045,4)),
        ('list-curated-deep',True,'listwise',1.,True,True,(75,.07,6)),
        ('list-historical',True,'listwise',1.,False,True,(110,.045,4)),
    ]
    learned={}
    records={}
    docs=read_panel(OUT,'augmentation')+read_panel(OUT,'extension')
    roles_fit=fit_roles(raw['augmentation'][0]+raw['extension'][0],docs)
    joblib.dump(roles_fit,OUT/'role-models.joblib',compress=3)
    tuning='independent'  # formerly independent, observed in the preceding task
    for label,context,method,fraction,curated,hard,config in specs:
        work=sets if context else {k:(v[0],v[1]) for k,v in raw.items()}
        training=known_examples([work['train'],work['errors']])
        if fraction<1.:
            training=[e for e in training if int(sha(e[0]['id'])[:8],16)%100<int(100*fraction)]
        if curated:
            training+=known_examples([work['augmentation'],work['extension']])
        timer=RunClock()
        model=fit_rank(training,method,config,hard)
        target=OUT/(label+'.joblib')
        joblib.dump(model,target,compress=3)
        records[label]={'settings':model.get_params(deep=False),'columns':len(training),
                        'documents':len({r['id'] for r,_ in training}),'pairs':sum(len(m) for _,m in training),
                        'curated':curated,'hard_negatives':hard,'context':context,'sha256':hash_file(target),
                        'bytes':target.stat().st_size,**timer.finish()}
        records[label]['settings']={k:v for k,v in records[label]['settings'].items()
                                     if v is None or not isinstance(v,float) or np.isfinite(v)}
        learned[label]={k:predictor(model,work[k][1]) for k in EVAL}
        print(label,score_kind(raw[tuning][0],learned[label][tuning]),flush=True)
    # Volume control adds the same number of columns twice. Reweight an existing
    # source in one case, add vetted contrasting roles and formats in the other.
    old_examples=known_examples([sets['train'],sets['errors']])
    curated=known_examples([sets['augmentation'],sets['extension']])
    historical=sorted((e for e in old_examples if e[0]['entity']=='bom'),
                      key=lambda e:sha([e[0]['id'],e[0]['col']]))[:len(curated)]
    model=fit_rank(old_examples+historical,'pairwise',(96,.055,4),True)
    learned['pair-volume-control']={k:predictor(model,sets[k][1]) for k in EVAL}
    target=OUT/'pair-volume-control.joblib'
    joblib.dump(model,target,compress=3)
    records['pair-volume-control']={'columns':len(old_examples)+len(historical),'extra':len(historical),
                                    'comparison':'same count; reweighted historical BOM, no new source',
                                    'sha256':hash_file(target),'bytes':target.stat().st_size}

    base_name=max(learned,key=lambda k:policy_key(score_kind(raw[tuning][0],learned[k][tuning])))
    shapes={k:role_scores(raw[k][0],roles_fit['document']) for k in EVAL}
    component={k:{} for k in EVAL}
    for k in EVAL:
        rows=raw[k][0]
        main=learned[base_name][k]
        for weight in (.3,.5,.7):
            component[k][f'blend-{weight}']=blend(rows,bases[k],main,weight=weight)
            component[k][f'bom-role-{weight}']=blend(rows,bases[k],main,shapes[k],weight=weight)
        component[k]['prior']=bases[k]
        component[k]['prior-original-bom-diagnostic']=old_bom_policy(raw[k],previous_roles)
        component[k]['primary-rank']=main
    # Stacking is trained on the older separate development partition, never on
    # the tuning panel or either new independent panel.
    stack_fit='development'
    def stack_arrays(k):
        return [np.stack((normalized(a),normalized(b),r,x[:,1],x[:,5],x[:,-1]),axis=1)
                for a,b,r,x in zip(bases[k],learned[base_name][k],shapes[k],raw[k][1],strict=True)]
    xs=[]
    ys=[]
    for row,x in zip(raw[stack_fit][0],stack_arrays(stack_fit),strict=True):
        if row['kind']!=UNKNOWN:
            xs.append(x)
            ys.append(label_vector(row))
    stack=LogisticRegression(C=.5,max_iter=400,class_weight='balanced').fit(np.concatenate(xs),np.concatenate(ys))
    joblib.dump(stack,OUT/'stack.joblib',compress=3)
    for k in EVAL:
        component[k]['stack']=[stack.predict_proba(x)[:,1] for x in stack_arrays(k)]
    tune={k:score_kind(raw[tuning][0],s) for k,s in component[tuning].items()}
    winner=max(tune,key=lambda k:policy_key(tune[k]))
    policy={'main_ranker':base_name,'winner':winner,'tuning_reused':tuning,'tuning_metrics':tune,
            'fit_stack':stack_fit,'training_models':{k:v['sha256'] for k,v in records.items()},
            'role_sha256':hash_file(OUT/'role-models.joblib'),'stack_sha256':hash_file(OUT/'stack.joblib')}
    policy_digest=freeze(policy,OUT/'policy.json')
    result={'policy_sha256':policy_digest,'policy':policy,'trials':records,'splits':{}}
    for name in EVAL:
        rows=raw[name][0]
        variants=component[name]
        exact={}
        for entity in sorted({r['entity'] for r in rows}):
            idx=[i for i,r in enumerate(rows) if r['entity']==entity]
            exact[entity]={k:score_kind([rows[i] for i in idx],[vals[i] for i in idx])
                           for k,vals in variants.items()}
        result['splits'][name]={
            'variants':{k:score_kind(rows,s) for k,s in variants.items()},
            'rank_trials':{k:score_kind(rows,s[name]) for k,s in learned.items()},
            'by_entity':exact,'shift':result_shift(rows,bases[name],variants[winner]),
            'former_bom_vs_unmodified_prior':score_kind(rows,raw[name][2]),
        }
        if name in ('holdout','challenge','public-sources'):
            _,columns=details(rows,variants[winner])
            for r,c in zip(rows,columns,strict=True):
                c.update(header=r['header'],sheet=r['sheet'],sample=r['samples'],default_selected=False)
            write(OUT/(name+'-results-columns.json'),columns)
    write(OUT/'results.json',result)
    print('selection',winner,result['splits']['holdout']['variants'][winner],flush=True)
    role_evaluation(roles_fit,raw)


def role_evaluation(fits,raw):
    result={}
    for name in ('holdout','challenge'):
        docs=read_panel(OUT,name)
        gold={(d['id'],i):role for d in docs if d['entity']=='bom' for i,role in enumerate(d['roles'])}
        rows=[r for r in raw[name][0] if (r['id'],r['col']) in gold]
        result[name]={}
        for key,(vect,model) in fits.items():
            predictions=model.predict(role_features(rows,vect,key=='document'))
            count=defaultdict(Counter)
            for row,pred in zip(rows,predictions,strict=True):
                exact=gold[row['id'],row['col']]
                count[exact]['total']+=1
                count[exact]['correct']+=exact==pred
                if exact!=pred:
                    count[exact]['instead_'+pred]+=1
            result[name][key]=count
    write(OUT/'semantic-roles.json',result)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('step',choices=('prepare','train'))
    with threadpool_limits(limits=2):
        {'prepare':prepare,'train':run}[cli.parse_args().step]()


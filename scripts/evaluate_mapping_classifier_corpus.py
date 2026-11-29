"""Run common-scope direct and semantic benchmarks on all audited source tables."""
import argparse
from collections import Counter, defaultdict
import json
import shutil

from catboost import CatBoostRanker
import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from app.ingest.parsing import Cell, FileError, HeaderCol, ParsedFile, ParsedSheet, RawRow
from app.ingest.recommendation import recommend
from evaluate_mapping_bom import contexts, fit_rank, predictor
from evaluate_mapping_research import write
from evaluate_mapping_training import normalized
from mapping_bom_data import OUT as BOM
from mapping_classifier_corpus import DIRECT, MODES, NON, OUT, SEED, TRANSFORM, UNKNOWN
from mapping_generalization_data import OUT as GENERAL, freeze
from mapping_research_data import sha
from mapping_training_classical import as_scores
from mapping_training_common import NONE, RunClock, assemble, hash_file, input_text, label_vector
from mapping_training_data import OUT as PAST
from mapping_training_identity import apply_identity
from mapping_transfer_rank import SemanticTransfer, training_corpora

SCOPES=('bom','inventory')


def load(name):
    return json.loads((OUT/(name+'.json')).read_bytes())


def observed_doc(view,key,entity):
    # This allow-list excludes all corpus labels, generator metadata and gold routes.
    return {'id':key,'entity':entity,'title':' | '.join(view['context']),
            'sheet':view['sheet'],'columns':[{'header':c['header'],'values':[str(v or '') if v!=0 else '0'
             for v in c['values']],'expected':None,'judgement':NON} for c in view['columns']]}


def exact(view,entity):
    n=len(view['columns'][0]['values'])
    heads=[HeaderCol(c['col'],c['name'],c['group']) for c in view['columns']]
    rows=[RawRow(i+1,[Cell(c['values'][i],c['types'][i]) for c in view['columns']]) for i in range(n)]
    sheet=ParsedSheet(view['sheet'],view['header_rows'],heads,rows,len(heads),explicit_range=True)
    parsed=ParsedFile('research.xlsx','xlsx',0,'0'*64,[sheet])
    suggestion,=recommend(parsed,entity,'RESEARCH').sheets
    raw={}
    strong={}
    for col in suggestion.suggestions:
        raw[col.col]=[c.target_field for c in col.suggestions]
        strong[col.col]=[c.target_field for c in col.suggestions if c.method in ('STANDARD_EXACT','ALIAS_STRONG')]
    return raw,strong


def catalog_inputs():
    views={}
    references=[]
    for name in ('original','new-seed'):
        catalog=load(name+'-catalog')['data']
        for f in catalog:
            for i,t in enumerate(f['tables']):
                row={'case':f['key']+':'+str(i),'file':f['file'],'seed':f['seed'],'template':f['template'],
                     'source':f['source'],'partition':f['partition'],'route':f['route'],'range':t['range'],
                     'columns':[{k:c[k] for k in ('col','cell','header','role','state','target','hidden')}
                                for c in t['columns']],'legacy_use':f['historical_use'],'view_keys':{},
                     'errors':t['errors']}
                for mode in MODES if name=='original' else ('reference',):
                    view=t['observed'][mode]
                    if view:
                        fingerprint=sha(view)
                        views[fingerprint]=view
                        row['view_keys'][mode]=fingerprint
                references.append(row)
    return views,references


def baseline_paths():
    trials=json.loads((PAST/'classical/results.json').read_bytes())['family_winners']
    configs={trial['family']:trial for trial in trials}
    return {name:joblib.load(PAST/'classical'/configs[name]['file'])
            for name in ('LightGBM','HistGradientBoosting',trials[0]['family'])},trials[0]['family']


def archived_bom(rows,priors):
    vectorizer,model=joblib.load(PAST/'identity/bom-role.joblib')
    from scipy.sparse import csr_matrix, hstack
    from mapping_training_identity import ProductIdentity
    x=hstack((vectorizer.transform(input_text(r) for r in rows),
              csr_matrix([ProductIdentity.value_shape(r) for r in rows]))).tocsr()
    other=list(model.classes_).index('OTHER')
    scores=[]
    for row,prior,p in zip(rows,priors,model.predict_proba(x),strict=True):
        a=prior.copy()
        for f,value in zip(model.classes_,p,strict=True):
            if f in row['fields'] and row['allowed'][row['fields'].index(f)]:
                a[row['fields'].index(f)]+=.5*(value-p[other])
        scores.append(a)
    return scores


def features():
    views,refs=catalog_inputs()
    # All original views enter every schema scope, including known non-target reports.
    # Additional-seed sources participate only when used for training.
    kept={k for case in refs if case['seed']!=SEED or case['partition']=='train' for k in case['view_keys'].values()}
    engine=SemanticTransfer()
    inherited=engine.cache
    engine.cache=OUT/'vectors'
    engine.cache.mkdir(exist_ok=True)
    for p in inherited.glob('*.npz'):
        q=engine.cache/p.name
        if not q.exists():
            shutil.copyfile(p,q)
    mem,train=training_corpora(engine,GENERAL)
    engine.fit(mem,train)
    fitted,winner=baseline_paths()
    identity,_=joblib.load(PAST/'identity/expert.joblib')
    base_bom=joblib.load(BOM/'list-curated.joblib') if (BOM/'list-curated.joblib').exists() else None
    all_blocks={}
    for entity in SCOPES:
        scene={}
        keys=sorted(kept)
        for i in range(0,len(keys),36):
            batch=keys[i:i+36]
            docs=[observed_doc(views[k],k,entity) for k in batch]
            try:
                bundles=engine.material(docs)
                engine.add_features(bundles)
            except FileError as error:
                print('feature batch retry',str(error),flush=True)
                bundles=[]
                for d in docs:
                    try:
                        b=engine.material([d])[0]
                        engine.add_features([b])
                    except FileError:
                        b=None
                    bundles.append(b)
            for k,d,b in zip(batch,docs,bundles,strict=True):
                view=views[k]
                ranking,exact_only=exact(view,entity)
                if b is None:
                    scene[k]={'rows':[],'matrix':[],'scores':{},'exact':ranking,'strong':exact_only}
                    continue
                rows,x=assemble(d,b)
                for row,c in zip(rows,view['columns'],strict=True):
                    row.update(physical=c['col'],aligned=[str(v) if v is not None else '' for v in c['values']])
                matrix=contexts(rows,x)
                orders,mats,_=engine.weigh(b)
                aux=[]
                for row,rank,source in zip(rows,orders['staged_recovery'],mats['staged_recovery'],strict=True):
                    aux.append(np.asarray([(1.18 if not rank else .12) if f==NONE else
                      1.-.145*rank.index(f) if f in rank else .17*source[row['fields'].index(f)]
                      for f in row['fields']]))
                latest=apply_identity(rows,[.74*normalized(p)+.26*normalized(as_scores(fitted[winner],'sgd',m))
                                            for p,m in zip(aux,x,strict=True)],identity)
                scores={'hold-recovery':aux,'latest-model':latest,
                        'lightgbm':[as_scores(fitted['LightGBM'],'point',m) for m in x],
                        'hist-gradient':[as_scores(fitted['HistGradientBoosting'],'point',m) for m in x],
                        'embedding':[np.append(.50*(h+c),.0) for h,c in zip(b.header,b.context,strict=True)]}
                if entity=='bom':
                    scores['bom-specialist']=archived_bom(rows,aux)
                    if base_bom is not None:
                        scores['prior-ranking']=predictor(base_bom,matrix)
                        scores['prior-combination']=[.55*normalized(a)+.45*normalized(v)
                                                     for a,v in zip(latest,scores['prior-ranking'],strict=True)]
                else:
                    scores['bom-specialist']=latest
                    scores['prior-ranking']=latest
                    scores['prior-combination']=latest
                scene[k]={'rows':rows,'matrix':matrix,'scores':scores,'exact':ranking,'strong':exact_only}
            if i%144==0:
                print('features',entity,min(i+36,len(keys)),'/',len(keys),flush=True)
        all_blocks[entity]=scene
    joblib.dump((views,refs,all_blocks),OUT/'baseline.joblib',compress=3)
    print('baseline ready',len(kept),flush=True)


def train_rows(refs,blocks,entity,partition,extra):
    out=[]
    for case in refs:
        if case['partition']!=partition or (not extra and case['seed']==SEED):
            continue
        key=case['view_keys'].get('reference')
        if key not in blocks[entity]:
            continue
        view=blocks[entity][key]
        gold={g['col']:g for g in case['columns']}
        for row,m in zip(view['rows'],view['matrix'],strict=True):
            g=gold.get(row['physical'])
            if g and g['state']!=UNKNOWN:
                target=g['target'] if g['state']==DIRECT else None
                direct=target.split('.')[1] if target and target.startswith(entity+'.') else None
                out.append((row|{'gold':direct,'kind':DIRECT if direct else NON,'split_source':case['source'],
                                 'source_seed':case['seed']},m))
    return out


def predict_ranks(row,scores):
    order=np.argsort(-scores,kind='stable')
    full=[row['fields'][i] for i in order if row['fields'][i]!=NONE]
    ranked=[row['fields'][i] for i in order if row['fields'][i]!=NONE and row['allowed'][i]]
    return ([] if row['fields'][int(order[0])]==NONE else ranked[:5]),ranked[:5],full


def fit_new(examples,entity):
    models={}
    telemetry={}
    specs=[('lambda', 'listwise',(95,.045,4),True),
           ('lambda-shallow','listwise',(130,.030,3),True),
           ('lambda-unweighted','listwise',(95,.045,4),False),
           ('pairwise','pairwise',(90,.05,4),True)]
    for name,objective,param,hard in specs:
        timer=RunClock()
        model=fit_rank(examples,objective,param,hard)
        models[name]=model
        path=OUT/f'{entity}-{name}.joblib'
        joblib.dump(model,path,compress=3)
        telemetry[name]={'columns':len(examples),'pair_count':sum(len(m) for _,m in examples),'settings':param,
                         'hard':hard,'sha256':hash_file(path),**timer.finish()}
    rows,x=zip(*examples,strict=True)
    timer=RunClock()
    model=CatBoostRanker(loss_function='YetiRankPairwise',iterations=78,depth=4,learning_rate=.05,
                        random_seed=3112,thread_count=2,verbose=False,allow_writing_files=False)
    lengths=[len(m) for m in x]
    model.fit(np.concatenate(x),np.concatenate([label_vector(r) for r in rows]),
              group_id=np.repeat(np.arange(len(lengths)),lengths))
    path=OUT/f'{entity}-catboost.joblib'
    joblib.dump(model,path,compress=3)
    models['catboost']=model
    telemetry['catboost']={'columns':len(examples),'pair_count':sum(lengths),'settings':[78,.05,4],
                           'sha256':hash_file(path),**timer.finish()}
    return models,telemetry


def fit_semantic(views,refs):
    by_view=[]
    for t in refs:
        if t['partition']!='train' or 'reference' not in t['view_keys']:
            continue
        view=views[t['view_keys']['reference']]
        by_col={c['col']:c['role'] for c in t['columns'] if c['state']!=UNKNOWN}
        for c in view['columns']:
            if c['col'] in by_col:
                by_view.append((semantic_text(view,c),by_col[c['col']]))
    vect=TfidfVectorizer(analyzer='char',ngram_range=(2,4),max_features=16000,min_df=2,sublinear_tf=True)
    x=vect.fit_transform([str_ for str_,_ in by_view])
    lr=LogisticRegression(C=2.,max_iter=350).fit(x,[role for _,role in by_view])
    path=OUT/'semantic-roles.joblib'
    joblib.dump((vect,lr),path,compress=3)
    return (vect,lr),{'columns':len(by_view),'class_count':len(lr.classes_),'sha256':hash_file(path)}


def semantic_text(view,col):
    others=[c['header'] for c in view['columns'] if c['col']!=col['col']]
    vals=[str(v) for v in col['values'][:3] if v is not None]
    return ' | '.join([col['header'],col['header'],*vals,' '.join(others[:11]),*view['context'][-2:]])


def benchmark(views,refs,blocks,selected,semantic):
    totals=defaultdict(Counter)
    failures=[]
    rank_defs={}
    for entity,scene in blocks.items():
        for key,block in scene.items():
            for name,arrays in block['scores'].items():
                rank_defs[entity,key,name]={r['physical']:predict_ranks(r,v) for r,v in zip(block['rows'],arrays,strict=True)}
            for policy,k in (('exact', 'strong'),('rapidfuzz','exact')):
                rank_defs[entity,key,policy]={col:(ranking,ranking,ranking) for col,ranking in block[k].items()}
    vec,lr=semantic
    semantic_views={}
    for key in blocks[SCOPES[0]]:
        v=views[key]
        x=vec.transform([semantic_text(v,c) for c in v['columns']])
        ranks=np.argsort(-lr.predict_proba(x),axis=1)[:,:3]
        semantic_views[key]={c['col']:[str(lr.classes_[i]) for i in ids]
                             for c,ids in zip(v['columns'],ranks,strict=True)}
    all_methods=sorted({p for _,_,p in rank_defs})
    for case in refs:
        if case['seed']==SEED:
            continue
        for mode in MODES:
            view=case['view_keys'].get(mode)
            for gold in case['columns']:
                semantic_prediction=semantic_views.get(view,{}).get(gold['col'],[])
                if gold['state']!=UNKNOWN:
                    m=totals['semantic',case['partition'],mode]
                    m['eligible']+=1
                    m['seen_class']+=gold['role'] in lr.classes_
                    m['top1']+=gold['role'] in semantic_prediction[:1]
                    m['top3']+=gold['role'] in semantic_prediction
                trace={}
                for entity in SCOPES:
                    expected=gold['target'] if gold['state']==DIRECT else None
                    target=expected.split('.')[1] if expected and expected.startswith(entity+'.') else None
                    for method in all_methods:
                        p=rank_defs.get((entity,view,method),{}).get(gold['col'],([],[],[]))
                        for group in (case['partition'],'all','template:'+case['template']):
                            s=totals[entity,group,mode,method]
                            if target:
                                s['direct']+=1
                                s['top1']+=target in p[0][:1]
                                s['top3']+=target in p[0][:3]
                                s['raw_top3']+=target in p[2][:3]
                                s['raw_top5']+=target in p[2][:5]
                                s['review_top3']+=target in p[1][:3]
                                s['empty']+=not p[0]
                                s['wrong_top1']+=bool(p[0]) and target!=p[0][0]
                            else:
                                tag=gold['state'].casefold() if gold['state']!=DIRECT else 'other_scope'
                                s[tag]+=1
                                s[tag+'_shown']+=bool(p[0])
                        if method==selected[entity]:
                            trace[entity]=p
                if gold['state']==DIRECT or mode=='reference':
                    failures.append({'case':case['case'],'file':case['file'],'template':case['template'],
                                     'split':case['partition'],'mode':mode,'gold':gold,'predictions':trace,
                                     'semantic_top3':semantic_prediction,'parse_error':case['errors'][mode]})
    write(OUT/'column-audit.json',failures)
    return {'|'.join(k):v for k,v in totals.items()}


def tune_rank(views,refs,blocks):
    selected={}
    manifests={}
    for entity in SCOPES:
        training=train_rows(refs,blocks,entity,'train',True)
        dev=train_rows(refs,blocks,entity,'development',False)
        models,telemetry=fit_new(training,entity)
        results={}
        for name,model in models.items():
            val,_=zip(*dev,strict=True)
            pred=predictor(model,[x for _,x in dev])
            raw=[predict_ranks(row,score) for row,score in zip(val,pred,strict=True)]
            counts=Counter()
            for row,(primary,review,_) in zip(val,raw,strict=True):
                gold=row['gold']
                if gold:
                    counts['top1']+=gold in primary[:1]
                    counts['top3']+=gold in primary[:3]
                    counts['review']+=gold in review[:3]
                else:
                    counts['exposed']+=bool(primary)
            results[name]=counts
        ranker=max(models,key=lambda k:results[k]['top1']+.7*results[k]['top3']-.65*results[k]['exposed'])
        for view in blocks[entity].values():
            if not view['rows']:
                continue
            for name,model in models.items():
                view['scores']['learned-'+name]=predictor(model,view['matrix'])
            fitted=view['scores']['learned-'+ranker]
            prior=view['scores']['latest-model']
            view['scores']['new-ensemble']=[.60*normalized(a)+.40*normalized(b) for a,b in zip(fitted,prior,strict=True)]
        selected[entity]='new-ensemble'
        manifests[entity]={'ranker':ranker,'development':results,'trials':telemetry,'train_tables':len({r['id'] for r,_ in training}),
                           'augmented_columns':sum(r['source_seed']==SEED for r,_ in training),
                           'train_positive':sum(bool(r['gold']) for r,_ in training)}
        print('selected',entity,ranker,results[ranker],flush=True)
    return selected,manifests


def main():
    views,refs,blocks=joblib.load(OUT/'baseline.joblib')
    selected,telemetry=tune_rank(views,refs,blocks)
    semantic,sem_note=fit_semantic(views,refs)
    metadata={'selected':selected,'method_training':telemetry,'semantic':sem_note,
              'source_isolation':{split:sorted({c['source'] for c in refs if c['partition']==split})
                                  for split in ('train','development','calibration','final')}}
    # Durations are telemetry, deliberately excluded from the deterministic selection SHA.
    reference={'selected':selected,'rankers':{k:v['ranker'] for k,v in telemetry.items()},
               'scopes':SCOPES,'source_isolation':metadata['source_isolation']}
    metadata['policy_sha256']=freeze(reference,OUT/'selected-policy.json')
    metadata['metrics']=benchmark(views,refs,blocks,selected,semantic)
    write(OUT/'mapping-results.json',metadata)
    joblib.dump((views,refs,blocks),OUT/'scored.joblib',compress=3)
    print('metrics ready',len(metadata['metrics']),flush=True)


def neural_metrics(ref,blocks,jobs,values):
    ranks={}
    for k,row,ids in jobs:
        if k not in values:
            continue
        entity,view,i=k
        anchor=normalized(blocks[entity][view]['scores']['new-ensemble'][i])
        anchor[ids]=.64*anchor[ids]+.36*normalized(values[k])
        ranks[entity,view,row['physical']]=predict_ranks(row,anchor)
    count=defaultdict(Counter)
    for c in ref:
        if c['seed']==SEED:
            continue
        view=c['view_keys'].get('reference')
        for g in c['columns']:
            for entity in SCOPES:
                found=ranks.get((entity,view,g['col']))
                block=blocks[entity].get(view)
                if block is None:
                    continue
                # Fallback follows the same frozen local scorer for all columns
                # that the neural shortlist does not visit.
                ri=next((i for i,r in enumerate(block['rows']) if r['physical']==g['col']),None)
                baseline=predict_ranks(block['rows'][ri],block['scores']['new-ensemble'][ri]) if ri is not None else ([],[],[])
                shown=found or baseline
                for group in ('all',c['partition']):
                    d=count[entity,group]
                    d['called']+=found is not None
                    if g['state']==DIRECT and g['target'].startswith(entity+'.'):
                        f=g['target'].partition('.')[2]
                        d['direct']+=1
                        d['direct_called']+=found is not None
                        d['top1']+=f in shown[0][:1]
                        d['top3']+=f in shown[0][:3]
                        d['review_top3']+=f in shown[1][:3]
                        d['empty']+=not shown[0]
                    else:
                        state='other_scope' if g['state']==DIRECT else g['state'].casefold()
                        d[state]+=1
                        d[state+'_shown']+=bool(shown[0])
    return {'|'.join(k):v for k,v in count.items()}


def audit_failures():
    views,refs,blocks=joblib.load(OUT/'scored.joblib')
    by_case={r['case']:r for r in refs if r['seed']!=SEED}
    results=[]
    buckets=defaultdict(Counter)
    for row in load('column-audit'):
        gold=row['gold']
        if gold['state']!=DIRECT:
            continue
        scope,field=gold['target'].split('.')
        key=by_case[row['case']]['view_keys'].get(row['mode'])
        same_header=bool(key and by_case[row['case']]['range']['header_row'] in views[key]['header_rows'])
        observation=blocks[scope].get(key,{})
        parsed_col=next((c for c in observation.get('rows',[]) if c['physical']==gold['col']),None)
        guard=None
        if parsed_col and field in parsed_col['fields']:
            guard=parsed_col['guard'][parsed_col['fields'].index(field)]
        shown,review,raw=row['predictions'][scope]
        if shown[:1]==[field]:
            reason='TOP1'
        elif field in shown[:3]:
            reason='TOP2_OR_TOP3'
        elif not key:
            reason='PARSE_UNAVAILABLE'
        elif not same_header:
            reason='MISREAD_HEADER'
        elif not parsed_col:
            reason='COLUMN_UNAVAILABLE'
        elif field not in raw:
            reason='TARGET_NOT_RETRIEVED'
        elif field in review[:3]:
            reason='HOLD_SUPPRESSED'
        elif guard and not parsed_col['allowed'][parsed_col['fields'].index(field)]:
            reason='NATIVE_ELIGIBILITY'
        else:
            reason='RANK_OUTSIDE_TOP3'
        for group in ('all',row['split'],row['template']):
            buckets['|'.join((scope,group,row['mode']))][reason]+=1
        results.append(row|{'reason':reason,'native_guard':guard,'header_aligned':same_header})
    write(OUT/'failure-audit.json',{'summary':buckets,'columns':results})


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('step',choices=('features','train','audit'))
    with threadpool_limits(limits=2):
        {'features':features,'train':main,'audit':audit_failures}[cli.parse_args().step]()


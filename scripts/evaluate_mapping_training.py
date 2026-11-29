"""Combine trained retrieval/reranking policies and validate XLSX workflow offline."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import io
import json

import joblib
import numpy as np
from openpyxl import Workbook, load_workbook
from scipy.stats import beta
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.parsing import FileError
from app.ingest.pipeline import run_preview
from app.ingest.profiling import parse_analysis_file
from app.ingest.validation import normalize_unit
from contracts.interfaces.xlsx import XlsxTableSelection
from evaluate_mapping_research import write
from mapping_generalization_data import TRANSFORM, UNKNOWN, freeze
from mapping_generalization_templates import reference_signatures, recommend as legacy_template
from mapping_hold_recall_workflow import catalog
from mapping_research_data import sha
from mapping_training_common import NONE, RunClock, assemble, center_by_column, details, dev_key, hash_file, load_groups
from mapping_training_data import OUT, read_panel
from mapping_training_identity import apply_identity, state
from mapping_transfer_rank import SemanticTransfer, comparison, training_corpora
from mapping_transfer_data import OUT as ARCHIVED
from mapping_transfer_templates import RouteModel, template_training
from mapping_generalization_data import OUT as GENERALIZATION


SPLITS=('development','calibration','independent','public_regression')


def read(path):
    return json.loads(path.read_bytes())


def normalized(array):
    spread=float(np.ptp(array))
    return (array-np.min(array))/spread if spread>1e-9 else np.zeros_like(array)


def score_block(rows, classical, cross, embedding, experts, x, *, meta=None):
    cases={}
    for name in ('classical','expert','cross','embed','combine','e5_to_cross','bm25_e5_to_cross','hgb_to_rank',
                 'lightgbm_to_cross','domain_to_rank','forward_reverse','stacked'):
        cases[name]=[]
    for row,a,c,e,s,features in zip(rows,classical,cross,embedding,experts,x,strict=True):
        n=len(a)-1
        na=normalized(a); nc=normalized(c); ne=normalized(e); ns=normalized(s)
        cases['classical'].append(a)
        cases['expert'].append(s)
        cases['cross'].append(c)
        cases['embed'].append(e)
        cases['combine'].append(.65*na+.25*nc+.10*ne)
        for name,candidates,rerank in [
            ('e5_to_cross',np.argsort(-ne[:n],kind='stable')[:5],nc),
            ('bm25_e5_to_cross',np.argsort(-(.66*ne[:n]+.34*features[:n,13]),kind='stable')[:5],nc),
            ('hgb_to_rank',row['reference_ranks'].get('hgb',[])[:5] if n else [],na),
            ('lightgbm_to_cross',np.argsort(-na[:n],kind='stable')[:5],nc),
            ('domain_to_rank',np.argsort(-ns[:n],kind='stable')[:5],na),
            ('forward_reverse',np.argsort(-(.68*ne[:n]+.32*features[:n,7]),kind='stable')[:5],na),
        ]:
            arr=rerank.copy()-5.
            arr[list(candidates)]=rerank[list(candidates)]
            # Retain candidates outside the first retrieval window at the end for examination.
            arr[-1]=rerank[-1]
            cases[name].append(arr)
        z=np.stack((na,nc,ne,ns,features[:,2],features[:,8],features[:,-1]),axis=1)
        cases['stacked'].append(z if meta is None else meta.predict_proba(z)[:,1])
    return cases


def input_block(split, cross_dir, embed_dir):
    rows,x,y,lengths=load_groups(split)
    with np.load(OUT/'classical'/(split+'-rank-scores.npz'),allow_pickle=False) as data:
        raw=data['best']
        experts=data['experts']
        light=data['lightgbm'] if 'lightgbm' in data.files else raw
    with np.load(cross_dir/(split+'-scores.npz'),allow_pickle=False) as data:
        co=data['after']
    with np.load(embed_dir/(split+'-scores.npz'),allow_pickle=False) as data:
        em=data['after']
    return rows,center_by_column(x,lengths),center_by_column(y,lengths),[
        center_by_column(s,lengths) for s in (raw,co,em,experts,light)]


def fold(row):
    return int(sha256(row['id'].encode()).hexdigest()[:8],16)%3==0


def confidence(cal_rows,cal_scores,eval_rows,eval_scores):
    levels=[0.55,0.65,0.75,0.85,0.90,0.95,0.98]
    def get_vectors(rows,scores,*,include_unknown=False):
        _, scored=details(rows,scores)
        result=[]
        for row,s in zip(rows,scored,strict=True):
            if not s['predictions'] or (row['kind']==UNKNOWN and not include_unknown):
                continue
            pred=s['predictions'][0]
            features=[s['margin'],s['scores'][pred]-s['scores'][NONE],
                      float(row['guard'][row['fields'].index(pred)] is None)]
            result.append((row,features,None if row['kind']==UNKNOWN else int(row['gold']==pred),pred))
        return result
    cal=get_vectors(cal_rows,cal_scores)
    def first_family(r):
        # Suffix is a form variant of the calibration generator.
        return r['id'].rsplit('-',1)[0]
    learn=[item for item in cal if int(sha(first_family(item[0]))[:8],16)%2==0]
    valid=[item for item in cal if item not in learn]
    if not learn or len({r[2] for r in learn})<2:
        return {'note':'insufficient calibration outcomes','high':0,'low':0}
    estimator=LogisticRegression(C=.35).fit([r[1] for r in learn],[r[2] for r in learn])
    def bands(items,pred):
        result={}
        for t in levels:
            members=[r for r,p in zip(items,pred,strict=True) if p>=t and r[1][-1]]
            correct=sum(r[2]==1 for r in members)
            wrong=sum(r[2]==0 for r in members)
            p_lb=float(beta.ppf(.05,correct,wrong+1)) if correct else 0.
            result[f'{t:.2f}']={'correct':correct,'wrong':wrong,'unadjudicated':len(members)-correct-wrong,'lower95':p_lb}
        return result
    pred=lambda items: estimator.predict_proba([r[1] for r in items])[:,1] if items else []
    # Fixed sizing and no independent outcomes used in default selection.
    va=bands(valid,pred(valid))
    eligible=[float(k) for k,v in va.items() if v['lower95']>=.95 and v['wrong']==0]
    threshold=min(eligible) if eligible else None
    ev=get_vectors(eval_rows,eval_scores,include_unknown=True)
    estimates=pred(ev)
    eval_bands=bands(ev,estimates)
    high=[{'document':r['id'],'column':r['col']+1,'field':field,'probability':float(p),
           'correct':None if acc is None else bool(acc)}
          for (r,v,acc,field),p in zip(ev,estimates,strict=True)
          if threshold is not None and p>=threshold and bool(v[-1])]
    eva={k:dict(eval_bands[k]) for k in eval_bands}
    return {'fit_columns':len(learn),'risk_columns':len(valid),'risk':va,'bands':eva,
            'eligible_threshold':threshold,'observed_high':len(high),
            'observed_high_correct':sum(r['correct'] is True for r in high),
            'observed_high_unadjudicated':sum(r['correct'] is None for r in high),
            'default_policy':'review only until confirmed on independent risk strata','low_review_columns':len(ev)-len(high),
            'eligible_estimates':high}


def mix():
    out=OUT/'combined'
    out.mkdir(exist_ok=True)
    cross_candidates=[p for p in (OUT/'cross-encoder',OUT/'multilingual-cross') if (p/'results.json').is_file()]
    cross=max(cross_candidates,key=lambda p:max(dev_key(t['development']) for t in read(p/'results.json')['trials']))
    embeddings=[p for p in (OUT/'e5-layer',OUT/'e5-full',OUT/'e5-lora',OUT/'e5-projection') if (p/'results.json').is_file()]
    embed=max(embeddings,key=lambda p:dev_key(read(p/'results.json')['partitions']['development']['after']))
    inputs={k:input_block(k,cross,embed) for k in SPLITS}
    identity,app=joblib.load(OUT/'identity'/'expert.joblib')
    dev,bx,by,arrays=inputs['development']

    def prior_for(split):
        with np.load(OUT/(split+'-prior-scores.npz'),allow_pickle=False) as stored:
            return center_by_column(stored['scores'],stored['sizes'])

    def variants(rows,x,arrays,prior,meta=None):
        a,c,e,s,l=arrays
        result=score_block(rows,a,c,e,s,x,meta=meta)
        for i,(row,ca,cr) in enumerate(zip(rows,l,c,strict=True)):
            n=len(ca)-1
            nc=normalized(cr)
            selected=np.argsort(-ca[:n],kind='stable')[:5]
            result['lightgbm_to_cross'][i]=nc-5.
            result['lightgbm_to_cross'][i][selected]=nc[selected]
            result['lightgbm_to_cross'][i][-1]=nc[-1]
        result['identity_rerank']=apply_identity(rows,result['classical'],identity)
        result['prior_plus_trained']=[.74*normalized(o)+.26*normalized(n) for o,n in zip(prior, a,strict=True)]
        result['prior_with_identity']=apply_identity(rows,prior,identity)
        result['prior_trained_identity']=apply_identity(rows,result['prior_plus_trained'],identity)
        return result

    observed=variants(dev,bx,arrays,prior_for('development'))
    selection=[i for i,row in enumerate(dev) if fold(row) and row['kind']!=UNKNOWN]
    matrix=np.concatenate([observed['stacked'][i] for i in selection])
    targets=np.concatenate([by[i] for i in selection])
    meta=LogisticRegression(C=.35,max_iter=300).fit(matrix,targets)
    val=[i for i,row in enumerate(dev) if not fold(row)]
    scored=variants(dev,bx,arrays,prior_for('development'),meta)
    compare={name:details([dev[i] for i in val],[s[i] for i in val])[0] for name,s in scored.items()}
    winner=max(compare,key=lambda name:dev_key(compare[name]))
    policy={'variant':winner,'cross':cross.name,'embed':embed.name,'dev':compare,'fold_fit_rows':len(selection),
            'fold_selection_rows':len(val),'stack_coefs':meta.coef_.tolist(),'stack_intercept':meta.intercept_.tolist(),
            'sources':{p.name:hash_file(p/'results.json') for p in (cross,embed,OUT/'classical',OUT/'identity')}}
    frozen=freeze(policy,out/'policy.json')
    report={'policy_sha256':frozen,'policy':policy,'datasets':{}}
    selected={}
    for name,(rows,x,y,arr) in inputs.items():
        trials=variants(rows,x,arr,prior_for(name),meta)
        selected[name]=trials[winner]
        report['datasets'][name]={label:details(rows,p)[0] for label,p in trials.items()}
        recorded=details(rows,trials[winner])[1]
        probs=app.predict_proba([block[-1] for block in x])
        for r,column,h in zip(rows,recorded,probs,strict=True):
            column['semantic_applicability']={str(label):float(v) for label,v in zip(app.classes_,h,strict=True)}
            column['state']=state(r,column,column['semantic_applicability'])
            column['default_selected']=False
        write(out/(name+'-columns.json'),recorded)
    report['by_entity']={}
    for split in ('independent','public_regression'):
        rows=inputs[split][0]
        baseline_scores=prior_for(split)
        report['by_entity'][split]={}
        for entity in sorted({row['entity'] for row in rows}):
            indices=[i for i,row in enumerate(rows) if row['entity']==entity]
            entity_rows=[rows[i] for i in indices]
            report['by_entity'][split][entity]={
                'prior':details(entity_rows,[baseline_scores[i] for i in indices])[0],
                'selected':details(entity_rows,[selected[split][i] for i in indices])[0],
            }
    report['confidence']=confidence(inputs['calibration'][0],selected['calibration'],
                                   inputs['independent'][0],selected['independent'])
    chosen=read(out/'independent-columns.json')
    prior=read(OUT/'same-holdout-baseline-columns.json')
    old={(r['id'],r['col']):r['rank'] for r in prior}
    shift=Counter()
    high={(r['document'],r['column']) for r in report['confidence'].get('eligible_estimates',[])}
    for row in chosen:
        key=row['id'],row['col']
        if (row['id'],row['col']+1) in high:
            # This is a shadow suggestion. The production default remains unavailable.
            row['state']='HIGH_CONFIDENCE'
        if target:=row['gold']:
            direct=target in row['predictions'][:1]
            former=target in old[key][:1]
            shift['top1_retained']+=former and direct
            shift['top1_lost']+=former and not direct
            shift['top1_recovered']+=not former and direct
            shift['top3_lost']+=target in old[key][:3] and target not in row['predictions'][:3]
            shift['top3_recovered']+=target in row['predictions'][:3] and target not in old[key][:3]
            shift['review_top3']+=target in row['review_alternatives'][:3]
            shift['low_review_top3']+=row['state']!='HIGH_CONFIDENCE' and target in row['review_alternatives'][:3]
    write(out/'independent-columns.json',chosen)
    report['relative_to_same_input_baseline']=shift
    report['retrieval']={}
    for name in ('independent','public_regression'):
        rows,features,_,arr=inputs[name]
        e=arr[2]
        l=arr[4]
        tp=Counter(total=0)
        for r,x,z,a in zip(rows,features,e,l,strict=True):
            if not r['gold']:
                continue
            tp['total']+=1
            if r['gold'] not in r['fields']:
                continue
            j=r['fields'].index(r['gold'])
            for label,sc in [('embedding',z),('bm25_plus_embedding',.66*normalized(z)+.34*x[:,13]),('lightgbm',a)]:
                order=np.argsort(-sc[:-1],kind='stable')
                tp[label+'_top5']+=j in order[:5]
                tp[label+'_top10']+=j in order[:10]
        report['retrieval'][name]=tp
    write(out/'results.json',report)
    print(winner,report['datasets']['independent'][winner],report['confidence'],flush=True)


def baseline():
    clock=RunClock()
    engine=SemanticTransfer()
    engine.cache=OUT/'vectors'
    mem,train=training_corpora(engine,GENERALIZATION)
    engine.fit(mem,train)
    old=read_panel(ARCHIVED,'company_synthetic')
    check=comparison(engine.score(old),'staged_recovery')
    if (check['top1'],check['top3'])!=(84,109):
        raise ValueError('Archived baseline does not reproduce')
    docs=read_panel(OUT,'independent')
    conditioned=engine.score(docs)
    report={'archived':check,'new_positional':comparison(conditioned,'staged_recovery'),**clock.finish()}
    ranks=encode_prior('independent',conditioned)
    encode_prior('development',engine.score(old+read_panel(GENERALIZATION,'workbook')))
    encode_prior('public_regression',engine.score(read_panel(ARCHIVED,'public_observed')+read_panel(ARCHIVED,'public_derived')+
                                                read_panel(ARCHIVED,'public_wms')))
    write(OUT/'same-holdout-baseline.json',report)
    write(OUT/'same-holdout-baseline-columns.json',ranks)
    calibration_prior(engine)
    print(report)


def encode_prior(split, scored):
    known={}
    for doc, orders, matrices, _, bundle in scored:
        pred=orders.get('staged_recovery',[[]]*len(doc['columns']))
        for i,rank in enumerate(pred):
            pair={f:float(matrices['staged_recovery'][i,j]) for j,f in enumerate(bundle.frame.item.fields)} if bundle else {}
            known[doc['id'],i]=(rank,pair)
    metadata,_,_,sizes=load_groups(split)
    scores=[]
    for row in metadata:
        rank,pair=known[row['id'],row['col']]
        for field in row['fields']:
            value=(1.18 if not rank else .12) if field==NONE else (
                1.-.145*rank.index(field) if field in rank else .17*pair.get(field,0.))
            scores.append(value)
    np.savez_compressed(OUT/(split+'-prior-scores.npz'),scores=np.asarray(scores),sizes=sizes)
    return [{'id':r['id'],'col':r['col'],'gold':r['gold'],'rank':known[r['id'],r['col']][0]} for r in metadata]


def calibration_prior(engine=None):
    engine=engine or SemanticTransfer()
    engine.cache=OUT/'vectors'
    mem,train=training_corpora(engine,GENERALIZATION)
    calibration=read_panel(GENERALIZATION,'cal_risk')
    excluded={r['id'] for r in calibration}
    included=[r for r in train if r['id'] not in excluded]
    if excluded.intersection(r['id'] for r in mem):
        raise ValueError('Calibration document appears in retrieval memory')
    report=engine.fit(mem,included)
    bundles=engine.material(calibration)
    engine.add_features(bundles)
    candidate_blocks=[block for doc,bundle in zip(calibration,bundles,strict=True)
                      for block in assemble(doc,bundle,tag='calibration')[1]]
    _, archived_matrix, _, _=load_groups('calibration')
    identical=bool(np.array_equal(np.concatenate(candidate_blocks),archived_matrix))
    if not identical:
        raise ValueError('Calibration candidate features depend on the excluded labels')
    encode_prior('calibration',engine.score(calibration))
    write(OUT/'calibration-prior-refit.json',
          {'training':report,'training_data_sha256':sha(included),'excluded_calibration_documents':len(excluded),
           'candidate_features_equal_after_refit':identical,'retrieval_memory_disjoint':True})


def workflow():
    # Template search consumes source structures only. The projection itself uses the
    # independent authoring data as explicitly confirmed source coordinates.
    scope=OUT/'workflows'
    scope.mkdir(exist_ok=True)
    train,_=template_training()
    router=RouteModel(train)
    docs=read_panel(OUT,'independent')
    count=Counter(files=len(docs),strict_ok=0,positional_ok=len(docs),template_eligible=0,template_correct=0,
                  template_wrong=0,legacy_template_correct=0,legacy_template_wrong=0,
                  attempted=0,validation_pass=0,unchanged_values=0,xlsx_unchanged_values=0,total_values=0)
    templates,references=catalog(),reference_signatures()
    results=[]
    for d in docs:
        cols=d['positions']
        path=OUT/'workbooks'/d['file']
        selection=XlsxTableSelection(sheet=d['sheet'],source_sha256=d['source_sha256'],header_row=5,
                                     data_start_row=6,data_end_row=12,first_col=cols[0]['position'],last_col=cols[-1]['position'])
        former_route=None
        try:
            parsed=parse_analysis_file(d['file'],path.read_bytes(),selection)
            former_route=legacy_template(parsed,templates,references)['template']
            blocked=None
            count['strict_ok']+=1
        except FileError as error:
            blocked=error.code
        route,_=router.retrieve(d)
        intended=d['template_expected']
        count['template_eligible']+=intended is not None
        count['template_correct']+=bool(route and route==intended)
        count['template_wrong']+=bool(route and route!=intended)
        count['legacy_template_correct']+=bool(former_route and former_route==intended)
        count['legacy_template_wrong']+=bool(former_route and former_route!=intended)
        status={'id':d['id'],'sheet':d['sheet'],'source_sha256':d['source_sha256'],'original_error':blocked,
                'route':route,'legacy_route':former_route,'expected':intended,'approval_available':False,
                'registration_bypassed':False}
        if intended in ENTITY_FIELDS:
            target=d['entity']
            pairs=[(col['expected'],audit) for col,audit in zip(d['columns'],cols,strict=True) if col['expected']]
            required=[f for f,v in ENTITY_FIELDS[target].items() if v['required']]
            missing=sorted(set(required)-{f for f,_ in pairs})
            units=[{'field':f,'source_cell':raw['cell'],'raw':raw['value']}
                   for f,audit in pairs if f in ('unit','base_unit')
                   for raw in audit['raw'] if raw['value'] and normalize_unit(str(raw['value'])) is None]
            fields=list(dict.fromkeys([*required,*[f for f,_ in pairs]]))
            indexed={f:audit for f,audit in pairs}
            book=Workbook()
            sheet=book.active
            sheet.title='Standard'
            sheet.append(fields)
            text=io.StringIO(newline='')
            writer=csv.writer(text)
            writer.writerow(fields)
            lineage=[]
            for j in range(7):
                rec=[]
                for field in fields:
                    raw=indexed[field]['raw'][j] if field in indexed else None
                    value=raw['value'] if raw and raw['type']!='f' else ''
                    rec.append(value)
                    if raw and raw['type']!='f':
                        lineage.append({'field':field,'source_cell':raw['cell'],'source_sheet':d['sheet'],
                                        'value':value,'target_row':j+2})
                writer.writerow(rec)
                sheet.append(rec)
                for i,value in enumerate(rec,1):
                    if isinstance(value,str):
                        sheet.cell(j+2,i).data_type='s'
            output=text.getvalue().encode('utf-8')
            token=d['id']
            csv_name=token+'.csv'
            (scope/csv_name).write_bytes(output)
            xlsx_path=scope/(token+'.xlsx')
            book.save(xlsx_path)
            book.close()
            view=run_preview(csv_name,output,target)
            reproduced=list(csv.DictReader(io.StringIO(output.decode('utf-8'))))
            retained=sum(str(row['value'])==reproduced[row['target_row']-2][row['field']] for row in lineage)
            roundtrip=load_workbook(xlsx_path,read_only=True,data_only=False)
            try:
                copied=dict(zip(fields,zip(*list(roundtrip.active.values)[1:],strict=True),strict=True))
                xlsx_retained=sum(row['value']==copied[row['field']][row['target_row']-2] for row in lineage)
            finally:
                roundtrip.close()
            count['attempted']+=1
            count['validation_pass']+=view.status=='READY_FOR_APPROVAL'
            count['unchanged_values']+=retained
            count['xlsx_unchanged_values']+=xlsx_retained
            count['total_values']+=len(lineage)
            status.update(missing_required=missing,unit_issues=units,
                          transform_columns=[audit['id'] for col,audit in zip(d['columns'],cols,strict=True)
                                             if col['judgement']==TRANSFORM],
                          state='MISSING_REQUIRED_FIELD' if missing else 'REVIEW_REQUIRED',
                          validation=view.status,blocking_errors=view.blocking_error_count,lineage=lineage,filename=csv_name,
                          guidance='Confirm allowed source units, explicit trade dates and all missing mandatory fields.')
        results.append(status)
    report={'metrics':count,'documents':results}
    write(scope/'results.json',report)
    print(dict(count),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase',choices=('baseline','calibration-prior','mix','workflow'))
    with threadpool_limits(limits=2):
        {'baseline':baseline,'calibration-prior':calibration_prior,'mix':mix,'workflow':workflow}[parser.parse_args().phase]()

"""Separate refinement after inspecting the first new panel, scored on new structural forms."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
import json
import random
import shutil

import joblib
import numpy as np
from openpyxl import Workbook
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from evaluate_mapping_bom import (
    EVAL, base_policy, blend, contexts, get_data, policy_key, predictor, prior_scores, result_shift, role_features,
    role_scores, scalar_features, score_kind,
)
from evaluate_mapping_generalization import model_input
from evaluate_mapping_research import write
from evaluate_mapping_training import normalized
from mapping_bom_data import EXTRA, OUT, SYMBOLS
from mapping_generalization_data import OUT as GENERAL, UNKNOWN, document, freeze
from mapping_research_data import sha
from mapping_training_common import NONE, RunClock, assemble, center_by_column, details, hash_file
from mapping_training_data import OUT as PAST, positional_rows, read_panel
from mapping_transfer_rank import SemanticTransfer, training_corpora

STRUCTURAL = [
    ('casting','Foundry travelers',
     'B R C L O Q U T Y X V', 'Traveler root|Stock leaving mould|Charge stock issued|Traveler order|Pours released|Charge for the traveler basis|Foundry draw measure|Fraction passing inspection|Additional stock allowance (decimal)|Shipment count unit|Drawing mark'),
    ('elastomer','Elastomer shop standard',
     'C R O Q B U S E L F K', 'Mixing material tag|Articles released from press|Nominal number molded|Material draw for nominal run|Process specification|Charged amount measure|Release window opens|Release window ends|Input item slot|Draw per article|Percent waste factor'),
    ('subrack','Subrack sheet cut layout',
     'B R C O Q G V L U N', 'Master rack list|Output warehouse identity|Consumed warehouse identity|Standard run result count|Spec run material requisition|Workorder draw to date|Engineering series|Component position|Input unit|Purchasing title'),
    ('rework','Matrice de consommation pour fabrication',
     'R C B U Q O Y V L S', 'Article livré par atelier|Référence de matière retirée|Clef recette montage|Unité mouvement usine|Matière consommée selon base nominale|Base nominale de sortie|Surconsommation en fraction|Version de montage|Ordinal du détail|Version applicable dès'),
    ('packing-kr','포장 구성 작업기준',
     'B R C P N L Q O U X J', '포장 표준 문서 식별|입고 완성 품번|지급 자재 품번|완성 포장 명칭|지급 물품 호칭|출고 명세 순서|표준 팩 묶음당 소모|표준 묶음 결과 개수|소모품 계량 기준|완성 포장품 단위|지급 단가'),
    ('fixture-jp','治具加工投入明細',
     'B R C Q U O V E L K Y', '治具工程構成台帳番号|治具完成側の識別子|引落対象部品の識別|基準生産分の引落量|消費計量単位|基準の完成数|治具図面改訂|使用終了年月日|子部品行位置|廃棄の百分率|消費上乗せ係数'),
]


def fresh_rows(roles,index):
    """Use a separate construction method with overlapping ID syntax and varying cardinalities."""
    rng=random.Random(193117+index*329)
    token=lambda: f'{rng.randrange(110000,970000)}-{rng.choice("KLMQ")}'
    out=[]
    for group,num_lines in enumerate((3+index%2,5,2)):
        item,recipe=token(),token()
        output=rng.choice((3,11,17,27,36))
        start=datetime(2052,2+group,7+index)
        finish=datetime(2053,4+group,11+index)
        for n in range(num_lines):
            qty=round(rng.uniform(.17,81.12),4)
            each=round(qty/output,8)
            d={
                'bom_id':recipe,'product_id':item,'component_id':token(),'line_no':str(100+9*n),
                'base_qty':output,'qty_per':qty,'unit_single_usage':each,
                'order_total':round(qty*rng.choice((3,5,9)),4),'unit':rng.choice(('kg','g','EA')),
                'parent_unit':('EA','kg')[index%2],'bom_version':f'R{1+group}.{index}',
                'valid_from':start.strftime('%Y-%m-%d'),'valid_to':finish.strftime('%Y-%m-%d'),
                'scrap_rate':round(rng.uniform(.017,.120),4),'percent_loss':round(rng.uniform(1.01,8.29),3),
                'yield_fraction':round(rng.uniform(.71,.95),4),'parent_name':['Tall die assembly','Fan housing','Square sleeves'][group],
                'component_name':['Round aluminum ring','Insert wire duct','Fused lead'][n%3],
                'amount':round(rng.uniform(19.31,300),2),
            }
            out.append([d[k] for k in roles])
    return out


def create_structural():
    panel=OUT/'structural-panel.json'
    if panel.exists():
        docs=read_panel(OUT,'structural')
        if any(sha256((OUT/'workbooks'/d['file']).read_bytes()).hexdigest()!=d['source_sha256'] for d in docs):
            raise ValueError('Structural workbook SHA mismatch')
        return docs
    docs=[]
    for i,(key,title,layout,labels) in enumerate(STRUCTURAL):
        header=labels.split('|')
        roles=[SYMBOLS[k] for k in layout.split()]
        body=fresh_rows(roles,i)
        file=OUT/'workbooks'/('structural-'+key+'.xlsx')
        book=Workbook()
        cover=book.active
        cover.title='Internal routing'
        cover['A1']='Footer costs outside the selected table'
        s=book.create_sheet('Released contents')
        if i%2:
            s.merge_cells('C1:F1')
        s['C1']=title
        for col,text in enumerate(header,3):
            s.cell(3,col,text)
        for row,values in enumerate(body,4):
            for col,value in enumerate(values,3):
                s.cell(row,col,value)
        book.save(file)
        book.close()
        h,b,coords=positional_rows(file,s.title,(3,),3,2+len(header),4,3+len(body))
        docs.append(document('structural-'+key,'bom',title,h,b,[EXTRA.get(k,k) for k in roles],
                             family='structural-'+key,roles=roles,positions=coords,sheet=s.title,
                             file=file.name,source_sha256=sha256(file.read_bytes()).hexdigest()))
    freeze(docs,panel)
    return docs


def prepare_structural():
    docs=create_structural()
    engine=SemanticTransfer()
    previous=engine.cache
    engine.cache=OUT/'vectors'
    engine.cache.mkdir(exist_ok=True)
    for path in previous.glob('*.npz'):
        target=engine.cache/path.name
        if not target.exists():
            shutil.copyfile(path,target)
    memory,train=training_corpora(engine,GENERAL)
    all_sources=memory+train+sum([read_panel(OUT,k) for k in ('augmentation','extension','holdout','challenge')],[])
    seen={sha(model_input(d)) for d in all_sources}
    if any(sha(model_input(d)) in seen for d in docs):
        raise ValueError('Duplicate structural input')
    engine.fit(memory,train)
    bundles=engine.material(docs)
    engine.add_features(bundles)
    rows,features=[],[]
    for doc,bundle in zip(docs,bundles,strict=True):
        records,mats=assemble(doc,bundle,tag='structural')
        for r,c in zip(records,doc['columns'],strict=True):
            r['aligned']=c['values']
        rows+=records
        features+=mats
    freeze(rows,OUT/'structural-groups.json')
    np.savez_compressed(OUT/'structural-features.npz',x=np.concatenate(features),sizes=[len(m) for m in features],
                        prior=np.concatenate(prior_scores(docs,bundles,rows,engine)))
    return rows,features,prior_scores(docs,bundles,rows,engine)


def prior_resources():
    r=json.loads((OUT/'results.json').read_bytes())
    previous=json.loads((PAST/'classical/results.json').read_bytes())['family_winners'][0]
    old=joblib.load(PAST/'classical'/previous['file'])
    identity,_=joblib.load(PAST/'identity/expert.joblib')
    roles=joblib.load(OUT/'role-models.joblib')
    model=joblib.load(OUT/(r['policy']['main_ranker']+'.joblib'))
    return identity,old,roles,model


def neural_compare(name,rows,anchor):
    result={}
    for stage in ('cross','e5'):
        with np.load(OUT/stage/(name+'.npz'),allow_pickle=False) as data:
            after=iter(center_by_column(data['after'],data['sizes']))
        score=[.82*normalized(a)+.18*normalized(next(after)) if r['entity']=='bom' else a
               for r,a in zip(rows,anchor,strict=True)]
        result['add-'+stage]=score
    return result


def trials(raw,resources,name):
    rows,features,_=raw
    identity,old,roles,model=resources
    base=base_policy(raw,identity,old)
    ordinary=predictor(model,contexts(rows,features))
    anchor=blend(rows,base,ordinary,role_scores(rows,roles['document']),weight=.5)
    variants={'prior':base,'first-study-selection':anchor}
    for fit in ('column','document'):
        probability=role_scores(rows,roles[fit],context=(fit=='document'))
        variants['role-only-'+fit]=[p if r['entity']=='bom' else a for p,r,a in zip(probability,rows,anchor,strict=True)]
        for threshold in (.35,.55,.75):
            out=[]
            for row,p,a in zip(rows,probability,anchor,strict=True):
                scores=normalized(a)
                j=int(p.argmax())
                if row['entity']=='bom' and row['allowed'][j] and p[j]>=threshold:
                    scores=.30*scores+.70*normalized(p)
                out.append(scores)
            variants[f'{fit}-{threshold}']=out
    if name in EVAL:
        variants.update(neural_compare(name,rows,anchor))
    return variants


def role_ablation(resources,name):
    rows=get_data(name)[0]
    docs=read_panel(OUT,name)
    labels={(d['id'],i):gold for d in docs if d['entity']=='bom' for i,gold in enumerate(d['roles'])}
    applicable=[r for r in rows if (r['id'],r['col']) in labels]
    vect,model=resources[2]['column']
    inputs={
        'full':applicable,
        'header-only':[r|{'samples':[],'aligned':[],'format_text':''} for r in applicable],
        'value-only':[r|{'header':''} for r in applicable],
    }
    return {k:sum(int(labels[r['id'],r['col']]==role) for r,role in zip(applicable,model.predict(role_features(v,vect,False)),strict=True))
            for k,v in inputs.items()}|{'columns':len(applicable)}


def run():
    OUT.mkdir(exist_ok=True)
    docs=create_structural()
    dependencies=prior_resources()
    observed=get_data('holdout')
    retrospective=get_data('independent')
    trial=trials(observed,dependencies,'holdout')
    regression=trials(retrospective,dependencies,'independent')
    eligible=('first-study-selection','column-0.35','column-0.55','column-0.75','document-0.35','document-0.55','document-0.75')
    comparison={k:score_kind(observed[0],s) for k,s in trial.items()}
    old={k:score_kind(retrospective[0],s) for k,s in regression.items()}
    winner=max(eligible,key=lambda name:policy_key(comparison[name])+.85*policy_key(old[name]))
    frozen=freeze({'winner':winner,'observed_tune':comparison,'older_regression_tune':old,
                   'structural_sha256':sha(docs),'eligible':eligible},OUT/'refinement-policy.json')
    structural=prepare_structural()
    prepared={'structural':structural,'challenge':get_data('challenge'),'public-sources':get_data('public-sources')}
    report={'policy_sha256':frozen,'winner':winner,'evaluations':{},
            'ablation':role_ablation(dependencies,'holdout')}
    for name,set_ in prepared.items():
        measures=trials(set_,dependencies,name)
        report['evaluations'][name]={'variants':{k:score_kind(set_[0],s) for k,s in measures.items()},
                                    'shift':result_shift(set_[0],measures['prior'],measures[winner])}
        _,columns=details(set_[0],measures[winner])
        details_by_source={d['id']:d for d in docs} if name=='structural' else {}
        for row,rec in zip(set_[0],columns,strict=True):
            doc=details_by_source.get(row['id'])
            rec.update(header=row['header'],samples=row['samples'],sheet=row['sheet'],default_selected=False)
            if doc:
                rec['source']=doc['positions'][row['col']]
        write(OUT/(name+'-refined-columns.json'),columns)
    write(OUT/'refinement-results.json',report)
    print(winner,report['evaluations']['structural']['variants'][winner],flush=True)


def abstract_features(rows,vectorizer,fit=False):
    # Hide raw value strings, retaining only numerical shapes and relative
    # repetition. This prevents learning a generated part-key namespace.
    texts=[r['header']+' | '+ ' | '.join(r['neighbors']) for r in rows]
    chars=vectorizer.fit_transform(texts) if fit else vectorizer.transform(texts)
    by_doc=defaultdict(list)
    features=[scalar_features(r)[0] for r in rows]
    for row,vector in zip(rows,features,strict=True):
        by_doc[row['id']].append(vector)
    relative=[np.concatenate((v,v-np.mean(by_doc[r['id']],axis=0))) for r,v in zip(rows,features,strict=True)]
    return hstack((chars,csr_matrix(relative))).tocsr()


def abstract_train():
    curated=[r for k in ('augmentation','extension') for r in get_data(k)[0]]
    docs=read_panel(OUT,'augmentation')+read_panel(OUT,'extension')
    labels={(d['id'],i):role for d in docs for i,role in enumerate(d['roles'])}
    curated_labels=[labels[r['id'],r['col']] for r in curated]
    existing=defaultdict(list)
    for kind in ('train','errors'):
        for row in get_data(kind)[0]:
            if row['entity']=='bom' and row['kind']!=UNKNOWN:
                existing[row['gold'] or 'other'].append(row)
    historic=[(row,k) for k,choices in existing.items() for row in
              sorted(choices,key=lambda r:sha([r['id'],r['col']]))[:28]]
    fits={}
    fits_report={}
    for label,rows,y in (
        ('curated',curated,curated_labels),
        ('mixed',curated+[x[0] for x in historic],curated_labels+[x[1] for x in historic]),
    ):
        timer=RunClock()
        v=TfidfVectorizer(analyzer='char',ngram_range=(2,4),max_features=9000,min_df=2)
        model=LogisticRegression(C=1.7,max_iter=400,class_weight='balanced')
        model.fit(abstract_features(rows,v,fit=True),y)
        fits[label]=(v,model)
        output=OUT/('abstract-'+label+'.joblib')
        joblib.dump((v,model),output,compress=3)
        fits_report[label]={'columns':len(rows),'classes':Counter(y),'sha256':hash_file(output),
                            'bytes':output.stat().st_size,**timer.finish()}
    return fits,fits_report


def abstract_trials(raw,anchor,fits):
    rows=raw[0]
    selection=[i for i,row in enumerate(rows) if row['entity']=='bom']
    items=[rows[i] for i in selection]
    result={'anchor':anchor}
    for name,(v,model) in fits.items():
        probabilities=model.predict_proba(abstract_features(items,v))
        classes=list(model.classes_)
        for cutoff in (.28,.42,.58):
            scores=[a.copy() for a in anchor]
            for i,prob in zip(selection,probabilities,strict=True):
                row=rows[i]
                other=sum(p for role,p in zip(classes,prob,strict=True) if role not in row['fields'])
                q=np.asarray([other if f==NONE else prob[classes.index(f)] if f in classes else 0.
                              for f in row['fields']])
                j=int(q.argmax())
                if j!=len(q)-1 and row['allowed'][j] and q[j]>=cutoff:
                    scores[i]=.38*normalized(anchor[i])+.62*normalized(q)
            result[name+str(cutoff)]=scores
    return result


def robust():
    fits,telemetry=abstract_train()
    dependencies=prior_resources()
    tuning={}
    for name in ('independent','holdout'):
        raw=get_data(name)
        anchor=trials(raw,dependencies,name)['first-study-selection']
        tuning[name]={k:score_kind(raw[0],s) for k,s in abstract_trials(raw,anchor,fits).items()}
    eligible=[k for k,r in tuning['independent'].items() if
              r['top1']>=119 and r['non_shown']<=13 and r['top3']>=132]
    winner=max(eligible,key=lambda k:policy_key(tuning['holdout'][k]))
    digest=freeze({'winner':winner,'tuning':tuning,'models':{k:r['sha256'] for k,r in telemetry.items()}},
                  OUT/'abstract-policy.json')
    evaluated={}
    for name in ('challenge','public-sources'):
        raw=get_data(name)
        previous=trials(raw,dependencies,name)
        scores=abstract_trials(raw,previous['first-study-selection'],fits)
        scores['prior']=previous['prior']
        evaluated[name]={k:score_kind(raw[0],s) for k,s in scores.items()}
    write(OUT/'abstract-results.json',{'policy_sha256':digest,'winner':winner,'fits':telemetry,'scores':evaluated})
    print(winner,evaluated['challenge'][winner],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--abstract',action='store_true',help='run raw-value-masked role adaption')
    with threadpool_limits(limits=2):
        (robust if parser.parse_args().abstract else run)()

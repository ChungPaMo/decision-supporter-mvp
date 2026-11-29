"""Read frozen study inputs and reconstruct candidate features without touching prior files."""
from collections import Counter
from pathlib import Path
import platform

import joblib
import numpy as np

from evaluate_mapping_hold_final import build, baseline, OLD as PREVIOUS_OPTIMIZE
from evaluate_mapping_hold_optimize import can_promote, development_folds
from evaluate_mapping_hold_reset import aggregate, panel_columns, read_frozen
from evaluate_mapping_research import write
from mapping_classifier_corpus import DIRECT
from mapping_generalization_data import freeze
from mapping_generalization_model_panel import OUT, panel as panel_g
from mapping_hold_final_panel import OUT as PRIOR, panel as panel_f
from mapping_hold_final_policy import policy
from mapping_hold_optimize_data import final_panel as panel_e
from mapping_hold_optimize_policy import MODELS
from mapping_hold_reset_data import make_panel
from mapping_hold_resume_confirmation import panel as panel_d, sha_file
from mapping_hold_resume_data import OUT as RESUME, frozen_panel as panel_c
from mapping_training_common import NONE


def frozen_reference():
    reference = read_frozen(PRIOR/'final-policy.json')
    if reference['sha256']!='9df170f9d5a12448ec62850f4c0a83130d618a72018564df4ba639c61ad17468':
        raise ValueError('Previous best policy changed')
    old,older=baseline()
    if sha_file(PRIOR/'unseen-features.joblib')!=reference['data']['features_sha256']:
        raise ValueError('Previous best features changed')
    return reference,old,older


def snapshot(reference):
    paths = [p for p in PRIOR.rglob('*') if p.is_file()]
    paths += [Path('scripts')/name for name in reference['data']['source']]
    freeze({'reference':reference['sha256'],'files':{p.as_posix():sha_file(p) for p in sorted(paths)},
            'platform':platform.platform(),'python':platform.python_version()},OUT/'frozen-reference.json')


def convert(cases,reference,old,older,raw_panel=None):
    inputs=build(cases,old,older,raw_panel)
    policy_data=reference['data']
    config=policy_data['configs'][policy_data['policy']]
    cohorts={doc['family']:doc['source_family'] for doc in (raw_panel or []) if 'source_family' in doc}
    groups={}
    for c in cases:
        if c.record is not None:
            groups.setdefault(c.identifier.rsplit(':',1)[0],[]).append(c)
    rows=[]
    for c,item in zip(cases,inputs,strict=True):
        base,meaning=policy(item,c.scope,config,policy_data['thresholds'])
        key=c.identifier.rsplit(':',1)[0]
        if c.record is None:
            rows.append({'id':c.identifier,'scope':c.scope,'state':c.state,'gold':c.field,'group':cohorts.get(key,key),
                         'base':base,'meaning':meaning,'annotation':item.get('annotation'),'candidates':[]})
            continue
        rec=c.record
        entries=[]
        for option in item['candidates']:
            field=option['field']
            if not can_promote(option,item) or option['veto']:
                continue
            point=rec['fields'].index(field)
            ranks=[int(sum(p>c.scores[model][point] for p in c.scores[model])) for model in MODELS]
            features=[*option['features'],float(field in base.review[:1]),float(field in base.review[:3]),
                      float(field in base.review),float(field==base.primary),*(float(1/(r+1)) for r in ranks)]
            entries.append({'field':field,'x':features,'relative':option['relative'],'support':option['support'],
                            'hard':field in base.review[:2] or field==base.primary or option['role'] is not None})
        peers=[{'header':p.record['header'],'sample':p.record['aligned'][:7]} for p in groups.get(key,[]) if p is not c]
        scores={model:dict(zip(rec['fields'],map(float,c.scores[model]),strict=True)) for model in MODELS}
        rows.append({'id':c.identifier,'scope':c.scope,'state':c.state,'gold':c.field,'group':cohorts.get(key,key),
                     'base':base,'meaning':meaning,'annotation':item.get('annotation'),'candidates':entries,
                     'header':rec['header'],'sample':rec['aligned'][:14],'types':item.get('types',[])[:14],
                     'neighbors':peers,'structure':c.structure,'title':rec.get('title',''),'scores':scores,
                     'guard':dict(zip(rec['fields'],rec['guard'],strict=True)),'sheet':rec.get('sheet','')})
    return rows


def audit_f(rows):
    records=[]
    for row in rows:
        previous=row['base']
        target=row['gold']
        if (row['state']!=DIRECT or previous.primary) and (not previous.primary or previous.primary==target):
            continue
        if previous.primary:
            reason='wrong-direct-field' if row['state']==DIRECT else 'wrong-on-'+row['state'].lower()
        else:
            reason={'bom_id':'document-vs-part-key','bom_version':'version-identity','available_qty':'usable-vs-other-balance',
                    'base_qty':'production-basis-vs-dosage'}.get(target,'missing-or-conflicting-role-'+target)
        ranks={name:sorted(score,key=score.get,reverse=True) for name,score in row['scores'].items()}
        records.append({k:row[k] for k in ('id','scope','group','state','gold','header','sample','types','neighbors','structure','guard','scores','sheet')}
                       |{'primary':previous.primary,'review':previous.review,'raw':previous.raw,
                         'review_rank':1+previous.review.index(target) if target in previous.review else None,
                         'model_ranks':ranks,'no_recommendation_scores':{name:scores[NONE] for name,scores in row['scores'].items()},
                         'baseline_decision_source':previous.source,'failure_class':reason})
    assert len(records)==129 and sum(r['primary'] is None for r in records)==77
    write(OUT/'audit-f-129.json',records)
    print('F causes',Counter(r['failure_class'] for r in records),flush=True)


def training_rows():
    OUT.mkdir(parents=True,exist_ok=True)
    target=OUT/'development-data.joblib'
    if target.exists():
        return joblib.load(target)
    ref,old,older=frozen_reference()
    snapshot(ref)
    folds,extra=development_folds()
    e=panel_e()['data']; f=panel_f()['data']
    folds['E']=panel_columns(e,joblib.load(PREVIOUS_OPTIMIZE/'external-features.joblib'),'retired-E')
    folds['F']=panel_columns(f,joblib.load(PRIOR/'unseen-features.joblib'),'retired-F')
    truth={'A':make_panel(),'B':make_panel('validation'),'C':panel_c()['data'],'D':panel_d()['data'],'E':e,'F':f}
    all_rows={name:convert(cases,ref,old,older,truth.get(name)) for name,cases in folds.items()}
    actual=aggregate(folds['F'],[r['base'] for r in all_rows['F']])
    if tuple(actual[k] for k in ('correct','wrong_total','excess_hold'))!=(474,52,77):
        raise ValueError('Previous F did not reproduce')
    audit_f(all_rows['F'])
    lee=[r for c,r in zip(folds['original'],all_rows['original'],strict=True) if c.partition=='train' and r['candidates']]
    seed=[r for r in convert(extra,ref,old,older) if r['candidates']]
    locked={'Lee-training':lee,'Lee-extra-seed':seed,'A':all_rows['A'],'B':all_rows['B'],
            'C':all_rows['C'],'D':all_rows['D'],'E':all_rows['E'],'F':all_rows['F'],'Lee-regression':all_rows['original']}
    joblib.dump(locked,target,compress=3)
    freeze({k:{'columns':len(v),'direct':sum(r['state']==DIRECT for r in v),
               'ids':[r['id'] for r in v]} for k,v in locked.items()},OUT/'development-data-manifest.json')
    return locked


def final_rows():
    saved=panel_g()
    ref,old,older=frozen_reference()
    cases=panel_columns(saved['data'],joblib.load(OUT/'g-features.joblib'),'independent-G')
    return convert(cases,ref,old,older,saved['data'])

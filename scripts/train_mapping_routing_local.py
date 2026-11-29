"""Learn cold-start matching from out-of-family reference examples."""

from time import perf_counter

import joblib
import numpy as np
import torch
from sklearn.ensemble import HistGradientBoostingClassifier

from evaluate_mapping_fixed_h_bottlenecks import load_frozen_h
from evaluate_mapping_hold_reset import panel_columns
from evaluate_mapping_literature import score
from evaluate_mapping_solar_study import sha_file
from freeze_mapping_routing import I_DIR, RESULT, TARGET, verified_i
from mapping_classifier_corpus import DIRECT
from mapping_fixed_h_models import profile
from mapping_fixed_h_oof import development_rows
from mapping_generalization_model_data import convert, frozen_reference
from mapping_literature_evidence import direct_decisions
from mapping_literature_model import characters, sample_text
from mapping_research_data import sha
from mapping_solar_study_budget import read_json, store_new
from train_mapping_literature import observable
from train_mapping_target_optimization import OUTPUT as TYPED, feature_matrix, predict, teacher_examples


OUT_LOCAL = RESULT/'local'
FLOORS = (.65,.75,.85,.90,.94,.97,.99)


def memory(rows, *, labelled=True, use_families=True):
    result = {
        'head':characters([r['header'] for r in rows]).numpy(),
        'values':characters([sample_text(r['sample']) for r in rows]).numpy(),
        'table':characters([str(r['title'])+' '+' '.join(n['header'] for n in r['neighbors'][:4]) for r in rows]).numpy(),
        'stats':np.asarray([profile(r)[1] for r in rows]),
        'scopes':np.asarray([r['scope'] for r in rows]),
    }
    if use_families:
        result['families'] = np.asarray([r.get('oof_group','g/'+r['group']) for r in rows])
    if labelled:
        result['targets'] = np.asarray([r['gold'] if r['state']==DIRECT else r['state'] for r in rows])
    return result


def reference_features(rows, candidates, reference, *, training=False):
    """Reference pool contains only train rows. Each train family's examples are held out."""
    query = memory(rows,labelled=False,use_families=training)
    h = query['head']@reference['head'].T
    v = query['values']@reference['values'].T
    t = query['table']@reference['table'].T
    stats = np.sqrt(sum((query['stats'][:,i,None]-reference['stats'][None,:,i])**2
                        for i in range(query['stats'].shape[1]))/query['stats'].shape[1])
    joint = .40*h+.20*v+.20*t+.20*np.exp(-4*stats)
    compatible = query['scopes'][:,None]==reference['scopes'][None,:]
    if training:
        compatible &= query['families'][:,None]!=reference['families'][None,:]
    output = []
    for i,field in candidates:
        good = compatible[i] & (reference['targets']==field)
        other = compatible[i] & ~good
        tops = sorted(joint[i,good],reverse=True)[:3]
        best_good = max(tops,default=0.)
        best_other = joint[i,other].max(initial=0.)
        output.append([h[i,good].max(initial=0.),v[i,good].max(initial=0.),t[i,good].max(initial=0.),
                       best_good,float(np.mean(tops)) if tops else 0.,best_other,best_good-best_other,
                       float(len(tops)>1)])
    return np.asarray(output)


def maps(model, ids, matrix, n):
    result = [{} for _ in range(n)]
    for (index,field),p in zip(ids,model.predict_proba(matrix)[:,1],strict=True):
        result[index][field] = float(p)
    return result


def matrix(rows, reference, *, training=False):
    ids, _, base = feature_matrix(rows)
    extra = reference_features(rows,ids,reference,training=training)
    return ids, np.column_stack([base,extra])


def read_i_rows():
    panel = verified_i()
    reference, old, older = frozen_reference()
    rows = convert(panel_columns(panel['data'],joblib.load(I_DIR/'i-features.joblib'),'sealed-I'),
                   reference,old,older,panel['data'])
    return panel,rows


def main():
    torch.set_num_threads(3)
    OUT_LOCAL.mkdir()
    teachers, calibration, verified, rejected = teacher_examples()
    training = development_rows()+teachers
    start = perf_counter()
    ref = memory(training)
    ids, train = matrix(training,ref,training=True)
    y = np.array([ref['targets'][i]==field for i,field in ids])
    model_keys = [(training[i]['id'],f) for i,f in ids]
    weights = np.array([(2. if ok else 1.)*(1.8 if key in verified else 1.)*(2.2 if key in rejected else 1.)
                        for key,ok in zip(model_keys,y,strict=True)])
    model = HistGradientBoostingClassifier(max_iter=135,max_leaf_nodes=24,min_samples_leaf=18,
                                          learning_rate=.10,l2_regularization=.25,random_state=2711)
    model.fit(train,y,sample_weight=weights)
    checkpoint = OUT_LOCAL/'out-of-family-retrieval.joblib'
    with checkpoint.open('xb') as file:
        joblib.dump({'model':model,'reference':ref},file,compress=3)
    elapsed = perf_counter()-start
    ci,cx = matrix(calibration,ref)
    cal = maps(model,ci,cx,len(calibration))
    choice = {}
    for floor in FLOORS:
        pick = direct_decisions(calibration,cal,floor)
        choice[floor] = score(calibration,pick,[None]*len(calibration),cal)
    best = max(choice,key=lambda floor:(choice[floor]['correct']-3*choice[floor]['wrong'],floor))
    store_new(OUT_LOCAL/'g-choice.json',{'threshold':best,'calibration_columns':len(calibration),
                                      'trials':{str(k):v for k,v in choice.items()}})

    h, rows, _ = load_frozen_h()
    start = perf_counter()
    hi,hx = matrix(rows,ref)
    predicted = maps(model,hi,hx,len(rows))
    h_time = perf_counter()-start
    observations = {observable(row) for row in training}
    if observations & {observable(row) for row in rows}:
        raise ValueError('Overlap of observed train rows with H')
    base = read_json(TARGET/'decisions.json')['policies']['free-refine/teacher-contrast/0.85']
    variants = {'g-cold':direct_decisions(rows,predicted,best)}
    variants.update({str(floor):direct_decisions(rows,predicted,floor,base) for floor in FLOORS})
    reports = {name:score(rows,pick,base,predicted) for name,pick in variants.items()}

    # I results have been viewed previously. Re-use as regression only, after the G choice.
    panel_i,irows = read_i_rows()
    train_h_g = observations|{observable(row) for row in rows+calibration}
    overlap_i = len(train_h_g & {observable(row) for row in irows})
    ii,ix = matrix(irows,ref)
    new_i = maps(model,ii,ix,len(irows))
    prior = joblib.load(TYPED/'teacher-contrast.joblib')
    old_i = predict(prior,'teacher-contrast',irows)
    cold = direct_decisions(irows,old_i,.75)
    icold = direct_decisions(irows,new_i,best)
    old_h = predict(prior,'teacher-contrast',rows)
    h_old_cold = direct_decisions(rows,old_h,.75)
    reports['previous-typed-cold'] = score(rows,h_old_cold,base,old_h)
    report_i = {'old-typed-at-0.75':score(irows,cold,cold,old_i),
                'new-cold-at-g-threshold':score(irows,icold,cold,new_i)}
    store_new(OUT_LOCAL/'predictions.json',{'ids':[r['id'] for r in rows],'variants':variants})
    store_new(OUT_LOCAL/'metrics.json',{
        'h':h['sha256'],'i':panel_i['sha256'],'selected_g_threshold':best,'h_results':reports,'i_regression':report_i,
        'i_observations_overlap_train_h_g':overlap_i,'training_rows':len(training),'candidate_rows':len(ids),
        'reference_size':len(ref['targets']),'weights_sha256':sha_file(checkpoint),'bytes':checkpoint.stat().st_size,
        'dev_observables_sha':sha(sorted(observations)), 'inference_h_seconds':h_time,'train_seconds':elapsed})
    print('Free',[(key,m['correct'],m['wrong'],m['hold']) for key,m in reports.items()],
          'I',[(key,m['correct'],m['wrong'],m['hold']) for key,m in report_i.items()],flush=True)


if __name__=='__main__':
    main()

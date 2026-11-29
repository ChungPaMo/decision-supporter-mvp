"""Fit and evaluate out-of-layout learners without training on H or I."""

from collections import Counter
from time import perf_counter

import joblib
from sklearn.model_selection import GroupKFold
import torch

from evaluate_mapping_literature import artifact_models, prior_g, score
from evaluate_mapping_literature_followup import OUTPUT as RELATIONAL, choose_policy
from freeze_mapping_routing import TARGET, file_sha
from mapping_classifier_corpus import DIRECT
from mapping_fixed_h_oof import archived_base, development_rows, original_scores
from mapping_hybrid_local import allowed
from mapping_literature_evidence import direct_decisions, neural_maps, rank_by_score
from mapping_literature_model import FIELD_INDEX, infer, table_data
from mapping_literature_relational import RelationalMatcher, inputs_for, predict_relational
from mapping_single_robust import build, fit_single, infer_single
from mapping_solar_study_budget import read_json, store_new
from run_mapping_single_document import RESULT, dataset, freeze_previous
from train_mapping_literature import ART, observable
from train_mapping_routing_local import OUT_LOCAL, maps, matrix, reference_features
from train_mapping_target_optimization import OUTPUT as TYPED, predict, teacher_examples


MODEL_DIR = RESULT/'local'
THRESHOLDS = (.60,.65,.75,.85,.92,.97)


def archived_relational(rows):
    dev_info = read_json(RELATIONAL/'metrics.json')['training']
    inputs = inputs_for(rows,targets=False)
    views = []
    for name in ('pairs','pairs-verified-teacher'):
        matrix_path = RELATIONAL/(name+'.pt')
        if file_sha(matrix_path)!=dev_info[name]['sha256']:
            raise ValueError('Archived relational weights changed')
        model = RelationalMatcher(True)
        model.load_state_dict(torch.load(matrix_path,weights_only=True,map_location='cpu'))
        views.append(neural_maps(rows,predict_relational(model.eval(),*inputs)))
    return views


def baseline_chain(rows, retrieval, *, floor):
    prior = archived_base()
    hard = prior_g(rows,original_scores(rows,prior),prior)
    table = dict(artifact_models(read_json(ART/'training.json')))['table']
    table_view = neural_maps(rows,infer(table,table_data(rows))[0])
    locked = direct_decisions(rows,table_view,.97,hard)
    related = choose_policy(rows,archived_relational(rows),locked,min_add=.90,min_edit=.97)
    typed = joblib.load(TYPED/'teacher-contrast.joblib')
    typed_views = predict(typed,'teacher-contrast',rows)
    earlier = direct_decisions(rows,typed_views,.85,related)
    return {'hgb':hard,'table':locked,'relation':related,'typed':earlier,
            'free-chain':direct_decisions(rows,retrieval,floor,earlier)}


def diagnose(rows, old, choices, similarities, threshold):
    ranks = rank_by_score(old)
    counts, audit = Counter(),[]
    same_role = {(i,r['gold']) for i,r in enumerate(rows) if r['state']==DIRECT}
    for i,r in enumerate(rows):
        gold = r['gold'] if r['state']==DIRECT else None
        estimate = choices[i]
        nearest = similarities.get((i,gold)) if (i,gold) in same_role else None
        if estimate==gold:
            category = 'exact' if gold else 'correct-exclusion'
        elif not gold:
            category = 'non-direct-accepted'
        elif not allowed(r,gold):
            category = 'registration-guard'
        elif estimate:
            category = 'wrong-business-role'
        elif gold not in ranks[i][:5]:
            category = 'rank-outside-top-five'
        elif max(old[i],key=old[i].get) not in ranks[i]:
            category = 'semantic-abstention'
        elif ranks[i][0]!=gold:
            category = 'another-direct-role-first'
        elif old[i][gold]<=threshold:
            category = 'correct-first-below-gate'
        else:
            category = 'assignment-conflict'
        counts[category]+=1
        audit.append({'id':r['id'],'family':r['group'],'scope':r['scope'],'header':r['header'],
                      'gold':gold,'choice':estimate,'category':category,'top5':ranks[i][:5],
                      'scores':old[i],'source_state':r['state'],'nearest':nearest,
                      'registration_restriction':r['guard'].get(gold)})
    return dict(counts),audit


def main():
    freeze_previous()
    torch.set_num_threads(3)
    MODEL_DIR.mkdir()
    teachers,calibration,verified,rejected = teacher_examples()
    dev = development_rows()
    train = dev+teachers
    observations = {observable(r) for r in train}
    models,metadata = {},{}
    for mode in ('control','sketch','robust'):
        model,info = fit_single(train,mode=mode,teacher=(verified,rejected))
        path = MODEL_DIR/(mode+'.pt')
        with path.open('xb') as stream:
            torch.save(model.state_dict(),stream)
        models[mode] = model
        metadata[mode] = info|{'sha':file_sha(path),'bytes':path.stat().st_size,'params':sum(p.numel() for p in model.parameters())}
        print('trained',mode,info['seconds'],flush=True)
    folds = []
    domain = [row['oof_group'] for row in dev]
    for a,b in GroupKFold(3).split(dev,groups=domain):
        ref,held = [dev[i] for i in a],[dev[i] for i in b]
        if {domain[i] for i in a} & {domain[i] for i in b}:
            raise ValueError('Repeated template family across CV folds')
        data = build(held,targets=False)
        comparison = {}
        for mode in ('control','robust'):
            model,_ = fit_single(ref,mode=mode,epochs=22)
            posterior = infer_single(model,data)
            comparison[mode] = sum(int(z)==FIELD_INDEX[r['gold'] or r['state']]
                                   for z,r in zip(posterior.argmax(1),held,strict=True))
        folds.append({'held':len(held),'families':len({domain[i] for i in b}),'top1':comparison})
    thresholds = []
    data = build(calibration,targets=False)
    for mode,model in models.items():
        posterior = neural_maps(calibration,infer_single(model,data))
        for threshold in THRESHOLDS:
            proposed = direct_decisions(calibration,posterior,threshold)
            actual = score(calibration,proposed,[None]*len(calibration),posterior)
            thresholds.append(dict(mode=mode,floor=threshold,correct=actual['correct'],wrong=actual['wrong']))
    selection = max(thresholds,key=lambda m:(m['correct']-3*m['wrong'],m['correct'],m['floor']))
    store_new(MODEL_DIR/'g-policy.json',{'choice':selection,'trials':thresholds})
    checkpoint = joblib.load(OUT_LOCAL/'out-of-family-retrieval.joblib')
    floor = read_json(OUT_LOCAL/'g-choice.json')['threshold']
    for panel_name in ('H','I'):
        panel,rows = dataset(panel_name)
        if observations & {observable(r) for r in rows}:
            raise ValueError('Observed exact training row repeated in evaluation')
        start = perf_counter()
        ids, inputs = matrix(rows,checkpoint['reference'])
        legacy = maps(checkpoint['model'],ids,inputs,len(rows))
        legacy_cold = direct_decisions(rows,legacy,floor)
        assembled = baseline_chain(rows,legacy,floor=floor)
        base = assembled['free-chain']
        if panel_name=='H':
            frozen = read_json(OUT_LOCAL/'predictions.json')['variants']['0.65']
            comparison = score(rows,base,frozen)
            rebuilt_errors = sum(a!=b for a,b in zip(base,frozen,strict=True))
            # Keep the archived 613 comparison even if cold pipeline reconstruction differs.
            base = frozen
        else:
            comparison = score(rows,base,legacy_cold)
            rebuilt_errors = None
        data = build(rows,targets=False)
        estimates = {mode:neural_maps(rows,infer_single(model,data)) for mode,model in models.items()}
        output = {'prior-cold':legacy_cold,'portable-chain':assembled['free-chain'],'free-anchor':base}
        metrics = {'prior-cold':score(rows,legacy_cold,base,legacy),
                   'portable-chain':comparison,'free-anchor':score(rows,base,base,legacy)}
        for mode,p in estimates.items():
            for value in THRESHOLDS:
                for name, anchor in (('cold',None),('preserve',base)):
                    key = f'{mode}/{name}/{value}'
                    output[key] = direct_decisions(rows,p,value,anchor)
                    metrics[key] = score(rows,output[key],base,p)
        output['g-cold'] = output[f"{selection['mode']}/cold/{selection['floor']}"]
        metrics['g-cold'] = score(rows,output['g-cold'],base,estimates[selection['mode']])
        similarity = reference_features(rows,ids,checkpoint['reference'])
        cases = {candidate: [float(v) for v in row] for candidate,row in zip(ids,similarity,strict=True)}
        failures,audit = diagnose(rows,legacy,legacy_cold,cases,floor)
        store_new(MODEL_DIR/(panel_name+'-outputs.json'),{'ids':[r['id'] for r in rows], 'predictions':output,
                                                         'probabilities':estimates|{'legacy-cold':legacy}})
        store_new(MODEL_DIR/(panel_name+'-audit.json'),audit)
        store_new(MODEL_DIR/(panel_name+'-metrics.json'),{'sha':panel['sha256'],'claims':metrics,'error_stages':failures,
                  'rebuilt_vs_613_disagreements':rebuilt_errors,
                  'inference_and_audit_seconds':perf_counter()-start})
        print(panel_name,'cold',failures,'chosen',metrics['g-cold']['correct'],
              'new portable',metrics['portable-chain']['correct'],flush=True)
    store_new(MODEL_DIR/'training.json',{'train_columns':len(train),'training_domain_count':len(set(domain)),
             'verified_teacher_pairs':len(verified),'rejected_teacher_pairs':len(rejected),'folds':folds,'models':metadata})


if __name__=='__main__':
    main()

"""Learn local candidate verification with role contrasts and observed row relations."""

from collections import Counter
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
import torch
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import GroupKFold

from evaluate_mapping_fixed_h_bottlenecks import ART as BOTTLE, load_frozen_h
from evaluate_mapping_literature import BASELINE_NAME, artifact_models, prior_g, score
from evaluate_mapping_literature_followup import OUTPUT as RELATIONAL
from evaluate_mapping_low_cost_hybrid import split
from evaluate_mapping_solar_study import final_rows, sha_file
from mapping_classifier_corpus import DIRECT, NON, TRANSFORM
from mapping_fixed_h_models import profile
from mapping_fixed_h_oof import archived_base, development_rows, original_scores
from mapping_literature_evidence import direct_decisions, neural_maps
from mapping_literature_model import FIELDS, FIELD_INDEX, RELATED_SET, ROLE, characters, infer, sample_text, table_data
from mapping_literature_relational import aligned_evidence
from mapping_research_data import sha
from mapping_research_features import CATALOG
from mapping_solar_study_budget import read_json, store_new
from run_mapping_target_optimization import OUT_TARGET
from train_mapping_literature import ART, observable


OUTPUT = OUT_TARGET/'typed-local'
FLOORS = (.55,.65,.75,.85,.92,.97,.99)


def feature_matrix(rows):
    views = [characters(source).numpy() for source in (
        [r['header'] for r in rows], [sample_text(r['sample']) for r in rows],
        [str(r['title'] or '') for r in rows],
    )]
    positive = characters([ROLE[f][0] for f in FIELDS]).numpy()
    opposites = characters([ROLE[f][1] for f in FIELDS]).numpy()
    support = [x @ positive.T for x in views]
    oppose = [x @ opposites.T for x in views]
    stats = [profile(row)[1] for row in rows]
    relations = {}
    for indexes in split(rows).values():
        features = aligned_evidence([rows[i]['sample'] for i in indexes])
        for pos,i in enumerate(indexes):
            other = [j for j in range(len(indexes)) if pos!=j]
            relations[i] = features[pos,other] if other else np.zeros((1,features.shape[-1]))
    prototypes = np.eye(len(FIELDS),dtype=np.float32)
    candidates, standard, extended = [], [], []
    for indexes in split(rows).values():
        for i in indexes:
            row = rows[i]
            peers = [j for j in indexes if i!=j]
            for field in (*sorted(CATALOG[row['scope']]),NON,TRANSFORM):
                fn = FIELD_INDEX[field]
                self_support = support[0][i,fn]
                cross = max((support[0][j,fn] for j in peers),default=0.)
                baseline = [*prototypes[fn],float(row['scope']=='bom'),*stats[i],
                            *(x[i,fn] for x in support),*(x[i,fn] for x in oppose),self_support-cross]
                observed = relations[i]
                co_roles = [FIELD_INDEX[f] for f in FIELDS if frozenset((field,f)) in RELATED_SET]
                if peers and co_roles:
                    # A compatible partner's lexical role score weights the aligned row evidence.
                    weights = np.maximum(.01,support[0][np.ix_(peers,co_roles)].max(axis=1))
                    aligned = np.average(observed,axis=0,weights=weights)
                else:
                    aligned = observed.mean(axis=0)
                candidates.append((i,field))
                standard.append(baseline)
                extended.append([*baseline,*observed.max(axis=0),*observed.mean(axis=0),*aligned])
    return candidates,np.array(standard),np.array(extended)


def teacher_examples():
    rows = final_rows()
    groups = split(rows)
    artifacts = sorted(OUT_TARGET.glob('teacher-*/predictions.json'))
    if len(artifacts)!=1:
        raise ValueError('One verified synthetic G teacher run is required')
    recorded = read_json(artifacts[0])
    if recorded['ids']!=[r['id'] for r in rows]:
        raise ValueError('Teacher IDs differ from synthetic G')
    selected, verified, rejected = set(), set(), set()
    for method in recorded['policies'].values():
        for doc,answer in method['offers'].items():
            for pos,answer_field in answer['choices'].items():
                index = groups[doc][int(pos)]
                selected.add(index)
                row = rows[index]
                field = row['gold'] if row['state']==DIRECT else row['state']
                if answer_field==field or (not answer_field and
                        (field,answer['concepts'].get(pos)) in ((NON,'NON_MAPPING'),(TRANSFORM,'NEEDS_TRANSFORM'))):
                    verified.add((row['id'],field))
                elif answer_field:
                    rejected.add((row['id'],answer_field))
    families = {rows[i]['group'] for i in selected}
    return [rows[i] for i in sorted(selected)], [r for r in rows if r['group'] not in families], verified, rejected


def train(rows, mode, teacher=None):
    docs, simple, full = feature_matrix(rows)
    inputs = simple if mode=='column-evidence' else full
    targets = np.asarray([(rows[i]['gold'] if rows[i]['state']==DIRECT else rows[i]['state'])==f for i,f in docs])
    verified,rejected = teacher or (set(),set())
    weights = np.where(targets,2.,1.)
    for j,(index,field) in enumerate(docs):
        key = rows[index]['id'],field
        weights[j] *= (1.8 if key in verified else 1.)*(2.2 if key in rejected else 1.)
    model = HistGradientBoostingClassifier(max_iter=135, max_leaf_nodes=24, min_samples_leaf=18,
                                          learning_rate=.10, l2_regularization=.25, random_state=2711)
    return model.fit(inputs,targets,sample_weight=weights)


def predict(model, mode, rows, features=None):
    ids, plain, contextual = features if features is not None else feature_matrix(rows)
    probabilities = model.predict_proba(plain if mode=='column-evidence' else contextual)[:,1]
    output = [{} for _ in rows]
    for (i,role),p in zip(ids,probabilities,strict=True):
        output[i][role] = float(p)
    return output


def calibration_base(rows):
    prior = archived_base()
    raw = original_scores(rows,prior)
    locked = prior_g(rows,raw,prior)
    reference = dict(artifact_models(read_json(ART/'training.json')))['table']
    values = neural_maps(rows,infer(reference,table_data(rows))[0])
    return direct_decisions(rows,values,.97,locked)


def main():
    torch.set_num_threads(3)
    OUTPUT.mkdir(parents=True)
    original = development_rows()
    teachers,g,verified,rejected = teacher_examples()
    rows = original+teachers
    weights, estimators = {}, {}
    for mode in ('column-evidence','aligned-evidence','teacher-contrast'):
        before = perf_counter()
        model = train(rows,mode,(verified,rejected) if mode=='teacher-contrast' else None)
        path = OUTPUT/(mode+'.joblib')
        with path.open('xb') as stream:
            joblib.dump(model,stream,compress=3)
        weights[mode] = {'sha':sha_file(path), 'bytes':path.stat().st_size,'seconds':perf_counter()-before,
                         'boosting_iterations':model.n_iter_}
        estimators[mode] = model
    folds = []
    groups = [row['oof_group'] for row in original]
    for train_ids,test_ids in GroupKFold(3).split(original,groups=groups):
        train_set, test_set = [[original[i] for i in positions] for positions in (train_ids,test_ids)]
        detail = {'columns':len(test_set)}
        for mode in ('column-evidence','aligned-evidence'):
            scores = predict(train(train_set,mode),mode,test_set)
            detail[mode] = sum(max(s,key=s.get)==(r['gold'] or r['state']) for s,r in zip(scores,test_set))
        folds.append(detail)
    g_base = calibration_base(g)
    features = feature_matrix(g)
    choices = []
    for mode,estimator in estimators.items():
        probabilities = predict(estimator,mode,g,features)
        for threshold in FLOORS:
            picked = direct_decisions(g,probabilities,threshold,g_base)
            m = score(g,picked,g_base,probabilities)
            choices.append({'mode':mode,'threshold':threshold,'correct':m['correct'],'wrong':m['wrong']})
    best = max(choices,key=lambda m:(m['correct']-3*m['wrong'],m['correct'],m['threshold']))
    store_new(OUTPUT/'g-selection.json',{'selection':best,'comparison':choices,'g_columns':len(g)})
    panel,h,_ = load_frozen_h()
    inputs = {observable(row) for row in rows}
    if inputs & {observable(row) for row in h}:
        raise ValueError('H feature overlap')
    before = perf_counter()
    features = feature_matrix(h)
    maps = {mode:predict(estimator,mode,h,features) for mode,estimator in estimators.items()}
    infer_time = perf_counter()-before
    archive = read_json(RELATIONAL/'predictions.json')
    if archive['ids']!=[r['id'] for r in h]:
        raise ValueError('Archived local column IDs differ')
    base = archive['policies']['pairs']
    outcomes,predictions = {},{}
    for name,values in maps.items():
        for threshold in FLOORS:
            key = f'{name}/{threshold}'
            predictions[key] = direct_decisions(h,values,threshold,base)
            outcomes[key] = score(h,predictions[key],base,values)
    print('G-selected',best,'H',[(k,v['correct'],v['wrong'],v['hold']) for k,v in outcomes.items()],flush=True)
    store_new(OUTPUT/'predictions.json',{'ids':archive['ids'],'policies':predictions,'semantic':maps})
    store_new(OUTPUT/'metrics.json',{'h':panel['sha256'],'results':outcomes,'training':weights,'folds':folds,
                                    'training_columns':len(rows),'teacher_columns':len(teachers),
                                    'verified':len(verified),'rejected':len(rejected),'sample_sha':sha(sorted(inputs)),
                                    'inference_seconds':infer_time,
                                    'modes':{mode:estimator.n_features_in_ for mode,estimator in estimators.items()}})


if __name__=='__main__':
    main()

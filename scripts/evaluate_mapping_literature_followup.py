"""Learn on Lee/A–G, then measure relation features and failure repair on fixed H."""

from collections import Counter
from math import isfinite
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
import torch
from sklearn.model_selection import GroupKFold

from evaluate_mapping_fixed_h_bottlenecks import ART as BOTTLE, load_frozen_h
from evaluate_mapping_fixed_h_verified_recovery import g_archive
from evaluate_mapping_literature import BASELINE_NAME, artifact_models, prior_g, score
from evaluate_mapping_solar_study import final_rows, sha_file
from mapping_classifier_corpus import DIRECT, NON, TRANSFORM
from mapping_fixed_h_oof import archived_base, development_rows, original_scores
from mapping_hybrid_local import allowed
from mapping_literature_evidence import direct_decisions, neural_maps, rank_by_score
from mapping_literature_model import FIELD_INDEX, infer, table_data
from mapping_literature_relational import fit_relational, inputs_for, predict_relational
from mapping_research_data import sha
from mapping_solar_study_budget import read_json, store_new
from run_mapping_literature_followup import RESULTS
from train_mapping_literature import ART, observable


OUTPUT = RESULTS / 'relational-v3'
MODES = {'control': (False, False), 'pairs': (True, False),
         'pairs-verified-teacher': (True, True)}
FLOORS = (.70, .82, .90, .95, .97)


def teacher_examples(rows):
    active, prior, trace, contrasted = g_archive(rows)
    families = sorted({rows[i]['group'] for i in trace})
    training_families = set(families[::2])
    labels = {}
    for i in trace:
        row = rows[i]
        if row['group'] not in training_families:
            continue
        expected = row['gold'] if row['state'] == DIRECT else None
        alternatives = [f for f in (prior[i], contrasted[i], trace[i]['proposed_field']) if f]
        verified = expected if expected in alternatives else None
        rejected = next((f for f in alternatives if f != expected), None)
        if verified or rejected:
            labels[row['id']] = (verified, rejected)
    # Keep whole teacher family documents away from threshold calibration.
    ids = {rows[i]['id'] for indexes in active.values() for i in indexes if rows[i]['group'] in training_families}
    groups = {row['group'] for row in rows if row['id'] in ids}
    return [row for row in rows if row['id'] in ids], labels, groups


def mean_maps(left, right):
    return [{field: (a[field] + b[field])/2 for field in a} for a,b in zip(left,right,strict=True)]


def choose_policy(rows, maps, previous, *, min_add, min_edit):
    # Both independent training views must agree before an existing recommendation
    # can change. Explicit NON/TRANSFORM predictions are evaluated separately.
    a, b = maps
    joint = mean_maps(a, b)
    reviewed, permitted = [], []
    for i, candidates in enumerate(joint):
        best = max(candidates, key=candidates.get)
        agrees = best == max(a[i], key=a[i].get) == max(b[i], key=b[i].get)
        locked = previous[i]
        if locked and locked != best and agrees and candidates[best] >= min_edit:
            if best in (NON, TRANSFORM) or allowed(rows[i], best):
                locked = None
        reviewed.append(locked)
        permitted.append(candidates)
    return direct_decisions(rows, permitted, min_add, reviewed)


def policy_trials(rows, older, views):
    results = []
    previous = score(rows, older, older)
    for name, candidate in views.items():
        for add in FLOORS:
            for edit in (.90, .97, 2.):
                choices = choose_policy(rows, candidate, older, min_add=add, min_edit=edit)
                measured = score(rows, choices, older)
                results.append({'views': name, 'add': add, 'edit': edit, **measured})
    usable = [t for t in results if t['wrong'] <= previous['wrong'] and t['lost'] <= 2]
    chosen = max(usable or results, key=lambda m:(m['correct'] - 3*m['wrong'] - m['lost'],
                                                  m['correct'], m['add'], m['edit']))
    return results, chosen


def audit(rows, base, predictions, old_scores, new_scores):
    catalog = {}
    for i, row in enumerate(rows):
        expected = row['gold'] if row['state'] == DIRECT else None
        chosen = base[i]
        if expected == chosen:
            continue
        ranks = rank_by_score([old_scores[i]])[0]
        if not expected:
            category = 'transform-false-direct' if row['state'] == TRANSFORM else 'non-mapping-false-direct'
        elif not allowed(row,expected):
            category = 'registration-restricted'
        elif chosen:
            category = 'wrong-business-role'
        elif expected not in ranks:
            category = 'candidate-missing'
        elif ranks[0] != expected:
            leader = max(old_scores[i], key=old_scores[i].get)
            category = 'typed-abstention' if leader in (NON, TRANSFORM) else 'candidate-ranking'
        elif old_scores[i][expected] <= .97:
            category = 'confidence-with-correct-field-first'
        else:
            category = 'assignment-or-competing-role'
        samples = [None if isinstance(v, float) and not isfinite(v) else
                   v if v is None or isinstance(v, (str, int, float)) else str(v) for v in row['sample']]
        catalog[row['id']] = {'role': row['scope'], 'header': row['header'], 'sample': samples,
                              'neighbors': [other['header'] for other in row['neighbors']],
                              'expected': expected, 'baseline': chosen, 'category': category,
                              'old_rank': ranks, 'old_scores': old_scores[i], 'new_scores': new_scores[i],
                              'kind': 'wrong' if chosen is not None else 'hold',
                              'registration_limit': row['guard'].get(expected), 'predictions': {
                                  name: values[i] for name, values in predictions.items()}}
    return catalog


def scoped(rows, predictions, previous):
    scopes = {}
    for scope in sorted({r['scope'] for r in rows}):
        indexes = [i for i, row in enumerate(rows) if row['scope'] == scope]
        scopes[scope] = score([rows[i] for i in indexes], [predictions[i] for i in indexes],
                              [previous[i] for i in indexes])
    return scopes


def run():
    torch.set_num_threads(3)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    dev = development_rows()
    g = final_rows()
    teaching_rows, teaching, excluded = teacher_examples(g)
    calibration = [row for row in g if row['group'] not in excluded]
    if not calibration or set(r['id'] for r in dev) & set(r['id'] for r in teaching_rows):
        raise ValueError('Invalid development and calibration separation')
    train_rows = dev + teaching_rows
    models = {}
    results = {}
    for mode, (paired, teacher) in MODES.items():
        model, info = fit_relational(train_rows, paired, teacher=teaching if teacher else None)
        path = OUTPUT / (mode + '.pt')
        with path.open('xb') as stream:
            torch.save(model.state_dict(), stream)
        models[mode] = model
        results[mode] = info | {'sha256': sha_file(path), 'bytes': path.stat().st_size,
                                'parameters': sum(p.numel() for p in model.parameters())}
        print(mode, info['seconds'], info['teacher_positive'], info['teacher_negative'], flush=True)

    groups = [r['oof_group'] for r in dev]
    cv = []
    for fit_ids, held_ids in GroupKFold(3).split(dev, groups=groups):
        if {groups[i] for i in fit_ids} & {groups[i] for i in held_ids}:
            raise ValueError('Overlapping development family')
        fit_rows = [dev[i] for i in fit_ids]
        held = [dev[i] for i in held_ids]
        measured = {}
        for paired in (False, True):
            model, _ = fit_relational(fit_rows, paired)
            p = predict_relational(model, *inputs_for(held, targets=False))
            expected = np.array([FIELD_INDEX[r['gold'] or r['state']] for r in held])
            measured['paired' if paired else 'control'] = int((p.argmax(1)==expected).sum())
        cv.append({'held_columns': len(held), 'held_families': sorted({groups[i] for i in held_ids}), **measured})
    standard = dict(artifact_models(read_json(ART / 'training.json')))['table']

    def evaluate(rows):
        start = perf_counter()
        table = table_data(rows)
        original = neural_maps(rows, infer(standard, table)[0])
        data, pairs = inputs_for(rows, targets=False)
        predictions = {mode: neural_maps(rows, predict_relational(m, data, pairs)) for mode,m in models.items()}
        return original, predictions, perf_counter()-start

    old_g, new_g, _ = evaluate(calibration)
    reference = archived_base()
    old_g_base = prior_g(calibration, original_scores(calibration,reference), reference)
    previous_g = direct_decisions(calibration, old_g, .97, old_g_base)
    trials, selected = policy_trials(calibration, previous_g, {
        'control/pairs': (new_g['control'],new_g['pairs']),
        'pairs/teacher': (new_g['pairs'],new_g['pairs-verified-teacher']),
        'control/teacher': (new_g['control'],new_g['pairs-verified-teacher']),
    })
    store_new(OUTPUT / 'g-selection.json', {'columns': len(calibration), 'excluded_teacher_groups': sorted(excluded),
                                           'selected': selected, 'trials': trials})

    panel, rows, _ = load_frozen_h()
    fingerprints = {observable(r) for r in train_rows}
    if fingerprints & {observable(r) for r in rows}:
        raise ValueError('Same observed column in H and training')
    old, new, elapsed = evaluate(rows)
    prior = read_json(BOTTLE / 'predictions.json')['policies'][BASELINE_NAME]
    previous = read_json(ART / 'h-literature-predictions.json')['models']['table/locked-add']
    if direct_decisions(rows, old, .97, prior) != previous:
        raise ValueError('Previous H research predictions do not reproduce')
    results_h = {}
    predictions = {}
    for name,maps in new.items():
        predictions[name] = direct_decisions(rows,maps,.97,prior)
        results_h[name] = score(rows,predictions[name],previous,maps)
    for name, views in {
        'control/pairs': (new['control'],new['pairs']),
        'pairs/teacher': (new['pairs'],new['pairs-verified-teacher']),
        'control/teacher': (new['control'],new['pairs-verified-teacher']),
    }.items():
        for add, edit in {(selected['add'], selected['edit']), (.90,2.), (.90,.97), (.95,2.)}:
            label = name + f'/{add}/{edit}'
            predictions[label] = choose_policy(rows,views,previous,min_add=add,min_edit=edit)
            results_h[label] = score(rows,predictions[label],previous,mean_maps(*views))
    for name, choices in predictions.items():
        results_h[name]['by_scope'] = scoped(rows, choices, previous)
    failures = audit(rows,previous,predictions,old,new['pairs-verified-teacher'])
    totals = Counter(f['kind'] for f in failures.values())
    if totals != {'wrong': 41, 'hold': 223}:
        raise ValueError(f'Wrong frozen failure partitions: {totals}')
    source = Path(__file__).with_name('mapping_literature_relational.py')
    store_new(OUTPUT / 'metrics.json', {'h': panel['sha256'], 'source_sha256': sha_file(source),
              'elapsed_inference_seconds': elapsed, 'training_columns': len(train_rows),
              'training_observations_sha256': sha([observable(r) for r in train_rows]),
              'verified_teacher_documents': len(set(r['id'].rsplit(':',1)[0] for r in teaching_rows)),
              'training': results, 'folds': cv, 'results': results_h, 'audit_counts': {
                  k: dict(Counter(f['category'] for f in failures.values() if f['kind'] == k)) for k in totals},
              'g_selected_policy': selected['views'] + f"/{selected['add']}/{selected['edit']}"})
    store_new(OUTPUT / 'h-failure-audit.json', failures)
    store_new(OUTPUT / 'predictions.json', {'ids': [r['id'] for r in rows], 'policies': predictions})
    print({key:(m['correct'],m['wrong'],m['hold']) for key,m in results_h.items()}, flush=True)


if __name__ == '__main__':
    run()

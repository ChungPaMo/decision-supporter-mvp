"""Offline HOLD audit and candidate-recall experiments. Only the dedicated output path is written."""
import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import pickle
import platform
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from scipy.optimize import linear_sum_assignment
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from app.ingest.mapping import ENTITY_FIELDS
from evaluate_mapping_phase5 import baseline, runtime_digest
from evaluate_mapping_phase6 import DATA, METHODS, baseline_stage, setup
from evaluate_mapping_research import write
from mapping_hold_recall_data import VERSION, build_panels, contrast_panel, panel_manifest
from mapping_phase5_data import read_panel as read_phase5
from mapping_phase5_local import decisions, example_effect
from mapping_phase6_data import read_panel as read_phase6
from mapping_phase6_rank import FORMAT_REASONS, build_frames, candidate_mask, features, ordered, propose
from mapping_phase6_risk import make_predictions, risk_counts
from mapping_research_data import sha

ROOT = Path('.artifacts/mapping-research')
OUT = ROOT / 'hold-recall'
P5 = ROOT / 'phase5' / 'verified'
P6 = ROOT / 'phase6' / 'verified'
LEVELS = (.90, .95, .98, .99)
WIDTHS = (1, 3, 5, 10)


def read_policy(path):
    record = json.loads(path.read_bytes())
    if record['sha256'] != sha({key: value for key, value in record.items() if key != 'sha256'}):
        raise ValueError(f'Frozen policy digest mismatch in {path.name}')
    return record


def source_kind(frame, i):
    p = frame.item.profiles[i]
    return {
        'format_rates': p.format_match_rates, 'date_formats': p.date_formats,
        'unit_candidates': p.unit_candidates, 'empty_ratio': p.empty_ratio,
    }


def full_audit(docs, frames, matrices, predictions, split, proposals=None, width=None):
    rows = []
    loss = Counter()
    held_rank = Counter()
    held_decision_rank = Counter()
    blocked_gold = Counter()
    by_entity = defaultdict(Counter)
    by_field = defaultdict(Counter)
    for d, frame, scores, pred, proposal in zip(
        docs, frames, matrices, predictions, proposals or [None] * len(docs), strict=True
    ):
        fields = frame.item.fields
        order = ordered(frame.raw, np.ones_like(frame.raw, dtype=bool))
        decision_order = ordered(scores, np.ones_like(scores, dtype=bool))
        permitted = np.ones_like(scores, dtype=bool) if width is None else candidate_mask(frame, width)
        for i, (col, prediction) in enumerate(zip(d['columns'], pred, strict=True)):
            gold = col['expected']
            semantic = col.get('semantic', gold)
            final = prediction['prediction']
            rank = None
            if gold is None:
                first = 'TRANSFORM_REQUIRED' if semantic else 'WRONG_DOCUMENT_TYPE' if d.get(
                    'document_type', d['entity']) != d['entity'] else 'NOT_DIRECT_OR_UNRESOLVED'
            else:
                j = fields.index(gold)
                rank = order[i].index(j) + 1
                if frame.item.hard[i, j] is not None:
                    blocked_gold[str(frame.item.hard[i, j])] += 1
                if final == gold:
                    first = 'CORRECT'
                elif proposal is not None:
                    if not permitted[i, j]:
                        first = 'CANDIDATE_RETRIEVAL'
                    elif not frame.ready[i, j]:
                        first = 'TYPE' if frame.item.hard[i, j] in FORMAT_REASONS else 'ROLE'
                    elif proposal.semantic_target[i] != j:
                        first = 'RANK'
                    elif proposal.target[i] != j:
                        first = 'CONFLICT_OR_LISTWISE'
                    else:
                        first = 'CONFIDENCE'
                elif frame.item.hard[i, j] is not None:
                    first = 'TYPE' if frame.item.hard[i, j] in FORMAT_REASONS else 'ROLE'
                elif decision_order[i][0] != j:
                    first = 'RANK'
                elif scores[i, j] < .83:
                    first = 'CONFIDENCE'
                else:
                    first = 'CONFLICT_OR_SCOPE'
                by_entity[d['entity']]['direct'] += 1
                by_field[gold]['direct'] += 1
                if final is None:
                    held_rank['total'] += 1
                    assessed_position = decision_order[i].index(j) + 1
                    for k in WIDTHS:
                        held_rank[f'top{k}'] += rank <= k
                        held_decision_rank[f'top{k}'] += assessed_position <= k
                    by_entity[d['entity']]['held'] += 1
                    by_entity[d['entity']][first] += 1
                    by_field[gold]['held'] += 1
                    by_field[gold][first] += 1
                if final != gold:
                    loss[first] += 1
            why = {
                'CANDIDATE_RETRIEVAL': 'Compare wider lexical and learned retrieval and inverse target ranks.',
                'CONFIDENCE': 'Retain permitted ranked options for explicit review.',
                'RANK': 'Compare quantity dimension, neighboring columns and pairwise role cues.',
                'CONFLICT_OR_LISTWISE': 'Compare one-to-one allocation with reverse target-to-source.',
                'ROLE': 'Compare positive evidence for the intended role and alternative roles.',
                'TYPE': 'Check the raw representation, units and conversion eligibility.',
                'CONFLICT_OR_SCOPE': 'Inspect the winning source column and document routing.',
            }.get(first)
            raw = [{ 'field': fields[k], 'score': float(frame.raw[i, k])} for k in order[i][:10]]
            assessed = [{'field': fields[k], 'score': float(scores[i, k])} for k in decision_order[i][:5]]
            rows.append({
                'split': split, 'source_file': d['id'] + '.csv', 'source_sha256': d['csv_sha256'],
                'document_type': d.get('document_type', d['entity']), 'route': d['entity'], 'title': d['title'],
                'family': d['family'], 'sheet': 'CSV', 'column': i + 1, 'header': col['header'],
                'values': col['values'], 'profile': source_kind(frame, i),
                'neighbors': [c['header'] for j, c in enumerate(d['columns']) if j != i],
                'direct_gold': gold, 'semantic_gold': semantic, 'scenario': col['scenario'],
                'raw_candidates': raw, 'raw_gold_rank': rank, 'decision_candidates': assessed,
                'prediction': final, 'first_failure': first, 'possible_additional_evidence': why,
                'active_blocks': {field: str(frame.item.hard[i, k]) for k, field in enumerate(fields)
                                  if frame.item.hard[i, k] is not None},
                'policy_score': proposal.confidence[i] if proposal else None,
                'policy_margin': proposal.margin[i] if proposal else None,
            })
    return rows, {'first_failure': dict(loss), 'direct_hold_candidate_hits': dict(held_rank),
                  'direct_hold_adjusted_hits': dict(held_decision_rank), 'blocked_gold': dict(blocked_gold),
                  'by_entity': by_entity, 'by_field': by_field}


def rank_metrics(docs, frames, ranks):
    hits = Counter(direct=0, shown=0, negative=0, negative_shown=0, required=0, required_hits=0,
                   complete_documents=0, documents=len(docs), nonempty_documents=0, empty_direct=0)
    for doc, frame, order in zip(docs, frames, ranks, strict=True):
        predicted = set()
        direct_total = 0
        correct = 0
        for col, indices in zip(doc['columns'], order, strict=True):
            gold = col['expected']
            hits['shown'] += bool(indices)
            if gold is None:
                hits['negative'] += 1
                hits['negative_shown'] += bool(indices)
                continue
            direct_total += 1
            hits['direct'] += 1
            hits['empty_direct'] += not indices
            rank = tuple(frame.item.fields[j] for j in indices)
            for k in WIDTHS:
                hits[f'top{k}'] += gold in rank[:k]
            hits['all'] += gold in rank
            if rank and rank[0] == gold:
                correct += 1
                predicted.add(gold)
        required = {key for key, spec in ENTITY_FIELDS[doc['entity']].items() if spec['required']}
        hits['required'] += len(required)
        hits['required_hits'] += len(required & predicted)
        hits['nonempty_documents'] += bool(direct_total)
        hits['complete_documents'] += bool(direct_total and correct == direct_total and required <= predicted)
    return dict(hits)


def observe(docs, frames, reference, ranks, high):
    assignments = []
    counts = Counter()
    states = Counter()
    required_missing = 0
    for doc, frame, old, order, selected in zip(docs, frames, reference, ranks, high, strict=True):
        fields = frame.item.fields
        current = []
        predicted = set()
        for col, ref, choices, confirmed in zip(doc['columns'], old, order, selected, strict=True):
            gold = col['expected']
            names = tuple(fields[j] for j in choices)
            disposition = 'HIGH_CONFIDENCE' if confirmed is not None else 'REVIEW_REQUIRED' if names else 'UNRESOLVED'
            states[disposition] += 1
            if confirmed:
                predicted.add(confirmed)
            if gold:
                counts['manual_baseline'] += (ref['prediction'] is None)
                counts['wrong_baseline_on_direct'] += ref['prediction'] not in (gold, None)
                counts['manual_top1'] += gold not in names[:1]
                counts['manual_top3'] += gold not in names[:3]
                counts['manual_top5'] += gold not in names[:5]
                counts['review_top1'] += disposition == 'REVIEW_REQUIRED' and gold in names[:1]
                counts['review_top3'] += disposition == 'REVIEW_REQUIRED' and gold in names[:3]
                counts['review_top5'] += disposition == 'REVIEW_REQUIRED' and gold in names[:5]
                counts['recovered_hold_top1'] += ref['prediction'] is None and gold in names[:1]
                counts['recovered_hold_top3'] += ref['prediction'] is None and gold in names[:3]
                counts['recovered_hold_top5'] += ref['prediction'] is None and gold in names[:5]
                counts['old_correct_kept_top1'] += ref['prediction'] == gold and gold in names[:1]
                counts['old_correct_total'] += ref['prediction'] == gold
            elif names:
                counts['normal_hold_with_review_candidate'] += 1
                counts['transform_with_review_candidate'] += col['state'] == 'TRANSFORM_REQUIRED'
            current.append({'prediction': confirmed})
        assignments.append(current)
        missing = {key for key, spec in ENTITY_FIELDS[doc['entity']].items() if spec['required']} - predicted
        required_missing += len(missing)
        counts['complete_high_documents'] += not missing and all(
            col['expected'] == value for col, value in zip(doc['columns'], selected, strict=True))
        for col, ref, val in zip(doc['columns'], old, selected, strict=True):
            gold = col['expected']
            counts['high_correct_added'] += bool(val and val == gold and ref['prediction'] != gold)
            counts['high_correct_lost'] += bool(gold and ref['prediction'] == gold and val != gold)
            counts['high_wrong_added'] += bool(val and val != gold and val != ref['prediction'])
    return {'workload': dict(counts), 'states': dict(states), 'high': risk_counts(docs, assignments),
            'required_without_high_confidence': required_missing}


def audit_prior(resources, frozen5, frozen6, output):
    lex, base, pool, alias, classifier = resources
    reports = {}
    rule = frozen6['winner']
    mode, width, refine, pair = METHODS[rule['strategy']]
    for split, root, reader in [('phase5', P5, read_phase5), ('phase6', P6, read_phase6)]:
        docs, digest = reader(root, 'holdout')
        frames = build_frames(docs, lex, base, alias)
        if split == 'phase5':
            policy = frozen5['selection']
            if policy['strategy'] != 'bm25_retrieval':
                raise ValueError('Phase 5 audit expects the frozen BM25 policy')
            scores = [np.clip(f.raw + .08 * example_effect(f.item, pool, 'bm25', 2)[0], 0, 1) for f in frames]
            prediction = [decisions(f.item, s, policy['threshold'], policy['margin'], 'local')
                          for f, s in zip(frames, scores, strict=True)]
            proposals = None
        else:
            proposals = [propose(f, classifier, mode, width, refine, pairwise=pair) for f in frames]
            scores = [classifier.predict(f, mode) for f in frames]
            prediction = [make_predictions(p, rule['threshold'], rule['margin']) for p in proposals]
        rows, stages = full_audit(docs, frames, scores, prediction, split, proposals, width if proposals else None)
        (output / f'{split}-column-audit.jsonl').write_text(
            ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows), encoding='utf-8', newline='\n'
        )
        variants = {}
        if split == 'phase5':
            for key, threshold, margin, evidence, assign in (
                ('no_threshold', 0., 0., 'hard', 'local'), ('format_only', .83, 0., 'format', 'local'),
                ('no_conflict', .83, 0., 'hard', 'independent'),
            ):
                variants[key] = risk_counts(docs, [decisions(f.item, s, threshold, margin, assign, evidence=evidence)
                                                   for f, s in zip(frames, scores, strict=True)])
            stages['historical_first_failure_order'] = baseline_stage(docs, frames, prediction, pool)
        else:
            for threshold in (.55, .44, .32, 0., rule['threshold']):
                for margin in (rule['margin'], -1.):
                    variants[f't{threshold}/m{margin}'] = risk_counts(
                        docs, [make_predictions(p, threshold, margin) for p in proposals])
            for name in ('format_only', 'no_type', 'no_route', 'wide'):
                trial = []
                for f in frames:
                    change, candidate_width = f, width
                    if name == 'format_only':
                        allowed = np.equal(f.item.format_mask, None) & (not f.item.route_suspect)
                        change = replace(f, ready=allowed, semantic=allowed)
                    elif name == 'no_type':
                        change = replace(f, ready=f.semantic)
                    elif name == 'no_route' and f.item.route_suspect:
                        allowed = np.equal(f.item.hard, None)
                        change = replace(f, ready=allowed, semantic=allowed)
                    elif name == 'wide':
                        candidate_width = 5
                    trial.append(make_predictions(propose(change, classifier, mode, candidate_width, refine,
                                                           pairwise=pair), rule['threshold'], rule['margin']))
                variants[name] = risk_counts(docs, trial)
            with patch('mapping_phase6_rank.reconcile', side_effect=lambda assigned, _: assigned):
                variants['no_conflict'] = risk_counts(docs, [
                    make_predictions(propose(f, classifier, mode, width, refine, pairwise=pair), rule['threshold'], rule['margin'])
                    for f in frames])
        raw_order = [ordered(f.raw, np.ones_like(f.raw, dtype=bool)) for f in frames]
        variants['raw_top1'] = risk_counts(docs, [[{'prediction': f.item.fields[cols[0]]} for cols in rr]
                                                  for f, rr in zip(frames, raw_order, strict=True)])
        reports[split] = {'sha': digest, 'documents': len(docs), 'reference': risk_counts(docs, prediction),
                          'raw': rank_metrics(docs, frames, raw_order), **stages, 'ablation': variants}
    write(output / 'historical-audit.json', reports)
    return reports


def matrix_features(frame, group='combined'):
    raw = features(frame, 'combined')
    # Tournament signals from both axes preserve the original pair evidence.
    by_rank = np.argsort(np.argsort(-frame.raw, axis=1, kind='stable'), axis=1, kind='stable')
    rev_rank = np.argsort(np.argsort(-frame.raw, axis=0, kind='stable'), axis=0, kind='stable')
    direction = np.stack((
        1 / (1 + by_rank), 1 / (1 + rev_rank),
        frame.raw - frame.raw.max(axis=1, keepdims=True), frame.raw - frame.raw.max(axis=0, keepdims=True),
    ), axis=-1)
    if group == 'no_context':
        return features(frame, 'typed')
    return np.concatenate((raw, direction, frame.ready[:, :, None]), axis=-1)


def direct_labels(doc, fields):
    return np.asarray([[col['expected'] == field for field in fields] for col in doc['columns']], dtype=np.int8)


def flatten(x):
    return x.reshape(-1, x.shape[-1])


def fit_models(docs, frames):
    label_list = [direct_labels(doc, frame.item.fields) for doc, frame in zip(docs, frames, strict=True)]
    y = np.concatenate([lab.ravel() for lab in label_list])
    y_direct = np.concatenate([lab.any(axis=1) for lab in label_list])
    train = np.concatenate([flatten(matrix_features(frame)) for frame in frames])
    x_weak = np.concatenate([flatten(matrix_features(frame, 'no_context')) for frame in frames])
    difficulty = np.concatenate([
        np.where(lab & (frame.raw < .78), 3.0, np.where(~lab.astype(bool) & (frame.raw >= .50), 2., 1.)).ravel()
        for lab, frame in zip(label_list, frames, strict=True)
    ])
    config = dict(max_iter=90, min_samples_leaf=12, max_leaf_nodes=23, random_state=825)
    hgb = HistGradientBoostingClassifier(**config)
    return {
        'direct': LogisticRegression(C=2., max_iter=350).fit(train, y),
        'hard_weighted': HistGradientBoostingClassifier(**config).fit(train, y, sample_weight=difficulty),
        'hgb': hgb.fit(train, y),
        'no_context': LogisticRegression(C=2., max_iter=350).fit(x_weak, y),
        'matchability': LogisticRegression(C=2., max_iter=350).fit(
            np.concatenate([matrix_features(frame).max(axis=1) for frame in frames]), y_direct),
    }


def reverse_rank(matrix, allowed):
    masked = np.where(allowed, matrix, -1)
    rows = np.argsort(-masked, axis=0, kind='stable')
    reverse = np.argsort(rows, axis=0, kind='stable')
    return matrix + np.where(allowed & (matrix >= .12), .10 / (1 + reverse), 0.)


def joint_leads(frame, matrix, gate, locked):
    """Try unmatched source columns against unused target fields, with an abstain option."""
    rows, n = matrix.shape
    used = {field for field in locked if field is not None}
    weights = np.full((rows, n + rows), -1e5)
    for i in range(rows):
        weights[i, n+i] = 0
        if locked[i] is None:
            for j in np.flatnonzero(frame.ready[i] & (matrix[i] > gate)):
                if j not in used:
                    weights[i, j] = matrix[i, j] - gate + .025 * ENTITY_FIELDS[frame.item.entity][frame.item.fields[j]]['required']
    _, chosen = linear_sum_assignment(weights, maximize=True)
    return [locked[i] if locked[i] is not None else int(j) if j < n else None for i, j in enumerate(chosen)]


def predictors(frame, models, old, frozen):
    direct_features = matrix_features(frame)
    def predict(name, vectors=direct_features):
        return models[name].predict_proba(flatten(vectors))[:, 1].reshape(frame.raw.shape)
    direct = predict('direct')
    hard = predict('hard_weighted')
    typed = old.predict(frame, METHODS[frozen['winner']['strategy']][0])
    lexical = frame.item.features
    mixed = .28 * frame.raw + .36 * direct + .36 * hard
    matchability = models['matchability'].predict_proba(direct_features.max(axis=1))[:, 1]
    return {
        'exact': lexical[:, :, 1], 'rapidfuzz_pairs': lexical[:, :, 2],
        'char': lexical[:, :, 3], 'bm25': lexical[:, :, 4], 'raw_hgb': frame.raw,
        'phase6_all': typed, 'direct': direct, 'no_context': predict('no_context', matrix_features(frame, 'no_context')),
        'hgb': predict('hgb'), 'hard_weighted': hard, 'ensemble': mixed,
        'reverse': reverse_rank(mixed, frame.ready),
        'two_stage': mixed * matchability[:, None],
    }


def select_rank(frame, matrix, gate, reference=None, joint=False):
    allowed = frame.ready & (matrix >= gate)
    ranks = ordered(matrix, allowed)
    if not joint and reference is None:
        return ranks
    locked = [frame.item.fields.index(ref['prediction']) if ref['prediction'] else None for ref in reference]
    priority = joint_leads(frame, matrix, gate, locked) if joint else locked
    return [(j, *(k for k in ranks[i] if k != j)) if j is not None else ranks[i] for i, j in enumerate(priority)]


def fit_calibrators(docs, frames, matrices, ranks):
    points, observed = [], []
    for doc, frame, matrix, lines in zip(docs, frames, matrices, ranks, strict=True):
        for i, (col, indices) in enumerate(zip(doc['columns'], lines, strict=True)):
            if indices:
                j = indices[0]
                rival = matrix[i, indices[1]] if len(indices) > 1 else 0.
                points.append((float(matrix[i, j]), float(matrix[i, j] - rival)))
                observed.append(int(col['expected'] == frame.item.fields[j]))
    values = np.asarray(points)
    labels = np.asarray(observed)
    logistic = LogisticRegression(C=2., max_iter=350).fit(values, labels)
    iso = IsotonicRegression(out_of_bounds='clip').fit(values[:, 0], labels)
    return logistic, iso


def probabilities(matrix, ranks, logistic, iso, method):
    if method == 'raw':
        return [float(matrix[i, row[0]]) if row else None for i, row in enumerate(ranks)]
    points = [(float(matrix[i, row[0]]), float(matrix[i, row[0]] - (matrix[i, row[1]] if len(row) > 1 else 0.)))
              if row else (0., 0.) for i, row in enumerate(ranks)]
    x = np.asarray(points)
    scores = logistic.predict_proba(x)[:, 1] if method == 'logistic' else iso.predict(x[:, 0])
    return [float(v) if row else None for v, row in zip(scores, ranks, strict=True)]


def high_labels(docs, frames, ranked, scores, threshold, group=None, bounds=None):
    decisions = []
    for doc, frame, lines, values in zip(docs, frames, ranked, scores, strict=True):
        selected = []
        for i, (line, value) in enumerate(zip(lines, values, strict=True)):
            field = frame.item.fields[line[0]] if line else None
            key = doc['entity'] if group == 'entity' else (doc['entity'], field)
            minimum = bounds.get(key, threshold) if bounds else threshold
            if value is not None and value >= minimum:
                selected.append((i, field, value))
        assigned = [None] * len(lines)
        used = set()
        for i, field, value in sorted(selected, key=lambda row: (-row[2], row[0])):
            if field not in used:
                assigned[i] = field
                used.add(field)
        decisions.append(assigned)
    return decisions


def calibration_curve(docs, frames, ranked, scores, reference):
    # Fixed grid avoids choosing a cutoff using the independent split.
    results = []
    for threshold in (*np.linspace(0, 1, 101).tolist(), 1.01):
        high = high_labels(docs, frames, ranked, scores, threshold)
        stat = observe(docs, frames, reference, ranked, high)['high']
        results.append({'threshold': threshold, **stat})
    best = {}
    for p in LEVELS:
        eligible = [r for r in results if r['precision'] >= p and r['correct'] >= 8]
        best[str(p)] = max(eligible, key=lambda r: (r['correct'], -r['wrong'], r['threshold'])) if eligible else None
    return best


def group_bounds(docs, frames, ranked, scores, *, by, target=.95):
    data = defaultdict(list)
    for doc, frame, lines, values in zip(docs, frames, ranked, scores, strict=True):
        for col, line, value in zip(doc['columns'], lines, values, strict=True):
            if line:
                field = frame.item.fields[line[0]]
                data[doc['entity'] if by == 'entity' else (doc['entity'], field)].append((value, col['expected'] == field))
    bounds = {}
    for group, rows in data.items():
        qualifying = []
        for threshold in sorted({v for v, _ in rows}):
            truth = [correct for value, correct in rows if value >= threshold]
            if len(truth) >= 12 and sum(truth) / len(truth) >= target:
                qualifying.append(threshold)
        if qualifying:
            bounds[group] = min(qualifying)
    return bounds


def retain_agreeing_baseline(frames, reference, ranked, high):
    result = []
    for frame, ref, ranks, available in zip(frames, reference, ranked, high, strict=True):
        locked = [
            row['prediction'] if indices and row['prediction'] == frame.item.fields[indices[0]] else None
            for row, indices in zip(ref, ranks, strict=True)
        ]
        reserved = set(locked) - {None}
        result.append([old if old is not None else new if new not in reserved else None
                       for old, new in zip(locked, available, strict=True)])
    return result


def offline_research(resources, frozen, output):
    lex, base, _, aliases, old = resources
    panels = build_panels()
    manifest = panel_manifest(panels)
    write(output / 'new-panel-manifest.json', {'version': VERSION, 'splits': manifest})
    for split, docs in panels.items():
        write(output / f'new-{split}.json', {'version': VERSION, 'split': split, 'documents': docs})
    p6_dev, _ = read_phase6(P6, 'development')
    train = p6_dev + panels['train']
    model_started = perf_counter()
    models = fit_models(train, build_frames(train, lex, base, aliases))
    train_ms = (perf_counter() - model_started) * 1000
    rule = frozen['winner']
    mode, width, refine, pair = METHODS[rule['strategy']]

    def prepare(docs):
        started = perf_counter()
        frames = build_frames(docs, lex, base, aliases)
        base_results = [make_predictions(propose(f, old, mode, width, refine, pairwise=pair),
                                         rule['threshold'], rule['margin']) for f in frames]
        scores = [predictors(frame, models, old, frozen) for frame in frames]
        return frames, base_results, scores, (perf_counter() - started) * 1000

    dev = panels['development']
    dev_frames, dev_ref, dev_scores, dev_ms = prepare(dev)
    names = list(dev_scores[0])
    experiments = []
    for method in names + ['hold_only', 'bidirectional_joint']:
        for gate in (.02, .06, .12, .22):
            combo = 'reverse' if method in ('hold_only', 'bidirectional_joint') else method
            ranks = [select_rank(f, s[combo], gate, ref if method in ('hold_only', 'bidirectional_joint') else None,
                                 method == 'bidirectional_joint')
                     for f, s, ref in zip(dev_frames, dev_scores, dev_ref, strict=True)]
            stat = rank_metrics(dev, dev_frames, ranks)
            experiments.append({'method': method, 'score': combo, 'gate': gate, **stat})
    possible = [m for m in experiments if m['negative_shown'] / max(1,m['negative']) <= .20]
    choice = max(possible or experiments, key=lambda m: (m['top1'], m['top3'], -m['negative_shown']))
    method, gate, model_name = choice['method'], choice['gate'], choice['score']

    def applying(frames, scores, base_results):
        values = [s[model_name] for s in scores]
        ranks = [select_rank(f, s, gate, ref if method in ('hold_only', 'bidirectional_joint') else None,
                             method == 'bidirectional_joint') for f, s, ref in zip(frames, values, base_results, strict=True)]
        return values, ranks

    cal = panels['calibration']
    cal_frames, cal_ref, cal_scores, cal_ms = prepare(cal)
    cal_values, cal_ranks = applying(cal_frames, cal_scores, cal_ref)
    logistic, iso = fit_calibrators(cal, cal_frames, cal_values, cal_ranks)
    raw_cal = {kind: [probabilities(m, rr, logistic, iso, kind) for m, rr in zip(cal_values, cal_ranks, strict=True)]
               for kind in ('raw', 'logistic', 'isotonic')}
    curves = {kind: calibration_curve(cal, cal_frames, cal_ranks, q, cal_ref) for kind, q in raw_cal.items()}
    method_cal = max(curves, key=lambda kind: ((curves[kind]['0.95'] or {}).get('correct', -1), kind == 'logistic'))
    cutoff = (curves[method_cal]['0.95'] or {}).get('threshold', 1.01)
    bounds = {by: group_bounds(cal, cal_frames, cal_ranks, raw_cal[method_cal], by=by)
              for by in ('entity', 'field')}
    policy = {'chosen': choice, 'calibration': method_cal, 'high_cutoff': cutoff, 'risk_curves': curves,
              'basis': frozen['sha256'], 'data_manifest': manifest,
              'model_digests': {k: sha256(pickle.dumps(v, protocol=5)).hexdigest()
                                for k, v in {**models, 'logistic_calibrator': logistic, 'isotonic_calibrator': iso}.items()},
              'bound_groups': {by: [[key, value] for key, value in rows.items()] for by, rows in bounds.items()},
              'code_sha': {f.name: sha256(f.read_bytes()).hexdigest() for f in
                           (Path(__file__), Path(__file__).with_name('mapping_hold_recall_data.py'),
                            Path(__file__).with_name('mapping_hold_recall_workflow.py'))}}
    policy['sha256'] = sha(policy)
    write(output / 'review-policy.json', policy)
    # Policy and thresholds are frozen above. Report these results without reselecting any winner.
    docs = panels['independent']
    frames, ref, scores, holdout_ms = prepare(docs)
    matrices, ranked = applying(frames, scores, ref)
    high_scores = [probabilities(m, rr, logistic, iso, method_cal) for m, rr in zip(matrices, ranked, strict=True)]
    high = high_labels(docs, frames, ranked, high_scores, cutoff)
    observed = observe(docs, frames, ref, ranked, high)
    agreeing = retain_agreeing_baseline(frames, ref, ranked, high)
    agreeing_result = observe(docs, frames, ref, ranked, agreeing)
    from mapping_hold_recall_workflow import DocumentReview, document_review

    previews = [document_review(d, f, m, rr, p, h).model_dump(mode='json') for d, f, m, rr, p, h in
                zip(docs, frames, matrices, ranked, high_scores, high, strict=True)]
    write(output / 'review-result.schema.json', DocumentReview.model_json_schema())
    write(output / 'independent-review-dto.json', previews)
    calibration_transfer = {}
    for kind, cutoffs in curves.items():
        q = [probabilities(m, rr, logistic, iso, kind) for m, rr in zip(matrices, ranked, strict=True)]
        calibration_transfer[kind] = {p: observe(docs, frames, ref, ranked, high_labels(
            docs, frames, ranked, q, entry['threshold']))['high'] if entry else None for p, entry in cutoffs.items()}
    for by, thresholds in bounds.items():
        calibration_transfer[by] = observe(docs, frames, ref, ranked, high_labels(
            docs, frames, ranked, high_scores, cutoff, by, thresholds))['high']
    # Measure raw retrieval independently of the display/policy gate.
    comparisons = {name: rank_metrics(docs, frames, [
        ordered(methods[name], np.ones_like(methods[name], dtype=bool)) if name != 'exact'
        else ordered(methods[name], methods[name] > 0)
        for f, methods in zip(frames, scores, strict=True)]) for name in names}
    for setting in ('hold_only', 'bidirectional_joint'):
        comparisons[setting] = rank_metrics(docs, frames, [
            select_rank(f, sc['reverse'], gate, rr, setting == 'bidirectional_joint')
            for f, sc, rr in zip(frames, scores, ref, strict=True)])
    original = [baseline(f.item) for f in frames]
    baseline_rf = risk_counts(docs, original)
    by_band = defaultdict(Counter)
    for doc, f, rr, predictive in zip(docs, frames, ranked, high_scores, strict=True):
        for col, row, prob in zip(doc['columns'], rr, predictive, strict=True):
            if row:
                band = f'{min(int(prob*10), 9)/10:.1f}'
                by_band[band]['count'] += 1
                by_band[band]['correct'] += col['expected'] == f.item.fields[row[0]]
    summary = {'policy_sha': policy['sha256'], 'datasets': manifest, 'train_ms': train_ms, 'dev_ms': dev_ms,
               'cal_ms': cal_ms, 'independent_ms': holdout_ms, 'runtime': platform.python_version(),
               'development_grid': experiments, 'reference': risk_counts(docs, ref), 'existing_exact_rapid': baseline_rf,
               'original_final_ranks': {name: rank_metrics(docs, frames, [
                   [tuple(f.item.fields.index(v) for v in a['top3']) for a in row]
                   for f, row in zip(frames, predictions, strict=True)])
                   for name, predictions in [('Phase6', ref), ('ExactRapidFuzz', original)]},
               'independent_ranks': comparisons, 'review_metrics': rank_metrics(docs, frames, ranked),
               'review': observed, 'posthoc_agreeing_baseline_defaults': agreeing_result,
               'calibration_transfer': calibration_transfer, 'bands': by_band}
    write(output / 'independent-results.json', summary)
    stress = contrast_panel()
    challenge, expectation, values, _ = prepare(stress)
    matrices, rankings = applying(challenge, values, expectation)
    write(output / 'contrast-results.json', {
        'policy_sha': policy['sha256'], 'data_sha': sha(stress),
        'limits': 'One changing column plus fixed context outside the full-document benchmark; no model fitting.',
        'cases': [{
            'document': doc, 'rank': [frame.item.fields[j] for j in rank[0][:5]],
            'blocked': {frame.item.fields[j]: str(reason) for j, reason in enumerate(frame.item.hard[0])
                        if reason is not None},
        } for doc, frame, rank in zip(stress, challenge, rankings, strict=True)],
    })
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('audit', 'rank', 'all'), default='all', nargs='?')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    p5, p6 = read_policy(P5 / 'frozen-policy.json'), read_policy(P6 / 'frozen-policy.json')
    with threadpool_limits(limits=2):
        *resources, provenance = setup(SimpleNamespace(phase5=P5, output=P6, data=DATA))
        if provenance != p6['provenance'] or p5['provenance']['code_sha256'] != runtime_digest():
            raise ValueError('Original frozen training provenance could not be reproduced')
        if args.mode != 'rank':
            audit_prior(resources, p5, p6, OUT)
        if args.mode != 'audit':
            offline_research(resources, p6, OUT)


if __name__ == '__main__':
    main()

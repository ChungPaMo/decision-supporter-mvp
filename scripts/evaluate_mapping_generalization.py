"""Read-only reproduction, ablations, and reliability evaluation for the frozen HOLD policy."""
import argparse
from collections import Counter
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import re
from types import SimpleNamespace

import numpy as np
from scipy.stats import beta
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.parsing import FileError
from evaluate_mapping_hold_followup import CODE, OUT as FOLLOWUP, read
from evaluate_mapping_hold_recall import (
    DATA, OUT as EARLIER, P5, P6, ROOT, fit_calibrators, fit_models as fit_prior,
    high_labels, predictors, probabilities, read_phase6, read_policy, select_rank, setup,
)
from evaluate_mapping_research import write
from mapping_generalization_data import (
    DIRECT, NON, OUT, TRANSFORM, UNKNOWN, calibration_panels, composite_header_probe, freeze, public_panels, workbook_panel,
)
from mapping_hold_followup_rank import evidence, fit_models, market_scores, role_fields, union_mask, variants, with_locks
from mapping_phase5_data import read_panel as read_phase5
from mapping_phase6_rank import build_frames, ordered
from mapping_research_data import csv_bytes, load_frozen, norm, sha

THRESHOLDS = (.50, .60, .70, .75, .80, .85, .90, .925, .95, .975, .99, 1.01)
TARGET = .95


def model_input(doc):
    return {'entity': doc['entity'], 'title': doc['title'],
            'columns': [{'header': c['header'], 'values': list(c['values'])} for c in doc['columns']]}


def model_documents(docs, frames_fn):
    try:
        return frames_fn([model_input(d) for d in docs])
    except FileError:
        raise ValueError('A previously validated training document could not be parsed') from None


class Frozen:
    def __init__(self):
        self.policy = read_policy(FOLLOWUP / 'confirmation/frozen-policy.json')
        assert self.policy['method'] == 'typed_role_first'
        assert set(CODE) == self.policy['code'].keys()
        for name, checksum in self.policy['code'].items():
            if sha256((Path(__file__).with_name(name)).read_bytes()).hexdigest() != checksum:
                raise ValueError(f'Frozen policy source changed: {name}')
        self.prior = read_policy(EARLIER / 'review-policy.json')
        assert self.prior['sha256'] == self.policy['prior_policy_sha256']
        self.phase6 = read_policy(P6 / 'frozen-policy.json')
        self.lex, self.generator, _, self.aliases, self.scorer, provenance = setup(SimpleNamespace(phase5=P5, output=P6, data=DATA))
        assert self.phase6['provenance'] == provenance
        self.splits = training_sections()
        early = self.splits['HOLD train']
        development = self.splits['HOLD development']
        calibration = self.splits['HOLD calibration']
        prior_training = self.splits['Phase 6 development'] + early
        self.prior_models = fit_prior(prior_training, model_documents(prior_training, self.frames))
        cal_frames = model_documents(calibration, self.frames)
        scores = [self.predict(frame)['two_stage'] for frame in cal_frames]
        ranks = [select_rank(frame, score, self.prior['chosen']['gate'])
                 for frame, score in zip(cal_frames, scores, strict=True)]
        self.logistic, self.isotonic = fit_calibrators(calibration, cal_frames, scores, ranks)
        train = early + development
        frames = model_documents(train, self.frames)
        self.models = fit_models(train, frames, [evidence(model_input(d), f) for d, f in zip(train, frames, strict=True)])

    def frames(self, docs):
        return build_frames(docs, self.lex, self.generator, self.aliases)

    def predict(self, frame):
        return predictors(frame, self.prior_models, self.scorer, self.phase6)

    def ablate(self, raw, frame, ev, scores, model_scores, locks):
        point, pair, base = model_scores
        role, columns = ev.role, frame.item.relations
        complete = .24*base + .24*point + .20*pair + .39*role + .06*columns
        mask = union_mask(frame, ev, scores)
        rows = (base.max(axis=1) >= .035) | (role.max(axis=1) > 0) | (point.max(axis=1) >= .70)
        legal = mask & rows[:, None]
        no_inverse = np.zeros_like(mask)
        for score in [scores[name] for name in ('rapidfuzz_pairs', 'bm25', 'raw_hgb', 'direct', 'two_stage')]:
            for i, ranked in enumerate(ordered(score, ev.eligible)):
                no_inverse[i, list(ranked[:3])] = True
        no_inverse = (no_inverse | (role > 0) | (frame.alias >= .82)) & ev.eligible

        # Remove evidence from the downstream feature path as well as the final score.
        no_examples_frame = replace(frame, alias=np.zeros_like(frame.alias))
        scores_no_examples = self.predict(no_examples_frame)
        ev_no_examples = evidence(raw, no_examples_frame)
        pt0, pair0, base0 = market_scores(no_examples_frame, ev_no_examples, scores_no_examples, self.models)
        without_rel = replace(frame, neighborhood=np.zeros_like(frame.neighborhood),
                              item=replace(frame.item, relations=np.zeros_like(columns)))
        scores_without_rel = self.predict(without_rel)
        ev_without_rel = evidence(raw, without_rel)
        pt1, pair1, base1 = market_scores(without_rel, ev_without_rel, scores_without_rel, self.models)
        # Keep hard native checks for this ranking ablation. Remove role features from the fitted
        # rerank inputs, candidate support and direct role boost. The calibrated locks stay fixed.
        no_role_ev = replace(ev, role=np.zeros_like(role), features=ev.features.copy())
        no_role_ev.features[:, :, -5] = 0
        no_role_ev.features[:, :, -1] = 0
        pt2, pair2, _ = market_scores(frame, no_role_ev, scores, self.models)

        experiments = {
            'no_pairwise': (complete - .20*pair, legal, locks),
            'no_specialist': (complete - .24*point, legal, locks),
            'no_base': (complete - .24*base, legal, locks),
            'no_role_rerank': (.24*base + .24*pt2 + .20*pair2 + .06*columns,
                               union_mask(frame, no_role_ev, scores) & rows[:, None], locks),
            'no_cross_column': (.24*base1 + .24*pt1 + .20*pair1 + .39*role,
                                union_mask(without_rel, ev_without_rel, scores_without_rel) & rows[:, None], locks),
            'no_examples': (.24*base0 + .24*pt0 + .20*pair0 + .39*role + .06*columns,
                            union_mask(no_examples_frame, ev_no_examples, scores_no_examples) & rows[:, None], locks),
            'no_inverse_retrieval': (complete, no_inverse & rows[:, None], locks),
            'no_incumbent_lock': (complete, legal, [None] * len(locks)),
            'no_review_recovery': (complete, legal & frame.ready, locks),
            'no_outside_role_veto': (complete, legal | (frame.ready & np.array(
                [reason == 'NO_MATCH' and not frame.item.route_suspect for reason in ev.excluded])[:, None]), locks),
            'no_native_mask': (complete, legal | (rows[:, None] & np.array(
                [reason is None for reason in ev.excluded])[:, None]), locks),
        }
        return {name: with_locks(ordered(matrix, eligible), incumbent)
                for name, (matrix, eligible, incumbent) in experiments.items()}

    def rank(self, raw, *, ablations=False):
        frame, = self.frames([raw])
        scores = self.predict(frame)
        previous = select_rank(frame, scores['two_stage'], self.prior['chosen']['gate'])
        prob = probabilities(scores['two_stage'], previous, self.logistic, self.isotonic, self.prior['calibration'])
        high, = high_labels([raw], [frame], [previous], [prob], self.prior['high_cutoff'])
        ev = evidence(raw, frame)
        fields = frame.item.fields
        locks = [j if j is not None and ev.eligible[i, j] and frame.ready[i, j] and
                 (ev.role[i, j] or not ev.role[i].any()) else None
                 for i, name in enumerate(high) for j in [fields.index(name) if name else None]]
        methods, matrices = variants(frame, ev, scores, None, self.models, locks)
        chosen = methods[self.policy['method']]
        matrix = matrices[self.policy['method']]
        if ablations:
            methods.update(self.ablate(raw, frame, ev, scores, market_scores(frame, ev, scores, self.models), locks))
        methods['pre_followup'] = previous
        rows = []
        for i, indices in enumerate(chosen):
            if not indices:
                rows.append({'features': None, 'native': False, 'legacy_high': False, 'exclusion': ev.excluded[i],
                             'guard': str(frame.item.hard[i, int(np.argmax(scores['two_stage'][i]))])})
                continue
            j, *rivals = indices
            # No raw or new probability is exposed as a calibrated score until the new fit step.
            features = [float(matrix[i, j]), float(matrix[i, j]-matrix[i, rivals[0]]) if rivals else float(matrix[i, j]),
                        float(scores['two_stage'][i, j]), float(ev.role[i, j]), float(frame.item.features[i, j, 1]),
                        float(frame.item.relations[i, j]), float(frame.ready[i, j]), float(locks[i] is not None)]
            rows.append({'features': features, 'native': bool(frame.ready[i, j]), 'legacy_high': locks[i] is not None,
                         'exclusion': ev.excluded[i], 'guard': str(frame.item.hard[i, j])})
        return {key: [[fields[j] for j in line[:5]] for line in rank] for key, rank in methods.items()}, rows

    def score(self, docs, *, ablations=False):
        out = []
        for doc in docs:
            reason = doc.get('parse_blocked')
            if not reason:
                try:
                    methods, rows = self.rank(model_input(doc), ablations=ablations)
                except FileError as error:
                    reason = error.code
            if reason:
                rows = [{'features': None, 'native': False, 'legacy_high': False,
                         'exclusion': 'PARSE_BLOCKED', 'guard': reason} for _ in doc['columns']]
                methods = {}
            out.append((doc, methods, rows))
        return out


def training_sections():
    return {
        'Phase 1 generator train': load_frozen(DATA, 'train')[0],
        'Phase 5 extra train': read_phase5(P5, 'train_extra')[0],
        'Phase 5 development': read_phase5(P5, 'development')[0],
        'Phase 5 calibration': read_phase5(P5, 'calibration')[0],
        'Phase 6 development': read_phase6(P6, 'development')[0],
        'HOLD train': read(EARLIER / 'new-train.json')['documents'],
        'HOLD development': read(EARLIER / 'new-development.json')['documents'],
        'HOLD calibration': read(EARLIER / 'new-calibration.json')['documents'],
        'HOLD selection': read(EARLIER / 'new-independent.json')['documents'],
        'Follow-up diagnostic 1': read(FOLLOWUP / 'independent-panel.json')['documents'],
        'Follow-up diagnostic 2': read(FOLLOWUP / 'transfer/independent-panel.json')['documents'],
    }


def legacy_judgement(doc):
    return dict(doc, columns=[dict(c, judgement=DIRECT if c['expected'] else
                                  TRANSFORM if c.get('state') == 'TRANSFORM_REQUIRED' else NON)
                              for c in doc['columns']])


def historical():
    def docs(path):
        return read(ROOT / path)['documents']

    first = load_frozen(DATA, 'final')[0]
    phase2 = docs('phase2/confirmatory/panel.json')
    ids = set(docs('phase2/smoke-mini-plan.json'))
    smoke = [d for d in load_frozen(DATA, 'calibration')[0] if d['id'] in ids]
    p8_plan = read(ROOT / 'phase7/plan-smoke.json')['plan']
    ref = p8_plan['source_sha256']
    p8_docs = [doc for doc in read_phase6(P6, 'development')[0] if doc['id'] in ref]
    if not p8_docs:
        p8_docs = [doc for doc in read_phase6(P6, 'development')[0]
                   if sha256(csv_bytes(doc)).hexdigest() in ref]
    if len(p8_docs) != 2 or sum(len(d['columns']) for d in p8_docs) != 25:
        raise ValueError('Phase 8 exact two-document source did not match')
    p7 = docs('phase7/independent.json')
    subset = set(docs('phase7/local-holdout.json'))
    return {
        'phase1_final_phase3_final_phase4_replay': first,
        'phase2_confirmatory_phase3_confirmatory_phase4_replay': phase2,
        'phase2_smoke': smoke,
        'phase5_holdout': read_phase5(P5, 'holdout')[0],
        'phase6_holdout': read_phase6(P6, 'holdout')[0],
        'phase7_independent': p7,
        'phase7_six_document_llm_subset': [d for d in p7 if d['id'] in subset],
        'phase8_smoke': p8_docs,
        'frozen_100pct_confirmation': docs('hold-recall-followup/confirmation/independent-panel.json'),
    }


def row_view(scored, method):
    for doc, methods, rows in scored:
        order = methods.get(method, [[] for _ in rows])
        for i, (col, row, rank) in enumerate(zip(doc['columns'], rows, order, strict=True), 1):
            yield doc, i, col, row, rank


def measured(scored, method, defaults=None):
    c = Counter(documents=len(scored), columns=0, direct=0, top1=0, top3=0, direct_no_candidate=0,
                wrong_direct_top1=0, non_match=0, non_match_shown=0, transform=0, transform_shown=0,
                unadjudicated=0, unadjudicated_shown=0, high_correct=0, high_wrong=0, high_unadjudicated=0,
                high=0, review_needed=0, direct_needs_review=0, user_confirmed=0, registered=0,
                row_or_table_unresolved=0, parse_blocked_columns=0)
    for doc, i, col, row, rank in row_view(scored, method):
        label = col['judgement']
        gold = col['expected']
        eligible = defaults is not None and (doc['id'], i) in defaults
        c['columns'] += 1
        c['parse_blocked_columns'] += row['exclusion'] == 'PARSE_BLOCKED'
        c['row_or_table_unresolved'] += not rank and row['exclusion'] not in ('TRANSFORM_REQUIRED', 'NO_MATCH')
        c['high'] += eligible
        c['review_needed'] += bool(rank) and not eligible
        if label == DIRECT:
            c['direct'] += 1
            c['top1'] += rank[:1] == [gold]
            c['top3'] += gold in rank[:3]
            c['direct_no_candidate'] += not rank
            c['wrong_direct_top1'] += bool(rank) and rank[0] != gold
            c['direct_needs_review'] += bool(rank) and not eligible
        else:
            category = {NON:'non_match', TRANSFORM:'transform', UNKNOWN:'unadjudicated'}[label]
            c[category] += 1
            c[category + '_shown'] += bool(rank)
        if eligible:
            if label == UNKNOWN:
                c['high_unadjudicated'] += 1
            else:
                c['high_correct' if rank[:1] == [gold] and gold is not None else 'high_wrong'] += 1
    return dict(c)


def exact_lower_bound(correct, wrong):
    """One-sided 95% exact binomial bound, descriptive when columns cluster."""
    return float(beta.ppf(.05, correct, wrong + 1)) if correct else 0.


def confidence_scores(scored, model, method):
    result = {}
    for doc, i, _, row, rank in row_view(scored, method):
        if rank and row['features'] is not None:
            result[doc['id'], i] = float(model.predict_proba([row['features']])[0, 1])
    return result


def select_defaults(scored, predictions, method, threshold):
    # A top recommendation must remain natively legal, and target conflicts require review.
    guarded = {}
    for doc, i, _, row, rank in row_view(scored, method):
        if rank and row['native'] and predictions.get((doc['id'], i), -1) >= threshold:
            candidates = guarded.setdefault((doc['id'], rank[0]), [])
            candidates.append((doc['id'], i))
    return {rows[0] for rows in guarded.values() if len(rows) == 1}


def assess_defaults(scored, defaults, method):
    stats = measured(scored, method, defaults)
    groups = {}
    for doc, i, col, _, rank in row_view(scored, method):
        if (doc['id'], i) in defaults:
            group = groups.setdefault(doc['family'], Counter())
            category = 'unknown' if col['judgement'] == UNKNOWN else 'correct' if [col['expected']] == rank[:1] else 'wrong'
            group[category] += 1
    return {
        'high': stats['high'], 'correct': stats['high_correct'], 'wrong': stats['high_wrong'],
        'unadjudicated': stats['high_unadjudicated'],
        'precision_lower95_columns': exact_lower_bound(stats['high_correct'], stats['high_wrong']),
        'families_with_defaults': len(groups), 'families_with_wrong_default': sum(g['wrong'] > 0 for g in groups.values()),
        'family_counts': groups,
    }


def calibrate(fit, risk, method):
    x, y = [], []
    for _, _, col, row, rank in row_view(fit, method):
        if rank and row['features'] is not None and col['judgement'] != UNKNOWN:
            x.append(row['features'])
            y.append(rank[0] == col['expected'])
    model = LogisticRegression(C=.4, max_iter=400).fit(x, y)
    f_scores = confidence_scores(fit, model, method)
    r_scores = confidence_scores(risk, model, method)
    f_curve = {t: assess_defaults(fit, select_defaults(fit, f_scores, method, t), method) for t in THRESHOLDS}
    options = [t for t, info in f_curve.items() if info['precision_lower95_columns'] >= TARGET and not info['wrong']]
    # A single threshold chosen on fit is then checked on risk. The risk curve is descriptive only.
    threshold = max(options, key=lambda t: (f_curve[t]['high'], t)) if options else 1.01
    r_curve = {t: assess_defaults(risk, select_defaults(risk, r_scores, method, t), method) for t in THRESHOLDS}
    bound = r_curve[threshold]['precision_lower95_columns']
    passed = bound >= TARGET and r_curve[threshold]['wrong'] == 0
    return model, {'threshold': threshold, 'fit_curve': f_curve, 'risk_curve': r_curve, 'risk_passed': passed,
                   'precision_goal': TARGET, 'coefficients': model.coef_.tolist(), 'intercept': model.intercept_.tolist(),
                   'fit_labels_seen': len(x), 'risk_at_selected_threshold': r_curve[threshold]}


def confidence_distribution(scored, scores, method):
    bands = {}
    for name in ('legacy_high', 'legacy_review_direct', 'all_candidates'):
        values, correct = [], []
        counts = Counter()
        for doc, i, col, row, rank in row_view(scored, method):
            score = scores.get((doc['id'], i))
            eligible = {'legacy_high': row['legacy_high'],
                        'legacy_review_direct': not row['legacy_high'] and col['judgement'] == DIRECT,
                        'all_candidates': True}[name]
            if score is None or not eligible:
                continue
            band = f'{min(int(score*10), 9)/10:.1f}'
            counts[band] += 1
            if col['judgement'] != UNKNOWN:
                values.append(score)
                correct.append(bool(col['expected'] and rank[0] == col['expected']))
        difference = np.array(values) - np.array(correct)
        bands[name] = {'by_decile': counts, 'scored': sum(counts.values()), 'adjudicated': len(values),
                       'median': float(np.median(values)) if values else None,
                       'brier': float(np.mean(difference ** 2)) if values else None,
                       'observed_correct': sum(correct)}
    return bands


def leakage(engine, confirmation, novel):
    canon = {norm(field) for schema in ENTITY_FIELDS.values() for field in schema}
    history = {key: list(value) for key, value in engine.splits.items()}

    def sets(docs):
        return ({d['id'] for d in docs}, {sha256(csv_bytes(d)).hexdigest() for d in docs},
                {norm(c['header']) for d in docs for c in d['columns']} - canon)

    ours = {label: sets(docs) for label, docs in {'old_confirmation': confirmation, **novel}.items()}
    overlap = {}
    for label, (target_ids, target_bytes, target_headers) in ours.items():
        overlap[label] = {}
        comparison = history if label == 'old_confirmation' else {'old confirmation': confirmation, **history,
                                                                  **{k: v for k, v in novel.items() if k != label}}
        for name, train in comparison.items():
            i, s, h = sets(train)
            overlap[label][name] = {'ids': len(target_ids & i), 'exact_csv': len(target_bytes & s),
                                    'shared_noncanonical_headers': len(target_headers & h),
                                    'header_examples': sorted(target_headers & h)[:12]}

    def vocab(header):
        return set(re.findall(r'[^\W_]+', header.casefold()))

    related = [d for name, docs in history.items() if name.startswith(('HOLD', 'Follow-up')) for d in docs]
    shapes = {}
    for doc in related:
        for c in doc['columns']:
            if c['expected']:
                shapes.setdefault((doc['entity'], c['expected']), set()).add(c['header'])
    examples = {}
    for label, docs in {'old_confirmation': confirmation, **novel}.items():
        counts = Counter()
        for doc in docs:
            for c in doc['columns']:
                field = c['expected']
                if field is None:
                    continue
                words = vocab(c['header'])
                match = max((len(words & vocab(h))/max(1, len(words | vocab(h)))
                             for h in shapes.get((doc['entity'], field), ())), default=0.)
                counts['direct'] += 1
                counts['role_rule_exact'] += field in role_fields(doc['entity'], c['header'])
                counts['same_target_jaccard_50'] += match >= .50
        examples[label] = counts

    metamorphic = []
    for doc in confirmation[:5] + novel['workbook'][:6]:
        if doc.get('parse_blocked'):
            continue
        altered = dict(doc, documentation_gold='replace')
        altered['columns'] = [dict(c, expected='CORRUPTED', semantic='CORRUPTED', judgement='CORRUPTED',
                                   scenario='CORRUPTED', state='CORRUPTED') for c in doc['columns']]
        first, second = model_input(doc), model_input(altered)
        base, changed = engine.rank(first), engine.rank(second)
        metamorphic.append({'id': doc['id'], 'same_input': first == second, 'same_output': base == changed})
    assert all(r['same_input'] and r['same_output'] for r in metamorphic)
    all_inputs = {**{name: sets(docs) for name, docs in history.items()}, **ours}
    repeated_input = []
    partitions = list(all_inputs)
    for j, name in enumerate(partitions):
        ids, codes, _ = all_inputs[name]
        for other in partitions[:j]:
            others, other_codes, _ = all_inputs[other]
            if ids & others or codes & other_codes:
                repeated_input.append({'first': other, 'second': name, 'same_id': len(ids & others),
                                       'same_bytes': len(codes & other_codes)})
    return {'overlap': overlap, 'vocabulary_and_role_rules': examples, 'label_mutation': metamorphic,
            'repeated_input_between_partitions': repeated_input,
            'allowed_inference_input': ['route/entity', 'source title', 'headers', 'source values'],
            'route_scope': 'Known target document type. Template retrieval is evaluated separately.'}


def run(stage):
    OUT.mkdir(parents=True, exist_ok=True)
    cal = calibration_panels()
    workbook, parse_review = workbook_panel(OUT / 'workbooks')
    actual, erp, provenance = public_panels()
    sources = {'workbook': workbook, 'public_actual': actual, 'public_erp': erp}
    fingerprints = {name: freeze(data, OUT / f'{name}-panel.json') for name, data in
                    (('cal_fit', cal['fit']), ('cal_risk', cal['risk']), *sources.items())}
    write(OUT / 'source-provenance.json', provenance)
    write(OUT / 'xlsx-parsing.json', parse_review)
    write(OUT / 'composite-header-probe.json', composite_header_probe(OUT / 'workbooks'))
    if stage == 'freeze':
        print(json.dumps(fingerprints))
        return
    engine = Frozen()
    method = engine.policy['method']
    fit = engine.score(cal['fit'])
    risk = engine.score(cal['risk'])
    calibrator, policy = calibrate(fit, risk, method)
    policy['inputs'] = {k:v for k,v in fingerprints.items() if k.startswith('cal_')}
    policy['rank_policy_sha256'] = engine.policy['sha256']
    write(OUT / 'calibration-results.json', policy | {
        'fit_distribution': confidence_distribution(fit, confidence_scores(fit, calibrator, method), method),
        'risk_distribution': confidence_distribution(risk, confidence_scores(risk, calibrator, method), method),
    })
    threshold = policy['threshold']
    freeze({'rank_policy': engine.policy['sha256'], 'calibration_policy': policy,
            'test_inputs': {key: fingerprints[key] for key in sources}}, OUT / 'frozen-evaluation.json')
    old = historical()
    confirmation = old['frozen_100pct_confirmation']
    audit = leakage(engine, confirmation, sources)
    write(OUT / 'leakage-audit.json', audit)
    groups = {**{name: [legacy_judgement(d) for d in docs] for name, docs in old.items()}, **sources}
    groups['public_erp_demo'] = erp[:1]
    groups['public_erp_header_only'] = erp[1:]
    reports = {}
    failures = []
    confidence_rows = []
    stored = read(FOLLOWUP / 'confirmation/independent-review.json')
    for name, docs in groups.items():
        scored = engine.score(docs, ablations=name in (*sources, 'frozen_100pct_confirmation', 'phase6_holdout'))
        if name == 'frozen_100pct_confirmation':
            for prior, (_, ranks, rows) in zip(stored, scored, strict=True):
                for old_c, order, row in zip(prior['columns'], ranks[method], rows, strict=True):
                    if [c['field'] for c in old_c['candidates']] != order or +                       (old_c['state'] == 'HIGH_CONFIDENCE') != row['legacy_high']:
                        raise ValueError('The original frozen predictions did not reproduce')
        defaults = {(d['id'], i) for d, i, _, row, _ in row_view(scored, method) if row['legacy_high']}
        scores = confidence_scores(scored, calibrator, method)
        proposed = select_defaults(scored, scores, method, threshold)
        reports[name] = {
            'data_sha256': sha(docs), 'current': measured(scored, method, defaults),
            'recalibrated_experimental': measured(scored, method, proposed),
            'current_default_detail': assess_defaults(scored, defaults, method),
            'recalibrated_default_detail': assess_defaults(scored, proposed, method),
            'score_distribution': confidence_distribution(scored, scores, method),
            'variants': {m: measured(scored, m) for m in sorted({m for _, methods, _ in scored for m in methods})},
            'confidence_curve': {t: assess_defaults(scored, select_defaults(scored, scores, method, t), method)
                                 for t in THRESHOLDS},
            'by_document': {entry[0]['id']: measured([entry], method, defaults) for entry in scored}
                           if name in sources else None,
        }
        if name not in (*sources, 'frozen_100pct_confirmation'):
            continue
        for doc, i, col, row, rank in row_view(scored, method):
            k = doc['id'], i
            event = {'dataset': name, 'doc': k[0], 'col': i, 'header': col['header'],
                     'gold': col['expected'], 'judgement': col['judgement'], 'candidates': rank[:3],
                     'legacy_default': k in defaults, 'experimental_default': k in proposed,
                     'score': scores.get(k), 'native': row['native'], 'reason': row['exclusion'] or row['guard']}
            confidence_rows.append(event)
            problem = (col['judgement'] == DIRECT and rank[:1] != [col['expected']]) or +                      (col['judgement'] in (TRANSFORM, NON, UNKNOWN) and bool(rank))
            if problem:
                failures.append(event | {'source_values': col['values'][:6],
                                         'other_headers': [c['header'] for c in doc['columns'] if c is not col]})
    write(OUT / 'results.json', reports)
    write(OUT / 'confidence-by-column.json', confidence_rows)
    write(OUT / 'error-analysis.json', failures)
    print(json.dumps({'risk_passed': policy['risk_passed'], 'threshold': threshold,
                      'metrics': {key: reports[key]['current'] for key in (*sources, 'frozen_100pct_confirmation')}},
                     ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('freeze', 'evaluate'))
    with threadpool_limits(limits=2):
        run(parser.parse_args().stage)

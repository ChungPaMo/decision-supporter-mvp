"""Reproduce the prior HOLD errors, select on development, then evaluate offline on new forms."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

import numpy as np
from threadpoolctl import threadpool_limits

from app.ingest.mapping import ENTITY_FIELDS
from evaluate_mapping_embeddings import OnnxEncoder
from evaluate_mapping_hold_recall import (
    DATA, METHODS, OUT as PRIOR, P5, P6, ROOT, fit_calibrators, fit_models as fit_prior,
    high_labels, predictors, probabilities, rank_metrics, read_phase6, read_policy, select_rank, setup,
)
from evaluate_mapping_research import write
from mapping_hold_followup_data import independent_panel
from mapping_hold_followup_rank import evidence, fit_models, outside_role, role_fields, variants
from mapping_hold_recall_workflow import document_review
from mapping_phase6_rank import build_frames, ordered, propose
from mapping_phase6_risk import make_predictions
from mapping_research_data import sha
from mapping_research_features import CATALOG
from mapping_research_neural import embed_scores, embed_set


OUT = ROOT / 'hold-recall-followup'
CODE = ('evaluate_mapping_hold_followup.py', 'mapping_hold_followup_data.py', 'mapping_hold_followup_rank.py')


def read(path):
    return json.loads(path.read_bytes())


def partition(audit):
    return Counter(row['group'] for row in audit)


def cases(docs, frames, score, prior_dtos, ranking, evs, counterfactuals, revised):
    rows = []
    for doc, frame, scores, dto, ranks, ev, alts, shown in zip(
            docs, frames, score, prior_dtos, ranking, evs, counterfactuals, revised, strict=True):
        fields = frame.item.fields
        raw = scores['two_stage']
        initial = ordered(raw, np.ones_like(raw, dtype=bool))
        original = ordered(scores['raw_hgb'], np.ones_like(raw, dtype=bool))
        ready = ordered(raw, frame.ready)
        for i, (col, previous) in enumerate(zip(doc['columns'], dto['columns'], strict=True)):
            old = tuple(c['field'] for c in previous['candidates'])
            gold = col['expected']
            if gold is not None and old[:1] == (gold,) or gold is None and not old:
                continue
            group = ('A' if gold in old[:3] else 'B') if gold else 'C'
            j = fields.index(gold) if gold else None
            old_top = fields.index(old[0]) if old else None
            reason = (
                'NON_DIRECT_EXPOSED' if group == 'C' else
                'ORDERING_WITHIN_TOP3' if group == 'A' else
                'TYPE_OR_ROLE_MASK' if not frame.ready[i, j] else
                'DISPLAY_GATE' if j not in ranks[i] else 'BELOW_TOP3'
            )
            initial_pos = initial[i].index(j) + 1 if j is not None else None
            original_pos = original[i].index(j) + 1 if j is not None else None
            rows.append({
                'group': group, 'diagnosis': reason, 'entity': doc['entity'], 'document': doc['id'],
                'source_sha256': doc['csv_sha256'], 'source_column': i + 1, 'source_header': col['header'],
                'values': col['values'], 'title': doc['title'], 'context_headers': [
                    c['header'] for k, c in enumerate(doc['columns']) if k != i],
                'correct_field': gold, 'role': col['scenario'], 'prior_state': previous['state'],
                'prior_visible': list(old), 'prior_top_minus_gold': (
                    float(raw[i, old_top] - raw[i, j]) if old_top is not None and j is not None else None),
                'raw_hgb_gold_rank': original_pos, 'prior_raw_gold_rank': initial_pos,
                'raw_top5': [fields[k] for k in initial[i][:5]], 'raw_top10': [fields[k] for k in initial[i][:10]],
                'raw_all': [fields[k] for k in initial[i]], 'ready_without_display_gate': [fields[k] for k in ready[i]],
                'original_block': str(frame.item.hard[i, j]) if gold and not frame.ready[i, j] else None,
                'prior_display_gate': .06, 'non_direct_rule_match': outside_role(col['header']),
                'new_business_role': list(role_fields(doc['entity'], col['header'])),
                'role_mask_override': [why for row, k, why in ev.overrides if row == i and k == j],
                'pairs': {field: {'prior_two_stage': float(raw[i, k]), 'hgb': float(frame.raw[i, k]),
                                  'rapidfuzz': float(scores['rapidfuzz_pairs'][i, k]),
                                  'bm25': float(scores['bm25'][i, k]), 'role': float(ev.role[i, k]),
                                  'relationship': float(frame.item.relations[i, k]),
                                  'similar_examples': float(frame.alias[i, k]),
                                  'hard': frame.item.hard[i, k], 'prior_eligible': bool(frame.ready[i, k])}
                          for k, field in enumerate(fields)},
                'ablations': {key: [fields[k] for k in r[i][:3]] for key, r in alts.items()},
                'followup': shown['columns'][i],
            })
    return rows


def sample_results(docs, frames, prior_ranks, original_high, high, ref, ranked):
    result = Counter()
    for d, f, old, locks, eligible, phase6, new in zip(
            docs, frames, prior_ranks, original_high, high, ref, ranked, strict=True):
        for c, past, original, recommended, prev, row in zip(
                d['columns'], old, locks, eligible, phase6, new, strict=True):
            g = c['expected']
            order = tuple(f.item.fields[j] for j in row)
            result['wrong_top1_direct'] += bool(g and order and order[0] != g)
            result['prior_top1_correct'] += bool(g and past and g == f.item.fields[past[0]])
            result['prior_top1_preserved'] += bool(g and past and order and g == f.item.fields[past[0]] == order[0])
            result['prior_top3_correct'] += bool(g and g in [f.item.fields[j] for j in past[:3]])
            result['prior_top3_preserved'] += bool(g and g in [f.item.fields[j] for j in past[:3]] and g in order[:3])
            result['phase6_correct'] += bool(g and g == prev['prediction'])
            result['phase6_correct_preserved'] += bool(g and order and g == prev['prediction'] == order[0])
            result['phase6_hold'] += bool(g and not prev['prediction'])
            result['phase6_hold_top3_restored'] += bool(g and not prev['prediction'] and g in order[:3])
            result['original_high_correct'] += bool(original and original == g)
            result['original_high_wrong'] += bool(original and original != g)
            result['high_correct'] += bool(recommended and recommended == g)
            result['high_wrong'] += bool(recommended and recommended != g)
            result['original_high_preserved'] += bool(original and recommended == original)
            result['confirmed_mapping'] += 0
            result['registered_or_approved'] += 0
    return dict(result)


def to_review(doc, frame, ev, ranks, matrix, prior_prob, locks):
    dto = document_review(doc, frame, matrix, ranks, prior_prob, locks).model_dump(mode='json')
    for i, (column, line, exclusion) in enumerate(zip(dto['columns'], ranks, ev.excluded, strict=True)):
        if exclusion:
            column.update(state=exclusion, candidates=[], estimated_top1_correctness=None,
                          reason={'NO_MATCH': 'Evidence of a source role outside this target schema.',
                                  'TRANSFORM_REQUIRED': 'Source representation requires an explicit conversion.',
                                  'UNRESOLVED': 'Duplicate source header. Identify the source column before mapping.'}[exclusion])
        elif not locks[i]:
            # An inherited default estimate does not calibrate a reranked reviewer candidate.
            column['estimated_top1_correctness'] = None
            recovery = {reason for row, k, reason in ev.overrides if row == i and k in line[:3]}
            if 'MONEY_IS_NOT_QUANTITY' in recovery:
                column['reason'] = 'Confirm consumption per finished unit and source decimals. The original value is preserved.'
            elif 'LOCALE_NEEDS_CONFIRMATION' in recovery:
                column['reason'] = 'Confirm the source decimal notation before mapping. The original value is preserved.'
        column['candidate_displayed'] = bool(line)
        column['user_confirmed'] = False
    # No detected candidate is not proof that a source field is absent.
    dto['required_fields_without_candidate'] = [entry['field'] for entry in dto.pop('missing_required')]
    dto['missing_required'] = []
    return dto


def evaluate(docs, frames, scores, reference, models, embedding, logistic, iso, prior_policy):
    old_ranks = [select_rank(f, s['two_stage'], prior_policy['chosen']['gate'])
                 for f, s in zip(frames, scores, strict=True)]
    probs = [probabilities(s['two_stage'], row, logistic, iso, prior_policy['calibration'])
             for s, row in zip(scores, old_ranks, strict=True)]
    original_high = high_labels(docs, frames, old_ranks, probs, prior_policy['high_cutoff'])
    high, evs, boards, matrices, clocks = [], [], [], [], []
    for doc, f, s, e, old_h in zip(docs, frames, scores, embedding, original_high, strict=True):
        started = perf_counter()
        ev = evidence(doc, f)
        # Retain an incumbent only if it is native and typed evidence does not oppose it.
        locks = [j if j is not None and ev.eligible[i, j] and f.ready[i, j] and
                 (ev.role[i, j] or not ev.role[i].any()) else None
                 for i, name in enumerate(old_h) for j in [f.item.fields.index(name) if name else None]]
        ranked, score = variants(f, ev, s, e, models, locks)
        clocks.append((perf_counter() - started)*1000)
        high.append([f.item.fields[j] if j is not None else None for j in locks])
        evs.append(ev)
        boards.append(ranked)
        matrices.append(score)
    counts = {'prior': rank_metrics(docs, frames, old_ranks)}
    for name in boards[0]:
        counts[name] = rank_metrics(docs, frames, [m[name] for m in boards])
    return SimpleNamespace(old_ranks=old_ranks, probs=probs, original_high=original_high, high=high,
                           evs=evs, boards=boards, matrices=matrices, counts=counts, clocks=clocks,
                           reference=reference)


def write_panel(directory, prior, prior_sha, panel):
    existing = directory / 'independent-panel.json'
    if existing.exists() and read(existing) != panel:
        raise ValueError('Independent panel changed after freeze')
    if sha(prior) != prior_sha:
        raise ValueError('Prior evaluation data digest mismatch')
    write(existing, panel)


def run(final, round_name, freeze_only=False):
    directory = OUT if round_name == 'first' else OUT / round_name
    directory.mkdir(parents=True, exist_ok=True)
    splits = {key: read(PRIOR / f'new-{key}.json')['documents']
              for key in ('independent', 'train', 'development', 'calibration')}
    old, train, dev, cal = [splits[key] for key in ('independent', 'train', 'development', 'calibration')]
    earlier_paths = {'first': [], 'transfer': [OUT], 'confirmation': [OUT, OUT / 'transfer']}[round_name]
    earlier = [read(path / 'independent-panel.json')['documents'] for path in earlier_paths]
    panel = independent_panel(train + dev + cal + old + [d for batch in earlier for d in batch], round_name=round_name)
    old_policy = read_policy(PRIOR / 'review-policy.json')
    prior_sha = old_policy['data_manifest']['independent']['sha256']
    write_panel(directory, read(PRIOR / 'new-independent.json'), prior_sha, panel)
    if freeze_only:
        print(panel['sha256'])
        return
    code_shas = {key: sha256(Path(__file__).with_name(key).read_bytes()).hexdigest() for key in CODE}
    frozen = read_policy(P6 / 'frozen-policy.json')
    lexicon, generator, _, aliases, scorer, provenance = setup(SimpleNamespace(phase5=P5, output=P6, data=DATA))
    if provenance != frozen['provenance']:
        raise ValueError('Phase 6 provenance changed')
    p6_dev, _ = read_phase6(P6, 'development')
    mode, width, refine, paired = METHODS[frozen['winner']['strategy']]
    rule = frozen['winner']

    def make_frames(docs):
        return build_frames(docs, lexicon, generator, aliases)

    prior_fit = fit_prior(p6_dev + train, make_frames(p6_dev + train))

    def prepare(docs):
        frames = make_frames(docs)
        score = [predictors(f, prior_fit, scorer, frozen) for f in frames]
        refs = [make_predictions(propose(f, scorer, mode, width, refine, pairwise=paired),
                                 rule['threshold'], rule['margin']) for f in frames]
        return frames, score, refs

    cal_frames, cal_scores, _ = prepare(cal)
    cal_matrix = [s['two_stage'] for s in cal_scores]
    cal_ranks = [select_rank(f, s, old_policy['chosen']['gate'])
                 for f, s in zip(cal_frames, cal_matrix, strict=True)]
    logistic, iso = fit_calibrators(cal, cal_frames, cal_matrix, cal_ranks)
    train_frames = make_frames(train + dev)
    models = fit_models(train + dev, train_frames, [evidence(d, f) for d, f in zip(train+dev, train_frames, strict=True)])
    cache = OUT / 'e5-vectors'
    cache.mkdir(exist_ok=True)
    encoder = OnnxEncoder(ROOT / 'models' / 'e5', 'e5', 2)

    def compute(docs):
        started = perf_counter()
        frames, score, ref = prepare(docs)
        sources, bank, embedding_timing = embed_set(encoder, docs, 'header', cache, 32)
        embedding = [m[:, [list(CATALOG[d['entity']]).index(field) for field in f.item.fields]]
                     for d, f, m in zip(docs, frames, embed_scores(sources, bank, docs), strict=True)]
        results = evaluate(docs, frames, score, ref, models, embedding, logistic, iso, old_policy)
        timing = {'wall_ms': (perf_counter() - started)*1000, 'rerank_mean_ms': float(np.mean(results.clocks)),
                  'rerank_p95_ms': float(np.quantile(results.clocks, .95)), 'embedding': embedding_timing}
        return results, frames, score, timing

    retrospect, frames, scores, timing = compute(old)
    prior_dtos = read(PRIOR / 'independent-review-dto.json')
    replayed = [document_review(d, f, s['two_stage'], r, p, h).model_dump(mode='json')
                for d, f, s, r, p, h in zip(old, frames, scores, retrospect.old_ranks, retrospect.probs,
                                           retrospect.original_high, strict=True)]
    for old_row, stored in zip(replayed, prior_dtos, strict=True):
        for a, b in zip(old_row['columns'], stored['columns'], strict=True):
            if a['state'] != b['state'] or [x['field'] for x in a['candidates']] != [x['field'] for x in b['candidates']]:
                raise ValueError('Prior candidate replay failed')

    def output(docs, frames, result, method):
        chosen = [b[method] for b in result.boards]
        dto = [to_review(d, f, v, r, s[method], p, h) for d, f, v, r, s, p, h in zip(
            docs, frames, result.evs, chosen, result.matrices, result.probs, result.high, strict=True)]
        return chosen, dto, sample_results(docs, frames, result.old_ranks, result.original_high,
                                           result.high, result.reference, chosen)

    observed_development = [(old, retrospect, frames, timing)]
    for panel_docs in earlier:
        diagnostic, diagnostic_frames, _, diagnostic_time = compute(panel_docs)
        observed_development.append((panel_docs, diagnostic, diagnostic_frames, diagnostic_time))

    def selection_key(name):
        stats = [result.counts[name] for _, result, _, _ in observed_development]
        return (min(m['top3'] / m['direct'] for m in stats) >= .99,
                sum(m['top1'] for m in stats), sum(m['top3'] for m in stats),
                -sum(m['negative_shown'] for m in stats), name in ('typed_no_e5', 'typed_role_first'))

    chosen = max(retrospect.boards[0], key=selection_key)
    _, old_reviews, retention = output(old, frames, retrospect, chosen)
    audit = cases(old, frames, scores, prior_dtos, retrospect.old_ranks, retrospect.evs, retrospect.boards, old_reviews)
    if partition(audit) != {'A': 29, 'B': 30, 'C': 52}:
        raise ValueError(f'Prior errors did not reconcile: {partition(audit)}')
    write(directory / 'column-error-audit.json', audit)
    write(directory / 'development-review.json', old_reviews)
    policy = {'method': chosen, 'code': code_shas, 'prior_policy_sha256': old_policy['sha256'], 'development_sha256': prior_sha,
              'independent_sha256': panel['sha256'], 'embedding_revision': encoder.revision,
              'criterion': 'All development panels Top-3 >= .99, then maximize Top-1, Top-3 and minimize negative exposure. '
                           'Prefer no embedding dependency on ties.',
              'high_policy': 'Retain eligible incumbent at its frozen threshold without opposing role evidence. '
                             'Recovered pairs require review.',
              'prior_independent_diagnostic_sha256': [sha(batch) for batch in earlier]}
    policy['sha256'] = sha(policy)
    policy_path = directory / 'frozen-policy.json'
    if final:
        if read_policy(policy_path) != policy:
            raise ValueError('Reproduce and freeze the development policy before independent evaluation')
    else:
        if (directory / 'independent-results.json').exists() and read_policy(policy_path) != policy:
            raise ValueError('Independent results exist for another policy. Freeze a fresh independent panel.')
        write(policy_path, policy)
    write(directory / 'development-results.json', {
        'policy_sha256': policy['sha256'], 'chosen': chosen, 'methods': retrospect.counts, 'retention': retention,
        'time': timing, 'audit_groups': dict(partition(audit)), 'diagnoses': dict(Counter(
            f"{row['group']}/{row['diagnosis']}" for row in audit)),
    })
    if earlier and not final:
        diagnostics = []
        for panel_docs, diagnostic, diagnostic_frames, diagnostic_time in observed_development[1:]:
            _, _, diagnostic_retention = output(panel_docs, diagnostic_frames, diagnostic, chosen)
            diagnostics.append({'data_sha256': sha(panel_docs), 'policy_sha256': policy['sha256'],
                                'methods': diagnostic.counts, 'retention': diagnostic_retention, 'time': diagnostic_time})
        write(directory / 'prior-independent-now-diagnostic.json', diagnostics)
    if final:
        fresh = panel['documents']
        result, f, _, fresh_timing = compute(fresh)
        fixed, review, retained = output(fresh, f, result, policy['method'])
        failures = []
        for d, ff, rr, dd in zip(fresh, f, fixed, review, strict=True):
            for i, (c, r, response) in enumerate(zip(d['columns'], rr, dd['columns'], strict=True)):
                fields = [ff.item.fields[j] for j in r[:3]]
                if (c['expected'] and fields[:1] != [c['expected']]) or (not c['expected'] and fields):
                    failures.append({'document': d['id'], 'sha256': d['csv_sha256'], 'col': i+1, **c,
                                     'candidate_fields': fields, 'hard': dict(zip(ff.item.fields, ff.item.hard[i].tolist())),
                                     'state': response['state']})
        write(directory / 'independent-failures.json', failures)
        write(directory / 'independent-review.json', review)
        write(directory / 'independent-results.json', {
            'policy_sha256': policy['sha256'], 'data_sha256': panel['sha256'],
            'chosen': chosen, 'methods': result.counts, 'retention': retained, 'time': fresh_timing,
            'states': dict(Counter(c['state'] for dto in review for c in dto['columns'])),
        })
    print(json.dumps({'policy': chosen, 'development': retrospect.counts[chosen], 'retention': retention,
                      'independent': result.counts[chosen] if final else None,
                      'independent_retention': retained if final else None}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('freeze-panel', 'development', 'independent'))
    parser.add_argument('--round', choices=('first', 'transfer', 'confirmation'), default='confirmation')
    args = parser.parse_args()
    with threadpool_limits(limits=2):
        run(args.stage == 'independent', args.round, args.stage == 'freeze-panel')

"""Audit frozen Phase 9 failures and compare the collected direct model claims offline."""

from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
import sys

from evaluate_mapping_common_policy import offline
from evaluate_mapping_independent_validation import PHASE, SPLITS, check_picks, digest, read, require, runtime, store, verify
from mapping_common_v2 import POLICY, allowed, decide, lead, relation_recovery, view_support
from run_mapping_phase9_diagnostic import OUTPUT, PREVIOUS, check_original, event_rows
from score_mapping_independent_validation import measures, score_doc, timed


VIEWS = ('preview', 'mini', 'pro')


def direct(artifact, rows):
    if artifact is None or artifact['fatal'] or artifact['issues']:
        return [None]*len(rows), {}
    return [artifact['values'][str(i)] for i in range(len(rows))], {int(i): v for i, v in artifact['raw'].items()}


def guarded(rows, values):
    options = [field if allowed(row, field) else None for row, field in zip(rows, values, strict=True)]
    counts = Counter(field for field in options if field)
    return [field if counts[field] == 1 else None for field in options]


def top_rank(row, scores, field):
    ordered = [name for name in sorted(scores, key=lambda c: (scores[c], c), reverse=True) if allowed(row, name)]
    return ordered.index(field)+1 if field in ordered else None


def selective_support(local, views, i, target):
    families, counts, _ = view_support(views, i)
    n, v = local['neural'][i], local['scores'][i]
    models = families.get(target, ())
    strong = n.get(target, 0.) >= POLICY['review'] or v.get(target, 0.) >= POLICY['verifier']
    return ((len(models) >= 2 and (strong or counts[target] >= 3)) or
            ('pro' in models and lead(n) == target and n[target] >= POLICY['review'] and
             (v.get(target, 0.) >= POLICY['verifier'] or counts[target] >= 2)))


def audit_failure(failure, local, views, all_views, raw, safe, cross):
    i, target = failure['column'] - 1, failure['expected']
    row = local['rows'][i]
    old = failure['chosen']
    rank = top_rank(row, local['neural'][i], target)
    judge_rank = top_rank(row, local['scores'][i], target)
    active = i in local['targets']
    near = target in local['local_top3'][i]
    registered = row['guard'][target]
    chosen_models = [name for name, view in views if view.get(i) == target]
    correct_models = [name for name, values in raw.items() if values[i] == target]
    safe_models = [name for name, values in safe.items() if values[i] == target]
    present = any(value not in ('', None) for value in row['sample'])
    used = bool(views)
    if not present or not row['header'].strip():
        primary = 'missing_observed_values_or_header'
    elif registered:
        primary = 'registration_guard'
    elif (correct_models or chosen_models) and not active:
        primary = 'not_routed'
    elif chosen_models:
        primary = 'assignment_or_existing_pick' if selective_support(local, views, i, target) else 'solar_agreement'
    elif correct_models:
        primary = 'solar_stage_not_consulted_or_contract'
    elif used and active:
        primary = 'consulted_solar_semantic_miss'
    elif rank in (2, 3) or judge_rank in (2, 3):
        primary = 'low_local_rank'
    elif rank == 1 or judge_rank == 1:
        primary = 'local_acceptance_or_assignment'
    else:
        primary = 'no_candidate_in_measured_evidence'
    n, v = local['neural'][i], local['scores'][i]
    return failure | {'primary': primary, 'active': active, 'document_routed': bool(local['targets']),
                      'observed_value_count': sum(value not in ('', None) for value in row['sample']),
                      'true_role_guard': registered, 'chosen_role_guard': row['guard'].get(old),
                      'local_top3': near, 'neural_rank': rank, 'verifier_rank': judge_rank,
                      'neural_top': lead(n), 'verifier_top': lead(v), 'neural_gold_score': n.get(target),
                      'verifier_gold_score': v.get(target), 'neural_chosen_score': n.get(old),
                      'verifier_chosen_score': v.get(old), 'exact_anchor': local['exact'][i],
                      'local_pick': local['local'][i], 'initial_correct_provider_roles': chosen_models,
                      'full_raw_correct_models': correct_models, 'full_guarded_correct_models': safe_models,
                      'full_claims': {name: claim.get(i) for name, claim in all_views},
                      'initial_claims': [(name, claim.get(i)) for name, claim in views], 'cross': cross[i]}


def oracle(labels, rows, candidate_sets, *, check_guard):
    # Labels are used here only to calculate a diagnostic upper bound.
    return [expected if expected and expected in options and (not check_guard or allowed(row, expected)) else None
            for row, label, options in zip(rows, labels, candidate_sets, strict=True)
            for expected in [label['expected']]]


def ledger_summary():
    previous = event_rows(PREVIOUS / 'solar/billing.jsonl')
    fresh = event_rows(OUTPUT / 'billing.jsonl')
    items = defaultdict(Counter)
    for source, events in (('cache', previous), ('live', fresh)):
        for e in events:
            row = items[e['model'], source]
            row[e['state']] += 1
            row['booked_usd'] += Decimal(e.get('cost_delta_usd', '0'))
            if e.get('usage_verified'):
                row['published_usd'] += Decimal(e['published_rate_estimate_usd'])
                row['measured_usd'] += Decimal(e['calculated_usd'])
                for key in ('input_tokens', 'cached_tokens', 'output_tokens'):
                    row[key] += e[key]
    return {f'{name}/{source}': {k: str(v) if isinstance(v, Decimal) else v for k,v in row.items()}
            for (name, source), row in items.items()}


def analysis(plan):
    notes = read(OUTPUT / 'summary.json')
    require(not (OUTPUT / 'analysis.json').exists(), 'diagnostic already scored')
    artifacts = sorted(OUTPUT.glob('*-claims.json'))
    models = plan['protocol']['request_stage_order']
    require(len(artifacts) <= 300 and (notes['stop'] or len(artifacts) == 300), 'incomplete diagnostic collection')
    prev = read(PREVIOUS / 'scores.json')
    per_group = defaultdict(list)
    audits = []
    input_profile = defaultdict(Counter)
    from evaluate_mapping_single_optimization import repeated_bom_key
    from mapping_research_features import CATALOG
    from mapping_solar_study_budget import read_response
    from evaluate_mapping_independent_validation import sha

    index = 0
    for split in SPLITS:
        labels_by_id = {d['id']: d for d in read(PHASE / f'{split}.json')['documents']}
        for subject in plan['scope'][f'{split}_order']:
            doc = labels_by_id[subject['id']]
            labels = doc['columns']
            local = read(PREVIOUS / 'local' / f'{index:03}.json')
            selected = read(PREVIOUS / 'solar' / f'{index:03}.json')
            rows = local['rows']
            require(local['source_sha256'] == selected['source_sha256'] == doc['csv_sha256'] and
                    prev['docs'][index]['id'] == doc['id'] and [r['header'] for r in rows] == [r['header'] for r in labels],
                    'label order or source mismatch')
            raw, safe, all_views = {}, {}, []
            latency = {}
            claim_summary = {}
            for short, name in zip(VIEWS, models, strict=True):
                path = OUTPUT / f'{index:03}-{name}-claims.json'
                item = read(path) if path.exists() else None
                if item:
                    require(item['request']['source_sha256'] == doc['csv_sha256'] and item['request']['model'] == name,
                            'diagnostic provenance mismatch')
                    key = item['request']['request_sha256']
                    cache = PREVIOUS / 'solar' if item['mode'] == 'exact_cache' else OUTPUT
                    body = read_response(cache / f'{key}.json', key)
                    require(item['body_sha256'] == sha(body) and body.get('model') == name, 'diagnostic response mismatch')
                    latency[f'{short}_{item["mode"]}'] = item['ms']
                raw[short], view = direct(item, rows)
                safe[short] = guarded(rows, raw[short])
                if view:
                    all_views.append((short, view))
                claim_summary[short] = None if item is None else {'fatal': item['fatal'], 'issues': item['issues'],
                                                                'mode': item['mode']}
            active = [i for i, anchor in enumerate(local['exact']) if anchor is None]
            cross, _ = decide(rows, local['local'], local['exact'], local['neural'], local['scores'], all_views, active)
            cross = relation_recovery(rows, cross, local['neural'], local['scores'],
                                      [[claims.get(i) for i in range(len(rows))] for _, claims in all_views])
            check_picks(cross, rows, local['exact'])
            actual_views = [(name, {int(i): field for i, field in claim.items()}) for name, claim in selected['views']]
            observed = [(i, row, label) for i, (row, label) in enumerate(zip(rows, labels, strict=True))]
            profile = input_profile[subject['entity']]
            profile['documents'] += 1
            profile['rows_seen_locally'] += max(len(r['sample']) for r in rows)
            profile['direct_fields'] += sum(l['state'] == 'DIRECT_MAPPING_READY' for l in labels)
            profile['direct_fields_outside_prompt_catalog'] += sum(l['state'] == 'DIRECT_MAPPING_READY' and
                    l['expected'] not in CATALOG[subject['entity']] for l in labels)
            if subject['entity'] == 'bom':
                for i, row, label in observed:
                    if label['expected'] in ('bom_id', 'component_id', 'product_id'):
                        role = label['expected']
                        profile[f'{role}_unique_values'] += len(set(row['sample'])) == len(row['sample'])
                        profile[f'{role}_synthetic_code_shape'] += all(str(x).startswith('SYN-') for x in row['sample'])
                        if role == 'bom_id':
                            profile['document_key_repeated_structure'] += repeated_bom_key(row, role, rows)
            several = [set(local['local_top3'][i]) | {local['local'][i], selected['predictions'][i]} |
                       {claim.get(i) for _, claim in actual_views} for i in range(len(rows))]
            solar_only = [{raw[name][i] for name in VIEWS} for i in range(len(rows))]
            everything = [left | right for left, right in zip(several, solar_only, strict=True)]
            picks = {'baseline': local['baseline'], 'local': local['local'], 'selective': selected['predictions'],
                     'candidate_crosscheck': cross,
                     'oracle_local_top3': oracle(labels, rows, local['local_top3'], check_guard=True),
                     'oracle_selective_union': oracle(labels, rows, several, check_guard=True),
                     'oracle_solar_union': oracle(labels, rows, solar_only, check_guard=True),
                     'oracle_full_union': oracle(labels, rows, everything, check_guard=True),
                     'oracle_full_semantics_without_guard': oracle(labels, rows, everything, check_guard=False)}
            picks |= {f'{name}_{mode}': values for mode, offers in (('raw', raw), ('guarded', safe)) for name, values in offers.items()}
            counts = {name: score_doc(labels, values, [(v,) for v in values])[0] for name, values in picks.items()}
            book = {'counts': counts, 'ms': latency, 'claims': claim_summary, 'id': doc['id'], 'source_sha': doc['csv_sha256']}
            for key in ('all', split, subject['entity'], f'{split}-{subject["entity"]}'):
                per_group[key].append(book)
            audits.extend(audit_failure(f, local, actual_views, all_views, raw, safe, cross) |
                          {'split': split, 'entity': subject['entity'], 'doc': doc['id'], 'header': rows[f['column']-1]['header']}
                          for f in prev['docs'][index]['issues']['hybrid'])
            index += 1
            print(f'AUDIT {index}/100 run comparisons offline', flush=True)
    require(Counter(a['outcome'] for a in audits) == {'over_hold': 466, 'wrong_direct': 14}, 'frozen error count mismatch')
    groups = {}
    for key, docs in per_group.items():
        aggregate = {name: sum((doc['counts'][name] for doc in docs), Counter()) for name in docs[0]['counts']}
        latency = defaultdict(list)
        for doc in docs:
            for name, ms in doc['ms'].items():
                latency[name].append(ms)
        groups[key] = {'documents': len(docs), 'metrics': {name: dict(c) | measures(c) for name,c in aggregate.items()},
                       'latency': {name: timed(vals) | {'n': len(vals)} for name, vals in latency.items() if len(vals) >= 2},
                       'response_status': {name: dict(Counter('missing' if (r := doc['claims'][name]) is None else
                            'error' if r['fatal'] or r['issues'] else r['mode'] for doc in docs)) for name in VIEWS}}
    require(all(tuple(groups['all']['metrics'][name].get(column, 0) for column in ('correct', 'wrong', 'over_hold'))
                == expected for name, expected in (('baseline', (210, 0, 830)), ('local', (488, 14, 538)),
                                                   ('selective', (560, 14, 466)))), 'frozen comparisons changed')
    store(OUTPUT / 'analysis.json', {'original_scores_sha256': digest(PREVIOUS / 'scores.json'), 'collected': len(artifacts),
          'collection_stop': notes['stop'], 'groups': groups, 'input_profile': input_profile, 'billing': ledger_summary(),
          'all_original_failures': audits, 'per_document': per_group['all']})


def main():
    sys.addaudithook(offline)
    archive = Path(sys.argv[1]).resolve(strict=True)
    plan, _, _ = verify(archive)
    check_original()
    runtime(archive)
    analysis(plan)
    check_original()


if __name__ == '__main__':
    main()

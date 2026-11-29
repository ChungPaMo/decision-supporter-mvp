"""Seal one independent mapping run, then score against the untouched Phase 9 labels."""

import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
import random
import sys

from evaluate_mapping_common_policy import offline, perf
from evaluate_mapping_independent_validation import (ARMS, PHASE, PREREG, REG, SPLITS, check_picks, digest,
                                                      read, require, store, verify)


def seal(output, blocked):
    local = sorted((output / 'local').glob('*.json'))
    require(len(local) == 100, 'cannot seal without 100 local results')
    solar = output / 'solar'
    if solar.is_dir():
        require(len(list(solar.glob('[0-9][0-9][0-9].json'))) == 100 and (solar / 'summary.json').is_file(),
                'cannot seal an in-progress paid arm')
    else:
        require(bool(blocked), 'missing reason for blocked arm')
    files = {p.relative_to(output).as_posix(): digest(p) for p in output.rglob('*') if p.is_file()}
    require('seal.json' not in files and 'scores.json' not in files, 'run already sealed or scored')
    store(output / 'seal.json', {'preregistration_sha256': PREREG, 'files': files, 'blocked_paid': blocked,
                                'scorer_sha256': digest(Path(__file__))})
    print(f'SEALED {len(files)} evidence files before scoring', flush=True)


def score_doc(labels, pred, top3):
    count = Counter()
    issues = []
    picked = [field for field in pred if field is not None]
    count['duplicate_assignments'] = len(picked) - len(set(picked))
    for pos, (label, field, candidates) in enumerate(zip(labels, pred, top3, strict=True)):
        state, expected = label['state'], label['expected']
        require(state in {'DIRECT_MAPPING_READY', 'HOLD', 'TRANSFORM_REQUIRED'}, 'unknown preregistered state')
        if state == 'DIRECT_MAPPING_READY':
            count['direct'] += 1
            count['top3_correct'] += expected in candidates
            if field == expected:
                count['correct'] += 1
                continue
            outcome = 'over_hold' if field is None else 'wrong_direct'
        elif state == 'HOLD':
            count['normal_hold'] += 1
            outcome = 'normal_hold_protected' if field is None else 'normal_hold_direct'
        else:
            count['transform'] += 1
            outcome = 'transform_protected' if field is None else 'transform_direct'
        count[outcome] += 1
        if outcome not in {'normal_hold_protected', 'transform_protected'}:
            issues.append({'column': pos + 1, 'outcome': outcome, 'expected': expected, 'chosen': field})
    count['wrong'] = count['wrong_direct'] + count['normal_hold_direct'] + count['transform_direct']
    count['recommended'] = count['wrong'] + count['correct']
    return count, issues


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def measures(count):
    return {'precision': ratio(count['correct'], count['recommended']),
            'recall': ratio(count['correct'], count['direct']), 'over_hold_rate': ratio(count['over_hold'], count['direct']),
            'hold_protection': ratio(count['normal_hold_protected'], count['normal_hold']),
            'top3_rate': ratio(count['top3_correct'], count['direct'])}


def paired(documents, arm, reference='baseline'):
    clusters = defaultdict(list)
    for doc in documents:
        clusters[doc['family']].append(doc)
    groups = [[sum((Counter(doc['counts'][name]) for doc in clusters[key]), Counter()) for name in (arm, reference)]
              for key in sorted(clusters)]
    rng = random.Random(20261128)
    differences = defaultdict(list)
    for _ in range(10_000):
        sample = rng.choices(groups, k=len(groups))
        a, b = (measures(sum((group[i] for group in sample), Counter())) for i in range(2))
        for key in ('precision', 'recall', 'over_hold_rate'):
            if a[key] is not None and b[key] is not None:
                differences[key].append(a[key] - b[key])
    return {key: {'lo': ordered[int(.025 * (len(ordered)-1))], 'hi': ordered[int(.975 * (len(ordered)-1))],
                  'samples': len(ordered)} for key, vals in differences.items() if (ordered := sorted(vals))}


def aggregate(docs, names):
    return {name: dict(count := sum((Counter(doc['counts'][name]) for doc in docs), Counter())) | measures(count)
            for name in names}


def timed(values):
    return perf([value / 1000 for value in values])


def billing(output):
    path = output / 'solar' / 'billing.jsonl'
    if not path.is_file():
        return None
    import json

    events = [json.loads(line) for line in path.read_bytes().splitlines()]
    models = defaultdict(Counter)
    for event in events:
        item = models[event['model']]
        item['ledger_usd'] += Decimal(event.get('cost_delta_usd', 0))
        item[event['state']] += 1
        if event.get('usage_verified'):
            item['verified'] += 1
            item['published_usd'] += Decimal(event['published_rate_estimate_usd'])
            item['measured_at_conservative_rate_usd'] += Decimal(event['calculated_usd'])
            for field in ('input_tokens', 'cached_tokens', 'output_tokens'):
                item[field] += event[field]
    amounts = {name: {key: str(value) if isinstance(value, Decimal) else value for key, value in item.items()}
               for name, item in models.items()}
    totals = sum(models.values(), Counter())
    return {'models': amounts, 'actual_verified_published_usd_estimate': str(totals['published_usd']),
            'ledger_usd': str(totals['ledger_usd']),
            'unreconciled_usd': str(totals['ledger_usd']-totals['measured_at_conservative_rate_usd']),
            'total_reserved_calls': totals['RESERVED'], 'verified_calls': totals['verified'], 'failed_calls': totals['FAILED']}


def score(plan, output):
    proof = read(output / 'seal.json')
    require(proof['preregistration_sha256'] == PREREG and proof['scorer_sha256'] == digest(Path(__file__)), 'seal mismatch')
    require(all(digest(output / name) == value for name, value in proof['files'].items()), 'sealed output changed')
    require(not (output / 'scores.json').exists(), 'already scored')
    solar = output / 'solar'
    names = ('baseline_raw', *ARMS) if solar.is_dir() else ('baseline_raw', 'baseline', 'local')
    count, docs = 0, []
    for split in SPLITS:
        gold = {doc['id']: doc for doc in read(PHASE / f'{split}.json')['documents']}
        for subject in plan['scope'][f'{split}_order']:
            doc = gold[subject['id']]
            result = read(output / 'local' / f'{count:03}.json')
            require(doc['csv_sha256'] == subject['csv_sha256'] == result['source_sha256'], 'label/source mismatch')
            labels = doc['columns']
            require([col['header'] for col in labels] == [row['header'] for row in result['rows']], 'label order mismatch')
            comparisons = [(name, result[name], result['baseline_top3' if name.startswith('baseline') else 'local_top3'])
                           for name in names if name != 'hybrid']
            stats, details = {}, {}
            row = {'id': subject['id'], 'split': split, 'entity': subject['entity'], 'family': subject['family'],
                   'routed': bool(result['targets']), 'http': 0, 'timing_ms': {k: result[k] for k in ('observed_ms', 'baseline_ms', 'local_ms')}}
            if solar.is_dir():
                hybrid = read(solar / f'{count:03}.json')
                require(hybrid['source_sha256'] == result['source_sha256'], 'hybrid source mismatch')
                check_picks(hybrid['predictions'], result['rows'], result['exact'])
                top3 = [list(dict.fromkeys(([field] if field else []) + local))[:3]
                        for field, local in zip(hybrid['predictions'], result['local_top3'], strict=True)]
                comparisons.append(('hybrid', hybrid['predictions'], top3))
                row.update(http=hybrid['sent'], hybrid_state=hybrid['state'])
                row['timing_ms']['hybrid_ms'] = result['local_ms'] + hybrid['solar_ms']
            for name, values, top3 in comparisons:
                stats[name], details[name] = score_doc(labels, values, top3)
            docs.append(row | {'counts': stats, 'issues': details})
            count += 1
            print(f'SCORE {count}/100', flush=True)
    groups = {name: [doc for doc in docs if doc['split'] == name] for name in SPLITS} | {'all': docs}
    groups |= {f'{split}-{entity}': [doc for doc in group if doc['entity'] == entity]
               for split, group in list(groups.items()) for entity in ('bom', 'inventory')}
    scores = {group: {'documents': len(data), 'metrics': aggregate(data, names),
                      'free_path_documents': sum(not doc['routed'] for doc in data),
                      'free_exact_documents': sum(not doc['routed'] and not (doc['counts']['local']['wrong'] or
                                                  doc['counts']['local']['over_hold']) for doc in data),
                      'http_documents': sum(bool(doc['http']) for doc in data),
                      'http_distribution': dict(Counter(doc['http'] for doc in data)),
                      'latency': {k: timed([doc['timing_ms'][k] for doc in data]) for k in data[0]['timing_ms']}}
              for group, data in groups.items()}
    comparisons = {name + '_vs_baseline': paired(groups['holdout'], name) for name in names if name in {'local', 'hybrid'}}
    if 'hybrid' in names:
        comparisons['hybrid_vs_local'] = paired(groups['holdout'], 'hybrid', 'local')
    store(output / 'scores.json', {'groups': scores, 'holdout_paired_95pct': comparisons, 'billing': billing(output),
                                  'runtime': read(output / 'local-runtime.json'), 'docs': docs})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('seal', 'score'))
    parser.add_argument('archive', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--blocked-paid')
    args = parser.parse_args()
    archive, output = args.archive.resolve(strict=True), args.output.resolve(strict=True)
    require(output.parent == REG, 'invalid output directory')
    sys.addaudithook(offline)
    plan, _, _ = verify(archive)
    if args.action == 'seal':
        seal(output, args.blocked_paid)
    else:
        score(plan, output)


if __name__ == '__main__':
    main()

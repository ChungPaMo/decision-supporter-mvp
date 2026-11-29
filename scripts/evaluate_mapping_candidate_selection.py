"""Calibrate research gates on archived development folds and replay cached panels offline."""

import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
import sys
from time import perf_counter, process_time

from evaluate_mapping_common_policy import observed_workbook, offline
from evaluate_mapping_independent_validation import (ENDPOINT, FREEZE, PHASE, REG, ROOT, SPLITS, digest, read,
                                                      require, runtime, sha, store, verify)
from run_mapping_phase9_diagnostic import OUTPUT as DIAG, PREVIOUS, check_original
from score_mapping_independent_validation import measures, score_doc, timed


OUTPUT = REG / 'candidate-selection-20261129'
DIAG_SHA = '9ef0a39117a11c49485fb63acaacb80a4787c2a9462ba392cb0ebed4f19cf5d7'
DIAG_LEDGER = 'f875e594d991b30ec0f09e69445938a7d0ea89119195351fd5da3d184461055d'
FLOORS = (.72, .84, .96, 2.)
MODES = ('free', 'preview', 'pro', 'preview-selective-pro', 'pairwise-all', 'candidate-all')


def local_policy(scoped):
    from mapping_candidate_selection import assign, observations
    from mapping_classifier_corpus import DIRECT, TRANSFORM
    from mapping_fixed_h_oof import ART, development_rows

    oof_file = ART / 'oof-predictions.json'
    cohort = read(oof_file)
    rows = development_rows()
    require(cohort['ids'] == [r['id'] for r in rows], 'archived OOF row identity changed')
    cohorts = defaultdict(list)
    for i,row in enumerate(rows):
        cohorts[row['id'].rsplit(':', 1)[0]].append(i)
    families = [set(fold['held_families']) for fold in cohort['folds']]
    require(len(set.union(*families)) == sum(map(len, families)) == 99, 'archived fold families overlap')
    n, v = cohort['scores']['context'], cohort['scores']['rank']
    for column in (n, v):
        require(isinstance(column, list) and len(column) == len(rows), 'OOF column count mismatch')
    counts = [{f: Counter() for f in FLOORS} for _ in families]
    for indexes in cohorts.values():
        table = [rows[i] for i in indexes]
        fold, = {k for k, held in enumerate(families) if all(r['oof_group'] in held for r in table)}
        o = observations(table, [None]*len(table), [None]*len(table), [n[i] for i in indexes], [v[i] for i in indexes], scoped=scoped)
        labels = [{'state': 'DIRECT_MAPPING_READY' if r['state'] == DIRECT else 'TRANSFORM_REQUIRED'
                   if r['state'] == TRANSFORM else 'HOLD', 'expected': r['gold'] if r['state'] == DIRECT else None}
                  for r in table]
        for floor in FLOORS:
            picks, _, _ = assign(o, [], mode='listwise', local_floor=floor, provider_floor=.42)
            counts[fold][floor].update(score_doc(labels, picks, [()] * len(picks))[0])

    def select(parts):
        values = {floor: sum((part[floor] for part in parts), Counter()) for floor in FLOORS}
        meets = [floor for floor, val in values.items() if val['recommended'] and measures(val)['precision'] >= .98
                 and not (val['normal_hold_direct'] or val['transform_direct'])]
        options = meets or [floor for floor, val in values.items() if val['recommended']]
        if meets:
            return max(meets, key=lambda floor: (values[floor]['correct'], measures(values[floor])['precision']))
        return max(options, key=lambda floor: (measures(values[floor])['precision'], values[floor]['correct'], floor))

    held = []
    for i, fold in enumerate(counts):
        chosen = select([part for j, part in enumerate(counts) if i != j])
        val = fold[chosen]
        held.append({'families': len(families[i]), 'columns': cohort['folds'][i]['held_columns'], 'floor': chosen,
                     'metrics': dict(val) | measures(val)})
    floor = select(counts)
    print(f'CALIBRATION {len(rows)}/{len(rows)} development columns, {len(families)} folds; local_floor={floor}; API=0', flush=True)
    return {'local_floor': floor, 'provider_floor': .42, 'scoped': scoped, 'folds': held, 'oof_sha256': digest(oof_file),
            'aggregate': {str(f): dict(v := sum((c[f] for c in counts), Counter())) | measures(v) for f in FLOORS},
            'policy_source_sha256': digest(ROOT / 'scripts/mapping_candidate_selection.py')}


def score(rows, labels, previous, reference, policy):
    from mapping_candidate_selection import assign, observations, review

    observed = observations(rows, previous['exact'], previous['local'], previous['neural'], previous['scores'], scoped=policy['scoped'])
    providers = previous['providers']
    preview = providers.get('preview', {}).get('claims', {})
    pro = providers.get('pro', {}).get('claims', {})
    out = {}

    def run(views, mode='listwise'):
        return assign(observed, views, mode=mode, local_floor=policy['local_floor'], provider_floor=policy['provider_floor'])

    def record(name, result, wanted, routed=0):
        picks, states, offers = result
        counts, errors = score_doc(labels, picks, [tuple(c) for c in offers])
        preserves = sum(p == l['expected'] and p is not None and before == p
                        for p, before, l in zip(picks, reference, labels, strict=True))
        out[name] = {'metrics': counts, 'issues': errors, 'states': states, 'predictions': picks, 'offers': offers,
                     'cost_usd': str(sum(Decimal(providers[m]['usd']) for m in wanted if m in providers)),
                     'attempted': wanted, 'used': [m for m in wanted if m in providers], 'routed_columns': routed,
                     'retained_reference_correct': preserves}

    free = run([])
    active = review(observed, free[0], free[2])
    record('free', free, [])
    record('preview', run([preview]), ['preview'])
    record('pro', run([pro]), ['pro'])
    preview_only = run([preview]) if active else free
    disputed = review(observed, preview_only[0], preview_only[2], preview) if active else []
    wanted = (['preview'] if active else []) + (['pro'] if disputed else [])
    record('preview-selective-pro', run([preview, pro]) if disputed else preview_only, wanted, len(active))
    record('pairwise-all', run([preview, pro], 'pairwise'), ['preview', 'pro'])
    record('candidate-all', run([preview, pro]), ['preview', 'pro'])
    return out


def load_models(checkpoint, verifier):
    import joblib
    import torch
    from mapping_single_robust import SketchMatcher

    torch.set_num_threads(2)
    model = SketchMatcher(True)
    model.load_state_dict(torch.load(checkpoint, map_location='cpu', weights_only=True))
    return model.eval(), joblib.load(verifier)


def xlsx_record(doc, directory, model, verifier, panel, replay_probe):
    import torch
    from contracts.mapping_review import decode_mapping
    from mapping_common_v2 import allowed, enforce_observed_roles, local_options, relation_recovery, review_targets, structural_anchors
    from mapping_literature_evidence import direct_decisions, neural_maps
    from mapping_research_remote import PRICE_DATE
    from mapping_single_robust import build, infer_single
    from mapping_solar_study_budget import OUT, PREVIEW, PRO, PUBLISHED_RATES, SHARED_CACHE, read_response, request_sha, usage_cost
    from run_mapping_single_document import build_job
    from train_mapping_single_verifier import maps, matrix
    from evaluate_mapping_common_v2 import CheckedCache, service

    rows, anchors = observed_workbook(doc, directory)
    rows = enforce_observed_roles(rows)
    anchors = [f if allowed(row, f) else None for row,f in zip(rows, anchors, strict=True)]
    with torch.inference_mode():
        neural = neural_maps(rows, infer_single(model, build(rows, targets=False)))
    keys, _, x = matrix(rows)
    scores = maps(keys, verifier.predict_proba(x)[:,1], len(rows))
    anchors = structural_anchors(rows, anchors, neural, scores)
    current = relation_recovery(rows, direct_decisions(rows, local_options(rows, neural, scores), 0., anchors), neural, scores)
    names = ('preview', 'pro')
    source = rows[0]['id'].rsplit(':', 1)[0]
    providers = {}
    for nickname, model_id in zip(names, (PREVIEW, PRO), strict=True):
        _, _, body, fields, vocabulary = build_job(rows, list(range(len(rows))), source, model_id)
        digest_ = request_sha(ENDPOINT, body)
        old = sha({'endpoint': ENDPOINT, 'payload': body, 'priced_at': PRICE_DATE})
        path, key = (OUT / f'{digest_}.json', digest_) if (OUT / f'{digest_}.json').is_file() else (SHARED_CACHE / f'{old}.json', old)
        if not path.is_file():
            continue
        response = read_response(path, key)
        require(response['model'] in (model_id, 'solar-pro-4-260806' if model_id == PRO else PREVIEW), 'XLSX cached model changed')
        decoded = decode_mapping(response, ENDPOINT, fields, vocabulary, keyed=True)
        if decoded.issues or decoded.fatal:
            continue
        usage = usage_cost(response, ENDPOINT, model_id, PUBLISHED_RATES)
        require(usage is not None, 'XLSX cached cost cannot be verified')
        providers[nickname] = {'claims': {int(i): f for i, f in decoded.concepts.items()}, 'usd': str(usage[3]),
                               'request_sha256': digest_}
    if panel is not None:
        reference, _, _ = service(rows, anchors, current, neural, scores, review_targets(rows, current, anchors, neural, scores), replay_probe)
    else:
        reference = current
    return rows, {'exact': anchors, 'local': current, 'neural': neural, 'scores': scores, 'providers': providers}, reference


def phase9_records(plan):
    from mapping_common_v2 import decide, relation_recovery

    old = read(PREVIOUS / 'scores.json')
    diag = read(DIAG / 'analysis.json')
    audited = defaultdict(dict)
    for issue in diag['all_original_failures']:
        audited[issue['doc']][issue['column']-1] = issue
    from run_mapping_phase9_diagnostic import event_rows
    costs = {r['request_sha256']: r['published_rate_estimate_usd'] for ledger in
             (DIAG/'billing.jsonl', PREVIOUS/'solar/billing.jsonl') for r in event_rows(ledger) if r.get('usage_verified')}
    for i, subject in enumerate(d for split in SPLITS for d in plan['scope'][f'{split}_order']):
        local = read(PREVIOUS / 'local' / f'{i:03}.json')
        rows = local['rows']
        solar = read(PREVIOUS / 'solar' / f'{i:03}.json')
        require(solar['source_sha256'] == local['source_sha256'] == subject['csv_sha256'], 'Phase 9 document changed')
        direct = {}
        for name, model in zip(('preview', 'mini', 'pro'), plan['protocol']['request_stage_order'], strict=True):
            claim = read(DIAG / f'{i:03}-{model}-claims.json')
            require(claim['request']['source_sha256'] == subject['csv_sha256'] and not (claim['fatal'] or claim['issues']),
                    'Phase 9 response invalid')
            direct[name] = {'claims': {int(j): f for j,f in claim['raw'].items()},
                            'usd': costs[claim['request']['request_sha256']]}
        views = [(name, val['claims']) for name,val in direct.items()]
        cross, _ = decide(rows, local['local'], local['exact'], local['neural'], local['scores'], views,
                          [j for j, f in enumerate(local['exact']) if not f])
        cross = relation_recovery(rows, cross, local['neural'], local['scores'],
                                  [[v.get(j) for j in range(len(rows))] for _,v in views])
        original = old['docs'][i]
        yield rows, local | {'providers': direct}, solar, cross, original, audited[subject['id']]


def gap_audit(rows, local, solar, cross, original, prior, labels):
    from analyze_mapping_phase9_failure import selective_support, top_rank
    from mapping_common_v2 import allowed

    views = [(name, p['claims']) for name,p in local['providers'].items()]
    existing = [(name, {int(i): v for i,v in claims.items()}) for name,claims in solar['views']]
    gaps, holds, routing = [], [], []
    for i, label in enumerate(labels):
        expected = label['expected']
        correct_solar = [name for name, srv in views if srv.get(i) == expected]
        oracle = expected and allowed(rows[i], expected) and (correct_solar or expected in local['local_top3'][i]
                 or expected in {local['local'][i], solar['predictions'][i]} or any(r.get(i) == expected for _,r in existing))
        if i in prior and prior[i]['primary'] == 'not_routed':
            n, v = local['neural'][i], local['scores'][i]
            import mapping_common_v2 as v2
            valid = [f for f in set(n)|set(v) if allowed(rows[i], f) and
                     (n.get(f,0.) >= v2.POLICY['review'] or v.get(f,0.) >= v2.POLICY['verifier'])]
            occupied = set(local['local']) - {None}
            why = ('fixed' if local['exact'][i] else 'current-pick-no-disagreement' if local['local'][i] else
                   'no-local-candidate-above-floor' if not valid else 'candidate-already-occupied' if set(valid) <= occupied else
                   'other')
            header_rank = top_rank(rows[i], n, expected)
            routing.append({'column': i+1, 'reason': why, 'document_routed': bool(local['targets']), 'rank': header_rank})
        if oracle and cross[i] != expected:
            incumbent = local['local'][i]
            supports = selective_support(local, views, i, expected)
            why = ('hard-anchor' if local['exact'][i] else 'statistical-lock' if incumbent and cross[i] == incumbent else
                   'candidate-support' if not supports else 'document-assignment-or-relation')
            gaps.append({'column': i+1, 'expected': expected, 'chosen': cross[i], 'reason': why,
                         'guard': rows[i]['guard'][expected], 'local': incumbent, 'providers': correct_solar})
        if label['state'] == 'HOLD' and cross[i]:
            holds.append({'column': i+1, 'role': cross[i], 'scenario': label['scenario'], 'source_header': rows[i]['header'],
                          'local_pick': local['local'][i], 'provider_claims': {name: p.get(i) for name,p in views}})
    return {'document': original['id'], 'gaps': gaps, 'normal_hold_wrong': holds, 'unrouted': routing}


def summarize(data):
    output = {}
    for name in MODES:
        rows = [doc['variants'][name] for doc in data]
        counts = sum((Counter(r['metrics']) for r in rows), Counter())
        ms = [r['elapsed_ms'] for r in data]
        output[name] = {'counts': dict(counts) | measures(counts), 'retained': sum(r['retained_reference_correct'] for r in rows),
                        'attempted_documents': sum(bool(r['attempted']) for r in rows),
                        'provider_documents': sum(bool(r['used']) for r in rows),
                        'free_exact': sum(not r['attempted'] and not any(r['metrics'].get(k) for k in ('wrong','over_hold')) for r in rows),
                        'attempted_calls': sum(len(r['attempted']) for r in rows), 'hits': sum(len(r['used']) for r in rows),
                        'missing': sum(len(r['attempted'])-len(r['used']) for r in rows),
                        'usd_cached_traffic': str(sum(Decimal(r['cost_usd']) for r in rows)), 'elapsed_all_paths_ms': timed(ms)}
    return output


def main():
    from collections import defaultdict

    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('archive', type=Path)
    args.add_argument('--scoped', action='store_true', help='verify business scope and transform evidence before assignment')
    cli = args.parse_args()
    archive = cli.archive.resolve(strict=True)
    output = OUTPUT.with_name('candidate-selection-scoped-20261129') if cli.scoped else OUTPUT
    sys.addaudithook(offline)
    plan, checkpoint, verifier_file = verify(archive)
    check_original()
    require(digest(DIAG/'analysis.json') == DIAG_SHA and digest(DIAG/'billing.jsonl') == DIAG_LEDGER, 'Phase 9 diagnostic changed')
    runtime(archive)
    output.mkdir(exist_ok=True)
    require(not any(output.iterdir()), 'new run would overwrite retained results')
    policy = local_policy(cli.scoped)
    store(output/'policy.json', policy)
    model, verifier = load_models(checkpoint, verifier_file)
    from evaluate_mapping_common_v2 import CheckedCache
    from evaluate_mapping_hold_reset import read_frozen
    from freeze_mapping_routing import I_BOOKS, verified_i
    from mapping_solar_study_panel import BOOKS, MANIFEST

    evidence = FREEZE.parent
    frozen = read(FREEZE)
    panels, audit_docs = {}, []
    start, cpu_start = perf_counter(), process_time()
    for name, panel, directory in (('H', read_frozen(MANIFEST), BOOKS), ('I', verified_i(), I_BOOKS)):
        expected_path = evidence / f'{name}-audit.json'
        require(digest(expected_path) == frozen['panels'][name]['audit_file_sha256'], 'frozen XLSX audit changed')
        audit = iter(read(expected_path))
        panels[name] = []
        cache = CheckedCache()
        for i, doc in enumerate(panel['data']):
            begin = perf_counter()
            rows, stamp, reference = xlsx_record(doc, directory, model, verifier, name, cache)
            before = [next(audit) for _ in rows]
            require([r['id'] for r in rows] == [old['id'] for old in before] and reference == [old['v2'] for old in before],
                    'frozen XLSX prediction does not reproduce')
            labels = [{'state': 'DIRECT_MAPPING_READY' if label['state'] == 'DIRECT' else 'TRANSFORM_REQUIRED'
                       if label['state'] == 'TRANSFORM' else 'HOLD', 'expected': old['gold']}
                      for label,old in zip(doc['gold'], before, strict=True)]
            result = score(rows, labels, stamp, reference, policy)
            panels[name].append({'source': doc['source_sha256'], 'variants': result, 'elapsed_ms': (perf_counter()-begin)*1000})
            print(f'{name} {i+1}/{len(panel["data"])} cached={len(stamp["providers"])} API=0', flush=True)
        require(next(audit, None) is None, 'remaining XLSX audit columns')
    labels_by_id = {d['id']: d['columns'] for split in SPLITS for d in read(PHASE/f'{split}.json')['documents']}
    panels['phase9'] = []
    for i, (rows, local, solar, cross, original, prior) in enumerate(phase9_records(plan), 1):
        begin = perf_counter()
        labels = labels_by_id[original['id']]
        result = score(rows, labels, local, solar['predictions'], policy)
        audit_docs.append(gap_audit(rows, local, solar, cross, original, prior, labels))
        panels['phase9'].append({'id': original['id'], 'entity': original['entity'], 'split': original['split'],
                                 'variants': result, 'elapsed_ms': (perf_counter()-begin)*1000})
        print(f'PHASE9 {i}/100 API=0', flush=True)
    groups = {name: summarize(data) for name,data in panels.items()}
    groups |= {f'phase9-{k}': summarize([r for r in panels['phase9'] if k in (r['entity'], r['split'])])
               for k in ('risk', 'holdout', 'bom', 'inventory')}
    require(sum(len(r['gaps']) for r in audit_docs) == 77 and sum(len(r['normal_hold_wrong']) for r in audit_docs) == 17
            and sum(len(r['unrouted']) for r in audit_docs) == 457, 'original gap audit denominator changed')
    store(output/'comparison.json', {'policy': policy, 'groups': groups, 'predictions': panels,
          'original_gap_audit': audit_docs, 'cpu_seconds': process_time()-cpu_start, 'elapsed_seconds': perf_counter()-start,
          'new_api_calls': 0, 'new_usd': '0'})
    check_original()
    require(digest(DIAG/'analysis.json') == DIAG_SHA and digest(DIAG/'billing.jsonl') == DIAG_LEDGER, 'Phase 9 diagnostic changed')


if __name__ == '__main__':
    main()

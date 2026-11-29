"""Evaluate and audit the common v2 policy on the existing H/I research panels."""

import argparse
from collections import Counter
from decimal import Decimal
import json
import os
from pathlib import Path
import sys
from time import perf_counter, process_time

from evaluate_mapping_common_policy import CHECKPOINT_SHA, digest, observed_workbook, offline, perf
from mapping_common_v2 import (POLICY, allowed, apply_typed, decide, enforce_observed_roles, lead, local_options,
                               relation_recovery, review_targets, structural_anchors, unresolved)


ENDPOINT = '/chat/completions'
HGB_SHA = 'e82835cc2ed43b5ad18c4f71a3946aedf486deb5ab6df250658b03272445f4d0'


def write(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, sort_keys=True, indent=2)


class CheckedCache:
    def __init__(self):
        self.entries = {}
        self.optional_misses = Counter()

    def read(self, job, model, *, optional=False):
        from contracts.mapping_review import decode_mapping
        from mapping_research_data import sha
        from mapping_research_remote import PRICE_DATE
        from mapping_solar_study_budget import OUT, SHARED_CACHE, bound, read_response, request_sha

        _, (_, style), wire, allowed_fields, vocabulary = job
        key = request_sha(ENDPOINT, wire)
        if key in self.entries:
            return self.entries[key]['semantic']
        _, _, reserve = bound(ENDPOINT, wire)
        old = sha({'endpoint': ENDPOINT, 'payload': wire, 'priced_at': PRICE_DATE})
        response = None
        for directory, checksum in [(OUT, key), (SHARED_CACHE, old)]:
            path = directory / f'{checksum}.json'
            if path.is_file():
                response = read_response(path, checksum)
                break
        if response is None and optional:
            self.optional_misses[style] += 1
            return {}
        semantic, issues = {}, {}
        if response is not None:
            decoded = decode_mapping(response, ENDPOINT, allowed_fields, vocabulary, keyed=True)
            issues = dict(decoded.issues)
            if not issues and not decoded.fatal:
                if style == 'inverse':
                    counts = Counter(value for value in decoded.values.values() if value is not None)
                    semantic = {int(value): role for role, value in decoded.values.items()
                                if value is not None and counts[value] == 1}
                elif style == 'typed-pair':
                    semantic = decoded.values
                else:
                    semantic = {int(field): claim for field, claim in decoded.concepts.items()}
        self.entries[key] = {'model': model, 'style': style, 'hit': response is not None,
                             'optional_cache': optional, 'issues': issues, 'reserve_usd': str(reserve),
                             'semantic': semantic}
        return semantic


def service(rows, exact, local, neural, verifier, targets, cache):
    from mapping_solar_study_budget import MINI, PREVIEW, PRO
    from optimize_mapping_single_document import review_jobs
    from run_mapping_literature_followup import build_job as specialist_job
    from run_mapping_single_document import build_job, inverse_job

    if not targets:
        return local, ['local' if f else 'hold' for f in local], []
    doc = rows[0]['id'].rsplit(':', 1)[0]
    indices = list(range(len(rows)))
    views = []

    def add(model, job, optional=False):
        response = cache.read(job, model, optional=optional)
        if response:
            views.append((model, response))

    add('preview', build_job(rows, indices, doc, PREVIEW))
    # Stop at the first adequate candidate set. Clear local decisions remain fixed unless challenged.
    result, events = decide(rows, local, exact, neural, verifier, views, targets)
    if unresolved(rows, result, targets, views):
        add('mini', build_job(rows, indices, doc, MINI))
        result, events = decide(rows, local, exact, neural, verifier, views, targets)
    if unresolved(rows, result, targets, views):
        add('pro', build_job(rows, indices, doc, PRO))
        result, events = decide(rows, local, exact, neural, verifier, views, targets)
    if unresolved(rows, result, targets, views):
        add('preview', inverse_job(rows, indices, doc, PREVIEW), True)
        add('pro', inverse_job(rows, indices, doc, PRO), True)
        # Same input, same schema and SHA. Older specialist responses are optional archived evidence.
        for family, model in [('preview', PREVIEW), ('pro', PRO)]:
            add(family, specialist_job(rows, indices, indices, {}, model, 'schema-specialist', doc), True)
        result, events = decide(rows, local, exact, neural, verifier, views, targets)
    remaining = [i for i in targets if result[i] is None or any(
        allowed(rows[i], view.get(i)) and view[i] != result[i] for _, view in views)]
    if remaining:
        matrix = {str(k): [view.get(i) if i in remaining else None for i in indices]
                  for k, (_, view) in enumerate(views)}
        rankings = [neural[i] if i in remaining else {'abstain': 1.} for i in indices]
        jobs = review_jobs(rows, {doc: indices}, result, matrix, rankings, PRO)
        if jobs and (typed := cache.read(jobs[0], 'pro', optional=True)):
            revised = apply_typed(rows, result, exact, neural, verifier, views, remaining, typed)
            events = ['typed-recheck' if before != after else reason
                      for before, after, reason in zip(result, revised, events, strict=True)]
            result = revised
    result = relation_recovery(rows, result, neural, verifier,
                               [[view.get(i) for i in indices] for _, view in views])
    return result, events, views


def audit_v1(rows, exact, neural, expected, original, cache):
    from evaluate_mapping_common_policy import POLICY as V1, hybrid, review_columns
    from mapping_literature_evidence import direct_decisions

    class TraceCache:
        def __init__(self):
            self.trace = []

        def read(self, job):
            from mapping_solar_study_budget import request_sha

            values = cache.read(job)
            key = request_sha(ENDPOINT, job[2])
            self.trace.append((job, values, cache.requests[key]['hit']))
            return values

    trace = TraceCache()
    local = direct_decisions(rows, neural, V1['local_floor'], exact)
    active = review_columns(rows, neural, local)
    prediction = hybrid(rows, local, neural, active, trace)
    if prediction != original:
        raise ValueError('v1 replay differs from preserved predictions')
    notes = []
    for i, gold in enumerate(expected):
        claims = []
        typed_miss = False
        for job, result, hit in trace.trace:
            mode = job[1][1]
            if mode == 'inverse':
                claims.extend(field for field, pos in result.items() if pos == str(i))
            elif mode == 'typed-pair':
                typed_miss = typed_miss or (not hit and f'{i}:{gold}' in job[3])
                claims.extend(key.split(':', 1)[1] for key, state in result.items()
                              if key.startswith(f'{i}:') and state == 'DIRECT')
            elif result.get(str(i)):
                claims.append(result[str(i)])
        if gold and not allowed(rows[i], gold):
            cause = rows[i]['guard'].get(gold, 'INCOMPATIBLE')
        elif local[i] and local[i] != gold:
            cause = 'v1-locked-local'
        elif i not in active:
            cause = 'v1-not-routed'
        elif gold in claims and gold in prediction and prediction[i] != gold:
            cause = 'assigned-to-another-column'
        elif gold in claims:
            cause = 'available-but-consensus-or-score-rejected'
        elif typed_miss:
            cause = 'typed-claim-cache-miss'
        else:
            cause = 'no-matching-v1-evidence'
        notes.append((cause, list(dict.fromkeys(claims))))
    return notes


def transition(gold, old, new):
    before = 'right' if gold is not None and gold == old else 'hold' if old is None else 'wrong'
    after = 'right' if gold is not None and gold == new else 'hold' if new is None else 'wrong'
    return before + '->' + after


def evaluate(name, panel, directory, model, exact_model, v1_dir):
    from evaluate_mapping_common_policy import ReplayCache
    from evaluate_mapping_literature import score
    from mapping_literature_evidence import direct_decisions, neural_maps
    from mapping_single_robust import build, infer_single
    from optimize_mapping_single_document import OUT_OPT, PRIOR, BASE
    from train_mapping_single_verifier import maps, matrix

    prior = json.loads((OUT_OPT/'verified'/f'{name}-predictions.json').read_bytes())
    first = json.loads((v1_dir/f'{name}-predictions.json').read_bytes())
    assert first['ids'] == prior['ids']
    anchors = json.loads((PRIOR/'reported'/f'{name}-predictions.json').read_bytes())[BASE[name]]
    old = prior['policies']['stock+typed-role-evidence']
    cache = CheckedCache()
    rows, local_picks, picks, audit_inputs = [], [], [], []
    durations, local_durations = [], []
    routed = free_exact_docs = 0
    doc_audit = []
    cpu = 0.
    for doc in panel['data']:
        start, cpu_start = perf_counter(), process_time()
        observations, exact = observed_workbook(doc, directory)
        prepared = enforce_observed_roles(observations)
        exact = [field if allowed(row, field) else None for row, field in zip(prepared, exact, strict=True)]
        neural = neural_maps(prepared, infer_single(model, build(prepared, targets=False)))
        keys, _, features = matrix(prepared)
        verifier = maps(keys, exact_model.predict_proba(features)[:,1], len(prepared))
        exact = structural_anchors(prepared, exact, neural, verifier)
        local = direct_decisions(prepared, local_options(prepared, neural, verifier), 0., exact)
        local = relation_recovery(prepared, local, neural, verifier)
        targets = review_targets(prepared, local, exact, neural, verifier)
        local_end = perf_counter()
        result, reasons, views = service(prepared, exact, local, neural, verifier, targets, cache)
        cpu += process_time()-cpu_start
        end = perf_counter()
        local_durations.append(local_end-start)
        durations.append(end-start)
        routed += bool(targets)
        assert all(locked is None or locked == field for field, locked in zip(result, exact, strict=True))
        assert len([f for f in result if f]) == len(set(result)-{None})
        assert all(not field or allowed(row, field) for row, field in zip(prepared, result, strict=True))
        labels = [label['target'].partition('.')[2] if label['state']=='DIRECT' else None for label in doc['gold']]
        begin = len(rows)
        expected_ids = prior['ids'][begin:begin+len(prepared)]
        assert [row['id'] for row in prepared] == expected_ids
        rows.extend(row | {'gold': field, 'state': label['state'], 'group': doc['source_family']}
                    for row, field, label in zip(prepared, labels, doc['gold'], strict=True))
        local_picks.extend(local)
        picks.extend(result)
        free_exact_docs += not targets and local == labels
        for i, (obs, label, phase) in enumerate(zip(prepared, labels, reasons, strict=True)):
            audit_inputs.append({'winner': lead(neural[i]), 'verifier_winner': lead(verifier[i]), 'phase': phase,
                                 'guard': obs['guard'].get(label) if label else None,
                                 'views': [(family, claim.get(i)) for family, claim in views if i in claim]})
        doc_audit.append((begin, observations, neural, labels))
    # Outcome labels and the old panel-specific anchors are used only for the audit.
    old_cache = ReplayCache(Path.cwd())
    v1_trace = []
    for begin, observations, neural, labels in doc_audit:
        end = begin + len(observations)
        v1_trace.extend(audit_v1(observations, first['exact'][begin:end], neural, labels,
                                 first['common'][begin:end], old_cache))
    cases = []
    for i, (row, evidence, (reason, claims)) in enumerate(zip(rows, audit_inputs, v1_trace, strict=True)):
        cases.append({'id': row['id'], 'header': row['header'], 'scope': row['scope'], 'family': row['group'],
                      'state': row['state'], 'gold': row['gold'], 'frozen_anchor': anchors[i], 'frozen': old[i],
                      'v1_local': first['local'][i], 'v1': first['common'][i], 'v2_local': local_picks[i], 'v2': picks[i],
                      'frozen_to_v1': transition(row['gold'], old[i], first['common'][i]),
                      'frozen_to_v2': transition(row['gold'], old[i], picks[i]),
                      'v1_to_v2': transition(row['gold'], first['common'][i], picks[i]),
                      'v1_cause': reason, 'v1_claims': claims, 'v2_evidence': evidence})
    entries = list(cache.entries.values())
    stats = {'dataset_sha256': panel['sha256'], 'documents': len(panel['data']), 'routed': routed,
             'completely_correct_without_routing': free_exact_docs,
             'requests': len(entries), 'cache_hits': sum(r['hit'] for r in entries),
             'optional_cache_hits': sum(r['hit'] and r['optional_cache'] for r in entries),
             'logical_cost_upper_usd': str(sum(Decimal(r['reserve_usd']) for r in entries)),
             'missing_cost_upper_usd': str(sum(Decimal(r['reserve_usd']) for r in entries if not r['hit'])),
             'request_styles': dict(Counter(row['style'] for row in entries)),
             'request_models': dict(Counter(row['model'] for row in entries)),
             'optional_misses': dict(cache.optional_misses),
             'local_time': perf(local_durations), 'total_time': perf(durations), 'cpu_seconds': cpu,
             'v1_loss_causes': dict(Counter(c['v1_cause'] for c in cases
                                           if c['frozen_to_v1'] in ('right->wrong','right->hold'))),
             'v1_loss_fields': dict(Counter(c['gold'] for c in cases
                                            if c['frozen_to_v1'] in ('right->wrong','right->hold'))),
             'v1_loss_fields_v2_recovered': dict(Counter(c['gold'] for c in cases
                       if c['frozen_to_v1'] in ('right->wrong','right->hold') and c['gold']==c['v2']))}
    transitions = ('frozen_to_v1', 'frozen_to_v2', 'v1_to_v2')
    stats['transitions'] = {key: dict(Counter(c[key] for c in cases)) for key in transitions}
    stats['metrics'] = {label: score(rows, values, old) for label, values in
                        [('v2', picks), ('v2_local', local_picks), ('v1', first['common']), ('frozen', old)]}
    return stats, cases, cache.entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--v1', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    archive, v1_dir, output = (p.resolve() for p in (args.archive, args.v1, args.output))
    if output.is_relative_to(archive) or output.is_relative_to(v1_dir):
        parser.error('Output must be outside the original benchmarks and v1 results')
    source = Path(__file__).resolve()
    hashes = {p.name: digest(p) for p in (source, source.with_name('mapping_common_v2.py'),
              source.with_name('evaluate_mapping_common_policy.py'))}
    os.chdir(archive)
    sys.path[:0] = [str(archive / p) for p in ('scripts', 'backend', '.')]
    os.environ.pop('UPSTAGE_API_KEY', None)
    os.environ.update(PERSISTENCE='disabled', UPSTAGE_API_ENABLED='false', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    sys.addaudithook(offline)

    import joblib
    import psutil
    import torch
    from evaluate_mapping_fixed_h import H_SHA
    from evaluate_mapping_hold_reset import read_frozen
    from freeze_mapping_routing import I_BOOKS, PRESERVED, verified_i
    from mapping_research_data import sha
    from mapping_single_robust import SketchMatcher
    from mapping_solar_study_panel import BOOKS, MANIFEST
    from optimize_mapping_single_document import OUT_OPT, freeze
    from run_mapping_single_document import FREEZE
    from train_mapping_single_document import MODEL_DIR

    torch.set_num_threads(2)
    assert all(p.is_file() for p in (PRESERVED, FREEZE, MANIFEST, OUT_OPT/'prior-freeze.json'))
    frozen = read_frozen(MANIFEST)
    assert frozen['sha256'] == H_SHA
    original = freeze()
    inputs = {'H': (frozen, BOOKS), 'I': (verified_i(), I_BOOKS)}
    checkpoint = MODEL_DIR/'robust.pt'
    hgb = OUT_OPT/'local-verifier/exact-relations.joblib'
    assert digest(checkpoint) == CHECKPOINT_SHA and digest(hgb) == HGB_SHA
    start = perf_counter()
    model = SketchMatcher(True)
    model.load_state_dict(torch.load(checkpoint, map_location='cpu', weights_only=True))
    model.eval()
    exact_model = joblib.load(hgb)
    process = psutil.Process()
    output.mkdir(parents=True)
    result = {'policy': POLICY, 'policy_sha256': sha(POLICY), 'input_source_sha256': hashes,
              'freeze_sha256': original, 'model_sha256': [CHECKPOINT_SHA,HGB_SHA],
              'load_ms': (perf_counter()-start)*1000, 'rss_loaded': process.memory_info().rss,
              'cpu_threads': 2, 'new_calls': 0, 'panels': {}}
    with torch.inference_mode():
        for name, (panel, directory) in inputs.items():
            stats, cases, requests = evaluate(name, panel, directory, model, exact_model, v1_dir)
            result['panels'][name] = stats | {'audit_sha256': sha(cases)}
            write(output/f'{name}-audit.json', cases)
            write(output/f'{name}-requests.json', requests)
            print(name, {key: [m['correct'], m['wrong'], m['hold']] for key,m in stats['metrics'].items()},
                  'routed', stats['routed'], 'requests', stats['requests'], flush=True)
    result['peak_rss'] = getattr(process.memory_info(), 'peak_wset', None)
    write(output/'summary.json', result)


if __name__ == '__main__':
    main()

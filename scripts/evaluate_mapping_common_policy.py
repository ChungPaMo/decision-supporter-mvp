"""Replay one BOM/inventory policy on the existing sealed XLSX panels, offline only."""

import argparse
from collections import Counter
from decimal import Decimal
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import platform
from statistics import mean, median, quantiles
import sys
from time import perf_counter, process_time


POLICY = {
    'version': 'common-single-20261128-v1',
    'sample_rows': 14,
    'neighbor_rows': 7,
    'local_floor': .92,  # Previously chosen on G for the robust checkpoint.
    'review_floor': .45,
    'provider_roles': ['preview/direct', 'pro/direct', 'preview/inverse-on-disagreement', 'pro/typed-on-residual'],
    'targets': {'precision': .98, 'recall': .95, 'hold_rate': .05},
}
CHECKPOINT_SHA = '722e4e62b8b02ba4b4dd5adb3a8e1c707b1097104623ccd818340c76e7c1f681'
ENDPOINT = '/chat/completions'


def offline(event, _args):
    if event in {'socket.connect', 'socket.getaddrinfo', 'socket.gethostbyname', 'socket.sendto', 'socket.bind'}:
        raise RuntimeError('Common policy replay is offline')


def digest(path):
    with path.open('rb') as source:
        return file_digest(source, 'sha256').hexdigest()


def observed_workbook(doc, directory):
    from app.ingest.mapping import ENTITY_FIELDS, map_sheet
    from app.ingest.profiling import parse_analysis_file
    from contracts.interfaces.xlsx import XlsxTableSelection
    from mapping_phase5_evidence import observe_sheet, verify

    path = directory / doc['file']
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != doc['source_sha256']:
        raise ValueError('Frozen source XLSX changed')
    view = doc['view']
    frozen_columns = view['columns']
    header_row, = view['header_rows']
    coords = {'sheet': view['sheet'], 'header_row': header_row,
              'first_col': frozen_columns[0]['col'], 'last_col': frozen_columns[-1]['col'],
              'data_start_row': header_row + 1, 'data_end_row': header_row + len(frozen_columns[0]['values'])}
    if 'coords' in doc and coords != doc['coords']:
        raise ValueError('Reconstructed range differs from frozen range')
    parsed = parse_analysis_file(path.name, raw, XlsxTableSelection(source_sha256=doc['source_sha256'], **coords))
    sheet, profiles, observations = observe_sheet(parsed, 'SYNTHETIC-REPLAY')
    scope = doc['scope']
    if scope not in {'bom', 'inventory'}:
        raise ValueError('Policy restricted to BOM and inventory')
    fields = ENTITY_FIELDS[scope]
    title, = view['context']
    rows = []
    for index, (header, profile, observation, frozen) in enumerate(zip(sheet.header, profiles, observations, frozen_columns, strict=True)):
        values = [row.cells[index].value if index < len(row.cells) else None for row in sheet.rows]
        if (header.col, header.display, values) != (frozen['col'], frozen['header'], frozen['values']):
            raise ValueError('Common parser does not reproduce the frozen column view')
        rows.append({'id': f"{doc['family']}:{header.col}", 'scope': scope,
                     'header': header.display, 'title': title, 'sample': values[:POLICY['sample_rows']],
                     'guard': {field: verify(field, header, profile, observation) for field in fields}})
    for row in rows:
        row['neighbors'] = [{'header': peer['header'], 'sample': peer['sample'][:POLICY['neighbor_rows']]}
                            for peer in rows if peer is not row]
    mapping = map_sheet(sheet, None, scope)
    locked = {item.col: field for field, item in mapping.fields.items() if not item.review_required}
    anchors = [field if (field := locked.get(header.col)) and row['guard'][field] is None else None
               for header, row in zip(sheet.header, rows, strict=True)]
    return rows, anchors


def review_columns(rows, scores, local):
    from app.ingest.mapping import ENTITY_FIELDS

    required = {field for field, spec in ENTITY_FIELDS[rows[0]['scope']].items() if spec['required']}
    present = set(local)
    return [i for i, (row, values, decision) in enumerate(zip(rows, scores, local, strict=True))
            if decision is None and any(reason is None and field not in present and
                                       (field in required or values.get(field, 0.) >= POLICY['review_floor'])
                                       for field, reason in row['guard'].items())]


def select_proposals(rows, base, scores, active, preview, pro, reverse=None, typed=None):
    from mapping_literature_evidence import direct_decisions

    offers = [{} for _ in rows]
    for i in active:
        if base[i] is not None:
            continue
        p = pro.get(i)
        m = preview.get(i)
        r = (reverse or {}).get(i)
        if typed is None:
            if not p or not (p == m or (p == r and scores[i].get(p, 0.) >= POLICY['review_floor'])):
                continue
            choice = p
        else:
            declared = [field for key, state in typed.items() for pos, _, field in (key.partition(':'),)
                        if pos == str(i) and state == 'DIRECT']
            if len(declared) != 1:
                continue
            choice, = declared
            if not (choice in {p, m, r} or (choice == max(scores[i], key=scores[i].get) and
                                          scores[i][choice] >= POLICY['review_floor'])):
                continue
        competing = max((value for role, value in scores[i].items() if role != choice), default=0.)
        if (choice in rows[i]['guard'] and rows[i]['guard'][choice] is None and
                competing < POLICY['local_floor']):
            offers[i] = {choice: 1. + scores[i].get(choice, 0.)}
    return direct_decisions(rows, offers, 0., base)


class ReplayCache:
    def __init__(self, archive):
        self.archive = archive
        self.requests = {}

    def read(self, job):
        from contracts.mapping_review import decode_mapping
        from mapping_research_data import sha
        from mapping_research_remote import PRICE_DATE
        from mapping_solar_study_budget import OUT, SHARED_CACHE, bound, read_response, request_sha

        _, (_, style), wire, allowed, vocabulary = job
        key = request_sha(ENDPOINT, wire)
        priced_key = sha({'endpoint': ENDPOINT, 'payload': wire, 'priced_at': PRICE_DATE})
        old = self.requests.get(key)
        if old:
            return old['values']
        _, _, reserve = bound(ENDPOINT, wire)
        response = None
        for directory, checksum in [(OUT, key), (SHARED_CACHE, priced_key)]:
            path = self.archive / directory / f'{checksum}.json'
            if path.is_file():
                response = read_response(path, checksum)
                break
        values, issues = {}, []
        if response is not None:
            result = decode_mapping(response, ENDPOINT, allowed, vocabulary, keyed=True)
            issues = list(result.issues)
            if not issues and not result.fatal:
                values = result.values
        self.requests[key] = {'model': wire['model'], 'style': style,
                              'hit': response is not None, 'issues': issues,
                              'reserve_usd': str(reserve), 'values': values}
        return values


def hybrid(rows, local, scores, active, cache):
    from mapping_solar_study_budget import PREVIEW, PRO
    from optimize_mapping_single_document import review_jobs
    from run_mapping_single_document import build_job, inverse_job

    if not active:
        return list(local)
    document = rows[0]['id'].rsplit(':', 1)[0]
    indices = list(range(len(rows)))
    preview = {int(k): value for k, value in cache.read(build_job(rows, indices, document, PREVIEW)).items()}
    pro = {int(k): value for k, value in cache.read(build_job(rows, indices, document, PRO)).items()}
    reverse = {}
    if any(preview.get(i) != pro.get(i) for i in active):
        claims = cache.read(inverse_job(rows, indices, document, PREVIEW))
        counts = Counter(role for role in claims.values() if role is not None)
        reverse = {int(role): field for field, role in claims.items() if role is not None and counts[role] == 1}
    consensus = select_proposals(rows, local, scores, active, preview, pro, reverse)
    if not (residual := [i for i in active if consensus[i] is None]):
        return consensus
    views = {tag: [matches.get(i) if i in residual else None for i in indices] for tag, matches in
             [('preview/direct', preview), ('pro/direct', pro), ('preview/inverse', reverse)]}
    eligible_scores = [values if i in residual else {'abstain': 1.} for i, values in enumerate(scores)]
    jobs = review_jobs(rows, {document: indices}, consensus, views, eligible_scores, PRO)
    typed = cache.read(jobs[0]) if jobs else {}
    return select_proposals(rows, consensus, scores, residual, preview, pro, reverse, typed)


def perf(values):
    return {'mean_ms': mean(values)*1000, 'p50_ms': median(values)*1000,
            'p95_ms': quantiles(values, n=100, method='inclusive')[94]*1000, 'max_ms': max(values)*1000}


def evaluate(panel, directory, model, cache):
    from evaluate_mapping_literature import score
    from mapping_literature_evidence import direct_decisions, neural_maps
    from mapping_single_robust import build, infer_single
    from mapping_research_data import sha

    gold, exact, local_results, hybrid_results, candidates = [], [], [], [], []
    times = {key: [] for key in ('parse_guard', 'model', 'cache_review', 'total')}
    routed = Counter()
    cpu_started = process_time()
    for doc in panel['data']:
        start = perf_counter()
        rows, anchors = observed_workbook(doc, directory)
        prepared = perf_counter()
        scores = neural_maps(rows, infer_single(model, build(rows, targets=False)))
        local = direct_decisions(rows, scores, POLICY['local_floor'], anchors)
        analyzed = perf_counter()
        active = review_columns(rows, scores, local)
        routed['documents'] += bool(active)
        routed['columns'] += len(active)
        output = hybrid(rows, local, scores, active, cache)
        ended = perf_counter()
        assert all(locked is None or got == locked for got, locked in zip(output, local, strict=True))
        assert len([f for f in output if f]) == len(set(output)-{None})
        assert all(not field or (field in row['guard'] and row['guard'][field] is None)
                   for row, field in zip(rows, output, strict=True))
        times['parse_guard'].append(prepared-start)
        times['model'].append(analyzed-prepared)
        times['cache_review'].append(ended-analyzed)
        times['total'].append(ended-start)
        # Labels enter only after all decisions for the workbook are complete.
        for row, label in zip(rows, doc['gold'], strict=True):
            assert row['id'].endswith(f":{label['col']}") and row['header'] == label['header']
            target = label['target'].partition('.')[2] if label['state'] == 'DIRECT' else None
            gold.append(row | {'state': label['state'], 'gold': target})
        exact.extend(anchors)
        local_results.extend(local)
        hybrid_results.extend(output)
        candidates.extend(scores)
    stats = {name: score(gold, picks, exact, candidates) for name, picks in
             [('exact', exact), ('local', local_results), ('common', hybrid_results)]}
    payload = {'ids': [row['id'] for row in gold], 'exact': exact, 'local': local_results, 'common': hybrid_results}
    requests = list(cache.requests.values())
    hits = sum(r['hit'] for r in requests)
    return {'dataset': panel['sha256'], 'prediction_sha256': sha(payload), 'metrics': stats,
            'documents': len(panel['data']), 'route': dict(routed), 'requests': len(requests), 'cache_hits': hits,
            'cache_misses': len(requests)-hits, 'cache_contract_issue_requests': sum(bool(r['issues']) for r in requests),
            'requests_by_style': dict(Counter(r['style'] for r in requests)),
            'cache_hits_by_style': dict(Counter(r['style'] for r in requests if r['hit'])),
            'history_rate_uncached_reserve_usd': str(sum((Decimal(r['reserve_usd']) for r in requests if not r['hit']), Decimal(0))),
            'runtime': {name: perf(values) for name, values in times.items()}, 'cpu_seconds': process_time()-cpu_started}, payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True, help='Isolated frozen checkout from the handoff')
    parser.add_argument('--output', type=Path, required=True, help='New result directory outside the frozen checkout')
    args = parser.parse_args()
    archive = args.archive.resolve(strict=True)
    output = args.output.resolve()
    if output.is_relative_to(archive):
        parser.error('Results must go outside the frozen checkout')
    source_sha = digest(Path(__file__).resolve())
    os.chdir(archive)
    sys.path[:0] = [str(archive / name) for name in ('scripts', 'backend', '.')]
    os.environ.pop('UPSTAGE_API_KEY', None)
    os.environ.update(PERSISTENCE='disabled', UPSTAGE_API_ENABLED='false', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    sys.addaudithook(offline)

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

    output.mkdir(parents=True)
    torch.set_num_threads(2)
    process = psutil.Process()
    read_start = perf_counter()
    if not all(path.is_file() for path in (PRESERVED, FREEZE, OUT_OPT/'prior-freeze.json', MANIFEST)):
        raise ValueError('Existing frozen manifests are required')
    original = freeze()
    frozen = read_frozen(MANIFEST)
    assert frozen['sha256'] == H_SHA
    inputs = {'H': (frozen, BOOKS), 'I': (verified_i(), I_BOOKS)}
    checkpoint = MODEL_DIR/'robust.pt'
    assert digest(checkpoint) == CHECKPOINT_SHA
    loaded_at = perf_counter()
    rss_before = process.memory_info().rss
    model = SketchMatcher(True)
    model.load_state_dict(torch.load(checkpoint, map_location='cpu', weights_only=True))
    model.eval()
    rss_loaded = process.memory_info().rss
    summary = {'policy': POLICY, 'policy_sha256': sha(POLICY), 'runner_sha256': source_sha,
               'original_freeze': original, 'checkpoint_sha256': CHECKPOINT_SHA,
               'environment': {'python': platform.python_version(), 'torch': torch.__version__, 'threads': torch.get_num_threads(),
                               'processor': platform.processor(), 'physical_cores': psutil.cpu_count(logical=False)},
               'checkpoint_bytes': checkpoint.stat().st_size, 'load_ms': (perf_counter()-loaded_at)*1000,
               'freeze_verify_ms': (loaded_at-read_start)*1000, 'rss_before': rss_before, 'rss_loaded': rss_loaded,
               'panels': {}, 'new_api_calls': 0}
    for name, (panel, directory) in inputs.items():
        cache = ReplayCache(archive)
        with torch.inference_mode():
            result, predictions = evaluate(panel, directory, model, cache)
        previous = json.loads((OUT_OPT/'verified'/f'{name}-predictions.json').read_bytes())
        assert predictions['ids'] == previous['ids']
        summary['panels'][name] = result
        result['rss_after'] = process.memory_info().rss
        result['peak_rss'] = getattr(process.memory_info(), 'peak_wset', None)
        for filename, value in [(f'{name}-predictions.json', predictions),
                                (f'{name}-requests.json', {key: {k: v for k, v in item.items() if k != 'values'}
                                                          for key, item in cache.requests.items()})]:
            with (output/filename).open('x', encoding='utf-8') as stream:
                json.dump(value, stream, ensure_ascii=False, sort_keys=True, indent=2)
        print(name, {k: [m['correct'], m['wrong'], m['hold']] for k, m in result['metrics'].items()},
              f"cache {result['cache_hits']}/{result['requests']}", flush=True)
    with (output/'summary.json').open('x', encoding='utf-8') as stream:
        json.dump(summary, stream, ensure_ascii=False, sort_keys=True, indent=2)


if __name__ == '__main__':
    main()

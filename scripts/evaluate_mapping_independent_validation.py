"""One-shot Phase 9 comparison on the preregistered, label-separated CSV inputs."""

import argparse
from collections import Counter, defaultdict
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import random
import sys
from time import perf_counter, process_time

from evaluate_mapping_common_policy import CHECKPOINT_SHA, offline, perf
from evaluate_mapping_common_v2 import HGB_SHA
from mapping_common_v2 import POLICY


ROOT = Path(__file__).resolve().parents[1]
ART = Path('.artifacts/mapping-research')
REG = ROOT / ART / 'independent-validation-20261128'
PHASE = ROOT / ART / 'phase9'
STUDY = ART / 'solar-mapping-study-20261126'
FREEZE = ROOT / ART / 'production-readiness-20261128/common-v2-final/freeze.json'
PREREG = 'f81fa0b68f013682ab0cdfa305e65f3224daad9aec748585753e42ca3ab42841'
ARMS = ('baseline', 'local', 'hybrid')
SPLITS = ('risk', 'holdout')
ENDPOINT = '/chat/completions'
DATASET = 'SYNTHETIC-REPLAY'


def read(path):
    return json.loads(path.read_bytes())


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True, allow_nan=False).encode()


def sha(value):
    return sha256(canonical(value)).hexdigest()


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def store(path, value):
    with path.open('xb') as stream:
        stream.write(canonical(value) + b'\n')
        stream.flush()
        os.fsync(stream.fileno())


def require(condition, what):
    if not condition:
        raise ValueError(what)


def selfcheck(value, expected):
    return value['sha256'] == expected == sha({k: v for k, v in value.items() if k != 'sha256'})


def verify(archive):
    plan = read(REG / 'preregistration.json')
    frozen = read(FREEZE)
    require(selfcheck(plan, PREREG), 'preregistration mismatch')
    require(selfcheck(frozen, plan['v2_artifact_freeze_sha256']), 'v2 freeze mismatch')
    require(sha(POLICY) == frozen['policy_sha256'], 'policy mismatch')
    require(sha(read(REG / 'provenance.json')) == plan['provenance_sha256'] or
            digest(REG / 'provenance.json') == plan['provenance_sha256'], 'provenance mismatch')
    for directory, files in ((ROOT, plan['baseline_sources']), (archive, plan['archive_runtime_sources']),
                             (ROOT / 'scripts', frozen['source_sha256']), (PHASE, plan['phase9_objects'])):
        for name, want in files.items():
            require(digest(directory / name) == want, f'frozen file mismatch: {name}')
    for name, path in ledger_paths().items():
        require(digest(path) == plan['billing']['ledgers_sha256'][name], f'{name} ledger mismatch')
    checkpoint = archive / STUDY / 'single-document-20261127/local/robust.pt'
    verifier = archive / STUDY / 'single-document-optimization-20261127/local-verifier/exact-relations.joblib'
    require([digest(checkpoint), digest(verifier)] == [CHECKPOINT_SHA, HGB_SHA] == frozen['model_sha256'],
            'checkpoint mismatch')
    return plan, checkpoint, verifier


def ledger_paths():
    return {'shared': ROOT / ART / 'upstage/billing.jsonl', 'study': ROOT / STUDY / 'study-billing.jsonl'}


def runtime(archive):
    os.chdir(archive)
    sys.path[:0] = [str(archive / 'scripts'), str(ROOT / 'backend'), str(archive)]
    os.environ.update(PERSISTENCE='disabled', UPSTAGE_API_ENABLED='false', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


def prepare(plan, output):
    from mapping_research_data import csv_bytes

    subjects = []
    for split in SPLITS:
        raw = read(PHASE / f'{split}.json')
        by_id = {doc['id']: doc for doc in raw['documents']}
        for selected in plan['scope'][f'{split}_order']:
            doc = by_id[selected['id']]
            require(all(doc[k] == v for k, v in selected.items()), 'subject identity mismatch')
            columns = [{'header': col['header'], 'values': col['values']} for col in doc['columns']]
            csv = csv_bytes({'columns': columns})
            require(sha256(csv).hexdigest() == selected['csv_sha256'], 'CSV hash mismatch')
            require(doc['title'].startswith(f"Synthetic {selected['entity']} | "), 'source is outside synthetic scope')
            subjects.append({'scope': selected['entity'], 'title': doc['title'], 'csv': csv.decode('utf-8'),
                             'source_sha256': selected['csv_sha256']})
    require(len({doc['source_sha256'] for doc in subjects}) == 100, 'subjects overlap')
    store(output / 'inputs.json', subjects)


def observe(doc):
    from app.ingest.mapping import ENTITY_FIELDS, map_sheet
    from app.ingest.profiling import parse_analysis_file
    from app.ingest.recommendation import recommend
    from mapping_phase5_evidence import observe_sheet, verify as verify_column

    parsed = parse_analysis_file('synthetic.csv', doc['csv'].encode('utf-8'), None)
    scope = doc['scope']
    sheet, profiles, observations = observe_sheet(parsed, DATASET)
    require(parsed.sha256 == doc['source_sha256'] and len(parsed.sheets) == 1, 'parsed input mismatch')
    baseline_start = perf_counter()
    mapped = map_sheet(sheet, None, scope)
    reply, = recommend(parsed, scope, DATASET).sheets
    locked = {value.col: field for field, value in mapped.fields.items() if not value.review_required}
    baseline = []
    for header, suggestion in zip(sheet.header, reply.suggestions, strict=True):
        require(header.col == suggestion.col, 'recommend changed the column order')
        field = locked.get(header.col)
        baseline.append(field if reply.existing_mapping.get(field) == header.col and any(
            c.target_field == field and c.method in {'STANDARD_EXACT', 'ALIAS_STRONG'}
            for c in suggestion.suggestions) else None)
    baseline_ms = (perf_counter() - baseline_start) * 1000
    rows = [{'id': f"{doc['source_sha256']}:{header.col}", 'scope': scope, 'header': header.display,
             'title': doc['title'], 'sample': [row.cells[i].value for row in sheet.rows[:14]],
             'guard': {field: verify_column(field, header, profile, obs) for field in ENTITY_FIELDS[scope]}}
            for i, (header, profile, obs) in enumerate(zip(sheet.header, profiles, observations, strict=True))]
    for row in rows:
        row['neighbors'] = [{'header': neighbor['header'], 'sample': neighbor['sample'][:7]}
                            for neighbor in rows if neighbor is not row]
    exact = [field if row['guard'].get(field) is None else None
             for row, header in zip(rows, sheet.header, strict=True) for field in [locked.get(header.col)]]
    picks = [field if row['guard'].get(field) is None else None for row, field in zip(rows, baseline, strict=True)]
    return rows, exact, picks, baseline, [[c.target_field for c in s.suggestions] for s in reply.suggestions], baseline_ms


def check_picks(picks, rows, anchors):
    from mapping_common_v2 import allowed

    real = [p for p in picks if p is not None]
    require(len(real) == len(set(real)), 'duplicate target')
    for row, pick, anchor in zip(rows, picks, anchors, strict=True):
        require(pick is None or allowed(row, pick), 'registration guard violation')
        require(anchor is None or anchor == pick, 'exact anchor was replaced')


def local(plan, output, checkpoint, verifier):
    import joblib
    import psutil
    import torch
    from mapping_common_v2 import allowed, enforce_observed_roles, local_options, relation_recovery, review_targets, structural_anchors
    from mapping_literature_evidence import direct_decisions, neural_maps
    from mapping_single_robust import SketchMatcher, build, infer_single
    from mapping_solar_study_budget import bound, request_sha
    from run_mapping_single_document import build_job
    from train_mapping_single_verifier import maps, matrix

    start = perf_counter()
    cpu_start = process_time()
    torch.set_num_threads(2)
    model = SketchMatcher(True)
    model.load_state_dict(torch.load(checkpoint, map_location='cpu', weights_only=True))
    model.eval()
    exact_model = joblib.load(verifier)
    load_ms = (perf_counter()-start)*1000
    process = psutil.Process()
    work = output / 'local'
    work.mkdir()
    allowed_requests = []
    with torch.inference_mode():
        for index, doc in enumerate(read(output / 'inputs.json')):
            start = perf_counter()
            rows, exact, baseline, baseline_raw, baseline_top3, baseline_ms = observe(doc)
            observed_ms = (perf_counter() - start)*1000
            check_picks(baseline, rows, [None]*len(rows))
            rows = enforce_observed_roles(rows)
            exact = [field if allowed(row, field) else None for row, field in zip(rows, exact, strict=True)]
            neural = neural_maps(rows, infer_single(model, build(rows, targets=False)))
            keys, _, features = matrix(rows)
            scores = maps(keys, exact_model.predict_proba(features)[:, 1], len(rows))
            exact = structural_anchors(rows, exact, neural, scores)
            options = local_options(rows, neural, scores)
            result = relation_recovery(rows, direct_decisions(rows, options, 0., exact), neural, scores)
            targets = review_targets(rows, result, exact, neural, scores)
            check_picks(result, rows, exact)
            local_ms = (perf_counter()-start)*1000
            top3 = [list(dict.fromkeys(([pick] if pick else []) + [f for f, _ in sorted(
                neural[i].items(), key=lambda item: (-item[1], item[0])) if allowed(rows[i], f)]))[:3]
                    for i, pick in enumerate(result)]
            for name in plan['protocol']['request_stage_order']:
                _, _, wire, _, _ = build_job(rows, list(range(len(rows))), doc['source_sha256'], name)
                _, _, reserve = bound(ENDPOINT, wire)
                require(wire['max_tokens'] == 650 and len(canonical(wire)) <= 24000, 'unapproved wire size')
                allowed_requests.append({'source_sha256': doc['source_sha256'], 'model': name,
                                         'request_sha256': request_sha(ENDPOINT, wire), 'reserve_usd': str(reserve)})
            store(work / f'{index:03}.json', {'source_sha256': doc['source_sha256'], 'rows': rows, 'exact': exact,
                  'baseline': baseline, 'baseline_raw': baseline_raw, 'baseline_top3': baseline_top3,
                  'local': result, 'local_top3': top3, 'neural': neural, 'scores': scores, 'targets': targets,
                  'baseline_ms': baseline_ms, 'observed_ms': observed_ms, 'local_ms': local_ms})
            print(f'LOCAL {index+1}/100 review={int(bool(targets))} calls=0 reserve_usd=0', flush=True)
    store(output / 'direct-allowlist.json', {'preregistration_sha256': PREREG, 'requests': allowed_requests})
    memory = process.memory_info()
    store(output / 'local-runtime.json', {'load_ms': load_ms, 'cpu_seconds': process_time()-cpu_start,
          'peak_rss_bytes': getattr(memory, 'peak_wset', memory.rss), 'python': sys.version,
          'torch': torch.__version__, 'cpu_threads': torch.get_num_threads()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'local'))
    parser.add_argument('archive', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    archive, output = args.archive.resolve(strict=True), args.output.resolve()
    require(output.parent == REG, 'output must be under the local research artifact directory')
    os.environ.pop('UPSTAGE_API_KEY', None)
    sys.addaudithook(offline)
    plan, checkpoint, verifier = verify(archive)
    runtime(archive)
    if args.action == 'prepare':
        output.mkdir()
        store(output / 'identity.json', {'preregistration_sha256': PREREG, 'runner_sha256': digest(Path(__file__))})
        prepare(plan, output)
        print('INPUT 100/100 frozen CSV verified; calls=0 reserve_usd=0', flush=True)
    else:
        local(plan, output, checkpoint, verifier)


if __name__ == '__main__':
    main()

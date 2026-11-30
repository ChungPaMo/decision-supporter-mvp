"""Capture the fixed original workbooks through the real API and a disposable PostgreSQL database."""
import argparse
import json
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.config import get_settings
from app.datasets import get_dataset_engine
from app.db import get_engine
from app.ingest import workbook_reference
from app.main import app
from build_workbook_db_gold import load_fixture
from verify_live_mapping_corpus import request, score_direct
from verify_live_mapping_corpus import elapsed_summary
from verify_midterm_corpus import INBOX, verify_inbox


def classify_and_match(client, files):
    documents, candidates, timings = [], [], []
    for offset in range(0, len(files), 25):
        group = files[offset:offset + 25]
        kinds = request(client, 'POST', '/classifications/documents', files=[('files', pair) for pair in group])['results']
        for (name, raw), kind in zip(group, kinds, strict=True):
            documents.append({'file': name, 'category': kind['category']})
            started = perf_counter()
            reply = request(client, 'POST', '/ingest/db-match', files={'file': (name, raw)},
                            data={'category': kind['category'], 'external_review': 'false', 'match_id': str(uuid4())})
            timings.append(perf_counter() - started)
            for row in reply['results']:
                candidates.append({'file': name, **row})
        print('Matched workbooks:', offset + len(group), flush=True)
    return documents, candidates, elapsed_summary(timings)


def register(client, candidates, files):
    for entity in ('product', 'material', 'bom', 'inventory', 'capacity', 'routing', 'monthly_demand', 'workbook_reference'):
        for row in candidates:
            if row['status'] != 'MATCHED' or row['entity'] != entity:
                continue
            data = {'entity': entity, 'source_type': 'SYNTHETIC', 'source_note': 'Frozen original database verification',
                    'column_overrides': json.dumps(row['overrides'])}
            if row['table_selection']:
                data['table_selection'] = json.dumps(row['table_selection'])
            name = row['file']
            batch = request(client, 'POST', '/batches', expected=201, data=data, files={'file': (name, files[name])})
            row['batch'] = {key: batch[key] for key in ('batch_id', 'status', 'file', 'approved_record_count')}
            row['validation'] = batch['validation']
            if batch['status'] != 'READY_FOR_APPROVAL':
                continue
            approved = request(client, 'POST', f"/batches/{batch['batch_id']}/approve", json={
                'approved_by': 'BENCHMARK', 'expected_result_digest': batch['result_digest'],
                'expected_source_sha256': batch['file']['sha256']})
            row['batch'].update(status=approved['status'], approved_record_count=approved['approved_record_count'])
        print('Registered entity:', entity, flush=True)


def stored_rows(dataset):
    tables = ('workbook_reference_record', 'product', 'material', 'bom_header', 'bom_line', 'inventory', 'monthly_demand')
    with get_dataset_engine(dataset).connect() as connection:
        return {table: [dict(row) for row in connection.execute(text(f'SELECT * FROM {table}')).mappings()]
                for table in tables}


def probe_learned_anchor(client, fixture):
    """Show that preview, explicit approval and SQL agree with a single rule lookup withheld."""
    from collections import Counter

    probe_scope = 'UPLOAD-' + uuid4().hex.upper()
    client.params = {}
    request(client, 'POST', '/datasets', expected=201, json={'dataset_id': probe_scope,
        'dataset_name': 'Workbook model recovery verification', 'description': 'Frozen workbook and isolated learned probe',
        'source_type': 'SYNTHETIC'})
    client.params = {'dataset_id': probe_scope}
    index = next(i for i, key in enumerate(fixture['keys']) if key[0] == 'BOM_2027-01.xlsx' and key[1] == 'workbook_reference')
    name, entity, _, area = fixture['keys'][index]
    raw = (INBOX / name).read_bytes()
    aliases = workbook_reference.aliases

    def withheld(profile):
        return {alias: field for alias, field in aliases(profile).items() if field != 'level'}

    with patch.object(workbook_reference, 'aliases', withheld):
        options = {'entity': entity, 'table_selection': json.dumps(area)}
        files = {'file': (name, raw)}
        timings = []
        for _ in range(12):
            started = perf_counter()
            result = request(client, 'POST', '/ingest/db-match', files=files, data=options)['results'][0]
            timings.append(perf_counter()-started)
        fields = result['preview']['sheets'][0]['mapping']
        learned, = [field for field in fields if field['method'] == 'SUPERVISED_MODEL' and field['review_required']]
        assert learned['field'] == 'level' and result['status'] == 'MATCHED'
        batch = request(client, 'POST', '/batches', expected=201, files=files,
                        data={**options, 'source_type':'SYNTHETIC', 'source_note':'Learned model probe'})
        assert batch['status'] == 'READY_FOR_APPROVAL'
        base = f"/batches/{batch['batch_id']}"
        assert request(client, 'GET', base + '/workbook-records')['total'] == 0
        approval = {'approved_by':'BENCHMARK','expected_result_digest':batch['result_digest'],
                    'expected_source_sha256':batch['file']['sha256']}
        assert client.post(base + '/approve', json={**approval, 'expected_source_sha256':'0'*64}).status_code == 409
        assert request(client, 'GET', base + '/workbook-records')['total'] == 0
        assert request(client, 'POST', base + '/approve', json=approval)['status'] == 'APPROVED'

    actual = stored_rows(probe_scope)['workbook_reference_record']
    want = Counter((row['row'], json.dumps(row['values'], sort_keys=True), json.dumps(row['periods'], sort_keys=True))
                   for row in fixture['candidates'][index]['rows'])
    got = Counter((row['source_row'], json.dumps(row['values_json'], sort_keys=True), json.dumps(row['periods'], sort_keys=True))
                  for row in actual)
    assert got == want and {row['source_sheet'] for row in actual} == {area['sheet']}
    return {'file':name, 'field':learned['field'], 'col':learned['col'], 'exact_approved_rows':len(actual),
            'timing':elapsed_summary(timings), 'model_sha256':result['preview']['file']['meta']['reference_learning']['model_sha256']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('keys', type=Path, help='Frozen evaluation manifest, or previous benchmark file with ordered keys')
    parser.add_argument('output', type=Path)
    parser.add_argument('--catalog', type=Path, help='Legacy frozen column annotations for optional direct metric')
    parser.add_argument('--probe-learned', action='store_true', help='Exercise the learned path using an unchanged workbook.')
    parser.add_argument('--match-only', action='store_true', help='Measure matching latency without staging or approving batches.')
    args = parser.parse_args()
    cfg = get_settings()
    url = make_url(cfg.database_url)
    if not (url.host == '127.0.0.1' and url.database == 'mapping_gold_e2e' and url.port not in (None, 5432, 55433)
            and cfg.persistence == 'postgres' and not cfg.upstage_api_enabled and not args.output.exists()):
        parser.error('Use a disposable loopback mapping_gold_e2e database, disable Solar and choose a fresh output path.')
    with get_engine().connect() as connection:
        if connection.scalar(text('SELECT current_database()')) != 'mapping_gold_e2e':
            parser.error('Database identity differs.')
    fixture = load_fixture(args.keys)
    keys = fixture['keys']
    hashes = verify_inbox()
    names = list(dict.fromkeys(item[0] for item in keys))
    assert len(keys) == 590 and set(names) == set(hashes)
    files = {name: (INBOX / name).read_bytes() for name in names}
    dataset = 'UPLOAD-' + uuid4().hex.upper()
    with TestClient(app) as client:
        request(client, 'POST', '/datasets', expected=201, json={'dataset_id': dataset,
            'dataset_name': 'Fixed workbook database regression', 'description': 'Frozen source data verification',
            'source_type': 'SYNTHETIC'})
        client.params = {'dataset_id': dataset}
        documents, candidates, timing = classify_and_match(client, list(files.items()))
        actual_keys = [[row['file'], row['entity'], row['section'], row['table_selection']] for row in candidates]
        assert actual_keys == keys, 'Candidate geometry or order differs from the frozen denominator'
        annotations = load_fixture(args.catalog)['data'] if args.catalog else fixture.get('documents')
        direct = None
        if annotations:
            direct, _ = score_direct(client, annotations, {})
        if not args.match_only:
            register(client, candidates, files)
        probe = probe_learned_anchor(client, fixture) if args.probe_learned else None
    result = {'dataset': dataset, 'documents': documents, 'direct': direct, 'candidates': candidates,
              'stored': stored_rows(dataset), 'match_timing': timing}
    if probe:
        print('Verified learned preview and explicit approval:', probe, flush=True)
        result['learned_probe'] = probe
    with args.output.open('x', encoding='utf8') as output:
        json.dump(result, output, ensure_ascii=False, default=str, separators=(',', ':'))
    print('Wrote captured PostgreSQL rows:', {table: len(rows) for table, rows in result['stored'].items()}, flush=True)


if __name__ == '__main__':
    main()

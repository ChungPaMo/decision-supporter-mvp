"""Capture the fixed original workbooks through the real API and a disposable PostgreSQL database."""
import argparse
import json
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.config import get_settings
from app.datasets import get_dataset_engine
from app.db import get_engine
from app.main import app
from build_workbook_db_gold import load_fixture
from verify_live_mapping_corpus import request, score_direct
from verify_midterm_corpus import INBOX, verify_inbox


def classify_and_match(client, files):
    documents, candidates = [], []
    for offset in range(0, len(files), 25):
        group = files[offset:offset + 25]
        kinds = request(client, 'POST', '/classifications/documents', files=[('files', pair) for pair in group])['results']
        for (name, raw), kind in zip(group, kinds, strict=True):
            documents.append({'file': name, 'category': kind['category']})
            reply = request(client, 'POST', '/ingest/db-match', files={'file': (name, raw)},
                            data={'category': kind['category'], 'external_review': 'false', 'match_id': str(uuid4())})
            for row in reply['results']:
                candidates.append({'file': name, **row})
        print('Matched workbooks:', offset + len(group), flush=True)
    return documents, candidates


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('keys', type=Path, help='Frozen evaluation manifest, or previous benchmark file with ordered keys')
    parser.add_argument('output', type=Path)
    parser.add_argument('--catalog', type=Path, help='Legacy frozen column annotations for optional direct metric')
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
        documents, candidates = classify_and_match(client, list(files.items()))
        actual_keys = [[row['file'], row['entity'], row['section'], row['table_selection']] for row in candidates]
        assert actual_keys == keys, 'Candidate geometry or order differs from the frozen denominator'
        annotations = load_fixture(args.catalog)['data'] if args.catalog else fixture.get('documents')
        direct = None
        if annotations:
            direct, _ = score_direct(client, annotations, {})
        register(client, candidates, files)
    result = {'dataset': dataset, 'documents': documents, 'direct': direct, 'candidates': candidates, 'stored': stored_rows(dataset)}
    with args.output.open('x', encoding='utf8') as output:
        json.dump(result, output, ensure_ascii=False, default=str, separators=(',', ':'))
    print('Wrote captured PostgreSQL rows:', {table: len(rows) for table, rows in result['stored'].items()}, flush=True)


if __name__ == '__main__':
    main()

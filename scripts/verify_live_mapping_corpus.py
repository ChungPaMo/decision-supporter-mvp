"""Evaluate the fixed XLSX corpus through a running API, using a fresh synthetic dataset."""
import argparse
from collections import Counter
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sqlite3
from time import perf_counter
from uuid import uuid4

import httpx

from app.config import Settings
from app.ingest.mapping import VALIDATED_ROWS
from contracts.interfaces.xlsx import XlsxTableSelection
from evaluate_workbook_reference_mapping import catalog, reference_results
from verify_midterm_corpus import INBOX


def request(client, method, path, *, expected=200, **kwargs):
    response = client.request(method, path, **kwargs)
    if response.status_code != expected:
        detail = response.json().get('detail', {})
        code = detail.get('code', '') if isinstance(detail, dict) else ''
        raise RuntimeError(f'{path}: HTTP {response.status_code} {code}')
    return response.json()


def charge_snapshot(path):
    if path is None:
        return {}
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as connection:
        return {row[0]: row[1:] for row in connection.execute(
            'SELECT request_id, model, charged, input_tokens, output_tokens, outcome FROM solar_usage')}


def elapsed_summary(times):
    ordered = sorted(times)
    return {f'p{p}_ms': round(1000 * ordered[math.ceil(len(ordered) * p / 100) - 1], 1) for p in (50, 95)}


def score_direct(client, docs, selections):
    counts = Counter()
    reused = 0
    for doc in docs:
        entity = 'bom' if doc['category'] == 'BOM' else 'inventory' if doc['template'] in (
            'erp_kr_stock', 'erp_stock_kurbel') else None
        if entity is None:
            continue
        raw = (INBOX / doc['file']).read_bytes()
        for table in doc['tables']:
            span = XlsxTableSelection(source_sha256=doc['sha256'], **{
                k: v for k, v in table['range'].items() if k in XlsxTableSelection.model_fields})
            mapping = selections.get((entity, span.model_dump_json()))
            if mapping is None or not mapping.get('ai_review'):
                # Reproduce the fixed direct protocol when the live automatic route did not call Solar.
                mapping = request(client, 'POST', '/ingest/mapping-suggestions',
                                  files={'file': (doc['file'], raw)},
                                  data={'entity': entity, 'table_selection': span.model_dump_json()})
            else:
                reused += 1
            observed = {col['col']: col['suggestions'][0]['target_field'] if col['suggestions'] else None
                        for col in mapping['sheets'][0]['suggestions']}
            for col in table['columns']:
                expected = col['target'].split('.', 1)[1] if col['state'] == 'DIRECT' else None
                predicted = observed.get(col['col'])
                counts['direct'] += expected is not None
                counts['correct' if expected and predicted == expected else 'wrong_direct' if expected and predicted
                       else 'hold' if expected else 'overmapped' if predicted else 'protected'] += 1
    assert counts['direct'] == 283
    return dict(counts), reused


def register(client, ready):
    staged, approved = Counter(), Counter()
    # Provisioned masters must precede their dependents. Within each entity keep the application's file order.
    order = ('product', 'material', 'bom', 'inventory', 'capacity', 'routing', 'monthly_demand', 'workbook_reference')
    for entity in order:
        for filename, raw, row in ready:
            if row['entity'] != entity:
                continue
            data = {'entity': entity, 'source_type': 'SYNTHETIC', 'source_note': 'Frozen f874ddeb mapping benchmark',
                    'column_overrides': json.dumps(row['overrides'])}
            if row['table_selection']:
                data['table_selection'] = json.dumps(row['table_selection'])
            batch = request(client, 'POST', '/batches', expected=201, data=data, files={'file': (filename, raw)})
            staged[batch['status']] += 1
            if batch['status'] != 'READY_FOR_APPROVAL':
                continue
            assert batch['file']['sha256'] == sha256(raw).hexdigest()
            result = request(client, 'POST', f"/batches/{batch['batch_id']}/approve", json={
                'approved_by': 'BENCHMARK', 'expected_result_digest': batch['result_digest'],
                'expected_source_sha256': batch['file']['sha256']})
            assert result['status'] == 'APPROVED'
            approved[entity] += 1
    return dict(staged), dict(approved)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('rules', 'local', 'solar'))
    parser.add_argument('url')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    assert re.fullmatch(r'http://127\.0\.0\.1:\d+', args.url)
    assert not args.output.exists()
    docs, catalog_sha = catalog()
    ledger = Settings().upstage_cost_ledger if args.mode == 'solar' else None
    if args.mode == 'solar' and (ledger is None or not ledger.is_absolute() or not ledger.is_file()):
        parser.error('Solar mode requires the existing, initialized runtime cost ledger.')
    initial = charge_snapshot(ledger)
    dataset = 'UPLOAD-' + uuid4().hex.upper()
    counts, reviews, timing, keys, selections, ready = Counter(), Counter(), [], [], {}, []
    with httpx.Client(base_url=args.url, trust_env=False, timeout=260) as client:
        request(client, 'POST', '/datasets', expected=201, json={'dataset_id': dataset,
                'dataset_name': f'Frozen XLSX mapping benchmark ({args.mode})',
                'description': 'Isolated synthetic regression', 'source_type': 'SYNTHETIC'})
        client.params = {'dataset_id': dataset}
        for offset in range(0, len(docs), 25):
            group = [(doc, (INBOX / doc['file']).read_bytes()) for doc in docs[offset:offset + 25]]
            classifications = request(client, 'POST', '/classifications/documents',
                                      files=[('files', (doc['file'], raw)) for doc, raw in group])['results']
            for (doc, raw), category in zip(group, classifications, strict=True):
                assert category['category'] == doc['category']
                started = perf_counter()
                result = request(client, 'POST', '/ingest/db-match', files={'file': (doc['file'], raw)},
                                 data={'category': category['category'], 'match_id': str(uuid4()),
                                       'external_review': str(args.mode == 'solar').lower()})
                timing.append(perf_counter() - started)
                assert result['source_sha256'] == doc['sha256']
                for row in result['results']:
                    keys.append([doc['file'], row['entity'], row['section'], row['table_selection']])
                    counts[row['status']] += 1
                    if row['status'] == 'MATCHED':
                        ready.append((doc['file'], raw, row))
                        meta = row['preview']['file']['meta']
                        counts['partial'] += bool(meta.get('reference_partial') or VALIDATED_ROWS in row['overrides'])
                    if (mapping := row.get('mapping')) and row['table_selection']:
                        area = XlsxTableSelection.model_validate(row['table_selection'])
                        selections[row['entity'], area.model_dump_json()] = mapping
                        if audit := mapping.get('ai_review'):
                            reviews[audit['status']] += 1
                            reviews['changed_columns'] += audit.get('changed_columns', 0)
            print(args.mode, 'processed', offset + len(group), flush=True)
        assert len(keys) == 590
        direct, live_scored = score_direct(client, docs, selections)
        staged, approved = register(client, ready)
        assert request(client, 'GET', '/batches?status=APPROVED')['total'] == sum(approved.values())
    cost = {}
    for rid, (model, charged, inputs, outputs, state) in charge_snapshot(ledger).items():
        if rid in initial:
            continue
        bucket = cost.setdefault(model, Counter())
        bucket['calls'] += 1
        bucket['received'] += state == 'RECEIVED'
        bucket['charged_nanos'] += charged
        bucket['input_tokens'] += inputs or 0
        bucket['output_tokens'] += outputs or 0
    profiles, _ = reference_results(docs)
    extended = sum(profiles.values(), Counter())
    assert extended['direct'] == 2903
    result = dict(mode=args.mode, dataset=dataset, catalog_sha256=catalog_sha, keys=keys, statuses=dict(counts),
                  timing=elapsed_summary(timing), direct=direct, automatic_external_reviews=dict(reviews),
                  direct_ranges_with_automatic_review=live_scored, expanded=dict(extended),
                  registered=staged, approved=approved, paid=cost)
    with args.output.open('x', encoding='utf8') as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
    print(args.mode, dict(counts), direct, staged, approved, result['timing'],
          {model: str(Decimal(stats['charged_nanos']) / 10**9) for model, stats in cost.items()}, flush=True)


if __name__ == '__main__':
    main()

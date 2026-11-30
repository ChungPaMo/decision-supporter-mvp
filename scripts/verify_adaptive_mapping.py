"""Exercise authenticated memory with an isolated PostgreSQL database and the fixed corpus."""
import argparse
from base64 import urlsafe_b64encode
from collections import Counter
from hashlib import sha256
from hmac import new as hmac_new
import json
from pathlib import Path
from time import perf_counter, time
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from app.config import Settings
from app.db import get_engine
from app.ingest.adaptive_identity import AUDIENCE, HEADER
from app.ingest.adaptive_mapping import HISTORY_METHOD, SIMILAR_METHOD
from app.main import app
from evaluate_workbook_reference_mapping import catalog
from verify_live_mapping_corpus import elapsed_summary, register, request, score_direct
from verify_midterm_corpus import INBOX


class Gateway(httpx.Auth):
    def __init__(self, key, org, roles=('MEMBER', 'APPROVER', 'MANAGER')):
        self.key, self.org, self.roles = key, org, roles

    def auth_flow(self, req):
        now = int(time())
        claims = {'aud': AUDIENCE, 'org': self.org, 'sub': 'test-reviewer', 'roles': list(self.roles),
                  'iat': now, 'exp': now + 90}
        payload = urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
        signature = hmac_new(self.key, ('chungpamo-v1.' + payload).encode(), sha256).hexdigest()
        req.headers[HEADER] = payload + '.' + signature
        yield req


def create_workspace(client):
    dataset = 'UPLOAD-' + uuid4().hex.upper()
    request(client, 'POST', '/datasets', expected=201, json={'dataset_id': dataset,
        'dataset_name': 'Adaptive mapping isolated test', 'description': 'Explicit synthetic validation'})
    client.params = {'dataset_id': dataset}
    return dataset


def methods(reply):
    return [candidate['method'] for sheet in reply['sheets'] for column in sheet['suggestions']
            for candidate in column['suggestions']]


def exercise_feedback(client, key):
    client.auth = Gateway(key, 'fixture-A')
    first = create_workspace(client)
    initial = b'Internal sku,Private title,Unit\nPR-001,One,EA\n'
    updated = b'Internal sku,Private title,Unit\nPR-002,Two,EA\n'

    def mapping(raw):
        return request(client, 'POST', '/ingest/mapping-suggestions', data={'entity': 'product'},
                       files={'file': ('synthetic.csv', raw)})

    assert HISTORY_METHOD not in methods(mapping(initial))
    data = {'entity': 'product', 'source_type': 'SYNTHETIC', 'source_note': 'Isolated feedback test'}
    batch = request(client, 'POST', '/batches', expected=201, data=data, files={'file': ('synthetic.csv', initial)})
    assert batch['status'] == 'MAPPING_HOLD'
    batch = request(client, 'POST', f"/batches/{batch['batch_id']}/revalidate", json={'expected_version': batch['version'],
                    'column_overrides': {'product_id':'A','product_name':'B','base_unit':'C'}})
    assert batch['status'] == 'READY_FOR_APPROVAL'
    second = create_workspace(client)
    assert HISTORY_METHOD not in methods(mapping(updated))
    client.params = {'dataset_id': first}
    target = f"/batches/{batch['batch_id']}/approve"
    approval = {'approved_by':'untrusted-form-value','expected_result_digest':batch['result_digest'],
                'expected_source_sha256':batch['file']['sha256']}
    client.auth = Gateway(key, 'fixture-A', ('MEMBER',))
    assert client.post(target, json=approval).status_code == 403
    client.auth = Gateway(key, 'fixture-A')
    assert request(client, 'POST', target, json=approval)['approved_by'] == 'test-reviewer'
    client.params = {'dataset_id': second}
    result = mapping(updated)
    assert HISTORY_METHOD in methods(result) and result['persisted'] is False
    assert request(client, 'GET', '/batches')['total'] == 0
    saved, = request(client, 'GET', '/ingest/mapping-memory')['items']
    with get_engine().connect() as connection:
        events = dict(connection.execute(text('''SELECT kind, evidence FROM public.adaptive_mapping_event
            WHERE dataset_id=:dataset AND source_sha256=:sha'''),
            {'dataset': first, 'sha': batch['file']['sha256']}).all())
    assert set(events) == {'RECOMMENDED', 'STAGED', 'REVALIDATED', 'APPROVED'}
    assert events['APPROVED']['initial_recommendation'] == events['RECOMMENDED']
    assert events['APPROVED']['user_overrides'] == {'product_id':'A','product_name':'B','base_unit':'C'}
    assert {tuple(column) for column in events['APPROVED']['confirmed_corrections']} == {(0, 'product_id'), (1, 'product_name')}
    try:
        with get_engine().begin() as connection:
            connection.execute(text('UPDATE public.adaptive_mapping_event SET evidence=evidence WHERE event_id=:event'),
                               {'event': saved['event_id']})
    except DBAPIError as error:
        assert 'append-only' in str(error.orig).lower()
    else:
        raise AssertionError('Approval evidence must be immutable')
    client.auth = Gateway(key, 'fixture-B')
    assert client.get('/ingest/mapping-memory').status_code == 404
    assert client.get('/batches').status_code == 404
    assert client.post('/datasets', json={'dataset_id': first, 'dataset_name': 'Other owner',
                       'description': 'Ownership check'}).status_code == 404
    create_workspace(client)
    assert HISTORY_METHOD not in methods(mapping(updated))
    assert request(client, 'GET', '/ingest/mapping-memory')['items'] == []
    disable = f"/ingest/mapping-memory/{saved['event_id']}/disable"
    assert client.post(disable, json={'reason': 'Other org'}).status_code == 404
    client.auth = Gateway(key, 'fixture-A')
    client.params = {'dataset_id': second}
    assert request(client, 'POST', disable, json={'reason':'Test invalidation'})['active'] is False
    assert HISTORY_METHOD not in methods(mapping(updated))
    client.params = {'dataset_id': first}
    assert request(client, 'GET', f"/batches/{batch['batch_id']}")['status'] == 'APPROVED'
    print('Feedback, changed values, cross-organization rejection, and invalidation verified', flush=True)


def corpus_pass(client, docs):
    times, keys, ready, evidence = [], [], [], Counter()
    for offset in range(0, len(docs), 25):
        group = [(doc, (INBOX / doc['file']).read_bytes()) for doc in docs[offset:offset + 25]]
        categories = request(client, 'POST', '/classifications/documents',
                      files=[('files', (doc['file'], raw)) for doc, raw in group])['results']
        for (doc, raw), category in zip(group, categories, strict=True):
            started = perf_counter()
            result = request(client, 'POST', '/ingest/db-match', data={'category':category['category'],
                             'match_id':str(uuid4()), 'external_review':'false'}, files={'file':(doc['file'], raw)})
            times.append(perf_counter() - started)
            assert result['source_sha256'] == doc['sha256']
            for row in result['results']:
                keys.append([doc['file'], row['entity'], row['section'], row['table_selection']])
                evidence[row['status']] += 1
                if row['status'] == 'MATCHED':
                    ready.append((doc['file'], raw, row))
                for method in methods(row['mapping']) if row['mapping'] else ():
                    if method in (HISTORY_METHOD, SIMILAR_METHOD):
                        evidence[method] += 1
        print('Corpus', offset + len(group), 'matches', evidence['MATCHED'], 'history', evidence[HISTORY_METHOD], flush=True)
    assert len(keys) == 590
    direct, _ = score_direct(client, docs, {})
    return keys, ready, {'match_statuses':dict(evidence), 'direct':direct, 'timing':elapsed_summary(times)}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('output', type=Path)
    ap.add_argument('--fixture-only', action='store_true')
    args = ap.parse_args()
    assert not args.output.exists()
    cfg = Settings()
    url = make_url(cfg.database_url)
    assert url.host == '127.0.0.1' and url.database == 'adaptive_e2e' and url.port != 55433
    assert cfg.adaptive_mapping_enabled and cfg.persistence == 'postgres' and not cfg.upstage_api_enabled
    key = cfg.adaptive_mapping_assertion_secret.get_secret_value().encode()
    with get_engine().connect() as conn:
        assert conn.scalar(text('SELECT current_database()')) == 'adaptive_e2e'
        assert conn.scalar(text('SELECT version_num FROM public.alembic_version')) == '0012'
        assert not conn.scalar(text('SELECT count(*) FROM public.adaptive_workspace'))
    with TestClient(app) as client:
        assert client.get('/datasets').status_code == 401
        exercise_feedback(client, key)
        result = {'feedback': 'PASS'}
        if not args.fixture_only:
            docs, catalog_sha = catalog()
            client.auth = Gateway(key, 'corpus-org')
            first_scope = create_workspace(client)
            keys, ready, first = corpus_pass(client, docs)
            staged, approved = register(client, ready)
            second_scope = create_workspace(client)
            repeated_keys, _, repeated = corpus_pass(client, docs)
            assert keys == repeated_keys
            assert request(client, 'GET', '/batches')['total'] == 0
            result.update(first_scope=first_scope, repeated_scope=second_scope, catalog_sha=catalog_sha,
                          first=first, repeated=repeated, registered=staged, approved=approved)
    with args.output.open('x', encoding='utf8') as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()

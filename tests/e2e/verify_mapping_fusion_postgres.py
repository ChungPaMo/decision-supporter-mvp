"""Run mapping MVP SQL and browser probes in PostgreSQL outer transactions that always roll back."""
# ruff: noqa: E402 -- Repository paths are bootstrapped before importing the app.
import argparse
from contextlib import contextmanager
import csv
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from threading import RLock, Thread
from time import perf_counter, sleep

import httpx
from dotenv import dotenv_values
from fastapi import Depends
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
import uvicorn


ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'backend'), str(ROOT / 'modules/planning_engine'),
                str(ROOT / 'modules/file_classifier/src')]

from app.api import batches, ingest_assistance
from app.batches.service import BatchService
from app.batches.sql_repository import SqlBatchRepository
from app.config import Settings, get_settings
from app.dataset_schema_v3 import CORE_TABLES
from app.datasets import schema_for
from app.db import get_engine
from app.main import app, configure_cors
from scripts.verify_test_db import DATABASE, ROLE, SENTINEL, validate_test_url


DATASET = 'CHUNGPAMO-2027'
LEGACY = 'TISSUE-LEGACY'
SCHEMA = schema_for(DATASET)
API = 'http://127.0.0.1:8027'
WEB = 'http://127.0.0.1:5177'
EXAMPLES = ROOT / 'contracts/examples'


def require(test, message):
    if not test:
        raise RuntimeError(message)


def config_url():
    for path in (ROOT / '.env.regression.local', ROOT / 'backend/.env.regression.local'):
        if value := dotenv_values(path).get('TEST_DATABASE_URL'):
            return validate_test_url(value)
    raise RuntimeError('Dedicated regression URL unavailable')


def container_check():
    row, = json.loads(subprocess.check_output(['docker', 'inspect', 'chungpamo-monorepo-db'], encoding='utf8'))
    require(row['Name'] == '/chungpamo-monorepo-db'
            and row['Config']['Labels']['com.docker.compose.project'] == 'chungpamo-monorepo'
            and row['Config']['Image'] == 'postgres:16.6' and row['State']['Health']['Status'] == 'healthy'
            and row['HostConfig']['PortBindings']['5432/tcp'] == [{'HostIp': '127.0.0.1', 'HostPort': '55433'}]
            and set(row['NetworkSettings']['Networks']) == {'chungpamo-monorepo-net'}
            and {m['Name'] for m in row['Mounts'] if m['Type'] == 'volume'} == {'chungpamo-monorepo-pgdata'},
            'Dedicated container identity mismatch')


def snapshot(c, *, read_only):
    identity = c.execute(text("""SELECT current_database(), current_user, current_setting('transaction_read_only'),
        has_database_privilege(current_user, 'chungpamo', 'CONNECT'),
        (SELECT rolsuper OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname=current_user),
        (SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid())""")).one()
    require(tuple(identity) == (DATABASE, ROLE, 'on' if read_only else 'off', False, False, 0),
            'Unexpected DB identity, role, transaction mode or active session')
    require(c.execute(text('SELECT purpose FROM public.regression_test_sentinel')).scalars().all() == [SENTINEL],
            'Invalid regression sentinel')
    require(c.execute(text('SELECT version_num FROM public.alembic_version')).scalar_one() == '0010',
            'Expected already migrated revision 0010')
    require(c.execute(text("""SELECT nspname FROM pg_namespace
        WHERE nspname NOT LIKE 'pg_%' AND nspname<>'information_schema' ORDER BY nspname""")).scalars().all()
            == [SCHEMA, 'public'], 'Unexpected database schemas')
    require(c.execute(text("""SELECT dataset_id,schema_name FROM public.dataset
        WHERE status='ACTIVE' ORDER BY dataset_id""")).all() == [(DATASET, SCHEMA), (LEGACY, 'public')], 'Wrong dataset registry')
    state = {}
    for schema in ('public', SCHEMA):
        tables = set(c.execute(text('SELECT tablename FROM pg_tables WHERE schemaname=:s'), {'s': schema}).scalars())
        expected = set(CORE_TABLES) | ({'dataset', 'alembic_version', 'regression_test_sentinel'} if schema == 'public' else set())
        require(tables == expected, 'Unexpected regression tables')
        names = c.dialect.identifier_preparer
        for table in tables:
            qualified = '.'.join(map(names.quote_identifier, (schema, table)))
            rows = c.execute(text(f'SELECT md5(coalesce(string_agg(to_jsonb(t)::text,chr(10) ORDER BY to_jsonb(t)::text),\'\')), '
                                  f'count(*) FROM {qualified} AS t')).one()
            require(not rows[1] or table in {'unit', 'dataset', 'regression_test_sentinel', 'alembic_version'},
                    'Unexpected existing data. Regression write refused')
            state[qualified] = tuple(rows)
    return state


def await_session_close(c, application_name):
    for _ in range(20):
        sessions = c.execute(text('''SELECT application_name, state FROM pg_stat_activity
            WHERE datname=current_database() AND pid<>pg_backend_pid()''')).all()
        c.rollback()
        if not sessions:
            return
        require(all(row.application_name == application_name and row.state == 'idle' for row in sessions),
                'Unexpected session after the mapping probe')
        sleep(.05)
    raise RuntimeError('The probe SQL sessions did not close')


class RollbackEngine:
    """Reuse the SQL repository through request savepoints without committing the outer transaction."""

    def __init__(self, connection, dataset_id, lock):
        self.connection, self.dataset_id, self.lock = connection, dataset_id, lock

    @contextmanager
    def begin(self):
        with self.lock:
            c = self.connection
            previous = c.exec_driver_sql('SHOW search_path').scalar_one()
            with c.begin_nested():
                c.exec_driver_sql(f'SET LOCAL search_path TO "{schema_for(self.dataset_id)}",pg_catalog')
                yield c
                c.exec_driver_sql('SET CONSTRAINTS ALL IMMEDIATE')
                c.exec_driver_sql('SET CONSTRAINTS ALL DEFERRED')
                c.execute(text("SELECT set_config('search_path', :path, true)"), {'path': previous})


@contextmanager
def app_scope(engine, before, settings):
    with engine.connect() as c:
        txn = c.begin()
        old_master = ingest_assistance.get_service
        old = app.dependency_overrides.copy()
        lock = RLock()

        def service(dataset_id):
            return BatchService(SqlBatchRepository(RollbackEngine(c, dataset_id, lock)))

        def dependency(dataset_id: str = Depends(batches.dataset_context)):
            return service(dataset_id)

        try:
            require(snapshot(c, read_only=False) == before, 'Regression data changed since read-only preflight')
            require(c.execute(text('SELECT pg_try_advisory_xact_lock(202611298027)')).scalar_one(), 'Probe already running')
            app.dependency_overrides.update({batches.get_service: dependency, get_settings: lambda: settings})
            ingest_assistance.get_service = service
            yield c
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(old)
            ingest_assistance.get_service = old_master
            txn.rollback()
            print('Outer PostgreSQL transaction rolled back', flush=True)


def workbook(output, entity, header_index, label, sheet_name):
    # Existing contract sample rows, with one nonstandard label to require manual review.
    with (EXAMPLES / f'sample_{entity}.csv').open(encoding='utf-8-sig', newline='') as source:
        rows = list(csv.reader(source))
    rows[0][header_index] = label
    book = Workbook()
    book.active.title = sheet_name
    for row in rows:
        book.active.append(row)
    buffer = BytesIO()
    book.save(buffer)
    book.close()
    path = output / f'{entity}-review.xlsx'
    path.write_bytes(buffer.getvalue())
    return path


def post(client, path, data=None, files=None, *, dataset=DATASET, body=None):
    return client.post(path, params={'dataset_id': dataset}, data=data, files=files, json=body)


def register(client, file, entity, **fields):
    response = post(client, '/batches', data={'entity': entity, 'source_type': 'SYNTHETIC',
        'source_note': 'Rollback-only mapping MVP integration', **fields}, files={'file': (file.name, file.read_bytes())})
    require(response.status_code == 201, f'{entity} registration HTTP {response.status_code}')
    return response.json()


def approve(client, batch):
    response = post(client, f"/batches/{batch['batch_id']}/approve", body={'approved_by': 'MAPPING-E2E',
        'expected_result_digest': batch['result_digest'], 'expected_source_sha256': batch['file']['sha256']})
    require(response.status_code == 200 and response.json()['status'] == 'APPROVED', 'Explicit SQL approval failed')
    return response.json()


def inventory_count(client, dataset=DATASET):
    result = client.get('/inventory', params={'dataset_id': dataset})
    require(result.status_code == 200, f'Inventory list HTTP {result.status_code}')
    return result.json()['total']


def api_probe(engine, before, settings, file, bom):
    with app_scope(engine, before, settings) as c, TestClient(app) as client:
        for entity, name in [('product', 'sample_products.csv'), ('material', 'sample_materials.csv')]:
            approve(client, register(client, EXAMPLES / name, entity))
        raw = file.read_bytes()
        selection = {'source_sha256': sha256(raw).hexdigest(), 'sheet': 'Stock', 'header_row': 1, 'data_start_row': 2,
                     'data_end_row': 3, 'first_col': 1, 'last_col': 7}
        form = {'entity': 'inventory', 'table_selection': json.dumps(selection), 'use_approved_master': 'true'}
        files = {'file': (file.name, raw)}
        t = perf_counter()
        result = post(client, '/ingest/classified-mapping', data=form, files=files)
        cold_ms = (perf_counter() - t) * 1000
        require(result.status_code == 200 and result.json()['selected_entity'] == 'inventory', 'Classified mapping failed')
        local = result.json()['mapping']
        require(local['master_scope'] == DATASET and not local['persisted'] and not local['auto_approve']
                and local['sheets'][0]['suggestions'][2]['suggestions'][0]['method'] == 'EVIDENCE_FUSION_V1'
                and 'as_of_date' not in local['sheets'][0]['existing_mapping'], 'Model path was not review-only')
        bom_bytes = bom.read_bytes()
        bom_form = {'entity': 'bom', 'table_selection': json.dumps(selection | {
            'source_sha256': sha256(bom_bytes).hexdigest(), 'sheet': 'Bill', 'last_col': 14})}
        bom_reply = post(client, '/ingest/mapping-suggestions', data=bom_form, files={'file': (bom.name, bom_bytes)})
        require(bom_reply.status_code == 200 and not bom_reply.json()['persisted'], 'BOM read-only endpoint failed')
        bom_sheet = bom_reply.json()['sheets'][0]
        require('valid_from' not in bom_sheet['existing_mapping'] and any(
            candidate['method'] == 'EVIDENCE_FUSION_V1' and candidate['target_field'] == 'valid_from'
            for candidate in bom_sheet['suggestions'][5]['suggestions']), 'BOM frozen candidate was not produced')
        clock = []
        for _ in range(30):
            t = perf_counter()
            check = post(client, '/ingest/mapping-suggestions', data=form, files=files)
            clock.append((perf_counter() - t) * 1000)
            require(check.status_code == 200 and check.json() == local, 'Non-deterministic enabled API result')
        settings.ai_mapping_fusion_enabled = False
        legacy = post(client, '/ingest/mapping-suggestions', data=form, files=files)
        settings.ai_mapping_fusion_enabled = True
        require(legacy.status_code == 200 and 'EVIDENCE_FUSION_V1' not in legacy.text, 'Flag off did not restore baseline')
        wrong = post(client, '/ingest/mapping-suggestions', data=form, files=files, dataset=LEGACY)
        require(wrong.status_code == 200 and wrong.json()['master_scope'] == LEGACY
                and 'EVIDENCE_FUSION_V1' not in wrong.text, 'Cross-dataset candidate leakage')
        require(inventory_count(client) == 0, 'Recommendation unexpectedly wrote inventory')
        record = register(client, file, 'inventory')
        require(record['status'] == 'MAPPING_HOLD' and inventory_count(client) == 0, 'Missing manual mapping must HOLD')
        update = post(client, f"/batches/{record['batch_id']}/revalidate",
                      body={'expected_version': record['version'], 'column_overrides': {'as_of_date': 'C'}})
        require(update.status_code == 200 and update.json()['version'] > record['version']
                and update.json()['status'] == 'READY_FOR_APPROVAL' and inventory_count(client) == 0,
                'Manual override or validation boundary failed')
        approve(client, update.json())
        require(inventory_count(client) == 2 and inventory_count(client, LEGACY) == 0, 'Approved SQL rows/dataset mismatch')
        require(c.execute(text(f'SELECT count(*) FROM "{SCHEMA}".import_batch')).scalar_one() == 3, 'Unexpected batch count')
        memory = __import__('psutil').Process().memory_info()
        print('BOM 200 read-only; inventory 200/201/200/200, 3 batches, inventory 0→2, Legacy 0', flush=True)
        return {'cold_ms': cold_ms, 'warm_samples': len(clock), 'p50_ms': statistics.median(clock),
                'p95_ms': sorted(clock)[28], 'max_ms': max(clock),
                'peak_mib': getattr(memory, 'peak_wset', memory.rss) / (1024 ** 2)}


def wait_http(url):
    for _ in range(120):
        try:
            if httpx.get(url, timeout=.5, trust_env=False).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        sleep(.25)
    raise RuntimeError('Loopback test web server did not start')


def browser_probe(engine, before, settings, file):
    # Bind the exact ports before starting children. Refuse to attach to an unrelated existing service.
    import socket

    for port in (8027, 5177):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', port))
    with app_scope(engine, before, settings) as c:
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=8027, log_level='warning', access_log=False))
        thread = Thread(target=server.run, daemon=True)
        thread.start()
        frontend = ROOT / 'frontend'
        try:
            wait_http(API + '/openapi.json')
            with subprocess.Popen(['node', 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1', '--port', '5177',
                                   '--strictPort'], cwd=frontend, env={**os.environ, 'VITE_API_URL': API},
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as ui:
                try:
                    wait_http(WEB)
                    subprocess.run(['node', str(ROOT / 'tests/e2e/verify-mapping-fusion-browser.mjs'), str(file)],
                                   cwd=ROOT, timeout=100, check=True)
                    require(c.execute(text(f'SELECT count(*) FROM "{SCHEMA}".inventory')).scalar_one() == 2,
                            'Expected two approved rows from browser actions')
                finally:
                    ui.terminate()
        finally:
            server.should_exit = True
            thread.join(10)
            require(not thread.is_alive(), 'Browser HTTP server did not stop')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--browser', action='store_true')
    args = parser.parse_args()
    container_check()
    url = config_url()
    application_name = f'chungpamo-mapping-mvp-{os.getpid()}'
    os.environ['PGAPPNAME'] = application_name
    reader = create_engine(url, poolclass=NullPool, hide_parameters=True,
                           connect_args={'connect_timeout': 4, 'options': '-c default_transaction_read_only=on'})
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True)
    with reader.connect() as c:
        before = snapshot(c, read_only=True)
    print(f'Validated regression DB, {len(before)} table fingerprints, revision 0010, no resets', flush=True)
    args.output.mkdir(parents=True, exist_ok=True)
    file = workbook(args.output, 'inventory', 2, 'Stock date', 'Stock')
    bom = workbook(args.output, 'bom', 5, 'Effective from notice', 'Bill')
    os.environ.update(DATABASE_URL=url.render_as_string(hide_password=False), PERSISTENCE='postgres',
                      UPSTAGE_API_ENABLED='false', AI_EXTERNAL_DATA_ALLOWED='false')
    get_engine.cache_clear()
    app_engine = get_engine()  # Avoid concurrent cold initialization of the lru_cache when the page loads.
    settings = Settings(_env_file=None, ai_mapping_fusion_enabled=True, ai_mapping_fusion_datasets=[DATASET],
                        ai_mapping_fusion_model_dir=args.models.resolve(), ai_mapping_fusion_solar_enabled=False,
                        cors_allow_origins=WEB)
    if args.browser:
        configure_cors(app, settings)
    result = {}
    try:
        result.update(api_probe(engine, before, settings, file, bom))
        if args.browser:
            browser_probe(engine, before, settings, file)
            result['browser'] = 'passed'
    finally:
        app_engine.dispose()
        get_engine.cache_clear()
        engine.dispose()
        with reader.connect() as c:
            await_session_close(c, application_name)
            require(snapshot(c, read_only=True) == before, 'Database fingerprints changed')
        reader.dispose()
        print(f'{len(before)} SQL table fingerprints unchanged; rollback verified', flush=True)
    print(json.dumps(result, sort_keys=True), flush=True)


if __name__ == '__main__':
    main()

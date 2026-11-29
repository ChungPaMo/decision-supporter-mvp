"""Start a loopback-only disposable PostgreSQL and run the real midterm demo."""
import argparse
from contextlib import ExitStack, contextmanager
import csv
from hashlib import sha256
from itertools import islice
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import socket
import subprocess
import sys
from time import monotonic, sleep

import httpx
from openpyxl import Workbook
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL


ROOT = Path(__file__).resolve().parents[2]
API = 'http://127.0.0.1:8028'
WEB = 'http://127.0.0.1:5178'
IMAGE = 'postgres:16.6'
DATABASE = 'chungpamo_midterm_regression'
ROLE = 'chungpamo_midterm_runner'
ADMIN = 'chungpamo_midterm_admin'
DATASET = 'CHUNGPAMO-2027'
PGDATA = '/var/lib/postgresql/data'
MODEL_SHA = {
    'robust.pt': '722e4e62b8b02ba4b4dd5adb3a8e1c707b1097104623ccd818340c76e7c1f681',
    'exact-relations.joblib': 'e82835cc2ed43b5ad18c4f71a3946aedf486deb5ab6df250658b03272445f4d0',
}


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def docker(*args, env=None):
    result = subprocess.run(['docker', *args], check=False, capture_output=True, env=env, timeout=35, text=True)
    require(result.returncode == 0, f'Docker {args[0]} failed')
    return result.stdout.strip()


def inspect(token):
    record, = json.loads(docker('inspect', token))
    return record


def identity(container_id, name, tag):
    row = inspect(container_id)
    require(row['Id'] == container_id and row['Name'] == '/' + name
            and row['Config']['Labels'].get('org.chungpamo.midterm-demo') == tag
            and row['Config']['Image'] == IMAGE and row['HostConfig']['AutoRemove']
            and set(row['HostConfig']['Tmpfs'] or {}) == {PGDATA}
            and all(m['Type'] == 'tmpfs' for m in row['Mounts']),
            'Temporary PostgreSQL identity or storage changed')
    return row


@contextmanager
def postgres():
    tag = secrets.token_hex(10)
    name = 'chungpamo-midterm-' + tag
    known = docker('ps', '-a', '--filter', 'name=^/' + name + '$', '--format', '{{.Names}}')
    require(not known, 'Temporary PostgreSQL name already exists')
    admin_password = secrets.token_hex(24)
    password = secrets.token_hex(24)
    child = {**os.environ, 'POSTGRES_PASSWORD': admin_password}
    container_id = docker('run', '--detach', '--rm', '--pull', 'never', '--name', name,
                          '--label', 'org.chungpamo.midterm-demo=' + tag,
                          '--tmpfs', PGDATA + ':rw,size=512m',
                          '-p', '127.0.0.1::5432', '-e', 'POSTGRES_PASSWORD',
                          '-e', 'POSTGRES_USER=' + ADMIN, '-e', 'POSTGRES_DB=' + DATABASE,
                          IMAGE, env=child)
    require(re.fullmatch(r'[a-f0-9]{64}', container_id), 'Unexpected Docker container ID')
    try:
        row = identity(container_id, name, tag)
        port, = row['NetworkSettings']['Ports']['5432/tcp']
        require(port['HostIp'] == '127.0.0.1' and int(port['HostPort']) not in {55432, 55433},
                'Unexpected database binding')
        target = URL.create('postgresql+psycopg', username=ADMIN, password=admin_password,
                            host='127.0.0.1', port=int(port['HostPort']), database=DATABASE)
        admin = create_engine(target, connect_args={'connect_timeout': 2}, hide_parameters=True)
        try:
            deadline = monotonic() + 45
            while True:
                try:
                    connection = admin.connect()
                    break
                except Exception:
                    if monotonic() >= deadline:
                        raise RuntimeError('Temporary PostgreSQL did not start') from None
                    sleep(.3)
            with connection as c, c.begin():
                actual = c.execute(text("SELECT current_database(),current_user,current_setting('server_version_num')")).one()
                require(tuple(actual) == (DATABASE, ADMIN, '160006'), 'Unexpected PostgreSQL target or version')
                require(not c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public'")).all(),
                        'Disposable database is not empty')
                c.exec_driver_sql(f"CREATE ROLE {ROLE} LOGIN PASSWORD '{password}' NOSUPERUSER NOCREATEDB NOCREATEROLE")
                c.exec_driver_sql(f'ALTER DATABASE {DATABASE} OWNER TO {ROLE}')
                c.exec_driver_sql(f'REVOKE CONNECT ON DATABASE {DATABASE} FROM PUBLIC')
        finally:
            admin.dispose()
        print(f'{name}: fresh temporary PostgreSQL 16.6 on 127.0.0.1:{target.port}/{DATABASE}', flush=True)
        yield target.set(username=ROLE, password=password)
    finally:
        identity(container_id, name, tag)
        docker('stop', '--time', '5', container_id)
        remaining = docker('ps', '-a', '--filter', 'id=' + container_id, '--format', '{{.ID}}')
        require(not remaining, 'Temporary container cleanup could not be verified')
        print(f'Disposable PostgreSQL stopped and tmpfs discarded: {name}', flush=True)


def hash_file(path):
    return sha256(path.read_bytes()).hexdigest()


def prepare_files(output):
    manifest = json.loads((ROOT / 'contracts/examples/ingestion_e2e_source_manifest.json').read_bytes())
    official = ROOT / 'modules/planning_engine/synthetic/data'
    if not official.exists():
        official = output / 'official'
        module = runpy.run_path(str(ROOT / manifest['generator']), run_name='midterm_official_generator')
        module['main'].__globals__['OUT'] = official
        module['main']()
    for relative, fingerprint in manifest['files'].items():
        require(hash_file(official / relative) == fingerprint, 'Official SHA mismatch: ' + relative)

    receipt = output / 'scheduled_receipt_PO-2701-001.csv'
    receipt.write_text('po_id,revision,material_id,expected_date,effective_date,ordered_qty,received_qty,unit,supplier_id,status\n'
                       'PO-2701-001,1,MR-N3,2027-01-20,2026-12-31,10000,0,kg,SUP-PULP-A,OPEN\n', encoding='ascii')
    book = Workbook()
    guide = book.active
    guide.title = 'Guide'
    guide['A1'] = 'Official synthetic inventory copy. Select Stock A1:G5.'
    sheet = book.create_sheet('Stock')
    with (official / 'upload/04_inventory.csv').open(encoding='utf-8-sig', newline='') as source:
        rows = list(csv.reader(source))
    columns = rows[0].copy()
    print('Official source hashes verified:', len(manifest['files']), flush=True)
    for column in ('as_of_date', '기준일'):
        if column in columns:
            columns[columns.index(column)] = 'Stock date'
            break
    require('Stock date' in columns, 'Inventory date header changed')
    sheet.append(columns)
    for row in rows[1:5]:
        sheet.append(row)
    xlsx = output / 'official-inventory-review.xlsx'
    book.save(xlsx)
    book.close()

    book = Workbook()
    book.active.title = 'Guide'
    book.active['A1'] = 'Official sales excerpt. Select Orders A1:O4.'
    sheet = book.create_sheet('Orders')
    source_path = official / next(name for name in manifest['files'] if name.startswith('raw/transactions/') and name.endswith('_2026.csv'))
    with source_path.open(encoding='utf-8-sig', newline='') as source:
        for row in islice(csv.reader(source), 6):
            sheet.append(row)
    sales = output / 'official-sales-range.xlsx'
    book.save(sales)
    book.close()
    return official, xlsx, receipt, sales


def wait_http(url, process):
    for _ in range(120):
        require(process.poll() is None, 'Local demo server exited')
        try:
            if httpx.get(url, timeout=.5, trust_env=False).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        sleep(.25)
    raise RuntimeError('Local demo service did not become ready')


@contextmanager
def server(args, cwd, env, log_path):
    with log_path.open('x', encoding='utf-8') as log:
        process = subprocess.Popen(args, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=15)


def database_summary(url, *, populated=False):
    engine = create_engine(url, hide_parameters=True, connect_args={'options': '-c default_transaction_read_only=on'})
    try:
        with engine.connect() as c:
            expected = (DATABASE, ROLE, 'on', False)
            require(tuple(c.execute(text("""SELECT current_database(),current_user,current_setting('transaction_read_only'),
                (SELECT rolsuper OR rolcreatedb OR rolcreaterole FROM pg_roles WHERE rolname=current_user)""")).one())
                == expected, 'Demo role identity mismatch')
            revision = c.execute(text('SELECT version_num FROM public.alembic_version')).scalar_one()
            require(revision == '0010', 'Unexpected migration head')
            schema = c.execute(text('SELECT schema_name FROM public.dataset WHERE dataset_id=:id'),
                               {'id': DATASET}).scalar_one_or_none()
            require(re.fullmatch(r'ds_[a-f0-9]{32}', schema or ''), 'Unknown demo dataset schema')
            c.exec_driver_sql(f'SET LOCAL search_path TO "{schema}",pg_catalog')
            counts = dict(c.execute(text("""
                SELECT 'approved_batches',count(*) FROM import_batch WHERE status='APPROVED'
                UNION ALL SELECT 'demand',count(*) FROM monthly_demand
                UNION ALL SELECT 'forecasts',count(*) FROM forecast_run
                UNION ALL SELECT 'forecast_rows',count(*) FROM demand_forecast
                UNION ALL SELECT 'plans',count(*) FROM plan_execution
                UNION ALL SELECT 'receipts',count(*) FROM scheduled_receipt_revision
                UNION ALL SELECT 'transformations',count(*) FROM ingestion_transformation
                UNION ALL SELECT 'transform_sources',count(*) FROM ingestion_transform_source
            """)).all())
            expected_counts = {'approved_batches': 11, 'demand': 498, 'forecasts': 1,
                               'forecast_rows': 27, 'plans': 3, 'receipts': 2,
                               'transformations': 1, 'transform_sources': 1}
            if not populated:
                expected_counts = dict.fromkeys(expected_counts, 0)
                require(c.execute(text('SELECT count(*) FROM import_batch')).scalar_one() == 0,
                        'Expected empty fresh dataset')
            require(counts == expected_counts, 'Unexpected committed demo rows')
            require(c.execute(text('SELECT count(*) FROM public.import_batch')).scalar_one() == 0, 'Legacy writes detected')
            return counts
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--serve', action='store_true', help='Keep isolated services available for manual rehearsal')
    args = parser.parse_args()
    models = args.models.resolve(strict=True)
    for name, fingerprint in MODEL_SHA.items():
        require(hash_file(models / name) == fingerprint, 'Unexpected mapping checkpoint: ' + name)
    for port in (8028, 5178):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', port))
    output = args.output.resolve()
    require(output.is_relative_to((ROOT / '.artifacts').resolve()), 'Output must be inside ignored .artifacts')
    output.mkdir(parents=True, exist_ok=False)
    official, xlsx, receipt, sales = prepare_files(output)

    with postgres() as url, ExitStack() as stack:
        env = {k: v for k, v in os.environ.items()
               if not k.startswith('PG') and k not in {'REGRESSION_MIGRATION_SCHEMA', 'UPSTAGE_API_KEY'}}
        pythonpath = [str(ROOT), str(ROOT / 'backend'), str(ROOT / 'modules/planning_engine'),
                      str(ROOT / 'modules/file_classifier/src')]
        if env.get('PYTHONPATH'):
            pythonpath.append(env['PYTHONPATH'])
        env.update(PYTHONPATH=os.pathsep.join(pythonpath), DATABASE_URL=url.render_as_string(hide_password=False),
                   PERSISTENCE='postgres', CORS_ALLOW_ORIGINS=WEB, UPSTAGE_API_ENABLED='false',
                   AI_EXTERNAL_DATA_ALLOWED='false', AI_MAPPING_FUSION_ENABLED='true',
                   AI_MAPPING_FUSION_SOLAR_ENABLED='false', AI_MAPPING_FUSION_DATASETS='["CHUNGPAMO-2027"]',
                   AI_MAPPING_FUSION_MODEL_DIR=str(models))
        command = [sys.executable, '-B', '-m']
        with (output / 'alembic.log').open('x', encoding='utf8') as log:
            subprocess.run([*command, 'alembic', 'upgrade', '0010'], cwd=ROOT / 'backend', env=env,
                           check=True, timeout=50, stdout=log, stderr=subprocess.STDOUT)
        database_summary(url)
        print('Disposable database migration 0010 verified', flush=True)
        back = stack.enter_context(server([*command, 'uvicorn', 'app.main:app', '--host', '127.0.0.1',
                                          '--port', '8028', '--no-access-log'], ROOT, env, output / 'backend.log'))
        wait_http(API + '/health', back)
        with httpx.Client(base_url=API, timeout=12, trust_env=False) as client:
            scoped = client.get('/datasets/' + DATASET)
            require(scoped.status_code == 200 and scoped.json()['status'] == 'ACTIVE', 'Demo dataset unavailable')
            print('Actual module registry:', client.get('/integrations/modules').json(), flush=True)
        front = stack.enter_context(server(['node', 'node_modules/vite/bin/vite.js', '--host', '127.0.0.1',
                                           '--port', '5178', '--strictPort'], ROOT / 'frontend',
                                          {**os.environ, 'VITE_API_URL': API}, output / 'frontend.log'))
        wait_http(WEB, front)
        print(f'React {WEB} | FastAPI {API} | fixture directory {output.relative_to(ROOT)}', flush=True)
        if args.serve:
            print('Use the official upload directory and the generated demo fixtures. Ctrl+C closes the disposable demo.', flush=True)
            while back.poll() is None and front.poll() is None:
                sleep(.5)
        else:
            subprocess.run(['node', str(ROOT / 'tests/e2e/midterm-demo-browser.mjs'), str(output), str(official),
                            str(xlsx), str(receipt), str(sales)], cwd=ROOT, check=True, timeout=240)
            counts = database_summary(url, populated=True)
            (output / 'committed-sql-counts.json').write_text(json.dumps(counts, indent=2), encoding='utf8')
            print('Committed SQL assertions:', counts, flush=True)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass

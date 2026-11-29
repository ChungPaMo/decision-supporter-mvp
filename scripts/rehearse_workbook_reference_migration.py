"""Save a private read-only development backup and rehearse 0011 on a disposable clone."""
from hashlib import sha256
import json
import os
import secrets
import subprocess
import sys
from time import sleep
from uuid import uuid4

from dotenv import dotenv_values
from sqlalchemy import create_engine, text

from postgresql_preservation import ROOT, compare, snapshot


def backup_development(backup):
    admin = dotenv_values(ROOT / '.env').get('POSTGRES_ADMIN_USER', 'chungpamo_admin')
    with backup.open('xb') as stream:
        subprocess.run([
            'docker', 'exec', '-e', 'PGOPTIONS=-c default_transaction_read_only=on',
            'chungpamo-monorepo-db', 'pg_dump', '--no-password', '-U', admin, '-d', 'chungpamo', '-Fc',
        ], stdout=stream, check=True)
    with backup.open('rb') as stream:
        toc = subprocess.check_output(['docker', 'exec', '-i', 'chungpamo-monorepo-db', 'pg_restore', '--list'], stdin=stream)
    with backup.open('rb') as stream:
        subprocess.run(['docker', 'exec', '-i', 'chungpamo-monorepo-db', 'pg_restore', '--file=-'],
                       stdin=stream, stdout=subprocess.DEVNULL, check=True)
    backup.with_suffix('.toc.txt').write_bytes(toc)
    with backup.open('rb') as stream:
        from hashlib import file_digest
        return {'size': backup.stat().st_size, 'sha256': file_digest(stream, 'sha256').hexdigest(),
                'toc': True, 'fully_decoded': True}


def table_rows(connection, tables):
    quote = connection.dialect.identifier_preparer.quote_identifier
    contents = {}
    for qualified in sorted(tables):
        schema, table = qualified.split('.', 1)
        rows = connection.execute(text(f'SELECT row_to_json(t)::text FROM {quote(schema)}.{quote(table)} t')).scalars()
        ordered = sorted(rows)
        contents[qualified] = {'rows': len(ordered), 'sha256': sha256('\n'.join(ordered).encode()).hexdigest()}
    return contents


def definitions(c, schemas):
    views = {
        'constraint': """SELECT n.nspname AS schema,t.relname||'.'||k.conname AS label,pg_get_constraintdef(k.oid) AS body
            FROM pg_constraint k JOIN pg_class t ON t.oid=k.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace""",
        'function': """SELECT n.nspname AS schema,p.proname||'('||oidvectortypes(p.proargtypes)||')' AS label,
            pg_get_functiondef(p.oid) AS body FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE p.prokind='f'""",
        'trigger': """SELECT n.nspname AS schema,t.relname||'.'||g.tgname AS label,pg_get_triggerdef(g.oid) AS body
            FROM pg_trigger g JOIN pg_class t ON t.oid=g.tgrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE NOT g.tgisinternal""",
        'index': 'SELECT schemaname AS schema,indexname AS label,indexdef AS body FROM pg_indexes',
        'view': 'SELECT schemaname AS schema,viewname AS label,definition AS body FROM pg_views',
    }
    return {(kind, row.schema, row.label): row.body for kind, query in views.items()
            for row in c.execute(text(f'SELECT * FROM ({query}) d WHERE schema=ANY(:schemas)'), {'schemas': schemas})}


def verify_migration(db, env, before):
    schemas = [row['schema_name'] for row in before['datasets']]
    with db.connect() as c:
        assert c.execute(text('SELECT current_database(), current_user')).one() == ('workbook_migration_rehearsal', 'postgres')
        assert table_rows(c, before['tables']) == before['tables'], 'Restore hashes differ from the read-only baseline'
        prior = definitions(c, schemas)
    subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', '0011'], cwd=ROOT/'backend', env=env, check=True)
    preserved = set(before['tables']) - {'public.alembic_version'}
    with db.connect() as c:
        assert c.scalar(text('SELECT version_num FROM public.alembic_version')) == '0011'
        assert table_rows(c, preserved) == {name: before['tables'][name] for name in preserved}
        after = definitions(c, schemas)
        actual_tables = {f'{ns}.{tab}' for ns, tab in c.execute(
            text('SELECT schemaname,tablename FROM pg_tables WHERE schemaname=ANY(:schemas)'), {'schemas': schemas})}
        new_tables = actual_tables - before['tables'].keys()
        assert new_tables == {f'{s}.workbook_reference_record' for s in schemas}
        assert all(row['rows'] == 0 for row in table_rows(c, new_tables).values())
        changes = {key for key in prior if after.get(key) != prior[key]}
        expected = {(kind, schema, name) for schema in schemas for kind, name in (
            ('constraint', 'import_batch.ck_batch_entity'), ('function', 'verify_approved_record_count()'),
            ('index', 'uq_batch_live_entity_sha' if schema == 'public' else 'import_batch_entity_source_sha256_idx'),
        )}
        assert changes == expected, sorted(changes ^ expected)
        additions = after.keys() - prior.keys()
        for schema in schemas:
            assert ('constraint', schema, 'import_batch.ck_reference_scope') in additions
            assert ('index', schema, 'uq_workbook_reference_scope') in additions
            assert ('trigger', schema, 'workbook_reference_record.trg_workbook_reference_guard') in additions
            assert ('trigger', schema, 'workbook_reference_record.trg_workbook_reference_immutable') in additions
    return {'original_tables': len(before['tables']), 'preserved_tables': len(preserved),
            'new_tables': len(new_tables), 'approved_schema_count': len(schemas), 'expected_definition_changes': len(expected),
            'added_definitions': len(additions), 'revision': '0011'}


def rehearse(backup, before):
    env = os.environ.copy()
    env['POSTGRES_PASSWORD'] = secrets.token_hex(24)
    name = 'chungpamo-workbook-0011-rehearsal-' + uuid4().hex
    network = subprocess.check_output(['docker', 'network', 'create', name], text=True).strip()
    try:
        cid = subprocess.check_output([
            'docker', 'run', '--pull=never', '--rm', '-d', '--name', name, '--network', network,
            '--tmpfs', '/var/lib/postgresql/data', '-p', '127.0.0.1::5432',
            '-e', 'POSTGRES_PASSWORD', '-e', 'POSTGRES_DB=workbook_migration_rehearsal', 'postgres:16.6',
        ], env=env, text=True).strip()
        try:
            binding = subprocess.check_output(['docker', 'port', cid, '5432/tcp'], text=True).strip()
            host, port = binding.split(':')
            assert host == '127.0.0.1' and port.isdigit() and port != '55433'
            for _ in range(60):
                ready = subprocess.run(['docker', 'exec', cid, 'pg_isready', '-h', '127.0.0.1', '-U', 'postgres'],
                                       capture_output=True)
                if ready.returncode == 0:
                    break
                sleep(.5)
            else:
                raise RuntimeError('New rehearsal database did not start')
            env['PYTHONPATH'] = os.pathsep.join((str(ROOT), str(ROOT/'backend')))
            env['DATABASE_URL'] = f'postgresql+psycopg://postgres:{env["POSTGRES_PASSWORD"]}@{binding}/workbook_migration_rehearsal'
            engine = create_engine(env['DATABASE_URL'])
            try:
                with engine.connect() as c:
                    assert c.execute(text('SELECT current_database(), current_user')).one() == ('workbook_migration_rehearsal', 'postgres')
                    assert c.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'")) == 0
                with backup.open('rb') as stream:
                    subprocess.run(['docker', 'exec', '-i', cid, 'pg_restore', '--exit-on-error', '--single-transaction',
                                    '--no-owner', '--no-privileges', '-U', 'postgres', '-d', 'workbook_migration_rehearsal'],
                                   stdin=stream, check=True)
                return verify_migration(engine, env, before)
            finally:
                engine.dispose()
        finally:
            subprocess.run(['docker', 'stop', cid], check=True, stdout=subprocess.DEVNULL)
    finally:
        subprocess.run(['docker', 'network', 'rm', network], check=True, stdout=subprocess.DEVNULL)


def main():
    before = snapshot()
    assert before['revision'] == '0010'
    folder = ROOT / '.artifacts' / ('workbook-0011-backup-' + uuid4().hex)
    folder.mkdir(exist_ok=False)
    backup = folder / 'development-0010.dump'
    evidence = {'backup': backup_development(backup)}
    evidence_file = folder / 'verification.json'
    evidence_file.write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    print('Backup verified:', folder.relative_to(ROOT), evidence['backup'], flush=True)
    try:
        evidence['rehearsal'] = rehearse(backup, before)
    finally:
        compare(before, snapshot())
        evidence['development_unchanged'] = True
        evidence_file.write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    print(json.dumps(evidence, ensure_ascii=False))


if __name__ == '__main__':
    main()

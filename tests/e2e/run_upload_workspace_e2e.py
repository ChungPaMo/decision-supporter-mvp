"""Run the original XLSX browser flow on a newly created, tmpfs-only PostgreSQL server."""
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError


ROOT = Path(__file__).resolve().parents[2]
POSTGRES = "postgres:16.6"


def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_http(process, url):
    deadline = monotonic() + 30
    while process.poll() is None and monotonic() < deadline:
        try:
            with urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (URLError, TimeoutError):
            sleep(.25)
    raise RuntimeError(f"Temporary service failed to start: {url}")


def main():
    subprocess.run([sys.executable, "scripts/verify_midterm_corpus.py"], cwd=ROOT, check=True)
    env = os.environ.copy()
    env["POSTGRES_PASSWORD"] = secrets.token_hex(32)
    name = "chungpamo-upload-e2e-" + uuid4().hex
    cid = subprocess.check_output([
        "docker", "run", "--pull=never", "--rm", "-d", "--name", name,
        "--tmpfs", "/var/lib/postgresql/data", "-p", "127.0.0.1::5432",
        "-e", "POSTGRES_PASSWORD", "-e", "POSTGRES_DB=upload_e2e", POSTGRES,
    ], env=env, text=True).strip()
    processes = []
    try:
        binding = subprocess.check_output(["docker", "port", cid, "5432/tcp"], text=True).strip()
        host, port = binding.split(":")
        assert host == "127.0.0.1" and port.isdigit()
        for _ in range(60):
            if subprocess.run(["docker", "exec", cid, "pg_isready", "-U", "postgres"],
                              capture_output=True).returncode == 0:
                break
            sleep(.5)
        env["DATABASE_URL"] = f"postgresql+psycopg://postgres:{env['POSTGRES_PASSWORD']}@{binding}/upload_e2e"
        db = create_engine(env["DATABASE_URL"])
        with db.connect() as conn:
            assert conn.execute(text("SELECT current_database(),current_user")).one() == ("upload_e2e", "postgres")
            assert conn.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'")) == 0
        api_port = available_port()
        web_port = available_port()
        assert api_port != web_port
        api, web = (f"http://127.0.0.1:{p}" for p in (api_port, web_port))
        env.update(PERSISTENCE="postgres", PYTHONPATH=os.pathsep.join(map(str, (ROOT, ROOT / "backend"))),
                   CORS_ALLOW_ORIGINS=web, VITE_API_URL=api, UPLOAD_E2E_WEB=web, UPLOAD_E2E_API=api,
                   UPSTAGE_API_ENABLED="true" if env.get("UPLOAD_E2E_SOLAR") == "1" else "false")
        def migrate(revision):
            subprocess.run([sys.executable, "-m", "alembic", "upgrade", revision], cwd=ROOT/"backend", env=env, check=True)

        migrate("0010")
        subprocess.run([sys.executable, "-c", """from app.datasets import DatasetRepository
from app.db import get_engine
from contracts.interfaces.dataset import DatasetCreate
DatasetRepository(get_engine()).create(DatasetCreate(dataset_id='REFERENCE-MIGRATION-CHECK',
    dataset_name='Empty migration test scope', description='Check additive workbook reference DDL', source_type='SYNTHETIC'))
"""], cwd=ROOT, env=env, check=True)
        migrate("0011")
        with db.connect() as conn:
            assert conn.scalar(text("SELECT version_num FROM public.alembic_version")) == "0011"
            assert conn.scalar(text("""SELECT to_regclass(quote_ident(schema_name) || '.workbook_reference_record') IS NOT NULL
                FROM public.dataset WHERE dataset_id='REFERENCE-MIGRATION-CHECK'"""))
        with TemporaryDirectory() as tmp:
            dist = str(Path(tmp)/"dist")
            subprocess.run(["node", "node_modules/vite/bin/vite.js", "build", "--outDir", dist], cwd=ROOT/"frontend", env=env, check=True)
            services = (
                (ROOT/"backend", [sys.executable, "-m", "uvicorn", "app.main:app", "--host", host, "--port", str(api_port)], api+"/health"),
                (ROOT/"frontend", ["node", "node_modules/vite/bin/vite.js", "preview", "--outDir", dist, "--host", host, "--port", str(web_port), "--strictPort"], web),
            )
            for cwd, args, url in services:
                with (Path(tmp)/(cwd.name+".log")).open("w", encoding="utf8") as log:
                    process = subprocess.Popen(args, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT)
                processes.append(process)
                wait_http(process, url)
            try:
                subprocess.run(["node", "tests/e2e/upload-workspace-browser.mjs"], cwd=ROOT, env=env, check=True)
            except subprocess.CalledProcessError:
                for name in ("backend", "frontend"):
                    print(name, "recent service log:", (Path(tmp)/(name+".log")).read_text(encoding="utf8", errors="replace").splitlines()[-12:])
                raise
            finally:
                for process in processes:
                    process.terminate()
                    process.wait()
        with db.connect() as conn:
            rows = conn.execute(text("SELECT schema_name FROM public.dataset WHERE dataset_id LIKE 'UPLOAD-%'")).scalars().all()
            assert len(rows) == 2
            counts = []
            for schema in rows:
                qualified = conn.dialect.identifier_preparer.quote_identifier(schema)
                counts.append(tuple(conn.scalar(text(f"SELECT count(*) FROM {qualified}.{table}")) for table in
                                    ("product", "import_batch", "monthly_demand", "forecast_run", "plan_execution", "workbook_reference_record")))
            first, second = sorted(counts)
            assert first == (0, 0, 0, 0, 0, 0), counts
            assert second[0] > 0 and second[1] > 0 and second[2:5] == (0, 0, 0) and second[5] > 0, counts
            print("PostgreSQL product/batch/demand/forecast/plan/reference counts:", counts)
            for schema in rows:
                qualified = conn.dialect.identifier_preparer.quote_identifier(schema)
                facts = f"{qualified}.workbook_reference_record"
                groups = conn.execute(text(f"""SELECT document_kind, reference_kind, count(DISTINCT batch_id), count(*)
                    FROM {facts} GROUP BY 1,2 ORDER BY 1,2""")).all()
                if not groups:
                    continue
                print("Approved reference document/kind/batches/rows:", groups)
                with conn.begin_nested() as savepoint:
                    try:
                        conn.execute(text(f"""INSERT INTO {qualified}.import_batch
                            (dataset_id,entity,status,source_type,source_name,source_sha256,validation_result)
                            SELECT dataset_id,entity,'READY_FOR_APPROVAL',source_type,source_name,source_sha256,validation_result
                              FROM {qualified}.import_batch WHERE entity='workbook_reference' ORDER BY batch_id LIMIT 1"""))
                    except IntegrityError as exc:
                        assert getattr(exc.orig.diag, 'constraint_name', None) == 'uq_workbook_reference_scope'
                        savepoint.rollback()
                    else:
                        raise AssertionError("Duplicate workbook range was not refused")
                with conn.begin_nested() as savepoint:
                    try:
                        conn.execute(text(f"UPDATE {facts} SET values_json = '{{}}'::jsonb"))
                    except IntegrityError as exc:
                        assert 'immutable' in str(exc.orig).lower() or getattr(exc.orig, 'sqlstate', None) == '23514'
                        savepoint.rollback()
                    else:
                        raise AssertionError("Approved reference row mutation was not refused")
        db.dispose()
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
                process.wait()
        subprocess.run(["docker", "stop", cid], check=True, stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    main()

"""Compare a representative help E2E's API evidence to its committed SQL snapshots (read only)."""
import json
import re
import sys
from urllib.request import urlopen

from sqlalchemy import text
from app.db import get_engine


def check(dataset):
    assert re.fullmatch(r'UPLOAD-[0-9A-F]{32}', dataset)
    def read(path):
        with urlopen(f'http://127.0.0.1:8000{path}?dataset_id={dataset}', timeout=15) as response:
            return json.load(response)

    engine = get_engine()
    with engine.connect() as conn:
        conn.exec_driver_sql('SET TRANSACTION READ ONLY')
        schema = conn.execute(text('select schema_name from public.dataset where dataset_id=:d'), {'d': dataset}).scalar_one()
        prefix = conn.dialect.identifier_preparer.quote_schema(schema)
        forecasts = conn.exec_driver_sql(f'select execution_id, parameters, result, forecast_count from {prefix}.forecast_run').all()
        plans = conn.exec_driver_sql(f'select execution_id, target_month, result_snapshot, base_plan_execution_id from {prefix}.plan_execution').all()
        assert len(forecasts) == 1 and len(plans) == 2
        for fid, parameters, result, count in forecasts:
            api = read('/forecasts/'+str(fid))
            assert api['parameters']['trained_until'] == parameters['trained_until']
            assert api['result']['forecasts'] == result['forecasts'] and count == 27
        for pid, month, snapshot, parent in plans:
            api = read('/plan-executions/'+str(pid))
            assert api['result_snapshot'] == snapshot and api['target_month'] == str(month)
            assert api['base_plan_execution_id'] == (str(parent) if parent else None)
        for bid, count in conn.exec_driver_sql(f"select batch_id, approved_record_count from {prefix}.import_batch where status='APPROVED'"):
            batch=read('/batches/'+str(bid))
            assert batch['status']=='APPROVED' and batch['approved_record_count']==count
    print('SQL and API match for approved batches, forecast and both plans.')

if __name__ == '__main__':
    check(sys.argv[1])

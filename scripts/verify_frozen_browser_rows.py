"""Compare the Edge-created PostgreSQL records with the frozen source-row gold."""
import argparse
from collections import Counter
from pathlib import Path
import json
import re

from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.config import get_settings
from app.datasets import get_dataset_engine
from app.db import get_engine
from build_workbook_db_gold import encode, load_fixture


def identity(area, row):
    return (encode(area), row)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('gold','browser','output'):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    cfg=get_settings()
    url=make_url(cfg.database_url)
    scope=load_fixture(args.browser)['dataset_id']
    if url.host!='127.0.0.1' or url.database!='mapping_gold_e2e' or url.port in (None,5432,55433) or not re.fullmatch(r'UPLOAD-[A-F0-9]{32}',scope):
        parser.error('A disposable mapping_gold_e2e database and an Edge-created upload scope are required.')
    with get_engine().connect() as c:
        assert c.scalar(text('SELECT current_database()'))=='mapping_gold_e2e'
    gold=load_fixture(args.gold)
    wanted={identity(key[3], row['row']):(candidate['expected_category'],candidate['reference_kind'],row['values'],row['periods'])
            for key,candidate in zip(gold['keys'],gold['candidates'],strict=True)
            for row in candidate['rows'] if candidate['target_table']=='workbook_reference_record'}
    assert len(wanted)==7444
    seen=set()
    with get_dataset_engine(scope).connect() as db:
        totals=Counter(dict(db.execute(text('SELECT entity,count(*) FROM import_batch WHERE status=\'APPROVED\' GROUP BY entity')).all()))
        assert totals=={'workbook_reference':385}
        for row in db.execute(text('''SELECT r.source_row,r.source_sheet,r.document_kind,r.reference_kind,r.values_json,r.periods,
                     b.source_sha256,b.validation_result->'table_selection' AS area
                     FROM workbook_reference_record r JOIN import_batch b ON b.batch_id=r.batch_id
                     WHERE b.status='APPROVED' ''')).mappings():
            key=identity(row['area'],row['source_row'])
            assert row['area']['source_sha256']==row['source_sha256'] and row['area']['sheet']==row['source_sheet']
            assert key not in seen and wanted[key]==(row['document_kind'],row['reference_kind'],row['values_json'],row['periods'])
            seen.add(key)
    assert seen==wanted.keys()
    report={'expected_rows':len(wanted),'actual_exact_rows':len(seen),'approved':dict(totals),'precision':1.0,'recall':1.0}
    with args.output.open('x',encoding='utf8') as out:
        json.dump(report,out,indent=2)
    print(report,flush=True)


if __name__=='__main__':
    main()

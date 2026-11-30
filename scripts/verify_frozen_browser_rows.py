"""Compare the Edge-created PostgreSQL records with the frozen source-row gold."""
import argparse
from collections import Counter
from decimal import Decimal
from pathlib import Path
import json
import re

from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.config import get_settings
from app.datasets import get_dataset_engine
from app.db import get_engine
from app.ingest.workbook_reference import calculated_values
from build_workbook_db_gold import encode, load_fixture


def identity(area, row):
    return (encode(area), row)


def verify_schema_first(db, gold, browser):
    original = {encode(key[3]): candidate for key, candidate in zip(gold['keys'], gold['candidates'], strict=True)
                if candidate.get('reference_kind') == 'BOM_COMPONENT' and candidate['rows']}
    rows = db.execute(text("""SELECT h.bom_id, h.bom_version, h.product_id, h.base_qty, h.is_active, h.status,
        h.valid_from, h.valid_to,
        d.validation_result->'file'->'meta'->'new_bom_import' AS provenance,
        d.validation_result->'table_selection' AS area, d.source_sha256, s.source_sha256 AS original_sha,
        s.result_digest AS source_digest, d.validation_result #>> '{late_binding,source_result_digest}' AS saved_source_digest,
        l.line_no, l.component_material_id, l.qty_per, l.unit, l.scrap_rate
        FROM bom_header h JOIN bom_line l USING(bom_id)
        JOIN import_batch d ON d.batch_id=h.batch_id
        JOIN import_batch s ON s.batch_id::text=d.validation_result#>>'{late_binding,source_batch_id}'
        WHERE h.bom_id LIKE 'NEW-%' AND d.status='APPROVED' AND s.status='APPROVED'
          AND d.dataset_id=s.dataset_id ORDER BY h.bom_id,l.line_no""")).mappings().all()
    assert len(rows) == browser['schema_first']['approved_lines'] == 10
    seen = set()
    for row in rows:
        assert not row['is_active'] and row['status'] == 'APPROVED' and row['valid_to'] is None
        assert row['source_sha256'] == row['original_sha'] == row['area']['source_sha256']
        assert row['source_digest'] == row['saved_source_digest']
        origin = row['provenance']
        assert origin['mode'] == 'NEW_MASTER'
        assert origin['generated_bom_id'] == row['bom_id'] and origin['generated_revision'] == row['bom_version']
        assert origin['value_origins']['valid_from'] == 'USER_DESTINATION_POLICY'
        assert origin['value_origins']['status'] == 'EXPLICIT_LOCAL_APPROVAL_REQUIRED'
        assert row['valid_from'].isoformat() == origin['policy']['effective_from']
        key = encode(row['area'])
        candidate = original[key]
        source, = [item['values'] for item in candidate['rows'] if int(item['values']['position']) == row['line_no']]
        assert (row['product_id'], row['component_material_id'], row['qty_per'], row['unit'], row['scrap_rate']) == (
            source['parent_item'], source['component_item'], Decimal(source['qty']), source['unit'],
            Decimal(source['loss_pct']) / 100)
        assert row['base_qty'] == Decimal(1)
        seen.add((key, row['line_no']))
    assert len(seen) == 10
    assert db.execute(text("SELECT count(*) FROM plan_execution")).scalar_one() == 2
    return {'approved_new_boms': len({row['bom_id'] for row in rows}), 'exact_new_bom_lines': len(seen),
            'new_operational_active_boms': 0, 'saved_operational_plans': 2}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('gold','browser','output'):
        parser.add_argument(name,type=Path)
    parser.add_argument('--with-late-binding', action='store_true')
    parser.add_argument('--with-support', action='store_true')
    parser.add_argument('--with-schema-first', action='store_true')
    args=parser.parse_args()
    if args.with_schema_first and not args.with_support:
        parser.error('Schema-first verification includes the separately uploaded project support.')
    cfg=get_settings()
    url=make_url(cfg.database_url)
    browser=load_fixture(args.browser)
    scope=browser['dataset_id']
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
    calculations = 0
    with get_dataset_engine(scope).connect() as db:
        totals=Counter(dict(db.execute(text('SELECT entity,count(*) FROM import_batch WHERE status=\'APPROVED\' GROUP BY entity')).all()))
        expected_totals = {'workbook_reference': 385}
        if args.with_support:
            expected_totals.update(product=1, material=1, bom=3 if args.with_schema_first else 1,
                                   inventory=1, capacity=3, routing=1, monthly_demand=1)
            originals = {doc['sha256'] for doc in gold['documents']}
            formal_shas = set(db.execute(text("""SELECT source_sha256 FROM import_batch
                WHERE status='APPROVED' AND entity<>'workbook_reference'
                  AND NOT COALESCE(validation_result->'late_binding' ? 'new_bom_policy', false)""")).scalars())
            assert not originals & formal_shas, 'The original run and supplemental approvals must remain attributable.'
            assert browser['support_result']['demand'] == 498
        assert totals == expected_totals
        for row in db.execute(text('''SELECT r.source_row,r.source_sheet,r.document_kind,r.reference_kind,r.values_json,r.periods,
                     b.source_sha256,b.validation_result->'table_selection' AS area
                     FROM workbook_reference_record r JOIN import_batch b ON b.batch_id=r.batch_id
                     WHERE b.status='APPROVED' ''')).mappings():
            key=identity(row['area'],row['source_row'])
            assert row['area']['source_sha256']==row['source_sha256'] and row['area']['sheet']==row['source_sheet']
            assert key not in seen and wanted[key]==(row['document_kind'],row['reference_kind'],row['values_json'],row['periods'])
            seen.add(key)
            calculations += len(calculated_values(row['reference_kind'], row['values_json']))
        if args.with_late_binding:
            linked = db.execute(text("""SELECT d.status, d.source_sha256=s.source_sha256 AS same_sha,
                s.status AS source_status, d.validation_result->'table_selection'=s.validation_result->'table_selection' AS same_range,
                f.batch_id AS copied_blob, original.batch_id AS original_blob
                FROM import_batch d JOIN import_batch s ON s.batch_id::text=d.validation_result->'late_binding'->>'source_batch_id'
                JOIN batch_source_file original ON original.batch_id=s.batch_id
                LEFT JOIN batch_source_file f ON f.batch_id=d.batch_id
                WHERE NOT COALESCE(d.validation_result->'late_binding' ? 'new_bom_policy', false)""")).mappings().all()
            assert len(linked) == browser['late_binding_drafts'] == 2
            assert all(r['status']=='MAPPING_HOLD' and r['same_sha'] and r['same_range'] and r['copied_blob'] is None
                       and r['original_blob'] and r['source_status']=='APPROVED' for r in linked)
            assert calculations == 556
        new_boms = verify_schema_first(db, gold, browser) if args.with_schema_first else None
    assert seen==wanted.keys()
    report={'expected_rows':len(wanted),'actual_exact_rows':len(seen),'approved':dict(totals),'precision':1.0,'recall':1.0}
    if args.with_late_binding:
        report.update(formal_drafts=len(linked), duplicate_original_blobs=0, optional_calculations=calculations)
    if new_boms is not None:
        report['schema_first'] = new_boms
    with args.output.open('x',encoding='utf8') as out:
        json.dump(report,out,indent=2)
    print(report,flush=True)


if __name__=='__main__':
    main()

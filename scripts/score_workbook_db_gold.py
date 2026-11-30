"""Compare captured preview and committed PostgreSQL values with independent workbook gold."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
import gzip
import json
from pathlib import Path

from build_workbook_db_gold import MANIFEST_SHA, encode


def comparable(actual, sheet, row, expected, document, kind):
    return (actual['source_sheet'] == sheet and actual['source_row'] == row
            and actual['document_kind'] == document and actual['reference_kind'] == kind
            and actual['values_json'] == expected['values'] and actual['periods'] == expected['periods'])


def equal_master(actual, expected):
    if not expected:
        return False
    return all(Decimal(actual[key]) == Decimal(value) if key == 'safety_stock_qty' else actual[key] == value
               for key, value in expected.items())


def matching_result(expected_key, reply):
    return expected_key == [reply['file'], reply['entity'], reply['section'], reply['table_selection']]


def field_counts(expected, preview, summary):
    if preview:
        sheet, = preview['sheets']
        observed = {item['col']: item['field'] for item in sheet['mapping']}
        observed.update({p['source_col']: 'period' for row in sheet['records'] for p in row.get('periods', [])})
    else:
        observed = {}
    expected_by_col = {column['col']: column['db_field'] for column in expected['columns']}
    for col in expected_by_col.keys() | observed.keys():
        truth, pick = expected_by_col.get(col), observed.get(col)
        summary['expanded_expected'] += truth is not None
        summary['expanded_predicted'] += pick is not None
        summary['expanded_correct'] += truth is not None and truth == pick
    for field, origin in expected['required_origins'].items():
        summary['required_field_locations'] += 1
        if origin['method'] == 'EXPLICIT_BLOCK_LABEL':
            found = (preview or {}).get('file', {}).get('meta', {}).get('reference_provenance', {}).get(field)
            summary['required_field_locations_correct'] += found == f"{sheet['name']}!{origin['cell']}" if preview else False
        else:
            columns = {column['col'] for column in expected['columns'] if column['cell'] in origin['cells']}
            summary['required_field_locations_correct'] += bool(columns) and all(observed.get(col) == field for col in columns)


def comparison(gold, actual):
    assert gold['candidate_sha256'] == MANIFEST_SHA == sha256(encode(gold['keys'])).hexdigest()
    summary, discrepancies = Counter(), []
    by_table = defaultdict(Counter)
    actual_by_batch = defaultdict(list)
    for table_name, rows in actual['stored'].items():
        for row in rows:
            actual_by_batch[row['batch_id']].append((table_name, row))
    summaries = {d['file']: d['category'] for d in gold['documents']}
    assert set(summaries) == {row['file'] for row in actual['documents']}
    summary['classified'] = len(actual['documents'])
    summary['classification_correct'] = sum(summaries[row['file']] == row['category'] for row in actual['documents'])
    for key, expected, reply in zip(gold['keys'], gold['candidates'], actual['candidates'], strict=True):
        assert matching_result(key, reply)
        preview = reply['preview']
        actual_preview = preview['file']['meta'] if preview else {}
        status = reply['status']
        decision = expected['decision']
        table = expected['target_table']
        area = key[3]
        expected_rows = {row['row']: row for row in expected['rows']}
        batch = reply.get('batch', {})
        approved = batch.get('status') == 'APPROVED'
        actual_rows = actual_by_batch.pop(batch.get('batch_id'), [])
        counter = by_table[expected['template']]
        facts = Counter()
        facts['candidates'] += 1
        facts['ready_auto'] += status == 'MATCHED' and not actual_preview.get('reference_partial') and '@validated_rows' not in reply['overrides']
        facts['user_confirmation'] += status == 'REVIEW' or bool(actual_preview.get('reference_partial'))
        facts['actual_approval'] += int(approved)
        facts['normal_hold_expected'] += decision in ('HOLD', 'PARTIAL')
        facts['normal_hold'] += (decision == 'HOLD' and status == 'REVIEW') or (decision == 'PARTIAL' and bool(actual_preview.get('reference_partial')))
        facts['excess_hold'] += decision in ('AUTO', 'PARTIAL') and status != 'MATCHED'
        facts['eligible_for_automatic_conversion'] += decision in ('AUTO', 'PARTIAL')
        facts['expected_rows'] += len(expected_rows)
        facts['confirmed_non_target'] += decision == 'NON_TARGET' and status == 'UNSUPPORTED'
        issues = []
        expected_status = {'NON_TARGET': 'UNSUPPORTED', 'HOLD': 'REVIEW', 'REVIEW': 'REVIEW',
                           'AUTO': 'MATCHED', 'PARTIAL': 'MATCHED'}[decision]
        if status != expected_status:
            facts['candidate_decision_mismatch'] += 1
            issues.append({'status_expected': expected_status, 'status_actual': status})
        if decision == 'NON_TARGET' and status != 'UNSUPPORTED':
            facts['unexpected_archive_candidates'] += expected['reason'] == 'IDENTICAL_ARCHIVE_SHEET'
            issues.append(expected['reason'])
        sheet_preview = preview['sheets'][0] if preview and preview['sheets'] else None
        if table == 'workbook_reference_record' and decision != 'NON_TARGET':
            field_counts(expected, preview, facts)
            expected_refs = {n for n in expected_rows if n not in {row['row'] for row in expected['excluded_rows']}}
            actual_excluded = set(actual_preview.get('reference_partial', {}).get('excluded_rows', []))
            expected_excluded = {r['row'] for r in expected['excluded_rows']}
            if decision == 'PARTIAL' and actual_excluded != expected_excluded:
                issues.append({'excluded_expected': sorted(expected_excluded), 'excluded_actual': sorted(actual_excluded)})
            if sheet_preview:
                total = sheet_preview['records_total']
                facts['preview_rows_reported'] += total if total is not None else len(sheet_preview['records'])
                for row in sheet_preview['records']:
                    facts['preview_sampled'] += 1
                    target = expected_rows.get(row['location']['row'])
                    facts['preview_sampled_exact'] += bool(target and row['values'] == target['values'] and row['periods'] == target['periods'])
            if expected_refs and not approved:
                issues.append('EXPECTED_ROWS_NOT_APPROVED')
        if decision == 'REVIEW':
            id_field = table + '_id'
            for _, row in actual_rows:
                matching = [o for o in expected['observed_rows'] if o['values'][id_field] == row[id_field]]
                confirmed = [o for o in matching if equal_master(row, o['values'])]
                if confirmed and all(o['decision'] == 'APPROVABLE_UNIQUE_VALUE' for o in confirmed):
                    facts['master_confirmed'] += 1
                elif confirmed:
                    facts['master_matches_source_needs_owner'] += 1
                    issues.append({'master_requires_owner': row[id_field], 'source_rows': [o['row'] for o in confirmed]})
                else:
                    facts['master_mismatch'] += 1
                    issues.append({'master_value_mismatch': row[id_field]})
        else:
            facts['fact_rows_stored'] += len(actual_rows)
            seen = set()
            for table_name, item in actual_rows:
                if table_name != 'workbook_reference_record':
                    issues.append({'unexpected_table': table_name})
                    continue
                n = item['source_row']
                target = expected_rows.get(n)
                if (target and n not in seen and batch['file']['sha256'] == area['source_sha256']
                        and comparable(item, area['sheet'], n, target, expected['expected_category'], expected['reference_kind'])):
                    facts['fact_rows_exact'] += 1
                    seen.add(n)
                else:
                    issues.append({'unexpected_or_inexact_row': n, 'sheet': item['source_sheet']})
            for missing in sorted(expected_rows.keys() - seen):
                issues.append({'expected_exact_row_not_found': missing, 'sheet': area['sheet']})
        if issues:
            discrepancies.append({'id': expected['id'], 'file': reply['file'], 'area': area, 'table': table,
                                  'expected': decision, 'actual': status, 'issues': issues})
        summary.update(facts)
        counter.update(facts)
    assert not actual_by_batch, 'The DB returned rows outside captured candidate registrations'
    return {'summary': dict(summary), 'direct': actual['direct'], 'by_template': dict(by_table), 'discrepancies': discrepancies}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('gold', type=Path)
    parser.add_argument('capture', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    gold = json.loads(gzip.decompress(args.gold.read_bytes()))
    actual = json.loads(args.capture.read_text(encoding='utf8'))
    result = comparison(gold, actual)
    with args.output.open('x', encoding='utf8') as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    print(result['summary'])
    print('Candidates with discrepancies:', len(result['discrepancies']))


if __name__ == '__main__':
    main()

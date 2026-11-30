"""Build row expectations from f874ddeb workbooks and pre-existing source-role annotations.

This module deliberately has no dependency on the service classifier, mapper or converter.
The frozen previous candidate list supplies ordered identities only.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, time
from decimal import Decimal
from hashlib import sha256
import gzip
import json
from pathlib import Path
import re
import subprocess

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from verify_midterm_corpus import INBOX, SOURCE, verify_inbox


POSITION = ('sheet', 'header_row', 'data_start_row', 'data_end_row', 'first_col', 'last_col')
CALENDAR_FIELDS = {'date', 'end_date', 'required_date', 'reschedule_date'}
MANIFEST_SHA = '2039bf1083e381214ca0821067b36f2931672a2236242dd6a7a85e967ce5c87d'
CATALOG_SHA = '715eb363b3ed9877effe551e5bb7172c702185eeec36dfa929b80cf8ab11d087'
KINDS = dict(line.split(':') for line in '''
bom_structure_table:BOM_COMPONENT bom_kr_form:BOM_COMPONENT bom_sap_multilevel:BOM_COMPONENT
mps_oracle_entries:PRODUCTION_SCHEDULE mps_kr_weekly:PRODUCTION_SCHEDULE mps_cpim:PRODUCTION_SCHEDULE mps_wikiversity:PRODUCTION_SCHEDULE
mrp_sap_md04:MATERIAL_EVENT mrp_kr_form:MATERIAL_PLAN mrp_textbook_records:MATERIAL_PLAN
rccp_oracle_bill_of_resources:RESOURCE_REQUIREMENT rccp_oracle_required_hours:RESOURCE_REQUIREMENT
rccp_oracle_bucketed:CAPACITY_LOAD rccp_oracle_load_ratio:CAPACITY_LOAD rccp_kr_form:CAPACITY_LOAD
crp_sap_cm01:CAPACITY_LOAD crp_kr_form:CAPACITY_OPERATION crp_sap_details:CAPACITY_OPERATION
mes_kr_daily_log:PRODUCTION_CONFIRMATION mes_sap_confirmations:PRODUCTION_CONFIRMATION
mes_kr_defects:PRODUCTION_SUMMARY mes_kr_weekly_status:PRODUCTION_SUMMARY mes_oee:EQUIPMENT_EFFICIENCY
erp_kr_sales:SALES_ORDER erp_kr_po:PURCHASE_ORDER erp_kr_stock:STOCK_BALANCE erp_stock_kurbel:STOCK_BALANCE
'''.split())
ROLE_FIELDS = dict(word.split(':') for word in '''
parent_item:parent_item child_item:component_item component_usage:qty component_unit:unit bom_line:position
hierarchy_depth:level erp_item_category:category loss_percent:loss_pct
planned_item:item schedule_start:date schedule_end:end_date planned_production:qty daily_production:daily_qty
production_unit:unit plan_measure:metric workday_bucket:period period_bucket:period
material_code:item material_unit:unit gross_requirements:gross_qty on_hand_snapshot:stock_qty
safety_stock:safety_qty allocated_stock:reserved_qty open_purchase:order_qty net_requirements:net_qty
lead_time:lead_days planned_purchase:order_suggestion_qty planning_date:date mrp_element:event_kind document_ref:order
reschedule_date:reschedule_date incoming_or_required:net_change_qty projected_inventory:available_qty mrp_measure:metric
operation_seq:operation resource:resource required_hours:required_hours basis_quantity:run_qty load_basis:time_basis
total_hours:total_hours source_item:parent_item planning_week:week_start available_hours:available_hours
capacity_load:load_pct schedule_date:date required_date:required_date capacity_measure:metric
production_order:order setup_hours:setup_hours processing_hours:run_hours load_hours:required_hours
earliest_start:date latest_finish:end_date time_unit:unit remaining_hours:remaining_hours
work_time:reported_time actual_units:qty operation:operation report_month:bucket weekday:bucket
good_units:good_qty defect_units:scrap_qty defect_rate:defect_pct resource_code:resource
load_minutes:load_duration run_minutes:run_duration stop_minutes:idle_duration availability:availability_pct
performance:performance_pct quality_rate:quality_pct oee:oee_pct posting_date:date
sales_item:item order_date:date sales_order:order ordered_qty:qty promised_date:required_date
purchase_date:date purchase_order:order po_state:order_status stock_item:item warehouse:location stock_unit:unit
initial_stock:opening_qty receipts:received_qty issues:issued_qty closing_stock:stock_qty
physical_stock:stock_qty shopfloor_stock:floor_qty reserved_stock:reserved_qty reorder_level:reorder_qty
'''.split())
REQUIRED = {kind: tuple(fields.split()) for kind, fields in (line.split(':') for line in '''
bom_structure_table:parent_item component_item qty
bom_kr_form:parent_item component_item qty unit
bom_sap_multilevel:parent_item component_item position level qty unit
mps_oracle_entries:item date qty
mps_kr_weekly:item unit period
mps_cpim:metric period
mps_wikiversity:metric period
mrp_kr_form:item gross_qty stock_qty net_qty
mrp_sap_md04:date event_kind available_qty
mrp_textbook_records:metric period
rccp_oracle_bill_of_resources:item operation resource required_hours
rccp_oracle_required_hours:item date qty required_hours
rccp_oracle_bucketed:week_start resource required_hours
rccp_oracle_load_ratio:week_start required_hours available_hours
rccp_kr_form:resource metric period
crp_sap_cm01:bucket required_hours available_hours unit
crp_kr_form:order item operation setup_hours run_hours date end_date
crp_sap_details:order item operation setup_hours run_hours date end_date
mes_sap_confirmations:order item good_qty scrap_qty date
mes_kr_daily_log:reported_time item_name qty operation
mes_kr_defects:bucket qty scrap_qty item_name
mes_kr_weekly_status:bucket good_qty scrap_qty
mes_oee:resource load_duration run_duration idle_duration
erp_kr_sales:order item date qty
erp_kr_po:order item date qty unit
erp_kr_stock:item location opening_qty stock_qty
erp_stock_kurbel:item stock_qty
'''.strip().splitlines())}
MISSING_FACTS = {
    'bom': ('BOM_ID', 'APPROVED_REVISION', 'EFFECTIVE_FROM', 'ACTIVE_STATUS', 'APPROVED_MASTER'),
    'inventory': ('SNAPSHOT_DATE', 'WAREHOUSE_SCOPE', 'BUSINESS_DEFINITION_OF_ALLOCATION'),
    'monthly_demand': ('EXECUTED_SALE', 'RETURNS_AND_CANCELLATIONS', 'SALES_UNIT'),
}
MONTHS = {month: i for i, month in enumerate('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(), 1)}


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True, allow_nan=False).encode('utf8')


def load_fixture(path):
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == '.gz' else path.read_text(encoding='utf8'))


def geometry(area):
    return tuple(area[key] for key in POSITION)


def reference_field(template, role):
    if template.startswith('mes_') and role in {'product_name', 'work_center'}:
        return {'product_name': 'item_name', 'work_center': 'resource'}[role]
    if template == 'crp_sap_cm01' and role == 'planning_week':
        return 'bucket'
    return ROLE_FIELDS.get(role)


def ordinary_value(cell, field):
    value = cell.value
    if value is None or str(value).strip() in {'', '-', '—'}:
        return None
    if cell.data_type in ('f', 'e'):
        raise ValueError('FORMULA_OR_ERROR_REQUIRES_CONFIRMATION')
    if isinstance(value, datetime):
        return value.date().isoformat() if field in CALENDAR_FIELDS else str(value)
    if isinstance(value, (date, time)):
        return value.isoformat()
    value = str(value).strip()
    if field in CALENDAR_FIELDS:
        return date.fromisoformat(value.replace('.', '-').replace('/', '-')).isoformat()
    if field == 'level' and (match := re.fullmatch(r'(\.+)(\d+)', value)):
        if len(match[1]) != int(match[2]):
            raise ValueError('HIERARCHY_DEPTH_CONFLICT')
        return str(int(match[2]))
    if field == 'week_start' and (match := re.fullmatch(r'(\d{1,2})-([A-Za-z]{3})', value)):
        day = date(2000, MONTHS[match[2].title()], int(match[1]))
        return day.strftime('--%m-%d')
    if field in {'period', 'qty', 'level'} or field.endswith(('_qty', '_pct', '_hours', '_days', '_duration')):
        number = Decimal(value.removesuffix('%').replace(',', '').replace('(', '-').replace(')', ''))
        if field.endswith('_pct') and isinstance(cell.value, (int, float)) and '%' in cell.number_format:
            number *= 100
        return format(number.normalize(), 'f') if number else '0'
    return value


def adjacent_evidence(sheet, area, labels):
    found = {}
    for row_no in range(area['header_row'] - 1, max(area['header_row'] - 5, 0), -1):
        for cell in sheet[row_no]:
            if not isinstance(cell.value, str):
                continue
            head, sep, tail = cell.value.partition(':')
            label = head.strip()
            if label not in labels or label in found:
                continue
            neighbors = (sheet.cell(row_no, column) for column in range(cell.column + 1, cell.column + 4))
            neighbor = next((item for item in neighbors if item.value is not None), None)
            first, value = (cell, tail.strip()) if sep else (neighbor, neighbor.value) if neighbor else (None, None)
            if value is not None and first.data_type not in ('f', 'e'):
                found[label] = (str(value).strip(), first.coordinate)
    return found


def root_evidence(sheet, area, template):
    if template not in {'bom_sap_multilevel', 'bom_kr_form'}:
        return None
    label = 'Material' if template == 'bom_sap_multilevel' else '모품목'
    item = adjacent_evidence(sheet, area, {label}).get(label)
    return item if item and re.fullmatch(r'[A-Z0-9]+(?:[-_][A-Z0-9]+)+', item[0]) else None


def references(sheet, area, template, columns):
    fields = [(entry['col'], reference_field(template, entry['role'])) for entry in columns]
    root = root_evidence(sheet, area, template)
    stack, records, rejected = {}, [], []
    for row in range(area['data_start_row'], area['data_end_row'] + 1):
        values, periods, origins = {}, [], {}
        for column, field in fields:
            if field is None:
                continue
            cell = sheet.cell(row, column)
            value = ordinary_value(cell, field)
            if value is None:
                continue
            if field == 'period':
                periods.append({'period_label': str(sheet.cell(area['header_row'], column).value).strip(),
                                'source_col': column, 'value': value})
            else:
                values[field], origins[field] = value, cell.coordinate
        if not values and not periods:
            continue
        if values.get('end_date') and values.get('date') and values['end_date'] < values['date']:
            rejected.append({'row': row, 'reason': 'END_BEFORE_START', 'cells': [origins['date'], origins['end_date']]})
            continue
        if root and 'parent_item' not in values:
            level = int(values.get('level', 1))
            parent = root if level == 1 else stack.get(level - 1)
            if parent:
                values['parent_item'], origins['parent_item'] = parent
                stack[level] = (values['component_item'], origins['component_item'])
                for depth in list(stack):
                    if depth > level:
                        del stack[depth]
        required = REQUIRED[template]
        missing = [field for field in required if (not periods if field == 'period' else field not in values)]
        if missing:
            rejected.append({'row': row, 'reason': 'REQUIRED_VALUE_UNKNOWN', 'fields': missing})
            continue
        records.append({'row': row, 'values': values, 'periods': periods, 'cells': origins})
    return records, rejected, root


def sheet_values(sheet):
    # Number formats affect dates and unit-bearing percentages. Empty formatting has no business value.
    return {(cell.row, cell.column): (cell.data_type, cell.value, cell.number_format)
            for cells in sheet.iter_rows() for cell in cells if cell.value is not None}


def gold_candidate(index, key, doc, workbook, master_observations):
    filename, entity, _, area = key
    expected_table = next((t for t in doc['tables'] if geometry(t['range']) == geometry(area)), None)
    copied = expected_table is None
    sheet = workbook[area['sheet']]
    if copied:
        main = workbook[doc['canonical_sheet']]
        if sheet.title == main.title or sheet_values(sheet) != sheet_values(main):
            raise ValueError(f'Unadjudicated noncanonical candidate {index}: {filename}, {geometry(area)}')
        span = {**area, 'sheet': main.title}
        expected_table = next(t for t in doc['tables'] if geometry(t['range']) == geometry(span))
    columns = expected_table['columns']
    template = doc['template']
    brief = {'id': index, 'expected_category': doc['category'], 'template': template,
             'target_table': {'workbook_reference': 'workbook_reference_record', 'bom': 'bom_header,bom_line'}.get(entity, entity),
             'columns': [{k: c[k] for k in ('col', 'cell', 'header', 'role', 'target', 'state')} for c in columns],
             'rows': [], 'excluded_rows': [], 'required_origins': {}, 'unknown_facts': []}
    if copied:
        brief.update(decision='NON_TARGET', reason='IDENTICAL_ARCHIVE_SHEET', canonical_sheet=doc['canonical_sheet'])
    elif entity is None:
        brief.update(decision='NON_TARGET', reason='OUTSIDE_REGISTRATION_CONTRACT')
    elif entity in MISSING_FACTS:
        brief.update(decision='HOLD', reason='SOURCE_BUSINESS_FACT_REQUIRED', unknown_facts=MISSING_FACTS[entity])
        if root := root_evidence(sheet, area, template):
            brief['required_origins']['parent_item'] = {'cell': root[1], 'value': root[0], 'method': 'EXPLICIT_BLOCK_LABEL'}
        if entity == 'bom':
            for label, (value, location) in adjacent_evidence(sheet, area, {'기준수량', 'Base Qty (EA)'}).items():
                brief['required_origins']['base_qty'] = {'cell': location, 'value': value, 'label': label, 'method': 'EXPLICIT_BLOCK_LABEL'}
        if entity == 'inventory' and template == 'erp_kr_stock':
            positions = {c['role']: c['col'] for c in columns}
            for row in range(area['data_start_row'], area['data_end_row'] + 1):
                cells = [sheet.cell(row, positions[role]) for role in ('initial_stock', 'receipts', 'issues', 'closing_stock')]
                values = [ordinary_value(cell, 'qty') for cell in cells]
                if all(value is not None for value in values):
                    start, received, issued, closing = map(Decimal, values)
                    if start + received - issued != closing:
                        brief['excluded_rows'].append({'row': row, 'reason': 'STOCK_ROLL_FORWARD_CONFLICT',
                                                       'cells': [cell.coordinate for cell in cells]})
                    if closing < 0:
                        brief['excluded_rows'].append({'row': row, 'reason': 'NEGATIVE_PHYSICAL_CLOSING_STOCK',
                                                       'cells': [cells[-1].coordinate]})
    elif entity in ('product', 'material'):
        brief.update(decision='REVIEW', reason='MASTER_DUPLICATE_OR_CONFLICT_REQUIRES_RECONCILIATION',
                     transformation='ACCOUNT_TYPE_SPLIT_AND_UNIQUE_ITEM_RECONCILIATION')
        brief['columns'] = master_columns(brief['columns'], entity)
        brief['observed_rows'] = master_observations
    else:
        assert entity == 'workbook_reference'
        records, excluded, root = references(sheet, area, template, columns)
        brief.update(reference_kind=KINDS[template], rows=records, excluded_rows=excluded,
                     decision=('PARTIAL' if records else 'HOLD') if excluded else 'AUTO',
                     reason='ROW_VALIDATION' if excluded else 'SOURCE_FACTS_AVAILABLE',
                     transformation='SOURCE_ROWS_WITH_PERIOD_SERIES' if any(c['role'].endswith('_bucket') for c in columns) else 'SOURCE_ROWS')
        for column in brief['columns']:
            column['db_field'] = reference_field(template, column['role'])
        for field in REQUIRED[template]:
            matching = [c['cell'] for c in brief['columns'] if c['db_field'] == field]
            if matching:
                brief['required_origins'][field] = {'cells': matching, 'method': 'TABLE_HEADER'}
        if root:
            brief['required_origins']['parent_item'] = {'cell': root[1], 'value': root[0], 'method': 'EXPLICIT_BLOCK_LABEL'}
    return brief


def master_columns(columns, entity):
    fields = {'mixed_item': f'{entity}_id', 'mixed_name': f'{entity}_name', 'mixed_unit': 'base_unit', 'safety_stock': 'safety_stock_qty'}
    return [{**column, 'db_field': fields.get(column['role'])} for column in columns]


def master_rows(sheet, area, columns):
    roles = {c['role']: c['col'] for c in columns}
    for row in range(area['data_start_row'], area['data_end_row'] + 1):
        facts = {role: sheet.cell(row, roles[role]) for role in ('mixed_item', 'mixed_name', 'mixed_unit', 'safety_stock', 'account_type', 'enabled')}
        entity = 'product' if facts['account_type'].value == '제품' else 'material'
        values = {c['db_field']: ordinary_value(facts[c['role']], c['db_field']) for c in master_columns(columns, entity) if c['db_field']}
        if values['base_unit']:
            values['base_unit'] = values['base_unit'].upper()
        if entity == 'product':
            values['product_type'] = None
        yield {'entity': entity, 'row': row, 'values': values, 'account_type': facts['account_type'].value,
               'enabled': facts['enabled'].value, 'cells': {role: cell.coordinate for role, cell in facts.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalog', type=Path)
    parser.add_argument('candidate_keys', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    keys = load_fixture(args.candidate_keys)['keys']
    docs = load_fixture(args.catalog)['data']
    assert sha256(encode(keys)).hexdigest() == MANIFEST_SHA
    assert sha256(encode(docs)).hexdigest() == CATALOG_SHA
    hashes = verify_inbox()
    assert {d['file']: d['sha256'] for d in docs} == hashes
    labels = json.loads(subprocess.check_output(['git', 'show', f'{SOURCE}:{INBOX.parent.as_posix()}/labels.json']))['files']
    assert {entry['file']: (entry['category'], entry['template']) for entry in labels} == {
        d['file']: (d['category'], d['template']) for d in docs}
    by_file = defaultdict(list)
    for index, key in enumerate(keys):
        assert key[3]['source_sha256'] == hashes[key[0]]
        by_file[key[0]].append((index, key))
    candidates, observations = {}, defaultdict(list)
    for doc in docs:
        filename = doc['file']
        workbook = load_workbook(INBOX / filename)
        try:
            master = []
            if doc['template'] == 'erp_kr_item':
                table, = doc['tables']
                master = list(master_rows(workbook[table['range']['sheet']], table['range'], table['columns']))
                for row in master:
                    observations[row['entity'], row['values'][f"{row['entity']}_id"]].append((filename, row))
            for index, key in by_file[filename]:
                candidates[index] = gold_candidate(index, key, doc, workbook, [r for r in master if r['entity'] == key[1]])
        finally:
            workbook.close()
    for candidate in candidates.values():
        if 'observed_rows' not in candidate:
            continue
        entity = candidate['target_table']
        for row in candidate['observed_rows']:
            item = row['values'][f'{entity}_id']
            scoped = observations[entity, item]
            versions = {encode({**observation['values'], 'enabled': observation['enabled'], 'account_type': observation['account_type']})
                        for _, observation in scoped}
            row['decision'] = 'CONFLICT_REQUIRES_OWNER' if len(versions) > 1 else 'APPROVABLE_UNIQUE_VALUE'
            if len(versions) > 1:
                row['conflict_locations'] = [[file, observation['row']] for file, observation in scoped]
    result = {'source_commit': SOURCE, 'catalog_sha256': CATALOG_SHA, 'candidate_sha256': MANIFEST_SHA, 'keys': keys,
              'documents': [dict(file=d['file'], sha256=d['sha256'], category=d['category'], template=d['template'],
                                 tables=[{'range': t['range'], 'columns': [{k: c[k] for k in ('col', 'state', 'target')}
                                                                          for c in t['columns']]} for t in d['tables']]) for d in docs],
              'candidates': [candidates[i] for i in range(len(keys))]}
    with args.output.open('xb') as output, gzip.GzipFile(filename='', fileobj=output, mode='wb', mtime=0) as compressed:
        compressed.write(encode(result))
    print(Counter(c['decision'] for c in candidates.values()), 'expected source rows', sum(len(c['rows']) for c in candidates.values()))


if __name__ == '__main__':
    main()

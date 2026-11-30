"""Read external source facts from an explicit workbook range."""
import datetime as dt
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re

from app.config import get_settings
from app.ingest.mapping import ABSOLUTE_COLUMN, norm_header
from app.ingest.parsing import FileError, col_letter
from app.ingest.pipeline import (
    FieldMappingOut, FileOut, IssueOut, LocationOut, MappingHoldOut, PreviewOut, ReferenceRecordOut, SheetOut,
)
from app.ingest.reference_profiles import DATE_FIELDS, NUMBER_FIELDS, PROFILES, aliases
from app.ingest.reference_learning import trained_anchor
from app.ingest.source_metadata import table_metadata
from app.ingest.xlsx_layout import parse_selected_xlsx


ENTITY = 'workbook_reference'
REFERENCE_REASON = '원천 업무 자료로 등록합니다. 수요예측·생산계획 입력에는 직접 사용되지 않습니다.'
PERIOD_HEADER = re.compile(r'(?:WK\s*|WEEK\s*|PERIOD\s*)?\d{1,3}|(?:0?[1-9]|1[0-2])월|\d{1,2}/\d{1,2}', re.I)
DECIMAL_TEXT = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]+)?|[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?)')
MONTHS = {name: month for month, name in enumerate('jan feb mar apr may jun jul aug sep oct nov dec'.split(), 1)}
SIGNED = {'net_change_qty', 'available_qty', 'remaining_hours', 'stock_qty'}


def calculated_values(kind, values):
    """Derive optional displays from the same row's hours without overwriting a source value."""
    if kind == 'CAPACITY_LOAD':
        field, inputs, code, operation = 'remaining_hours', ('available_hours', 'required_hours'), 'REMAINING_HOURS_V1', Decimal.__sub__
    elif kind == 'CAPACITY_OPERATION':
        field, inputs, code, operation = 'required_hours', ('setup_hours', 'run_hours'), 'OPERATION_HOURS_V1', Decimal.__add__
    else:
        return {}
    if field in values or not all(key in values for key in inputs):
        return {}
    first, second = (Decimal(values[key]) for key in inputs)
    calculated = operation(first, second)
    if abs(calculated) >= 10**14:
        return {}
    return {field: {'value': format(calculated.normalize(), 'f') if calculated else '0',
                    'origin': 'CALCULATED_RULE', 'rule': code, 'source_fields': list(inputs)}}
METRICS = {
    'RCCP': {'capacityload', 'availcap', 'requiredhours', 'availablehours', 'loadratio', '요구능력', '필요시간', '부하율',
             'requiredcapacity', 'availablecapacity', '가용시간', '소요시간', '부하시간', '필요공수', '가용공수', '잔여능력',
             '가용능력', '소요공수', '보유공수', '소요능력', '보유능력'},
    'MRP': {'grossrequirements', 'scheduledreceipts', 'projectedonhand', 'projectedavailablebalance', 'netrequirements',
            'plannedorderreceipts', 'plannedorderreleases', 'leadtime', 'grossreq', 'netreq', 'scheduledreceipt',
            'plannedorderrelease', 'plannedorderreceipt', 'onhand', 'onhandinventory', 'projectedavailable'},
    'MPS': {'forecast', 'demandforecast', 'customerorders', 'actualdemand', 'mps', 'atp', 'availabletopromise',
            'masterschedule', 'masterproductionschedule', 'production', 'productionquantity', 'projectedavailableinventory',
            'projectedavailablebalance', 'pab', 'allocated', 'reserved', 'unplanned', 'netdemand', 'firmplannedorder', 'plannedorder'},
}


def _schema_candidates(sheet, category, overrides, *, learned=False):
    headers = {h.col: h for h in sheet.header if h.name}
    for p in PROFILES:
        if category and p.document != category:
            continue
        policy = aliases(p)
        found = {}
        repeated = set()
        for h in headers.values():
            field = policy.get(norm_header(h.name))
            if field is None and p.wide and p.document == 'MPS' and re.match(r'safety\s*stock\s*:', h.name, re.I):
                field = 'metric'
            if field in found:
                repeated.add(field)
            elif field:
                found[field] = h
        if p.wide:
            buckets = [h for h in headers.values() if PERIOD_HEADER.fullmatch(h.name.strip())]
            if len(buckets) < 2:
                continue
        else:
            buckets = []
        if not (set(p.required) & found.keys()):
            continue
        exact_count = len(found)
        used_overrides = set()
        if (repeated - overrides.keys()):
            continue
        for field, value in overrides.items():
            if field not in p.fields:
                break
            if value == '@exclude':
                found.pop(field, None)
                continue
            candidates = [h for h in headers.values() if value == ABSOLUTE_COLUMN + col_letter(h.col)
                          or norm_header(value) == norm_header(h.name)]
            if len(candidates) != 1:
                break
            found[field] = candidates[0]
            used_overrides.add(field)
        else:
            inference = None
            if learned and len(p.required) >= 3 and len(missing := set(p.required) - found.keys()) == 1:
                field, = missing
                occupied = {h.col for h in [*found.values(), *buckets]}
                if anchor := trained_anchor(sheet, field, p.document, occupied):
                    header, digest = anchor
                    found[field] = header
                    inference = {'field': field, 'col': header.col, 'model_sha256': digest}
            if set(p.required) <= found.keys() and len({h.col for h in found.values()}) == len(found):
                evidence = 0
                if p.wide and 'metric' in found:
                    index = next(i for i, h in enumerate(sheet.header) if h.col == found['metric'].col)
                    labels = {norm_header(row.cells[index].value or '') for row in sheet.rows[:40]}
                    evidence = len(labels & METRICS[p.document])
                    if not evidence:
                        continue
                yield (len(p.required), evidence, exact_count), p, found, buckets, used_overrides, inference


def _schema(sheet, category, overrides):
    choices = sorted(_schema_candidates(sheet, category, overrides), key=lambda choice: choice[0], reverse=True)
    if not choices and not overrides and get_settings().workbook_reference_model_enabled:
        # Preview and batch recreation must discover the same scope, including when the caller omits a category.
        if category and any(_schema_candidates(sheet, None, overrides)):
            return None
        candidates = [choice for choice in _schema_candidates(sheet, None, overrides, learned=True) if choice[-1]]
        if len(candidates) == 1 and (not category or candidates[0][1].document == category):
            return candidates[0][1:]
    if not choices or (len(choices) > 1 and choices[0][0] == choices[1][0]):
        return None
    return choices[0][1:]


def _decimal(cell, field):
    value = cell.value.strip()
    percentage = field.endswith('_pct')
    explicit_percent = value.endswith('%')
    if explicit_percent and percentage:
        value = value[:-1].strip()
    if value.startswith('(') and value.endswith(')'):
        value = '-' + value[1:-1]
    if DECIMAL_TEXT.fullmatch(value) is None:
        raise ValueError('숫자, 소수점 또는 천 단위 표시를 확인하세요.')
    number = Decimal(value.replace(',', ''))
    if percentage and not explicit_percent and cell.kind == 'number' and '%' in (cell.number_format or ''):
        number *= 100
    if abs(number) >= 10**14 or number.as_tuple().exponent < -6:
        raise ValueError('정수 14자리·소수 6자리 범위를 벗어납니다.')
    if field in {'lead_days', 'level'} and number != number.to_integral_value():
        raise ValueError('정수여야 합니다.')
    if number < 0 and field not in SIGNED and field != 'series_qty':
        raise ValueError('음수가 허용되지 않습니다.')
    return format(number.normalize(), 'f') if number else '0'


def _convert(cell, field):
    value = cell.value.strip()
    if field == 'level' and (level := re.fullmatch(r'(\.+)([1-9][0-9]*)', value)):
        if len(level[1]) != int(level[2]):
            raise ValueError('BOM 계층의 깊이와 점 표시가 일치하지 않습니다.')
        return level[2]
    if field in NUMBER_FIELDS:
        return _decimal(cell, field)
    if field == 'week_start':
        # A day and month can be retained as observed without asserting a calendar year.
        if match := re.fullmatch(r'([0-9]{1,2})-([A-Za-z]{3})', value):
            month = MONTHS.get(match[2].lower())
            if not month:
                raise ValueError('월 영문 약어를 확인하세요.')
            return dt.date(2000, month, int(match[1])).strftime('--%m-%d')
        field = 'date'
    if field in DATE_FIELDS:
        try:
            return dt.date.fromisoformat(value).isoformat()
        except ValueError:
            for pattern in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%dT%H:%M:%S', '%Y/%m/%d', '%Y.%m.%d', '%Y%m%d'):
                try:
                    return dt.datetime.strptime(value, pattern).date().isoformat()
                except ValueError:
                    continue
            raise ValueError('연·월·일이 포함된 날짜가 필요합니다.') from None
    if len(value) > 160:
        raise ValueError('업무 식별자 또는 범주가 너무 깁니다.')
    return value


def preview(parsed, category=None, overrides=None, data=None, *, layout=None):
    sheet = parsed.sheets[0]
    schema = _schema(sheet, category, overrides or {})
    if schema is None:
        return None
    profile, mapping, bucket_headers, user_fields, inference = schema
    area = parsed.table_selection
    records, issues = [], []
    provenance = {}
    root_item = None
    if data and profile.document == 'BOM' and 'parent_item' not in mapping:
        metadata, sources, _ = table_metadata(data, area, layout=layout)
        if (candidate := metadata.get('Material')) and len(candidate) <= 160:
            root_item = candidate
            provenance['parent_item'] = sources['Material']
    stack = {}
    for row in sheet.rows:
        cells = {header.col: cell for header, cell in zip(sheet.header, row.cells, strict=True)}
        if any(norm_header(str(cells[h.col].value or '')) in {'total', 'subtotal', '합계', '소계', '총계'}
               for field, h in mapping.items() if field in {'item', 'item_name', 'metric', 'resource', 'position'}):
            continue
        values, series, invalid = {}, [], False
        location = LocationOut(sheet=sheet.name, row=row.row)
        for field, header in mapping.items():
            cell = cells[header.col]
            if field == 'metric' and profile.wide and (not cell.value or norm_header(cell.value) not in METRICS[profile.document]):
                # Notes and secondary table cells are not metrics. An unknown populated series blocks the table.
                if not any(cells[h.col].value for h in bucket_headers):
                    break
            if not cell.value or cell.value.strip() in {'', '-', '—'}:
                continue
            try:
                values[field] = _convert(cell, field)
            except (ValueError, InvalidOperation) as exc:
                if not invalid:
                    issues.append(IssueOut(severity='ERROR', code='REFERENCE_VALUE_INVALID', message=str(exc),
                        field=field, location=location.model_copy(update={'col': header.col})))
                invalid = True
        missing = set(profile.required) - values.keys()
        if profile.kind == 'MATERIAL_EVENT' and norm_header(values.get('event_kind', '')) == 'stock':
            missing.discard('net_change_qty')  # Opening balance is not a quantity movement.
        if profile.wide and 'metric' in values and norm_header(values['metric']) not in METRICS[profile.document]:
            missing.add('metric')
        if not values and not any(cells[h.col].value for h in bucket_headers) and not invalid:
            continue
        if 'date' in values and 'end_date' in values and values['end_date'] < values['date']:
            issues.append(IssueOut(severity='ERROR', code='REFERENCE_DATE_ORDER', message='종료일이 시작일보다 앞섭니다.', location=location))
            continue
        if missing and not invalid:
            issues.append(IssueOut(severity='ERROR', code='REFERENCE_FIELD_MISSING', message='원본 업무 필드 확인: ' + ', '.join(sorted(missing)), location=location))
            continue
        if invalid:
            continue
        for header in bucket_headers:
            cell = cells[header.col]
            if not cell.value or cell.value.strip() in {'', '-', '—'}:
                continue
            try:
                series.append({'period_label': header.name, 'source_col': header.col, 'value': _decimal(cell, 'series_qty')})
            except (ValueError, InvalidOperation) as exc:
                issues.append(IssueOut(severity='ERROR', code='REFERENCE_PERIOD_VALUE_INVALID', message=str(exc),
                    location=location.model_copy(update={'col': header.col})))
                invalid = True
                break
        if invalid or (bucket_headers and not series):
            continue
        if profile.document == 'BOM' and 'parent_item' not in values:
            level = int(values.get('level', '1'))
            parent = root_item if level == 1 else stack.get(level - 1)
            if level < 1 or (level > 1 and not parent):
                issues.append(IssueOut(severity='ERROR', code='REFERENCE_BOM_MISSING_PARENT',
                    message='BOM 계층의 상위 구성품이 지정 범위에 없습니다.', field='level', location=location))
                continue
            if parent:
                values['parent_item'] = parent
            stack = {depth: item for depth, item in stack.items() if depth < level}
            stack[level] = values['component_item']
        values_json = json.dumps([area.model_dump(mode='json'), row.row, [c.value for c in row.cells]],
                                 ensure_ascii=False, separators=(',', ':'))
        records.append(ReferenceRecordOut(reference_kind=profile.kind, document_kind=profile.document, values=values,
            periods=series, location=location, source_row_sha256=hashlib.sha256(values_json.encode()).hexdigest()))
    file = FileOut(name=parsed.filename, format=parsed.format, size_bytes=parsed.size_bytes, sha256=parsed.sha256,
                   meta={'reference_document': profile.document, 'reference_kind': profile.kind,
                         'planning_input': False, 'reference_provenance': provenance,
                         'reference_columns': [{'col': h.col, 'label': h.name} for h in sheet.header if h.name]})
    if inference:
        file.meta['reference_learning'] = inference
    learned_field = inference['field'] if inference else None
    # CRP operation rows are independent source observations. Keep every rejected coordinate,
    # and allow only the clean rows to proceed through the existing explicit approval.
    if profile.kind == 'CAPACITY_OPERATION' and records and issues and all(i.code == 'REFERENCE_DATE_ORDER' for i in issues):
        excluded = [issue.location.row for issue in issues]
        file.meta['reference_partial'] = {'accepted_rows': len(records), 'excluded_rows': excluded}
        issues = [issue.model_copy(update={'severity': 'WARNING', 'code': 'REFERENCE_ROW_EXCLUDED'}) for issue in issues]
    errors = sum(issue.severity == 'ERROR' for issue in issues)
    holds = [] if records or issues else [MappingHoldOut(code='REFERENCE_EMPTY', message='저장 가능한 원천 업무 행이 없습니다.')]
    return PreviewOut(entity=ENTITY, file=file,
        status='HAS_ERRORS' if errors else 'READY_FOR_APPROVAL' if records else 'MAPPING_HOLD',
        blocking_error_count=errors, warning_count=len(issues) - errors, table_selection=area,
        sheets=[SheetOut(name=sheet.name, status='HOLD' if holds else 'MAPPED', header_rows=sheet.header_rows,
            data_rows=len(sheet.rows), validated=not holds, error_rows=errors, valid_records=len(records),
            holds=holds, issues=issues, records=records,
            mapping=[FieldMappingOut(field=f, col=h.col, header=h.name, review_required=f == learned_field,
                method='USER_OVERRIDE' if f in user_fields else 'SUPERVISED_MODEL' if f == learned_field else 'ALIAS_STRONG')
                for f,h in mapping.items()],
            unmapped_headers=[h.name for h in sheet.header if h.name and h not in mapping.values() and h not in bucket_headers])])


def preview_range(filename, data, selection, overrides):
    if selection is None:
        raise FileError('XLSX_RANGE_INVALID', '원천 업무 자료는 원본 XLSX 표 범위를 지정하세요.')
    result = preview(parse_selected_xlsx(filename, data, selection), overrides=overrides, data=data)
    if result is None:
        raise FileError('UNSUPPORTED_ENTITY', '등록할 원천 업무 스키마를 표 머리글과 지정한 열에서 확인할 수 없습니다.')
    return result


def commit(tx, batch_id, actor, records):
    tx.mark_approved(batch_id, actor, len(records))
    return tx.insert_workbook_references(batch_id, records)

"""Source-preserving selected-table conversions shared by preview, revalidation and approval."""
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
import re

from app.ingest.business_tables import business_table
from app.ingest.mapping import MappingHold, map_sheet, norm_header
from app.ingest.parsing import Cell, HeaderCol, col_letter
from app.ingest.validation import normalize_unit, parse_qty
from app.ingest.xlsx_layout import workbook_layout


def block_metadata(data, selection):
    """Read only adjacent key/value rows of this block; never borrow the previous block's header."""
    accepted = {'Material', '모품목', 'Base Qty (EA)', '기준수량'}
    found = {}
    with workbook_layout(data) as book:
        sheet = book[selection.sheet]
        for index in range(selection.header_row - 1, max(0, selection.header_row - 7), -1):
            row = [sheet.cell(index, col).value for col in range(selection.first_col, selection.last_col + 1)]
            if not any(value is not None for value in row):
                continue
            pairs = {}
            for i, value in enumerate(row):
                if isinstance(value, str):
                    key, sep, tail = value.partition(':')
                    if key.strip() in accepted:
                        raw = tail.strip() if sep else (row[i + 1] if i + 1 < len(row) else None)
                        if raw is not None and not str(raw).startswith('='):
                            pairs[key.strip()] = str(raw).strip()
            if not pairs:
                break
            found.update(pairs)
    return found


def standard_quantity(amount, unit, target):
    if amount is None or not unit or not target:
        return None
    if unit == target:
        return amount
    grams = {'g': Decimal(1), 'kg': Decimal(1000), 't': Decimal(1000000)}
    if unit in grams and target in grams:
        return amount * grams[unit] / grams[target]
    return None


def prepare_table(parsed, data, sheet, entity, overrides, master):
    names = [norm_header(h.name or '') for h in sheet.header]
    route = business_table(names)
    if not route:
        return sheet, map_sheet(sheet, overrides, entity)
    if entity != route[1] and not (route[0] == 'mixed' and entity == 'material'):
        mapping = map_sheet(sheet, overrides, entity)
        mapping.status = 'HOLD'
        mapping.holds.insert(0, MappingHold('SOURCE_ROLE_MISMATCH', '표의 업무 구조와 선택한 등록 유형이 다릅니다. 범위와 유형을 확인하세요.'))
        return sheet, mapping
    kind = route[0]
    positions = {key: idx for idx, key in enumerate(names)}
    reasons = {}
    if len(set(filter(None, names))) != sum(bool(name) for name in names):
        mapping = map_sheet(sheet, overrides, entity)
        mapping.status = 'HOLD'
        mapping.holds.insert(0, MappingHold('AMBIGUOUS_SOURCE_COLUMNS', '같은 이름의 원본 열이 여러 개입니다. 표 범위와 머리글을 확인하세요.'))
        return sheet, mapping
    examples = []
    included = []
    groups = {'product': 0, 'material': 0}
    source_fields = {}
    if kind == 'mixed':
        source_fields = {entity + '_id': '품번', entity + '_name': '품명',
                         'base_unit': '재고단위', 'safety_stock_qty': '안전재고량'}
    elif kind == 'flat_bom':
        source_fields = {'product_id': 'upperpartid', 'component_id': 'lowerpartid', 'qty_per': 'quantity'}
    elif kind == 'hierarchy':
        source_fields = {'component_id': 'componentnumber', 'unit': 'un'}
    elif kind == 'block_bom':
        source_fields = {'component_id': next(k for k in ('자품번', '자품목코드', '품목번호') if k in positions),
                         'unit': '단위', 'line_no': 'no',
                         'qty_per': next(k for k in ('소요량', '정미수량', '필요수량') if k in positions)}
    elif kind == 'balance':
        source_fields = {'item_id': '품번', 'on_hand_qty': '재고수량'}
        if '단위' in positions:
            source_fields['unit'] = '단위'
    elif kind == 'physical':
        source_fields = {'item_id': 'part', 'on_hand_qty': 'physicalinventory'}
    metadata = block_metadata(data, parsed.table_selection) if kind in ('hierarchy', 'block_bom') else {}
    parent = metadata.get('모품목') or metadata.get('Material')
    basis = metadata.get('기준수량') or metadata.get('Base Qty (EA)', '')
    base = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)\s*(\S*)', basis)
    base_qty = base.group(1) if base and Decimal(base.group(1)) > 0 else None
    base_unit = normalize_unit(base.group(2) or ('EA' if 'Base Qty (EA)' in metadata else '')) if base else None
    virtual = {}
    if kind == 'block_bom':
        existing = map_sheet(sheet, overrides, entity).fields
        for field, content in [('product_id', parent), ('base_qty', base_qty)]:
            if content and field not in existing and field not in (overrides or {}):
                virtual[field] = content
        if parent and master and parent in master.products and base_unit != master.products[parent].base_unit:
            reasons['BOM_PARENT_UNIT'] = '기준 생산량의 단위와 승인된 모품목 단위가 일치하지 않습니다.'
    stack = {}
    for row in sheet.rows:
        def cell(*keys):
            return next((row.cells[positions[key]] for key in keys if key in positions), Cell(None, 'empty'))
        def value(*keys):
            return cell(*keys).value
        def qty(*keys):
            return parse_qty(cell(*keys), 6)[0]
        line = {'row': row.row}
        if kind == 'mixed':
            account = value('계정구분')
            group = {'제품': 'product', '원재료': 'material', '부재료': 'material'}.get(account)
            if group is None:
                reasons['ACCOUNT_UNKNOWN'] = f'{row.row}행 계정구분을 확인하세요.'
                continue
            groups[group] += 1
            if group != entity:
                continue
            if '사용여부' in positions and value('사용여부') != 'Y':
                reasons['ITEM_USAGE_REVIEW'] = f'{row.row}행 사용 여부 확인이 필요합니다.'
            line.update(item=value('품번'), account=account, unit=normalize_unit(value('재고단위') or ''))
        elif kind in ('flat_bom', 'hierarchy', 'block_bom'):
            child = value('componentnumber', 'lowerpartid', '품목번호', '자품목코드', '자품번')
            raw_qty = qty('compqty', 'quantity', '정미수량', '필요수량', '소요량')
            ancestor = value('upperpartid') if kind == 'flat_bom' else parent
            level = 1
            if kind == 'hierarchy':
                match = re.fullmatch(r'(\.+)([1-9][0-9]*)', value('level') or '')
                level = len(match.group(1)) if match and str(len(match.group(1))) == match.group(2) else 0
                stack = {d: item for d, item in stack.items() if d < level}
                ancestor = parent if level == 1 else stack.get(level - 1)
                if level and child:
                    stack[level] = child
                if level > 1:
                    reasons['BOM_MULTILEVEL_UNSUPPORTED'] = '하위 조립품 기준량과 현재 계획 엔진의 다단계 전개 지원이 필요합니다.'
            unit = normalize_unit(value('단위', 'un') or '')
            if not ancestor or not child or raw_qty is None or raw_qty <= 0 or not unit:
                reasons['BOM_SOURCE_INCOMPLETE'] = '부모·자식, 양수 소요량 또는 구성품 단위를 확인하세요.'
            line.update(parent=ancestor, component=child, level=level, qty_per=raw_qty, unit=unit,
                        base_qty=base_qty if level == 1 else None, base_unit=base_unit if level == 1 else None)
            if master and child in master.materials:
                target = master.materials[child].base_unit
                standard = standard_quantity(raw_qty, unit, target)
                if standard is None:
                    reasons['BOM_UNIT_INCOMPATIBLE'] = '원본 단위에서 승인 마스터 단위로의 환산 근거가 없습니다.'
                else:
                    line.update(standard_qty=standard, standard_unit=target)
                    if kind == 'block_bom' and not {'unit', 'qty_per'}.intersection(overrides or {}):
                        cells = list(row.cells)
                        cells[positions[source_fields['unit']]] = Cell(target, 'text')
                        cells[positions[source_fields['qty_per']]] = Cell(format(standard, 'f'), 'number')
                        row = replace(row, cells=cells)
            if level == 1 and base_qty and base_unit and raw_qty is not None:
                line['qty_per_parent_unit'] = str(Fraction(raw_qty) / Fraction(base_qty))
            if kind == 'block_bom':
                loss = cell('loss율', '손실률', '로스율')
                loss_value = parse_qty(loss, 6)[0]
                label = next((h.name for h in sheet.header if norm_header(h.name or '') in {'loss율','손실률','로스율'}), '') or ''
                if loss_value is not None and '%' in (loss.number_format or ''):
                    line['scrap_rate'] = loss_value
                elif loss_value is not None and '%' in label:
                    line['scrap_rate'] = loss_value / 100
                else:
                    reasons['LOSS_SCALE_UNKNOWN'] = '손실률이 백분율인지 소수인지 확인하세요.'
                if line.get('scrap_rate') is not None and not 0 <= line['scrap_rate'] < 1:
                    reasons['LOSS_RATE_INVALID'] = '손실률은 환산 후 0 이상 1 미만이어야 합니다.'
                if 'scrap_rate' in line:
                    loss_key = next(k for k in ('loss율', '손실률', '로스율') if k in positions)
                    source_fields['scrap_rate'] = loss_key
                    if not overrides or 'scrap_rate' not in overrides or overrides['scrap_rate'] in (
                        sheet.header[positions[loss_key]].name, col_letter(sheet.header[positions[loss_key]].col)
                    ):
                        cells = list(row.cells)
                        cells[positions[loss_key]] = Cell(format(line['scrap_rate'], 'f'), 'number')
                        row = replace(row, cells=cells)
            if not base_qty or not base_unit:
                reasons['BOM_BASIS_UNKNOWN'] = '부모 기준 생산량과 기준 단위를 확인하세요.'
            # These source formats lack governed release fields. Keep the derived edge out of the plan.
            if kind == 'hierarchy':
                reasons['BOM_CATEGORY_UNCONFIRMED'] = 'ERP 품목 범주와 승인된 구성품 유형의 관계 확인이 필요합니다.'
        elif kind in ('balance', 'physical'):
            actual = qty('재고수량', 'physicalinventory')
            line.update(item=value('품번','part'), on_hand_qty=actual, warehouse=value('창고'),
                        unit=normalize_unit(value('단위') or ''))
            if kind == 'balance':
                amounts = [qty(col) for col in ('기초수량', '입고수량', '출고수량')]
                if None in amounts or actual is None or actual < 0 or amounts[0] + amounts[1] - amounts[2] != actual:
                    reasons['STOCK_RECONCILIATION'] = f'{row.row}행의 기초+입고−출고와 비음수 기말 수량을 대조하세요.'
            else:
                line['reserved_source'] = qty('reservedstock')
            if kind == 'balance' and value('창고') not in ('전사합계', '전체창고합계'):
                reasons['STOCK_SCOPE_UNKNOWN'] = '창고별 수량입니다. 동일 기준일의 전체 창고 포함 범위를 확인하세요.'
            if 'allocatedqty' not in positions and '할당재고' not in positions:
                reasons['STOCK_ALLOCATION_UNKNOWN'] = '할당 재고의 정의와 수량이 필요합니다. 미확인 예약량을 0으로 간주하지 않습니다.'
        else:
            reasons['SALES_TRANSFORM_REQUIRED'] = '수주를 직접 월수요로 등록할 수 없습니다. 판매 원장 변환에서 거래 상태·단위·집계 기준을 확인하세요.'
        if virtual:
            row = replace(row, cells=[*row.cells, *(Cell(text, 'text') for text in virtual.values())])
        included.append(row)
        if len(examples) < 5:
            examples.append({k: format(v, 'f') if isinstance(v, Decimal) else v for k, v in line.items()})
    if kind == 'mixed' and not included:
        reasons['NO_MATCHING_ITEMS'] = '선택한 계정에 해당하는 원본 행이 없습니다.'
    appended = [HeaderCol(sheet.header[-1].col + i, field) for i, field in enumerate(virtual, 1)]
    selected = replace(sheet, rows=included, header=[*sheet.header, *appended], width=sheet.width + len(appended))
    defaults = {field: col_letter(sheet.header[positions[key]].col) for field, key in source_fields.items()}
    mapping = map_sheet(selected, {**defaults, **(overrides or {})}, entity)
    for field in defaults.keys() - (overrides or {}).keys():
        if field in mapping.fields:
            mapping.fields[field].method = 'ALIAS_STRONG'
    if reasons:
        mapping.status = 'HOLD'
        mapping.holds[:0] = [MappingHold(code, message) for code, message in reasons.items()]
    parsed.meta['conversion'] = dict(workflow=kind, source_rows=len(sheet.rows), selected_rows=len(included),
                                     groups=groups, examples=examples, header_values=virtual)
    return selected, mapping

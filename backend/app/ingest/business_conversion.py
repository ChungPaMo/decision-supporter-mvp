"""Source-preserving selected-table conversions shared by preview, revalidation and approval."""
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
import re

from app.ingest.business_tables import business_table
from app.ingest.mapping import ABSOLUTE_COLUMN, MappingHold, excluded_columns, map_sheet, norm_header
from app.ingest.parsing import Cell, HeaderCol, col_letter
from app.ingest.source_metadata import table_metadata
from app.ingest.validation import normalize_unit, parse_qty
from app.batches.late_binding_contract import BomEvidence, StockEvidence
from app.ingest.bom_creation import BomCreation


BOM_RELEASE = {'BOM ID': 'bom_id', 'BOM Version': 'bom_version', 'Valid From': 'valid_from',
               'Valid To': 'valid_to', 'BOM Status': 'status', 'Is Active': 'is_active'}


def master_item(master, code):
    if not master or not code:
        return None
    product, material = master.products.get(code), master.materials.get(code)
    if bool(product) == bool(material):
        return None
    return ('PRODUCT', product) if product else ('MATERIAL', material)


def standard_quantity(amount, unit, target):
    if amount is None or not unit or not target:
        return None
    if unit == target:
        return amount
    grams = {'g': Decimal(1), 'kg': Decimal(1000), 't': Decimal(1000000)}
    if unit in grams and target in grams:
        return amount * grams[unit] / grams[target]
    return None


def prepare_table(parsed, data, sheet, entity, overrides, master, *, layout=None, business_evidence=None):
    names = [norm_header(h.name or '') for h in sheet.header]
    route = business_table(names)
    creation = business_evidence if isinstance(business_evidence, BomCreation) else None
    if creation and (not route or route[1] != 'bom' or entity != 'bom'):
        mapping = map_sheet(sheet, overrides, entity)
        mapping.status = 'HOLD'
        mapping.holds.insert(0, MappingHold('NEW_BOM_SOURCE_UNSUPPORTED', '신규 등록에 사용할 BOM 표 구조를 확인하세요.'))
        return sheet, mapping
    if not route:
        return sheet, map_sheet(sheet, overrides, entity)
    if entity != route[1] and not (route[0] == 'mixed' and entity == 'material'):
        mapping = map_sheet(sheet, overrides, entity)
        mapping.status = 'HOLD'
        mapping.holds.insert(0, MappingHold('SOURCE_ROLE_MISMATCH', '표의 업무 구조와 선택한 등록 유형이 다릅니다. 범위와 유형을 확인하세요.'))
        return sheet, mapping
    kind = route[0]
    explicit_overrides = overrides or {}
    positions = {key: idx for idx, key in enumerate(names)}
    excluded = excluded_columns(overrides)
    if excluded:
        indices = {index for index, header in enumerate(sheet.header) if col_letter(header.col) in excluded}
        sheet = replace(sheet, rows=[replace(row, cells=[Cell(None, 'empty') if index in indices else cell
            for index, cell in enumerate(row.cells)]) for row in sheet.rows])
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
        unit_headers = positions.keys() & {'unit', '단위', 'un'}
        if len(unit_headers) == 1:
            source_fields['unit'] = unit_headers.pop()
    elif kind == 'hierarchy':
        source_fields = {'component_id': 'componentnumber', 'unit': 'un', 'qty_per': 'compqty', 'line_no': 'item'}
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
    metadata, metadata_sources, metadata_conflicts = {}, {}, []
    if kind in ('flat_bom', 'hierarchy', 'block_bom', 'balance', 'physical'):
        metadata, metadata_sources, metadata_conflicts = table_metadata(
            data, parsed.table_selection, full_table_link_only=kind == 'flat_bom', layout=layout)
        if kind == 'flat_bom':
            release_labels = BOM_RELEASE.keys() | {'Material', '기준수량', '기준 단위', 'Base Qty (EA)'}
            metadata = {label: value for label, value in metadata.items() if label in release_labels}
            metadata_sources = {label: value for label, value in metadata_sources.items() if label in release_labels}
            metadata_conflicts = [label for label in metadata_conflicts if label in release_labels]
        if metadata_conflicts:
            reasons['SOURCE_METADATA_CONFLICT'] = '표와 연결된 원본 메타데이터의 값이 서로 다릅니다.'
    if isinstance(business_evidence, BomEvidence) and kind in ('flat_bom', 'hierarchy', 'block_bom'):
        evidence = business_evidence
        parents = {row.cells[positions['upperpartid']].value for row in sheet.rows} if kind == 'flat_bom' else {metadata.get('Material')}
        if parents != {evidence.product_id}:
            reasons['EVIDENCE_SCOPE_MISMATCH'] = '확인한 부모 품목과 원본 표의 부모 품목이 일치해야 합니다.'
        else:
            merge_evidence(metadata, reasons, {
                'BOM ID': evidence.bom_id, 'BOM Version': evidence.bom_version,
                'Valid From': evidence.valid_from.isoformat(),
                'Valid To': evidence.valid_to.isoformat() if evidence.valid_to else None,
                'BOM Status': evidence.release_status, 'Is Active': str(evidence.is_active).lower(),
                'Material': evidence.product_id,
            })
            old_basis = metadata.get('기준수량') or metadata.get('Base Qty (EA)')
            new_basis = f'{evidence.base_qty:f} {evidence.base_unit}'
            if old_basis:
                old_amount, _, old_unit = old_basis.partition(' ')
                unit = normalize_unit(old_unit or metadata.get('기준 단위', '') or ('EA' if 'Base Qty (EA)' in metadata else ''))
                try:
                    same_basis = Decimal(old_amount) == evidence.base_qty and unit == evidence.base_unit
                except ArithmeticError:
                    same_basis = False
                if not same_basis:
                    reasons['EVIDENCE_VALUE_CONFLICT'] = '연결한 기준 수량·단위가 원본과 다릅니다.'
            else:
                merge_evidence(metadata, reasons, {'기준수량': new_basis, '기준 단위': evidence.base_unit})
    elif isinstance(business_evidence, StockEvidence) and kind in ('balance', 'physical'):
        merge_evidence(metadata, reasons, {'as_of_date': business_evidence.as_of_date.isoformat(),
                                          'snapshot_scope': business_evidence.warehouse_scope,
                                          'stock_unit': business_evidence.unit})
    parent = metadata.get('Material')
    basis = metadata.get('기준수량') or metadata.get('Base Qty (EA)', '')
    base = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)\s*(\S*)', basis)
    base_qty = base.group(1) if base and Decimal(base.group(1)) > 0 else None
    base_unit = normalize_unit(base.group(2) or metadata.get('기준 단위')
                               or ('EA' if 'Base Qty (EA)' in metadata else '')) if base else None
    if metadata.get('기준수량') and metadata.get('Base Qty (EA)'):
        ea = metadata['Base Qty (EA)']
        if not base_qty or base_unit != 'EA' or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', ea) or Decimal(ea) != Decimal(base_qty):
            reasons['BOM_BASIS_CONFLICT'] = '같은 표의 기준수량·단위 정보가 서로 다릅니다.'
    virtual = {}
    explicit = {}
    original_fields = map_sheet(sheet, overrides, entity).fields
    if creation:
        parents = {row.cells[positions['upperpartid']].value for row in sheet.rows} if kind == 'flat_bom' else {parent}
        if not parents or None in parents or len(parents) != 1 or (parent and parents != {parent}):
            reasons['NEW_BOM_PARENT_AMBIGUOUS'] = '신규 BOM은 표에 근거가 있는 단일 모품목을 요구합니다.'
        elif metadata.keys() & BOM_RELEASE.keys() or original_fields.keys() & set(BOM_RELEASE.values()):
            reasons['NEW_BOM_LEGACY_RELEASE_PRESENT'] = '원본의 개정·효력 정보는 기존 업무 이력 경로에서 확인하세요.'
        else:
            parent, = parents
            explicit = {'product_id': parent, 'base_qty': base_qty,
                        **creation.fields(parent, parsed.table_selection)}
            if not master or not master_item(master, parent) or parent not in master.products:
                reasons['NEW_BOM_PARENT_NOT_APPROVED'] = '모품목과 일치하는 승인 제품 기준정보가 필요합니다.'
            elif base_unit != master.products[parent].base_unit:
                reasons['BOM_PARENT_UNIT'] = '기준 생산량의 단위와 승인된 모품목 단위가 일치하지 않습니다.'
        parsed.meta['new_bom_import'] = creation.provenance(explicit)
        parsed.meta['new_bom_import']['product_id'] = parent
        parsed.meta['new_bom_import']['origin_cells'] = metadata_sources
    elif kind in ('block_bom', 'hierarchy'):
        explicit = {'product_id': parent, 'base_qty': base_qty,
                    **{field: metadata.get(label) for label, field in BOM_RELEASE.items()}}
        if parent and master and parent in master.products and base_unit != master.products[parent].base_unit:
            reasons['BOM_PARENT_UNIT'] = '기준 생산량의 단위와 승인된 모품목 단위가 일치하지 않습니다.'
    elif kind == 'flat_bom' and metadata.keys() & BOM_RELEASE.keys():
        parents = {row.cells[positions['upperpartid']].value for row in sheet.rows}
        if not parent or parents != {parent}:
            reasons['BOM_RELEASE_SCOPE_UNCONFIRMED'] = '연결된 개정 자료의 모품목이 표의 단일 모품목과 일치해야 합니다.'
        elif {'product_id', 'base_qty', *BOM_RELEASE.values()} & explicit_overrides.keys():
            reasons['BOM_RELEASE_SCOPE_UNCONFIRMED'] = '모품목이나 개정 필드를 변경하면 연결된 개정 자료를 다시 확인해야 합니다.'
        elif not base_qty or not base_unit or any(not metadata.get(label) for label in BOM_RELEASE if label != 'Valid To'):
            reasons['BOM_LINKED_RELEASE_INCOMPLETE'] = '연결된 원본에서 개정 정보와 단위가 명시된 양수 기준수량을 확인하세요.'
        else:
            explicit = {'base_qty': base_qty, **{field: metadata.get(label) for label, field in BOM_RELEASE.items()}}
            headers_by_col = {header.col: index for index, header in enumerate(sheet.header)}
            for field in explicit.keys() & original_fields.keys():
                index = headers_by_col[original_fields[field].col]
                if any((row.cells[index].value or '').strip() != (explicit[field] or '') for row in sheet.rows):
                    reasons['SOURCE_METADATA_CONFLICT'] = '표 내부의 개정 정보와 연결된 원본 메타데이터의 값이 다릅니다.'
                    explicit = {}
                    break
            if master and parent in master.products and base_unit != master.products[parent].base_unit:
                reasons['BOM_PARENT_UNIT'] = '기준 생산량의 단위와 승인된 모품목 단위가 일치하지 않습니다.'
    elif kind in ('balance', 'physical'):
        explicit['as_of_date'] = metadata.get('as_of_date')
        if '단위' not in positions and 'unit' not in positions:
            explicit['unit'] = normalize_unit(metadata.get('stock_unit', ''))
    if explicit:
        virtual = {field: value for field, value in explicit.items()
                   if value and field not in original_fields and field not in explicit_overrides}
    item_type = 'component_type' if kind in ('block_bom', 'hierarchy', 'flat_bom') else 'item_type'
    existing_type = original_fields.get(item_type)
    allocation = original_fields.get('allocated_qty') if entity == 'inventory' else None
    allocation_index = next((i for i, header in enumerate(sheet.header) if allocation
                             and header.col == allocation.col and (allocation.method == 'USER_OVERRIDE'
                             or names[i] in {'allocatedqty', 'allocated', '할당재고', '할당수량', '할당량'})), None)
    id_field = 'component_id' if item_type == 'component_type' else 'item_id'
    can_derive_type = kind in ('block_bom', 'hierarchy', 'flat_bom', 'balance', 'physical') and not existing_type and not (
        {item_type, id_field} & explicit_overrides.keys())
    role_evidence = {}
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
            unit = normalize_unit(value('단위', 'un', 'unit') or '')
            if not ancestor or not child or raw_qty is None or raw_qty <= 0 or not unit:
                reasons['BOM_SOURCE_INCOMPLETE'] = '부모·자식, 양수 소요량 또는 구성품 단위를 확인하세요.'
            line.update(parent=ancestor, component=child, level=level, qty_per=raw_qty, unit=unit,
                        base_qty=base_qty if level == 1 else None, base_unit=base_unit if level == 1 else None)
            matched_item = master_item(master, child)
            if matched_item:
                role_evidence[row.row] = matched_item[0]
                line['component_type'] = matched_item[0]
                target = matched_item[1].base_unit
                standard = (None if creation and creation.policy.unit_conversion == 'EXACT' and unit != target
                            else standard_quantity(raw_qty, unit, target))
                if standard is None:
                    reasons['BOM_UNIT_INCOMPATIBLE'] = '원본 단위에서 승인 마스터 단위로의 환산 근거가 없습니다.'
                else:
                    line.update(standard_qty=standard, standard_unit=target)
                    if kind in ('block_bom', 'hierarchy') and not {'unit', 'qty_per', 'component_id'}.intersection(explicit_overrides):
                        cells = list(row.cells)
                        cells[positions[source_fields['unit']]] = Cell(target, 'text')
                        cells[positions[source_fields['qty_per']]] = Cell(format(standard, 'f'), 'number')
                        row = replace(row, cells=cells)
                if creation and matched_item[0] == 'PRODUCT':
                    reasons['BOM_MULTILEVEL_UNSUPPORTED'] = '제품 구성품의 정식 다단계 소요 전개 근거가 필요합니다.'
            elif creation:
                reasons['NEW_BOM_COMPONENT_NOT_APPROVED'] = '원본 구성품별로 일치하는 승인 품목 기준정보가 필요합니다.'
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
                        sheet.header[positions[loss_key]].name, col_letter(sheet.header[positions[loss_key]].col),
                        ABSOLUTE_COLUMN + col_letter(sheet.header[positions[loss_key]].col)
                    ):
                        cells = list(row.cells)
                        cells[positions[loss_key]] = Cell(format(line['scrap_rate'], 'f'), 'number')
                        row = replace(row, cells=cells)
            if not base_qty or not base_unit:
                reasons['BOM_BASIS_UNKNOWN'] = '부모 기준 생산량과 기준 단위를 확인하세요.'
        elif kind in ('balance', 'physical'):
            actual = qty('재고수량', 'physicalinventory')
            item_code = value('품번', 'part')
            matched_item = master_item(master, item_code)
            if matched_item:
                role_evidence[row.row] = matched_item[0]
                line['item_type'] = matched_item[0]
            line.update(item=item_code, on_hand_qty=actual, warehouse=value('창고'),
                        unit=normalize_unit(value('단위', 'unit') or metadata.get('stock_unit', '')))
            if isinstance(business_evidence, StockEvidence):
                if business_evidence.unit and line['unit'] != business_evidence.unit:
                    reasons['EVIDENCE_VALUE_CONFLICT'] = '추가 근거의 단위가 원본 재고 단위와 다릅니다.'
                if kind == 'balance' and value('창고') not in ('전사합계', '전체창고합계'):
                    reasons['EVIDENCE_SCOPE_MISMATCH'] = '창고별 재고에는 전사 합계 확인을 적용할 수 없습니다.'
            if kind == 'balance':
                amounts = [qty(col) for col in ('기초수량', '입고수량', '출고수량')]
                if None in amounts or actual is None or actual < 0 or amounts[0] + amounts[1] - amounts[2] != actual:
                    reasons['STOCK_RECONCILIATION'] = f'{row.row}행의 기초+입고−출고와 비음수 기말 수량을 대조하세요.'
            else:
                line['reserved_source'] = qty('reservedstock')
            if (value('창고') not in ('전사합계', '전체창고합계') and
                    (kind == 'balance' or metadata.get('snapshot_scope') not in ('전사합계', '전체창고합계', 'COMPANY_TOTAL'))):
                reasons['STOCK_SCOPE_UNKNOWN'] = '동일 기준일의 전체 창고 포함 범위를 원본에서 확인해야 합니다.'
            allocated = parse_qty(row.cells[allocation_index], 6)[0] if allocation_index is not None else None
            if allocated is None or allocated < 0:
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
    derived_type = len(role_evidence) == len(included) and bool(included) and can_derive_type
    if kind == 'hierarchy' and not derived_type and not existing_type:
        reasons['BOM_CATEGORY_UNCONFIRMED'] = '구성품 유형은 승인 제품·자재 코드 중 한 유형과만 일치해야 합니다.'
    if derived_type:
        included = [replace(row, cells=[*row.cells, Cell(role_evidence[row.row], 'text')]) for row in included]
    appended = [HeaderCol(sheet.header[-1].col + i, field) for i, field in enumerate(virtual, 1)]
    if derived_type:
        appended.append(HeaderCol(sheet.header[-1].col + len(appended) + 1, item_type))
    selected = replace(sheet, rows=included, header=[*sheet.header, *appended], width=sheet.width + len(appended))
    manual_columns = {item.col: field for field, item in map_sheet(sheet, overrides, entity).fields.items()
                      if item.method == 'USER_OVERRIDE'} if overrides else {}
    defaults = {}
    for field, key in source_fields.items():
        column = sheet.header[positions[key]].col
        if manual_columns.get(column, field) == field and col_letter(column) not in excluded:
            defaults[field] = col_letter(column)
    mapping = map_sheet(selected, {**defaults, **(overrides or {})}, entity)
    for field in defaults.keys() - (overrides or {}).keys():
        if field in mapping.fields:
            mapping.fields[field].method = 'ALIAS_STRONG'
    duplicate_rows = []
    if kind == 'mixed' and mapping.status == 'MAPPED':
        positions = [field.col - selected.header[0].col for field in mapping.fields.values()]
        seen = {}
        unique = []
        for row in selected.rows:
            signature = tuple((row.cells[index].kind, row.cells[index].value) for index in positions)
            if signature in seen:
                duplicate_rows.append({'row': row.row, 'kept_row': seen[signature]})
            else:
                seen[signature] = row.row
                unique.append(row)
        selected = replace(selected, rows=unique)
    if reasons:
        mapping.status = 'HOLD'
        mapping.holds[:0] = [MappingHold(code, message) for code, message in reasons.items()]
    parsed.meta['conversion'] = dict(workflow=kind, source_rows=len(sheet.rows), selected_rows=len(included),
                                     groups=groups, examples=examples, header_values=virtual,
                                     identical_duplicates=len(duplicate_rows), duplicate_examples=duplicate_rows[:20],
                                     metadata_sources=metadata_sources, metadata_conflicts=metadata_conflicts,
                                     approved_type_matches=len(role_evidence))
    return selected, mapping


def merge_evidence(metadata, reasons, values):
    for label, value in values.items():
        if value is None:
            continue
        current = metadata.get(label)
        accepted_scope = label == 'snapshot_scope' and {current, value} <= {'전사합계', '전체창고합계', 'COMPANY_TOTAL'}
        if current is not None and current.casefold() != value.casefold() and not accepted_scope:
            reasons['EVIDENCE_VALUE_CONFLICT'] = '추가 업무 근거와 원본에 적힌 값이 서로 다릅니다.'
        else:
            metadata[label] = current or value

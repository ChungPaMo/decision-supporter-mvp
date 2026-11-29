"""Independent synthetic ERP form families for the offline HOLD follow-up."""
from datetime import date, timedelta
from hashlib import sha256
import random

from app.ingest.mapping import ENTITY_FIELDS
from mapping_research_data import csv_bytes, norm, sha


# Source forms are defined separately from the scorer and never imported by its feature code.
FORMS = {
    'product': [
        ('FG_SKUNO', '판매품 표기명', 'INV_UOM', 'FG_KIND', 'SS_LVL'),
        ('Dispatch catalogue article no.', 'Dispatch catalogue description', 'Stocking U/M', 'Make family flag', 'Buffer floor units'),
        ('완제품 관리코드', '출고품명', '기준수불단위', '제조품 유형', '결품방지재고량'),
    ],
    'material': [
        ('RM_PARTNO', '원부재료 표기명', 'ISSUE_UOM', 'SS_MIN'),
        ('Purchased component identifier', 'Purchased component description', 'Primary counting unit', 'Buffer stock target'),
        ('원부자재 관리코드', '투입재 명칭', '자재 수불 단위', '비상 보유 수량'),
    ],
    'monthly_demand': [
        ('FG_SKUNO', '판매품 표기명', 'FCST_YYYYMM', 'FCST_UNITS', 'PLAN_UOM'),
        ('Delivery product number', 'Delivery article description', 'Forecast accounting month', 'Forecast requirement volume', 'Planning U/M'),
        ('납품 대상 품목 코드', '수요 대상 품명', '예상수요 귀속월', '출고 예상 물량', '수요 산정 단위'),
    ],
    'inventory': [
        ('INV_ITEM_CLASS', 'INV_ITEMNO', 'SNAPSHOT_DT', 'QOH', 'QTY_COMMITTED', 'ATP_NET', 'INV_UOM'),
        ('Warehouse stock class', 'Stock card article number', 'Snapshot closing day', 'Total physical book units', 'Quantity tied to open picks', 'Net uncommitted issue quantity', 'Warehouse counting U/M'),
        ('재고품 구분', '창고 재고코드', '실사 수량 기준일', '예약 포함 현재 보유량', '피킹 예약 수량', '예약 차감 가용량', '재고 집계 단위'),
    ],
    'bom': [
        ('FORMULA_NO', 'FG_SKUNO', 'BOM_REV', 'RELEASE_STATE', 'CURRENT_FLAG', 'EFFECTIVE_FROM_DT', 'EFFECTIVE_TO_DT', 'BATCH_YIELD_QTY', 'COMP_SEQ', 'COMP_KIND', 'COMP_PARTNO', 'INPUT_PER_FG', 'ISSUE_UOM', 'LOSS_FACTOR'),
        ('Blend specification identifier', 'Manufactured parent product number', 'Formula revision', 'Release approval status', 'Enabled flag', 'Start of applicability', 'End of applicability', 'Reference output lot size', 'Component position number', 'Input article class', 'Ingredient component reference', 'Draw quantity for one finished unit', 'Component issue U/M', 'Waste proportion'),
        ('투입 명세 등록번호', '상위 완성품 번호', '구성표 개정차수', '릴리스 승인 구분', '현행 사용 여부', '유효 적용 시작일', '유효 적용 종료일', '배치 기준 생산 수량', '부품 항목 순서', '투입 품목 유형', '하위 자재 품목 번호', '완제품 한 개당 투입량', '투입 계량 단위', '공정 감모율'),
    ],
}
NEGATIVES = (
    ('PO_OPEN_QTY', 'EXTENDED_COST_KRW', 'RMA_QTY', 'SO_ENTRY_DT', 'MEMO_TEXT'),
    ('Outstanding supplier order quantity', 'Financial stock valuation', 'Customer returned units', 'Sales transaction date', 'Operator note'),
    ('미결 발주 수량', '공급 재고 평가 금액', '고객 반품 집계량', '판매전표 입력일', '현장 비고'),
)
BY_ROLE = ('purchase', 'money', 'returns', 'order_date', 'notes')

# The second independent examination uses different form titles, field labels,
# quantities and packaging variants after the first independent set became diagnostic.
TRANSFER_FORMS = {
    'product': [
        ('Shippable goods item code', 'Shippable goods long name', 'Issue UoM code', 'Sellable product type flag', 'Buffer units floor'),
        ('FG_ARTICLE_NO', 'FG_DESCRIPTION', 'PRIMARY_UOM', 'PRODUCT_TYPE_FLAG', 'SAFE_STOCK_QTY'),
        ('완성품 품번 코드', '출하 상품 품명', '기본 계량 단위', '제조품 유형 코드', '최저 안전재고 수량'),
    ],
    'material': [
        ('Inbound raw material code', 'Raw materials description', 'Material default UoM', 'Stock buffer quantity'),
        ('RM_ARTICLE_ID_CODE', 'RM_LONG_NAME', 'WAREHOUSE_UOM', 'SS_FLOOR_UNITS'),
        ('원자재 관리 코드', '구매 자재 품명', '창고 기준 계량 단위', '안전재고 하한량'),
    ],
    'monthly_demand': [
        ('Sale item identifier', 'Sale item description', 'Monthly requirement period', 'Anticipated demand volume', 'Forecast UoM code'),
        ('DEMAND_SKU_CODE', 'DEMAND_ITEM_NAME', 'PLAN_YYYYMM', 'DEMAND_QTY_PLAN', 'DEMAND_UOM_CODE'),
        ('수요 품목 식별 코드', '예측 대상 품명', '월간 수요 귀속월', '예상 출고 수량', '예측 수량 단위'),
    ],
    'inventory': [
        ('Inventory item class code', 'Shelf article identifier', 'Balance snapshot date', 'Physical units including holds', 'Stock blocked for pick', 'Units free after reservations', 'Book UoM'),
        ('STOCK_ITEM_TYPE', 'BALANCE_ITEM_NO', 'BALANCE_AS_OF', 'GROSS_QOH', 'PICK_RESERVED', 'NET_ATP_QTY', 'BALANCE_UOM'),
        ('실사 재고품 구분', '재고 대상 코드', '장부 마감 기준일', '예약 포함 실물 보유량', '출고 예약 수량', '예약 차감 가용 수량', '창고실사 단위'),
    ],
    'bom': [
        ('Recipe master identifier', 'Parent article identifier', 'Blend revision', 'Recipe release status', 'Current flag value', 'Recipe effective from', 'Recipe effective to', 'Recipe yield reference per batch', 'Input position sequence', 'Input component type', 'Input component identifier', 'Issued amount per finished article', 'Issue UoM code', 'Raw material waste fraction'),
        ('RECIPE_MASTER_NO', 'PARENT_SKU_CODE', 'RECIPE_REV_CODE', 'FORMULA_RELEASE_STATE', 'IS_CURRENT_FLAG', 'ACTIVE_EFFECTIVE_FROM', 'ACTIVE_EFFECTIVE_TO', 'REF_LOT_SIZE', 'ISSUE_LINE_NO', 'COMPONENT_TYPE_CODE', 'COMPONENT_PART_CODE', 'ISSUE_QTY_PER_PARENT', 'ISSUE_BASE_UOM', 'MATERIAL_LOSS_FRACTION'),
        ('배합 명세 등록번호', '상위 완성품 관리번호', '자재구성 개정차수', '배합 승인 구분', '배합 사용 여부', '배합 적용 시작일', '배합 적용 종료일', '배치 기준 완성 수량', '자재 항목 순서', '투입 원자재 품목 유형', '하위 자재 코드', '완성품 개당 원단 소요량', '원단 수불 단위', '투입 공정 손실률'),
    ],
}
TRANSFER_NEGATIVES = (
    ('Supplier order backlog units', 'Posted conversion cost', 'Customer return pieces', 'Order captured timestamp', 'Workbook memo'),
    ('PO_FOLLOWUP_UNITS', 'STOCK_VALUE_COST', 'RMA_POSTED_UNITS', 'SO_ENTRY_TIMESTAMP', 'SOURCE_MEMO'),
    ('업체 발주 수량', '창고 평가 금액', '반품 접수 수량', '주문 전표 입력일', '현장 승인 비고'),
)

CONFIRMATION_FORMS = {
    'product': [
        ('Sellable catalog ID', 'Customer-facing item name', 'Inventory UoM', 'Manufactured product type', 'Minimum stock buffer'),
        ('출하품 등록 코드', '판매 가능한 품목명', '기준단위', '완성품 유형', '최소 안전재고 수량'),
        ('FG_PRODUCT_KEY', 'FG_DISPLAY_NAME', 'MASTER_UOM', 'SHIPPABLE_PRODUCT_TYPE', 'REQUIRED_BUFFER_QTY'),
    ],
    'material': [
        ('Raw part identifier', 'Ingredient full description', 'Receiving UoM', 'Material safety stock requirement'),
        ('원재료 자재 식별 코드', '원자재 상세 명칭', '관리 계량 단위', '안전재고 보유 하한'),
        ('RM_STOCK_PARTNO', 'MATERIAL_DISPLAY_NAME', 'STORES_UOM', 'RM_MINIMUM_BUFFER'),
    ],
    'monthly_demand': [
        ('Customer item product code', 'Ship item description', 'Monthly forecast bucket', 'Forecast demand qty', 'Ordering UoM'),
        ('출고 수요 품목코드', '계획 대상 품목 명칭', '예측 계획월', '월간 요구량', '수요계획 수량단위'),
        ('PLAN_PRODUCT_KEY', 'PLAN_SKU_DESCRIPTION', 'FCST_PERIOD_YYYYMM', 'CUSTOMER_REQUIREMENT_QTY', 'FCST_ORDER_UOM'),
    ],
    'inventory': [
        ('Inventory record type class', 'Stocked article ID code', 'Physical count snapshot day', 'Actual balance including reserved', 'Picking reservation quantity', 'Available units net of holds', 'Stock record UoM'),
        ('재고품 유형 구분', '실사 대상 재고 코드', '재고 실사 기준일', '실물 총 현재 보유량', '선출고 예약 수량', '출고 가능 가용 수량', '실사 재고 단위'),
        ('WAREHOUSE_ITEM_TYPE', 'STOCKED_ARTICLE_CODE', 'COUNT_SNAPSHOT_DT', 'BIN_GROSS_QTY', 'PICK_BLOCKED_QTY', 'BIN_AVAILABLE_QTY', 'WAREHOUSE_COUNT_UOM'),
    ],
    'bom': [
        ('Assembly recipe identifier', 'Production parent code', 'Manufacturing recipe revision', 'Release status code', 'Current use flag', 'Recipe effective from date', 'Recipe effective to date', 'Nominal lot size reference', 'Ingredient position ordinal', 'Component class', 'Ingredient issue identifier', 'Material amount consumed per output unit', 'Consumption UoM', 'Expected scrap fraction'),
        ('공정 배합 등록번호', '상위 제품 식별 코드', '생산명세 개정차수', '공정 승인 구분', '배합 현재 사용 여부', '배합 유효 시작일', '배합 유효 종료일', '배치 기준 수율 수량', '자재 순번 항목 순서', '구성 품목 유형', '하위 자재 식별코드', '제품 1개당 자재 소요량', '배합 소요 단위', '원재료 공정 감모율'),
        ('ASSEMBLY_BOM_MASTER_ID', 'MANUFACTURED_PARENT_KEY', 'RECIPE_VER_REV', 'SPEC_RELEASE_STATE', 'CURRENT_RECIPE_FLAG', 'RECIPE_EFFECTIVE_FROM_DT', 'RECIPE_EFFECTIVE_TO_DT', 'STANDARD_BATCH_YIELD', 'COMPONENT_LINE_SEQ', 'BOM_COMPONENT_CLASS', 'ISSUED_COMP_CODE', 'MATERIAL_INPUT_PER_OUTPUT', 'RM_ISSUE_UOM', 'SCRAP_LOSS_RATIO'),
    ],
}
CONFIRMATION_NEGATIVES = (
    ('Open purchase quantity', 'Procurement price per unit', 'Returned shipment volume', 'Transaction capture date', 'Dispatch notes'),
    ('입고품 발주 수량', '통화별 환산 금액', '출고품 반품 수량', '수주 전표 입력일', '검수 메모 비고'),
    ('PO_SUBMIT_QTY', 'EXTENDED_PRICE_USD', 'RMA_PICKUP_UNITS', 'ORDER_CAPTURED_AT', 'SOURCE_NOTES_FIELD'),
)


def make_values(field, size, rng, *, transfer=False):
    numbers = {
        'on_hand_qty': [str(128 + 7 * i) for i in range(size)],
        'allocated_qty': [str(19 + 2 * i) for i in range(size)],
        'available_qty': [str(109 + 5 * i) for i in range(size)],
        'scrap_rate': [f'0.0{i + 1}' for i in range(size)],
        'qty_per': [f'{i + 2}.12{rng.randrange(1, 9)}' if transfer else f'{i + 2}.125' for i in range(size)],
    }
    constants = {'item_type': 'PRODUCT', 'component_type': 'MATERIAL', 'product_type': 'FINISHED',
                 'status': 'APPROVED', 'is_active': 'TRUE', 'bom_version': 'R02', 'unit': 'EA',
                 'base_unit': 'EA', 'valid_to': '2036-12-31', 'notes': 'verified at shift close'}
    if field in numbers:
        return numbers[field]
    if field in constants:
        return [constants[field]] * size
    if field in ('as_of_date', 'valid_from', 'order_date'):
        return [(date(2036, 7 if transfer else 4, 9) + timedelta(days=i)).isoformat() for i in range(size)]
    if field == 'period':
        return [f'2036-{i + 1:02}' for i in range(size)]
    if field == 'line_no':
        return list(map(str, range(10, 10 * (size + 1), 10)))
    if field.endswith('_name'):
        return [f'{rng.choice(("Liner", "Spacer", "Protective web", "Short roll"))} {i + 1}' for i in range(size)]
    if field.endswith('_id'):
        prefix = {'product_id': 'FG', 'item_id': 'FG', 'material_id': 'RM', 'component_id': 'RM', 'bom_id': 'BOM'}[field]
        return [f'{prefix}-{rng.randrange(100, 999)}-{i + 1:02}' for i in range(size)]
    return [str(rng.randrange(20, 450)) + '.50' for _ in range(size)]


def independent_panel(previous, *, round_name='first'):
    old_headers = {norm(c['header']) for doc in previous for c in doc['columns']}
    canonical = {norm(f) for schema in ENTITY_FIELDS.values() for f in schema}
    docs = []
    forms, distractors, tag = {
        'first': (FORMS, NEGATIVES, 'followup'),
        'transfer': (TRANSFER_FORMS, TRANSFER_NEGATIVES, 'transfer'),
        'confirmation': (CONFIRMATION_FORMS, CONFIRMATION_NEGATIVES, 'confirmation'),
    }[round_name]
    for entity, families in sorted(forms.items()):
        fields = ENTITY_FIELDS[entity]
        for family, headers in enumerate(families):
            for variant in range(4):
                rng = random.Random(f'{tag}-v1/{entity}/{family}/{variant}')
                size = 4 + variant
                columns = []
                for field, header in zip(fields, headers, strict=True):
                    if variant == 2 and not fields[field]['required']:
                        continue
                    if variant == 3 and field == next(f for f, opts in fields.items() if opts['required']):
                        continue
                    sample = make_values(field, size, rng, transfer=round_name != 'first')
                    ratio = field == 'scrap_rate' and variant == 1
                    if ratio:
                        sample = [f'{i + 1}%' for i in range(size)]
                    columns.append(dict(header=header, values=sample, expected=None if ratio else field,
                                        semantic=field, scenario='percentage_transform' if ratio else 'direct',
                                        state='TRANSFORM_REQUIRED' if ratio else 'DIRECT_MAPPING_READY'))
                for role, header in zip(BY_ROLE, distractors[family], strict=True):
                    columns.append(dict(header=header, values=make_values(role, size, rng, transfer=round_name != 'first'),
                                        expected=None, semantic=None, scenario=role, state='HOLD'))
                rng.shuffle(columns)
                if variant == 0 and entity in ('bom', 'inventory'):
                    source = next(c for c in columns if c['expected'] and c['header'] == headers[0])
                    source.update(expected=None, semantic=None, scenario='ambiguous_duplicate', state='HOLD')
                    columns.append(dict(source, values=list(source['values'])))
                d = dict(id=f'hold-{tag}-{entity}-{family}-{variant}', family=f'{tag}/{entity}/{family}',
                         document_type=entity, entity=entity,
                         title={'bom': 'Engineering composition register', 'inventory': 'Warehouse balances',
                                'monthly_demand': 'Forecast quantities', 'product': 'Finished catalogue',
                                'material': 'Procurement catalogue'}[entity], columns=columns)
                d['csv_sha256'] = sha256(csv_bytes(d)).hexdigest()
                docs.append(d)
    headers = {norm(c['header']) for doc in docs for c in doc['columns']} - canonical
    if headers & old_headers:
        raise ValueError(f'Repeated noncanonical header in independent forms: {sorted(headers & old_headers)}')
    return {'version': f'hold-{tag}-independent-v1', 'documents': docs, 'sha256': sha(docs)}

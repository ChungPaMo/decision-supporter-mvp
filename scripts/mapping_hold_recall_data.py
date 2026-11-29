"""Frozen research-only form families with separate semantic and direct labels."""
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
import random

from app.ingest.mapping import ENTITY_FIELDS
from mapping_research_data import csv_bytes, norm, sha

VERSION = 'manufacturing-hold-recall-v1'
SPLITS = {'train': 9, 'development': 7, 'calibration': 7, 'independent': 12}

# These are source form labels. The scorer and its feature builders do not import this vocabulary.
HEADERS = {
    'product_id': ('완제품 유통품번', 'Saleable SKU registry key', 'FG 출고 식별부호', 'Artikel key for finished dispatch'),
    'product_name': ('완제품 전표 명칭', 'Merchandise invoice title', 'FG 인쇄 라벨 명칭', 'Finished article register caption'),
    'material_id': ('투입재 관리품번', 'Raw goods supply register key', 'RM 내부 참조부호', 'Ingredient warehouse article key'),
    'material_name': ('투입재 관리 명칭', 'Procured material receipt description', 'RM 장부 라벨명', 'Ingredient article caption'),
    'base_unit': ('품목 공통 수불단위', 'Master inventory booking measure', 'ITEM 기본 U/M', 'Stock ledger reference measure'),
    'safety_stock_qty': ('재고 유지 보장 하한', 'Stock reserve target level', 'INV 결품 방지 보유치', 'Service floor for physical stock'),
    'period': ('수요 계상 대상 연월', 'Demand planning fiscal bucket', 'SOP 월마감 대상키', 'Sales plan recognition bucket'),
    'demand_qty': ('고객 월별 필요 물량', 'Demand units booked for month', 'SOP 집계 필요량', 'Planned customer requirement aggregate'),
    'bom_id': ('조립 배합지 식별번호', 'Recipe registration number', 'BOM spec 참조번호', 'Manufacturing composition ledger key'),
    'qty_per': ('완성 1개당 소진량', 'Gross material consumed for one output', 'BOM output 1당 불출계수', 'Issued material per yielded article'),
    'line_no': ('배합 명세 내 항목 순번', 'Recipe child row position', 'BOM 투입 Seq#', 'Material item position ordinal'),
    'scrap_rate': ('투입 중 예상 폐기 비중', 'Yield loss as a decimal fraction', 'BOM 공정 불용 지분', 'Fraction of material discarded'),
    'base_qty': ('배합 배치당 양품 기준수량', 'Nominal recipe work lot output', 'BOM lot 기준 산출수', 'Finished yield reference per order'),
    'component_id': ('공정 불출 재료 키', 'Issued composition input article', 'BOM 투입 RM 참조', 'Recipe constituent stock reference'),
    'item_id': ('실사 장부 품목 부호', 'Stock count register article key', 'INV 실물 article 부호', 'Warehouse counted article reference'),
    'as_of_date': ('장부 재고 실사 마감 날짜', 'Closing physical count date', 'INV cutoff 관측일', 'Day balance was observed'),
    'on_hand_qty': ('배정전 실물 수량 전체', 'Physical shelf total including reserved', 'INV gross 보유계수', 'Gross units present on shelf'),
    'allocated_qty': ('출고 예약분 실물 수량', 'Reservation blocked portion of stock', 'INV reserve 기할당 물량', 'Stock already committed for picking'),
    'available_qty': ('예약공제 후 실물 잔량', 'Remaining shelf stock available for issue', 'INV net 출고가능치', 'Uncommitted count after reservations'),
}
NEGATIVES = (
    ('입고 발주 제출량', '입고 재고 평가 통화액', '거래 반송 요청 개수', '납품 주문 입력일'),
    ('Supply purchase requested units', 'Posted ledger valuation money', 'Reversed shipment units', 'Order captured on calendar day'),
    ('PO 제출 주문분', 'INV 통화 잔고 KRW', 'RMA 역송 수량', 'SO 거래 캡처 일자'),
    ('Pending replenishment purchase count', 'Extended warehouse valuation amount', 'Returned outbound article count', 'Transaction booking exact date'),
)
TITLES = {'bom': 'BOM 배합 명세', 'inventory': '창고 실사 재고', 'monthly_demand': '월간 수요 계획',
          'material': '자재 수불 기준', 'product': '완제품 카탈로그'}


def values(field, style, copy, count, rng):
    day = date(2035, 3, 1)
    special = {
        'period': lambda i: f'2035-{i + 1:02d}',
        'as_of_date': lambda i: (day + timedelta(days=i)).isoformat(),
        'valid_from': lambda i: day.isoformat(),
        'valid_to': lambda i: '2035-12-31',
        'unit': lambda i: 'kg' if style % 2 else 'EA',
        'base_unit': lambda i: 'kg' if style % 2 else 'EA',
        'status': lambda i: 'APPROVED',
        'is_active': lambda i: 'TRUE',
        'bom_version': lambda i: 'REV-A',
        'product_type': lambda i: 'FINISHED',
        'item_type': lambda i: 'PRODUCT',
        'component_type': lambda i: 'MATERIAL',
        'line_no': lambda i: str(i + 1),
        'scrap_rate': lambda i: f'0.{rng.randrange(2, 18):02d}',
        'qty_per': lambda i: f'{rng.randrange(1, 9)}.125',
        'order_date': lambda i: (day + timedelta(days=i)).isoformat(),
    }
    if field in special:
        return [special[field](i) for i in range(count)]
    if field.endswith('_name'):
        return [f'{("Kraft spacer", "이중 시트", "Barrier reel", "지관 부속")[i % 4]} {i}' for i in range(count)]
    if field.endswith('_id'):
        code = {'product_id': 'FG', 'component_id': 'RM', 'material_id': 'RM', 'item_id': 'FG', 'bom_id': 'BOM'}[field]
        return [f'{copy + 3:03}{i + 1:03}' if copy % 4 == 2 else f'{code}-{copy + 21}-{i + 1:02}' for i in range(count)]
    return [f'{rng.randrange(12, 900)}.25' if style % 2 else str(rng.randrange(10, 700)) for i in range(count)]


def build_panels():
    panels = {}
    signatures = set()
    standard = {norm(field) for schema in ENTITY_FIELDS.values() for field in schema}
    for style, (split, limit) in enumerate(SPLITS.items()):
        docs = []
        observed = set()
        for entity, fields in sorted(ENTITY_FIELDS.items()):
            for copy in range(limit):
                rng = random.Random(f'{VERSION}/{split}/{entity}/{copy}')
                size = 5 + copy % 5
                columns = []
                for field, spec in fields.items():
                    if not spec['required'] and copy % 3 == 2 and field not in ('scrap_rate', 'allocated_qty', 'available_qty'):
                        continue
                    if copy % 6 == 3 and field == next(key for key, value in fields.items() if value['required']):
                        continue
                    header = HEADERS[field][style] if field in HEADERS else field
                    if copy % 7 == 4 and field in HEADERS:
                        header = header.replace(' ', ' / ')
                    sample = values(field, style, copy, size, rng)
                    transform = field == 'scrap_rate' and copy % 4 == 1
                    if transform:
                        sample = [f'{int(value[2:])}%' for value in sample]
                    columns.append({'header': header, 'values': sample, 'expected': None if transform else field,
                                    'semantic': field, 'state': 'TRANSFORM_REQUIRED' if transform else 'DIRECT_MAPPING_READY',
                                    'scenario': 'percentage_transform' if transform else 'direct'})
                if entity == 'inventory' and copy % 3 != 1:
                    reserved = [rng.randrange(1, 33) for _ in range(size)]
                    free = [rng.randrange(40, 90) for _ in range(size)]
                    balance = {'on_hand_qty': [a+b for a,b in zip(reserved, free, strict=True)],
                               'allocated_qty': reserved, 'available_qty': free}
                    for col in columns:
                        if col['semantic'] in balance:
                            col['values'] = list(map(str, balance[col['semantic']]))
                for role, header in zip(('purchase', 'money', 'returns', 'order_date'), NEGATIVES[style], strict=True):
                    columns.append({'header': header, 'values': values(role, style, copy, size, rng), 'expected': None,
                                    'semantic': None, 'state': 'HOLD', 'scenario': role})
                rng.shuffle(columns)
                if copy % 6 == 5:
                    origin = columns[0]
                    origin.update(expected=None, semantic=None, state='HOLD', scenario='ambiguous_duplicate')
                    columns.append(dict(origin, values=list(origin['values'])))
                gold = [col['expected'] for col in columns if col['expected']]
                if len(gold) != len(set(gold)) or not set(gold) <= fields.keys():
                    raise ValueError('Invalid direct labels')
                observed.update(norm(col['header']) for col in columns if norm(col['header']) not in standard)
                doc = {'id': f'hold-recall-{split}-{entity}-{copy:02}', 'family': f'{split}/{entity}/{copy % 4}',
                       'entity': entity, 'document_type': entity, 'title': TITLES[entity], 'columns': columns}
                doc['csv_sha256'] = sha256(csv_bytes(doc)).hexdigest()
                docs.append(doc)
        if signatures & observed:
            raise ValueError('Nonstandard source headers overlap between partitions')
        signatures.update(observed)
        panels[split] = docs
    return panels


def panel_manifest(panels):
    return {split: {'sha256': sha({'version': VERSION, 'split': split, 'documents': docs}),
                    'documents': len(docs), 'families': len({doc['family'] for doc in docs}),
                    'states': dict(Counter(col['state'] for doc in docs for col in doc['columns']))}
            for split, docs in panels.items()}


# A separate semantic stress set. Paired cases share their values and table context;
# only the business wording changes, so numeric shape cannot reveal the answer.
CONTRAST_CASES = (
    ('inventory', '예약포함 전수 수량', 'on_hand_qty', '예약 제외 출고가능 수량', 'available_qty', ('15','24','38')),
    ('inventory', 'Reserved stock booked for shipment', 'allocated_qty', 'Free stock remaining after holds', 'available_qty', ('13','21','34')),
    ('bom', '투입재 폐기 비율', 'scrap_rate', '완제품 한 개당 투입재 소요량', 'qty_per', ('0.04','0.11','0.20')),
    ('bom', 'Actual loss share of issued material', 'scrap_rate', 'Actual constituent usage per article', 'qty_per', ('0.1','0.2','0.3')),
    ('product', 'INV 품절방지 예약 하한', 'safety_stock_qty', 'PO replenishment units requested', None, ('65','80','95')),
    ('material', 'Stock minimum kept at warehouse', 'safety_stock_qty', 'Warehouse inventory value in currency', None, ('70','72','75')),
    ('monthly_demand', 'SOP committed monthly customer Qty', 'demand_qty', 'RMA 승인 반품 Qty', None, ('7','10','15')),
    ('monthly_demand', 'Demand month used for planning', 'period', 'Individual transaction recording date', None, ('2035-04','2035-05','2035-06')),
)


def contrast_panel():
    docs = []
    for index, (entity, first, expected, second, alternative, sample) in enumerate(CONTRAST_CASES):
        for label, field in ((first, expected), (second, alternative)):
            doc = {'id': f'hold-recall-contrast-{len(docs)+1:02}', 'family': f'contrast/{entity}/{index}',
                   'entity': entity, 'document_type': entity, 'title': TITLES[entity],
                   'columns': [{'header': label, 'values': list(sample), 'expected': field, 'semantic': field,
                                'state': 'DIRECT_MAPPING_READY' if field else 'HOLD', 'scenario': 'minimal_contrast'},
                               {'header': 'Operator remark only', 'values': ['note-a', 'note-b', 'note-c'],
                                'expected': None, 'semantic': None, 'state': 'HOLD', 'scenario': 'context_note'}]}
            doc['csv_sha256'] = sha256(csv_bytes(doc)).hexdigest()
            docs.append(doc)
    return docs

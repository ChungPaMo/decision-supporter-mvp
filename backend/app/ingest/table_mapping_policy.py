"""Decide which proposals can be shown as direct copies for a selected business table."""
from collections import Counter
import re

from app.contracts import CODE_PATTERN
from app.ingest.mapping import norm_header
from contracts.interfaces.ingestion import MappingCandidate


def table_decisions(entity, names):
    """Require corroborating columns; an isolated ambiguous header cannot identify a workflow."""
    decisions = {}

    def hold(labels, reason):
        decisions.update(dict.fromkeys(labels, reason))

    if entity == 'bom':
        hold({'objectdescription', 'componentdescription', '자재명', '자품목명', '품명', '규격', '원산지', '단가', '비고'},
             'BOM_DESCRIPTIVE_ATTRIBUTE: 부품 설명·규격은 BOM 식별자나 버전이 아닙니다')
        if names & {'소요량', '필요수량', '정미수량', 'qtyper'}:
            hold({'로스율'}, 'TRANSFORM_LOSS_SCALE: 손실률 원본 척도와 소수 환산 여부 확인')
        if names & {'level', '계층레벨'} and names & {'componentnumber', '구성품코드'}:
            hold({'level', '계층레벨', 'item', 'ict', 'compqty', '구성량'},
                 'TRANSFORM_BOM_HIERARCHY: 부모별 위치·구성유형·기준 생산량 확인')
    if entity == 'inventory':
        if {'기초수량', '입고수량', '출고수량'} <= names:
            hold({'기초수량', '입고수량', '출고수량'}, 'INVENTORY_FLOW: 기간 수불은 기준일 현재고와 구분')
            hold({'재고수량', '기말수량'}, 'TRANSFORM_STOCK_BALANCE: 기준일·창고 범위와 기말 잔고 확인')
        if names & {'physicalinventory', '현재고'}:
            hold({'reservedstock'}, 'TRANSFORM_RESERVED_STOCK: 예약 범위와 할당 정의 확인')
            hold({'safetystock', '안전재고', 'reorderlevel'}, 'STOCK_POLICY: 재고 정책값')
    if entity == 'monthly_demand' and names & {'수주번호', '주문번호', 'salesorder', 'orderid'} and names & {'수주일자', '주문일자', 'orderdate'}:
        hold({'수주일자', '주문일자', 'orderdate', '품번', '제품코드', 'productid', '수량', '주문수량', 'orderqty'},
             'TRANSFORM_SALES_LEDGER: 수주·판매 기준, 단위, 반품·취소 정책 확인')
        hold({'품명', '제품명'}, 'TRANSACTION_DESCRIPTION: 거래 행의 품명')
    if entity in {'product', 'material'} and '계정구분' in names and names & {'품번', '품목코드'}:
        hold({'품번', '품목코드', '품명', '재고단위', '안전재고량'}, 'TRANSFORM_ITEM_MASTER: 계정별 제품·자재 분리 및 중복 확인')
        hold({'계정구분', '조달구분'}, 'MASTER_CLASSIFICATION: 품목 분리 기준')
    return decisions


def apply_table_policy(parsed, reply, overrides):
    if parsed.table_selection is None or len(parsed.sheets) != 1:
        return reply
    sheet = parsed.sheets[0]
    mapped = reply.sheets[0]
    names = Counter(norm_header(h.name or '') for h in sheet.header)
    decisions = table_decisions(reply.entity, names.keys())
    paired = {'upperpartid': 'product_id', 'lowerpartid': 'component_id'}
    is_edge = (reply.entity == 'bom' and all(names[n] == 1 for n in paired)
               and names.keys() & {'quantity', 'qtyper', '소요량'})
    protected = {c for f, c in mapped.existing_mapping.items() if f in (overrides or {})}
    candidates = []
    for index, (header, col) in enumerate(zip(sheet.header, mapped.suggestions, strict=True)):
        key = norm_header(header.name or '')
        reason = decisions.get(key)
        if reply.entity == 'bom' and ('%' in (header.name or '') or '％' in (header.name or '')) and key in {'loss율', '손실률', 'scraprate', 'lossrate'}:
            reason = 'TRANSFORM_PERCENT: 백분율을 확인하고 소수 비율로 환산'
        if not any(index < len(row.cells) and (row.cells[index].value or '').strip() for row in sheet.rows):
            reason = 'EMPTY_COLUMN: 판단할 값이 없습니다'
        if col.col in protected or 'COLUMN_EXCLUDED' in col.unresolved_reasons:
            candidates.append(col)
            continue
        if reason:
            col = col.model_copy(update={'suggestions': [], 'unresolved_reasons': list(dict.fromkeys([reason, *col.unresolved_reasons]))})
        elif (is_edge and key in paired and paired[key] not in (overrides or {})
              and mapped.existing_mapping.get(paired[key], col.col) == col.col
              and not any('CONTRADICTION' in item for item in col.unresolved_reasons)
              and (not col.suggestions or col.suggestions[0].target_field != paired[key])):
            cells = [row.cells[index] for row in sheet.rows if index < len(row.cells) and row.cells[index].value]
            if cells and all(c.kind == 'text' and len(c.value) <= 40 and re.fullmatch(CODE_PATTERN, c.value) for c in cells):
                candidate = MappingCandidate(target_field=paired[key], method='TABLE_RELATION',
                        evidence=['PARENT_CHILD_IDENTIFIER_PAIR', 'TEXT_CODES_VERIFIED', 'USER_CONFIRMATION_REQUIRED'])
                col = col.model_copy(update={'suggestions': [candidate]})
        candidates.append(col)
    return reply.model_copy(update={'sheets': [mapped.model_copy(update={'suggestions': candidates})]})

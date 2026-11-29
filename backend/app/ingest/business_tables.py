"""Recognize the registration workflow from a table's observable leaf headers."""
from app.ingest.mapping import norm_header


def business_table(headers):
    names = {norm_header(h or '') for h in headers}
    if {'upperpartid', 'lowerpartid', 'quantity'} <= names:
        return 'flat_bom', 'bom'
    if {'level', 'componentnumber', 'compqty', 'un', 'item', 'ict'} <= names:
        return 'hierarchy', 'bom'
    if ({'no', '단위'} <= names and names & {'자품번', '품목번호', '자품목코드'}
            and names & {'필요수량', '정미수량', '소요량'} and names & {'손실률', '로스율', 'loss율'}):
        return 'block_bom', 'bom'
    if {'physicalinventory', 'reservedstock', 'part'} <= names:
        return 'physical', 'inventory'
    if {'창고', '품번', '기초수량', '입고수량', '출고수량', '재고수량'} <= names:
        return 'balance', 'inventory'
    if {'계정구분', '품번', '품명', '재고단위', '안전재고량'} <= names:
        return 'mixed', 'product'
    if {'수주번호', '수주일자', '품번', '수량', '납기일'} <= names:
        return 'orders', 'monthly_demand'
    return None


# A complete business signature distinguishes unsupported records from ambiguous uploads.
NON_REGISTRATION_TABLES = (
    ('거래처 마스터', ('Customer number', 'Customer name', 'Contact person', 'Credit line')),
    ('공급처 마스터', ('Supplier number', 'Supplier name', 'Payment data', 'Liability limit')),
    ('거래처별 단가', ('품번', '거래처', '단가', '통화', '적용시작일')),
    ('설문', ('응답번호', '연령대', '만족도', '재구매의향')),
    ('회의록', ('안건', '결정사항', '담당', '기한')),
    ('안전 점검', ('점검일', '점검구역', '점검항목', '점검자')),
    ('근태', ('근무일', '사번', '성명', '출근', '퇴근')),
    ('에너지 사용', ('월', '에너지원', '사용량', '요금(원)')),
    ('교육 이력', ('과정명', '교육일', '강사', '대상')),
    ('사무용품 신청', ('신청일', '신청자', '품목명', '개수', '용도')),
    ('사무용품 신청', ('신청일', '신청자', '물품명', '개수', '용도')),
    ('인사 명부', ('사번', '성명', '부서', '입사일', '재직상태')),
    ('차량 운행', ('운행일', '차량번호', '운전자', '목적지', '주행거리(km)')),
    ('연락망', ('부서', '성명', '휴대전화', '내선', '비상시 역할')),
)
NON_REGISTRATION_SIGNATURES = tuple((name, frozenset(map(norm_header, headers)))
                                    for name, headers in NON_REGISTRATION_TABLES)
PURCHASE_SIGNATURE = frozenset(map(norm_header, ('발주번호', '발주일자', '품번', '단위', '수량', '납기일', '진행')))


def unsupported_business(headers):
    names = frozenset(norm_header(header or '') for header in headers)
    return next((name for name, signature in NON_REGISTRATION_SIGNATURES if signature <= names), None)


def purchase_order_report(headers):
    return PURCHASE_SIGNATURE <= {norm_header(header or '') for header in headers}


def workbook_route(name, data):
    from app.ingest.xlsx_layout import workbook_layout, xlsx_identity, detect_table_candidates

    _, digest = xlsx_identity(name, data)
    with workbook_layout(data) as book:
        sheet = book.active
        if sheet is None or sheet.sheet_state != 'visible':
            return None
        areas = detect_table_candidates(sheet, digest)
        routes = [business_table(sheet.cell(area.header_row, col).value if isinstance(sheet.cell(area.header_row, col).value, str) else ''
                                 for col in range(area.first_col, area.last_col + 1)) for area in areas]
        if not routes or None in routes or len(set(routes)) != 1:
            return None
        return routes[0], areas[0], len(areas)

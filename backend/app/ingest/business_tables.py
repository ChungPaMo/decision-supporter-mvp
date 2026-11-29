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

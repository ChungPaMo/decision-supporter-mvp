"""엑셀 여러 개에서 판매 자료와 제품 목록만 골라, 서버가 이미 받는 표준 양식으로 다시 쓴다.

왜 필요한가
    실무 폴더에는 판매 자료가 달별·채널별 파일 수십 개로 흩어져 있고, 파일마다 제목·결재란이 붙고 열 이름과 순서, 날짜 표기가
    다르다. 사본도 섞여 있다. 서버의 판매 변환(/ingest/transform-preview)은 열 이름이 같은 원장을 8개까지만 받는다.
    그래서 그 앞에서 파일을 고르고, 열을 맞추고, 사본을 빼고, 연도별 표준 원장 몇 개로 다시 쓴다.

하는 일
    1. 파일마다 표 위치를 찾는다 (tables.find_tables).
    2. 머리글이 판매 자료의 낱말(주문일·주문번호·제품코드·수량·단위·구분)을 모두 갖추면 판매 자료로 본다.
       머리글이 제품 목록의 낱말(제품코드·제품명·단위·제품유형)을 갖추면 제품 목록으로 본다.
    3. 판매 자료의 줄을 표준 열로 옮긴다. 날짜는 YYYY-MM-DD 로 쓴다. 합계 줄은 뺀다.
    4. 사본을 뺀다. 바이트가 같은 파일, 양식만 다르고 줄 내용이 같은 파일.
    5. 연도별 CSV(주문일자, 주문번호, 행번호, 제품코드, 수량, 단위, 구분 + 원본 위치)로 묶는다. 8개를 넘지 않는다.

하지 않는 일
    월별로 더하지 않는다. 더하기와 취소·반품 처리는 서버의 판매 변환이 정책대로 한다.
    파일을 저장하거나 외부로 보내지 않는다. DB를 쓰지 않는다. 결과는 제안이며 등록·승인은 사람이 한다.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import re
from collections import Counter

from .tables import MAX_COLS, MAX_ROWS, _TOTAL, find_tables

VERSION = "collect-0.1.0"
MAX_LEDGERS = 8                     # 서버 판매 변환이 한 번에 받는 파일 수
LEDGER_HEADER = ["주문일자", "주문번호", "행번호", "제품코드", "수량", "단위", "구분", "원본파일", "원본시트", "원본행"]
PRODUCT_HEADER = ["제품코드", "제품명", "단위", "제품유형", "안전재고"]

SALES, DUPLICATE, HOLD, PRODUCT, OTHER, UNREADABLE = "판매 자료", "판매 자료 사본", "판매 자료 (확인 필요)", "제품 목록", "쓰지 않음", "읽지 못함"


def _norm(text) -> str:
    """열 이름 비교용: 소문자로 바꾸고 띄어쓰기와 기호를 뺀다. '단 위' → '단위', 'Doc. Date' → 'docdate'."""
    return re.sub(r"[\s._\-/()·:]+", "", str(text or "")).lower()


def _vocab(*names: str) -> frozenset:
    return frozenset(_norm(n) for n in names)


# 판매 자료의 열 이름. 출고일·납품일은 주문일이 아니므로 넣지 않는다.
SALES_WORDS = {
    "order_date": _vocab("주문일자", "주문일", "수주일자", "수주일", "전표일자", "전표일", "매출일자", "매출일", "판매일자", "판매일", "접수일자",
                         "Order Date", "Doc. Date", "Document Date", "Sales Date", "order_date"),
    "order_id": _vocab("주문번호", "수주번호", "전표번호", "매출번호", "판매번호", "Order No.", "Sales Doc.", "Sales Order", "Order ID", "order_id"),
    "product_id": _vocab("제품코드", "제품번호", "품번", "품목코드", "품목번호", "상품코드", "Item Code", "Material", "Product Code", "SKU", "product_id"),
    "quantity": _vocab("수량", "주문수량", "수주수량", "판매수량", "매출수량", "Qty", "Order Qty", "Sales Qty", "Quantity", "quantity"),
    "unit": _vocab("단위", "판매단위", "UoM", "Unit", "unit"),
    "status": _vocab("구분", "거래구분", "매출구분", "주문구분", "판매구분", "Type", "Status", "status"),
}
LINE_WORDS = _vocab("행번호", "항번", "순번", "라인번호", "Item", "Line", "Line No.", "line_id")
PRODUCT_WORDS = {
    "product_id": _vocab("제품코드", "제품번호", "품번", "품목코드", "품목번호", "Product Code", "Item Code", "product_id"),
    "product_name": _vocab("제품명", "품명", "품목명", "Product Name", "Description", "product_name"),
    "unit": _vocab("기준단위", "단위", "재고단위", "UoM", "Unit", "base_unit", "unit"),
    "product_type": _vocab("제품유형", "품목유형", "제품구분", "Product Type", "product_type"),
}
SAFETY_WORDS = _vocab("안전재고", "안전재고량", "Safety Stock", "safety_stock")
STATUS_WORDS = {"정상": "정상", "취소": "취소", "반품": "반품", "normal": "정상", "cancelled": "취소", "canceled": "취소", "cancel": "취소", "return": "반품", "returned": "반품"}
_DATE = re.compile(r"^(\d{4})[-./]?(\d{1,2})[-./]?(\d{1,2})(?:[ T].*)?$")


def read_workbook(filename: str, data: bytes) -> list[tuple[str | None, list[list], set]]:
    """보이는 시트마다 (시트 이름, 값 격자, 가로로 병합된 칸의 좌표). CSV는 시트 하나로 본다."""
    if filename.lower().endswith(".csv"):
        text = data.decode("utf-8-sig", errors="replace")
        return [(None, [row[:MAX_COLS] for row in csv.reader(io.StringIO(text))], set())]
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), data_only=True)
    try:
        sheets = []
        for ws in wb.worksheets:
            if ws.sheet_state != "visible":
                continue
            rows = [list(row) for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=min(ws.max_column, MAX_COLS), values_only=True)]
            merged = {(r, c) for span in ws.merged_cells.ranges if span.max_col > span.min_col
                      for r in range(span.min_row, span.max_row + 1) for c in range(span.min_col, span.max_col + 1)}
            sheets.append((ws.title, rows, merged))
        return sheets
    finally:
        wb.close()


def _blank(value) -> bool:
    return value is None or str(value).strip() == ""


def _data_rows(rows: list[list], table) -> tuple[int, int]:
    """표의 데이터 첫 행과 끝 행(1부터, 끝 포함). 표 찾기는 앞쪽 2000행만 보므로 그보다 긴 표는 여기서 끝까지 따라간다."""
    end = table.data_end_row
    if end >= MAX_ROWS and table.total_row is None:
        span = range(table.first_col - 1, table.last_col)
        while end < len(rows) and any(not _blank(rows[end][c]) for c in span if c < len(rows[end])):
            end += 1
        first = rows[end - 1][table.first_col - 1] if table.first_col - 1 < len(rows[end - 1]) else None
        if _norm(first) in _TOTAL:
            end -= 1
    return table.data_start_row, end


def _pick(headers: list[str], words: dict) -> tuple[dict, list[str]]:
    """뜻 → 열 위치(표 안에서 0부터). 낱말이 없거나 두 열에 걸리면 problems 에 적는다."""
    found, problems = {}, []
    for field, names in words.items():
        hits = [i for i, h in enumerate(headers) if h in names]
        if len(hits) == 1:
            found[field] = hits[0]
        else:
            problems.append(f"{field}: {'없음' if not hits else '여러 열'}")
    return found, problems


def _date(value) -> str | None:
    if isinstance(value, dt.datetime):
        return value.date().isoformat()
    if isinstance(value, dt.date):
        return value.isoformat()
    match = _DATE.match(str(value or "").strip())
    if not match:
        return None
    try:
        return dt.date(*map(int, match.groups())).isoformat()
    except ValueError:
        return None


def _text(value) -> str:
    """칸 값을 글자로. 엑셀이 숫자로 바꾼 정수(12.0)는 12 로 쓴다."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _col_letter(index: int) -> str:
    out = ""
    while index:
        index, rest = divmod(index - 1, 26)
        out = chr(65 + rest) + out
    return out


def _columns(table, headers_raw, picked: dict) -> dict:
    return {field: {"header": _text(headers_raw[i]), "col": _col_letter(table.first_col + i)} for field, i in picked.items()}


def _read_sales(filename, sheet, rows, table) -> dict | None:
    """표가 판매 자료면 표준 줄로 옮겨 돌려준다. 아니면 None. 낱말은 맞는데 값이 이상하면 hold 이유를 단다."""
    headers_raw = rows[table.header_row - 1][table.first_col - 1:table.last_col]
    headers = [_norm(h) for h in headers_raw]
    picked, problems = _pick(headers, SALES_WORDS)
    if problems:
        return None
    line_cols = [i for i, h in enumerate(headers) if h in LINE_WORDS and i not in picked.values()]
    line_col = line_cols[0] if len(line_cols) == 1 else None
    start, end = _data_rows(rows, table)
    out, bad_date, bad_status, seen_order = [], 0, 0, Counter()
    for n in range(start, end + 1):
        cells = rows[n - 1][table.first_col - 1:table.last_col]
        cells = cells + [None] * (len(headers) - len(cells))
        if all(_blank(c) for c in cells):
            continue
        order_id = _text(cells[picked["order_id"]])
        seen_order[order_id] += 1
        date = _date(cells[picked["order_date"]])
        status = STATUS_WORDS.get(_text(cells[picked["status"]]).lower())
        bad_date += date is None
        bad_status += status is None
        line = _text(cells[line_col]) if line_col is not None else str(seen_order[order_id])
        out.append({"date": date or _text(cells[picked["order_date"]]), "order_id": order_id, "line": line,
                    "product_id": _text(cells[picked["product_id"]]), "quantity": _text(cells[picked["quantity"]]),
                    "unit": _text(cells[picked["unit"]]), "status": status or _text(cells[picked["status"]]), "row": n})
    if not out:
        return None
    columns = _columns(table, headers_raw, picked)
    if line_col is not None:
        columns["line_id"] = {"header": _text(headers_raw[line_col]), "col": _col_letter(table.first_col + line_col)}
    hold = None
    if bad_status > len(out) * 0.1:
        hold = f"구분 열의 값이 정상·취소·반품이 아닌 줄이 {bad_status}개입니다."
    elif bad_date > len(out) * 0.1:
        hold = f"주문일 열에서 날짜로 읽지 못한 줄이 {bad_date}개입니다."
    return {"sheet": sheet, "header_row": table.header_row, "first_row": start, "last_row": end, "total_row": table.total_row,
            "columns": columns, "line_made": line_col is None, "rows": out, "hold": hold}


def _read_products(sheet, rows, table) -> dict | None:
    headers_raw = rows[table.header_row - 1][table.first_col - 1:table.last_col]
    headers = [_norm(h) for h in headers_raw]
    picked, problems = _pick(headers, PRODUCT_WORDS)
    if problems:
        return None
    safety = [i for i, h in enumerate(headers) if h in SAFETY_WORDS]
    start, end = _data_rows(rows, table)
    out = []
    for n in range(start, end + 1):
        cells = rows[n - 1][table.first_col - 1:table.last_col]
        cells = cells + [None] * (len(headers) - len(cells))
        code = _text(cells[picked["product_id"]])
        if code:
            out.append({"product_id": code, "product_name": _text(cells[picked["product_name"]]), "unit": _text(cells[picked["unit"]]),
                        "product_type": _text(cells[picked["product_type"]]), "safety_stock": _text(cells[safety[0]]) if len(safety) == 1 else "", "row": n})
    if not out:
        return None
    return {"sheet": sheet, "header_row": table.header_row, "first_row": start, "last_row": end, "columns": _columns(table, headers_raw, picked), "rows": out}


def read_file(filename: str, data: bytes) -> dict:
    """파일 하나에서 판매 표와 제품 표를 찾는다. 읽지 못해도 예외를 던지지 않는다."""
    try:
        sheets = read_workbook(filename, data)
    except Exception as exc:  # 깨진 파일, 암호가 걸린 파일, 엑셀이 아닌 파일
        return {"sales": [], "products": [], "error": f"파일을 읽지 못했습니다 ({type(exc).__name__})."}
    sales, products = [], []
    for sheet, rows, merged in sheets:
        for table in find_tables(rows, sheet, merged):
            found = _read_sales(filename, sheet, rows, table)
            if found:
                sales.append(found)
                continue
            found = _read_products(sheet, rows, table)
            if found:
                products.append(found)
    return {"sales": sales, "products": products, "error": None}


def _csv(header: list[str], rows: list[list]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


def _months_between(first: str, last: str) -> list[str]:
    year, month = int(first[:4]), int(first[5:7])
    out = []
    while f"{year}-{month:02d}" <= last:
        out.append(f"{year}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def _group_years(years: list[str]) -> list[list[str]]:
    """연도를 이웃끼리 묶어 MAX_LEDGERS 개 이하로 만든다."""
    groups = [[y] for y in years]
    while len(groups) > MAX_LEDGERS:
        sizes = [len(a) + len(b) for a, b in zip(groups, groups[1:])]
        i = sizes.index(min(sizes))
        groups[i:i + 2] = [groups[i] + groups[i + 1]]
    return groups


def collect(files: list[tuple[str, bytes]]) -> dict:
    """files: (파일 이름, 내용) 목록. 파일별 판정, 판매 원장 CSV들, 제품 목록 CSV, 요약을 돌려준다."""
    report, kept, products, product_conflicts = [], [], {}, []
    by_sha, by_content, seen_keys = {}, {}, {}
    for filename, data in files:
        name = filename.replace("\\", "/").split("/")[-1]
        item = {"file": name, "kind": OTHER, "reason": "판매 자료나 제품 목록의 열 이름을 갖춘 표가 없습니다.", "sheet": None, "header_row": None,
                "rows": 0, "columns": {}, "duplicate_of": None, "line_made": False}
        report.append(item)
        if not name.lower().endswith((".xlsx", ".xlsm", ".csv")):
            item.update(kind=UNREADABLE, reason="엑셀(.xlsx, .xlsm) 또는 CSV 파일만 읽습니다.")
            continue
        sha = hashlib.sha256(data).hexdigest()
        if sha in by_sha:
            first = by_sha[sha]
            if first["kind"] in (SALES, DUPLICATE):
                item.update(kind=DUPLICATE, duplicate_of=first["duplicate_of"] or first["file"], rows=first["rows"], sheet=first["sheet"], header_row=first["header_row"],
                            reason=f"{first['duplicate_of'] or first['file']} 과 완전히 같은 파일입니다.")
            else:
                item.update(kind=first["kind"], reason=f"{first['file']} 과 완전히 같은 파일입니다. " + first["reason"])
            continue
        by_sha[sha] = item
        found = read_file(name, data)
        if found["error"]:
            item.update(kind=UNREADABLE, reason=found["error"])
            continue
        if found["sales"]:
            # 같은 내용을 복사해 둔 시트("이전", "backup")는 표 하나로 본다. 내용이 다른 표가 둘이면 사람이 고른다.
            distinct, seen_content = [], set()
            for t in found["sales"]:
                signature = tuple((r["date"], r["order_id"], r["line"], r["product_id"], r["quantity"], r["status"]) for r in t["rows"])
                if signature not in seen_content:
                    seen_content.add(signature)
                    distinct.append(t)
            copied_sheets = len(found["sales"]) - len(distinct)
            found["sales"] = distinct
            table = max(found["sales"], key=lambda t: len(t["rows"]))
            item.update(sheet=table["sheet"], header_row=table["header_row"], rows=len(table["rows"]), columns=table["columns"], line_made=table["line_made"],
                        first_row=table["first_row"], last_row=table["last_row"], total_row=table["total_row"])
            if len(found["sales"]) > 1:
                item.update(kind=HOLD, reason=f"판매 표가 {len(found['sales'])}개 있습니다. 어느 표를 쓸지 사람이 정해야 합니다.")
                continue
            if table["hold"]:
                item.update(kind=HOLD, reason=table["hold"])
                continue
            content = tuple(sorted((r["date"], r["order_id"], r["product_id"], r["quantity"], r["status"]) for r in table["rows"]))
            if content in by_content:
                item.update(kind=DUPLICATE, duplicate_of=by_content[content], reason=f"{by_content[content]} 과 줄 내용이 같습니다 (양식만 다른 사본).")
                continue
            keys = {(r["order_id"], r["line"]) for r in table["rows"]}
            clash = next((other for other, theirs in seen_keys.items() if keys & theirs), None)
            if clash:
                item.update(kind=HOLD, reason=f"{clash} 과 주문번호·행번호가 일부 겹칩니다. 어느 쪽이 맞는지 확인해야 합니다.")
                continue
            by_content[content] = name
            seen_keys[name] = keys
            item.update(kind=SALES, reason="주문일·주문번호·제품코드·수량·단위·구분 열을 모두 찾았습니다."
                        + (" 행번호 열이 없어 주문번호 안에서 나온 순서로 번호를 붙였습니다." if table["line_made"] else "")
                        + (f" 같은 내용을 복사한 시트 {copied_sheets}개는 쓰지 않았습니다." if copied_sheets else ""))
            kept.extend((r, name, table["sheet"] or "") for r in table["rows"])
        elif found["products"]:
            table = max(found["products"], key=lambda t: len(t["rows"]))
            item.update(kind=PRODUCT, sheet=table["sheet"], header_row=table["header_row"], rows=len(table["rows"]), columns=table["columns"],
                        reason="제품코드·제품명·단위·제품유형 열을 찾았습니다.")
            for r in table["rows"]:
                value = (r["product_name"], r["unit"], r["product_type"], r["safety_stock"])
                if r["product_id"] in products and products[r["product_id"]][0] != value:
                    product_conflicts.append(r["product_id"])
                products.setdefault(r["product_id"], (value, name))

    kept.sort(key=lambda entry: (entry[0]["date"], entry[0]["order_id"], entry[0]["line"].zfill(6)))
    years = sorted({r["date"][:4] for r, _, _ in kept})
    ledgers = []
    for group in _group_years(years):
        rows = [[r["date"], r["order_id"], r["line"], r["product_id"], r["quantity"], r["unit"], r["status"], name, sheet, r["row"]]
                for r, name, sheet in kept if r["date"][:4] in group]
        text = _csv(LEDGER_HEADER, rows)
        label = group[0] if len(group) == 1 else f"{group[0]}-{group[-1]}"
        ledgers.append({"filename": f"판매원장_모음_{label}.csv", "years": group, "rows": len(rows), "bytes": len(text.encode("utf-8")), "content": text})

    counts, qty = Counter(), Counter()
    for r, _, _ in kept:
        counts[r["status"]] += 1
        try:
            qty[r["status"]] += abs(int(r["quantity"]))
        except ValueError:
            pass
    months = sorted({r["date"][:7] for r, _, _ in kept if _DATE.match(r["date"])})
    sold = {r["product_id"] for r, _, _ in kept}
    kinds = Counter(item["kind"] for item in report)
    product_rows = [[code, *value] for code, (value, _) in products.items()]
    summary = {
        "files": len(report), "sales_files": kinds[SALES], "duplicate_files": kinds[DUPLICATE], "hold_files": kinds[HOLD],
        "product_files": kinds[PRODUCT], "other_files": kinds[OTHER], "unreadable_files": kinds[UNREADABLE],
        "sales_rows": len(kept), "rows_by_status": dict(counts), "qty_by_status": dict(qty),
        "period_from": months[0] if months else None, "period_to": months[-1] if months else None,
        "missing_months": [m for m in _months_between(months[0], months[-1]) if m not in months] if months else [],
        "line_made_files": sum(1 for item in report if item["kind"] == SALES and item["line_made"]),
        "products": len(products), "product_conflicts": sorted(set(product_conflicts)),
        "sold_but_not_listed": sorted(sold - set(products)) if products else [],
    }
    return {"module_version": VERSION, "summary": summary, "files": report, "ledgers": ledgers,
            "products": {"filename": "제품목록_모음.csv", "rows": len(product_rows), "content": _csv(PRODUCT_HEADER, product_rows)} if product_rows else None}


__all__ = ["VERSION", "SALES", "DUPLICATE", "HOLD", "PRODUCT", "OTHER", "UNREADABLE", "collect", "read_file"]

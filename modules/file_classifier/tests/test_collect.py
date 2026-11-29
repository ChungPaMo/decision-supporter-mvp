"""판매 자료 모으기(collect): 여러 엑셀에서 판매 파일만 골라 표준 원장으로 다시 쓰는지 확인한다."""
import csv
import datetime as dt
import io

from openpyxl import Workbook

from file_classifier import collect as col


def xlsx(sheets: dict) -> bytes:
    """{시트 이름: 줄 목록} 으로 엑셀을 만든다."""
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


KR = [["판매현황"], ["기간", "2026-01-01 ~ 2026-01-31"], [],
      ["전표일자", "납품일", "전표번호", "항번", "상품코드", "주문수량", "단 위", "거래구분"],
      [dt.date(2026, 1, 3), dt.date(2026, 1, 5), "SO-1", 1, "CP-A", 10, "팩", "정상"],
      [dt.date(2026, 1, 3), dt.date(2026, 1, 5), "SO-1", 2, "CP-B", 4, "팩", "취소"],
      [dt.date(2026, 1, 9), dt.date(2026, 1, 11), "RT-1", 1, "CP-A", -2, "팩", "반품"],
      ["합계", None, None, None, None, 12, None, None]]
EN = [["Doc. Date", "Sales Doc.", "Item Code", "Qty", "UoM", "Type"],          # 행번호 열이 없는 양식, 글자 날짜
      ["2026.02.01", "SO-2", "CP-A", 5, "EA", "정상"],
      ["2026.02.01", "SO-2", "CP-B", 7, "EA", "정상"],
      ["2026.02.14", "SO-3", "CP-A", 1, "EA", "정상"]]
PRODUCTS = [["품목코드", "품목명", "기준단위", "제품유형", "안전재고"], ["CP-A", "화장지 A", "EA", "완제품", 100], ["CP-B", "화장지 B", "EA", "완제품", 50]]
PURCHASE = [["발주일", "발주번호", "자재코드", "발주수량", "단위", "구분"], ["2026-01-02", "PO-1", "MR-1", 500, "kg", "정상"], ["2026-01-08", "PO-2", "MR-2", 300, "kg", "정상"]]


def ledger_rows(result):
    return [row for ledger in result["ledgers"] for row in csv.DictReader(io.StringIO(ledger["content"]))]


def kinds(result):
    return {item["file"]: item["kind"] for item in result["files"]}


def test_sales_files_are_picked_and_rewritten_in_the_standard_columns():
    result = col.collect([("1월.xlsx", xlsx({"Data": KR})), ("feb.xlsx", xlsx({"Sheet1": EN})), ("제품.xlsx", xlsx({"목록": PRODUCTS})), ("발주.xlsx", xlsx({"S": PURCHASE}))])
    assert kinds(result) == {"1월.xlsx": col.SALES, "feb.xlsx": col.SALES, "제품.xlsx": col.PRODUCT, "발주.xlsx": col.OTHER}
    rows = ledger_rows(result)
    assert list(rows[0]) == col.LEDGER_HEADER
    assert [(r["주문일자"], r["주문번호"], r["행번호"], r["제품코드"], r["수량"], r["단위"], r["구분"]) for r in rows] == [
        ("2026-01-03", "SO-1", "1", "CP-A", "10", "팩", "정상"), ("2026-01-03", "SO-1", "2", "CP-B", "4", "팩", "취소"),
        ("2026-01-09", "RT-1", "1", "CP-A", "-2", "팩", "반품"),
        ("2026-02-01", "SO-2", "1", "CP-A", "5", "EA", "정상"), ("2026-02-01", "SO-2", "2", "CP-B", "7", "EA", "정상"), ("2026-02-14", "SO-3", "1", "CP-A", "1", "EA", "정상")]
    assert rows[0]["원본파일"] == "1월.xlsx" and rows[0]["원본시트"] == "Data" and rows[0]["원본행"] == "5"      # 합계 줄은 들어가지 않았다
    first = next(item for item in result["files"] if item["file"] == "1월.xlsx")
    assert first["header_row"] == 4 and first["columns"]["order_date"] == {"header": "전표일자", "col": "A"} and not first["line_made"]
    assert next(item for item in result["files"] if item["file"] == "feb.xlsx")["line_made"]                     # 주문번호 안 순서로 번호를 붙였다
    summary = result["summary"]
    assert summary["sales_rows"] == 6 and summary["rows_by_status"] == {"정상": 4, "취소": 1, "반품": 1} and summary["missing_months"] == []
    assert result["products"]["content"].splitlines() == ["제품코드,제품명,단위,제품유형,안전재고", "CP-A,화장지 A,EA,완제품,100", "CP-B,화장지 B,EA,완제품,50"]
    assert summary["sold_but_not_listed"] == []


def test_copies_are_left_out_once():
    original = xlsx({"Data": KR})
    resaved = xlsx({"수정본": [["주문일자", "주문번호", "제품코드", "수량", "단위", "구분"]] + [[r[0], r[2], r[4], r[5], r[6], r[7]] for r in KR[4:7]]})
    result = col.collect([("원본.xlsx", original), ("원본 - 복사본.xlsx", original), ("다시 저장.xlsx", resaved)])
    assert kinds(result) == {"원본.xlsx": col.SALES, "원본 - 복사본.xlsx": col.DUPLICATE, "다시 저장.xlsx": col.DUPLICATE}
    assert {item["duplicate_of"] for item in result["files"] if item["kind"] == col.DUPLICATE} == {"원본.xlsx"}
    assert len(ledger_rows(result)) == 3


def test_a_copied_sheet_inside_one_file_counts_once_but_two_different_tables_are_held():
    same = col.collect([("a.xlsx", xlsx({"Data": KR, "이전": KR}))])
    assert kinds(same) == {"a.xlsx": col.SALES} and len(ledger_rows(same)) == 3
    other = [EN[0], ["2026.03.01", "SO-9", "CP-A", 5, "EA", "정상"], ["2026.03.02", "SO-10", "CP-A", 5, "EA", "정상"]]
    different = col.collect([("b.xlsx", xlsx({"A": EN, "B": other}))])
    assert kinds(different) == {"b.xlsx": col.HOLD} and different["ledgers"] == []


def test_partly_overlapping_files_and_odd_values_are_held_not_merged():
    more = KR[:7] + [[dt.date(2026, 1, 20), dt.date(2026, 1, 22), "SO-5", 1, "CP-A", 3, "팩", "정상"]]
    result = col.collect([("a.xlsx", xlsx({"Data": KR})), ("b.xlsx", xlsx({"Data": more}))])
    assert kinds(result) == {"a.xlsx": col.SALES, "b.xlsx": col.HOLD} and len(ledger_rows(result)) == 3
    odd = [EN[0], ["2026.02.01", "SO-2", "CP-A", 5, "EA", "확정"], ["2026.02.02", "SO-3", "CP-A", 5, "EA", "확정"]]
    assert kinds(col.collect([("c.xlsx", xlsx({"S": odd}))])) == {"c.xlsx": col.HOLD}


def test_broken_and_unsupported_files_do_not_stop_the_rest():
    result = col.collect([("broken.xlsx", b"not an excel file"), ("memo.txt", b"hello"), ("feb.xlsx", xlsx({"Sheet1": EN}))])
    assert kinds(result) == {"broken.xlsx": col.UNREADABLE, "memo.txt": col.UNREADABLE, "feb.xlsx": col.SALES}
    assert result["products"] is None and result["summary"]["period_from"] == "2026-02"


def test_many_years_are_packed_into_at_most_eight_ledgers():
    files = [(f"{year}.xlsx", xlsx({"S": [EN[0], [f"{year}-01-05", f"SO-{year}-1", "CP-A", 1, "EA", "정상"], [f"{year}-02-05", f"SO-{year}-2", "CP-A", 1, "EA", "정상"]]}))
             for year in range(2015, 2027)]
    result = col.collect(files)
    assert len(result["ledgers"]) == col.MAX_LEDGERS and sum(ledger["rows"] for ledger in result["ledgers"]) == 24
    assert result["summary"]["missing_months"][:2] == ["2015-03", "2015-04"]

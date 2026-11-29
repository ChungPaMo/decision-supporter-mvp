"""CHUNGPAMO-2027 원본 장부를 실무 엑셀 200개로 흩어 담는 생성기 (SYNTHETIC). openpyxl 이 필요하다.

    python -X utf8 modules/file_classifier/samples/make_inbox_chungpamo.py            # 만들고 바로 검증
    python -X utf8 modules/file_classifier/samples/make_inbox_chungpamo.py --check    # 이미 만든 파일만 검증

무엇을 하나
    이희원 담당 합성 자료(㈜충파모제지, modules/planning_engine/synthetic/generate.py 의 산출물)의 raw 장부를 읽기만 해서,
    같은 숫자를 사무실 엑셀 모양의 파일 200개에 나눠 담는다. 숫자를 새로 지어내지 않는다.
    "한꺼번에 200개를 넣으면 필요한 파일만 골라 열을 맞추고 합쳐서 수요 예측까지 간다"를 시험하기 위한 입력이다.

산출물
    samples/inbox_chungpamo/*.xlsx   200개 (*.xlsx 는 .gitignore 대상이라 저장소에 올라가지 않는다)
    samples/labels_chungpamo.json    파일별 정답: 역할, 예측에 필요한지, 표 위치, 열 이름 대응, 사본 여부, 줄 수와 수량 합

파일 구성 (합계 200)
    판매 자료 110   5년 판매현황(주문 한 줄씩)을 달별로 나누고, 달마다 1~3개로 다시 쪼갰다(채널 묶음별 또는 날짜 구간별).
                   그래서 한 달·한 제품의 수요는 여러 파일의 합이다. 양식 4가지, 열 이름·순서·날짜 표기가 파일마다 다르다.
    사본 6          판매 파일의 사본. 3개는 바이트까지 같은 복사본, 3개는 같은 내용을 다른 양식으로 다시 저장한 것. 합칠 때 빼야 한다.
    기준 자료 18    제품 3, 자재 2, BOM 3, 재고 2, 설비 1, 공정표 2, 가용시간 1, 생산한도 1, 거래처 1, 단가표 2
    그 밖의 기준 3  공급사 목록, 원가 기준, 미입고 발주 현황
    2026년 운영 28  생산실적 12(월별), 구매발주·입고·자재투입·재고수불부 각 4(분기별). 예측에는 쓰지 않는 그럴듯한 자료.
    무관 문서 35    make_samples.py 의 미분류 양식(회의록, 근태, 안전점검 등). 숫자는 임의다.

정답의 기준
    월별 수요 = 주문일자의 달, 구분이 '정상'인 줄의 수량 합. '취소'는 빼고 '반품'은 따로 센다 (synthetic/aggregate_sales.py 와 같은 규칙).
    사본을 뺀 판매 파일 110개를 합치면 upload/05_monthly_demand.csv 와 한 줄도 다르지 않아야 한다. --check 가 파일을 다시 읽어 확인한다.
"""
from __future__ import annotations

import argparse
import calendar
import csv
import datetime as dt
import json
import pathlib
import random
import re
import shutil
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import make_samples as ms  # noqa: E402  (같은 폴더의 기존 생성기에서 꾸미는 부품만 빌려 쓴다)
from openpyxl import Workbook, load_workbook  # noqa: E402
from openpyxl.cell.cell import MergedCell  # noqa: E402
from openpyxl.styles import Font  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

SEED = 20261129
ROOT = HERE.parents[2]
DATASET = ROOT / ".artifacts" / "ingestion-e2e-dataset"
OUT = HERE / "inbox_chungpamo"
LABELS = HERE / "labels_chungpamo.json"
N_SALES, N_UNRELATED = 110, 35
EXPECTED = {"normal": 1812610, "cancelled": 11240, "returns": 8670}   # contracts/examples/ingestion_e2e_source_manifest.json

# 판매 장부의 원래 열 이름이 정답표의 기준 이름이다. 파일에 실제로 적힌 이름은 아래 후보 가운데 하나다.
SALES_COLS = ["주문일자", "출고일자", "주문번호", "행번호", "거래처코드", "거래처명", "채널", "제품코드", "제품명", "수량", "단위", "단가", "금액", "구분", "원주문번호"]
SALES_KR = {"주문일자": ["주문일자", "수주일자", "수주일", "전표일자", "매출일자"], "출고일자": ["출고일자", "출하일", "납품일"],
            "주문번호": ["주문번호", "수주번호", "전표번호"], "행번호": ["행번호", "순번", "항번"], "거래처코드": ["거래처코드", "고객코드"],
            "거래처명": ["거래처명", "거래처", "고객명"], "채널": ["채널", "유통경로", "판매경로"], "제품코드": ["제품코드", "품번", "품목코드", "상품코드"],
            "제품명": ["제품명", "품명", "품목명"], "수량": ["수량", "주문수량", "판매수량"], "단위": ["단위"], "단가": ["단가", "판매단가"],
            "금액": ["금액", "공급가액", "매출액"], "구분": ["구분", "거래구분", "매출구분"], "원주문번호": ["원주문번호", "관련번호"]}
SALES_EN = {"주문일자": ["Order Date", "Doc. Date"], "출고일자": ["Ship Date", "GI Date"], "주문번호": ["Sales Doc.", "Order No."], "행번호": ["Item"],
            "거래처코드": ["Sold-to"], "거래처명": ["Name"], "채널": ["Channel"], "제품코드": ["Material", "Item Code"], "제품명": ["Description"],
            "수량": ["Order Qty", "Qty"], "단위": ["UoM"], "단가": ["Net Price"], "금액": ["Net Value"], "구분": ["Type"], "원주문번호": ["Ref. Doc."]}
SALES_KEEP = {"주문일자": 1, "제품코드": 1, "수량": 1, "단위": 1, "구분": 1, "주문번호": 1, "행번호": 0.6, "출고일자": 0.7, "거래처코드": 0.8, "거래처명": 0.9,
              "채널": 0.7, "제품명": 0.9, "단가": 0.8, "금액": 0.8, "원주문번호": 0.5}
SALES_ORDERS = [SALES_COLS,
                ["주문일자", "주문번호", "행번호", "제품코드", "제품명", "수량", "단위", "단가", "금액", "거래처코드", "거래처명", "채널", "출고일자", "구분", "원주문번호"],
                ["구분", "주문번호", "행번호", "주문일자", "출고일자", "거래처코드", "거래처명", "채널", "제품코드", "제품명", "단위", "수량", "단가", "금액", "원주문번호"],
                ["거래처코드", "거래처명", "채널", "주문일자", "주문번호", "행번호", "제품코드", "제품명", "수량", "단위", "단가", "금액", "출고일자", "원주문번호", "구분"]]
CHANNEL_SHORT = {"온라인": "온라인", "대형마트": "마트", "대리점·도매": "도매", "편의점·슈퍼": "편의점", "기업·업소": "기업"}

# 기준·운영 자료의 열 이름 변형. 원래 이름 → 대신 쓸 수 있는 이름.
MASTER_ALT = {"제품코드": ["품번", "품목코드"], "제품명": ["품명", "품목명"], "자재코드": ["자재번호", "품번"], "자재명": ["품명", "자재 명칭"],
              "기준단위": ["단위", "재고단위"], "소요량": ["소요수량", "원단위"], "현재고": ["재고수량", "현재고량"], "품목코드": ["품번", "품목번호"],
              "품목명": ["품명"], "설비코드": ["설비번호", "자원코드"], "거래처명": ["거래처", "상호"], "수량": ["수 량"]}
NEUTRAL = ms.NEUTRAL_FILES + ["조회결과", "내보내기", "Sheet1", "문서1", "통합 문서1", "list", "새 폴더 자료"]


def read_csv(path: pathlib.Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def typed(value: str, as_date: bool):
    """CSV 글자를 엑셀 칸 값으로: 정수·소수는 숫자로, 날짜는 as_date 일 때만 날짜로."""
    if value == "":
        return None
    if re.fullmatch(r"-?[1-9]\d*|0", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return float(value)
    if as_date and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return dt.date.fromisoformat(value)
    return value


def unique_name(stem: str, used: set, rng) -> str:
    name = f"{stem}.xlsx"
    while name.lower() in used:                         # 윈도우는 파일명 대소문자를 구분하지 않는다
        name = f"{stem} ({rng.randint(2, 99)}).xlsx"
    used.add(name.lower())
    return name


def write_file(path, rng, srng, blocks, offset, sheet_name, source):
    """make_samples.write_workbook 과 같은 꾸밈을 쓰되, 표가 놓인 자리와 실제 열 이름을 돌려준다. 표는 파일에 하나만 둔다."""
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_name
    st = ms.make_style(srng, ms.profile_of(blocks, source))
    author = srng.choice(ms.PEOPLE)
    tables, last_row, table_cells = ms.write_blocks(ws, rng, srng, blocks, offset, st)
    for column in ws.columns:
        inside = [ms._width(c.value) for c in column if c.value is not None and (c.row, c.column) in table_cells]
        outside = [ms._width(c.value) for c in column if c.value is not None and not isinstance(c, MergedCell)]
        width = max(inside) if inside else min(max(outside, default=0), 14)
        ws.column_dimensions[get_column_letter(column[0].column)].width = min(max(width + 2.5, 6), 42)
    ms.decorate(ws, srng, tables, last_row, st, author)
    (t,) = tables
    for row in range(t["first"], t["last"] + 1):         # 취소선은 "이 줄은 무효"로 읽힐 수 있어 정답이 흐려진다. 숫자가 살아 있는 자료에서는 지운다
        if ws.cell(row=row, column=t["c0"]).font.strike:
            for j in range(t["ncols"]):
                ws.cell(row=row, column=t["c0"] + j).font = Font(name=st["font"], size=st["size"])
    kind = srng.choices(["none", "empty", "copy", "hidden", "cover"], [0.6, 0.2, 0.08, 0.05, 0.07])[0]
    if kind == "empty":
        wb.create_sheet("Sheet2")
        wb.create_sheet("Sheet3")
    elif kind == "copy":                                 # 같은 표가 든 지난 버전 시트. 정답은 첫 시트(sheet)만 읽는다
        wb.copy_worksheet(ws).title = srng.choice([f"{sheet_name} (2)", "이전", "수정전", "backup"])
    elif kind == "hidden":
        hidden = wb.create_sheet(srng.choice(["_tmp", "code", "참조"]))
        hidden.sheet_state = "hidden"
        for i, value in enumerate(["Y", "N", "EA", "kg", "BOX"], 1):
            hidden.cell(row=i, column=1, value=value)
    elif kind == "cover":
        cover = wb.create_sheet("표지", 0)
        cover["B2"] = "㈜충파모제지"
        cover["B4"] = srng.choice(["대외비", "내부 검토용", "배포 금지"])
        wb.active = 1
    created = dt.datetime(2026, srng.randint(10, 12), srng.randint(1, 28), srng.randint(8, 18), srng.randint(0, 59))
    wb.properties.creator, wb.properties.lastModifiedBy = author, srng.choice(ms.PEOPLE)
    wb.properties.created, wb.properties.modified = created, created + dt.timedelta(days=srng.randint(0, 20), hours=srng.randint(0, 8))
    wb.save(path)
    headers = [ws.cell(row=t["header"], column=t["c0"] + j).value for j in range(t["ncols"])]
    hidden_cols = [get_column_letter(t["c0"] + j) for j in range(t["ncols"]) if ws.column_dimensions[get_column_letter(t["c0"] + j)].hidden]
    return {"sheet": sheet_name, "sheets": wb.sheetnames, "header_row": t["header"], "first_row": t["first"], "last_row": t["last"], "total_row": t["total"],
            "first_col": get_column_letter(t["c0"]), "headers": headers, "hidden_cols": hidden_cols, "profile": st["profile"], "date_text": st["date_text"]}


def wrap(rng, layout, title, dept, period, tbl):
    """표 하나를 문서 모양으로 감싼다. 돌려주는 source 가 겉모습(profile)을 정한다."""
    if layout == "erp":
        return [{"kind": "title", "value": title, "approval": False}, ms.kv(("조회기간", period), ("사업장", "본사")), tbl,
                ms.text(f"출력일시: 2026-12-{rng.randint(20, 30)} {rng.randint(9, 17):02d}:{rng.randint(10, 59)}")], "generic"
    if layout == "form":
        return ms.kr_form(rng, title, dept, [tbl]), "generic"
    if layout == "sap":
        return [ms.kv(("Sales Org.", "1000"), ("Period", period)), tbl], "sap"
    return [tbl], "generic"


def table_info(info, canon_headers):
    """기준 이름 → 파일에 실제로 적힌 열 이름과 열 글자."""
    c0 = info["headers"]
    first = _col_index(info["first_col"])
    cols = {canon: {"header": c0[j], "col": get_column_letter(first + j)} for j, canon in enumerate(canon_headers) if canon}
    return {k: info[k] for k in ("sheet", "sheets", "header_row", "first_row", "last_row", "total_row", "first_col", "hidden_cols", "profile")} | {"columns": cols}


def _col_index(letter: str) -> int:
    n = 0
    for ch in letter:
        n = n * 26 + ord(ch) - 64
    return n


# ---------------------------------------------------------------------------
# 판매 자료
# ---------------------------------------------------------------------------
def split_month(rng, rows, k):
    """한 달치 주문을 k 개 묶음으로 나눈다. 채널 묶음별 또는 날짜 구간별. 빈 묶음이 생기면 날짜 구간으로 바꾼다."""
    if k == 1:
        return [("전체", rows)], "none"
    if rng.random() < 0.5:
        channels = sorted({r["채널"] for r in rows})
        rng.shuffle(channels)
        if len(channels) >= k:
            groups = [channels[i::k] for i in range(k)]
            parts = [("·".join(CHANNEL_SHORT.get(c, c) for c in sorted(g)), [r for r in rows if r["채널"] in g]) for g in groups]
            if all(p[1] for p in parts):
                return parts, "channel"
    bounds = [15, 31] if k == 2 else [10, 20, 31]
    names = ["상반월", "하반월"] if k == 2 else ["상순", "중순", "하순"]
    parts, low = [], 0
    for name, high in zip(names, bounds):
        parts.append((name, [r for r in rows if low < int(r["주문일자"][8:10]) <= high]))
        low = high
    return parts, "day"


def sales_blocks(rng, rows, year, month, part):
    layout = rng.choices(["erp", "form", "sap", "plain"], [0.4, 0.2, 0.2, 0.2])[0]
    names = SALES_EN if layout == "sap" else SALES_KR
    keep = [c for c in rng.choice(SALES_ORDERS) if rng.random() < SALES_KEEP[c]]
    headers = [rng.choice(names[c]) for c in keep]
    canon = list(keep)
    date_mode = rng.choices(["date", "iso"], [0.6, 0.4])[0]
    unit = "EA" if layout == "sap" and rng.random() < 0.5 else "팩"
    extra_tax = "금액" in keep and layout != "sap" and rng.random() < 0.25
    extra_note = rng.random() < 0.2
    numbered = layout == "erp" and rng.random() < 0.3
    out = []
    for i, r in enumerate(rows, 1):
        line = []
        for c in keep:
            v = r[c]
            if c in ("주문일자", "출고일자"):
                line.append(dt.date.fromisoformat(v) if date_mode == "date" and v else (v or None))
            elif c in ("수량", "단가", "금액", "행번호"):
                line.append(int(v))
            elif c == "단위":
                line.append(unit)
            else:
                line.append(v or None)
        if extra_tax:
            line.append(int(int(r["금액"]) * 0.1))
        if extra_note:
            line.append(None)
        out.append(([i] if numbered else []) + line)
    headers = (["No"] if numbered else []) + headers + (["부가세"] if extra_tax else []) + ([("Remark" if layout == "sap" else "비고")] if extra_note else [])
    canon = ([None] if numbered else []) + canon + ([None] if extra_tax else []) + ([None] if extra_note else [])
    last = calendar.monthrange(year, month)[1]
    title = rng.choice(["판매현황", "수주현황 조회", "매출 원장", "출고내역"]) if layout == "erp" else rng.choice(["월 출고내역", "판매 실적 보고", "매출 집계 자료"])
    period = f"{year}.{month:02d}" if layout == "sap" else f"{year}-{month:02d}-01 ~ {year}-{month:02d}-{last}"
    blocks, source = wrap(rng, layout, title + ("" if part == "전체" or rng.random() < 0.5 else f" ({part})"), "영업팀", period,
                          ms.table(headers, out, total=layout in ("erp", "form") and rng.random() < 0.35))
    return blocks, source, canon, {"layout": layout, "date_mode": date_mode, "unit": unit}


def sales_stem(rng, year, month, part, hint):
    if not hint:
        return rng.choice(NEUTRAL)
    stem = rng.choice([f"판매현황_{year}-{month:02d}", f"출고내역 {year % 100}년{month}월", f"매출원장_{year % 100}{month:02d}", f"SalesOrder_{year}{month:02d}",
                       f"{year}년 {month}월 판매", f"수주현황({year}.{month:02d})"])
    return stem if part == "전체" else stem + rng.choice([f" {part}", f"_{part}", f"({part})"])


def sales_stats(rows):
    s = {"정상": 0, "취소": 0, "반품": 0}
    for r in rows:
        s[r["구분"]] += int(r["수량"])
    return {"rows": len(rows), "normal_qty": s["정상"], "cancelled_qty": s["취소"], "return_qty": -s["반품"]}


def make_sales(rng, used, raw, labels):
    by_month: dict[tuple[int, int], list[dict]] = {}
    for year in range(2022, 2027):
        for r in read_csv(raw / "transactions" / f"판매현황_{year}.csv"):
            by_month.setdefault((int(r["주문일자"][:4]), int(r["주문일자"][5:7])), []).append(r)
    months = sorted(by_month)
    ks = [rng.choices([1, 2, 3], [0.3, 0.55, 0.15])[0] for _ in months]
    while sum(ks) != N_SALES:                            # 파일 수를 정확히 맞춘다
        i = rng.randrange(len(ks))
        if sum(ks) < N_SALES and ks[i] < 3:
            ks[i] += 1
        elif sum(ks) > N_SALES and ks[i] > 1:
            ks[i] -= 1
    made = []
    for (year, month), k in zip(months, ks):
        parts, split_kind = split_month(rng, by_month[(year, month)], k)
        for part, rows in parts:
            hint = rng.random() < 0.5
            name = unique_name(sales_stem(rng, year, month, part, hint), used, rng)
            spec = {"file": name, "rows": rows, "year": year, "month": month, "part": part, "split": split_kind, "parts_in_month": k, "name_kind": "hint" if hint else "neutral"}
            write_sales(rng, spec, labels)
            made.append(spec)
    return made


def write_sales(rng, spec, labels, duplicate_of=None, duplicate_kind=None):
    blocks, source, canon, meta = sales_blocks(rng, spec["rows"], spec["year"], spec["month"], spec["part"])
    srng = random.Random(f"{SEED}-style-{spec['file']}")
    info = write_file(OUT / spec["file"], rng, srng, blocks, rng.choice([0, 0, 0, 1, 2]),
                      rng.choice(["Sheet1", "Data", "조회결과", "raw", "Report", f"{spec['month']}월"]), source)
    date_kind = "text_iso" if meta["date_mode"] == "iso" else "text_dot" if info["date_text"] else "date_cell"
    labels.append({"file": spec["file"], "role": "sales", "entity": "monthly_demand", "needed_for_forecast": duplicate_of is None, "needed_for_plan": duplicate_of is None,
                   "duplicate_of": duplicate_of, "duplicate_kind": duplicate_kind, "name_kind": spec["name_kind"], "period": f"{spec['year']}-{spec['month']:02d}",
                   "part": spec["part"], "split": spec["split"], "parts_in_month": spec["parts_in_month"], "layout": meta["layout"], "date_kind": date_kind,
                   "unit_value": meta["unit"], "has_total_row": info["total_row"] is not None, **sales_stats(spec["rows"]), "table": table_info(info, canon)})


def make_duplicates(rng, used, sales, labels):
    """합칠 때 빼야 하는 사본 6개. 3개는 파일을 그대로 복사, 3개는 같은 줄을 다른 양식으로 다시 저장."""
    picks = rng.sample(sales, 6)
    for spec in picks[:3]:
        stem = spec["file"][:-5]
        name = unique_name(rng.choice([f"복사본 - {stem}", f"{stem} - 복사본", f"{stem}_최종", f"{stem} (1)"]), used, rng)
        shutil.copyfile(OUT / spec["file"], OUT / name)
        original = next(x for x in labels if x["file"] == spec["file"])
        labels.append({**json.loads(json.dumps(original)), "file": name, "needed_for_forecast": False, "needed_for_plan": False, "duplicate_of": spec["file"],
                       "duplicate_kind": "bytes", "name_kind": "hint"})
    for spec in picks[3:]:
        hint = rng.random() < 0.5
        stem = sales_stem(rng, spec["year"], spec["month"], spec["part"], hint)
        name = unique_name(stem + rng.choice(["_재전송", " 수정본", "_v2", ""]), used, rng)
        write_sales(rng, {**spec, "file": name, "name_kind": "hint" if hint else "neutral"}, labels, duplicate_of=spec["file"], duplicate_kind="resaved")


# ---------------------------------------------------------------------------
# 기준 자료·운영 장부 (원본 CSV 의 줄을 그대로 옮긴다)
# ---------------------------------------------------------------------------
def csv_file(rng, used, labels, rows, role, entity, title, hints, dept="생산관리팀", needed_plan=False, needed_forecast=False, note=None, period="2026-12-31 기준"):
    cols = list(rows[0])
    layout = rng.choices(["erp", "form", "plain"], [0.45, 0.3, 0.25])[0]
    as_date = rng.random() < 0.6
    headers = [rng.choice(MASTER_ALT[c]) if c in MASTER_ALT and rng.random() < 0.4 else c for c in cols]
    body = [[typed(r[c], as_date) for c in cols] for r in rows]
    blocks, source = wrap(rng, layout, title, dept, period, ms.table(headers, body, total=False))
    hint = rng.random() < 0.5
    name = unique_name(rng.choice(hints) if hint else rng.choice(NEUTRAL), used, rng)
    srng = random.Random(f"{SEED}-style-{name}")
    info = write_file(OUT / name, rng, srng, blocks, rng.choice([0, 0, 0, 1, 2]), rng.choice(["Sheet1", "Data", "조회결과", "raw", "Report", "목록"]), source)
    labels.append({"file": name, "role": role, "entity": entity, "needed_for_forecast": needed_forecast, "needed_for_plan": needed_plan, "duplicate_of": None,
                   "duplicate_kind": None, "name_kind": "hint" if hint else "neutral", "layout": layout,
                   "date_kind": "text_iso" if not as_date else "text_dot" if info["date_text"] else "date_cell", "rows": len(rows), "note": note, "table": table_info(info, cols)})


def make_masters(rng, used, raw, labels):
    m, p, s = raw / "master", raw / "plans", raw / "snapshots"
    products = read_csv(m / "제품마스터.csv")
    brand_groups = [("순수", {"충파모 순수"}), ("데일리·에코·프리미엄", {"충파모 데일리", "충파모 에코", "충파모 프리미엄"}), ("선물·온라인·프로", {"충파모 선물세트", "충파모 순수 온라인", "충파모 프로"})]
    code_groups = [(name, {r["제품코드"] for r in products if r["브랜드"] in brands}) for name, brands in brand_groups]
    for name, codes in code_groups:                      # 제품 목록은 브랜드 묶음 셋으로 나뉜다. 합쳐야 9개가 된다
        csv_file(rng, used, labels, [r for r in products if r["제품코드"] in codes], "product", "product", f"제품 목록 ({name})", [f"제품마스터_{name}", f"품목등록현황 {name}", "제품목록"],
                 dept="영업팀", needed_plan=True, needed_forecast=True, note=f"제품 목록 3개 중 하나: {name}")
    materials = read_csv(m / "자재마스터.csv")
    for name, kinds in (("원단", {"원단"}), ("포장재·부자재", {"포장재", "부자재"})):
        csv_file(rng, used, labels, [r for r in materials if r["자재구분"] in kinds], "material", "material", f"자재 목록 ({name})", [f"자재마스터_{name}", f"자재목록 {name}", "원부자재 목록"],
                 dept="구매팀", needed_plan=True, note=f"자재 목록 2개 중 하나: {name}")
    bom = read_csv(m / "BOM.csv")
    for name, codes in code_groups:
        csv_file(rng, used, labels, [r for r in bom if r["제품코드"] in codes], "bom", "bom", f"BOM ({name})", [f"BOM_{name}", f"자재명세서 {name}", "제품구성표"],
                 needed_plan=True, note=f"BOM 3개 중 하나: {name}")
    stock = read_csv(s / "재고현황_20261231.csv")
    for kind, rows in (("제품", [r for r in stock if r["품목구분"] == "제품"]), ("자재", [r for r in stock if r["품목구분"] != "제품"])):
        csv_file(rng, used, labels, rows, "inventory", "inventory", f"재고현황 ({kind})", [f"재고현황_20261231_{kind}", f"{kind} 재고", "기말재고 실사"],
                 dept="물류팀", needed_plan=True, note=f"재고 현황 2개 중 하나: {kind}")
    csv_file(rng, used, labels, read_csv(m / "설비목록.csv"), "resource", "capacity.resources", "설비·인력 목록", ["설비목록", "설비대장", "자원목록"], needed_plan=True)
    routing = read_csv(m / "공정표.csv")
    first_two = code_groups[0][1] | code_groups[1][1]
    for name, rows in (("순수·데일리·에코·프리미엄", [r for r in routing if r["제품코드"] in first_two]), ("선물·온라인·프로", [r for r in routing if r["제품코드"] not in first_two])):
        csv_file(rng, used, labels, rows, "routing", "routing", f"공정표 ({name})", [f"공정표_{name}", "표준공정", "라우팅"], needed_plan=True, note=f"공정표 2개 중 하나: {name}")
    csv_file(rng, used, labels, read_csv(p / "월별가용시간계획.csv"), "hours_budget", "capacity.hours_budgets", "월별 가용시간 계획", ["월별가용시간계획", "가동시간 계획 2027", "설비 가용시간"],
             needed_plan=True, period="2027-01 ~ 2027-03")
    csv_file(rng, used, labels, read_csv(p / "월별생산한도.csv"), "quantity_limit", "capacity.quantity_limits", "월별 생산 한도", ["월별생산한도", "생산한도 2027"], needed_plan=True,
             period="2027-01 ~ 2027-03")
    csv_file(rng, used, labels, read_csv(m / "거래처목록.csv"), "customer", None, "거래처 목록", ["거래처목록", "거래처 현황", "고객마스터"], dept="영업팀")
    csv_file(rng, used, labels, read_csv(m / "판매단가표.csv"), "sales_price", None, "판매 단가표", ["판매단가표", "채널별 공급가"], dept="영업팀")
    csv_file(rng, used, labels, read_csv(m / "구매단가표.csv"), "purchase_price", None, "구매 단가표", ["구매단가표", "자재 단가"], dept="구매팀")
    csv_file(rng, used, labels, read_csv(m / "공급사목록.csv"), "supplier", None, "공급사 목록", ["공급사목록", "협력사 현황"], dept="구매팀")
    csv_file(rng, used, labels, read_csv(m / "원가기준.csv"), "cost_basis", None, "원가 기준", ["원가기준", "표준원가"], dept="경영지원팀")
    csv_file(rng, used, labels, read_csv(s / "미입고발주현황_20261231.csv"), "open_po", "scheduled_receipt", "미입고 발주 현황", ["미입고발주현황_20261231", "발주잔량"], dept="구매팀",
             note="선택 자료(예정 입고). 없어도 예측·계획은 된다")


def make_operations(rng, used, raw, labels):
    t = raw / "transactions"
    done = read_csv(t / "생산실적_2026.csv")
    for month in range(1, 13):
        rows = [r for r in done if int(r["생산일자"][5:7]) == month]
        csv_file(rng, used, labels, rows, "ops_production", None, "생산실적", [f"생산실적_2026-{month:02d}", f"생산일보 {month}월", f"작업실적({month}월)"], dept="생산팀",
                 note="2026년 생산실적. 수요가 아니다", period=f"2026-{month:02d}")
    for filename, date_col, role, title, hints, dept in (
            ("구매발주내역_2026.csv", "발주일", "ops_purchase_order", "구매발주 내역", ["구매발주내역", "발주현황"], "구매팀"),
            ("입고내역_2026.csv", "입고일", "ops_goods_receipt", "입고 내역", ["입고내역", "자재입고"], "구매팀"),
            ("자재투입내역_2026.csv", "투입일자", "ops_material_issue", "자재 투입 내역", ["자재투입내역", "투입실적"], "생산팀"),
            ("재고수불부_2026.csv", "월", "ops_stock_ledger", "재고 수불부", ["재고수불부", "수불현황"], "물류팀")):
        rows = read_csv(t / filename)
        for quarter in range(1, 5):                      # 2025년 12월 발주처럼 해를 넘는 줄은 1분기에 넣는다
            part = [r for r in rows if (1 if r[date_col][:4] < "2026" else (int(r[date_col][5:7]) - 1) // 3 + 1) == quarter]
            csv_file(rng, used, labels, part, role, None, f"{title} ({quarter}분기)", [f"{h}_2026_{quarter}Q" for h in hints], dept=dept,
                     note="2026년 운영 장부. 수요가 아니다", period=f"2026년 {quarter}분기")


def make_unrelated(rng, used, labels):
    for i in range(N_UNRELATED):
        template = ms.ETC[i % len(ms.ETC)]
        blocks, source, _ = template(rng)
        hint = rng.random() < 0.3
        name = unique_name((rng.choice(["자료", "대장"]) + rng.choice(["_2027-01", "(1월)", "_v2", " 최종", ""])) if hint else rng.choice(NEUTRAL), used, rng)
        ms.write_workbook(OUT / name, rng, random.Random(f"{SEED}-style-{name}"), blocks, rng.choice([0, 0, 0, 1, 2]),
                          rng.choices(["none", "cover", "empty", "notes"], [0.85, 0.05, 0.04, 0.06])[0], rng.choice(["Sheet1", "Data", "조회결과", "raw", "Report"]), source)
        labels.append({"file": name, "role": "unrelated", "entity": None, "needed_for_forecast": False, "needed_for_plan": False, "duplicate_of": None, "duplicate_kind": None,
                       "name_kind": "hint" if hint else "neutral", "template": template.__name__, "note": "숫자는 임의다. 원본 장부와 무관"})


def build(raw: pathlib.Path) -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    rng, used, labels = random.Random(SEED), set(), []
    sales = make_sales(rng, used, raw, labels)
    make_duplicates(rng, used, sales, labels)
    make_masters(rng, used, raw, labels)
    make_operations(rng, used, raw, labels)
    make_unrelated(rng, used, labels)
    roles: dict[str, int] = {}
    for x in labels:
        key = "sales_duplicate" if x["role"] == "sales" and x["duplicate_of"] else x["role"]
        roles[key] = roles.get(key, 0) + 1
    doc = {"seed": SEED, "note": "SYNTHETIC. 실제 기업 자료가 아니다. 숫자는 이희원 담당 CHUNGPAMO-2027 합성 자료(generate.py, seed 20261115)의 raw 장부에서 옮겼다.",
           "rule": "월별 수요 = 주문일자의 달, 구분 '정상' 줄의 수량 합. '취소' 제외, '반품'은 따로. duplicate_of 가 있는 파일은 합치지 않는다.",
           "standard_fields": {"sales": {"order_date": "주문일자", "product_id": "제품코드", "quantity": "수량", "unit": "단위", "kind": "구분"},
                               "product": {"product_id": "제품코드", "product_name": "제품명", "unit": "기준단위", "product_type": "제품유형", "safety_stock": "안전재고"}},
           "counts": {"files": len(labels), "by_role": roles}, "files": sorted(labels, key=lambda x: x["file"].lower())}
    LABELS.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"xlsx {len(labels)}개 → {OUT}")
    print(f"정답표 → {LABELS}")
    print("역할별:", ", ".join(f"{k} {v}" for k, v in sorted(roles.items())))


# ---------------------------------------------------------------------------
# 검증: 만든 파일을 정답표가 가리키는 자리에서 다시 읽어 원본 결과와 맞춰 본다
# ---------------------------------------------------------------------------
def read_table(item) -> list[dict]:
    """정답표의 시트·줄·열 글자대로 파일을 읽는다. 열 이름이 정답표와 같은지도 본다."""
    t = item["table"]
    wb = load_workbook(OUT / item["file"], read_only=True, data_only=True)
    ws = wb[t["sheet"]]
    index = {canon: _col_index(c["col"]) - 1 for canon, c in t["columns"].items()}
    out = []
    width = max(index.values()) + 1
    for n, row in enumerate(ws.iter_rows(min_row=t["header_row"], max_row=t["last_row"], values_only=True), t["header_row"]):
        row = tuple(row) + (None,) * (width - len(row))
        if n == t["header_row"]:
            for canon, c in t["columns"].items():
                if row[index[canon]] != c["header"]:
                    raise AssertionError(f"{item['file']}: 열 이름이 정답표와 다르다 ({c['col']}{n}: {row[index[canon]]!r} != {c['header']!r})")
        elif n >= t["first_row"]:
            out.append({canon: row[i] for canon, i in index.items()})
    wb.close()
    return out


def month_of(value, kind: str) -> str:
    if kind == "date_cell":
        return f"{value.year}-{value.month:02d}"
    if kind == "text_dot":
        return value[:7].replace(".", "-")
    return value[:7]


def check(dataset: pathlib.Path) -> bool:
    doc = json.loads(LABELS.read_text(encoding="utf-8"))
    files = doc["files"]
    problems = []
    on_disk = {p.name for p in OUT.glob("*.xlsx")}
    if on_disk != {x["file"] for x in files} or len(files) != 200:
        problems.append(f"파일 수 불일치: 폴더 {len(on_disk)}개, 정답표 {len(files)}개")
    demand, totals, lines = {}, {"정상": 0, "취소": 0, "반품": 0}, 0
    fingerprints = {}
    for item in (x for x in files if x["role"] == "sales"):
        rows = read_table(item)
        key = lambda r: tuple(str(r.get(c)) for c in ("주문번호", "제품코드", "수량", "구분"))   # 어느 파일에나 남아 있는 열만 본다  # noqa: E731
        fingerprints[item["file"]] = sorted(key(r) for r in rows)
        if len(rows) != item["rows"]:
            problems.append(f"{item['file']}: 줄 수 {len(rows)} != 정답표 {item['rows']}")
        if item["duplicate_of"]:
            continue
        lines += len(rows)
        for r in rows:
            if r["단위"] not in ("팩", "EA"):
                problems.append(f"{item['file']}: 모르는 단위 {r['단위']!r}")
            totals[r["구분"]] += int(r["수량"])
            if r["구분"] == "정상":
                k = (r["제품코드"], month_of(r["주문일자"], item["date_kind"]))
                demand[k] = demand.get(k, 0) + int(r["수량"])
    for item in (x for x in files if x["role"] == "sales" and x["duplicate_of"]):
        if fingerprints[item["file"]] != fingerprints[item["duplicate_of"]]:
            problems.append(f"{item['file']}: 사본인데 원본 {item['duplicate_of']} 과 내용이 다르다")
    expected = {(r["product_id"], r["period"]): int(r["demand_qty"]) for r in read_csv(dataset / "upload" / "05_monthly_demand.csv")}
    diff = [k for k in set(expected) | set(demand) if expected.get(k) != demand.get(k)]
    raw_lines = sum(len(read_csv(p)) for p in sorted((dataset / "raw" / "transactions").glob("판매현황_*.csv")))
    got = {"normal": totals["정상"], "cancelled": totals["취소"], "returns": -totals["반품"]}
    products = {}
    for item in (x for x in files if x["role"] == "product"):
        for r in read_table(item):
            products[r["제품코드"]] = (r["제품명"], r["기준단위"], r["제품유형"], str(r["안전재고"]))
    upload_products = {r["제품코드"]: (r["제품명"], r["단위"], r["제품유형"], r["안전재고"]) for r in read_csv(dataset / "upload" / "01_products.csv")}
    print(f"판매 파일 {sum(1 for x in files if x['role'] == 'sales' and not x['duplicate_of'])}개(사본 {sum(1 for x in files if x['role'] == 'sales' and x['duplicate_of'])}개 제외)를 다시 읽음")
    print(f"  주문 줄 수      {lines:,} (원본 {raw_lines:,}) {'일치' if lines == raw_lines else '불일치'}")
    print(f"  월별 수요       {len(demand)}행 (upload {len(expected)}행), 다른 행 {len(diff)}개")
    print(f"  정상/취소/반품  {got['normal']:,} / {got['cancelled']:,} / {got['returns']:,} (기준 {EXPECTED['normal']:,} / {EXPECTED['cancelled']:,} / {EXPECTED['returns']:,})")
    print(f"  제품 목록 합침  {len(products)}개, upload/01_products.csv 와 {'일치' if products == upload_products else '불일치'}")
    if diff:
        problems.append(f"월별 수요가 {len(diff)}행 다르다. 예: {sorted(diff)[:3]}")
    if lines != raw_lines:
        problems.append("주문 줄 수가 원본과 다르다")
    if got != EXPECTED:
        problems.append("정상/취소/반품 합계가 기준과 다르다")
    if products != upload_products:
        problems.append("제품 목록을 합친 결과가 upload/01_products.csv 와 다르다")
    for line in problems:
        print("  문제:", line)
    print("검증 통과" if not problems else f"검증 실패 ({len(problems)}건)")
    return not problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="새로 만들지 않고 이미 있는 파일만 검증한다")
    parser.add_argument("--dataset", type=pathlib.Path, default=DATASET, help="CHUNGPAMO-2027 산출물 폴더 (raw/, upload/ 가 들어 있는 곳)")
    args = parser.parse_args()
    if not (args.dataset / "raw" / "transactions").is_dir():
        sys.exit(f"원본 장부가 없다: {args.dataset / 'raw'}\n먼저 python -X utf8 modules/planning_engine/synthetic/generate.py 로 만들거나 --dataset 으로 위치를 준다.")
    if not args.check:
        build(args.dataset / "raw")
    sys.exit(0 if check(args.dataset) else 1)


if __name__ == "__main__":
    main()

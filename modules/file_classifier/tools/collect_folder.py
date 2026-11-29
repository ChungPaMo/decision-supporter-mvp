"""폴더의 엑셀에서 판매 자료와 제품 목록을 골라 표준 원장 CSV로 다시 쓴다 (file_classifier.collect 를 폴더에 돌리는 도구).

    python -X utf8 modules/file_classifier/tools/collect_folder.py <엑셀 폴더> --out <결과 폴더>
    python -X utf8 modules/file_classifier/tools/collect_folder.py modules/file_classifier/samples/inbox_chungpamo \
        --labels modules/file_classifier/samples/labels_chungpamo.json --dataset .artifacts/ingestion-e2e-dataset

--out      판매원장_모음_<연도>.csv, 제품목록_모음.csv, 파일별판정.csv 를 쓴다. 주지 않으면 쓰지 않는다.
--labels   정답표와 비교한다 (판매 파일을 다 골랐는가, 아닌 것을 잘못 골랐는가, 사본 쌍이 맞는가).
--dataset  CHUNGPAMO-2027 산출물 폴더. 원장을 '정상' 줄만 달별로 더해 upload/05_monthly_demand.csv 와 비교하고,
           제품 목록을 upload/01_products.csv 와 비교한다. 이 더하기는 확인용이며 실제 합산은 서버의 판매 변환이 한다.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import pathlib
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
sys.path.insert(0, str(HERE.parents[2]))

from file_classifier import collect as col  # noqa: E402


def read_csv(path: pathlib.Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def score(result: dict, labels: dict) -> list[str]:
    truth = {x["file"]: x for x in labels["files"]}
    got = {x["file"]: x for x in result["files"]}
    problems = []
    sales_truth = {f for f, x in truth.items() if x["role"] == "sales"}                  # 사본 포함 116개
    sales_got = {f for f, x in got.items() if x["kind"] in (col.SALES, col.DUPLICATE, col.HOLD)}
    missed, wrong = sorted(sales_truth - sales_got), sorted(sales_got - sales_truth)
    pairs_truth = {frozenset((f, x["duplicate_of"])) for f, x in truth.items() if x.get("duplicate_of")}
    pairs_got = {frozenset((f, x["duplicate_of"])) for f, x in got.items() if x["kind"] == col.DUPLICATE}
    hold = sorted(f for f, x in got.items() if x["kind"] == col.HOLD)
    product_truth = {f for f, x in truth.items() if x["role"] == "product"}
    product_got = {f for f, x in got.items() if x["kind"] == col.PRODUCT}
    print(f"판매 파일      정답 {len(sales_truth)}개 중 {len(sales_truth & sales_got)}개 고름, 놓침 {len(missed)}, 잘못 고름 {len(wrong)}, 확인 필요로 둠 {len(hold)}")
    print(f"사본 쌍        정답 {len(pairs_truth)}쌍 중 {len(pairs_truth & pairs_got)}쌍 맞음, 틀린 쌍 {len(pairs_got - pairs_truth)}")
    print(f"제품 목록      정답 {len(product_truth)}개 중 {len(product_truth & product_got)}개 고름, 잘못 고름 {len(product_got - product_truth)}")
    wrong_rows = [f for f in sales_truth & sales_got if got[f]["rows"] != truth[f]["rows"]]
    wrong_head = [f for f in sales_truth & sales_got if (got[f]["sheet"], got[f]["header_row"]) != (truth[f]["table"]["sheet"], truth[f]["table"]["header_row"])]
    print(f"표 위치        시트·머리글 줄이 다른 파일 {len(wrong_head)}개, 줄 수가 다른 파일 {len(wrong_rows)}개")
    for label, items in (("놓침", missed), ("잘못 고름", wrong), ("확인 필요", hold), ("줄 수 다름", wrong_rows), ("머리글 다름", wrong_head)):
        for f in items[:5]:
            print(f"  {label}: {f} — {got[f]['reason']}")
    if missed or wrong or hold or pairs_truth != pairs_got or product_truth != product_got or wrong_rows or wrong_head:
        problems.append("정답표와 다르다")
    return problems


def compare(result: dict, dataset: pathlib.Path) -> list[str]:
    problems = []
    demand, lines = {}, 0
    for ledger in result["ledgers"]:
        for r in csv.DictReader(io.StringIO(ledger["content"])):
            lines += 1
            if r["구분"] == "정상":
                key = (r["제품코드"], r["주문일자"][:7])
                demand[key] = demand.get(key, 0) + int(r["수량"])
    expected = {(r["product_id"], r["period"]): int(r["demand_qty"]) for r in read_csv(dataset / "upload" / "05_monthly_demand.csv")}
    diff = [k for k in set(expected) | set(demand) if expected.get(k) != demand.get(k)]
    raw_lines = sum(len(read_csv(p)) for p in sorted((dataset / "raw" / "transactions").glob("판매현황_*.csv")))
    print(f"주문 줄 수     {lines:,} (원본 {raw_lines:,}) {'일치' if lines == raw_lines else '불일치'}")
    print(f"월별 수요      {len(demand)}행 (upload {len(expected)}행), 다른 행 {len(diff)}개")
    if diff or lines != raw_lines:
        problems.append("월별 수요나 줄 수가 원본과 다르다")
    if result["products"]:
        mine = [tuple(r.values()) for r in csv.DictReader(io.StringIO(result["products"]["content"]))]
        theirs = [tuple(r.values()) for r in read_csv(dataset / "upload" / "01_products.csv")]
        same = sorted(mine) == sorted(theirs)
        print(f"제품 목록      {len(mine)}개, upload/01_products.csv 와 {'일치' if same else '불일치'}")
        if not same:
            problems.append("제품 목록이 upload 와 다르다")
    else:
        print("제품 목록      찾지 못함")
        problems.append("제품 목록을 찾지 못했다")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=pathlib.Path)
    parser.add_argument("--out", type=pathlib.Path)
    parser.add_argument("--labels", type=pathlib.Path)
    parser.add_argument("--dataset", type=pathlib.Path)
    args = parser.parse_args()
    paths = sorted(p for p in args.folder.iterdir() if p.suffix.lower() in (".xlsx", ".xlsm", ".csv") and not p.name.startswith("~$"))
    started = time.perf_counter()
    result = col.collect([(p.name, p.read_bytes()) for p in paths])
    elapsed = time.perf_counter() - started
    s = result["summary"]
    print(f"파일 {s['files']}개를 {elapsed:.1f}초에 읽음 ({col.VERSION})")
    print(f"  판매 자료 {s['sales_files']}개, 사본 {s['duplicate_files']}개, 확인 필요 {s['hold_files']}개, 제품 목록 {s['product_files']}개, 쓰지 않음 {s['other_files']}개, 읽지 못함 {s['unreadable_files']}개")
    print(f"  판매 줄 {s['sales_rows']:,}개 ({s['period_from']} ~ {s['period_to']}), 빠진 달 {len(s['missing_months'])}개, 행번호를 붙인 파일 {s['line_made_files']}개")
    print(f"  줄 수 {s['rows_by_status']}, 수량 {s['qty_by_status']}")
    print(f"  원장 {len(result['ledgers'])}개: " + ", ".join(f"{x['filename']} {x['rows']:,}줄" for x in result["ledgers"]))
    print(f"  제품 {s['products']}개, 판매에는 있는데 제품 목록에 없는 코드 {s['sold_but_not_listed']}, 내용이 엇갈린 코드 {s['product_conflicts']}")
    problems = []
    if args.labels:
        problems += score(result, json.loads(args.labels.read_text(encoding="utf-8")))
    if args.dataset:
        problems += compare(result, args.dataset)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        for ledger in result["ledgers"]:
            (args.out / ledger["filename"]).write_text(ledger["content"], encoding="utf-8-sig", newline="")
        if result["products"]:
            (args.out / result["products"]["filename"]).write_text(result["products"]["content"], encoding="utf-8-sig", newline="")
        with (args.out / "파일별판정.csv").open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["파일", "판정", "시트", "머리글 줄", "줄 수", "사본의 원본", "이유"])
            writer.writerows([x["file"], x["kind"], x["sheet"] or "", x["header_row"] or "", x["rows"], x["duplicate_of"] or "", x["reason"]] for x in result["files"])
        print(f"결과를 {args.out} 에 씀")
    if args.labels or args.dataset:
        print("검증 통과" if not problems else "검증 실패: " + "; ".join(problems))
        sys.exit(0 if not problems else 1)


if __name__ == "__main__":
    main()

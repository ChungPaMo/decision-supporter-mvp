"""Search every original sheet for potential documentary evidence before joining by item ID."""
from collections import Counter, defaultdict
from pathlib import Path
import argparse
import json
import re

from openpyxl import load_workbook

from verify_midterm_corpus import INBOX, ROOT, verify_inbox


# Broad retrieval includes near misses. Mentions alone never authorize master changes.
TERMS = {
    "bom_revision": r"version|revision|개정|버전|변경번호|효력|유효시작|valid.?from|effective.?date",
    "bom_release": r"승인|결재|활성|approved|release.?status|is.?active",
    "inventory_snapshot": r"스냅샷|재고기준일|as.?of.?date|전사합계|전체창고합계|snapshot.?scope",
    "allocation": r"할당|allocated|reserved|예약",
    "actual_sale": r"판매일|출하확정|판매확정|출고확정|실출하|매출전표|sales.?invoice|actual.?shipment",
}
KEY = re.compile(r"\b(?:CP|MR)-[A-Z0-9]+(?:-[A-Z0-9]+)*\b", re.I)


def operation_keys(row):
    roles = {
        "order": {"Order", "제조오더", "작업지시번호"},
        "item": {"Material", "품번"},
        "operation": {"Operation", "공정번호", "공정순서"},
        "start": {"Earl. start", "시작일", "착수예정일"},
        "end": {"Latest finish", "종료일", "완료예정일"},
    }
    positions = {role: [i for i, value in enumerate(row) if value in aliases]
                 for role, aliases in roles.items()}
    if all(len(found) == 1 for found in positions.values()):
        return [positions[role][0] for role in roles]
    return None


def operation_date(value):
    from datetime import date, datetime

    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip().replace(".", "-").replace("/", "-"))
    except ValueError:
        return None


def scan():
    files = verify_inbox()
    mentions = defaultdict(list)
    identifiers = defaultdict(set)
    valid_operations = defaultdict(set)
    reversed_operations = []
    sheets = cells = 0
    for name in files:
        book = load_workbook(ROOT / INBOX / name, read_only=True, data_only=False)
        try:
            for sheet in book.worksheets:
                sheets += 1
                columns = None
                for row in sheet.iter_rows():
                    values = [c.value for c in row]
                    if not any(v is not None for v in values):
                        columns = None
                        continue
                    if found := operation_keys(values):
                        columns = found
                    elif columns:
                        order, item, operation, start, end = [values[i] for i in columns]
                        start, end = operation_date(start), operation_date(end)
                        if order and item and operation is not None and start and end:
                            key = (order, item, operation)
                            if start > end:
                                reversed_operations.append((name, key))
                            else:
                                valid_operations[key].add(name)
                    for cell in row:
                        value = cell.value
                        if not isinstance(value, str):
                            continue
                        cells += 1
                        for key in KEY.findall(value):
                            identifiers[key.upper()].add(name)
                        for role, pattern in TERMS.items():
                            if re.search(pattern, value, re.I):
                                mentions[role].append((name, sheet.title, cell.coordinate, value))
        finally:
            book.close()
    return dict(files=len(files), sheets=sheets, text_cells=cells,
                reversed_operations=len(reversed_operations),
                reversed_with_cross_file_key=sum(bool(valid_operations[key] - {name}) for name, key in reversed_operations),
                shared_identifiers=sum(len(names) > 1 for names in identifiers.values()),
                hits={role: len(mentions[role]) for role in TERMS},
                values={role: Counter(hit[3] for hit in mentions[role]).most_common() for role in TERMS},
                coordinates=mentions)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    result = scan()
    with parser.parse_args().output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
    print({k: v for k, v in result.items() if k not in ("coordinates", "values")})

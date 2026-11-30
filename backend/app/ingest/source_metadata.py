"""Locate explicit metadata tied to a validated table in the same workbook."""
from contextlib import nullcontext
from datetime import date, datetime
import re

from app.ingest.mapping import norm_header
from app.ingest.xlsx_layout import detect_table_candidates, workbook_layout


LABELS = {
    'Material': ('Material', '모품목', '상위 품목코드'),
    '기준수량': ('기준수량', 'Base Qty', 'base_qty'),
    'Base Qty (EA)': ('Base Qty (EA)',),
    '기준 단위': ('기준 단위', 'Base Unit'),
    'BOM ID': ('BOM ID', 'BOM 식별자'),
    'BOM Version': ('BOM Version', 'BOM 버전'),
    'Valid From': ('Valid From', 'BOM 적용 시작일', '효력 시작일'),
    'Valid To': ('Valid To', 'BOM 적용 종료일', '효력 종료일'),
    'BOM Status': ('BOM Status', 'BOM 상태'),
    'Is Active': ('Is Active', 'BOM 활성 여부'),
    'as_of_date': ('as_of_date', '기준일', '재고기준일', '재고 스냅샷 기준일'),
    'snapshot_scope': ('snapshot_scope', '재고 집계 범위'),
    'stock_unit': ('stock_unit', '재고 단위'),
}
# The explicit EA suffix is part of the evidence, although normal header matching drops it.
FIELD = {norm_header(alias): key for key, aliases in LABELS.items() if key != 'Base Qty (EA)' for alias in aliases}
TARGET_SHEET = {'targetsheet', '대상시트'}
TARGET_ROW = {'targetheaderrow', '대상헤더행'}
OTHER_LABELS = {'plant', 'usage', 'alternative', 'description', '품명', '부서', '작성자'}


def key_for(label):
    if not isinstance(label, str):
        return None
    if re.fullmatch(r'base\s*qty\s*\(\s*ea\s*\)', label.strip(), re.I):
        return 'Base Qty (EA)'
    return FIELD.get(norm_header(label))


def cell_text(cell):
    if cell is None or cell.data_type in ('f', 'e') or cell.value is None:
        return ''
    value = cell.value
    if isinstance(value, datetime):
        value = value.date() if not (value.hour or value.minute or value.second or value.microsecond) else value
        # A date-time may document a timestamp, and does not prove a date-only field.
        if isinstance(value, datetime):
            return ''
    return value.isoformat() if isinstance(value, date) else str(value).strip()


def adjacent_fields(sheet, selection):
    # Headers such as the SAP parent ID can sit left of the data rectangle.
    # Widen only when the detector identifies one table for these rows, to avoid borrowing from a neighboring table.
    overlapping = [area for area in detect_table_candidates(sheet, selection.source_sha256)
                   if area.header_row <= selection.data_end_row and selection.header_row <= area.data_end_row]
    first_col, last_col = selection.first_col, selection.last_col
    if len(overlapping) == 1:
        anchor = overlapping[0]
        if anchor.header_row == selection.header_row and anchor.first_col <= first_col <= last_col <= anchor.last_col:
            first_col, last_col = 1, sheet.max_column

    for index in range(selection.header_row - 1, max(0, selection.header_row - 9), -1):
        cells = list(sheet[index][first_col - 1:last_col])
        if not any(cell.value is not None for cell in cells):
            continue
        entries = []
        for i, cell in enumerate(cells):
            if not isinstance(cell.value, str) or cell.data_type in ('f', 'e'):
                continue
            label, separator, tail = cell.value.replace('：', ':').partition(':')
            key = key_for(label)
            if not key:
                continue
            other = next((item for item in cells[i + 1:i + 4] if item.value is not None), None)
            if not separator and other and (key_for(other.value) or norm_header(cell_text(other)) in OTHER_LABELS):
                continue
            text = tail.strip() if separator else cell_text(other)
            if text and not text.startswith('='):
                entries.append((key, text, f'{sheet.title}!{cell.coordinate if separator else other.coordinate}'))
        if not entries:
            break
        yield from entries


def linked_fields(workbook, selection):
    for sheet in workbook.worksheets:
        if sheet.sheet_state != 'visible':
            continue
        header = None
        for cells in sheet.iter_rows():
            if sheet.title == selection.sheet and selection.header_row <= cells[0].row <= selection.data_end_row:
                header = None
                continue
            names = [norm_header(cell_text(cell)) for cell in cells]
            targets = [i for i, name in enumerate(names) if name in TARGET_SHEET]
            anchors = [i for i, name in enumerate(names) if name in TARGET_ROW]
            fields = [(i, key_for(cell_text(cell))) for i, cell in enumerate(cells)]
            if len(targets) == len(anchors) == 1 and any(key for _, key in fields):
                header = (targets[0], anchors[0], [(i, key) for i, key in fields if key])
                continue
            if not any(names):
                header = None
            if header is None:
                continue
            target, anchor, fields = header
            if cell_text(cells[target]) != selection.sheet or cell_text(cells[anchor]) != str(selection.header_row):
                continue
            for i, key in fields:
                if value := cell_text(cells[i]):
                    yield key, value, f'{sheet.title}!{cells[i].coordinate}'


def table_metadata(data, selection, *, full_table_link_only=False, layout=None):
    values, locations, conflicts = {}, {}, set()
    with (nullcontext(layout) if layout is not None else workbook_layout(data)) as book:
        sheet = book[selection.sheet]
        if full_table_link_only and not any(selection == area for area in detect_table_candidates(sheet, selection.source_sha256)):
            return values, locations, []
        entries = list(linked_fields(book, selection))
        if not full_table_link_only:
            entries[:0] = adjacent_fields(sheet, selection)
    for key, value, location in entries:
        if key in values and value != values[key]:
            conflicts.add(key)
        values[key] = value
        locations.setdefault(key, location)
    return ({key: value for key, value in values.items() if key not in conflicts},
            {key: location for key, location in locations.items() if key not in conflicts}, sorted(conflicts))

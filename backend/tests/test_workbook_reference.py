"""Regression coverage on frozen workbook originals."""
from pathlib import Path

import pytest

from app.ingest.workbook_reference import preview_range
from app.ingest.xlsx_layout import detect_table_candidates, workbook_layout, xlsx_identity
from app.ingest.parsing import FileError


INBOX = Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox'


def original(filename, sheet, row):
    data = (INBOX / filename).read_bytes()
    _, digest = xlsx_identity(filename, data)
    with workbook_layout(data) as book:
        ranges = detect_table_candidates(book[sheet], digest)
    return filename, data, next(area for area in ranges if area.header_row == row)


def test_external_mps_is_separate_and_keeps_dates_and_quantities():
    filename, data, area = original('Book1.xlsx', '1월', 4)
    result = preview_range(filename, data, area, {})
    assert result.status == 'READY_FOR_APPROVAL'
    assert result.file.sha256 == area.source_sha256
    assert result.file.meta['planning_input'] is False
    assert result.table_selection == area
    assert all(record.reference_kind == 'PRODUCTION_SCHEDULE' for record in result.sheets[0].records)
    assert all(record.values.get('date') and record.values.get('qty') and record.source_row_sha256
               for record in result.sheets[0].records)


def test_reference_requires_range_and_does_not_invent_fields():
    filename, data, area = original('Book1.xlsx', '1월', 4)
    with pytest.raises(FileError, match='표 범위'):
        preview_range(filename, data, None, {})
    with pytest.raises(FileError, match='등록할 원천'):
        preview_range(filename, data, area, {'item': '@exclude'})
    with pytest.raises(FileError) as error:
        preview_range(filename, data, area.model_copy(update={'source_sha256': '1' * 64}), {})
    assert error.value.code == 'XLSX_SOURCE_CHANGED'


def test_external_inventory_uses_balance_not_allocated():
    filename, data, area = original('검토 (69).xlsx', 'Report', 2)
    result = preview_range(filename, data, area, {})
    assert result.status == 'READY_FOR_APPROVAL'
    assert all(row.reference_kind == 'STOCK_BALANCE' for row in result.sheets[0].records)
    assert any(row.values.get('reserved_qty') is not None for row in result.sheets[0].records)
    assert all('allocated_qty' not in row.values and 'as_of_date' not in row.values for row in result.sheets[0].records)


def test_crp_keeps_valid_rows_and_records_excluded_dates():
    filename, data, area = original('수정본 (14).xlsx', 'Sheet1', 7)
    result = preview_range(filename, data, area, {})
    assert result.status == 'READY_FOR_APPROVAL'
    sheet = result.sheets[0]
    partial = result.file.meta['reference_partial']
    accepted = {row.location.row for row in sheet.records}
    excluded = set(partial['excluded_rows'])
    assert accepted and excluded and not accepted.intersection(excluded)
    assert len(accepted) + len(excluded) == sheet.data_rows
    assert result.blocking_error_count == 0
    assert result.warning_count == len(excluded)
    assert all(issue.code == 'REFERENCE_ROW_EXCLUDED' and issue.location.row in excluded for issue in sheet.issues)
    assert all(row.values['date'] <= row.values['end_date'] for row in sheet.records)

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
def test_trained_reference_fallback_recovers_one_required_column_with_source_witness(monkeypatch):
    from pathlib import Path

    from pytest import raises

    from app.ingest import workbook_reference as reference
    from app.ingest.parsing import FileError
    from app.ingest.reference_learning import WEIGHTS_SHA256
    from app.ingest.xlsx_layout import inspect_xlsx

    name = 'BOM_2027-01.xlsx'
    raw = (Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox' / name).read_bytes()
    selected = inspect_xlsx(name, raw, None, 1, 1, 1, 1, detect_tables=True).table_candidates_by_sheet['Report'][0]
    original_aliases = reference.aliases
    monkeypatch.setattr(reference, 'aliases', lambda profile: {k:v for k,v in original_aliases(profile).items() if v != 'level'})
    result = reference.preview_range(name, raw, selected, {})
    assert result.status == 'READY_FOR_APPROVAL' and result.approval_required and not result.auto_approve
    learned, = [field for field in result.sheets[0].mapping if field.method == 'SUPERVISED_MODEL']
    assert learned.field == 'level' and learned.review_required and learned.col == selected.first_col
    assert result.file.meta['reference_learning']['model_sha256'] == WEIGHTS_SHA256
    settings = reference.get_settings().model_copy(update={'workbook_reference_model_enabled': False})
    monkeypatch.setattr(reference, 'get_settings', lambda: settings)
    with raises(FileError, match='원천 업무 스키마'):
        reference.preview_range(name, raw, selected, {})


def test_trained_anchor_holds_when_two_source_columns_show_same_type():
    from pathlib import Path

    from app.ingest.reference_learning import trained_anchor
    from app.ingest.xlsx_layout import inspect_xlsx, parse_selected_xlsx

    name = 'export (34).xlsx'
    raw = (Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox' / name).read_bytes()
    scopes = inspect_xlsx(name, raw, None, 1, 1, 1, 1, detect_tables=True).table_candidates_by_sheet
    scope = next(area for group in scopes.values() for area in group)
    sheet = parse_selected_xlsx(name, raw, scope).sheets[0]
    assert trained_anchor(sheet, 'date', 'CRP', set()) is None

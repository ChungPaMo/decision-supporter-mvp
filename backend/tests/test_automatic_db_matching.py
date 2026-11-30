from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook
from pytest import raises

from app.ingest.db_matching import MatchRequests, proven_archive_sheets
from app.ingest.pipeline import run_preview
from app.ingest.xlsx_layout import inspect_xlsx, workbook_layout
from app.main import app


def mixed_workbook():
    book = Workbook()
    sheet = book.active
    sheet.append(['품번', '품명', '계정구분', '재고단위', '안전재고량', '사용여부'])
    sheet.append(['P-100', '제품 하나', '제품', 'EA', 10, 'Y'])
    sheet.append(['P-100', '제품 하나', '제품', 'EA', 10, 'Y'])
    sheet.append(['M-100', '원재료 하나', '원재료', 'kg', 20, 'Y'])
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def test_db_match_reuses_read_only_result_and_converts_identical_duplicates(monkeypatch):
    from app.api import ingest_assistance

    monkeypatch.setattr(ingest_assistance, 'match_requests', MatchRequests())
    example = mixed_workbook()
    original = ingest_assistance.match_document
    calls = []

    def counted(*args):
        calls.append(args[4])
        return original(*args)

    monkeypatch.setattr(ingest_assistance, 'match_document', counted)
    data = {'category': 'ERP', 'match_id': 'replay-id'}
    with TestClient(app) as client:
        response = client.post('/ingest/db-match', files={'file': ('master.xlsx', example)}, data=data)
        replay = client.post('/ingest/db-match', files={'file': ('master.xlsx', example)}, data=data)
    assert response.status_code == replay.status_code == 200
    result = response.json()
    assert result == replay.json() and len(calls) == 1
    assert result['persisted'] is False
    assert result['tables_detected'] == 1
    assert [(row['entity'], row['status']) for row in result['results']] == [('product', 'MATCHED'), ('material', 'MATCHED')]
    preview = result['results'][0]['preview']
    assert preview['auto_approve'] is False
    assert preview['sheets'][0]['records_total'] == 1
    assert preview['file']['meta']['conversion']['duplicate_examples'] == [{'row': 3, 'kept_row': 2}]


def test_db_match_retry_recomputes_after_transient_failure():
    requests = MatchRequests()

    def unavailable():
        raise RuntimeError('temporary connection failure')

    with raises(RuntimeError, match='temporary connection failure'):
        requests.run('same-request', unavailable)
    assert requests.run('same-request', lambda: 'recovered') == 'recovered'
    assert requests.run('same-request', unavailable) == 'recovered'


def test_conflicting_product_duplicates_are_not_collapsed():
    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(mixed_workbook()))
    workbook.active['E3'] = 11
    out = BytesIO()
    workbook.save(out)
    example = out.getvalue()
    scopes = inspect_xlsx('master.xlsx', example, None, 1, 1, 1, 1, detect_tables=True)
    scope = next(iter(scopes.table_candidates_by_sheet.values()))[0]
    result = run_preview('master.xlsx', example, 'product', table_selection=scope)
    assert result.status == 'HAS_ERRORS'
    assert {i.code for i in result.sheets[0].issues} == {'DUPLICATE_PRODUCT_ID'}
    assert result.file.meta['conversion']['identical_duplicates'] == 0


def test_explicit_user_date_runs_the_same_validator():
    data = b'item_type,item_id,on_hand_qty,allocated_qty,unit\nPRODUCT,P-100,10,5,EA\n'
    options = {'@value:as_of_date': '2027-01-31'}
    preview = run_preview('stock.csv', data, 'inventory', column_overrides=options)
    assert preview.status == 'READY_FOR_APPROVAL'
    assert preview.sheets[0].records[0].as_of_date == '2027-01-31'
    assert run_preview('stock.csv', data, 'inventory', column_overrides={'@value:as_of_date': '2027-02-31'}).status == 'HAS_ERRORS'

def test_only_independently_valid_master_rows_are_eligible():
    from openpyxl import load_workbook
    from pytest import raises

    from app.ingest.parsing import FileError

    book = load_workbook(BytesIO(mixed_workbook()))
    book.active['E3'] = 11
    book.active.append(['P-200', '제품 둘', '제품', 'EA', 12, 'Y'])
    out = BytesIO()
    book.save(out)
    document = out.getvalue()
    area = next(iter(inspect_xlsx('master.xlsx', document, None, 1, 1, 1, 1,
                                  detect_tables=True).table_candidates_by_sheet.values()))[0]
    partial = run_preview('master.xlsx', document, 'product', column_overrides={'@validated_rows': '5'},
                          table_selection=area)
    assert partial.status == 'READY_FOR_APPROVAL'
    assert [(r.product_id, r.location.row) for r in partial.sheets[0].records] == [('P-200', 5)]
    with raises(FileError, match='Selected master rows are not valid'):
        run_preview('master.xlsx', document, 'product', column_overrides={'@validated_rows': '2,5'},
                    table_selection=area)

def test_frozen_master_recheck_keeps_independent_rows_and_reports_approved_conflicts():
    from decimal import Decimal
    from pathlib import Path
    from uuid import UUID

    from app.batches.repository import ApprovedProduct
    from app.ingest.validation import MasterData

    inbox = Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox'
    first = 'Book1 (16).xlsx'
    second = 'ERP_2027-01.xlsx'

    def preview(name, rows, master=None):
        data = (inbox / name).read_bytes()
        scope = inspect_xlsx(name, data, None, 1, 1, 1, 1, detect_tables=True)
        selection = scope.table_candidates_by_sheet['조회결과'][0]
        return run_preview(name, data, 'product', column_overrides={'@validated_rows': rows},
                           master=master, table_selection=selection)

    previously_approved = preview(first, '6,10,12,16,28,29,31,34,42,47,55,56')
    products = {
        row.product_id: ApprovedProduct(row.product_id, row.product_name, row.base_unit, row.product_type,
                                        Decimal(row.safety_stock_qty), 'SYNTHETIC', UUID(int=1))
        for row in previously_approved.sheets[0].records
    }
    latest = preview(second, '85,98,100,115', MasterData(products, {}, []))
    assert latest.status == 'READY_FOR_APPROVAL'
    assert [record.location.row for record in latest.sheets[0].records] == [98, 100]
    assert latest.file.meta['conversion']['deferred_master_conflict_rows'] == [85, 115]
    assert {issue.location.row for issue in latest.sheets[0].issues if issue.code == 'MASTER_ROW_DEFERRED'} == {85, 115}


def test_frozen_workbook_metadata_keeps_its_coordinate_and_requires_an_explicit_cross_sheet_anchor():
    from pathlib import Path
    from types import SimpleNamespace

    from app.ingest.source_metadata import linked_fields, table_metadata

    name = 'BOM_2027-01.xlsx'
    inbox = Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox'
    data = (inbox / name).read_bytes()
    scope = inspect_xlsx(name, data, None, 1, 1, 1, 1, detect_tables=True)
    selection = scope.table_candidates_by_sheet['Report'][0]
    values, locations, conflicts = table_metadata(data, selection)
    assert values['Material'] == 'CP-N4-3030' and values['Base Qty (EA)'] == '1'
    assert locations['Material'] == 'Report!E1' and not conflicts
    assert 'Valid From' not in values

    def cells(row, *values):
        return tuple(SimpleNamespace(value=value, data_type='s', row=row, coordinate=f'{column}{row}')
                     for column, value in zip('ABC', values, strict=True))

    rows = [
        cells(1, 'target_sheet', 'target_header_row', 'BOM Status'),
        cells(2, 'Sheet2', str(selection.header_row), 'APPROVED'),
        cells(3, selection.sheet, str(selection.header_row + 1), 'APPROVED'),
        cells(4, selection.sheet, str(selection.header_row), 'DRAFT'),
    ]
    metadata = SimpleNamespace(title='Metadata', sheet_state='visible', iter_rows=lambda: iter(rows))
    assert list(linked_fields(SimpleNamespace(worksheets=[metadata]), selection)) == [('BOM Status', 'DRAFT', 'Metadata!C4')]


def test_original_inventory_allocation_requires_confirmed_role_and_preserves_other_holds():
    from pathlib import Path

    name = 'data (34).xlsx'
    data = (Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox' / name).read_bytes()
    layout = inspect_xlsx(name, data, None, 1, 1, 1, 1, detect_tables=True)
    area = layout.table_candidates_by_sheet['조회결과'][0]

    def reasons(overrides):
        result = run_preview(name, data, 'inventory', table_selection=area, column_overrides=overrides)
        return {hold.code for sheet in result.sheets for hold in sheet.holds}

    assert 'STOCK_ALLOCATION_UNKNOWN' in reasons({})
    confirmed = reasons({'allocated_qty': 'Reserved stock'})
    assert 'STOCK_ALLOCATION_UNKNOWN' not in confirmed
    assert 'STOCK_SCOPE_UNKNOWN' in confirmed


def test_original_workbook_keeps_archive_coordinates_but_does_not_offer_duplicate_registration():
    name = 'report (91).xlsx'
    raw = (Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox' / name).read_bytes()
    with TestClient(app) as client:
        response = client.post('/ingest/db-match', files={'file': (name, raw)}, data={'category': 'BOM'})
    assert response.status_code == 200
    rows = response.json()['results']
    originals = [row for row in rows if row['table_selection']['sheet'] != '수정전']
    archives = [row for row in rows if row['table_selection']['sheet'] == '수정전']
    assert archives and {row['status'] for row in archives} == {'UNSUPPORTED'}
    assert all(row['preview'] is None and not row['overrides'] for row in archives)
    assert any(row['entity'] == 'workbook_reference' and row['status'] == 'MATCHED' for row in originals)


def test_original_bom_matching_reuses_layout_for_official_and_reference_metadata(monkeypatch):
    from app.ingest import source_metadata

    name = 'BOM_2027-01.xlsx'
    raw = (Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox' / name).read_bytes()

    def unexpected_reopen(_):
        raise AssertionError('Matching should reuse the layout during both metadata lookups')

    monkeypatch.setattr(source_metadata, 'workbook_layout', unexpected_reopen)
    with TestClient(app) as client:
        response = client.post('/ingest/db-match', files={'file': (name, raw)}, data={'category': 'BOM'})
    assert response.status_code == 200
    results = response.json()['results']
    assert any(row['entity'] == 'bom' and row['status'] == 'REVIEW' for row in results)
    assert any(row['entity'] == 'workbook_reference' and row['status'] == 'MATCHED' for row in results)


def test_archive_requires_identical_content_and_table_structure():
    raw = (Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox/report (91).xlsx').read_bytes()
    with workbook_layout(raw) as book:
        archive = book['수정전']
        primary = book[proven_archive_sheets(book)['수정전']]
        original = next(c for row in archive.iter_rows() for c in row if c.data_type == 'n' and c.value is not None)
        before = original.number_format
        original.number_format = '0.000000'
        assert '수정전' not in proven_archive_sheets(book)
        original.number_format = before
        original.value = primary.cell(original.row, original.column).value + 1
        assert '수정전' not in proven_archive_sheets(book)


def test_original_master_partial_candidates_require_explicit_review_before_registration():
    name = 'Book1 (16).xlsx'
    raw = (Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox' / name).read_bytes()
    with TestClient(app) as client:
        response = client.post('/ingest/db-match', files={'file': (name, raw)}, data={'category': 'ERP'})
    assert response.status_code == 200
    candidates = [row for row in response.json()['results'] if row['entity'] == 'product']
    assert len(candidates) == 2
    assert all(row['status'] == 'REVIEW' and '@validated_rows' not in row['overrides'] for row in candidates)
    assert {row['preview']['status'] for row in candidates} == {'MAPPING_HOLD', 'HAS_ERRORS'}

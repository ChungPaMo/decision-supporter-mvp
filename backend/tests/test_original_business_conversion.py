from dataclasses import replace
from fractions import Fraction
from pathlib import Path

from app.ingest import source_metadata
from app.ingest.business_conversion import prepare_table
from app.ingest.business_tables import workbook_route
from app.ingest.pipeline import run_preview
from app.ingest.xlsx_layout import parse_selected_xlsx


INBOX = Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox'


def test_original_domestic_bom_scales_loss_and_retains_parent_basis():
    source = INBOX / '수정본.xlsx'
    data = source.read_bytes()
    route, selection, _ = workbook_route(source.name, data)
    assert route == ('block_bom', 'bom')
    result = run_preview(source.name, data, 'bom', table_selection=selection)
    assert result.status == 'MAPPING_HOLD'
    first = result.file.meta['conversion']['examples'][0]
    assert first['parent'] == 'CP-N4-2524'
    assert first['component'] == 'MR-N4'
    assert Fraction(first['qty_per_parent_unit']) == Fraction('13.28')
    assert Fraction(first['scrap_rate']) == Fraction('0.02')
    assert first['base_unit'] == 'EA'


def test_original_mixed_master_cannot_be_registered_as_inventory():
    source = INBOX / 'ERP_2027-01.xlsx'
    data = source.read_bytes()
    _, selection, _ = workbook_route(source.name, data)
    result = run_preview(source.name, data, 'inventory', table_selection=selection)
    assert result.status == 'MAPPING_HOLD'
    assert result.sheets[0].holds[0].code == 'SOURCE_ROLE_MISMATCH'
    assert not result.sheets[0].records


def test_flat_bom_links_release_to_a_single_parent_and_a_complete_table(monkeypatch):
    source = INBOX / 'Book1 (30).xlsx'
    data = source.read_bytes()
    route, selection, _ = workbook_route(source.name, data)
    assert route == ('flat_bom', 'bom')
    parsed = parse_selected_xlsx(source.name, data, selection)
    first = parsed.sheets[0].rows[0]
    parent = first.cells[0].value
    release = {'Material': parent, '기준수량': '1 EA', 'BOM ID': 'RELEASE', 'BOM Version': 'A',
               'Valid From': '2027-01-01', 'BOM Status': 'APPROVED', 'Is Active': 'true'}
    monkeypatch.setattr(source_metadata, 'linked_fields', lambda *_: (
        (label, value, f'Release!C{index}') for index, (label, value) in enumerate(release.items(), start=2)))
    values, _, conflicts = source_metadata.table_metadata(data, selection, full_table_link_only=True)
    assert values == release and not conflicts

    sheet = replace(parsed.sheets[0], rows=[first])
    _, mapping = prepare_table(parsed, data, sheet, 'bom', None, None)
    assert {'bom_id', 'bom_version', 'valid_from', 'status', 'is_active', 'base_qty'} <= mapping.fields.keys()
    assert parsed.meta['conversion']['metadata_sources']['BOM Version'] == 'Release!C5'
    assert any(hold.code == 'BOM_SOURCE_INCOMPLETE' for hold in mapping.holds)

    _, overridden = prepare_table(parsed, data, sheet, 'bom', {'product_id': 'A'}, None)
    assert any(hold.code == 'BOM_RELEASE_SCOPE_UNCONFIRMED' for hold in overridden.holds)
    assert not parsed.meta['conversion']['header_values']

    release['Material'] = first.cells[1].value
    _, mismatched = prepare_table(parsed, data, sheet, 'bom', None, None)
    assert any(hold.code == 'BOM_RELEASE_SCOPE_UNCONFIRMED' for hold in mismatched.holds)
    assert not parsed.meta['conversion']['header_values']

    partial = selection.model_copy(update={'data_end_row': selection.data_end_row - 1})
    assert source_metadata.table_metadata(data, partial, full_table_link_only=True) == ({}, {}, [])

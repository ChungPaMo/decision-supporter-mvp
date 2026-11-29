from fractions import Fraction
from pathlib import Path

from app.ingest.business_tables import workbook_route
from app.ingest.pipeline import run_preview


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

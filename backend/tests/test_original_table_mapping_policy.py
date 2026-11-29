"""Even a supported original is only a candidate source until the user confirms its role."""
from hashlib import sha256
from pathlib import Path

from file_classifier.tables import find_tables_in_xlsx

from app.api.ingest_assistance import recommend_for_request
from app.config import Settings
from app.ingest.profiling import parse_analysis_file
from contracts.interfaces.xlsx import XlsxTableSelection


def test_order_date_requires_transformation_but_explicit_user_selection_survives():
    path = Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox/data.xlsx'
    data = path.read_bytes()
    table = next(box for box in find_tables_in_xlsx(data) if box.sheet == 'Report' and box.header_row == 5)
    fields = table.as_dict()
    fields.pop('total_row')
    selection = XlsxTableSelection(source_sha256=sha256(data).hexdigest(), **fields)
    parsed = parse_analysis_file(path.name, data, selection)
    settings = Settings(_env_file=None, ai_mapping_fusion_enabled=False)

    def order_date(overrides):
        reply = recommend_for_request(settings, None, parsed, 'monthly_demand', 'CHUNGPAMO-2027', None, overrides, False)
        return next(col for col in reply.sheets[0].suggestions if col.source_column == '수주일자')

    automatic = order_date({})
    assert not automatic.suggestions
    assert any(reason.startswith('TRANSFORM_SALES_LEDGER:') for reason in automatic.unresolved_reasons)
    chosen = order_date({'period': '수주일자'}).suggestions[0]
    assert (chosen.target_field, chosen.method, chosen.requires_review) == ('period', 'USER_OVERRIDE', True)

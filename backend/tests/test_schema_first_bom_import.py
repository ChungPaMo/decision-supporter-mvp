"""Policy boundaries and exact values in released synthetic workbooks."""
from decimal import Decimal
import gzip
import json
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError
import pytest

from app.batches.bom_simulation import BomSimulationRequest, projection
from app.batches.late_binding_contract import BindingApply, BindingRequest, NewBomPolicy
from app.ingest.bom_creation import BomCreation
from app.ingest.pipeline import run_preview
from app.ingest.validation import KnownMaterial, KnownProduct, MasterData
from app.integrations.planning_validation import validate_input
from app.errors import ApiError
from contracts.interfaces.planning import ApprovedSource
from contracts.interfaces.xlsx import XlsxTableSelection
from tests.test_real_planning_integration import official


ROOT = Path(__file__).resolve().parents[2]
POLICY = NewBomPolicy(organization='CHUNGPAMO', site='P1', effective_from='2027-01-01')
DATASET = 'UPLOAD-TEST'
SOURCE_ID = UUID(int=1)


@pytest.fixture(scope='module')
def source():
    file = ROOT / 'contracts/examples/workbook_db_gold_f874ddeb.json.gz'
    gold = json.loads(gzip.decompress(file.read_bytes()))
    for key, row in zip(gold['keys'], gold['candidates'], strict=True):
        if (key[0] == 'data (60).xlsx' and key[1] == 'workbook_reference' and key[3]['sheet'] == 'raw'
                and row.get('reference_kind') == 'BOM_COMPONENT'
                and {record['values'].get('parent_item') for record in row['rows']} == {'CP-N2-3030'}):
            selected = XlsxTableSelection.model_validate(key[3])
            raw = (ROOT / 'modules/file_classifier/samples/inbox' / key[0]).read_bytes()
            materials = {record['values']['component_item']: KnownMaterial(
                record['values']['component_item'], record['values']['component_item'], record['values']['unit'])
                for record in row['rows']}
            master = MasterData(products={'CP-N2-3030': KnownProduct('CP-N2-3030', 'CP-N2-3030', 'EA')},
                                materials=materials)
            return key[0], raw, selected, master, row['rows']
    pytest.fail('Frozen source range not found')


def test_import_creates_destination_fields_without_changing_original_quantities(source):
    name, raw, selection, master, expected = source
    legacy = run_preview(name, raw, 'bom', table_selection=selection, master=master)
    assert legacy.status == 'MAPPING_HOLD'
    created = run_preview(name, raw, 'bom', table_selection=selection, master=master,
                          business_evidence=BomCreation(DATASET, POLICY))
    assert created.status == 'READY_FOR_APPROVAL'
    origins = created.file.meta['new_bom_import']
    assert origins['value_origins']['valid_from'] == 'USER_DESTINATION_POLICY'
    assert origins['value_origins']['status'] == 'EXPLICIT_LOCAL_APPROVAL_REQUIRED'
    assert origins['origin_cells']['Material'] == 'raw!B6'
    for result, original in zip(created.sheets[0].records, expected, strict=True):
        values = original['values']
        assert (result.location.row, result.component_id, Decimal(result.qty_per), result.unit,
                Decimal(result.scrap_rate)) == (original['row'], values['component_item'],
                                                Decimal(values['qty']), values['unit'], Decimal(values['loss_pct']) / 100)
        assert result.product_id == values['parent_item']
        assert (result.valid_from, result.bom_id, result.bom_version, result.is_active) == (
            '2027-01-01', origins['generated_bom_id'], origins['generated_revision'], False)
    assert BomCreation(DATASET, POLICY).fields('CP-N2-3030', selection) != (
        BomCreation('UPLOAD-OTHER', POLICY).fields('CP-N2-3030', selection))
    assert projection(created.sheets[0].records, SOURCE_ID).source_type == 'SIMULATION_ONLY'


def test_new_import_cannot_create_missing_master_or_guess_unit(source):
    name, raw, selection, master, _ = source
    code, item = next((code, item) for code, item in master.materials.items() if item.base_unit == 'kg')
    setup = {'table_selection': selection, 'business_evidence': BomCreation(DATASET, POLICY)}
    del master.materials[code]
    try:
        result = run_preview(name, raw, 'bom', master=master, **setup)
        assert result.status == 'MAPPING_HOLD'
        assert 'NEW_BOM_COMPONENT_NOT_APPROVED' in {hold.code for hold in result.sheets[0].holds}
    finally:
        master.materials[code] = item
    changed = MasterData(products=master.products, materials={**master.materials, code: KnownMaterial(code, code, 'g')})
    exact = run_preview(name, raw, 'bom', master=changed, **setup)
    assert 'BOM_UNIT_INCOMPATIBLE' in {hold.code for hold in exact.sheets[0].holds}
    converted = run_preview(name, raw, 'bom', master=changed, table_selection=selection, business_evidence=BomCreation(
        DATASET, POLICY.model_copy(update={'unit_conversion': 'SI_MASS'})))
    assert converted.status == 'READY_FOR_APPROVAL'
    original = next(row for row in source[-1] if row['values']['component_item'] == code)
    record, = [row for row in converted.sheets[0].records if row.component_id == code]
    assert (record.unit, Decimal(record.qty_per)) == ('g', Decimal(original['values']['qty']) * 1000)


def test_new_policy_requires_confirmed_apply_and_separate_external_evidence(source):
    selection = source[2]
    target = {'source_batch_id': SOURCE_ID, 'expected_version': 2, 'expected_source_sha256': selection.source_sha256,
              'selection': selection}
    body = {'entity': 'bom', 'targets': [target], 'reviewed_by': 'REVIEWER', 'new_bom_policy': POLICY}
    preview = BindingRequest.model_validate(body)
    assert preview.new_bom_policy == POLICY
    with pytest.raises(ValidationError):
        BindingApply.model_validate({**body, 'preview_digest': 'a' * 64})
    assert BindingApply.model_validate({**body, 'preview_digest': 'a' * 64, 'policy_confirmed': True})
    with pytest.raises(ValidationError):
        BindingRequest.model_validate({**body, 'evidence_ref': 'EXTERNAL-RELEASE'})
    with pytest.raises(ValidationError):
        BindingRequest.model_validate({**body, 'entity': 'inventory'})


def test_simulation_source_does_not_validate_as_an_operational_bom(official):
    existing = official.approved_inputs.boms[0]
    source = next(row for row in official.approved_inputs.sources if row.batch_id == existing.batch_id)
    new_source = ApprovedSource.model_validate({**source.model_dump(), 'batch_id': SOURCE_ID, 'entity': 'workbook_reference'})
    simulated = existing.model_copy(update={'batch_id': SOURCE_ID, 'source_type': 'SIMULATION_ONLY'})
    inputs = official.approved_inputs.model_copy(update={
        'boms': [simulated, *official.approved_inputs.boms[1:]], 'sources': [*official.approved_inputs.sources, new_source],
    })
    snapshot = official.model_copy(update={'approved_inputs': inputs})
    with pytest.raises(ApiError) as rejected:
        validate_input(official.command, snapshot)
    assert rejected.value.details['reason'] == 'APPROVED_SOURCE_MISMATCH'
    validate_input(official.command, snapshot, simulation_bom_sources={SOURCE_ID})


def test_what_if_requires_replayable_baseline(source, official):
    selection = source[2]
    request = {'policy': POLICY, 'confirmed': True, 'command': official.command,
               'targets': [{'source_batch_id': SOURCE_ID, 'expected_version': 2,
                            'expected_source_sha256': selection.source_sha256, 'selection': selection}]}
    assert BomSimulationRequest.model_validate(request).confirmed
    with pytest.raises(ValidationError):
        BomSimulationRequest.model_validate({**request, 'overrides': {'demand_multiplier': '1.2'}})
    with pytest.raises(ValidationError):
        BomSimulationRequest.model_validate({**request, 'confirmed': False})

from dataclasses import replace
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.api.batches import get_service
from app.batches.late_binding import late_binding
from app.batches.late_binding_contract import BindingApply, BindingRequest, BomEvidence
from app.batches.service import BatchService
from app.errors import ApiError
from app.ingest.workbook_reference import calculated_values, preview_range
from app.ingest.xlsx_layout import inspect_xlsx
from app.main import app
from tests.fakes import FakeTx, InMemoryBatchRepository


INBOX = Path(__file__).resolve().parents[2] / 'modules/file_classifier/samples/inbox'


@pytest.fixture
def source_batches(monkeypatch):
    """Use the original table ranges, with the put-after-approval state as the DB test double."""
    from app.batches.repository import BatchRecord
    from app.ingest.pipeline import result_digest, snapshot
    from datetime import datetime, timezone

    name = 'BOM_2027-01.xlsx'
    content = (INBOX / name).read_bytes()
    selections = inspect_xlsx(name, content, None, 1, 1, 1, 1, detect_tables=True).table_candidates_by_sheet['Report'][:2]
    repo = InMemoryBatchRepository()
    payload = []
    for index, selection in enumerate(selections, 1):
        raw = preview_range(name, content, selection, {})
        assert raw.status == 'READY_FOR_APPROVAL'
        batch_id = UUID(int=index)
        rec = BatchRecord(batch_id=batch_id, entity='workbook_reference', status='APPROVED',
                          source_type='SYNTHETIC', source_name=name, source_note='f874ddeb',
                          source_sha256=selection.source_sha256, created_by='REVIEWER-01',
                          created_at=datetime.now(timezone.utc), default_unit=None, column_overrides={},
                          sheet_filter=None, blocking_error_count=0, warning_count=0,
                          result_digest=result_digest(raw), validation_result=snapshot(raw), version=2)
        repo.state.batches[batch_id], repo.state.files[batch_id] = rec, content
        payload.append({'source_batch_id':str(batch_id), 'expected_source_sha256':rec.source_sha256,
                        'expected_version':rec.version, 'selection':selection.model_dump(mode='json')})
    assert len(payload) == 2 and payload[0]['selection'] != payload[1]['selection']

    def find(tx, sha, entity, area):
        return next((b for b in tx.s.batches.values() if b.entity == entity and b.source_sha256 == sha
                     and b.validation_result.get('late_binding') and b.validation_result['table_selection'] == area), None)

    original_insert = FakeTx.insert_batch

    def insert(tx, entry, content):
        if entry.validation_result.get('late_binding'):
            assert find(tx, entry.source_sha256, entry.entity, entry.validation_result['table_selection']) is None
            tx.s.batches[entry.batch_id] = entry
        else:
            original_insert(tx, entry, content)

    monkeypatch.setattr(FakeTx, 'find_late_draft', find, raising=False)
    monkeypatch.setattr(FakeTx, 'insert_batch', insert)
    monkeypatch.setattr(FakeTx, 'late_binding_writes_available', lambda _: True, raising=False)
    return repo, {'entity':'bom', 'reviewed_by':'REVIEWER-01', 'targets':payload}


def test_bulk_saved_workbook_preflight_and_confirm_keeps_original_and_blocks_approval(source_batches):
    repo, body = source_batches
    svc = BatchService(repo)
    app.dependency_overrides[get_service] = lambda: svc
    try:
        with TestClient(app) as client:
            base = '/batches/late-binding'
            before = client.post(base+'/preview', json=body)
            assert before.status_code == 200
            first = before.json()
            assert len(repo.state.batches) == 2
            assert all(row['source_status']=='SOURCE_STORED' and row['formal_status']=='NEEDS_BUSINESS_EVIDENCE'
                       for row in first['targets'])
            stale = client.post(base+'/apply', json={**body, 'preview_digest':'0'*64})
            assert stale.status_code == 409 and len(repo.state.batches) == 2
            response = client.post(base+'/apply', json={**body, 'preview_digest':first['preview_digest']})
            assert response.status_code == 200
            saved = response.json()['targets']
            assert len({row['draft_id'] for row in saved}) == 2 and len(repo.state.batches) == 4
            assert len(repo.state.files) == 2
            assert all(rec.status == 'APPROVED' for rec in repo.state.batches.values() if rec.entity=='workbook_reference')
            for item in saved:
                draft = client.get('/batches/'+item['draft_id']).json()
                assert draft['validation']['file']['meta']['formal_resolution']['source_batch_id'] == item['source_batch_id']
                assert client.post('/batches/'+item['draft_id']+'/approve',json={
                    'approved_by':'REVIEWER-01', 'expected_result_digest':draft['result_digest'],
                    'expected_source_sha256':draft['file']['sha256']}).status_code == 409
            retry = client.post(base+'/preview', json=body).json()
            reapplied = client.post(base+'/apply',json={**body, 'preview_digest':retry['preview_digest']}).json()
            assert [x['draft_version'] for x in reapplied['targets']] == [1,1]
    finally:
        app.dependency_overrides.pop(get_service, None)


def test_late_binding_rejects_an_unconfirmed_source_and_locks_geometry(source_batches):
    repo, body = source_batches
    svc = BatchService(repo)
    target = body['targets'][0]
    altered = {**target, 'selection':{**target['selection'], 'header_row':target['selection']['header_row']-1}}
    with pytest.raises(ApiError) as error:
        late_binding(svc, BindingRequest.model_validate({**body, 'targets':[altered]}))
    assert error.value.code == 'BATCH_SOURCE_MISMATCH'
    source_id = UUID(target['source_batch_id'])
    repo.state.batches[source_id] = replace(repo.state.batches[source_id], status='READY_FOR_APPROVAL')
    with pytest.raises(ApiError) as error:
        late_binding(svc, BindingRequest.model_validate({**body, 'targets':[target]}))
    assert error.value.code == 'APPROVAL_BLOCKED_HOLD'


def test_scope_mismatch_is_visible_and_refuses_confirmation(source_batches):
    repo, body = source_batches
    target = body['targets'][0]
    evidence = BomEvidence(kind='bom', product_id='UNRELATED', bom_id='DISALLOWED',
                           bom_version='1', release_status='APPROVED', is_active=True,
                           valid_from='2027-01-01', base_qty='1', base_unit='EA')
    body = {**body, 'targets':[target], 'organization_scope':'REVIEW', 'evidence_ref':'NEGATIVE-TEST',
            'evidence':evidence.model_dump(mode='json')}
    svc = BatchService(repo)
    plan = late_binding(svc, BindingRequest.model_validate(body))
    assert 'EVIDENCE_SCOPE_MISMATCH' in plan.targets[0].blockers
    with pytest.raises(ApiError) as error:
        late_binding(svc, BindingApply.model_validate({**body, 'preview_digest':plan.preview_digest}))
    assert error.value.code == 'REQUEST_INVALID' and len(repo.state.batches) == 2


def test_read_only_preview_on_previous_schema_cannot_create_a_draft(source_batches, monkeypatch):
    repo, body = source_batches
    monkeypatch.setattr(FakeTx, 'late_binding_writes_available', lambda _: False)
    svc = BatchService(repo)
    preview = late_binding(svc, BindingRequest.model_validate(body))
    with pytest.raises(ApiError, match='0012'):
        late_binding(svc, BindingApply.model_validate({**body, 'preview_digest': preview.preview_digest}))
    assert len(repo.state.batches) == 2


def test_optional_calculated_hours_do_not_replace_reported_hours():
    from build_workbook_db_gold import load_fixture

    gold = load_fixture(INBOX.parents[3] / 'contracts/examples/workbook_db_gold_f874ddeb.json.gz')
    proposed = sum(len(calculated_values(candidate['reference_kind'], row['values']))
                   for candidate in gold['candidates'] if candidate.get('reference_kind') for row in candidate['rows'])
    assert proposed == 556

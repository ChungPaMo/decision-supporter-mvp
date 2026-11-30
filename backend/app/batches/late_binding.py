"""Stage formal validation from immutable workbook sources and explicit user evidence."""
import datetime as dt
from collections import Counter
from hashlib import sha256
import json
from uuid import uuid4

from app.batches.late_binding_contract import BindingItem, BindingPreview, BomEvidence, LateBinding, StockEvidence
from app.batches.repository import BatchRecord, ValidationUpdate
from app.batches.service import FINAL, BatchService, _check_actor
from app.errors import ApiError, ErrorCode
from app.ingest.pipeline import result_digest, snapshot
from contracts.interfaces.dataset import LEGACY_DATASET


REFERENCE_KIND = {'bom': 'BOM_COMPONENT', 'inventory': 'STOCK_BALANCE'}


def stale(message):
    return ApiError(409, ErrorCode.RESULT_CHANGED, message)


def assert_source(source, expected_sha, selection, entity):
    if source.entity != 'workbook_reference' or source.status != 'APPROVED':
        raise ApiError(409, ErrorCode.APPROVAL_BLOCKED_HOLD, '먼저 해당 표의 원천 업무 자료를 저장하세요.')
    if source.source_sha256 != expected_sha or BatchService._stored_selection(source) != selection:
        raise ApiError(409, ErrorCode.BATCH_SOURCE_MISMATCH, '저장된 원본 SHA 또는 표 범위가 일치하지 않습니다.')
    kind = source.validation_result.get('file', {}).get('meta', {}).get('reference_kind')
    if kind != REFERENCE_KIND[entity]:
        raise ApiError(422, ErrorCode.REQUEST_INVALID, '요청한 정식 유형과 원천 표의 업무 역할이 다릅니다.')


def saved_source(service, tx, binding, draft):
    source = tx.get_batch(binding.source_batch_id)
    if source is None:
        raise stale('연결된 원천 배치를 찾을 수 없습니다.')
    assert_source(source, draft.source_sha256, service._stored_selection(draft), draft.entity)
    if source.dataset_id != draft.dataset_id or source.result_digest != binding.source_result_digest:
        raise stale('원천 배치 또는 검증 지문을 다시 확인하세요.')
    return source


def verified_file(tx, source):
    raw = tx.get_file(source.batch_id)
    if sha256(raw).hexdigest() != source.source_sha256:
        raise stale('저장된 원본 바이트의 지문이 다릅니다.')
    return raw


def validation_change(preview, overrides, digest, binding):
    saved = snapshot(preview)
    if binding:
        saved['late_binding'] = binding.model_dump(mode='json')
        saved['file']['meta']['formal_resolution'] = {
            **saved['late_binding'], 'evidence_origin': evidence_origin(binding),
            'source_origin': 'EXCEL_CELL', 'output_requires_explicit_approval': True,
        }
    return ValidationUpdate(status=preview.status, default_unit=None, column_overrides=overrides, sheet_filter=None,
                            blocking_error_count=preview.blocking_error_count, warning_count=preview.warning_count,
                            result_digest=digest, validation_result=saved)


def digest_plan(request, entries):
    payload = [request.model_dump(mode='json', exclude={'preview_digest', 'policy_confirmed'}),
               [[item.model_dump(mode='json'), digest] for item, digest in entries]]
    return sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def evidence_origin(binding):
    if binding.new_bom_policy:
        return 'TARGET_SYSTEM_POLICY'
    return 'USER_ATTESTED' if binding.evidence else None


def check_new_bom_scope(tx, policy, *, lock=False):
    scopes = tx.new_bom_scopes(lock=lock)
    if scopes and scopes != {(policy.organization, policy.site)}:
        raise ApiError(409, ErrorCode.DATASET_MISMATCH, '이 데이터셋의 신규 BOM 대상 조직·사업장과 다릅니다.')


def validate_binding_source(tx, target, entity, *, lock=False):
    source = tx.get_batch(target.source_batch_id, lock=lock)
    if source is None:
        raise ApiError(404, ErrorCode.BATCH_NOT_FOUND, '이 작업에서 원천 배치를 찾을 수 없습니다.')
    if source.version != target.expected_version:
        raise stale('원천 배치 버전이 바뀌었습니다.')
    assert_source(source, target.expected_source_sha256, target.selection, entity)
    if not source.result_digest:
        raise stale('원천 배치의 검증 지문이 없습니다.')
    return source


def late_binding(service: BatchService, request):
    """Use one transaction for the confirmed plan. Every target requires exact source identity."""
    actor = _check_actor(request.reviewed_by, '업무 근거 확인자')
    apply_digest = getattr(request, 'preview_digest', None)
    policy = request.new_bom_policy
    if policy and getattr(service.repo, 'dataset_id', LEGACY_DATASET) == LEGACY_DATASET:
        raise ApiError(422, ErrorCode.DATASET_INVALID, '별도 작업 데이터셋에서 신규 BOM 등록 정책을 적용하세요.')
    pending, entries, stock_keys = [], [], set()
    with service._tx() as tx:
        if apply_digest is not None and not tx.late_binding_writes_available():
            raise ApiError(409, ErrorCode.REQUEST_INVALID, '정식 초안 저장에는 이 작업의 0012 범위 인덱스가 필요합니다.')
        if policy:
            check_new_bom_scope(tx, policy, lock=apply_digest is not None)
        # Consistent lock ordering serializes retries sharing a source.
        for target in sorted(request.targets, key=lambda item: item.source_batch_id):
            source = validate_binding_source(tx, target, request.entity, lock=apply_digest is not None)
            area = target.selection.model_dump(mode='json')
            draft = tx.find_late_draft(source.source_sha256, request.entity, area)
            evidence = request.evidence
            if target.bom_scope:
                evidence = evidence.model_copy(update=target.bom_scope.model_dump())
            binding = LateBinding(source_batch_id=source.batch_id, source_result_digest=source.result_digest,
                                  reviewed_by=actor, organization_scope=request.organization_scope,
                                  evidence_ref=request.evidence_ref, evidence=evidence, new_bom_policy=policy)
            if draft and policy:
                prior = service._binding(draft)
                if prior.evidence or (prior.new_bom_policy is not None and prior.new_bom_policy != policy
                                      and draft.status == 'APPROVED'):
                    item = BindingItem(source_batch_id=source.batch_id, source_name=source.source_name,
                                       source_status='SOURCE_STORED', selection=target.selection,
                                       formal_status='NEEDS_BUSINESS_EVIDENCE', blockers=['NEW_BOM_EXISTING_RESOLUTION'],
                                       draft_id=draft.batch_id, draft_version=draft.version)
                    entries.append((item, draft.result_digest))
                    continue
            if draft and draft.status == 'APPROVED':
                prior = service._binding(draft)
                if (request.evidence and binding != prior) or (policy and prior.new_bom_policy is None):
                    raise ApiError(409, ErrorCode.BATCH_FINALIZED, '정식 승인된 배치의 근거를 변경할 수 없습니다.')
                rows = [r for sheet in draft.validation_result.get('sheets', ()) for r in sheet.get('records', ())]
                inactive = request.entity == 'bom' and not any(r.get('is_active') for r in rows)
                origins = draft.validation_result['file']['meta'].get('new_bom_import', {})
                item = BindingItem(source_batch_id=source.batch_id, source_name=source.source_name,
                                   source_status='SOURCE_STORED', selection=target.selection,
                                   formal_status='APPROVED_INACTIVE' if inactive else 'PLANNING_APPROVED', blockers=[],
                                   draft_id=draft.batch_id, draft_version=draft.version,
                                   projected_records=draft.approved_record_count or 0,
                                   product_id=origins.get('product_id'), planned_bom_id=origins.get('generated_bom_id'),
                                   planned_revision=origins.get('generated_revision'))
                entries.append((item, draft.result_digest))
                continue
            if draft and apply_digest is not None:
                draft = service._locked(tx, draft.batch_id)
                if draft.status in FINAL:
                    raise stale('정식 초안 상태가 바뀌었습니다. 다시 미리보기하세요.')
            if draft and target.expected_draft_version is not None and draft.version != target.expected_draft_version:
                raise stale('정식 초안의 최신 버전을 확인하고 미리보기부터 다시 실행하세요.')
            if draft is None and target.expected_draft_version is not None:
                raise stale('확인한 정식 초안이 현재 작업에 없습니다.')
            if draft:
                prior = service._binding(draft)
                if request.evidence is not None and prior.new_bom_policy is not None:
                    raise ApiError(409, ErrorCode.REQUEST_INVALID, '신규 등록 초안은 외부 승인 복원 초안과 분리됩니다.')
                if request.evidence is None and policy is None:
                    binding = prior
                    saved_source(service, tx, binding, draft)
            overrides = ({'allocated_qty': binding.evidence.allocation_column}
                         if isinstance(binding.evidence, StockEvidence) else {})
            service._check_overrides(overrides, request.entity)
            raw = verified_file(tx, source)
            preview = service._run(tx, source.source_name, raw, request.entity, None, overrides, None,
                                   target.selection, binding=binding)
            if isinstance(request.evidence, StockEvidence) and len(request.targets) > 1:
                # Shared evidence can cover independent item scopes, never overlapping snapshots.
                rows, _ = tx.list_workbook_references(source.batch_id, 10001, 0)
                items = {row['values_json'].get('item') for row in rows}
                if len(rows) > 10000 or not items or None in items or items & stock_keys:
                    raise ApiError(422, ErrorCode.REQUEST_INVALID, '공통 재고 기준은 품목 범위가 겹치지 않는 표에만 적용됩니다.')
                stock_keys.update(items)
            blockers = sorted({item.code for sheet in preview.sheets for item in [*sheet.holds, *sheet.issues]
                               if getattr(item, 'severity', 'ERROR') == 'ERROR'})
            count = sum(sheet.valid_records for sheet in preview.sheets)
            is_ready = preview.status == 'READY_FOR_APPROVAL'
            origins = preview.file.meta.get('new_bom_import', {}) if policy else {}
            item = BindingItem(source_batch_id=source.batch_id, source_name=source.source_name,
                               source_status='SOURCE_STORED', selection=target.selection,
                               formal_status='READY_FOR_APPROVAL' if is_ready else 'NEEDS_BUSINESS_EVIDENCE',
                               blockers=blockers, projected_records=count,
                               product_id=origins.get('product_id'), planned_bom_id=origins.get('generated_bom_id'),
                               planned_revision=origins.get('generated_revision'),
                               draft_id=draft.batch_id if draft else None, draft_version=draft.version if draft else None)
            digest = result_digest(preview, service._settings(None, overrides, None, binding))
            if not policy or is_ready:
                pending.append((source, draft, raw if not policy else b'', validation_change(preview, overrides, digest, binding), item))
            entries.append((item, digest))
        if policy and policy.activation == 'ACTIVE_IF_NO_OVERLAP':
            products = Counter(item.product_id for _, _, _, _, item in pending)
            for _, _, _, _, item in pending:
                if products[item.product_id] > 1:
                    item.formal_status = 'NEEDS_BUSINESS_EVIDENCE'
                    item.blockers.append('NEW_BOM_MULTIPLE_ACTIVE_CHOICES')
        plan = digest_plan(request, entries)
        if apply_digest is not None:
            if plan != apply_digest:
                raise stale('미리 본 대상이나 검증 결과가 바뀌었습니다. 다시 미리보기와 확인을 진행하세요.')
            if any({code for code in item.blockers if code.startswith('EVIDENCE_')} for item, _ in entries):
                raise ApiError(422, ErrorCode.REQUEST_INVALID, '원본과 업무 근거가 충돌하는 대상을 제외하고 확인하세요.')
            for source, draft, raw, change, item in pending:
                if policy and item.formal_status != 'READY_FOR_APPROVAL':
                    continue
                # Stable digest makes identical confirmed requests safe even after a fresh preview.
                if draft and draft.result_digest == change.result_digest:
                    record = draft
                elif draft:
                    record = tx.update_validation(draft.batch_id, change)
                else:
                    record = BatchRecord(
                        batch_id=uuid4(), entity=request.entity, dataset_id=source.dataset_id,
                        source_name=source.source_name, source_sha256=source.source_sha256, source_type=source.source_type,
                        source_note=source.source_note, created_by=actor, created_at=dt.datetime.now(dt.timezone.utc),
                        **vars(change),
                    )
                    tx.insert_batch(record, raw)
                item.draft_id, item.draft_version = record.batch_id, record.version
    return BindingPreview(preview_digest=plan, targets=[item for item, _ in entries],
                          evidence_origin='TARGET_SYSTEM_POLICY' if policy else 'USER_ATTESTED' if request.evidence else None)


def bulk_recheck(service, request):
    if len({target.batch_id for target in request.targets}) != len(request.targets):
        raise ApiError(422, ErrorCode.REQUEST_INVALID, '일괄 재검증 대상은 중복할 수 없습니다.')
    updated = []
    with service._tx() as tx:
        for target in sorted(request.targets, key=lambda item: item.batch_id):
            batch = service._locked(tx, target.batch_id)
            if batch.version != target.expected_version or batch.source_sha256 != target.expected_source_sha256:
                raise stale('미리 본 배치 버전과 원본을 다시 확인하세요.')
            if batch.status in FINAL or batch.entity not in {'product', 'material'}:
                raise ApiError(422, ErrorCode.REQUEST_INVALID, '미확정 품목 마스터 배치만 같은 설정으로 재검증할 수 있습니다.')
            raw = verified_file(tx, batch)
            selection = service._stored_selection(batch)
            preview = service._run(tx, batch.source_name, raw, batch.entity, batch.default_unit, batch.column_overrides,
                                   batch.sheet_filter, selection)
            digest = result_digest(preview, service._settings(batch.default_unit, batch.column_overrides, batch.sheet_filter))
            change = validation_change(preview, batch.column_overrides, digest, None)
            change.default_unit, change.sheet_filter = batch.default_unit, batch.sheet_filter
            updated.append(tx.update_validation(batch.batch_id, change))
    return updated

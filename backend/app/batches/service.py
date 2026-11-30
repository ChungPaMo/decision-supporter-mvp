"""배치 업로드·재검증·승인·반려 비즈니스 로직. DB 와 FastAPI 를 모르고, BatchRepository 인터페이스만 쓴다.

승인 데이터 흐름 (한 트랜잭션):
  1) 배치 행 잠금(SELECT … FOR UPDATE)  2) 상태·승인자·결과 해시 확인
  3) 저장된 원본 바이트를 다시 파싱·검증해 해시가 같은지 재확인 (화면에서 본 결과 == 지금 승인할 결과)
  4) (월별 수요·재고) 키 중복 확인  5) 배치를 APPROVED 로 변경  6) 업무 행 INSERT (entity 별 테이블)
  어느 단계든 예외가 나면 트랜잭션 전체가 롤백된다 (배치는 승인 전 상태 그대로).

기준 데이터 연결: 업로드·재검증·승인 때마다 승인된 제품·자재·BOM 을 읽어 검증에 넘긴다. 미등록 품목은 ERROR(셀 위치 포함)가 되고,
해당 마스터 승인 후 재검증하면 풀린다. 승인 시 재검증하므로 그 사이 기준 데이터가 바뀌었으면 해시가 달라져 RESULT_CHANGED 로 멈춘다.
"""

from __future__ import annotations

import datetime as dt
import re
import uuid
from contextlib import contextmanager
from decimal import Decimal
from enum import Enum

from pydantic import ValidationError

from app.batches import receipts
from app.batches.repository import (
    ApprovedBom, ApprovedDemand, ApprovedInventory, ApprovedMaterial, ApprovedProduct, BatchRecord, BatchRepository, BatchTx,
    BomHeaderInsert, BomLineInsert, DemandRow, DuplicateBatchError, InventoryInsert, MaterialInsert, ProductInsert, RepositoryError,
    RepositoryUnavailable, ValidationUpdate,
)
from app.contracts import BatchStatus, SourceType
from app.errors import ApiError, ErrorCode
from app.ingest import workbook_reference
from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.parsing import FileError
from app.ingest.reference_profiles import FIELDS as REFERENCE_FIELDS
from app.ingest.pipeline import (
    ENTITIES, BomLineRecordOut, InventoryRecordOut, MaterialRecordOut, PreviewOut, ProductRecordOut, RecordOut, result_digest, run_preview, snapshot,
)
from app.ingest.validation import MasterData
from contracts.interfaces.xlsx import XlsxTableSelection
from app.batches.late_binding_contract import LateBinding

ACTOR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{1,59}$")      # 역할 코드 (예: REVIEWER-01). 공백·한글(실명) 불가
MAX_LISTED = 50
FINAL = {BatchStatus.APPROVED.value, BatchStatus.REJECTED.value}
BATCH_ENTITIES = (*ENTITIES, receipts.ENTITY, workbook_reference.ENTITY)
RANGE_ENTITIES = {*ENTITY_FIELDS, workbook_reference.ENTITY}


class _Setting(Enum):
    OMITTED = 0


def _check_actor(actor: str | None, what: str) -> str:
    if not actor or not ACTOR_RE.match(actor.strip()):
        raise ApiError(422, ErrorCode.ACTOR_REQUIRED, f"{what} 식별 정보(역할 코드, 예: REVIEWER-01)가 필요합니다. 실명·공백은 사용할 수 없습니다.")
    return actor.strip()


def approval_blockers(b: BatchRecord) -> list[dict]:
    """지금 이 배치를 승인할 수 없는 이유 목록 (화면의 승인 버튼 비활성 사유). 비어 있으면 승인 요청 가능.
    이미 승인된 키(수요의 제품·월, 재고의 품목·기준일) 중복은 승인 요청 시점에만 확인한다."""
    if b.status == BatchStatus.APPROVED.value:
        return [{"code": ErrorCode.ALREADY_APPROVED, "message": "이미 승인된 배치입니다."}]
    if b.status == BatchStatus.REJECTED.value:
        return [{"code": ErrorCode.BATCH_REJECTED, "message": "반려된 배치입니다."}]
    if b.status == BatchStatus.MAPPING_HOLD.value:
        return [{"code": ErrorCode.APPROVAL_BLOCKED_HOLD, "message": "열 매핑이 보류 상태입니다. 열을 지정해 다시 검증하세요."}]
    if b.status == BatchStatus.HAS_ERRORS.value:
        return [{"code": ErrorCode.APPROVAL_BLOCKED_ERRORS, "message": f"검증 오류 {b.blocking_error_count}건이 있습니다. 원본을 고쳐 다시 업로드하거나, 제품·자재 등록이 원인이면 등록 후 다시 검증하세요."}]
    total = sum(s.get("valid_records", 0) for s in (b.validation_result or {}).get("sheets", []) if s.get("status") == "MAPPED")
    if total == 0:
        return [{"code": ErrorCode.EMPTY_BATCH, "message": "승인할 레코드가 없습니다."}]
    return []


class BatchService:
    def __init__(self, repo: BatchRepository) -> None:
        self.repo = repo

    # ------------------------------------------------------------ 트랜잭션 + 저장소 예외 변환
    @contextmanager
    def _tx(self):
        try:
            with self.repo.transaction() as tx:
                yield tx
        except RepositoryUnavailable as exc:
            raise ApiError(503, ErrorCode.DB_UNAVAILABLE, "데이터베이스에 연결할 수 없습니다.") from exc
        except DuplicateBatchError as exc:
            raise ApiError(409, ErrorCode.DUPLICATE_UPLOAD, "같은 파일이 이미 업로드되어 있습니다.") from exc
        except RepositoryError as exc:
            raise ApiError(500, ErrorCode.PERSISTENCE_ERROR, "저장 중 오류가 발생해 모든 변경을 취소했습니다 (상태 변경 없음).") from exc

    def _run(self, tx: BatchTx, filename, data, entity, default_unit, overrides, sheet, table_selection=None,
             *, binding=None, bom_creation=None) -> PreviewOut:
        if table_selection is not None and (entity not in RANGE_ENTITIES or sheet is not None):
            raise ApiError(422, ErrorCode.XLSX_RANGE_INVALID, '표 범위는 일반 매핑 유형에서 단독으로 지정하세요.')
        if entity == workbook_reference.ENTITY:
            try:
                return workbook_reference.preview_range(filename, data, table_selection, overrides)
            except FileError as exc:
                raise ApiError(exc.http_status, ErrorCode(exc.code), exc.message) from exc
        if entity == receipts.ENTITY:
            try:
                return receipts.preview(tx, getattr(self.repo, 'dataset_id', 'TISSUE-LEGACY'),
                                        filename, data, default_unit, overrides, sheet)
            except FileError as exc:
                raise ApiError(exc.http_status, ErrorCode(exc.code), exc.message) from exc
        if entity in ('capacity','routing'):
            from app.batches.capacity import preview
            try:
                return preview(tx, filename, data, entity, overrides, sheet)
            except FileError as exc:
                raise ApiError(exc.http_status, ErrorCode(exc.code), exc.message) from exc
            except ValueError:
                raise ApiError(422, ErrorCode.REQUEST_INVALID, 'Invalid capacity workbook settings.') from None
        master = self.approved_master(tx)
        if binding is not None and binding.new_bom_policy is not None:
            from app.ingest.bom_creation import BomCreation

            bom_creation = BomCreation(self.repo.dataset_id, binding.new_bom_policy)
        try:
            return run_preview(filename, data, entity, default_unit, overrides or None, sheet, master,
                               table_selection=table_selection,
                               business_evidence=bom_creation or (binding.evidence if binding else None))
        except FileError as exc:
            raise ApiError(exc.http_status, ErrorCode(exc.code), exc.message) from exc

    @staticmethod
    def approved_master(tx: BatchTx) -> MasterData:
        return MasterData({product.product_id: product for product in tx.list_known_products()},
                          {material.material_id: material for material in tx.list_known_materials()},
                          sorted(tx.list_known_boms(), key=lambda bom: bom.bom_id))

    @staticmethod
    def _settings(default_unit, overrides, sheet, binding=None) -> dict:
        settings = {"default_unit": default_unit, "column_overrides": overrides or {}, "sheet": sheet}
        if binding is not None:
            settings["late_binding"] = binding.model_dump(mode='json')
        return settings

    @staticmethod
    def _binding(batch: BatchRecord) -> LateBinding | None:
        stored = (batch.validation_result or {}).get('late_binding')
        try:
            return LateBinding.model_validate(stored) if stored is not None else None
        except ValidationError:
            raise ApiError(409, ErrorCode.RESULT_CHANGED, '저장된 원천 연결을 확인하세요.') from None

    @staticmethod
    def _stored_selection(batch: BatchRecord) -> XlsxTableSelection | None:
        data = (batch.validation_result or {}).get('table_selection')
        if data is None:
            return None
        try:
            return XlsxTableSelection.model_validate(data)
        except ValidationError:
            raise ApiError(409, ErrorCode.RESULT_CHANGED, '저장된 표 범위를 확인할 수 없습니다.') from None

    @staticmethod
    def _duplicate_error(existing: BatchRecord | None, requested: BatchRecord) -> ApiError:
        details = None
        if (existing is not None and existing.status != BatchStatus.REJECTED.value
                and (existing.dataset_id, existing.entity, existing.source_sha256)
                == (requested.dataset_id, requested.entity, requested.source_sha256)):
            details = {"batch_id": str(existing.batch_id), "status": existing.status,
                       "source_sha256": existing.source_sha256, "dataset_id": existing.dataset_id,
                       "entity": existing.entity}
        return ApiError(409, ErrorCode.DUPLICATE_UPLOAD, "같은 파일이 이미 업로드되어 있습니다.", details)

    @staticmethod
    def _check_overrides(overrides: dict | None, entity: str) -> None:
        if entity == receipts.ENTITY:
            fields = receipts.FIELDS
        elif entity == workbook_reference.ENTITY:
            fields = REFERENCE_FIELDS
        elif entity in ('capacity','routing'):
            from app.batches.capacity import MODELS
            fields = {k for m in MODELS.values() for k in m.model_fields}
        else:
            from app.ingest.mapping import check_core_overrides

            try:
                check_core_overrides(overrides, entity)
            except FileError as exc:
                raise ApiError(exc.http_status, ErrorCode.BAD_COLUMN_OVERRIDES, exc.message) from exc
            return
        bad = sorted(set(overrides or {}) - set(fields))
        if bad:
            raise ApiError(422, ErrorCode.BAD_COLUMN_OVERRIDES, f"알 수 없는 필드: {bad}. 허용: {sorted(fields)}")

    @staticmethod
    def _find_duplicate(tx, rec):
        if rec.entity == workbook_reference.ENTITY:
            return tx.find_live_reference(rec.source_sha256, rec.validation_result['table_selection'])
        return tx.find_live_by_sha(rec.source_sha256, rec.entity)

    def list_workbook_references(self, batch_id, limit, offset):
        with self._tx() as tx:
            return tx.list_workbook_references(batch_id, limit, offset)

    # ------------------------------------------------------------ 업로드
    def create_batch(self, filename: str, data: bytes, *, entity: str = "monthly_demand", default_unit: str | None = None,
                     column_overrides: dict | None = None, sheet: str | None = None, source_type: str = SourceType.CLIENT_UPLOAD.value,
                     source_note: str | None = None, created_by: str | None = None,
                     table_selection: XlsxTableSelection | None = None) -> BatchRecord:
        if entity not in BATCH_ENTITIES:
            raise ApiError(422, ErrorCode.UNSUPPORTED_ENTITY, f"지원하는 entity: {list(BATCH_ENTITIES)}")
        if source_type not in {s.value for s in SourceType}:
            raise ApiError(422, ErrorCode.REQUEST_INVALID, f"source_type 은 {[s.value for s in SourceType]} 중 하나여야 합니다.")
        if source_type != SourceType.CLIENT_UPLOAD.value and not (source_note or "").strip():
            raise ApiError(422, ErrorCode.SOURCE_NOTE_REQUIRED, "공개 수요 데이터·합성 데이터는 출처(원 출처·라이선스 또는 생성 방법) 설명이 필요합니다.")
        if created_by is not None:
            created_by = _check_actor(created_by, "업로더")
        self._check_overrides(column_overrides, entity)
        rec = None
        try:
            with self._tx() as tx:
                preview = self._run(tx, filename, data, entity, default_unit, column_overrides, sheet, table_selection)
                digest = result_digest(preview, self._settings(default_unit, column_overrides, sheet))
                rec = BatchRecord(
                    batch_id=uuid.uuid4(), dataset_id=getattr(self.repo, "dataset_id", "TISSUE-LEGACY"),
                    entity=entity, status=preview.status, source_type=source_type, source_name=preview.file.name,
                    source_note=(source_note or None), source_sha256=preview.file.sha256, created_by=created_by,
                    created_at=dt.datetime.now(dt.timezone.utc), default_unit=default_unit,
                    column_overrides=column_overrides or {}, sheet_filter=sheet,
                    blocking_error_count=preview.blocking_error_count, warning_count=preview.warning_count,
                    result_digest=digest, validation_result=snapshot(preview))
                dup = self._find_duplicate(tx, rec)
                if dup is not None:
                    raise self._duplicate_error(dup, rec)
                tx.insert_batch(rec, data)
        except ApiError as exc:
            if exc.code != ErrorCode.DUPLICATE_UPLOAD or not isinstance(exc.__cause__, DuplicateBatchError) or rec is None:
                raise
            # The insert transaction has rolled back. The winning row may have been rejected since the collision.
            try:
                with self._tx() as tx:
                    dup = self._find_duplicate(tx, rec)
            except ApiError:
                raise exc from None
            raise self._duplicate_error(dup, rec) from exc
        return rec

    # ------------------------------------------------------------ 조회
    def list_capacity(self, routing, limit, offset):
        from app.batches.capacity import approved_rows
        with self._tx() as tx:
            sections = ('routing_steps',) if routing else ('resources','quantity_limits','hours_budgets')
            items = []
            for section in sections:
                for r in approved_rows(tx.c,section):
                    b = tx.get_batch(r['batch_id'])
                    items.append({'section':section, 'payload':r['payload'], 'batch_id':str(b.batch_id),
                                  'version':b.version, 'result_digest':b.result_digest, 'source_sha256':b.source_sha256,
                                  'approved_at':b.approved_at.isoformat()})
            return {'items':items[offset:offset+limit], 'total':len(items), 'limit':limit, 'offset':offset}

    def get_batch(self, batch_id: uuid.UUID) -> BatchRecord:
        with self._tx() as tx:
            b = tx.get_batch(batch_id)
        if b is None:
            raise ApiError(404, ErrorCode.BATCH_NOT_FOUND, "배치를 찾을 수 없습니다.")
        return b

    def list_batches(self, status: str | None, limit: int, offset: int):
        with self._tx() as tx:
            return tx.list_batches(status, limit, offset)

    def list_approved_demand(self, product_id: str | None, period_from: str | None, period_to: str | None,
                             limit: int, offset: int) -> tuple[list[ApprovedDemand], int]:
        with self._tx() as tx:
            return tx.list_approved_demand(product_id, period_from, period_to, limit, offset)

    def list_products(self, product_id: str | None, q: str | None, limit: int, offset: int) -> tuple[list[ApprovedProduct], int]:
        with self._tx() as tx:
            return tx.list_products(product_id, q, limit, offset)

    def list_materials(self, material_id: str | None, q: str | None, limit: int, offset: int) -> tuple[list[ApprovedMaterial], int]:
        with self._tx() as tx:
            return tx.list_materials(material_id, q, limit, offset)

    def list_boms(self, product_id: str | None, bom_id: str | None, active_only: bool, limit: int, offset: int) -> tuple[list[ApprovedBom], int]:
        with self._tx() as tx:
            return tx.list_boms(product_id, bom_id, active_only, limit, offset)

    def list_inventory(self, item_type: str | None, item_id: str | None, as_of_date: dt.date | None,
                       limit: int, offset: int) -> tuple[list[ApprovedInventory], int]:
        with self._tx() as tx:
            return tx.list_inventory(item_type, item_id, as_of_date, limit, offset)

    # ------------------------------------------------------------ 사용자 수정 → 재검증
    def revalidate(self, batch_id: uuid.UUID, *, expected_version: int, column_overrides: dict | None = None,
                   default_unit: str | None | _Setting = _Setting.OMITTED,
                   sheet: str | None | _Setting = _Setting.OMITTED) -> BatchRecord:
        """Revalidate the stored file. Omitted sheet and unit retain the settings on the locked row."""
        with self._tx() as tx:
            b = self._locked(tx, batch_id)
            self._check_overrides(column_overrides, b.entity)
            if b.status in FINAL:
                raise ApiError(409, ErrorCode.BATCH_FINALIZED, "이미 승인 또는 반려된 배치는 수정할 수 없습니다.", {"status": b.status})
            if b.version != expected_version:
                raise ApiError(409, ErrorCode.VERSION_CONFLICT, "다른 변경이 먼저 반영되었습니다. 다시 조회한 뒤 시도하세요.", {"current_version": b.version})
            if self._binding(b):
                raise ApiError(409, ErrorCode.REQUEST_INVALID, '원천 연결 초안은 업무 정보 미리보기에서 수정·재검증하세요.')
            if default_unit is _Setting.OMITTED:
                default_unit = b.default_unit
            if sheet is _Setting.OMITTED:
                sheet = b.sheet_filter
            evidence = tx.transformation_for_batch(batch_id)
            if evidence and (default_unit is not None or column_overrides or sheet is not None):
                raise ApiError(409, ErrorCode.TRANSFORM_BLOCKED, 'Transformed output columns are fixed; review a new transformation to change policy.')
            self._verify_transformation(tx, b, evidence)
            preview = self._run(tx, b.source_name, tx.get_file(batch_id), b.entity, default_unit, column_overrides, sheet,
                                self._stored_selection(b))
            digest = result_digest(preview, self._settings(default_unit, column_overrides, sheet))
            return tx.update_validation(batch_id, ValidationUpdate(
                status=preview.status, default_unit=default_unit, column_overrides=column_overrides or {}, sheet_filter=sheet,
                blocking_error_count=preview.blocking_error_count, warning_count=preview.warning_count,
                result_digest=digest, validation_result=snapshot(preview)))

    # ------------------------------------------------------------ 승인
    def approve(self, batch_id: uuid.UUID, *, approved_by: str | None, expected_result_digest: str,
                expected_source_sha256: str | None = None) -> BatchRecord:
        actor = _check_actor(approved_by, "승인자")
        with self._tx() as tx:
            b = self._locked(tx, batch_id)
            if expected_source_sha256 is not None and b.source_sha256 != expected_source_sha256:
                raise ApiError(409, ErrorCode.BATCH_SOURCE_MISMATCH, "선택한 파일과 이 배치의 원본이 다릅니다. 파일과 배치를 다시 확인하세요.")
            if b.status == BatchStatus.APPROVED.value:
                raise ApiError(409, ErrorCode.ALREADY_APPROVED, "이미 승인된 배치입니다. 다시 반영하지 않습니다.",
                               {"approved_by": b.approved_by, "approved_at": b.approved_at.isoformat() if b.approved_at else None})
            blockers = approval_blockers(b)
            if blockers:
                code = blockers[0]["code"]
                raise ApiError(409, code, blockers[0]["message"], {"status": b.status})
            if b.result_digest != expected_result_digest:
                raise ApiError(409, ErrorCode.RESULT_CHANGED, "화면에서 본 검증 결과와 현재 결과가 다릅니다. 다시 조회한 뒤 확인하고 승인하세요.",
                               {"current_result_digest": b.result_digest})
            # 저장된 원본과 검증 당시의 범위로 결과를 다시 계산한다.
            self._verify_transformation(tx, b, tx.transformation_for_batch(batch_id))
            binding = self._binding(b)
            if binding:
                from app.batches.late_binding import saved_source, verified_file

                raw = verified_file(tx, saved_source(self, tx, binding, b))
            else:
                raw = tx.get_file(batch_id)
            settings = self._settings(b.default_unit, b.column_overrides, b.sheet_filter, binding)
            preview = self._run(tx, b.source_name, raw, b.entity, b.default_unit, b.column_overrides,
                                b.sheet_filter, self._stored_selection(b), binding=binding)
            if preview.status != BatchStatus.READY_FOR_APPROVAL.value or result_digest(preview, settings) != b.result_digest:
                raise ApiError(409, ErrorCode.RESULT_CHANGED,
                               "저장된 원본을 다시 검증한 결과가 기존 결과와 다릅니다 (검증 규칙이 바뀌었을 수 있음). 다시 검증한 뒤 승인하세요.",
                               {"recomputed_status": preview.status})
            records = [r for s in preview.sheets if s.status == "MAPPED" for r in s.records]
            if not records:
                raise ApiError(409, ErrorCode.EMPTY_BATCH, "승인할 레코드가 없습니다.")
            from app.batches.capacity import commit as commit_capacity
            commit = {"capacity": commit_capacity, "routing": commit_capacity, receipts.ENTITY: receipts.commit,
                      workbook_reference.ENTITY: workbook_reference.commit, "product": self._commit_products, "material": self._commit_materials, "bom": self._commit_bom,
                      "inventory": self._commit_inventory, "monthly_demand": self._commit_demand}[b.entity]
            written = commit(tx, batch_id, actor, records)
            if written != len(records):                   # 방어: 어긋나면 예외 → 전체 롤백
                raise RepositoryError(f"expected {len(records)} rows, wrote {written}")
            return tx.get_batch(batch_id)

    @staticmethod
    def _verify_transformation(tx, batch, evidence):
        if evidence is None:
            return
        from app.ingest.history import canonical_csv, verify_evidence
        from contracts.interfaces.ingestion import TransformReply
        record, files = evidence
        verify_evidence(record, files)
        if (str(record['batch_id']) != str(batch.batch_id) or record['dataset_id'] != batch.dataset_id
            or record['output_sha256'] != batch.source_sha256
            or canonical_csv(TransformReply.model_validate(record['manifest']['result'])) != tx.get_file(batch.batch_id)):
            raise ApiError(409, ErrorCode.RESULT_CHANGED, 'Transformation evidence and batch bytes disagree.')

    @staticmethod
    def _commit_products(tx: BatchTx, batch_id: uuid.UUID, actor: str, records: list[ProductRecordOut]) -> int:
        tx.mark_approved(batch_id, actor, len(records))
        return tx.insert_products(batch_id, [ProductInsert(r.product_id, r.product_name, r.base_unit, r.product_type, Decimal(r.safety_stock_qty))
                                             for r in records])

    @staticmethod
    def _commit_materials(tx: BatchTx, batch_id: uuid.UUID, actor: str, records: list[MaterialRecordOut]) -> int:
        tx.mark_approved(batch_id, actor, len(records))
        return tx.insert_materials(batch_id, [MaterialInsert(r.material_id, r.material_name, r.base_unit, Decimal(r.safety_stock_qty)) for r in records])

    @staticmethod
    def _commit_bom(tx: BatchTx, batch_id: uuid.UUID, actor: str, records: list[BomLineRecordOut]) -> int:
        """approved_record_count 는 구성품 줄 수. 헤더는 BOM 당 1건."""
        headers = {r.bom_id: BomHeaderInsert(r.bom_id, r.product_id, r.bom_version, r.status, r.is_active, dt.date.fromisoformat(r.valid_from),
                                             dt.date.fromisoformat(r.valid_to) if r.valid_to else None, Decimal(r.base_qty)) for r in records}
        lines = [BomLineInsert(r.bom_id, r.line_no, r.component_type, r.component_id, Decimal(r.qty_per), r.unit, Decimal(r.scrap_rate)) for r in records]
        tx.mark_approved(batch_id, actor, len(records))
        return tx.insert_bom(batch_id, list(headers.values()), lines)

    @staticmethod
    def _commit_inventory(tx: BatchTx, batch_id: uuid.UUID, actor: str, records: list[InventoryRecordOut]) -> int:
        rows = [InventoryInsert(r.item_type, r.item_id, dt.date.fromisoformat(r.as_of_date), Decimal(r.on_hand_qty), Decimal(r.allocated_qty), r.unit)
                for r in records]
        clash = tx.existing_inventory_keys(sorted({(r.item_type, r.item_id, r.as_of_date) for r in rows}))
        if clash:
            raise ApiError(409, ErrorCode.KEYS_ALREADY_APPROVED, f"이미 승인된 (품목, 기준일)이 {len(clash)}건 있습니다. 덮어쓰기는 지원하지 않습니다.",
                           {"keys": [{"item_type": t, "item_id": i, "as_of_date": d.isoformat()} for t, i, d in clash[:MAX_LISTED]], "total": len(clash)})
        tx.mark_approved(batch_id, actor, len(rows))
        return tx.insert_inventory(batch_id, rows)

    @staticmethod
    def _commit_demand(tx: BatchTx, batch_id: uuid.UUID, actor: str, records: list[RecordOut]) -> int:
        clash = tx.existing_demand_keys(sorted({(r.product_id, r.period) for r in records}))
        if clash:
            raise ApiError(409, ErrorCode.KEYS_ALREADY_APPROVED, f"이미 승인된 (제품, 월)이 {len(clash)}건 있습니다. 덮어쓰기는 지원하지 않습니다.",
                           {"keys": [{"product_id": p, "period": m} for p, m in clash[:MAX_LISTED]], "total": len(clash)})
        tx.mark_approved(batch_id, actor, len(records))
        return tx.insert_monthly_demand(batch_id, [DemandRow(r.product_id, r.period, Decimal(r.demand_qty), r.unit) for r in records])

    # ------------------------------------------------------------ 반려
    def reject(self, batch_id: uuid.UUID, *, rejected_by: str | None, reason: str | None) -> BatchRecord:
        actor = _check_actor(rejected_by, "반려자")
        if not reason or not reason.strip():
            raise ApiError(422, ErrorCode.REJECT_REASON_REQUIRED, "반려 사유를 입력하세요.")
        with self._tx() as tx:
            b = self._locked(tx, batch_id)
            if b.status == BatchStatus.APPROVED.value:
                raise ApiError(409, ErrorCode.ALREADY_APPROVED, "승인된 배치는 반려할 수 없습니다.", {"status": b.status})
            if b.status == BatchStatus.REJECTED.value:
                raise ApiError(409, ErrorCode.BATCH_REJECTED, "이미 반려된 배치입니다.", {"status": b.status})
            return tx.mark_rejected(batch_id, actor, reason.strip()[:500])

    @staticmethod
    def _locked(tx: BatchTx, batch_id: uuid.UUID) -> BatchRecord:
        b = tx.get_batch(batch_id, lock=True)
        if b is None:
            raise ApiError(404, ErrorCode.BATCH_NOT_FOUND, "배치를 찾을 수 없습니다.")
        return b

"""Explicit staging command. No approval or generated credentials."""
from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import Field, ValidationError
from app.api.datasets import dataset_context
from app.api.ingest_assistance import parse_json_object, parse_transform_selections
from app.batches.late_binding import verified_file
from app.batches.late_binding_contract import BindingModel, BindingTarget, Digest, Short
from app.batches.service import BatchService
from app.config import get_settings
from app.datasets import get_dataset_engine
from app.errors import ApiError, ErrorCode, ERROR_RESPONSES
from app.ingest.history import TransformationService
from app.ingest.history_repository import SqlTransformationRepository
from app.ingest.parsing import FileError, MAX_BYTES
from app.ingest.profiling import ScopedMaster
from app.ingest.transformation import MAX_FILES, MAX_TOTAL_BYTES, transform
from contracts.interfaces.ingestion import SalesTransformPolicy, TransformReply
from contracts.interfaces.ingestion_history import TransformationDetail, TransformationPage

router = APIRouter(prefix='/ingest/transformations', tags=['ingest-history'], responses=ERROR_RESPONSES)


def get_history_service(dataset_id: str = Depends(dataset_context)):
    if get_settings().persistence != 'postgres':
        raise ApiError(501, ErrorCode.PERSISTENCE_DISABLED, 'Transformation persistence is disabled.')
    return TransformationService(SqlTransformationRepository(get_dataset_engine(dataset_id)))


Service = Annotated[TransformationService, Depends(get_history_service)]


class StoredSalesRequest(BindingModel):
    targets: list[BindingTarget] = Field(min_length=1, max_length=MAX_FILES)
    policy: SalesTransformPolicy
    use_approved_master: bool = True


class StoredSalesApply(StoredSalesRequest):
    expected_result_digest: Digest
    source_note: str = Field(min_length=1, max_length=1000)
    created_by: Short


def stored_sales(svc, body):
    if body.policy.dataset_id != svc.repo.dataset_id:
        raise ApiError(409, ErrorCode.DATASET_MISMATCH, '판매 정책과 현재 작업이 다릅니다.')
    files, selections = [], {}
    seen = set()
    with svc._tx() as tx:
        for i, target in enumerate(body.targets):
            batch = tx.get_batch(target.source_batch_id)
            if batch is None:
                raise ApiError(404, ErrorCode.BATCH_NOT_FOUND, '현재 작업에서 저장한 수주 원천을 찾을 수 없습니다.')
            if (batch.entity != 'workbook_reference' or batch.status != 'APPROVED' or batch.source_type != 'SYNTHETIC'
                    or (batch.validation_result or {}).get('file', {}).get('meta', {}).get('reference_kind') != 'SALES_ORDER'):
                raise ApiError(422, ErrorCode.REQUEST_INVALID, '저장된 합성 수주 원천만 선택할 수 있습니다.')
            if (batch.version != target.expected_version or batch.source_sha256 != target.expected_source_sha256
                    or BatchService._stored_selection(batch) != target.selection):
                raise ApiError(409, ErrorCode.BATCH_SOURCE_MISMATCH, '저장된 판매 원천의 버전·SHA·범위를 확인하세요.')
            if batch.source_sha256 in seen:
                raise ApiError(422, ErrorCode.TRANSFORM_DUPLICATE_SOURCE, '같은 원본을 두 번 변환할 수 없습니다.')
            seen.add(batch.source_sha256)
            files.append((batch.source_name, verified_file(tx, batch)))
            selections[i] = target.selection
        master = ScopedMaster(svc.repo.dataset_id, BatchService.approved_master(tx)) if body.use_approved_master else None
        return files, selections, master


@router.post('/stored-sales/preview', response_model=TransformReply,
             summary='Preview an explicit sales policy on immutable stored source ranges')
def preview_stored_sales(svc: Service, body: StoredSalesRequest):
    files, selections, master = stored_sales(svc, body)
    try:
        return transform(files, body.policy, master, selections=selections)
    except FileError as exc:
        raise ApiError(exc.http_status, ErrorCode(exc.code), exc.message) from None


@router.post('/stored-sales', response_model=TransformationDetail, status_code=201,
             responses={200: {'model': TransformationDetail, 'description': 'Reuse the existing transformation'}},
             summary='Stage the confirmed transformation without approving demand')
def save_stored_sales(svc: Service, body: StoredSalesApply, response: Response):
    files, selections, _ = stored_sales(svc, body)
    detail, reused = svc.create(files, body.policy, body.expected_result_digest, body.source_note,
                                body.created_by, body.use_approved_master, selections=selections)
    if reused:
        response.status_code = 200
    return detail


@router.post('', response_model=TransformationDetail, status_code=201,
             responses={200: {'model': TransformationDetail, 'description': 'Reuse the stored transformation for the same input'}},
             summary='Explicitly preserve source evidence and create an unapproved monthly-demand batch atomically')
async def create_transformation(request: Request, svc: Service, response: Response, files: list[UploadFile] = File(...),
        policy: str = Form(...), expected_result_digest: str = Form(..., pattern=r'^[a-f0-9]{64}$'),
        source_note: str = Form(..., min_length=1, max_length=1000), created_by: str = Form(...),
        use_approved_master: bool = Form(False),
        table_selection: str | None = Form(None, description='JSON XlsxTableSelection when exactly one file is uploaded'),
        table_selections: str | None = Form(None, description='JSON object from zero-based upload index to XlsxTableSelection')):
    try:
        recipe = SalesTransformPolicy.model_validate(parse_json_object(policy, 'TRANSFORM_POLICY_INVALID'))
    except ValidationError:
        raise HTTPException(422, {'code': 'TRANSFORM_POLICY_INVALID', 'message': 'Unsupported synthetic transformation policy.'}) from None
    if not 1 <= len(files) <= MAX_FILES:
        raise ApiError(413, ErrorCode.ANALYSIS_LIMIT, 'At most 8 source files.')
    selections = await parse_transform_selections(request, len(files), table_selection, table_selections)
    sources, total = [], 0
    for file in files:
        filename = file.filename or ''
        # Preserve exact display filenames and extensions so stored sources can be replayed.
        if len(filename) > 200 or not filename or any(ord(char) < 32 for char in filename) or '/' in filename or '\\' in filename:
            raise ApiError(422, ErrorCode.REQUEST_INVALID, 'Bounded plain source filenames are required.')
        content = await file.read(MAX_BYTES + 1)
        total += len(content)
        if len(content) > MAX_BYTES or total > MAX_TOTAL_BYTES:
            raise ApiError(413, ErrorCode.FILE_TOO_LARGE, '10 MiB per source / 50 MiB combined maximum.')
        sources.append((filename, content))
    result, reused = svc.create(sources, recipe, expected_result_digest, source_note, created_by,
                                use_approved_master, selections=selections)
    if reused:
        response.status_code = 200
    return result


@router.get('', response_model=TransformationPage, summary='Transformation metadata in the selected dataset only')
def list_transformations(svc: Service, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    return svc.list(limit, offset)


@router.get('/{transformation_id}', response_model=TransformationDetail,
            summary='Verified transformation evidence and paged results; raw source bytes are never returned')
def get_transformation(transformation_id: UUID, svc: Service, offset: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=500)):
    return svc.get(transformation_id, offset, limit)

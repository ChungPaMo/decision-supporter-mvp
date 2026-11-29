"""여러 엑셀에서 판매 자료와 제품 목록만 골라 표준 원장 CSV로 다시 써서 돌려준다.

파일을 저장하지 않고 DB 를 쓰지 않는다. 월별로 더하지 않으며 등록·승인과 무관하다. 돌려준 원장 CSV 는 기존 판매 변환
(/ingest/transform-preview, /ingest/transformations)에, 제품 목록 CSV 는 기존 제품 등록(/batches)에 사람이 넣는다.
고르기·열 맞추기·사본 빼기는 modules/file_classifier(이훤)의 collect 모듈이다.
"""
from fastapi import APIRouter, File, UploadFile
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.errors import ERROR_RESPONSES, ApiError, ErrorCode

router = APIRouter(tags=['module-integration'], responses=ERROR_RESPONSES)
MAX_FILES = 300
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 60 * 1024 * 1024


class CollectedColumn(BaseModel):
    header: str
    col: str


class CollectedFile(BaseModel):
    file: str
    kind: str
    reason: str
    sheet: str | None
    header_row: int | None
    rows: int
    columns: dict[str, CollectedColumn]
    duplicate_of: str | None
    line_made: bool


class CollectedLedger(BaseModel):
    filename: str
    years: list[str]
    rows: int
    bytes: int
    content: str


class CollectedProducts(BaseModel):
    filename: str
    rows: int
    content: str


class CollectSummary(BaseModel):
    files: int
    sales_files: int
    duplicate_files: int
    hold_files: int
    product_files: int
    other_files: int
    unreadable_files: int
    sales_rows: int
    rows_by_status: dict[str, int]
    qty_by_status: dict[str, int]
    period_from: str | None
    period_to: str | None
    missing_months: list[str]
    line_made_files: int
    products: int
    product_conflicts: list[str]
    sold_but_not_listed: list[str]


class SalesCollectReply(BaseModel):
    module_version: str
    summary: CollectSummary
    files: list[CollectedFile]
    ledgers: list[CollectedLedger]
    products: CollectedProducts | None


@router.post('/classifications/sales-ledger', response_model=SalesCollectReply,
             summary='여러 엑셀에서 판매 자료·제품 목록을 골라 표준 원장 CSV로 다시 쓰기 (저장 없음, 합산 없음, 제안 전용)')
async def collect_sales_ledger(files: list[UploadFile] = File(...)):
    try:
        from file_classifier import collect
    except ImportError:
        raise ApiError(501, ErrorCode.MODULE_NOT_IMPLEMENTED, '판매 자료 모으기 모듈을 불러올 수 없습니다.') from None
    if len(files) > MAX_FILES:
        raise ApiError(422, ErrorCode.REQUEST_INVALID, f'한 번에 {MAX_FILES}개까지 보낼 수 있습니다.')
    data, total = [], 0
    for upload in files:
        name = (upload.filename or '이름 없는 파일').replace('\\', '/').split('/')[-1][:200]
        content = await upload.read(MAX_FILE_BYTES + 1)
        total += len(content)
        if total > MAX_TOTAL_BYTES:
            raise ApiError(413, ErrorCode.FILE_TOO_LARGE, '파일을 모두 합쳐 60MB까지 보낼 수 있습니다.')
        # 10MB를 넘는 파일은 읽지 않고 '읽지 못함'으로 돌려준다. 나머지 파일은 계속 처리한다.
        data.append((name if len(content) <= MAX_FILE_BYTES else name + '.too-large', content if len(content) <= MAX_FILE_BYTES else b''))
    return await run_in_threadpool(collect.collect, data)

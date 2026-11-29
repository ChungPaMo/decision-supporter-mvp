from fastapi import APIRouter, File, Form, Request, UploadFile, Depends, Query
from app.api.datasets import dataset_context
from pydantic import ValidationError
from fastapi.responses import JSONResponse

from app.errors import ERROR_RESPONSES
from app.integrations import modules
from app.integrations.input_readiness import InputReadiness, inspect_inputs
from app.integrations import planning as plan_adapter
from app.errors import ApiError, ErrorCode, ErrorResponse
from contracts.interfaces.modules import ClassificationInput, ClassificationOutput, PlanCommand, PlanningReply
from contracts.interfaces.planning import LegacyPlanPreviewCommand, PlanningInputDiagnostics
from app.ingest.parsing import MAX_BYTES, FileError, parse_file
from app.ingest.xlsx_layout import parse_selected_xlsx

router = APIRouter(tags=['module-integration'], responses=ERROR_RESPONSES)


@router.get('/integrations/modules', summary='실제 연결 상태와 미구현 모듈 확인')
def capabilities():
    import file_classifier
    from engine import planning
    return {'contract_version': 'module-capabilities-0.1', 'forecast': 'IMPLEMENTED',
            'file_classifier': 'IMPLEMENTED' if getattr(file_classifier, 'AVAILABLE', False) else 'NOT_IMPLEMENTED',
            'planning': 'IMPLEMENTED' if planning.AVAILABLE else 'NOT_IMPLEMENTED', 'planning_api': 'READ_ONLY_PREVIEW',
            'capacity_registration': 'IMPLEMENTED',
            'plan_persistence': 'ENGINE_GATED', 'formal_plan_approval': 'DISABLED_AUTH_POLICY'}


@router.post('/classifications', response_model=ClassificationOutput,
             summary='규칙 기반 유형 추천·HOLD (허용한 메타·최대 20개 샘플 행)')
def classify(body: ClassificationInput):
    return modules.classify(body)


@router.post('/classifications/file', response_model=ClassificationOutput,
             summary='원본 파일을 분류 DTO로 변환 (샘플 행은 명시적으로 허용한 만큼만, 저장 없음)')
async def classify_file(request: Request, file: UploadFile = File(...), sample_row_limit: int = Form(0, ge=0, le=20),
                        table_selection: str | None = Form(None, description='JSON XlsxTableSelection for an explicit XLSX range')):
    from app.api.ingest_assistance import parse_table_selection

    selection = await parse_table_selection(request, table_selection)
    try:
        name, data = file.filename or '', await file.read(MAX_BYTES + 1)
        parsed = parse_selected_xlsx(name, data, selection) if selection else parse_file(name, data)
        descriptor = modules.descriptor(parsed, sample_row_limit)
    except FileError as exc:
        raise ApiError(exc.http_status, ErrorCode(exc.code), exc.message) from None
    except ValidationError:
        raise ApiError(422, ErrorCode.REQUEST_INVALID, '분류 입력 한도(20시트·100열·20행·셀 500자)를 확인하세요.') from None
    result = modules.classify(descriptor)
    if not result.registration_hint and name.lower().endswith('.xlsx'):
        from app.ingest.business_tables import workbook_route

        if selection:
            return modules.selected_table_classification(result, parsed)
        elif result.hold or result.recommended_entity in ('inventory', 'product', 'bom', 'monthly_demand'):
            try:
                detected = workbook_route(name, data)
            except FileError as exc:
                raise ApiError(exc.http_status, ErrorCode(exc.code), exc.message) from None
            if detected:
                return modules.table_classification(result, *detected)
    return result.model_copy(update={'table_selection': selection})


def plan_reply(body):
    factory = plan_adapter.get_source_provider if body.dataset_id=='TISSUE-LEGACY' else lambda:plan_adapter.get_source_provider(body.dataset_id)
    reply = plan_adapter.execute(body, provider_factory=factory)
    status = {'INPUT_INVALID': 422, 'UNSUPPORTED': 422, 'FAILED': 500}.get(reply.result.status, 200)
    return JSONResponse(status_code=status, content=reply.model_dump(mode='json'))


@router.get('/planning-inputs/readiness', response_model=InputReadiness,
            summary='Approved demand and planning inputs with linked external source evidence')
def planning_input_readiness(dataset_id: str = Depends(dataset_context),
                             minimum_history_months: int = Query(12, ge=1, le=120)):
    return inspect_inputs(dataset_id, minimum_history_months)


@router.post('/planning-inputs/preview', response_model=PlanningInputDiagnostics,
             summary='Read-only approved input diagnostics for a consecutive planning horizon')
def preview_planning_inputs(body: PlanCommand, dataset_id: str = Depends(dataset_context)):
    command = scoped_command(body, dataset_id)
    if command.scenario != 'BASE':
        raise ApiError(422, ErrorCode.REQUEST_INVALID, '계획 입력 진단은 BASE 요청만 받습니다.')
    return plan_adapter.preview_inputs(command)


@router.post('/plans', response_model=PlanningReply,
             responses={422: {'model': PlanningReply | ErrorResponse}, 500: {'model': PlanningReply | ErrorResponse}},
             summary='실제 엔진의 BASE 미리보기 (승인 입력 사용, 저장 없음)')
def create_plan(body: LegacyPlanPreviewCommand, dataset_id: str = Depends(dataset_context)):
    body = PlanCommand.model_validate(scoped_command(body, dataset_id).model_dump())
    if body.scenario != 'BASE': raise ApiError(422, ErrorCode.REQUEST_INVALID, 'What-if는 /plans/what-if를 사용하세요.')
    return plan_reply(body)


@router.post('/plans/what-if', response_model=PlanningReply,
             responses={422: {'model': PlanningReply | ErrorResponse}, 500: {'model': PlanningReply | ErrorResponse}},
             summary='저장된 기준 계획의 What-if 재계산 미리보기 (저장 없음)')
def what_if(body: PlanCommand, dataset_id: str = Depends(dataset_context)):
    body = scoped_command(body,dataset_id)
    if body.scenario != 'WHAT_IF': raise ApiError(422, ErrorCode.REQUEST_INVALID, 'WHAT_IF 시나리오와 기준 계획 ID가 필요합니다.')
    return plan_reply(body)


def scoped_command(body,dataset_id):
    if 'dataset_id' in body.model_fields_set and body.dataset_id!=dataset_id:
        raise ApiError(409,ErrorCode.DATASET_MISMATCH,'Query dataset and command dataset disagree.')
    # Product selection is a set in the planning contract and in What-if parent checks.
    return body.model_copy(update={'dataset_id': dataset_id, 'product_ids': sorted(body.product_ids)})

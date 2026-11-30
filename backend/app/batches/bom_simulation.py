"""Read-only BOM overlays using a genuine stored forecast and approved input snapshot."""
from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from app.batches.late_binding import check_new_bom_scope, validate_binding_source, verified_file
from app.batches.late_binding_contract import BindingModel, BindingTarget, NewBomPolicy
from app.errors import ApiError, ErrorCode
from app.ingest.bom_creation import BomCreation
from app.ingest.pipeline import BomLineRecordOut, FieldMappingOut
from app.integrations.planning import SqlPlanningSourceProvider, run_snapshot
from app.integrations.planning_validation import month_bounds, validate_overrides
from app.plans.repository import digest
from contracts.interfaces.base import DecimalValue
from contracts.interfaces.dataset import LEGACY_DATASET
from contracts.interfaces.planning import ApprovedSource, BomFact, PlanCommand, PlanningReply


class BomSimulationRequest(BindingModel):
    policy: NewBomPolicy
    confirmed: Literal[True]
    targets: list[BindingTarget] = Field(min_length=1, max_length=20)
    command: PlanCommand
    expected_baseline_digest: str | None = Field(default=None, pattern=r'^sha256:[0-9a-f]{64}$')
    overrides: dict[str, DecimalValue] = Field(default_factory=dict)

    @model_validator(mode='after')
    def checked_request(self):
        if (self.command.scenario != 'BASE' or self.policy.activation != 'INACTIVE'
                or len({target.source_batch_id for target in self.targets}) != len(self.targets)
                or any(target.bom_scope or target.expected_draft_version for target in self.targets)):
            raise ValueError('Simulation requires distinct immutable sources and a BASE forecast command.')
        if self.overrides and not self.expected_baseline_digest:
            raise ValueError('What-if requires the confirmed simulation baseline digest.')
        return self


class SimulationEvidence(BindingModel):
    target: BindingTarget
    source_result_digest: str
    fields: list[FieldMappingOut]
    workbook_metadata_cells: dict[str, str]
    records: list[BomLineRecordOut]


class BomSimulationReply(BindingModel):
    mode: Literal['SIMULATION_ONLY'] = 'SIMULATION_ONLY'
    scenario_id: UUID
    baseline_digest: str
    policy: NewBomPolicy
    command: PlanCommand
    overrides: dict[str, DecimalValue]
    sources: list[SimulationEvidence]
    baseline: PlanningReply
    what_if: PlanningReply | None = None
    persisted: Literal[False] = False


def projection(records, source_id):
    first = records[0]
    return BomFact.model_validate({
        'header': {**first.model_dump(include={'bom_id', 'product_id', 'bom_version', 'valid_from', 'valid_to', 'base_qty'}),
                   'status': 'APPROVED', 'is_active': True},
        'lines': [record.model_dump(include={'bom_id', 'line_no', 'component_type', 'component_id',
                                             'qty_per', 'unit', 'scrap_rate'}) for record in records],
        'source_type': 'SIMULATION_ONLY',
        'batch_id': source_id,
    })


def run_bom_simulation(service, request: BomSimulationRequest) -> BomSimulationReply:
    command = request.command
    dataset = service.repo.dataset_id
    if dataset == LEGACY_DATASET or command.dataset_id != dataset:
        raise ApiError(409, ErrorCode.DATASET_MISMATCH, '시뮬레이션과 예측은 같은 별도 작업 데이터셋을 사용해야 합니다.')
    if request.policy.effective_from > month_bounds(command.target_month)[0]:
        raise ApiError(422, ErrorCode.REQUEST_INVALID, '시뮬레이션 적용일은 계획 첫 달 시작일 이하여야 합니다.')
    creation = BomCreation(dataset, request.policy, simulation=True)
    projections, evidence, sources = {}, [], []
    with service._tx() as tx:
        check_new_bom_scope(tx, request.policy)
        for target in sorted(request.targets, key=lambda row: row.source_batch_id):
            source = validate_binding_source(tx, target, 'bom')
            preview = service._run(tx, source.source_name, verified_file(tx, source), 'bom',
                                   None, {}, None, target.selection, bom_creation=creation)
            if preview.status != 'READY_FOR_APPROVAL':
                codes = sorted({i.code for sheet in preview.sheets for i in [*sheet.holds, *sheet.issues]})
                raise ApiError(409, ErrorCode.PLAN_INPUT_UNAVAILABLE, '시뮬레이션 구성품 근거를 확인하세요.',
                               {'source_batch_id': str(source.batch_id), 'codes': codes})
            sheet, = preview.sheets
            record = projection(sheet.records, source.batch_id)
            product = record.header.product_id
            if product not in command.product_ids or product in projections:
                raise ApiError(422, ErrorCode.REQUEST_INVALID, '요청한 제품마다 원본 BOM 하나만 선택하세요.')
            projections[product] = record
            evidence.append(SimulationEvidence(target=target, source_result_digest=source.result_digest,
                                               fields=sheet.mapping, records=sheet.records,
                                               workbook_metadata_cells=preview.file.meta['new_bom_import']['origin_cells']))
            sources.append(ApprovedSource(batch_id=source.batch_id, batch_version=source.version,
                                          entity='workbook_reference', source_sha256=source.source_sha256,
                                          result_digest=source.result_digest, approved_at=source.approved_at))

    base = SqlPlanningSourceProvider(service.repo.engine).load(command)
    approved = base.approved_inputs
    updated = approved.model_copy(update={
        'sources': [*approved.sources, *sources],
        'boms': [row for row in approved.boms if row.header.product_id not in projections] + list(projections.values()),
    })
    scenario_scope = digest({'policy': request.policy.model_dump(mode='json'),
                             'sources': [row.target.model_dump(mode='json') for row in evidence],
                             'command': command.model_dump(mode='json')})
    snapshot = base.model_copy(update={'approved_inputs': updated, 'missing_inputs': [],
                                      'policy_snapshot': {'purpose': 'SIMULATION_ONLY', 'scenario_scope': scenario_scope}})
    authorized_sources = frozenset(source.batch_id for source in sources)
    baseline = run_snapshot(command, snapshot, simulation_bom_sources=authorized_sources)
    baseline_digest = digest({'scope': scenario_scope, 'baseline': baseline.model_dump(mode='json')})
    scenario_id = UUID(hex=baseline_digest.split(':')[1][:32])
    if request.expected_baseline_digest and request.expected_baseline_digest != baseline_digest:
        raise ApiError(409, ErrorCode.RESULT_CHANGED, '시뮬레이션의 원천 또는 기준 계획이 변경됐습니다.')
    what_if = None
    if request.overrides:
        if baseline.result.status not in ('OK', 'PARTIAL') or len(baseline.result.plans) != 3:
            raise ApiError(409, ErrorCode.PLAN_INPUT_UNAVAILABLE, '유효한 시뮬레이션 기준 계획을 먼저 계산하세요.')
        child = PlanCommand.model_validate({**command.model_dump(), 'scenario': 'WHAT_IF',
                                           'base_plan_execution_id': scenario_id, 'overrides': request.overrides})
        validate_overrides(child, snapshot)
        child_snapshot = snapshot.model_copy(update={
            'command': child,
            'base_plan_snapshot': {'execution_id': str(scenario_id), 'forecast_execution_id': str(command.forecast_execution_id),
                                   'input_digest': baseline.input_digest, 'result_digest': baseline_digest,
                                   'result': baseline.result.model_dump(mode='json')},
        })
        what_if = run_snapshot(child, child_snapshot, simulation_bom_sources=authorized_sources)
    return BomSimulationReply(scenario_id=scenario_id, policy=request.policy, command=command,
                              overrides=request.overrides, sources=evidence,
                              baseline_digest=baseline_digest, baseline=baseline, what_if=what_if)

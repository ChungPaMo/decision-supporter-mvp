"""Read approved engine inputs and join external evidence to the same dataset masters."""
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.config import get_settings
from app.datasets import get_dataset_engine, scope_error
from app.errors import ApiError, ErrorCode
from app.ingest.reference_profiles import ReferenceKind


class InputGap(BaseModel):
    input: str
    message: str


class ReferenceCoverage(BaseModel):
    document_kind: str
    reference_kind: ReferenceKind
    source_rows: int
    source_batches: int
    approved_item_links: int
    approved_unit_matches: int
    approved_bom_parent_links: int
    approved_resource_links: int
    required_evidence: list[str]


class ReferenceLink(BaseModel):
    batch_id: UUID
    source_sheet: str
    source_row: int
    source_row_sha256: str
    reference_kind: ReferenceKind
    approved_item_id: str | None
    item_batch_id: UUID | None
    approved_parent_id: str | None
    parent_batch_id: UUID | None
    approved_resource_id: str | None
    resource_batch_id: UUID | None


class InputReadiness(BaseModel):
    dataset_id: str
    reference_storage_available: bool
    approved_demand_rows: int
    products_with_minimum_months: int
    minimum_history_months: int
    usable_forecast_executions: int
    approved_planning_rows: dict[str, int]
    gaps: list[InputGap]
    source_coverage: list[ReferenceCoverage]
    example_links: list[ReferenceLink]


SOURCE_REQUIREMENTS = {
    'BOM_COMPONENT': ['공식 BOM 버전·효력·활성 상태', '부모 기준 수량·단위', '승인 구성품'],
    'PRODUCTION_SCHEDULE': ['외부 생산계획은 비교 자료', '수요에는 승인된 실제 판매 이력 필요'],
    'MATERIAL_PLAN': ['외부 소요·계획잔고는 비교 자료', '보유량에는 승인 실재고 필요'],
    'MATERIAL_EVENT': ['예정 입고에는 승인 발주 행·개정·실제 미입고 수량 필요'],
    'CAPACITY_LOAD': ['능력 예산에는 자원별 총 가용시간·기준 월·시간 기준 필요'],
    'RESOURCE_REQUIREMENT': ['라우팅에는 승인 공정·자원·수량과 시간 기준 필요'],
    'CAPACITY_OPERATION': ['오더 부하는 참고 자료', '가용능력과 공정별 기준은 별도 승인 필요'],
    'PRODUCTION_CONFIRMATION': ['제조 실적은 생산 비교 자료', '판매 수요와 구분'],
    'PRODUCTION_SUMMARY': ['생산·품질 합계는 비교 자료', '판매 수요와 구분'],
    'EQUIPMENT_EFFICIENCY': ['가동률은 성능 비교 자료', '능력 예산의 단위·기간 필요'],
    'SALES_ORDER': ['실제 확정 거래 유형·상태·단위 및 집계 규칙 필요'],
    'PURCHASE_ORDER': ['발주 행·개정·효력일·누적 입고량·상태 필요'],
    'STOCK_BALANCE': ['스냅샷 기준일·창고 범위·할당 수량과 정의 필요'],
}
PLAN_TABLES = {
    'product': 'product',
    'material': 'material',
    'bom': 'bom_header',
    'inventory': 'inventory',
    'resource': 'production_resource',
    'capacity_hours': 'production_hours_budget',
    'capacity_quantity': 'production_quantity_limit',
    'routing': 'production_routing_step',
}
GAP_MESSAGES = {
    'product': '승인된 제품 마스터가 필요합니다.',
    'material': '승인된 자재 마스터가 필요합니다.',
    'bom': '계획 기간에 유효한 승인 BOM이 필요합니다.',
    'inventory': '기준일과 범위가 확인된 승인 재고가 필요합니다.',
    'resource': '승인된 생산 자원이 필요합니다.',
    'routing': '제품별 승인 공정·자원 라우팅이 필요합니다.',
}


JOINED_REFERENCES = """
WITH approved_batches AS (
    SELECT batch_id FROM import_batch
    WHERE dataset_id=:dataset_id AND status='APPROVED' AND blocking_error_count=0
), items AS (
    SELECT product_id AS item_id, 'P' AS kind, base_unit, batch_id FROM product
    WHERE batch_id IN (SELECT batch_id FROM approved_batches)
    UNION ALL
    SELECT material_id, 'M', base_unit, batch_id FROM material
    WHERE batch_id IN (SELECT batch_id FROM approved_batches)
), references_with_keys AS (
    SELECT r.*,
           CASE WHEN reference_kind='BOM_COMPONENT' THEN values_json->>'component_item'
                ELSE values_json->>'item' END AS item_id
    FROM workbook_reference_record r JOIN approved_batches b USING (batch_id)
    WHERE r.dataset_id=:dataset_id
), linked AS (
    SELECT r.*, i.item_id AS approved_item_id, i.batch_id AS item_batch_id,
           lower(i.base_unit) = lower(r.values_json->>'unit') AS unit_matches,
           parent.item_id AS approved_parent_id, parent.batch_id AS parent_batch_id,
           pr.resource_id AS approved_resource_id, pr.batch_id AS resource_batch_id
    FROM references_with_keys r
    LEFT JOIN LATERAL (
        SELECT min(item_id) AS item_id, min(base_unit) AS base_unit,
               (array_agg(batch_id))[1] AS batch_id
        FROM items
        WHERE item_id=r.item_id AND (
            (r.reference_kind IN ('BOM_COMPONENT','STOCK_BALANCE'))
            OR (r.reference_kind IN ('MATERIAL_PLAN','MATERIAL_EVENT','PURCHASE_ORDER') AND kind='M')
            OR (r.reference_kind IN ('PRODUCTION_SCHEDULE','PRODUCTION_CONFIRMATION','SALES_ORDER') AND kind='P')
        )
        HAVING count(*)=1
    ) i ON true
    LEFT JOIN items parent ON r.reference_kind='BOM_COMPONENT'
         AND parent.kind='P' AND parent.item_id=r.values_json->>'parent_item'
    LEFT JOIN production_resource pr ON r.reference_kind IN ('CAPACITY_LOAD','CAPACITY_OPERATION','RESOURCE_REQUIREMENT','EQUIPMENT_EFFICIENCY')
         AND pr.resource_id=r.values_json->>'resource' AND pr.batch_id IN (SELECT batch_id FROM approved_batches)
)
"""


def _reference_coverage(connection, dataset_id):
    params = {'dataset_id': dataset_id}
    groups = connection.execute(text(JOINED_REFERENCES + """
        SELECT document_kind, reference_kind, count(*) AS source_rows, count(DISTINCT batch_id) AS source_batches,
               count(approved_item_id) AS approved_item_links,
               count(*) FILTER (WHERE unit_matches) AS approved_unit_matches,
               count(approved_parent_id) AS approved_bom_parent_links,
               count(approved_resource_id) AS approved_resource_links
          FROM linked GROUP BY 1,2 ORDER BY 1,2
    """), params).mappings().all()
    coverage = [ReferenceCoverage(**row, required_evidence=SOURCE_REQUIREMENTS[row['reference_kind']]) for row in groups]
    links = connection.execute(text(JOINED_REFERENCES + """
        SELECT batch_id, source_sheet, source_row, source_row_sha256, reference_kind,
               approved_item_id, item_batch_id, approved_parent_id, parent_batch_id, approved_resource_id, resource_batch_id
          FROM linked
         WHERE approved_item_id IS NOT NULL OR approved_parent_id IS NOT NULL OR approved_resource_id IS NOT NULL
         ORDER BY reference_kind, batch_id, source_sheet, source_row LIMIT 20
    """), params).mappings().all()
    return coverage, [ReferenceLink.model_validate(row) for row in links]


def inspect_inputs(dataset_id, minimum_history_months):
    if get_settings().persistence != 'postgres':
        raise ApiError(501, ErrorCode.PERSISTENCE_DISABLED, '승인된 입력 조회가 비활성화되어 있습니다.')
    database = get_dataset_engine(dataset_id)
    try:
        with database.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
            connection.exec_driver_sql('SET TRANSACTION READ ONLY')
            return _read_inputs(connection, dataset_id, minimum_history_months)
    except DBAPIError as exc:
        raise scope_error(exc) from None


def _read_inputs(connection, dataset_id, minimum_history_months):
    demand_rows, candidates = connection.execute(text("""
        SELECT COALESCE(sum(n),0)::int, count(*) FILTER (WHERE n>=:minimum)
        FROM (SELECT product_id, count(*) AS n FROM v_forecast_input_monthly_demand GROUP BY product_id) history
    """), {'minimum': minimum_history_months}).one()
    planning_sql = ', '.join(f'(SELECT count(*) FROM {table}'
                            + (' WHERE is_active AND status=\'APPROVED\'' if table == 'bom_header' else '')
                            + f') AS {name}' for name, table in PLAN_TABLES.items())
    planning_rows = dict(connection.execute(text(f'SELECT {planning_sql}')).mappings().one())
    forecasts = connection.scalar(text("SELECT count(*) FROM forecast_run WHERE status IN ('OK','PARTIAL') AND forecast_count>0"))
    available = connection.scalar(text("SELECT to_regclass('workbook_reference_record') IS NOT NULL"))
    coverage, links = _reference_coverage(connection, dataset_id) if available else ([], [])
    gaps = []
    if not candidates:
        gaps.append(InputGap(input='monthly_demand', message=f'제품별 승인 실제 수요 이력 {minimum_history_months}개월이 필요합니다.'))
    if not forecasts:
        gaps.append(InputGap(input='forecast', message='성공한 저장 예측이 필요합니다.'))
    gaps.extend(InputGap(input=kind, message=message) for kind, message in GAP_MESSAGES.items() if not planning_rows[kind])
    if not (planning_rows['capacity_hours'] or planning_rows['capacity_quantity']):
        gaps.append(InputGap(input='capacity', message='자원별 승인 시간 예산 또는 생산수량 한도가 필요합니다.'))
    return InputReadiness(dataset_id=dataset_id, reference_storage_available=available, approved_demand_rows=demand_rows,
                          products_with_minimum_months=candidates, minimum_history_months=minimum_history_months,
                          usable_forecast_executions=forecasts, approved_planning_rows=planning_rows, gaps=gaps,
                          source_coverage=coverage, example_links=links)

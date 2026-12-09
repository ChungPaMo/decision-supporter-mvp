"""Build review reports exclusively from dataset-scoped, persisted snapshots."""
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy import text

from app.api.external_scenarios import detail as scenario_detail
from app.api.plan_executions import read
from app.forecast.runs import ForecastRuns
from app.plans.external_cost import plan_reasons


class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['forecast', 'base', 'whatif', 'external', 'combined']
    id: UUID
    forecast_id: UUID | None = None
    child_id: UUID | None = None
    external_id: UUID | None = None

    @model_validator(mode='after')
    def check_roles(self):
        if self.kind == 'combined':
            if self.forecast_id is None:
                raise ValueError('종합보고서의 예측 실행을 선택하세요.')
        elif any((self.forecast_id, self.child_id, self.external_id)):
            raise ValueError('개별 보고서는 실행 하나를 선택하세요.')
        return self


def number(value):
    return None if value is None else Decimal(str(value))


STATUS = {'UNVERIFIED': '확인 필요', 'INFEASIBLE': '실행 불가', 'FEASIBLE': '실행 가능',
          'VIOLATED': '위반', 'SATISFIED': '충족', 'DRAFT': '검토 전', 'REVIEW': '검토 중',
          'REJECTED': '반려', 'APPROVED': '승인'}
TITLES = {'forecast': '수요예측', 'base': '기준 생산계획', 'whatif': '조건 변경', 'external': '외부요인 비교', 'combined': '종합'}


@dataclass
class Section:
    name: str
    columns: tuple
    rows: list


@dataclass
class Report:
    title: str
    scope: str
    generated: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    as_of: str = ''
    summary: list = field(default_factory=list)
    sources: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    sections: list = field(default_factory=list)
    chart_product: str = ''
    chart_unit: str = ''

    def table(self, name, columns, rows):
        self.sections.append(Section(name, tuple(columns.split('|')), list(rows)))

    def finish(self):
        self.sections.insert(0, Section('핵심 요약', ('항목', '결과'), self.summary))
        self.table('확인 사항', '대상|다음 확인', self.checks or [('결과 검토', '업무 등록·승인 상태는 원 실행에서 확인하세요.')])
        self.table('실행 출처', '구분|값', [('작업', self.scope), ('생성 시각 (UTC)', self.generated.isoformat()), *self.sources])
        return self


def forecast_part(r, f, inputs):
    result = f.result
    rows = result.forecasts if result else []
    unit_by_product = {}
    for row in inputs:
        unit_by_product.setdefault(row['product_id'], set()).add(row['unit'])
    def unit(product):
        units = unit_by_product.get(product, set())
        return next(iter(units)) if len(units) == 1 else '단위 확인 필요'
    params = f.parameters
    r.as_of = r.as_of or params.trained_until.isoformat()
    r.summary.extend([('예측 기준일', params.trained_until), ('예측 기간', f'{params.horizon_months}개월'),
                      ('예측 실행 상태', f.status), ('예측 행', len(rows)), ('중앙값 모델', params.p50_method),
                      ('분위수 모델', f.quantile_model_version),
                      ('분위수 해석', 'P50은 중앙 예측, P80·P90은 각각 80·90% 분위의 높은 수요 추정치입니다.')])
    r.sources.extend([('예측 실행', str(f.execution_id)), ('예측 입력 지문', f.input_digest)])
    r.table('예측 입력 배치', '승인 배치 ID|원본 SHA256|승인 시각', (
        (str(b.batch_id), b.source_sha256, b.approved_at.isoformat()) for b in f.input_batches))
    r.table('과거 실적', '제품|월|승인 월수요|단위', ((x['product_id'], x['period'], number(x['demand_qty']), x['unit']) for x in inputs))
    r.table('월별 예측', '제품|월|P50|P80|P90|단위|모델', ((x.product_id, x.target_month, number(x.p50), number(x.p80),
            number(x.p90), unit(x.product_id), x.p50_method) for x in rows))
    if rows:
        months = sorted({x.target_month for x in rows})
        r.summary.append(('예측 대상 월', months[0]+' ~ '+months[-1]))
        product = sorted({x.product_id for x in rows})[0]
        r.chart_product, r.chart_unit = product, unit(product)
        r.table('실적과 예측 추이', '월|과거 실적|P50|P80|P90', sorted([
            (x['period'], number(x['demand_qty']), None, None, None) for x in inputs if x['product_id'] == product] + [
            (x.target_month, None, number(x.p50), number(x.p80), number(x.p90)) for x in rows if x.product_id == product], key=lambda x:x[0]))
        r.sections.insert(0, r.sections.pop())  # Put the trend before the detailed ledger.
    if result:
        for category, items in [('제외 제품', result.skipped), ('예측 경고', result.warnings), ('예측 오류', result.errors)]:
            for item in items:
                r.checks.append((category, ' · '.join(str(v) for v in item.model_dump(exclude_none=True).values())))
    if f.failure:
        r.checks.append(('예측 실패', f.failure.message))


REASON_HINTS = {
    'PROCUREMENT_REQUIRED': '추가 구매가 필요한 자재와 수량을 확인하세요.',
    'BELOW_SAFETY_STOCK': '안전재고에 미달하는 품목을 확인하세요.',
    'STOCKOUT': '재고가 부족한 품목과 기간을 확인하세요.',
    'CAPACITY_EXCEEDED': '설비·인력 부하를 가용 시간과 비교하세요.',
    'RECEIPT_SOURCE_UNAVAILABLE': '예정 입고 원장 연결 상태를 확인하세요.',
}


def review_reason(reason):
    return f'{REASON_HINTS[reason]} ({reason})' if reason in REASON_HINTS else reason


def keys(result, section):
    if section == '생산량':
        return {(p.plan_id, row.product_id, row.period, row.unit):number(row.production_qty)
                for p in result.plans for row in p.production}
    if section == '구매 필요량':
        return {(x.plan_id, x.material_id, x.period, x.unit):number(x.shortage_qty) for x in result.material_requirements}
    return {(x.plan_id, x.constraint_id, x.period, x.unit):number(x.used_value) for x in result.constraint_evaluations
            if x.dimension in ('WORK_HOURS', 'EQUIPMENT_HOURS')}


def plan_part(r, run, prefix=''):
    out = run.result_snapshot
    r.as_of = r.as_of or run.as_of_date
    r.sources.append((prefix+'계획 기준일',run.as_of_date))
    r.sources.extend([(prefix+'계획 실행', str(run.execution_id)), (prefix+'예측 참조',str(run.forecast_execution_id)),
                      (prefix+'결과 지문', run.result_digest), (prefix+'계획 엔진',run.engine_version)])
    r.summary.extend([(prefix+'계획 기간', f'{run.target_month}부터 {run.horizon_months}개월'),
                      (prefix+'결재 상태',STATUS.get(run.decision_status,run.decision_status))])
    r.sources.extend([(prefix+'선택 계획안', run.selected_plan_id or '선택 전'), (prefix+'정책 버전',run.policy_version)])
    r.table(prefix+'계획 입력 출처','업무 유형|승인 배치 ID|버전|원본 SHA256|승인 시각',(
        (s.entity,str(s.batch_id),s.batch_version,s.source_sha256,s.approved_at.isoformat()) for s in run.input_snapshot.approved_inputs.sources))
    totals = []
    for plan in out.plans:
        verdict = STATUS[plan.feasibility]
        r.summary.append((prefix+plan.label, verdict))
        shortages = [x for x in out.material_requirements if x.plan_id == plan.plan_id
                     and x.shortage_qty is not None and number(x.shortage_qty) > 0]
        violated = sum(x.plan_id == plan.plan_id and x.status == 'VIOLATED' for x in out.constraint_evaluations)
        r.summary.append((prefix+plan.label+' · 확인 항목',f'구매 필요 자재·월 {len(shortages)}건 / 제약 위반 {violated}건'))
        for x in shortages:
            r.checks.append((prefix+plan.label, f'{x.period} · {x.material_id} 구매 필요 {x.shortage_qty} {x.unit}'))
        for reason in plan_reasons(out, plan):
            r.checks.append((prefix+plan.label+' · '+verdict, review_reason(reason)))
        by_unit = {}
        for row in plan.production:
            by_unit[row.unit] = by_unit.get(row.unit, Decimal(0)) + number(row.production_qty)
        totals.extend((plan.label, verdict, value, unit) for unit,value in by_unit.items())
    r.checks.extend((prefix+'계획 진단', issue.message) for issue in [*out.warnings,*out.errors,*out.unverified])
    r.table(prefix+'대안 비교','계획안|판정|기간 총생산량|단위',totals)
    r.table(prefix+'생산량','계획안|제품|월|생산량|단위',((p.label,x.product_id,x.period,number(x.production_qty),x.unit) for p in out.plans for x in p.production))
    r.table(prefix+'자재','계획안|자재|월|총소요량|가용량|구매 필요량|단위',((x.plan_id,x.material_id,x.period,number(x.required_qty),
            number(x.available_qty),number(x.shortage_qty),x.unit) for x in out.material_requirements))
    r.table(prefix+'부하와 제약','계획안|월|제약 ID|대상|구분|사용량|한도|단위|판정|사유',
            ((x.plan_id,x.period,x.constraint_id,x.resource_id or x.product_id or x.step_id,x.dimension,number(x.used_value),
              number(x.limit_value),x.unit,STATUS[x.status],', '.join(x.reason_codes)) for x in out.constraint_evaluations))


def whatif_part(r, base, child):
    r.sources.append(('변경안 부모',str(child.base_plan_execution_id)))
    override_labels = {'demand_multiplier':'수요 배수', 'overtime_hours_limit':'잔업 한도 (시간)',
                       'receipt_qty':'발주 입고 수량'}
    for key, value in child.input_snapshot.command.overrides.items():
        role, _, target = key.partition('.')
        label = ' · '.join(filter(None, ('변경 조건', override_labels.get(role, role), target)))
        r.summary.append((label, number(value)))
    before = {p.plan_id:p for p in base.result_snapshot.plans}
    after = {p.plan_id:p for p in child.result_snapshot.plans}
    r.table('판정 변화','계획안|기준 판정|변경 판정|변경안 판정 근거',(
        (key,STATUS[before[key].feasibility] if key in before else None,
         STATUS[after[key].feasibility] if key in after else None,
         ' / '.join(plan_reasons(child.result_snapshot,after[key])) if key in after else None)
        for key in sorted(before.keys() | after.keys())))
    plan_part(r,child,'변경 ')
    for name in ['생산량','구매 필요량','설비·인력 부하']:
        before, after = (keys(x.result_snapshot,name) for x in (base,child))
        values=[]
        for key in sorted(before.keys() | after.keys(), key=str):
            a,b=before.get(key),after.get(key)
            values.append((*key,a,b,b-a if a is not None and b is not None else None))
        r.table(name+' 차이','계획안|대상 ID|월|단위|기준|변경|차이',values)


def external_part(r, s):
    c = s['conditions']
    r.as_of = r.as_of or c['start'] + ' ~ ' + c['end']
    r.sources.extend([('비교 ID',str(s['id'])), ('수량 기준 실행',c['base_id']), ('수량 변경 실행',c['child_id'] or c['base_id'])])
    r.summary.extend([('금액 범위','선택 자재의 총소요량 기준 금액입니다. 전체 제조원가는 포함하지 않습니다.'),
        ('대상 계획안',c.get('plan_id')), ('비교 기간',c['start']+' ~ '+c['end']), ('계산 자재',f"{s['calculated']} / {len(s['rows'])}개"),
        ('기준 금액 (원)',number(s['totals'][0])),('변경 금액 (원)',number(s['totals'][1])),('금액 차이 (원)',number(s['delta'])),
        ('기준 환율 (원/USD)',number(c['base_fx'])),('변경 환율 (원/USD)',number(c['changed_fx']))])
    for side,p in zip(('기준','변경'),s['plans']):
        r.summary.append(('비교 '+side+' 판정', STATUS[p['feasibility']]))
        r.checks.extend(('비교 '+side,review_reason(reason)) for reason in p['reasons'])
    r.table('공식 지표','지표|관측일|값|단위|공식 출처',((x['title'],date.fromisoformat(x['observed']),number(x['value']),x['unit'],x['url']) for x in s['indicators']))
    r.table('사용자 가정','자재|단위|기준 단가|통화|단가 변화율 (%)',((m['material_id'],m['unit'],number(m['price']),m['currency'],number(m['percent'])) for m in c['materials']))
    r.table('외부 금액 비교','자재|기준 단위|변경 단위|기준 수량|변경 수량|기준 금액 (원)|변경 금액 (원)|차이 (원)|계산 상태·사유',
            ((x['material'],*[' / '.join(u) or None for u in x.get('quantity_units',[[x['unit']] if x['unit'] else []]*2)],
              *map(number,x['quantities']),*map(number,x['amounts']),number(x['delta']),x['reason'] or ('계산 완료' if x['delta'] is not None else '미계산')) for x in s['rows']))
    r.checks.extend((x['material'],x['reason']) for x in s['rows'] if x['reason'])


def load_report(selection, svc):
    kind, target = selection.kind, selection.id
    db = svc.database
    r = Report(TITLES[kind]+' 결과보고서', db.dataset_id)
    def plan(key, role):
        run = read(lambda:svc.repo.get(key))
        if run.dataset_id != db.dataset_id or run.data_origin != 'REAL_ENGINE':
            raise HTTPException(404,'이 작업에 저장된 실행을 찾을 수 없습니다.')
        if run.scenario_type != role:
            raise HTTPException(422,'보고서와 실행 유형이 다릅니다.')
        return run
    base = child = None
    if kind in ('combined','base'):
        base = plan(target,'BASE')
    if kind == 'whatif' or selection.child_id:
        child = plan(selection.child_id or target,'WHAT_IF')
        if base is None:
            base = plan(child.base_plan_execution_id,'BASE')
        if child.base_plan_execution_id != base.execution_id or child.forecast_execution_id != base.forecast_execution_id:
            raise HTTPException(422,'선택한 기준 계획에서 저장한 변경안을 선택하세요.')
    if kind == 'combined' and selection.forecast_id != base.forecast_execution_id:
        raise HTTPException(422,'선택한 기준 계획에 연결된 예측을 선택하세요.')
    if kind in ('forecast','combined'):
        fid = selection.forecast_id or target
        f = ForecastRuns(db).get(fid)
        with db.connect() as conn:
            inputs = conn.execute(text('SELECT input_snapshot FROM forecast_run WHERE execution_id=:id AND dataset_id=:d'),
                                  {'id':fid,'d':db.dataset_id}).scalar_one()
        forecast_part(r,f,inputs['rows'])
    if base:
        plan_part(r,base)
    if child:
        whatif_part(r,base,child)
    if kind == 'external' or selection.external_id:
        s = scenario_detail(selection.external_id or target,svc)
        c = s['conditions']
        if base and (c['base_id'] != str(base.execution_id) or
                     (c['child_id'] and c['child_id'] != str(selection.child_id))):
            raise HTTPException(422,'외부 비교에 사용된 기준 실행과 조건 변경 실행을 선택하세요.')
        if not base:
            r.as_of = plan(UUID(c['base_id']), 'BASE').as_of_date
        external_part(r,s)
    return r.finish()

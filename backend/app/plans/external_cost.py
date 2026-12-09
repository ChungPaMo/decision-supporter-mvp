"""Compare the gross material requirement from two immutable engine results."""
from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

Number = Annotated[Decimal, Field(ge=0, le=10**12, decimal_places=8, allow_inf_nan=False)]
Month = Annotated[str, Field(pattern=r'^\d{4}-(0[1-9]|1[0-2])$')]
Identifier = Annotated[str, Field(min_length=1,max_length=100)]
Version = Annotated[str, Field(pattern='^[0-9a-f]{64}$')]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Price(Strict):
    material_id: Identifier
    unit: Identifier | None = None
    price: Number | None = None
    currency: Literal['KRW','USD']
    percent: Decimal = Field(ge=-100,le=10000,decimal_places=6,allow_inf_nan=False)


class Comparison(Strict):
    base_id: UUID
    child_id: UUID | None = None
    plan_id: Identifier
    start: Month
    end: Month
    materials: list[Price] = Field(min_length=1,max_length=200)
    base_fx: Number | None = Field(None,gt=0)
    changed_fx: Number | None = Field(None,gt=0)
    observations: list[Version] = Field(default_factory=list,max_length=2)

    @model_validator(mode='after')
    def unique(self):
        if self.end < self.start or len({m.material_id for m in self.materials}) != len(self.materials):
            raise ValueError('기간 또는 중복 자재를 확인하세요.')
        return self


def plan_reasons(result, plan):
    """Keep the engine's issue text when a constraint repeats its code."""
    by_code = {}
    for issue in (*result.unverified, *plan.unverified):
        if issue.code not in by_code or by_code[issue.code] == issue.code:
            by_code[issue.code] = issue.message or issue.code
    constraint_codes = {code for check in result.constraint_evaluations
                        if check.plan_id == plan.plan_id and check.status != 'SATISFIED'
                        for code in check.reason_codes}
    for code in sorted(constraint_codes):
        by_code.setdefault(code, code)
    return list(dict.fromkeys(by_code.values()))


def compare(body, base, changed):
    if base.scenario_type != 'BASE' or changed.dataset_id != base.dataset_id:
        raise ValueError('현재 작업의 저장된 기준 계획을 선택하세요.')
    if body.child_id and (changed.scenario_type != 'WHAT_IF' or changed.base_plan_execution_id != base.execution_id
                          or changed.forecast_execution_id != base.forecast_execution_id):
        raise ValueError('기준 계획에 연결된 조건 변경 실행만 선택할 수 있습니다.')
    plans = []
    summaries = []
    for execution in (base, changed):
        result = execution.result_snapshot
        plan = next((p for p in result.plans if p.plan_id == body.plan_id), None)
        if not plan:
            raise ValueError('저장 실행에 해당 계획안이 없습니다.')
        months = sorted({p.period for p in plan.production})
        if body.start not in months or body.end not in months:
            raise ValueError('저장 계획 기간 안에서 비교하세요.')
        periods = {m for m in months if body.start <= m <= body.end}
        needs = [r for r in result.material_requirements if r.plan_id == plan.plan_id and r.period in periods]
        plans.append((needs, periods))
        summaries.append(dict(execution_id=str(execution.execution_id),digest=execution.result_digest,
            feasibility=plan.feasibility, reasons=plan_reasons(result, plan),
            production=[p.model_dump(mode='json') for p in plan.production if p.period in periods],
            overrides=execution.input_snapshot.command.model_dump(mode='json')['overrides']))
    rows = []
    total = [Decimal(0),Decimal(0)]
    with localcontext() as ctx:
        ctx.prec = 80
        for m in body.materials:
            qty = []
            reason = None
            if not any(r.material_id == m.material_id for needs, _ in plans for r in needs):
                raise ValueError('계획의 비교 기간에 없는 자재입니다.')
            plan_units = []
            for needs, periods in plans:
                matches = [r for r in needs if r.material_id == m.material_id]
                plan_units.append(sorted({r.unit for r in matches}))
                if not m.unit or any(r.unit != m.unit for r in matches):
                    reason = '단가 단위 누락 또는 소요량 단위 불일치'
                complete = len(plan_units[-1]) == 1 and len(matches)==len(periods) and {r.period for r in matches}==periods and all(r.required_qty is not None for r in matches)
                qty.append(sum((Decimal(r.required_qty) for r in matches), Decimal(0)) if complete else None)
                if not complete:
                    reason = '월별 총소요량 미확인'
            if m.price is None:
                reason = '기준 단가 미입력'
            fx = (body.base_fx,body.changed_fx) if m.currency=='USD' else (1,1)
            if None in fx:
                reason = '원/달러 환율 미입력'
            amounts = [None,None]
            if not reason:
                for index, change in enumerate((1,1+m.percent/100)):
                    amounts[index] = (qty[index]*m.price*change*fx[index]).quantize(Decimal(1),rounding=ROUND_HALF_UP)
                    total[index] += amounts[index]
            rows.append(dict(material=m.material_id, unit=m.unit, quantity_units=plan_units, quantities=[str(x) if x is not None else None for x in qty],
                        amounts=[str(x) if x is not None else None for x in amounts],
                        delta=None if reason else str(amounts[1]-amounts[0]), reason=reason))
        counted = sum(r['reason'] is None for r in rows)
        difference = str(total[1]-total[0]) if counted else None
    return dict(version='gross-krw-v1', conditions=body.model_dump(mode='json'), plans=summaries, rows=rows,
                calculated=counted, totals=[str(x) for x in total] if counted else [None,None],
                delta=difference)

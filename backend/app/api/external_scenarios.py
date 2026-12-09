import json
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from sqlalchemy import text

from app.api.datasets import call
from app.api.plan_executions import Service, read
from app.plans.external_contracts import ComparisonResult, Entry, SavedComparison, SourceStatus
from app.plans.external_cost import Comparison, compare
from app.plans.observations import observations

router = APIRouter(prefix='/external-scenarios',tags=['external-scenarios'])


@router.get('/indicators', response_model=list[SourceStatus])
def indicators(svc: Service):
    return call(lambda: observations(svc.database, False))


@router.post('/indicators/refresh', response_model=list[SourceStatus])
def refresh(svc: Service):
    return call(lambda: observations(svc.database, True))


def calculate(body, svc):
    base = read(lambda: svc.repo.get(body.base_id))
    changed = read(lambda: svc.repo.get(body.child_id)) if body.child_id else base
    if base.dataset_id != svc.database.dataset_id or changed.dataset_id != svc.database.dataset_id:
        raise HTTPException(404, '이 작업에서 계획을 찾을 수 없습니다.')
    try:
        result = compare(body, base, changed)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    snapshots = []
    with svc.database.connect() as c:
        for version in body.observations:
            item = c.execute(text('SELECT snapshot FROM public.external_observation WHERE version=:v'),{'v':version}).scalar()
            if not item or any(s['series']==item['series'] for s in snapshots):
                raise HTTPException(422,'지표 버전을 확인하세요.')
            snapshots.append(item)
    return dict(**result, indicators=snapshots,dataset_id=base.dataset_id)


@router.post('/preview', response_model=ComparisonResult)
def preview(body: Comparison, svc: Service):
    return call(lambda: calculate(body, svc))


@router.post('', status_code=201, response_model=SavedComparison)
def save(body: Comparison, svc: Service):
    def insert():
        result = calculate(body,svc)
        key = uuid4()
        with svc.database.begin() as c:
            created = c.execute(text('''INSERT INTO public.external_scenario(id,dataset_id,base_id,snapshot)
                VALUES (:id,:d,:b,CAST(:s AS jsonb)) RETURNING created_at'''),
                dict(id=key,d=svc.database.dataset_id,b=body.base_id,s=json.dumps(result))).scalar_one()
        return dict(**result,id=str(key),created_at=created)
    return call(insert)


@router.get('', response_model=list[Entry])
def history(base_id: UUID, plan_id: str, svc: Service):
    def query():
        with svc.database.connect() as c:
            return [dict(r) for r in c.execute(text('''SELECT id,created_at FROM public.external_scenario
                WHERE dataset_id=:d AND base_id=:b AND snapshot->'conditions'->>'plan_id'=:p ORDER BY created_at DESC,id'''),dict(d=svc.database.dataset_id,b=base_id,p=plan_id)).mappings()]
    return call(query)


@router.get('/children', response_model=list[Entry])
def children(base_id: UUID, svc: Service):
    def query():
        with svc.database.connect() as c:
            return [dict(r) for r in c.execute(text("""SELECT execution_id AS id,created_at FROM plan_execution
                WHERE base_plan_execution_id=:b AND data_origin='REAL_ENGINE' AND status IN ('COMPLETED','PARTIAL')
                ORDER BY created_at DESC,execution_id"""),dict(b=base_id)).mappings()]
    return call(query)


@router.get('/{scenario_id}', response_model=SavedComparison, response_model_exclude_unset=True)
def detail(scenario_id: UUID, svc: Service):
    def query():
        with svc.database.connect() as c:
            row = c.execute(text('SELECT id,created_at,snapshot FROM public.external_scenario WHERE dataset_id=:d AND id=:id'),
                            dict(d=svc.database.dataset_id,id=scenario_id)).mappings().first()
            if not row:
                raise HTTPException(404,'이 작업에서 시나리오를 찾을 수 없습니다.')
            return dict(**row['snapshot'],id=row['id'],created_at=row['created_at'])
    return call(query)

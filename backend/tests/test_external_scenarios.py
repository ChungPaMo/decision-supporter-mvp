"""Small formula fixtures, separate from the approved workbook corpus."""
from contextlib import nullcontext
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from app.plans import observations as market
from app.plans.external_cost import Comparison, compare


def plan():
    data = NS(model_dump=lambda **_: dict(overrides={}))
    production = NS(period='2027-01', model_dump=lambda **_: dict(production_qty='3', unit='EA'))
    candidate = NS(plan_id='BASELINE', feasibility='UNVERIFIED', production=[production], unverified=[])
    needs = [NS(plan_id='BASELINE', material_id=m, required_qty='2.5', unit='kg', period='2027-01') for m in ('A','B')]
    return NS(scenario_type='BASE', dataset_id='DEMO', execution_id=uuid4(), result_digest='saved',
              input_snapshot=NS(command=data), result_snapshot=NS(unverified=[],plans=[candidate],material_requirements=needs,constraint_evaluations=[]))


def price(material='A', **kwargs):
    return dict(dict(material_id=material, unit='kg', price='4', percent='0', currency='KRW'), **kwargs)


def run(materials, **changes):
    base = plan()
    request = Comparison(base_id=base.execution_id, plan_id='BASELINE', start='2027-01', end='2027-01',
                         materials=materials, **changes)
    return compare(request,base,base)


def test_unchanged_selected_quantity_and_no_double_conversion():
    s = run([price()],base_fx='1300',changed_fx='1500')
    assert s['totals']==['10','10'] and s['delta']=='0'
    assert [r['material'] for r in s['rows']]==['A']
    assert s['plans'][0]==s['plans'][1]


def test_exchange_and_price_compound():
    s = run([price(currency='USD',percent='10')],base_fx='1300',changed_fx='1400')
    assert s['totals']==['13000','15400'] and s['delta']=='2400'


@pytest.mark.parametrize('missing',[dict(price=None),dict(unit=None),dict(unit='EA'),dict(currency='USD')])
def test_partial_cost(missing):
    s = run([price(),price('B',**missing)])
    assert s['calculated']==1 and s['totals']==['10','10']
    assert s['rows'][1]['amounts']==[None,None] and s['rows'][1]['reason']


def test_missing_amount_not_zero_and_duplicate_rejected():
    assert run([price(price=None)])['totals']==[None,None]
    with pytest.raises(ValueError):
        run([price(),price()])


def test_child_missing_material_keeps_other_valid_rows():
    base, child = plan(), plan()
    child.scenario_type = 'WHAT_IF'
    child.forecast_execution_id = base.forecast_execution_id = uuid4()
    child.base_plan_execution_id = base.execution_id
    child.result_snapshot.material_requirements.pop()
    body = Comparison(base_id=base.execution_id,child_id=child.execution_id,plan_id='BASELINE',
                      start='2027-01',end='2027-01',materials=[price(),price('B')])
    result = compare(body,base,child)
    assert result['totals']==['10','10'] and result['rows'][1]['quantities']==['2.5',None]
    child.base_plan_execution_id = uuid4()
    with pytest.raises(ValueError):
        compare(body,base,child)


def test_global_reason_alone_survives_comparison():
    base = plan()
    message = '승인된 입고 예정 자료가 연결되지 않아 입고 0으로 계산했습니다.'
    base.result_snapshot.unverified = [NS(code='RECEIPT_SOURCE_UNAVAILABLE', message=message)]
    request = Comparison(base_id=base.execution_id, plan_id='BASELINE', start='2027-01',
                         end='2027-01', materials=[price()])
    result = compare(request, base, base)
    assert all(p['feasibility'] == 'UNVERIFIED' and p['reasons'] == [message] for p in result['plans'])
    assert result['rows'][0]['quantities'] == ['2.5', '2.5'] and result['totals'] == ['10', '10']


def test_reasons_deduplicated_and_scoped_to_execution_and_candidate():
    base, child = plan(), plan()
    child.scenario_type = 'WHAT_IF'
    child.forecast_execution_id = base.forecast_execution_id = uuid4()
    child.base_plan_execution_id = base.execution_id
    issue = NS(code='INVENTORY_MISSING', message='기준일 재고를 확인하세요.')
    base.result_snapshot.unverified = [issue]
    base.result_snapshot.plans[0].unverified = [issue, NS(code='BOM_MISSING', message='BOM 확인')]
    base.result_snapshot.constraint_evaluations = [
        NS(plan_id='BASELINE', status='UNVERIFIED', reason_codes=['INVENTORY_MISSING','PROCUREMENT_REQUIRED']),
        NS(plan_id='BASELINE', status='SATISFIED', reason_codes=['SATISFIED_ONLY']),
        NS(plan_id='STABLE', status='VIOLATED', reason_codes=['OTHER_PLAN_ONLY'])]
    child.result_snapshot.unverified = [NS(code='HOURS_COVERAGE', message='HOURS_COVERAGE')]
    request = Comparison(base_id=base.execution_id, child_id=child.execution_id, plan_id='BASELINE',
                         start='2027-01', end='2027-01', materials=[price()])
    result = compare(request, base, child)
    assert [p['reasons'] for p in result['plans']] == [
        [issue.message, 'BOM 확인', 'PROCUREMENT_REQUIRED'], ['HOURS_COVERAGE']]


def test_fx_missing_holiday_skipped():
    table = ''.join(f'<th>{day}-DEC-26</th><td>{value}</td>' for day,value in [('1','1300'),('2','ND'),('3','1302')])
    assert market.parse('H10-KRW',table)[0]==[('2026-12-01','1300'),('2026-12-03','1302')]


def test_failed_refresh_preserves_old_snapshot_and_throttles(monkeypatch):
    old = {'observed':'2000-01-01','collected':'2000-01-02T00:00:00+00:00','value':'7'}
    db = NS(connect=lambda:nullcontext(NS(execute=lambda *_:NS(scalar=lambda:old))))
    calls = []
    def fail(series):
        calls.append(series)
        raise TimeoutError()
    monkeypatch.setattr(market,'fetch',fail)
    monkeypatch.setattr(market,'_attempt',{})
    for _ in range(2):
        rows=market.observations(db,True)
        assert all(r['stale'] and r['status']=='외부 조회 실패' and r['snapshot']==old for r in rows)
    assert calls==list(market.SOURCES)

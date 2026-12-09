from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace as NS
from uuid import uuid4

from fastapi import HTTPException
from openpyxl import load_workbook
from pydantic import ValidationError
import pytest

from app.exports.report import Report, Selection, external_part, load_report
from app.exports.report_files import excel, report_font


def test_download_request_only_accepts_saved_ids():
    with pytest.raises(ValidationError):
        Selection(kind='forecast',id=uuid4(),p50=999)
    with pytest.raises(ValidationError):
        Selection(kind='combined',id=uuid4())
    with pytest.raises(ValidationError):
        Selection(kind='base',id=uuid4(),child_id=uuid4())


@pytest.mark.parametrize('bad',['forecast','child','workspace','role'])
def test_cannot_mix_saved_sources(bad):
    base_id,forecast,child_id=uuid4(),uuid4(),uuid4()
    base=NS(execution_id=base_id,forecast_execution_id=forecast,dataset_id='A',data_origin='REAL_ENGINE',scenario_type='BASE')
    child=NS(execution_id=child_id,forecast_execution_id=forecast,base_plan_execution_id=base_id,
             dataset_id='A',data_origin='REAL_ENGINE',scenario_type='WHAT_IF')
    if bad=='child': child.base_plan_execution_id=uuid4()
    if bad=='workspace': child.dataset_id='B'
    if bad=='role': child.scenario_type='BASE'
    svc=NS(repo=NS(get={base_id:base,child_id:child}.get),database=NS(dataset_id='A'))
    with pytest.raises(HTTPException) as exc:
        load_report(Selection(kind='combined',id=base_id,forecast_id=uuid4() if bad=='forecast' else forecast,child_id=child_id),svc)
    assert exc.value.status_code == (404 if bad=='workspace' else 422)


def test_external_uncalculated_cells_and_text_are_safe():
    r=Report('외부 금액','A')
    scenario={'id':uuid4(),'conditions':{'start':'2026-12','end':'2026-12','base_id':'B','child_id':None,
        'materials':[],'base_fx':None,'changed_fx':None},'plans':[],'indicators':[],
        'rows':[{'material':'=test','unit':'kg','quantities':['0',None],'amounts':[None,None],'delta':None,'reason':'단가 미입력'}],
        'totals':[None,None],'delta':None,'calculated':0}
    external_part(r,scenario)
    w=load_workbook(BytesIO(excel(r.finish())))
    ws=w['외부 금액 비교']
    assert ws['A2'].data_type=='s' and ws['A2'].value=="'=test"
    assert ws['D2'].value==0 and ws['E2'].value=='미산출'
    assert ws['H2'].value=='미산출' and ws['I2'].value=='단가 미입력'
    assert ws.freeze_panes=='A2' and ws.auto_filter.ref


def test_missing_explicit_font_is_reported(monkeypatch,tmp_path):
    monkeypatch.setenv('REPORT_KOREAN_FONT',str(tmp_path/'absent.ttf'))
    with pytest.raises(FileNotFoundError):
        report_font()


def test_brief_ranks_within_unit_and_keeps_missing_separate_from_zero():
    from app.exports.brief import display, leading_per_unit

    values = [('kg', None), ('kg', Decimal('0')), ('EA', Decimal('3')), ('EA', Decimal('-5'))]
    assert leading_per_unit(values, 0, 1, 1) == [('EA', Decimal('-5')), ('kg', Decimal('0'))]
    assert display(None) == '미산출'
    assert display(Decimal('0')) == '0'


@pytest.mark.parametrize('kind,expected_suffix', [('summary-pdf','summary.pdf'),('pdf','.pdf'),('xlsx','.xlsx')])
def test_format_uses_saved_selection(monkeypatch,kind,expected_suffix):
    from app.api import reports

    target = Selection(kind='base',id=uuid4())
    source = Report('기준 계획', 'A').finish()
    def load(selection, svc):
        assert selection == target and svc == 'scope'
        return source
    def render(report):
        assert report is source
        return kind.encode()
    monkeypatch.setattr(reports,'load_report',load)
    if kind=='summary-pdf':
        def brief(report, role):
            assert role=='base'
            return render(report)
        monkeypatch.setattr(reports,'summary_pdf',brief)
    else:
        monkeypatch.setattr(reports,{'pdf':'pdf','xlsx':'excel'}[kind],render)
    reply=reports.download(kind,target,'scope')
    assert reply.body==kind.encode()
    assert reply.headers['content-disposition'].endswith(expected_suffix+'"')

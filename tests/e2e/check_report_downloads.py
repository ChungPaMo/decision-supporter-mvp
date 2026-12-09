"""Read-only validation. Run 'before', browser downloads, then 'after' with the same scope."""
import hashlib
import json
import os
from pathlib import Path
import sys
from decimal import Decimal

from openpyxl import load_workbook
from sqlalchemy import text
from app.datasets import get_dataset_engine

out = Path(os.getenv('REPORT_ARTIFACTS','.artifacts/report-export'))
scope = os.environ['SCENARIO_WORKSPACE']
db = get_dataset_engine(scope)


def fingerprint(connection):
    states = {}
    for table in ('forecast_run','forecast_run_input','plan_execution','plan_review','plan_decision','import_batch','public.external_scenario'):
        query = f'SELECT md5(to_jsonb(t)::text) FROM {table} t'
        if table.startswith('public.'):
            query += ' WHERE dataset_id=:scope'
        hashes = sorted(connection.execute(text(query),{'scope':scope}).scalars())
        states[table] = [len(hashes),hashlib.sha256(''.join(hashes).encode()).hexdigest()]
    return states


def normalized(value):
    return '미산출' if value is None else Decimal(str(value))


def verify(connection):
    import httpx
    from PIL import Image,ImageDraw
    import pymupdf
    base,child,scenario=(os.environ[k] for k in ('SCENARIO_BASE','SCENARIO_CHILD','REPORT_SCENARIO'))
    def plan(key):
        return connection.execute(text('SELECT forecast_execution_id,result_snapshot FROM plan_execution WHERE execution_id=:id'),
                                  {'id':key}).mappings().one()
    parent,changed=plan(base),plan(child)
    f=connection.execute(text('SELECT input_snapshot,result FROM forecast_run WHERE execution_id=:id'),
                         {'id':parent['forecast_execution_id']}).mappings().one()
    ext=connection.execute(text('SELECT snapshot FROM public.external_scenario WHERE dataset_id=:d AND id=:id'),
                           {'d':scope,'id':scenario}).scalar_one()
    scenarios = {'external': ext, 'combined': ext}
    if other := os.getenv('REPORT_OTHER_SCENARIO'):
        scenarios['external-other'] = connection.execute(text(
            'SELECT snapshot FROM public.external_scenario WHERE dataset_id=:d AND id=:id'),
            {'d':scope,'id':other}).scalar_one()
    api=os.getenv('SCENARIO_API','http://127.0.0.1:18125')
    def get(route):
        response=httpx.get(api+route,params={'dataset_id':scope},timeout=20)
        response.raise_for_status()
        return response.json()
    assert get('/forecasts/'+str(parent['forecast_execution_id']))['result']==f['result']
    for key,record in [(base,parent),(child,changed)]:
        assert get('/plan-executions/'+key)['result_snapshot']==record['result_snapshot']
    for kind,record in scenarios.items():
        key=other if kind=='external-other' else scenario
        detail=get('/external-scenarios/'+key)
        assert all(detail[field]==value for field,value in record.items())
    for kind in dict.fromkeys(['forecast','base','whatif',*scenarios]):
        w=load_workbook(out/(kind+'.xlsx'))
        def compare(sheet,expected):
            actual=list(w[sheet].values)[1:]
            assert len(actual)==len(expected),(kind,sheet,len(actual),len(expected))
            for a,b in zip(actual,expected):
                assert tuple(Decimal(str(v)) if isinstance(v,(float,int)) else v for v in a)==tuple(b),(kind,sheet,a,b)
        summary = dict(list(w['핵심 요약'].values)[1:])
        sources = dict(list(w['실행 출처'].values)[1:])
        if kind in ('forecast','combined'):
            assert sources['예측 실행']==str(parent['forecast_execution_id'])
            compare('과거 실적',[(x['product_id'],x['period'],normalized(x['demand_qty']),x['unit']) for x in f['input_snapshot']['rows']])
            compare('월별 예측',[(x['product_id'],x['target_month'],*[normalized(x[k]) for k in ('p50','p80','p90')],next(y['unit'] for y in f['input_snapshot']['rows'] if y['product_id']==x['product_id']),x['p50_method']) for x in f['result']['forecasts']])
            assert w['실적과 예측 추이']._charts
        if kind in ('base','combined','whatif'):
            runs=[('',parent)]
            if kind!='base': runs.append(('변경 ',changed))
            assert sources['계획 실행']==base
            if kind!='base': assert sources['변경 계획 실행']==child
            statuses={'UNVERIFIED':'확인 필요','INFEASIBLE':'실행 불가','FEASIBLE':'실행 가능'}
            for prefix,run in runs:
                result=run['result_snapshot']
                for candidate in result['plans']:
                    assert summary[prefix+candidate['label']]==statuses[candidate['feasibility']]
                compare(prefix+'생산량',[(p['label'],x['product_id'],x['period'],normalized(x['production_qty']),x['unit'])
                                         for p in result['plans'] for x in p['production']])
                compare(prefix+'자재',[(x['plan_id'],x['material_id'],x['period'],*[normalized(x[k]) for k in ('required_qty','available_qty','shortage_qty')],x['unit'])
                                      for x in result['material_requirements']])
        if kind in scenarios:
            comparison=scenarios[kind]
            assert sources['비교 ID']==(os.environ['REPORT_OTHER_SCENARIO'] if kind=='external-other' else scenario)
            assert summary['금액 차이 (원)']==normalized(comparison['delta'])
            for row,expected in zip(list(w['외부 금액 비교'].values)[1:],comparison['rows'],strict=True):
                assert row[0]==expected['material']
                assert [normalized(v) if v!='미산출' else v for v in row[3:8]] == [
                    normalized(v) for v in [*expected['quantities'],*expected['amounts'],expected['delta']]]
        assert all(c.data_type!='f' for ws in w for row in ws for c in row)
        w.close()
        for stem in (kind,kind+'-summary'):
            folder=out/(stem+'-pages')
            folder.mkdir(exist_ok=True)
            with pymupdf.open(out/(stem+'.pdf')) as doc:
                frames=[]
                text_pages=[]
                for i,page in enumerate(doc,1):
                    pix=page.get_pixmap()
                    pix.save(folder/f'{i:03}.png')
                    words=page.get_text('words')
                    assert words and all(page.rect.contains(pymupdf.Rect(word[:4])) for word in words),(kind,i)
                    content=page.get_text()
                    assert '페이지' in content and '\ufffd' not in content and '충파모' in content,(kind,i)
                    text_pages.append(content)
                    thumb=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
                    thumb.thumbnail((107,152));frames.append(thumb)
                all_text=' '.join(' '.join(text_pages).split())
                if stem==kind:
                    assert '핵심 요약' in all_text and '실행 출처' in all_text
                else:
                    assert '상세보고서' in all_text and str(parent['forecast_execution_id']) not in all_text
                    if kind in ('forecast','combined'):
                        item=f['result']['forecasts'][0]
                        for value in (item['product_id'], item['target_month'], format(Decimal(item['p50']),',f')):
                            assert value in all_text,(stem,value)
                    if kind in ('base','combined','whatif'):
                        for row in parent['result_snapshot']['plans']:
                            assert statuses[row['feasibility']] in all_text
                        example=parent['result_snapshot']['plans'][0]['production']
                        amount=sum(Decimal(x['production_qty']) for x in example if x['unit']==example[0]['unit'])
                        assert format(amount,',f') in all_text and example[0]['unit'] in all_text
                    if kind in ('whatif','combined'):
                        for row in changed['result_snapshot']['plans']:
                            assert statuses[row['feasibility']] in all_text
                        assert '수요 배수' in all_text and '구매 필요량 변화' in all_text
                if kind in scenarios: assert f"{int(scenarios[kind]['delta']):,}" in all_text
                sheet=Image.new('RGB',(110*8,170*((len(frames)+7)//8)),'#d7dce3')
                draw=ImageDraw.Draw(sheet)
                for j,frame in enumerate(frames):
                    x,y=j%8*110,j//8*170
                    sheet.paste(frame,(x,y));draw.text((x,y+151),str(j+1),fill='black')
                sheet.save(out/(stem+'-contact.png'))
                print(stem,'pages',len(doc),'Excel rows and PDF bounds verified')


with db.connect() as connection:
    state = fingerprint(connection)
    before = out/'source-fingerprint.json'
    out.mkdir(parents=True,exist_ok=True)
    if sys.argv[1]=='before':
        before.write_text(json.dumps(state),encoding='utf8')
    else:
        assert state==json.loads(before.read_text(encoding='utf8')), 'Stored sources changed'
        verify(connection)

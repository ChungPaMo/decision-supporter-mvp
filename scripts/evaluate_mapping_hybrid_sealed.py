"""Build one sealed independent panel and evaluate a previously fixed hybrid policy."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from random import Random

import joblib

from evaluate_mapping_hold_reset import panel_columns, prep_independent, read_frozen
from evaluate_mapping_low_cost_hybrid import (ART, BASE, METHODS, apply_backfill, call_frozen, frozen_batch,
                                             independent_rows, split)
from evaluate_mapping_hybrid_v2 import job_for, keep_on_hold
from evaluate_mapping_solar_study import solar_job
from mapping_classifier_corpus import DIRECT, run_range
from mapping_generalization_model_data import convert, frozen_reference
from mapping_generalization_data import freeze
from mapping_generalization_model_panel import make_panel, panel, panel_c, panel_d, panel_e, panel_f
from mapping_hold_final_panel import render
from mapping_hold_reset_data import marks
from mapping_hybrid_local import model_inputs, priority, probabilities, route_docs, summary
from mapping_research_data import sha
from mapping_solar_study_budget import OUT, read_json, store_new
from mapping_solar_study_panel import parse_fields, sample_rows
from mapping_hold_resume_confirmation import sha_file


FINAL = ART/'sealed-final'
MANIFEST = FINAL/'independent-i.json'
BOOKS = FINAL/'workbooks'

PANELS = (
    ('coil-slitting','bom','Coil slitting consumption card',
     'bom_id|재단 조합 관리번호;bom_version|전개 유효 차수;product_id|절단 출고재;component_id|인입 모코일;qty_per|출고재 단위당 투입량;unit|인입재 계량기준;line_no|절단 명세 순서',
     'base_qty|정상 절단 Lot 기준;valid_from|작업표 사용 개시;!overseer|절단 현장 책임자;~batch|전체 라인 투입 누계;!mandrel|장착 축 식별'),
    ('circuit-rework','bom','Circuit rework inclusion schedule',
     'bom_id|Work instruction composition reference;bom_version|Engineering issue suffix;product_id|Reworked assembly identifier;component_id|Retrofitted material identifier;qty_per|Pieces drawn per rework;unit|Pickup denomination;valid_from|Engineering effectivity starts',
     'valid_to|Authorization use through;line_no|Consumption entry number;!inspector|Inspector badge;~step|Rework hierarchy level;!ticket|Incident trace identifier'),
    ('lining-laminate','bom','Lining stack standard laminate bill',
     'bom_id|적층 배합 문서 참조;bom_version|공정지시 변경본;product_id|완성 라이닝 번호;component_id|적층 투입물 코드;qty_per|라이닝 장당 차감수;unit|투입 재료 차감단위;base_qty|정격 묶음 생산수',
     'line_no|배합 항목 위치;scrap_rate|투입 후 소실 분율;!supervisor|표준서 검토 금형반장;~total|공정 전체 투입량;!roll|설비 롤 일련번호'),
    ('bonding-set','bom','Adhesive bonding operation debit sheet',
     'bom_id|Standard layup debit sheet key;bom_version|Bill-approved issue;product_id|Formed panel outcome code;component_id|Bonding constituent material;qty_per|Adhesive draw for one panel;unit|Adhesive measure;line_no|Bill debit ordinal',
     'base_qty|Number of panels per rated run;valid_to|Bill expires on;!approver|Release reviewer identity;~step|Relative subassembly depth;!outlet|Vent line equipment'),
    ('catalyst-charge','bom','Catalyst charge composition manifest',
     'bom_id|촉매 충진표 원본 키;product_id|완성 충진 모듈;component_id|교체 충진 구성재;bom_version|충진표 개정 리비전;qty_per|모듈 한 벌 투입량;unit|구성재 계량방식;valid_to|충진 기준 종료',
     'base_qty|표준 처리 모듈 수;scrap_rate|투입 손실 계수;!dispatcher|작업 배정자 키;~line|열 단위 적층 참조값;!chamber|사용 챔버 번호'),
    ('assay-shelf','inventory','Sample material count by assay shelf',
     'item_id|분석대 보관 자재 번호;as_of_date|대조 장부 기준 일자;on_hand_qty|선반 물리 계수;allocated_qty|로트 예약으로 확약;available_qty|예약 제외 인계 가능 수;unit|선반 수불 단위',
     '!analyst|분석 담당자 참조;!cabinet|선반 관리 번호;~packages|포장별 단위로 환산된 잔량;!target|다음 검사 필요량;!charge|분석 위탁 비용'),
    ('buffer-lockers','inventory','Line buffer locker stock snapshot',
     'item_id|Material counted in cage;as_of_date|Locker closing day;on_hand_qty|Piece count physically present;allocated_qty|Committed to the released jobs;available_qty|Balance free of known commitments;unit|Stock take measure',
     '!handler|Shift clerk reference;!locker|Controlled locker number;~shift|Change in pieces across shifts;!value|Accounting receivables;!planned|Buffer schedule quantity'),
    ('cleaning-returns','inventory','Container returns sort station balance',
     'item_id|회수분 자재 식별;as_of_date|반납함 실사 일자;on_hand_qty|정리 전후 실보유 수량;allocated_qty|확정 세척 작업 배당량;available_qty|확정 배당 빼고 사용 가능 수;unit|실사 기준 호칭',
     '!vendor|회수업체 번호;!sorter|선별 담당 코드;~sum|일자 전체 누적 입고;!charge|회수 책임액;!next|차주 회수 예상량'),
    ('in-process-totes','inventory','Replenishment totes current balance review',
     'item_id|Counted component key;as_of_date|Stock check effective day;on_hand_qty|Scanned on location quantity;allocated_qty|Pieces picked for confirmed jobs;available_qty|Units eligible for another picked job;unit|Count denomination',
     '!warehouse|Named station code;!carrier|Carrier company key;~ratio|Concentration per bag;!forecast|Projected replenishment count;!charge|Unit purchase price'),
    ('service-hub','inventory','Service center despatchable parts audit',
     'item_id|서비스 재고 부속 번호;as_of_date|서비스센터 장부 시점;on_hand_qty|출고 창구 실보유 수;allocated_qty|정비 티켓 확정 회수;available_qty|추가 정비에 내줄 수 있는 수;unit|창구 불출 단위',
     '!ticket|서비스 티켓 번호;!assignee|정비 기사 연락 식별;~open|일별 합산 투입량;!fees|정비 비용 합계;!forecast|다음 작업 예약 예상'),
)


def sealed_panel():
    if MANIFEST.exists():
        saved=read_frozen(MANIFEST)
        if any(sha_file(BOOKS/d['file'])!=d['source_sha256'] for d in saved['data']):
            raise ValueError('Sealed workbook changed')
        return saved
    BOOKS.mkdir(parents=True,exist_ok=True)
    entries=[]
    for family_index,(family,scope,title,must,optional) in enumerate(PANELS):
        for v,pair in enumerate(combinations(parse_fields(optional),2)):
            spec=parse_fields(must)+list(pair)
            seed=45011+family_index*43+v
            Random(seed).shuffle(spec)
            rows=list(sample_rows(spec,seed))
            headers=[text for _,text in spec]
            first,head=2+family_index%4,8+v%3
            coords={'sheet':('Approved bill','Count ticket')[scope=='inventory'],
                    'first_col':first,'last_col':first+len(headers)-1,'header_row':head,
                    'data_start_row':head+1,'data_end_row':head+len(rows)}
            name=f'{family}-{v+1:02}'
            source=BOOKS/(name+'.xlsx')
            if source.exists():
                raise ValueError('A partial independent freeze already exists')
            render(source,title,family_index,v,headers,rows,coords)
            digest=sha_file(source)
            view,error=run_range(source.name,source.read_bytes(),digest,coords,[title])
            if not view or [c['header'] for c in view['columns']]!=headers:
                raise ValueError((name,error))
            gold=[]
            for column,(role,header) in enumerate(spec,first):
                state,target,meaning=marks(role,scope)
                gold.append({'col':column,'header':header,'state':state,'target':target,'role':meaning})
            entries.append({'family':name,'source_family':family,'scope':scope,'file':source.name,
                            'source_sha256':digest,'view':view,'coords':coords,'gold':gold})
    count=sum(c['state']==DIRECT for x in entries for c in x['gold'])
    if count<500 or len(entries)!=len({r['source_sha256'] for r in entries}):
        raise ValueError('Independent panel lacks sufficient distinct direct columns')
    freeze(entries, MANIFEST)
    return read_frozen(MANIFEST)


def features():
    history=make_panel()+make_panel('validation')+panel_c()['data']+panel_d()['data']
    history+=panel_e()['data']+panel_f()['data']+panel()['data']+independent_rows()[0]['data']
    saved=sealed_panel()
    if not (FINAL/'i-features.joblib').exists():
        prep_independent('i',panel=saved['data'],output=FINAL,earlier=history)
    print('Sealed',saved['sha256'],Counter(c['state'] for d in saved['data'] for c in d['gold']))


def independent_setup():
    locked=read_json(ART/'h-v2.json')
    policy={'h_result_sha256':sha_file(ART/'h-v2.json'),'gate_sha256':sha_file(ART/'routing-gate.joblib'),
            'method':locked['policy'],'prompt':locked['selected_prompt'],'code_sha256':sha_file(Path(__file__))}
    path=ART/'selected-policy.json'
    if not path.exists():
        store_new(path,policy)
    if read_json(path)!=policy:
        raise ValueError('The policy decision changed')
    saved=sealed_panel()
    ref, old, older=frozen_reference()
    scene=joblib.load(FINAL/'i-features.joblib')
    rows=convert(panel_columns(saved['data'],scene,'sealed-I'),ref,old,older,saved['data'])
    picks,ranked,elapsed=model_inputs(rows)
    risk=probabilities(joblib.load(ART/'routing-gate.joblib'),rows,picks,ranked)
    method,cap=policy['method'].split(':')
    info=list(priority(rows,picks,risk,METHODS[method]))
    groups=split(rows)
    targets=route_docs(rows,info,float(cap))
    source={d['family']:d for d in saved['data']}
    jobs=[]
    for name,indexes in groups.items():
        _,wire,allowed,vocab=solar_job(source[name],[(rows[i],None,[]) for i in indexes],'pro-D')
        jobs.append((name,'pro-only',wire,allowed,vocab))
        if name in targets:
            jobs.append((name,'hybrid',*job_for(source[name],rows,indexes,targets[name],info,policy['prompt'])))
    return saved,policy,rows,groups,targets,info,picks,elapsed,jobs


def prepare_plan(run):
    saved,policy,rows,groups,targets,info,picks,elapsed,jobs=independent_setup()
    original=frozen_batch('I',jobs)
    if Decimal(original['maximum_uncached_usd'])>Decimal('2'):
        raise ValueError('Independent comparison exceeds its reserved budget')
    details={key:value for key,value in original.items() if key!='sha256'}
    details.update(independent_manifest_sha256=saved['sha256'],policy=policy,
                   prompt_and_merge_sha256=sha_file(Path(__file__).with_name('evaluate_mapping_hybrid_v2.py')))
    plan=details | {'sha256':sha(details)}
    if not run:
        store_new(ART/'live-plan-I.json',plan)
        print({'requests':len(jobs),'upper_usd':plan['maximum_uncached_usd'],'sha':plan['sha256'],
               'independent':saved['sha256']})
        return
    responses=call_frozen(plan,jobs)
    per=defaultdict(dict)
    errors=Counter()
    for document,method,values,issues in responses:
        per[method][document]=values
        errors.update(issues)
    pro=[(None,False,False,1.) for _ in rows]
    combined={'hybrid':keep_on_hold(rows,groups,targets,info,per['hybrid'],baseline=picks[BASE]),
              'pro-only':apply_backfill(rows,groups,groups,pro,per['pro-only'],baseline=picks[BASE]),
              'local-policy':apply_backfill(rows,groups,{},info,{},baseline=picks[BASE]),
              'catboost':summary(rows,picks[BASE],picks[BASE])}
    result={'panel':saved['sha256'],'policy':policy,'metrics':combined,'contract_issues':dict(errors),'seconds_local':elapsed}
    store_new(ART/'i-independent.json',result)
    print({k:(v['correct'],v['recommendations']-v['correct'],v['hold'],v.get('api_documents')) for k,v in combined.items()})


def main():
    cli=ArgumentParser(description=__doc__)
    cli.add_argument('action',choices=('freeze','prepare','plan','run'))
    option=cli.parse_args().action
    if option=='freeze':
        saved=sealed_panel()
        print('Sealed',saved['sha256'],len(saved['data']))
    elif option=='prepare':
        features()
    else:
        prepare_plan(option=='run')


if __name__=='__main__':
    main()

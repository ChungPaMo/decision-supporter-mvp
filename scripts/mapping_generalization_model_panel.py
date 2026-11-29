"""Author and freeze a new workflow-family test panel before selecting models."""
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from random import Random

from evaluate_mapping_hold_reset import prep_independent, read_frozen
from mapping_classifier_corpus import run_range, DIRECT
from mapping_generalization_data import freeze
from mapping_hold_final_panel import panel as panel_f, render
from mapping_hold_optimize_data import final_panel as panel_e
from mapping_hold_reset_data import make_panel, marks
from mapping_hold_resume_confirmation import panel as panel_d
from mapping_hold_resume_data import frozen_panel as panel_c


OUT=Path('.artifacts/mapping-research/column-generalization-training-20261126')
PANELS=OUT/'panel-g.json'
FAMILIES=(
    ('repair-release','bom','Rework release with effective dates','bom_id bom_version product_id component_id valid_from valid_to','line_no unit !operator !engineer !work_order !locator'),
    ('pilot-run','bom','Prototype material balance and scrap log','product_id component_id base_qty qty_per scrap_rate unit','bom_id valid_from !operator !trial !cost ~yield'),
    ('bulk-issue','bom','Intermediate goods consumption transaction','product_id component_id qty_per unit line_no','base_qty valid_to !transfer !buyer !material_label ~linear_unit'),
    ('maintenance-tree','bom','Repair assembly with indented replacement parts','bom_id product_id component_id bom_version unit ~level ~nested_qty','valid_from line_no !technician !serial !contract !location'),
    ('parts-substitute','bom','Parts substitution control packet','bom_id product_id component_id qty_per valid_to unit','base_qty bom_version !alternate !inspector !qualification !release'),
    ('precision-output','bom','Production output and reference weight worksheet','bom_id bom_version product_id component_id base_qty qty_per','line_no valid_from !calibration !sampler !supplier ~linear_unit'),
    ('lot-expiry','inventory','Count at shelf grouped by consignment','item_id on_hand_qty available_qty as_of_date unit','allocated_qty !lot !inspector !expiry !vendor !inspection'),
    ('two-person-count','inventory','Custody handover with count and release','item_id on_hand_qty allocated_qty available_qty as_of_date','unit !issuer !checker !transfer !recount !station'),
    ('external-warehouse','inventory','Offsite consignment reconciliation','item_id on_hand_qty allocated_qty available_qty unit','as_of_date !owner !driver !customer !assignment !eta'),
    ('night-ledger','inventory','Shift close eligibility ledger','item_id on_hand_qty available_qty as_of_date unit','allocated_qty !planner !previous_book !cycle !reserved_next !worksite'),
    ('returns-isolation','inventory','Returns storage and inspection holds','item_id on_hand_qty allocated_qty as_of_date unit','available_qty !return_doc !customer !cash !condition !expected_arrival'),
    ('serial-audit','inventory','Audit of pack stock and condition','item_id on_hand_qty allocated_qty available_qty as_of_date','unit !serial !audit_by !rack !reorder_point ~linear_unit'),
)
LABELS={
    'product_id':('출고 생산품 관리 코드','Article obtained from assembly','finished good 관리 키'),
    'component_id':('하부 사용 품번','Code of consumed item','실제 투입 Component key'),
    'bom_id':('부품 소요표 문서번호','Reference of constituent schedule','BOM 원본 기준표 key'),
    'bom_version':('부품 명세 리비전 식별','Bill-of-materials edition marker','구성표 revision index'),
    'base_qty':('기준 생산 묶음 수량','Reference amount of assembly output','표준 Lot output 수량'),
    'qty_per':('기준 생산량당 불출 수량','Material charged per parent standard','당 투입 Input qty'),
    'unit':('자재 재고 단위 표시','UoM of part charged or stored','품목 Stock UOM'),
    'valid_from':('사용 적용 개시 기준','Authorization commences on','유효 from date'),
    'valid_to':('종료 적용 한계일','Authorization ceases on','유효 until date'),
    'line_no':('소요 명세 자동 일련번호','Constituent entry ordinal','BOM 행 번호'),
    'scrap_rate':('불용 발생 몫 소수','Ratio scrapped in withdrawal','불량 Scrap share 소수'),
    'item_id':('실사 대상 재고 식별 번호','Inventory-tracked stock object identifier','재고 Stock 식별값'),
    'on_hand_qty':('실제 보유 실측 수량','Stock physically located on count date','현물 Qty on hand'),
    'allocated_qty':('불출 배정 실물량','Currently pledged count balance','출고 Allocation qty'),
    'available_qty':('현재 가용 출고 가능량','Remaining usable stock after pledges','가용 Available units'),
    'as_of_date':('실측 장부 대조 기준일','Effective stock count observation date','실사 snapshot 날짜'),
    '~yield':('양품 성공 비율','Proportion retained after issue','합격 Yield fraction'),
    '~linear_unit':('선형 자재 사용 단위','Material length measurement unit','선형 Length 단위'),
    '~level':('모듈 재귀 단계','Recursive breakdown level','하위 Tree 깊이'),
    '~nested_qty':('다단계 하위 일괄 투입량','Issue quantity inside section','계층 Block 합산량'),
}
PEOPLE={'operator','engineer','technician','inspector','sampler','issuer','checker','owner','driver','planner','audit_by'}
MONEY={'cash','cost'}
QUANTITY={'recount','previous_book','reserved_next','reorder_point','calibration'}
DATES={'expiry','eta','expected_arrival'}


def label(role,mode,word,hide):
    if hide==role:
        return ('관리 대상 키','Reference identifier for review','식별 Reference')[mode%3]
    if role.startswith('!'):
        token=role[1:].replace('_',' ')
        return f'{token.title()} '+('처리 번호' if mode%2 else 'reference')
    base=LABELS[role][mode%3]
    return base if mode in (2,3,5) else base+' — '+word


def workbook_rows(seed,roles,depth):
    rng=Random(619922+7799*seed)
    key_words=rng.sample(range(10100,98000),40)
    balances=[rng.randrange(200,5600) for _ in range(16)]
    for step,verified in enumerate(balances):
        group=(step+seed%2)//(4+seed%3)
        parent=key_words[group]
        reserved=rng.randrange(0,verified+1)
        day=date(2041,1,1)+timedelta(days=7*(group+seed))
        ratio=rng.randint(4,113)/1000
        qty=rng.randint(2,8401)/100
        code=f'M{key_words[12+step]}-X'
        values={'bom_id':f'F{parent}-7','bom_version':f'V{group+9}-2','product_id':f'C{parent}-X','component_id':code,
                'base_qty':12+parent%63,'qty_per':qty,'unit':('kg','g','EA','t')[seed%4],
                'valid_from':day,'valid_to':day+timedelta(days=360),'line_no':(step%(4+seed%3)+1)*10,
                'scrap_rate':ratio,'item_id':code,'on_hand_qty':verified,'allocated_qty':reserved,
                'available_qty':verified-reserved,'as_of_date':date(2042,seed%12+1,20),'~yield':1-ratio,
                '~linear_unit':'m','~level':('.1','..2','...3')[step%depth],'~nested_qty':qty}
        for role in roles:
            if not role.startswith('!'):
                continue
            token=role[1:]
            if token in MONEY:
                value=round(78*qty,2)
            elif token in QUANTITY:
                value=verified+step*30
            elif token in DATES:
                value=day+timedelta(days=10+step)
            elif token in ('condition','material_label','qualification'):
                value='released sample '+str(step%5)
            else:
                # Non-item identifiers intentionally share the encoding of actual item IDs.
                value=f'M{key_words[28+(step+len(token))%(5 if token in PEOPLE else 10)]}-X'
            values[role]=value
        yield [values[k] for k in roles]


def panel():
    books=OUT/'g-workbooks'
    books.mkdir(parents=True,exist_ok=True)
    if PANELS.exists():
        saved=read_frozen(PANELS)
        for d in saved['data']:
            if sha256((books/d['file']).read_bytes()).hexdigest()!=d['source_sha256']:
                raise ValueError('Independent workbook changed')
        return saved
    documents=[]
    for n,(family,scope,title,required,optional) in enumerate(FAMILIES):
        variants=list(combinations(optional.split(),2))
        for i in range(9):
            roles=required.split()+list(variants[(7*i+n)%len(variants)])
            sparse=i==3
            if sparse:
                remove={'bom_id','base_qty','valid_to'} if scope=='bom' else {'as_of_date','allocated_qty'}
                roles=[k for k in roles if k not in remove]
            hidden=('component_id' if scope=='bom' else 'item_id') if i==5 else None
            text=[label(k,i,title.split()[0],hidden) for k in roles]
            first=3+(n%4); head=7+(i%4); count=13+(i%4)
            area={'sheet':('Released data','Count summary','Issue lines')[n%3], 'first_col':first,'last_col':first+len(roles)-1,
                  'header_row':head,'data_start_row':head+1,'data_end_row':head+count}
            stem=f'{family}-{i+1:02}'
            path=books/(stem+'.xlsx')
            if not path.exists():
                rows=list(workbook_rows(41+9*n+i,roles,3))[:count]
                render(path,title,n,i,text,rows,area)
            data=path.read_bytes()
            digest=sha256(data).hexdigest()
            view,error=run_range(path.name,data,digest,area,[] if sparse else [title])
            if not view or [v['header'] for v in view['columns']]!=text:
                raise ValueError((path.name,error))
            truth=[]
            for col,(role,head_text) in enumerate(zip(roles,text,strict=True),first):
                state,target,business=marks(role,scope)
                truth.append({'col':col,'header':head_text,'state':state,'target':target,'role':business})
            documents.append({'family':stem,'source_family':family,'scope':scope,'file':path.name,'source_sha256':digest,
                              'view':view,'gold':truth,'scenario':'sparse' if sparse else 'ambiguous' if hidden else 'ordinary'})
    signatures={(d['scope'],tuple(sorted(g['role'] for g in d['gold']))) for d in documents}
    if len(signatures)!=len(documents) or sum(g['state']==DIRECT for d in documents for g in d['gold'])<500:
        raise ValueError('Too few distinct independent role layouts')
    freeze(documents,PANELS)
    return read_frozen(PANELS)


def prepare():
    saved=panel()
    old=make_panel()+make_panel('validation')+panel_c()['data']+panel_d()['data']+panel_e()['data']+panel_f()['data']
    print('Frozen G',saved['sha256'],len(saved['data']),Counter(g['state'] for d in saved['data'] for g in d['gold']),flush=True)
    if not (OUT/'g-features.joblib').exists():
        prep_independent('g',panel=saved['data'],output=OUT,earlier=old)


if __name__=='__main__':
    prepare()

"""Build a frozen family-held-out benchmark from original workbook workflow structures."""
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from random import Random

from openpyxl import Workbook

from evaluate_mapping_hold_reset import prep_independent, read_frozen
from mapping_classifier_corpus import run_range, DIRECT
from mapping_generalization_data import freeze
from mapping_hold_reset_data import make_panel, marks
from mapping_hold_optimize_data import final_panel as previous_panel
from mapping_hold_resume_confirmation import panel as panel_d
from mapping_hold_resume_data import frozen_panel as panel_c


OUT = Path('.artifacts/mapping-research/hold-final-20261126')
MANIFEST = OUT/'independent-panel.json'
# Family semantics are declared before model selection. Each variant adds and
# removes business roles rather than reordering an unchanged set of columns.
FAMILIES = (
    ('routing-kit','bom','Prepared kitting issue','product_id component_id qty_per base_qty unit','bom_id line_no !assembler !pick_list !staging_bin ~linear_unit'),
    ('mix-formula','bom','Mixing specification','bom_id product_id component_id qty_per scrap_rate','bom_version unit !formulator !plant !assay ~yield'),
    ('release-window','bom','Issue authorization intervals','bom_id product_id component_id valid_from valid_to','bom_version qty_per !signed_by !change_order !release_note unit'),
    ('subtree-supply','bom','Indented subassembly requirements','product_id component_id unit bom_version bom_id ~level ~nested_qty','valid_from valid_to !clerk !location !routing_sheet ~subline'),
    ('line-variance','bom','Issue quantities and rejects','product_id component_id line_no qty_per scrap_rate','base_qty unit !reviewer !reject_ticket !station ~yield'),
    ('tolerance-card','bom','Component dimensional worksheet','bom_id component_id qty_per unit base_qty ~linear_unit','product_id valid_to !inspector !drawing !destination !conversion_factor'),
    ('cycle-variance','inventory','Count reconciliation by zone','item_id on_hand_qty allocated_qty available_qty as_of_date','unit !counted_by !cycle_ticket !rack !previous_count !variance'),
    ('reserved-custody','inventory','Custody and stock commitments','item_id on_hand_qty allocated_qty as_of_date unit','available_qty !keeper !customer !issue_doc !supplier_sku ~projection'),
    ('quarantine','inventory','Restricted inventory check','item_id on_hand_qty available_qty as_of_date unit','allocated_qty !inspector !receipt_date !quality_ticket !reason !blocked_supply'),
    ('remote-stores','inventory','Interplant count and dispatch','item_id on_hand_qty allocated_qty available_qty unit','as_of_date !receiving_agent !plant !transfer_doc !shipment_qty !dock_date'),
    ('valuation-bridge','inventory','Fiscal stock balance reconciliation','item_id on_hand_qty as_of_date available_qty allocated_qty','unit !accountant !currency_value !purchaser !order !closing_book'),
    ('lot-round','inventory','Shelf audit with measured stock','item_id on_hand_qty as_of_date unit allocated_qty','available_qty !operator !warehouse !lot_record !due_receipt ~linear_unit'),
)

HEADERS = {
 'bom_id':('구성 기준서 키','Master composition reference','제조 명세 관리번호'),
 'product_id':('생산 대상 품번','Output article identifier','상위 품목 SKU'),
 'component_id':('하위 소모품 식별코드','Consumed component article no','투입 part 번호'),
 'qty_per':('기준 단위당 자재 사용량','Net component draw per standard output','기준당 Material 소요량'),
 'base_qty':('기준 산출 수량','Standard production batch output qty','Output 기준 수량'),
 'unit':('자재 수량 계량 단위','Inventory quantity unit of measure','소모품 U/M 단위'),
 'bom_version':('구성표 개정 판본','Released formula revision','명세 version 번호'),
 'valid_from':('적용 효력 시작일','First effective date','적용 start 일자'),
 'valid_to':('효력 종료 기준일','Expiration date of release','적용 end 일자'),
 'line_no':('구성 명세 항번','Sequential component entry number','명세 line 순번'),
 'scrap_rate':('폐기 손실 비율','Fraction of components discarded','자재 loss 비율'),
 'item_id':('재고 품목 지정코드','Inventory article identifier','창고 재고 item ID'),
 'on_hand_qty':('실물 실사 재고량','Quantity physically held at count','실사 on-hand 수량'),
 'allocated_qty':('지정 출고 예약 수량','Allocated physical stock for issues','출고 reserved 재고'),
 'available_qty':('출고 가능 잔량','Stock free for withdrawal','현재 available 수량'),
 'as_of_date':('재고 실사 기준일','Date of physical count','재고 count 기준일'),
 '~linear_unit':('길이 기준 자재 단위','Length-denominated stock measure unit','자재 linear 단위'),
 '~yield':('양품 산출율','Proportion of accepted output','생산 yield 비율'),
 '~projection':('입고 이후 예상 예약량','Projected stock commitment after arrivals','예약 forecast 수량'),
 '~level':('조립 트리 레벨','Component indent depth','중첩 BOM 수준'),
 '~nested_qty':('하위 노드 누적량','Quantity under nested branch','계층 branch 누계'),
 '~subline':('노드 내부 소순번','Local position within subassembly','하위 node 소순번'),
}
PEOPLE = {'assembler','formulator','signed_by','clerk','reviewer','inspector','counted_by','keeper',
          'receiving_agent','accountant','operator'}
NON_HEADERS = {
 'assembler':('조립 담당자 번호','Assembly worker key'), 'formulator':('배합 작성자 코드','Formula author reference'),
 'signed_by':('승인 책임자 사번','Release controller ID'), 'clerk':('자재 기록 담당자','Materials registrar identifier'),
 'reviewer':('검토자 식별번호','Reviewer badge code'), 'inspector':('검사 작업자 식별코드','Inspector personnel code'),
 'counted_by':('실사 담당자 사번','Enumerator login key'), 'keeper':('재고 인수 담당자 번호','Custodian identifier'),
 'receiving_agent':('입고 처리 담당자 코드','Receiving handler login'), 'accountant':('마감 작성자 사번','Balance preparer ID'),
 'operator':('현장 작업자 코드','Counting operator badge'), 'rack':('랙 위치 식별자','Rack position number'),
 'location':('출고 위치 코드','Location reference'), 'staging_bin':('적치 칸 코드','Staging bin identifier'),
 'warehouse':('창고 구역 식별번호','Warehousing zone key'), 'plant':('사업장 코드','Plant site code'),
 'supplier_sku':('공급업체 관리품번','Supplier reference code'), 'customer':('고객사 코드','Customer account code'),
 'purchaser':('매입처 식별번호','Purchasing counterparty account'),
 'pick_list':('피킹 전표 식별번호','Pick list reference'), 'change_order':('변경지시서 번호','Change order ID'),
 'reject_ticket':('불량 전표 번호','Rejection transaction code'), 'routing_sheet':('작업 경로서 ID','Routing sheet reference'),
 'drawing':('도면 번호','Mechanical drawing identifier'), 'quality_ticket':('품질 사건 번호','Quality case ticket'),
 'transfer_doc':('이동 전표 번호','Transfer voucher code'), 'issue_doc':('불출 전표 번호','Issue voucher code'),
 'cycle_ticket':('실사 작업표 번호','Cycle activity ticket'), 'lot_record':('창고 로트 추적 ID','Warehouse lot tracer'),
 'order':('발주 문서 번호','Purchase transaction number'), 'station':('공정 스테이션 코드','Workstation key'),
 'destination':('도착지 코드','Destination site key'), 'release_note':('배포 비고','Release note'), 'reason':('격리 사유','Quarantine reason'),
 'assay':('원료 시험 지표','Feedstock assay reading'), 'conversion_factor':('단위 환산 배수','Conversion scale factor'),
 'previous_count':('이전 실사량','Previous count units'), 'variance':('실사 차이','Count variance quantity'),
 'receipt_date':('입고 예정 일자','Estimated receipt date'), 'dock_date':('도크 예상 처리일','Expected dock arrival date'),
 'blocked_supply':('격리 예정 보충량','Scheduled quarantined receipts'), 'shipment_qty':('출하 지시량','Outbound shipment qty'),
 'due_receipt':('입고 예약 수량','Inbound receipts due'), 'currency_value':('장부 재고 평가액','Inventory currency valuation'),
 'closing_book':('기말 장부 수량','Closing book quantity'),
}
TAGS = ('typical','mixed-language','ambiguous-code','limited-context','value-ambiguous','identifier-decoy',
        'layout-block','mixed-language','identifier-decoy')


def name_for(role, variant, family_title, ambiguous):
    if ambiguous == role:
        return ('관리 확인번호', 'Reference key', '구분 ID')[variant % 3]
    if role.startswith('!'):
        return NON_HEADERS[role[1:]][variant % 2]
    text = HEADERS[role][variant % 3]
    # Workflow qualifiers correspond to the source family, not the dataset split.
    return text if variant in (3,4,5) else text + ' · ' + family_title.split()[0]


def observed_rows(seed, roles, size, scenario):
    rng = Random(928137+seed*7301)
    source_ids = rng.sample(range(10100,99000), 45)
    for row in range(size):
        group = row//(3+seed%4)
        key = source_ids[group]
        inventory = rng.randint(130,4200)
        reserved = rng.randrange(inventory+1)
        start = date(2036,2,1)+timedelta(days=7*group)
        rate = rng.randint(1,120)/1000
        quantity = rng.randint(3,9200)/100
        value = {'bom_id':f'W{key}-05','product_id':f'P{key}-05','component_id':f'N{source_ids[7+row]}-2',
                 'qty_per':quantity,'base_qty':10+key%78,'unit':('EA','kg','g','t')[seed%4],
                 'bom_version':f'R{group+1}-{2+seed%5}','line_no':(row%(3+seed%4)+1)*10,
                 'valid_from':start,'valid_to':start+timedelta(days=150),'scrap_rate':rate,
                 'item_id':f'N{source_ids[7+row]}-2','on_hand_qty':inventory,'allocated_qty':reserved,
                 'available_qty':inventory-reserved,'as_of_date':date(2037,1+seed%12,10),
                 '~linear_unit':'m','~yield':.99-rate,'~projection':inventory+row*4,
                 '~level':('.1','..2','...3')[row%3],'~nested_qty':quantity,'~subline':row%3+1}
        if scenario=='value-ambiguous' and row%4==0:
            value['on_hand_qty'],value['allocated_qty'],value['available_qty'] = reserved,reserved,0
        for role in roles:
            token = role[1:]
            if role.startswith('!'):
                if token in ('receipt_date','dock_date'):
                    value[role] = start+timedelta(days=10+row)
                elif token in ('assay','conversion_factor','previous_count','variance','blocked_supply','shipment_qty',
                                'due_receipt','currency_value','closing_book'):
                    value[role] = round(quantity*1.21,2) if token in ('assay','conversion_factor','currency_value') else inventory+1+row*3
                elif token in ('release_note','reason'):
                    value[role] = 'Cross-check with adjacent ledger'
                else:
                    n = 31+(row%4 if token in PEOPLE else (row+len(token))%9)
                    value[role] = f'N{source_ids[n]}-2'
        yield [value[role] for role in roles]


def render(path, title, family_number, variant, headers, rows, geometry):
    workbook = Workbook()
    workbook.active.title = 'Instructions'
    workbook.active['B2'] = title
    table = workbook.create_sheet(geometry['sheet'])
    first, last, head = (geometry[k] for k in ('first_col','last_col','header_row'))
    if variant != 3:
        table.merge_cells(start_row=2,start_column=first,end_row=2,end_column=last)
        table.cell(2,first,title)
    if family_number % 3 == 0 or variant == 6:
        table.cell(head-2,first,'Controlled record')
        table.cell(head-2,last,'Approved copies only')
    for index,label in enumerate(headers,first):
        table.cell(head,index,label)
    for row_no,line in enumerate(rows,head+1):
        for index,value in enumerate(line,first):
            cell=table.cell(row_no,index,value)
            if isinstance(value,date):
                cell.number_format='yyyy-mm-dd'
    table.cell(geometry['data_end_row']+2,first,'End of extract')
    workbook.save(path)
    workbook.close()


def panel():
    directory = OUT/'independent-workbooks-v2'
    directory.mkdir(parents=True,exist_ok=True)
    if MANIFEST.exists():
        frozen=read_frozen(MANIFEST)
        for doc in frozen['data']:
            if sha256((directory/doc['file']).read_bytes()).hexdigest()!=doc['source_sha256']:
                raise ValueError('Workbook bytes changed')
        return frozen
    docs = []
    for family_number,(family,scope,title,required,options) in enumerate(FAMILIES):
        choices = list(combinations(options.split(),2))
        for variant, scenario in enumerate(TAGS):
            seed = 9*family_number+variant
            roles = required.split()+list(choices[(variant*7+family_number)%len(choices)])
            if scenario=='limited-context':
                absent = {'product_id','base_qty','valid_from'} if scope=='bom' else {'as_of_date','allocated_qty'}
                roles = [r for r in roles[-2:]+roles[:-2] if r not in absent]
            ambiguous = ('component_id' if scope=='bom' else 'item_id') if scenario=='ambiguous-code' else None
            headers = [name_for(role,variant,title,ambiguous) for role in roles]
            data = list(observed_rows(seed,roles,12+seed%6,scenario))
            first, head = 2+family_number%4, 6+variant%4
            area = {'sheet':('Issue record','Closed ledger','Verification table')[family_number%3],
                    'header_row':head,'first_col':first,'last_col':first+len(roles)-1,
                    'data_start_row':head+1,'data_end_row':head+len(data)}
            key = family+'-'+str(variant+1).zfill(2)
            path = directory/(key+'.xlsx')
            if not path.exists():
                render(path,title,family_number,variant,headers,data,area)
            raw = path.read_bytes()
            digest = sha256(raw).hexdigest()
            view,error = run_range(path.name,raw,digest,area,[] if scenario=='limited-context' else [title])
            if view is None or [c['header'] for c in view['columns']]!=headers:
                raise ValueError((path.name,error))
            gold = []
            for point,(role,label) in enumerate(zip(roles,headers,strict=True),first):
                status,target,identity = marks(role,scope)
                gold.append({'col':point,'header':label,'state':status,'target':target,'role':identity})
            docs.append({'family':key,'source_family':family,'scenario':scenario,'scope':scope,'file':path.name,
                         'source_sha256':digest,'view':view,'gold':gold,'table':area})
    sums = Counter(g['state'] for d in docs for g in d['gold'])
    signatures = {(d['scope'],tuple(sorted(g['role'] for g in d['gold']))) for d in docs}
    if len(signatures)!=len(docs) or len(docs)<100 or sums[DIRECT]<500:
        raise ValueError('Insufficient distinct semantic form designs')
    freeze(docs,MANIFEST)
    return read_frozen(MANIFEST)


def prepare():
    frozen = panel()
    previous = make_panel()+make_panel('validation')+panel_c()['data']+panel_d()['data']+previous_panel()['data']
    print('Frozen',len(frozen['data']),frozen['sha256'],Counter(g['state'] for d in frozen['data'] for g in d['gold']),flush=True)
    if not (OUT/'unseen-features.joblib').exists():
        prep_independent('unseen',panel=frozen['data'],output=OUT,earlier=previous)


if __name__ == '__main__':
    prepare()

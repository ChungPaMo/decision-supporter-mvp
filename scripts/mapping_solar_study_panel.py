"""Author a separate synthetic XLSX panel before choosing a Solar policy."""
from collections import Counter
from datetime import date, timedelta
from itertools import combinations
from random import Random

from mapping_classifier_corpus import DIRECT, run_range
from mapping_generalization_data import freeze
from mapping_hold_final_panel import render
from mapping_hold_reset_data import marks
from mapping_solar_study_budget import OUT
from mapping_hold_resume_confirmation import sha_file
from evaluate_mapping_hold_reset import read_frozen


MANIFEST = OUT / 'independent-h.json'
BOOKS = OUT / 'h-workbooks'

# Each case comes from a workflow layout plus a distinct audited control pair.
# Fields are specified before rendering and predictions are never used to assign labels.
FAMILIES = (
    ('ceramic-cast','bom','Ceramic casting standard materials',
     'bom_id|배합 근거철;product_id|성형 취득품;component_id|주입 원재료;qty_per|표준판 1매분;unit|주입 계량;line_no|배합표 기재순',
     'scrap_rate|형틀 잔류 분율;valid_from|배합 적용 첫날;!supervisor|성형 반장 전산번호;~batch_total|교대 총 사용량;!mold|사용 형틀표'),
    ('glaze-recipe','bom','Kiln glaze composition card',
     'bom_id|Mix instruction docket;bom_version|Released recipe edition;product_id|Kiln finish item;component_id|Ingredient bin item;qty_per|Glaze debit per finished piece;unit|Debit measure',
     'base_qty|Rated full tray output;valid_to|Do not use after;!reviewer|Kiln recipe reviewer;~ratio|Raw ratio %;!charge|Firing charge tag'),
    ('fixture-kit','bom','Fixture readiness kit breakdown',
     'product_id|조립 치공구 식별;component_id|장착 부속 자번;line_no|부속 비치 순서;qty_per|장치 1조당 지급수;unit|부속 불출 척도;valid_from|준비 기준 유효시작',
     'bom_id|치공구 구성전표;valid_to|비치 종료일;!station|설치 스테이션 코드;!operator|불출 인수자 번호;~tree|설치 종속 단계'),
    ('wire-loom','bom','Harness splice build specification',
     'bom_id|Loom drawing material index;bom_version|Drawing bill change level;product_id|Built loom P-N;component_id|Splice and terminal P-N;qty_per|Issue for one loom;valid_to|Reference valid through',
     'unit|Issue denomination;line_no|Connection bill entry;!editor|Drawing author ID;~run_amount|Length debit each job run;!tool|Crimper equipment code'),
    ('packaging-set','bom','Export pack bill issue',
     'bom_id|수출포장 구비서 관리키;bom_version|포장 전개 승인 차수;product_id|출하 완성 묶음 자번;component_id|포장 투입자재 식별;qty_per|완성 묶음당 구성수;unit|투입물 기준 호칭',
     'base_qty|조립 기준 묶음 수;valid_from|포장전개 개시일;!agent|세관 대리점 키;~multilevel|하위 포장 계층;!lane|포장 배정 베이'),
    ('heat-treat','bom','Heat-treatment carrier load list',
     'bom_version|Active charge-list release;product_id|Treated article;component_id|Carrier consumable ref;qty_per|Carrier debit for one article;unit|Consumable scale;base_qty|Nominal lot articles',
     'bom_id|Standard load bill key;scrap_rate|Scale loss portion;!maintainer|Furnace maintainer ID;!work_ticket|Cycle instruction ticket;~total|Consumable issue for whole cycle'),
    ('vmi-buffer','inventory','Vendor managed buffer handover',
     'item_id|관리 대상 재고 품번;on_hand_qty|직접 계수된 보유량;allocated_qty|납품 확정으로 유보;available_qty|별도 약정 없이 출고 가능;as_of_date|계수 효력일;unit|완충재 기준 재고 단위',
     '!carrier|납품 운송사 키;!vendor|소유 거래처 참조;!cost|재고 자산 평가액;~pack|팔렛 적재 점유개수;!location|보관 랙 좌표'),
    ('quarantine-cage','inventory','Physical cage stock and permitted release',
     'item_id|Counted material ref;on_hand_qty|Cage count in full;allocated_qty|Count tied to confirmed orders;available_qty|Count free of order commitment;as_of_date|Physical count cut-off;unit|Count measure',
     '!inspector|Release approver reference;!cell|Holding cell key;!value|Blocked asset value;~interval|Two-day movement total;!remaining_inspection|Pending inspection quantity'),
    ('spares-crib','inventory','Tool room spare parts balance',
     'item_id|공구실 계수대상 자번;on_hand_qty|실지 보관 낱개 합;allocated_qty|수리용 확정 불출 대기;available_qty|현재 추가 불출 여지;as_of_date|교대 인수 계수 시점;unit|공구실 지급 체계',
     '!keeper|공구실 관리자 키;!station|수리대 위치 코드;!target|목표 재고 요구수;!ordered|다음 차수 구매 예정;~units_case|포장단위 환산수'),
    ('dock-cycle','inventory','Dock staging snapshot by stock object',
     'item_id|Merchandise stock identifier;on_hand_qty|Observed in staging;allocated_qty|Tagged to outbound shipments;available_qty|Units not tied to a shipment;as_of_date|Balance ledger date;unit|Staging count basis',
     '!bay|Door bay check key;!driver|Trailer handler badge;!expected|Expected arrivals next day;!fee|Staging service amount;~case_total|Package equivalent stock'),
    ('cleanroom-custody','inventory','Material control in cleanroom lockers',
     'item_id|클린룸 자재 대조코드;on_hand_qty|라커 안에서 확인한 총량;allocated_qty|공정 투입 확약수;available_qty|확약 차감 후 공급수;as_of_date|청정구역 봉인점검 기준일;unit|라커 수불 기본 단위',
     '!handler|점검 직원 식별값;!locker|봉인 라커 표지;!asset|라커 시설 관리키;~history|기간 누계 입고;!safety|계획 완충 목표수'),
    ('return-sorting','inventory','Return grading and resellable stock snapshot',
     'item_id|Article reference under count;on_hand_qty|Physically present at grading;allocated_qty|Already committed to dispatch;available_qty|Dispatchable balance after commitment;as_of_date|Balance effective calendar day;unit|Re-shelving count scale',
     '!customer|Returning account code;!grader|Triage clerk identifier;!value|Refund amount at grade;~ratio|Units per returned case;!receipt|RMA receipt ref'),
)


def parse_fields(spec):
    return [tuple(entry.split('|', 1)) for entry in spec.split(';')]


def sample_rows(fields, seed):
    rng = Random(seed)
    for row in range(8 + seed % 5):
        batch = row // 3
        physical = rng.randrange(25, 1996)
        committed = rng.randrange(0, physical)
        code = 'RK{:06d}'.format(100000 + (seed * 587 + row * 277) % 900000)
        period = date(2047, 1, 15) + timedelta(days=seed % 95 + batch * 10)
        result = {'bom_id':f'RK{seed+batch:06}', 'bom_version':f'R{3+batch}.{seed%4}',
                  'product_id':f'RK{seed*23+batch:06}', 'component_id':code, 'item_id':code,
                  'qty_per':rng.randrange(1, 900) / 100, 'base_qty':20 + batch * 15,
                  'scrap_rate':rng.randrange(1, 36) / 1000, 'line_no':(row%3+1)*5,
                  'on_hand_qty':physical, 'allocated_qty':committed, 'available_qty':physical-committed,
                  'unit':('EA', 'kg', 'g')[seed%3], 'as_of_date':period, 'valid_from':period,
                  'valid_to':period+timedelta(days=109), '~tree':('.1','..2','...3')[row%3],
                  '~multilevel':('.1','..2','...3')[row%3], '~ratio':row/50 + .1}
        for i, (role, _) in enumerate(fields):
            if role.startswith('!') and role not in result:
                result[role] = (round(12.75 * physical, 2) if role in {'!cost','!fee','!value'} else
                                (physical+270+i) if role in {'!ordered','!target','!expected','!safety','!remaining_inspection'} else
                                f'RK{seed*47+i*19+row%4:06}')
            elif role.startswith('~') and role not in result:
                result[role] = rng.randrange(2, 12) * (physical if 'amount' in role or 'total' in role else 1)
        yield [result[role] for role,_ in fields]


def panel():
    if MANIFEST.exists():
        result = read_frozen(MANIFEST)
        if any(sha_file(BOOKS/d['file']) != d['source_sha256'] for d in result['data']):
            raise ValueError('H workbooks changed after freezing')
        return result
    BOOKS.mkdir(parents=True, exist_ok=True)
    docs = []
    for index,(family,scope,title,must,options) in enumerate(FAMILIES):
        for variant,pair in enumerate(combinations(parse_fields(options), 2)):
            fields = parse_fields(must) + list(pair)
            seed = 19001+index*23+variant
            Random(seed).shuffle(fields)
            headers = [header for _,header in fields]
            name = f'{family}-{variant+1:02}'
            path = BOOKS/(name+'.xlsx')
            if path.exists():
                raise ValueError('Partially frozen panel already exists')
            sheet = ('Balance evidence','Material charge','Controlled list')[index%3]
            first, head = 2+index%4, 5+variant%3
            rows = list(sample_rows(fields,seed))
            coords = {'sheet':sheet,'first_col':first,'last_col':first+len(fields)-1,'header_row':head,
                      'data_start_row':head+1,'data_end_row':head+len(rows)}
            render(path,title,index,variant,headers,rows,coords)
            digest = sha_file(path)
            view, error = run_range(path.name,path.read_bytes(),digest,coords,[title])
            if not view or [c['header'] for c in view['columns']] != headers:
                raise ValueError((name,error))
            gold = []
            for col,(role,header) in enumerate(fields,first):
                state,target,meaning = marks(role,scope)
                gold.append({'col':col,'header':header,'state':state,'target':target,'role':meaning})
            docs.append({'family':name,'source_family':family,'scope':scope,'file':path.name,'source_sha256':digest,
                         'scenario':'synthetic-business-layout','gold':gold,'view':view})
    counts = Counter(c['state'] for d in docs for c in d['gold'])
    roles = {(d['source_family'],tuple(sorted(c['role'] for c in d['gold']))) for d in docs}
    if counts[DIRECT] < 500 or len(roles) != len(docs) or len({d['source_sha256'] for d in docs}) != len(docs):
        raise ValueError('Independent panel lacks sufficient distinct cases')
    freeze(docs,MANIFEST)
    return read_frozen(MANIFEST)


if __name__ == '__main__':
    item = panel()
    print(item['sha256'], len(item['data']), Counter(c['state'] for d in item['data'] for c in d['gold']))

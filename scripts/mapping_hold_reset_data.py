"""Author a fresh, fixed workbook cohort for the mapping-only hold study."""
import argparse
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import random

from openpyxl import Workbook

from mapping_classifier_corpus import DIRECT, NON, TRANSFORM, UNKNOWN, run_range
from mapping_generalization_data import freeze

OUT=Path('.artifacts/mapping-research/hold-redefinition')
# These form families use a separate layout/value authoring scheme from the team
# generator. Roles here are evaluator annotations, never input features.
FORMS=[
 ('press-issue','bom','Material withdrawal for a standard manufacturing run',
  'Master issue ref|End assembly identity|Withdrawal article identifier|Bundle output count|Debit amount for stated bundle|Measure debited|Ticket total to date',
  'bom_id product_id component_id base_qty qty_per unit !order_total'),
 ('glue-set','bom','Adhesive consumption folio',
  'Blend card|Sellable item ref|Input stock reference|Base output|Input draw at base|Output measure|Debit measure|Good output ratio',
  'bom_id product_id component_id base_qty qty_per !parent_unit unit ~yield'),
 ('sheet-metal','bom','Coupled run with separate register and component ledger',
  'Assembly key to stock|Pulled material key|Slot in composition|Draw for nominal lot|Nominal finished pieces|Input unit|Warehouse booked',
  'product_id component_id line_no qty_per base_qty unit !booked'),
 ('fr-panier','bom','Dossier panier de montages',
  'Référence dossier|Article au dépôt final|Article soutiré|Numéro ordre détail|Consommation base dossier|Unité matière prélevée|Coût standard',
  'bom_id product_id component_id line_no qty_per unit !cost'),
 ('kr-kits','bom','포장 키트 기준 지급 자료',
  '세트 관리 식별자|포장완료품 식별|지급대장 구성품키|명세 항번|기준 묶음당 지급량|소모 측정 기준|검사 통과 비율',
  'bom_id product_id component_id line_no qty_per unit ~yield'),
 ('jp-coil','bom','断裁部品の払い出し構成',
  '明細順序|仕上品識別符号|引落材料符号|基準生産個数|基準分投入量|材料単位記号|附帯作業量',
  'line_no product_id component_id base_qty qty_per unit !work'),
 ('variant-sheet','bom','Revision windows for drawing issue',
  'Release card id|Part to produce|Engineering issue level|First applicable day|Last applicable day|Issue component|Draw at stated output|Measure issued|Yield fraction',
  'bom_id product_id bom_version valid_from valid_to component_id qty_per unit ~yield'),
 ('duct-twin','bom','Sheet split between parent and stocktake columns',
  'Container build SKU|Item used SKU|Input allowance fraction|Input dosing measure|Amount for reference lot|Projected warehouse quantity|Op reference',
  'product_id component_id scrap_rate unit qty_per !order_total ?marker'),
 ('cast-edge','bom','Indented mold assembly details',
  'Assembly depth|Supply article slug|Review line basis|Charge quantity at basis|Source charge measure|Input description',
  '~level component_id ~subline ~nested_qty unit !description'),
 ('stitch-board','bom','Kit children listing',
  'Indent depth|Issue stock number|Local component ordinal|Consumed material amount in claimed bundle|Unit of drawn item|Finished set caption',
  '~level component_id ~subline ~nested_qty unit !description'),
 ('motor-crate','bom','Parts supply manifest with output card in another system',
  'Finished drawing article ID|Raw material draw ID|Production volume basis|Materials at stated volume|Finished counting unit|Input counting unit|Approved edition',
  'product_id component_id base_qty qty_per unit-parent unit bom_version'),
 ('loom-duplicate','bom','BOM master and material line evidence',
  'Main assignment id|Code for completed piece|Code for introduced material|Order of issue lines|Total for batch basis|Batch output count|Measure entered|Handling note',
  'bom_id product_id component_id line_no qty_per base_qty unit !memo'),
 ('switch-count','inventory','Plant crib check confirmed',
  'Warehoused article id|Date physically checked|The counted quantity on site|Reserved for requested deliveries|Unreserved physical amount|Standing unit|Quota on order',
  'item_id as_of_date on_hand_qty allocated_qty available_qty unit !order_total'),
 ('textile-balance','inventory','Inspection inventory balance',
  'Materials store locator code|Inventory report recorded on|Actual stores counted units|Issue unit in store|Price a unit was booked',
  'item_id as_of_date on_hand_qty unit !cost'),
 ('kr-cycle','inventory','교대 재고 실사',
  '현품 식별용 품번|현품 대조 시점|육안 실사 수량|출고 지정 확보수|인출 가능수|계수 단위|재주문 하한',
  'item_id as_of_date on_hand_qty allocated_qty available_qty unit !reorder'),
 ('jp-warehouse','inventory','保管品の実棚検証ログ',
  '現品を照合した品番|棚卸の基準日|手元実在個数|資材在庫用単位|仕入の発注済量',
  'item_id as_of_date on_hand_qty unit !order_total'),
 ('fr-snapshot','inventory','Solde contrôlé des magasins',
  'Identifiant d’article en stock|Date de comptage|Qté physiquement en magasin|Qté mise de côté|Qté libre en stock|Unité de mesure',
  'item_id as_of_date on_hand_qty allocated_qty available_qty unit'),
 ('source-lot','inventory','Stock balances with future coverage beside quantities on hand',
  'Stock ledger item identifier|Reference snapshot date|Warehouse balance on physical books|Available forecast after incoming transfer|Measurement basis|Annotation from dispatcher',
  'item_id as_of_date on_hand_qty ~projected_avail unit !memo'),
 ('packing-inventory','inventory','Kit physical stock and accounting',
  'Binned key|Physical kit balance|Balance observed at close|Store measure|Accounting balance in local currency|Projected incoming Q4',
  'item_id on_hand_qty as_of_date unit !cost !order_total'),
 ('stock-shifts','inventory','Physical snapshot from handoff',
  'Kit part reference at storeroom|Count confirmed for handoff|Count restricted for issues|Measure used by checker|Calendar stamp verified|Unrestricted stock now',
  'item_id on_hand_qty allocated_qty unit as_of_date available_qty'),
]

VALIDATION_FORMS=[
 ('roller-edition','bom','Approved leaflet for consumables',
  'Recipe docket code|Finished article key|Input article identifier|Input UoM label|Consumption for reference batch|Reference output count|Accounting valuation',
  'bom_id product_id component_id unit qty_per base_qty !cost'),
 ('frame-offset','bom','Supply line review for fabricated assembly',
  'Made product code|Material debit code|Ordinal of detail entries|Nominal withdrawal measure|Component charge at reference volume|Output counting unit',
  'product_id component_id line_no unit qty_per unit-parent'),
 ('compound-v2','bom','Resin blend master revision',
  'Structural bill code|Produced item code|Raw item locator|Reference output qty|Debit for reference quantity|Units issued to line|Drawing revision|Good production yield rate',
  'bom_id product_id component_id base_qty qty_per unit bom_version ~yield'),
 ('kr-detail','bom','생산 기준 투입 레시피',
  '배합표 식별|완성품 물류코드|투입 자재 부호|출력 기준 개수|기준 시료당 소모량|원료 계량 표식|폐기 상향률 소수|회계 지급단가',
  'bom_id product_id component_id base_qty qty_per unit scrap_rate !cost'),
 ('mount-goods','bom','Component issues for mounted goods',
  'Goods produced ID|Source part code|Input quantity for standard bundle|Bundle basis output|Component debit measurement|Warehouse purchases',
  'product_id component_id qty_per base_qty unit !order_total'),
 ('shop-shell','bom','Indented detail extract for shell hardware',
  'Nesting index|Part inventory key|Local detail rank|Subassembly issue quantity|Material issue dimension|Caption of input',
  '~level component_id ~subline ~nested_qty unit !description'),
 ('mix-scope','bom','Material debits and revision dates',
  'Assembly identity code|Consumed stock code|Start of applicability|End of applicability|Basis draw amount|Input material UOM|After-order total',
  'product_id component_id valid_from valid_to qty_per unit !order_total'),
 ('melt-allowance','bom','Batch cards with loss and count both shown',
  'BOM reference identifier|Output SKU key|Source article identifier|Quantity by standard production run|Material draw unit|Loss allowance fraction|Finished goods count measure',
  'bom_id product_id component_id qty_per unit scrap_rate unit-parent'),
 ('cooler-audit','inventory','Period-end inspection of recirculation kits',
  'Part identifier in bins|Quantity counted physically|Free physical stock balance|Units earmarked for dispatch|Count reference date|Unit of stocking|Open receiving quantity',
  'item_id on_hand_qty available_qty allocated_qty as_of_date unit !order_total'),
 ('night-shift','inventory','Handoff physical inventory snapshot',
  'Item key for bins|Stock physically present|Reserved lot quantity|Measure stored|Day of actual count|Projected available after planned purchase',
  'item_id on_hand_qty allocated_qty unit as_of_date ~projected_avail'),
 ('warehouse-kr','inventory','원료 창고 마감 실재고',
  '물품관리 식별번호|실물 기준 수량|지급 가능한 수량|예약 확보량|실사 대조일|자재 보관단위|회계 금액 기준',
  'item_id on_hand_qty available_qty allocated_qty as_of_date unit !cost'),
 ('mesh-pallet','inventory','Flex pallet material inventory at handover',
  'Storage article key|Quantity actually counted|Unit for material held|Date of counting check|Re-order threshold|Snapshot message',
  'item_id on_hand_qty unit as_of_date !reorder !memo'),
 ('kanban-check','inventory','実棚と投入予定の照合',
  '庫内現品の品番|実在庫数|引当済数量|棚卸実施日|実棚用計量単位|発注残の金額',
  'item_id on_hand_qty allocated_qty as_of_date unit !cost'),
 ('tool-crib','inventory','Count closure inventory for tools',
  'Articles in stock identifier|Physical units counted as of close|Unallocated count now|Count closure day|Store item measurement|Goods on order',
  'item_id on_hand_qty available_qty as_of_date unit !booked'),
]


def marks(token,scope):
    if token.startswith('!') or token=='unit-parent':
        return NON,None,token.lstrip('!')
    if token.startswith('~'):
        return TRANSFORM,None,token[1:]
    if token.startswith('?'):
        return UNKNOWN,None,token[1:]
    return DIRECT,scope+'.'+token,token


def values(keys,seed,scope):
    rng=random.Random(79019+seed*43)
    fmt=lambda: str(rng.randrange(110000,970000))+'-'+rng.choice('DLRW')
    identities=[fmt() for _ in range(5)]
    inputs=[fmt() for _ in range(11)]
    bases=[13,29,6,24,9]
    title=['housing part','busbar blank','resin fiber','retainer bracket']
    result=[]
    for row in range(12+seed%5):
        group=min(4,row//(3+seed%2))
        token=identities[group]
        qty=Decimal(rng.randrange(180,80000))/1000
        onhand=(row+3)*29+seed
        alloc=row*3+4
        discard=Decimal(rng.randrange(10,380))/10000
        data={
          'bom_id':'XH-'+token,'product_id':token,'component_id':inputs[(row*3+seed)%len(inputs)],
          'item_id':inputs[(row*3+seed)%len(inputs)],'base_qty':bases[group],
          'qty_per':float(qty),'unit':['kg','EA','g'][seed%3] if seed%6 else ['EA','kg','g'][row%3],
          'unit-parent':'EA','!parent_unit':'EA','line_no':row%5+1,'bom_version':f'R{group+5}.{seed%4}',
          'valid_from':f'2052-0{group+1}-07','valid_to':f'2053-0{group+3}-12',
          'scrap_rate':float(discard),'as_of_date':f'2054-{seed%11+1:02}-08',
          'on_hand_qty':onhand,'allocated_qty':alloc,'available_qty':onhand-alloc,
          '!order_total':row*75+36,'!work':row*2.4,'!booked':row*120+21,'!cost':float(qty*70+19),
          '~yield':float(Decimal('.97')-discard),'!description':title[row%len(title)],
          '!memo':'Confirmation required','~level':['.1','..2','.1','...3'][row%4],
          '~subline':(row%4+1)*10,'~nested_qty':float(qty),'?marker':None,'!reorder':row*6+4,
          '~projected_avail':onhand+row*76,
        }
        result.append([data[key] for key in keys])
    return result


def validation_values(keys,case):
    """Use a second physical layout and identifier family for the confirmatory panel."""
    rng=random.Random(404791+case*59)
    factory=lambda: 'T'+str(rng.randrange(10000,98999))+'/'+rng.choice(('VF','RS','QD'))
    lots=[(factory(),factory(),rng.randrange(7,34)) for _ in range(4)]
    out=[]
    for n in range(14+case%4):
        i=min(3,n//4)
        bill,parent,basis=lots[i]
        amount=round(rng.uniform(.18,19.),4)
        balance=rng.randrange(180,8200)
        reserved=rng.randrange(0,100)
        val={
            'bom_id':bill,'product_id':parent,'component_id':factory(),'item_id':factory(),
            'base_qty':basis,'qty_per':amount,'line_no':10*(n%4+1),
            'bom_version':f'FX{case%5+1}-{i}','unit':('EA','kg','m')[case%3],
            'unit-parent':'EA','valid_from':f'2055-01-{i+4:02}','valid_to':f'2055-04-{i+9:02}',
            'scrap_rate':round(rng.uniform(.005,.115),4),'~yield':round(rng.uniform(.89,.99),4),
            'on_hand_qty':balance,'allocated_qty':reserved,'available_qty':balance-reserved,
            'as_of_date':f'2056-{case%10+1:02}-18',
            '!cost':round(rng.uniform(28,1420),2),'!order_total':4*balance+130,
            '~level':('.1','..2','..2','.1')[n%4],'~subline':5*(n%4+1),'~nested_qty':amount,
            '!description':('Welded clamp','Glass heel','Milling bit')[n%3],
            '~projected_avail':balance+80+n,'!memo':'Queue note under review',
            '!reorder':rng.randrange(10,100),'!booked':123+n*3,
        }
        out.append([val[k] for k in keys])
    return out


def make_panel(cohort='independent'):
    OUT.mkdir(exist_ok=True,parents=True)
    folder=OUT/(cohort+'-workbooks')
    folder.mkdir(exist_ok=True)
    target=OUT/(cohort+'-panel.json')
    if target.exists():
        frozen=json.loads(target.read_bytes())
        from mapping_research_data import sha
        if sha(frozen['data'])!=frozen['sha256']:
            raise ValueError('Independent panel checksum differs')
        if any(sha256((folder/d['file']).read_bytes()).hexdigest()!=d['source_sha256'] for d in frozen['data']):
            raise ValueError('Independent workbook checksum differs')
        return frozen['data']
    panel=[]
    forms=FORMS if cohort=='independent' else VALIDATION_FORMS
    for i,(family,scope,title,labels,roles) in enumerate(forms):
        headers=labels.split('|')
        keys=roles.split()
        if len(headers)!=len(keys):
            raise ValueError(family)
        data=values(keys,i+1,scope) if cohort=='independent' else validation_values(keys,i+1)
        path=folder/(family+'.xlsx')
        start=(3 if cohort=='independent' else 5)+i%3
        first=(2 if cohort=='independent' else 4)+i%2
        last=first+len(keys)-1
        sheet=['Issue cards','List','Selected lines','Snapshot'][i%4]
        if not path.exists():
            book=Workbook()
            cover=book.active
            cover.title='Routing notes'
            cover['A1']='Reviewed copy of register'
            ws=book.create_sheet(sheet)
            ws.cell(1,first,title)
            if i%3==1:
                ws.merge_cells(start_row=start-1,start_column=first,end_row=start-1,end_column=last)
                ws.cell(start-1,first,'Issued measures are listed with the article rows')
            for j,h in enumerate(headers,first):
                ws.cell(start,j,h)
            for k,row in enumerate(data,start+1):
                for j,v in enumerate(row,first):
                    if v is not None:
                        ws.cell(k,j,v)
            ws.cell(start+len(data)+2,first,'Other records supplied separately')
            book.save(path)
            book.close()
        raw=path.read_bytes()
        digest=sha256(raw).hexdigest()
        geom={'sheet':sheet,'header_row':start,'first_col':first,'last_col':last,
              'data_start_row':start+1,'data_end_row':start+len(data)}
        view,error=run_range(path.name,raw,digest,geom,[title])
        if not view:
            raise ValueError((family,error))
        gold=[]
        for j,h,key in zip(range(first,last+1),headers,keys,strict=True):
            state,target_field,role=marks(key,scope)
            gold.append({'col':j,'header':h,'state':state,'target':target_field,'role':role})
        panel.append({'family':family,'file':path.name,'scope':scope,'table':geom,'view':view,
                      'gold':gold,'source_sha256':digest})
    freeze(panel,target)
    return panel


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--panel',choices=('independent','validation'),default='independent')
    cases=make_panel(parser.parse_args().panel)
    print(len(cases),Counter(g['state'] for d in cases for g in d['gold']))


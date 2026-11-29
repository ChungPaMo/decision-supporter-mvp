"""Freeze new workbook families and preserve cell provenance for offline training research."""
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import random

from openpyxl import Workbook, load_workbook

from mapping_generalization_data import NON, TRANSFORM, UNKNOWN, document, freeze
from mapping_research_data import sha

OUT = Path('.artifacts/mapping-research/model-training')
WEIGHTS = OUT / 'weights'

# New file families with an independently written, position-based data dictionary.
# Package sizes, value fields and row events are not directly registerable quantities.
FORMS = [
 ('austen-bin','inventory','Daily bin valuation', ['Mtl tag','Bal. gross','Sales hold','Free for pick','Ledger day','St. U.','Book Val.'],
  ['item_id','on_hand_qty','allocated_qty','available_qty','as_of_date','unit',NON]),
 ('res-count','inventory','Depot physical count at close', ['Sorte','Kennung Lagerteil','Tatsächlicher Lagerbestand','Inventurstichtag','Lagermengeneinh.','Handelseinstand'],
  ['item_type','item_id','on_hand_qty','as_of_date','unit',NON]),
 ('pos-snap','inventory','Cycle count holding and allocated', ['POSKZ','AUFNAHME','N_EN_MAGASIN','Q DÉDIÉE','DISPO POUR SERVIR','BK_U','Cust back order'],
  ['item_id','as_of_date','on_hand_qty','allocated_qty','available_qty','unit',NON]),
 ('han-count','inventory','창고 현품 실사 원장', ['자산 보관식별번호','장부를 마감한 날짜','현품 총계','출고 확보분','현장 가용치','보관수불 기준','= 비고'],
  ['item_id','as_of_date','on_hand_qty','allocated_qty','available_qty','unit',UNKNOWN]),
 ('retur-check','inventory','Reconciled stock count sheet', ['Article locator key','Count date','Books Actual','Reserved Sales','Qty Ret.','U-M sr.'],
  ['item_id','as_of_date','on_hand_qty','allocated_qty',NON,'unit']),
 ('light-flag','inventory','入出庫棚卸表', ['品目参照キー','棚卸締日','現物在庫','出荷引当','保管計量単位','購入済数'],
  ['item_id','as_of_date','on_hand_qty','allocated_qty','unit',NON]),
 ('article1','product','Dispatchable goods definition', ['SKU (internal)','Customer description of item','Count/weight basis','Stock floor on reorder','Offer price'],
  ['product_id','product_name','base_unit','safety_stock_qty',NON]),
 ('article2','product','完成品営業マスター', ['出荷品識別子','出荷用製品の名称','計量管理単位','予備在庫限度','入荷希望日'],
  ['product_id','product_name','base_unit','safety_stock_qty',NON]),
 ('article3','product','Base commerciale produits finis', ['Code article vendable','Désignation commerciale','U. de valorisation stock','Seuil de sécurité','Unité de vente externe'],
  ['product_id','product_name','base_unit','safety_stock_qty',NON]),
 ('article4','product','판매용 조립품 등록대장', ['내부 판매품 식별키','거래명세용 품명','기본 계수 단위','결품방지 유지수량','D04'],
  ['product_id','product_name','base_unit','safety_stock_qty',UNKNOWN]),
 ('materials1','material','Purchasable components for stores', ['Input part #','Name on material tickets','Stock base measurement','Reserve stock minimum','Supplier batch #'],
  ['material_id','material_name','base_unit','safety_stock_qty',NON]),
 ('materials2','material','Registre des matières achetées', ['No de matière première','Désignation du composant','Unité inventaire matière','Stock tampon mini','Conditionnement mini'],
  ['material_id','material_name','base_unit','safety_stock_qty',NON]),
 ('materials3','material','원료 표준 관리대장', ['사내 원료 식별키','원료 표시 명칭','입출고 계수 기준','원자재 보유 하한','부자재 환산 단가'],
  ['material_id','material_name','base_unit','safety_stock_qty',NON]),
 ('materials4','material','Rohstoffverwaltung', ['Rohmaterial-ID','Rohmaterial-Bezeichnung','Lager-Grundeinheit','Mindestpuffer Bestand','Einkaufspreis EUR'],
  ['material_id','material_name','base_unit','safety_stock_qty',NON]),
 ('recipe1','bom','Assembly breakdown', ['Recipe reference key','Assembly product reference','Part to consume','Input units / assembly','Batch output quantity','Component count unit','Item seq in recipe','Discarded fraction'],
  ['bom_id','product_id','component_id','qty_per','base_qty','unit','line_no','scrap_rate']),
 ('recipe2','bom','Fabrication nomenclature industrielle', ['N° fiche de fabrication','Code parent fabriqué','Réf article entrant','Par produit qt','U. de consommation','Version fiche','Pertes de procédé (%)'],
  ['bom_id','product_id','component_id','qty_per','unit','bom_version',TRANSFORM]),
 ('recipe3','bom','製品組立構成明細', ['組立処方票ID','組立品番','投入部材番号','完成1点換算投入量','原料計量単位','行指示番号','適用開始日'],
  ['bom_id','product_id','component_id','qty_per','unit','line_no','valid_from']),
 ('recipe4','bom','혼합 제조 배합 사양표', ['배합 작업 표준 식별키','완제품 출하 식별번호','소요 자재의 내부키','완성 1개당 원료 사용량','배치 목표 산출량','계량 표기','작업 배합 개정'],
  ['bom_id','product_id','component_id','qty_per','base_qty','unit','bom_version']),
 ('recipe5','bom','Revised input material schedule', ['FORM_ID_BATCH','MAKE_ITEM_NO','MATERIAL_PART_KEY','ISSUE_UNIT_SUM','MAT_MEAS','ROW_NBR','Adj. process loss'],
  ['bom_id','product_id','component_id','qty_per','unit','line_no',UNKNOWN]),
 ('recipe6','bom','Consumption formula and source units', ['Formula code','Output stock part','Consume raw part','Consumption per pack','Source unit','Master recipe rev','FX Value'],
  ['bom_id','product_id','component_id','qty_per',TRANSFORM,'bom_version',NON]),
 ('forecast1','monthly_demand','Final sales requirement by month', ['Stock item to plan','Sales planning bucket','Confirmed units required','Demand basis unit','Received units (actual)'],
  ['product_id','period','demand_qty','unit',NON]),
 ('forecast2','monthly_demand','월별 납품 수요 확정표', ['공급 계획 대상 품목 식별번호','수요가 속한 월','월간 합의 오더 수량','입고가 아닌 수요 단위','공급 목표 단가'],
  ['product_id','period','demand_qty','unit',NON]),
 ('forecast3','monthly_demand','栽培資材販売需要計画', ['販売商品キー','需要バケット月','月次販売予定数量','取引計量単位','返品済み数量'],
  ['product_id','period','demand_qty','unit',NON]),
 ('forecast4','monthly_demand','Demanda por mes y artículo', ['Código interno artículo','Periodo de demanda mensual','Total mensual a suministrar','U. de pedido','Importe'],
  ['product_id','period','demand_qty','unit',NON]),
 ('forecast5','monthly_demand','Demand upload with item specification', ['MAT_SOP_ITEM','Yr_mo','Qtt Req','Product description for orders','REQ_UDM','Planning group (unconfirmed)'],
  ['product_id','period','demand_qty','product_name','unit',UNKNOWN]),
 ('bookings','monthly_demand','Individual invoice events', ['Customer SKU','Invoice item text','Booking date with time','Units billed','Amounts invoiced','Credit reason'],
  ['product_id','product_name',TRANSFORM,TRANSFORM,NON,NON]),
 ('purchase1','monthly_demand','Purchase requisitions and receipts', ['Supplier PO','Date expected at stores','Order value FX','Booked quantity','Qty received','Status of PO'],
  [NON,NON,NON,NON,NON,NON]),
 ('workorders','monthly_demand','Work center make-to-order activity', ['Job ref','End item catalog number','Actual output','Elapsed minutes','Consumed to date','WIP qty'],
  [NON,'product_id',NON,NON,NON,NON]),
 ('retail-raw','monthly_demand','Raw daily sales ledger', ['Sellable item identifier','Day and time booked','Piece count per invoice','VAT inclusive net value','Invoice ID'],
  ['product_id',TRANSFORM,TRANSFORM,NON,NON]),
 ('dup-stock','inventory','Warehouse count by condition', ['Item key','Qty','Qty','Stocktake date','Unit of inventory'],
  ['item_id','on_hand_qty','allocated_qty','as_of_date','unit']),
 ('dup-bom','bom','Issue quantities by child and batch', ['Recipe identifier','Item','Item','Measure','Usage per output','Usage per batch'],
  ['bom_id','product_id','component_id','unit','qty_per','base_qty']),
 ('missing-data','product','Product list with missing measure', ['Stock article no.','Promotional title','Inventory tracking unit','SST limit','Tax category'],
  ['product_id','product_name',TRANSFORM,'safety_stock_qty',NON]),
]


def values(field, doc, row, col):
    rng=random.Random(27119+doc*101+row*17+col)
    if field is None or field in {NON,UNKNOWN}:
        return [str(rng.randint(5,800)), 'XMK-24', '%s group'%rng.choice('ACS'), '452.22', '2049-01-18'][col%5]
    if field==TRANSFORM:
        return 'cm' if doc in (19,31) else '1.5%' if doc==15 else f'2048-01-{row+8:02} 15:17:03' if col%2 else str(1+row)
    if field.endswith('_id'):
        lead={'product_id':'71','material_id':'S','component_id':'R','item_id':'X','bom_id':'B'}[field]
        return str(751228+row) if doc%7==0 else f'{lead}{doc%5+71:02}Z-{rng.randrange(70,180)}'
    if field.endswith('_name'):
        return rng.choice(['Annealed foil 18 µm','Guard plate long','Mutter Kaltpress DIN33','Grip R-12'])+f' {row+2}'
    if field=='period':
        return f'2048-{row+3:02}'
    if field in ('valid_from','as_of_date'):
        return f'2049-02-{row+4:02}'
    if field in ('unit','base_unit'):
        return ('EA','kg','g')[doc%3]
    return {'on_hand_qty':str(850+row*37),'allocated_qty':str(15+row*3),'available_qty':str(835+row*34),
            'safety_stock_qty':str(40+row*3),'item_type':'MATERIAL','line_no':str(row+1),
            'qty_per':f'{1+row}.0104','base_qty':str((doc%5+1)*10),'scrap_rate':'0.013',
            'bom_version':f'{9200+doc}.REVQ','demand_qty':str(1891+row*121)}[field]


def positional_rows(path, sheet, header_rows, first, last, start, stop):
    """Read selected positions, including repeated labels, retaining raw values and visibility."""
    book=load_workbook(path,data_only=False)
    ws=book[sheet]
    labels, cols = [], []
    for j in range(first,last+1):
        parts=[]
        for i in header_rows:
            val=ws.cell(i,j).value
            if val is None:
                for span in ws.merged_cells.ranges:
                    if ws.cell(i,j).coordinate in span:
                        val=ws.cell(span.min_row,span.min_col).value
                        break
            if val is not None:
                parts.append(str(val))
        raw=[{'cell':ws.cell(i,j).coordinate,'value':ws.cell(i,j).value,
              'type':ws.cell(i,j).data_type} for i in range(start, stop+1)]
        labels.append(' / '.join(dict.fromkeys(parts)))
        cols.append({'id':f'{sheet}:{ws.cell(header_rows[-1],j).coordinate}',
                     'position':j,'hidden':bool(ws.column_dimensions[ws.cell(header_rows[-1],j).column_letter].hidden),
                     'raw':raw})
    book.close()
    rows=[['' if c['raw'][i]['type']=='f' else c['raw'][i]['value'] for c in cols] for i in range(stop-start+1)]
    return labels, rows, cols


def holdout():
    folder=OUT/'workbooks'
    folder.mkdir(parents=True,exist_ok=True)
    docs=[]
    for n,(key, entity,title,headers,targets) in enumerate(FORMS):
        path=folder/(key+'.xlsx')
        first=2
        last=first+len(headers)-1
        grouped=n in (29,30)
        hdr=(4,5) if grouped else (5,)
        sheet=('Ledger','Posting','Release','Archive')[n%4]
        if not path.exists():
            book=Workbook()
            book.properties.created=book.properties.modified=datetime(2048,1,1)
            info=book.active
            info.title='Control abstract'
            info['A1']='Authoritative workbook review fixture'
            ws=book.create_sheet(sheet)
            ws.merge_cells(start_row=2,start_column=first,end_row=2,end_column=last)
            ws.cell(2,first,title)
            if grouped:
                c=[3,4] if n==29 else [3,4]
                ws.cell(4,c[0],'Physical count' if n==29 else 'Assembly parent')
                ws.cell(4,c[1],'Shipment reservation' if n==29 else 'Material component')
            for j,h in enumerate(headers,first):
                cell=ws.cell(5,j,h)
                if j==last and n%6==0:
                    ws.column_dimensions[cell.column_letter].hidden=True
            for i in range(7):
                for k,field in enumerate(targets):
                    ws.cell(6+i,first+k,values(field,n,i,k))
            # The selected table ends before a separate footer and upcoming-lot block.
            ws.cell(16,first,'Next section. Ignore when reading the selected table.')
            ws.cell(17,first,'Supplier memo')
            ws.cell(18,first,'Confirmed by operator')
            book.save(path)
        labels,rows,coords=positional_rows(path,sheet,hdr,first,last,6,12)
        doc=document('training-test-'+key,entity,title,labels,rows,targets,family=key,sheet=sheet,
                     file=path.name,source_sha256=sha256(path.read_bytes()).hexdigest(),
                     positions=coords,structure='grouped-header' if grouped else 'selected-table',
                     template_expected=('sales_ledger' if key in ('bookings','retail-raw') else
                                        None if key in ('purchase1','workorders') else entity))
        docs.append(doc)
    digest=freeze(docs,OUT/'independent-panel.json')
    return docs,digest


def read_panel(folder,name):
    entry=json.loads((folder/(name+'-panel.json')).read_bytes())
    if sha(entry['data'])!=entry['sha256']:
        raise ValueError('Frozen data SHA mismatch: '+name)
    return entry['data']


if __name__=='__main__':
    d,digest=holdout()
    print(digest,len(d),Counter(c['judgement'] for doc in d for c in doc['columns']))

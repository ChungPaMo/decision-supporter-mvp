"""Create immutable BOM benchmark partitions and admit locally frozen public sources."""
from collections import Counter
import csv
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import random
import xml.etree.ElementTree as ET

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from mapping_generalization_data import NON, TRANSFORM, document, freeze
from mapping_research_data import sha
from mapping_training_data import positional_rows, read_panel

OUT = Path('.artifacts/mapping-research/bom-ranking')
SOURCE = OUT / 'sources'
EXTRA = {
    'parent_name': NON, 'component_name': NON, 'unit_single_usage': TRANSFORM,
    'order_total': NON, 'yield_fraction': TRANSFORM, 'percent_loss': TRANSFORM,
    'parent_unit': NON, 'amount': NON, 'external_id': TRANSFORM, 'tree_depth': TRANSFORM,
    'notes': NON, 'consumption_g': TRANSFORM,
}
# Data dictionaries were partitioned by family before the models were evaluated.
SYMBOLS = dict(zip('BRCLQOUIAVSEDPNFGTKXJMZY',
    ('bom_id','product_id','component_id','line_no','qty_per','base_qty','unit','component_type',
     'is_active','bom_version','valid_from','valid_to','status','parent_name','component_name',
     'unit_single_usage','order_total','yield_fraction','percent_loss','parent_unit','amount','notes','tree_depth','scrap_rate'), strict=True))
TRAIN = [
    ('metal-group','Laser nesting recipe','B R C L Q O U I V S E P N G',
     'Number of recipe|Manufactured item no|Stock component key|Row sequence|Stock to issue for basis|Parts output per basis|Issue UoM|Component family|Amendment label|Effective from|Effective to|Finished item title|Consumed item title|Shop order requirement'),
    ('adhesive','Mix ratios and process control','O B R C F Q U K X T L',
     'Mix yield units|Mix card code|Mixed item|Raw input code|Debit per one output|Input for mix|Dosage measure|Loss percent|Output measure|Usable yield fraction|Material row'),
    ('joinery','Wood cabinet package unit list','C R N P J Q U L B V',
     'Material item number|End item number|Material long description|Product long description|Component cost total|Parts in reference package|Material unit of measure|Order of part|Structure code|Release letter'),
    ('panels','Insulated panel master','R O B C L Q U A V D S E I',
     'Mother product key|Reference output count|Set identifier|Child part identifier|Position index|Consumption at reference size|Issued unit|Enabled|Document revision|Authorization state|Start of effect|End of effect|Child class'),
    ('glass','Glazing issue matrix','B R C Z O Q F G U K T J',
     'Glass formula code|Glazed finished article|Stock material ref|Hierarchy level|Nominal output basis|Material input at basis|Input per finished unit|Planned work-order input|Input measure|Input loss percentage|Good-output proportion|Input charge'),
    ('korean-line','조립 투입 기준표','B V R P C N O F Q U X L',
     '공조 작업표 관리번호|공정 변경 판차|출하 가능 조립품 키|조립품 표기명|투입 자재 키|입고 자재 표기명|한 배치의 생산 기준수|한 개 환산사용량|배치 기준 투입수|투입 자재 단위|제품 단위|레시피 내 항번'),
    ('fasteners','Fastener kit definition','B C R L U Q O A D V M',
     'Assembly spec ref|Required fitting SKU|Bundle item reference|Line ordinal|Issue count symbol|Quantity for package|Number made per package|Use enabled|Release state|Approved issue version|Purchasing observation'),
    ('roll','Lamination and output spec','R B C Q O U X S E K T',
     'Product stock code|Bill reference|Input roll identifier|Roll length per batch|Rolls made in batch|Raw roll measure|Finished measure|Usable after|Retired after|Scrap %|Good fraction ratio'),
]
HOLDOUT = [
    ('coilwork','Lamination schedule export','B R C P N L O Q F G U X',
     'Fab dossier|Outward stock ref|Payoff spool ref|Sell-side legend|Supply-side legend|Op subject row|Yield lot output basis|Withdrawal for stated run|Normalized withdrawal per piece|Work ticket draw|Debit scale|Receipt scale'),
    ('stamp','Pressing / routing attachment','C R B V L T K Q O S E U',
     'Blank stock designator|Formed article designator|Press folder identifier|Drawing issue|Element index|Retention fraction|Reject points (percent)|Input at planned output basis|Basis pieces obtained|Takes effect|No longer effective|Input dimension'),
    ('fr-dossier','Dossier des opérations','R B C O Q U G L V I S',
     'Repère de sortie|Nomenclature de référence|Repère à consommer|Nombre de pièces par cycle nominal|Quantité prélevée par cycle|Mesure de prélèvement|Besoin de commande totale|Rang du poste|Indice de révision|Famille de composant|Mise en vigueur'),
    ('kr-die','금형별 제작 자재표','B R P C N L Q O U X K T',
     '제작 명세 관리 키|출고 기종 식별자|출고 호칭|소모 표준품 식별자|자재 호칭|배합 명세 순서|기준 제작에 지급하는 양|기준 제작에서 얻는 개수|지급 계량 기준|완성품 계량 기호|폐기 비중 백분율|합격 산출 비율'),
    ('de-bau','Baugruppen Verbrauchsübersicht','B R C L O Q U F V S E',
     'Stücklistenbezug|Artikel der Fertigung|Einsatzartikel|Positionsindex|Sollmenge Fertigungslos|Abgang für Bezugsmenge|Einheit Entnahme|Entnahme je Fertigstück|Änderungsstand|Wirksam ab|Wirksam bis'),
    ('motor-module','Motor subassembly pack','R C B L Z O Q U I P N',
     'Stock key|Stock key|Configuration ticket|Detail slot|Indentation depth|Return basis of kit|Draw for indicated basis|Drawn in|Hierarchy child class|Trade wording|Trade wording'),
    ('site-measure','Process twin requisition','R C Q O G L X U B V',
     'SKU passed to store|Item pulled for job|Pull for reference run|Run reference yield units|Total for open work orders|Sequence in recipe|Stock label output|Count metric input|Manufacturing file|Revision mark'),
    ('kg-resin','Batch reference and resin draw','R C B Q O U T K V L',
     'Outfeed identifier|Supply feed identifier|Master blend id|Standard run feed amount|Named run output|Feed measure|Good share|Process rejection (%)|Released version|Line token'),
    ('cut-set','Set cutting materials','B R C Q L U V A S D I',
     'Cut specification key|Goods identifier assembled|Goods identifier used|Piece withdrawals at reference|Slot no of withdrawal|Material measuring code|Replacement reference issue|Selectable in shop|First date used|Workflow decision|Parts class'),
    ('sparse-codes','Third-party assembly sheet','R B C O Q L U N M',
     'XP02|NC34|MP01|EZ99|JK92|POS3|MINSE|Ledger description|Operator notes'),
    ('edge-double','Subassembly workbook extract','B R C Q O L U S V G',
     'Recipe master guid|Outgoing material guid|Incoming material guid|Reference supply debit|Specified lot supply output|Usage rank|Supply classification unit|Starts applicable on|Sheet amendment id|Calendar order total'),
    ('plate-stage','Routing and ingredient declaration','B V C R L Q U O X F S E',
     'Instruction sheet ID|Drawing change index|Raw strip label|Ready stock label|Ply stage row|Amount charged to reference run|Charge meter unit|Population returned at basis|Finished output meter|Charged per individual saleable item|First in force|Last in force'),
]
CHALLENGE = [
    ('assembly-cn','组装资料','R C Q O B U V L S',
     '入库成品编码|投料件编号|基准成品所投料量|工艺基准产成数|结构单号|投料计量|发行改版|结构内序|生效起始'),
    ('dry-mix','Dry mix pallet recipe','B C R Q O V U L P G',
     'Build docket|Source bins item keys|Post-packing material keys|Feed quantity per standard output set|Standard output count|Print issue|Issue packing UoM|Blend position|Finished material caption|Quantity allocated under orders'),
    ('tire-jp','タイヤ材構成','B R C L Q O U K S E',
     '製造仕様書参照|包装済製品識別子|引落原料記号|配合内の位置|基準仕上数分の投入量|仕上基準数量|投入計量表記|廃棄率百分率|適用初日|適用最終日'),
    ('printed-casing','Mold routing inserts','B R C N P O Q U T L',
     'Tool sheet identity|Sales case material reference|Insert stock material reference|Label for drawn items|Label for made cases|Standard run delivered count|Insert withdrawal for standard run|Storekeeper input unit|Accepted fraction measured|Listing row'),
]
EXTENSION = [
    ('forging-rate','Forging allowance worksheet','B R C Q O U L T Y K',
     'Forging reference|Finished reference|Forging feed|Feed quantity at standard output|Count per run|Stock issue unit|List index|Good pieces share|Additional draw factor (decimal)|Loss expressed in percent'),
    ('audit-output','材料消費工程台帳','R C Q O Y T U L B',
     '完成品の品番|投入品の品番|標準ロットの消費量|製造ロットの基準数|ロス加算率（小数）|良品率（小数）|消費計量単位|レシピ明細位置|構成表の番号'),
]
OTHER = [
    ('inv-lac','inventory','Materials crib count',
     'Stock label key|Physical floor total|Set aside for shipment|May be picked|Counting deadline|Inventory measurement|Value at standard',
     ('item_id','on_hand_qty','allocated_qty','available_qty','as_of_date','unit',NON)),
    ('inv-press','inventory','Press shop count sheet',
     '棚入品識別番号|保管中の総数|注文引当累計|自由在庫値|現品実査日|入出庫単位|発注依頼数',
     ('item_id','on_hand_qty','allocated_qty','available_qty','as_of_date','unit',NON)),
    ('name-motor','product','Standard catalog dispatch codes',
     'Dispatched item designation|Human-readable stock title|Internal count dimension|Buffer floor|Recent quote',
     ('product_id','product_name','base_unit','safety_stock_qty',NON)),
    ('part-index','material','원자재 분류 장부',
     '구매자재 식별 문자열|원부자재 한글 호칭|기준 관리 계량|조달 안전 수량|업체 제시가',
     ('material_id','material_name','base_unit','safety_stock_qty',NON)),
    ('needs-window','monthly_demand','Order capacity commitments',
     'SKU shipped directly|Monthly requirement horizon|Customer-request total units|Demand measure marker|Claim credit total',
     ('product_id','period','demand_qty','unit',NON)),
    ('month-ventes','monthly_demand','Prévisions mensuelles non facturées',
     'Référence du bien demandé|Mois de planification client|Quantité prévisionnelle attribuée|Unité commerciale|Montant de facturation',
     ('product_id','period','demand_qty','unit',NON)),
]


def payload(role, seed, row):
    """Group quantities by engineering recipe, and vary child values within each group."""
    group, pos = divmod(row, 4)
    basis = (12 + seed % 11) * (group+1)
    per_unit = (Decimal(2) + pos + seed % 4) / Decimal(4)
    usage = per_unit * basis
    rng = random.Random(seed * 1091 + row)
    # Some source files use role-specific prefixes, some share numeric-looking keys.
    prefix = ('X','X','X') if seed % 3 == 0 else ('W','DR','CP')
    ids = [f'{prefix[0]}{seed % 100:02}4{group+3:03}', f'{prefix[1]}{seed % 100:02}9{group+8:03}',
           f'{prefix[2]}{seed % 100:02}7{group*3+pos+240:03}']
    if seed % 4 == 0:
        ids = [v.lstrip('XWDRCP') for v in ids]
    return {
        'bom_id': ids[0], 'product_id': ids[1], 'component_id': ids[2], 'material_id': ids[2], 'item_id': ids[2],
        'parent_name': ('Control panel housing','Upper ventilation frame')[group%2],
        'component_name': ('Pre-cut carbon cover','Socket insert 28','Finishing washer','Lubricated pin')[pos],
        'product_name': f'Housing insert {group} / {pos}', 'material_name': f'Zinc washer size {10+row}',
        'qty_per': float(usage), 'base_qty': basis, 'unit_single_usage': float(per_unit),
        'consumption_g': float(usage * 1000), 'order_total': int(usage * (13+row)),
        'unit': ('kg','g','EA')[seed%3], 'parent_unit': 'EA', 'base_unit': 'EA', 'component_type': 'MATERIAL',
        'line_no': pos*10+10, 'tree_depth': 1+(pos//2), 'bom_version': f'F{group+2}',
        'is_active': True, 'status': 'APPROVED',
        'valid_from': f'2050-0{group+1}-01', 'valid_to': f'2050-0{group+5}-28',
        'as_of_date': f'2050-02-{row+10:02}', 'period': f'2050-{row+1:02}',
        'percent_loss': 2.5 + pos/2, 'yield_fraction': float(Decimal('0.975')-Decimal(pos)/200),
        'scrap_rate': float(Decimal('0.025') + Decimal(pos)/200),
        'amount': round(rng.random()*900+2,3), 'notes': 'Unreviewed supplier note',
        'on_hand_qty': 170+row*19, 'allocated_qty': 24+row, 'available_qty': 146+row*18,
        'demand_qty': 2100+row*135, 'safety_stock_qty': 50+row,
        NON: round(rng.random()*2000,2),
    }[role]


def bom_spec(entry):
    key,title,order,header=entry
    return key,'bom',title,header,tuple(SYMBOLS[key] for key in order.split())


def workbook(spec, split, index):
    key,entity,title,headers,roles=spec
    headers=headers.split('|')
    if len(headers)!=len(roles):
        raise ValueError(key)
    path=OUT/'workbooks'/(key+(f'-{index}' if split=='augmentation' else '')+'.xlsx')
    path.parent.mkdir(parents=True, exist_ok=True)
    start=4 if index%3==0 else 5
    first=2+index%2
    grouped=len(set(headers))<len(headers) or index%4==1
    rows=8 if entity=='bom' else 7
    stop=start+rows
    sheet=('Extract','Article lines','History','Materials')[index%4]
    if not path.exists():
        book=Workbook()
        book.properties.created=book.properties.modified=datetime(2050,1,1)
        ws=book.active
        ws.title=sheet
        ws.cell(1,first,title)
        if index%3==1:
            book.create_sheet('Raw attachment').cell(1,1,'No approved selection')
        if index%4==1:
            ws.merge_cells(start_row=2,start_column=first,end_row=2,end_column=first+len(roles)-1)
            ws.cell(2,first,'Master records')
        for j,(h,role) in enumerate(zip(headers,roles,strict=True),first):
            if grouped:
                band={'product_id':'Released assembly','parent_name':'Released assembly',
                      'component_id':'Drawn materials','component_name':'Drawn materials'}.get(role,'Line evidence')
                ws.cell(start-1,j,band)
            ws.cell(start,j,h)
            for r in range(rows):
                ws.cell(start+r+1,j,payload(role,107+index*39,r))
        if index%5==1:
            ws.column_dimensions[get_column_letter(first+len(roles)-1)].hidden=True
        ws.cell(stop+3,first,'Total by purchasing, unrelated')
        book.save(path)
        book.close()
    h,body,coords=positional_rows(path,sheet,(start-1,start) if grouped else (start,),first,first+len(roles)-1,start+1,stop)
    return document('bom-study-'+path.stem,entity,title,h,body,[EXTRA.get(r,r) for r in roles],family=key,
                    slice=split,roles=list(roles),file=path.name,source_sha256=sha256(path.read_bytes()).hexdigest(),
                    header_rows=([start-1,start] if grouped else [start]),sheet=sheet, positions=coords,
                    template_expected=entity)


def public():
    result=[]
    beagle=SOURCE/'beagle.csv'
    if beagle.is_file() and (SOURCE/'beagle-license.txt').is_file():
        with beagle.open(encoding='utf-8-sig',newline='') as stream:
            headers,*rows=csv.reader(stream)
        if headers!=['Description','Manufacturer','Manufacturer Part Number','Additional requirements',
                     'Reference designator','Quantity']:
            raise ValueError('New BeaglePlay snapshot requires an explicit data dictionary review')
        result.append(document('public-beagleplay','bom','BeaglePlay circuit board components',headers,rows,
                               [NON,NON,TRANSFORM,NON,NON,'qty_per'],family='beagleboard-hardware',
                               source_kind='released-hardware',source_sha256=sha256(beagle.read_bytes()).hexdigest()))
    odoo=SOURCE/'odoo19.xml'
    if odoo.is_file() and (SOURCE/'odoo19-license.txt').is_file():
        root=ET.fromstring(odoo.read_bytes())
        parents={node.get('id'):node for node in root.findall('.//record[@model="mrp.bom"]')}
        output=[]
        for line in root.findall('.//record[@model="mrp.bom.line"]'):
            link=line.find('field[@name="bom_id"]')
            if link is None or link.get('ref') not in parents:
                continue
            record=parents[link.get('ref')]
            parent=record.find('field[@name="product_tmpl_id"]')
            ref=line.find('field[@name="product_id"]')
            qty=line.find('field[@name="product_qty"]')
            if parent is not None and ref is not None and qty is not None and qty.text:
                output.append([record.get('id'),parent.get('ref'),ref.get('ref'),qty.text.strip()])
        if output:
            result.append(document('public-odoo19-demo','bom','Odoo MRP community demo recipes',
                                   ['XML reference','Product template','Component','Component quantity'],
                                   output,[TRANSFORM,TRANSFORM,TRANSFORM,'qty_per'],family='odoo19-fixture',
                                   source_kind='erp-demo',source_sha256=sha256(odoo.read_bytes()).hexdigest()))
    return result


def prepare():
    output={}
    config={'augmentation':[bom_spec(d) for d in TRAIN], 'extension':[bom_spec(d) for d in EXTENSION],
            'holdout':[bom_spec(d) for d in HOLDOUT]+OTHER,
            'challenge':[bom_spec(d) for d in CHALLENGE]}
    for k,specs in config.items():
        path=OUT/(k+'-panel.json')
        if path.is_file():
            docs=read_panel(OUT,k)
            if any(sha256((OUT/'workbooks'/d['file']).read_bytes()).hexdigest()!=d['source_sha256'] for d in docs):
                raise ValueError(f'{k} workbook SHA mismatch')
        else:
            docs=[workbook(d,k,i+case_base) for i,d in enumerate(specs)
                  for case_base in ({'augmentation':(0,30), 'extension':(80,), 'holdout':(100,), 'challenge':(200,)}[k])]
            # Different families cannot accidentally share a filename when rendering two learn variants.
            freeze(docs,path)
        output[k]={'sha256':sha(docs),'docs':len(docs),'columns':sum(len(d['columns']) for d in docs),
                   'judgements':Counter(c['judgement'] for d in docs for c in d['columns'])}
    package=public()
    if not (OUT/'public-sources-panel.json').is_file():
        freeze(package,OUT/'public-sources-panel.json')
    elif read_panel(OUT,'public-sources')!=package:
        raise ValueError('The public evidence differs from its frozen panel')
    output['public']=[{'id':d['id'],'kind':d['source_kind'],'sha256':d['source_sha256']} for d in package]
    files={f.name:sha256(f.read_bytes()).hexdigest() for f in sorted(SOURCE.glob('*')) if f.is_file()}
    freeze({'splits':output,'source_files':files},OUT/'study-manifest.json')
    return output


if __name__=='__main__':
    print(json.dumps(prepare(),ensure_ascii=False))


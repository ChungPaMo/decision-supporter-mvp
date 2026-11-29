"""Freeze new forms based on published synthetic workbook structures in this repository."""
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from random import Random

from openpyxl import Workbook

from evaluate_mapping_hold_reset import prep_independent, read_frozen
from mapping_classifier_corpus import run_range
from mapping_generalization_data import freeze
from mapping_hold_reset_data import make_panel, marks
from mapping_hold_resume_confirmation import panel as prior_d
from mapping_hold_resume_data import frozen_panel as prior_c


OUT = Path('.artifacts/mapping-research/hold-optimize-20261126')
# Source families follow the observed flat, block and ERP BOM and stock structures.
# Names, coordinates, and role labels are only used to make and audit the reference.
FORMS = (
    ('shop-kitting', 'flat-cut', 'bom', 'Made article no|Kit piece number|Issue draw per finished piece|Input issue UOM|Order raised for', 'product_id component_id qty_per unit !order'),
    ('controls', 'flat-cut', 'bom', 'Build article ID|Line item component number|Required per fitment|Supplier part code|Measured usage unit', 'product_id component_id qty_per !party unit'),
    ('swage', 'flat-cut', 'bom', '완제품 식별번호|조립 자재코드|제품 한 개당 필요량|원자재 계량 단위|견적 업체 식별자', 'product_id component_id qty_per unit !party'),
    ('prototype', 'released-block', 'bom', 'Pre-release formulation ticket|SKU made|Feed inputs SKU|Normal output reference count|Withdrawal per production series|Issued lot unit|Handling loss fraction|Approved revision', 'bom_id product_id component_id base_qty qty_per unit scrap_rate bom_version'),
    ('fr-assembly', 'released-block', 'bom', 'Référence nomenclature|Identifiant produit assemblé|Identifiant matière d’entrée|Matière consommée par lot|Unité matière|Unité du produit assemblé', 'bom_id product_id component_id qty_per unit unit-parent'),
    ('jp-spec', 'released-block', 'bom', '構成管理番号|完成品コード|投入部品番号|基準数量当たり使用量|使用部品の単位|納入先コード', 'bom_id product_id component_id qty_per unit !party'),
    ('roll-release', 'line-measure', 'bom', 'Parent key|Material reel code|Metered requirement for each build|Linear issue denomination|Output item measure|Batch ref issuer', 'product_id component_id qty_per ~linear_unit unit-parent !ticket'),
    ('wire-calc', 'line-measure', 'bom', 'Article built ID|Consumed wire SKU|Usage per standard bundle|Withdrawal units|Unit of finished product|Discard share as decimal', 'product_id component_id qty_per unit unit-parent scrap_rate'),
    ('surface', 'line-measure', 'bom', 'Part number output|Input part locator|Quantity of material per basis|Basis output qty|Output unit|Surface measurement unit', 'product_id component_id qty_per base_qty unit-parent ~linear_unit'),
    ('weld-hierarchy', 'erp-level', 'bom', 'Breakdown level|External buying code|Assembly child SKU|Consumption under node|Unit of issued child|Local row ordinal', '~level !party component_id ~nested_qty unit ~subline'),
    ('press-tier', 'erp-level', 'bom', 'Indent index|Purchased part identifier|Nested net requirement|Netting unit of input|Pallet position code|Title of component', '~level component_id ~nested_qty unit !location !remark'),
    ('repair-tree', 'erp-level', 'bom', 'Ebene|Kennung der Baugruppe|Bauteilcode|Berechnete Menge der Unterposition|Komponenteneinheit|Einheit der Baugruppe', '~level product_id component_id ~nested_qty unit unit-parent'),
    ('cutover', 'engineering', 'bom', 'Document index number|Finished stock code|Component stock code|Baseline built qty|Component withdrawal for baseline lot|Effective start date|Last usable date|Change edition tag', 'bom_id product_id component_id base_qty qty_per valid_from valid_to bom_version'),
    ('retainer', 'engineering', 'bom', 'Item manufactured code|Stock component part number|BOM row counter|Consumption per fixture|Input U/M|Delivery order ID|Completion yield fraction', 'product_id component_id line_no qty_per unit !order ~yield'),
    ('balance', 'stock-reconcile', 'inventory', 'Available physical qty|Location slot reference|Stock item identification|Total physically counted|Committed against current issue|Count snapshot calendar date|Unit of inventory', 'available_qty !location item_id on_hand_qty allocated_qty as_of_date unit'),
    ('fr-stock', 'stock-reconcile', 'inventory', 'Identifiant de l’article|Emplacement entrepôt|Stock compté|Quantité libre à sortir|Quantité réservée pour sortie|Date du constat|Unité de magasin', 'item_id !location on_hand_qty available_qty allocated_qty as_of_date unit'),
    ('jp-stock', 'stock-reconcile', 'inventory', '棚卸品番|実棚数|引当済み数量|利用可能な数量|実棚日|保管場所コード', 'item_id on_hand_qty allocated_qty available_qty as_of_date !location'),
    ('bin-round', 'count-log', 'inventory', 'Bin count article tag|Customer reference code|Observed quantity in bin|Inventory census day|Dimension of quantities|Cycle count aisle ID', 'item_id !party on_hand_qty as_of_date unit !location'),
    ('kr-count', 'count-log', 'inventory', '물품 표준코드|창고 구역 식별번호|실사보유량|실사 확인일|재고량 단위|공급사 품번', 'item_id !location on_hand_qty as_of_date unit !party'),
    ('storage-spot', 'count-log', 'inventory', 'Article stocked token|Count verified|Count closure calendar day|Storage measure for coils|Planned delivery quantity|Shipping order ref', 'item_id on_hand_qty as_of_date ~linear_unit !receipt !order'),
    ('order-actual', 'mixed-operations', 'inventory', 'Buyer ID|Item reference warehouse stock|Physical stock at close|Amount booked for picking|Inbound order units|Issued inventory statement date', '!party item_id on_hand_qty allocated_qty !receipt as_of_date'),
    ('outbound', 'mixed-operations', 'inventory', 'Part held SKU|Current units on hand|Offsite shipment quantity|Units immediately releasable|Reserved for this allocation|Ledger count date|Shipment ticket', 'item_id on_hand_qty !receipt available_qty allocated_qty as_of_date !ticket'),
    ('allocation', 'mixed-operations', 'inventory', 'Actual inventory line item|Receipt forecast day|Count of material present|Allocation after expected replenishment|Measurement unit on book|Physical count recorded on|Vendor account key', 'item_id !delivery on_hand_qty ~projection unit as_of_date !party'),
    ('audit-mini', 'exception-balance', 'inventory', 'Receiver identification|Item code|Actual balance at freeze|Required reorder target|Inventory valuation amount|Audit day of physical inventory', '!party item_id on_hand_qty !threshold !cost as_of_date'),
    ('safety', 'exception-balance', 'inventory', 'Material identifier in stores|Safety target units|Physical counted available now|Physical counted total|Inventory review calendar date|Locked for confirmed issues|Customer ordering reference', 'item_id !threshold available_qty on_hand_qty as_of_date allocated_qty !order'),
    ('scope', 'exception-balance', 'inventory', 'Inhouse article no|Reserved stock forecast|Warehouse slot ID|Real stock count|Full count date|Count value denomination|Receiving clerks ID', 'item_id ~projection !location on_hand_qty as_of_date unit !party'),
)


def matrix(number, count):
    rng = Random(834127 + number * 2197)
    pack = rng.sample(range(2450, 9800), 15)
    for i in range(count):
        group = next(n for n, end in enumerate((4, 9, 12, 17, 23)) if i < end)
        store = rng.randrange(70, 1400)
        reserved = rng.randrange(store + 1)
        qty = round(rng.randrange(3, 20000) / 100, 2)
        loss = rng.randrange(1, 144) / 1000
        start = date(2043, 1, 1) + timedelta(days=17 * group)
        yield {'product_id': f'W{pack[group]}-{number:02}', 'component_id': f'G{rng.randrange(10000, 80000)}-{i%4}',
               'bom_id': f'RF{pack[group]}-A', 'item_id': f'I{rng.randrange(11000, 95000)}-{i%3}',
               'qty_per': qty, 'base_qty': pack[group] % 60 + 5, 'line_no': (i - (0, 4, 9, 12, 17)[group]) * 5 + 5,
               'unit': ('g', 'EA', 'kg', 't')[number % 4], 'unit-parent': 'EA', '~linear_unit': 'm',
               'bom_version': f'EDIT-{2+group}', 'valid_from': start, 'valid_to': start + timedelta(days=460),
               'scrap_rate': loss, '~yield': 1-loss, '~level': ('.1','..2','...3')[i%3], '~subline': i%3+1,
               '~nested_qty': qty, 'on_hand_qty': store, 'allocated_qty': reserved, 'available_qty': store-reserved,
               'as_of_date': date(2044, number%12+1, 21), '~projection': store+56+i*15,
               '!location': f'RACK-{number%3}-{i%6}', '!party': f'PT-{pack[6+i%7]}', '!order': f'TK{i+3712}-O',
               '!ticket': f'HM{number}{i:03}', '!receipt': i*21+130, '!threshold': 100+i%3+number,
               '!remark': 'line of inspection plan', '!cost': qty*43.5+21, '!delivery': start+timedelta(days=91+i)}


def final_panel():
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT/'external-form-panel.json'
    books = OUT/'external-form-workbooks'
    books.mkdir(exist_ok=True)
    if path.exists():
        saved = read_frozen(path)
        if any(sha256((books/d['file']).read_bytes()).hexdigest() != d['source_sha256'] for d in saved['data']):
            raise ValueError('Frozen XLSX changed')
        return saved
    documents = []
    for i, (name, family, scope, headings, annotated) in enumerate(FORMS):
        labels, roles = headings.split('|'), annotated.split()
        pairs = list(zip(labels, roles, strict=True))
        book_path = books/(name+'.xlsx')
        height = 13+i%8
        start = 3+i%3
        head = 5+i%5
        sheet = ('Issued document','Review table','Detail register')[i%3]
        note = ('Materials requirement and inventory', 'Manufacturing control evidence', 'Operations reconciliation')[i%3]
        if not book_path.exists():
            book = Workbook()
            book.active.title = 'Instructions'
            table = book.create_sheet(sheet)
            table.merge_cells(start_row=2, start_column=start, end_row=2, end_column=start+len(pairs)-1)
            table.cell(2, start, note)
            for index, (label, _) in enumerate(pairs, start):
                table.cell(head, index, label)
            for row_no, payload in enumerate(matrix(i,height),head+1):
                for index, (_, role) in enumerate(pairs,start):
                    table.cell(row_no,index,payload[role])
            table.cell(head+height+2,start,'Archive review')
            book.save(book_path)
            book.close()
        raw = book_path.read_bytes()
        digest = sha256(raw).hexdigest()
        area = {'sheet':sheet,'header_row':head,'first_col':start,'last_col':start+len(pairs)-1,
                'data_start_row':head+1,'data_end_row':head+height}
        view,error = run_range(book_path.name,raw,digest,area,[note])
        if view is None or [c['header'] for c in view['columns']] != labels:
            raise ValueError((book_path.name,error))
        gold = []
        for column,(label,role) in enumerate(pairs,start):
            state,target,why = marks(role,scope)
            gold.append({'col':column,'header':label,'state':state,'target':target,'role':why})
        documents.append({'family':name,'source_family':family,'scope':scope,'file':book_path.name,
                          'source_sha256':digest,'view':view,'gold':gold,'table':area})
    freeze(documents,path)
    return read_frozen(path)


def prepare():
    final = final_panel()
    earlier = make_panel()+make_panel('validation')+prior_c()['data']+prior_d()['data']
    print('Frozen forms',len(final['data']),final['sha256'],flush=True)
    if not (OUT/'external-features.joblib').exists():
        prep_independent('external',panel=final['data'],output=OUT,earlier=earlier)


if __name__ == '__main__':
    prepare()

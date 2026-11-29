"""Anchored public sources and newly authored company-like transfer forms."""
import csv
from datetime import date
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree

from mapping_generalization_data import DIRECT, NON, TRANSFORM, UNKNOWN, document, freeze
from mapping_research_data import csv_bytes

OUT = Path('.artifacts/mapping-research/generalization-improvement')
PUBLIC = OUT / 'public'
URLS = {
    'weekly.zip': ('https://archive.ics.uci.edu/static/public/396/sales+transactions+dataset+weekly.zip', 'CC BY 4.0'),
    'car-parts.zip': ('https://zenodo.org/records/4656022/files/car_parts_dataset_with_missing_values.zip?download=1', 'CC BY 4.0'),
    'cnc.csv': ('https://zenodo.org/records/10853254/files/Data_from_2022-02-14.csv?download=1', 'CC BY 4.0'),
    **{f'odoo-{name}.xml': (f'https://raw.githubusercontent.com/odoo/odoo/17.0/addons/{name}/data/{name}_demo.xml', 'LGPL-3.0')
       for name in ('mrp', 'stock', 'product', 'purchase')},
    'erp-purchase.json': ('https://raw.githubusercontent.com/frappe/erpnext/v15.0.0/erpnext/buying/doctype/purchase_order_item/purchase_order_item.json', 'GPL-3.0'),
    'erp-job.json': ('https://raw.githubusercontent.com/frappe/erpnext/v15.0.0/erpnext/manufacturing/doctype/job_card/job_card.json', 'GPL-3.0'),
}


def spec(name, entity, title, columns, rows, **source):
    return document(name, entity, title, [c[0] for c in columns], rows, [c[1] for c in columns], **source)


def archive_reader(path):
    with ZipFile(path) as archive:
        name, = archive.namelist()
        return archive.read(name).decode('cp1252')


def public_data(directory=PUBLIC):
    sources = {f: {'url': url, 'license': license_, 'sha256': sha256((directory / f).read_bytes()).hexdigest()}
               for f, (url, license_) in URLS.items()}
    for identifier in ('car', 'cnc'):
        metadata = json.loads((directory / (identifier+'-meta.json')).read_bytes())
        if metadata['metadata']['license']['id'] != 'cc-by-4.0':
            raise ValueError('Unexpected Zenodo licence')
    weekly = list(csv.DictReader(StringIO(archive_reader(directory/'weekly.zip'))))
    columns = [('Product_Code', 'product_id'), *[(f'W{i}', TRANSFORM) for i in range(12)],
               ('MIN', NON), ('MAX', NON), ('Normalized 0', NON), ('Normalized 1', NON)]
    observed = [spec('weekly-sales', 'monthly_demand', 'Sales Transactions Weekly',
                     columns, [[r[k] for k,_ in columns] for r in weekly[:64]],
                     source_file='weekly.zip', sheet='CSV', template_expected='sales_ledger',
                     note='Product_Code is reusable. Week buckets have no dates in the original table; do not convert to months.')]
    with (directory/'cnc.csv').open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))[:64]
    cnc_columns = [(k, NON) for k in ('DateTime','CoolantFlow','ProgramStatus','ProgramDetail','ToolNumber',
                                      'OverrideSpindle','OverrideFeed','FeedRate','SpindleSpeed','Production')]
    observed.append(spec('cnc-series', 'monthly_demand', 'CNC milling machine telemetry',
                         cnc_columns, [[r[k] for k,_ in cnc_columns] for r in rows],
                         source_file='cnc.csv', sheet='CSV', template_expected=None,
                         note='Control. Machine process signals and events do not represent the selected monthly-demand route.'))
    # TSF series identifiers and monthly semantics come from the publisher.
    # Dates are reconstructed from its documented 1998-01 start. No filling missing quantities.
    tsf = [line.split(':', 1) for line in archive_reader(directory/'car-parts.zip').splitlines()
           if line and not line.startswith(('#', '@'))]
    monthly_rows = [(name, date(1998 + i//12, i%12+1, 1).strftime('%Y-%m'), value)
                    for name, series in tsf[:5] for i, value in enumerate(series.split(',')[:18]) if value != '?']
    derived = [spec('car-parts-tsf-long', 'monthly_demand', 'Car parts monthly sales',
                    [('series_name','product_id'), ('observation_month','period'), ('value','demand_qty')],
                    monthly_rows, source_file='car-parts.zip', sheet='TSF derived', template_expected='monthly_demand',
                    note='Long-form view of monthly observations. Series ID is anonymized and is not a verified company master key.')]

    def records(file, model):
        root = ElementTree.parse(directory/file)
        return [dict([('@id', item.get('id'))] + [(f.get('name'), f.get('ref') or f.get('eval') or (f.text or '').strip())
                                                 for f in item.findall('field')])
                for item in root.iter('record') if item.get('model') == model]

    def add(file, model, name, entity, title, cols, route, note, *, row_filter=None):
        data = records(file, model)
        if row_filter:
            data = [r for r in data if row_filter <= r.keys()]
        if not data:
            raise ValueError(f'Missing source demo records for {model}')
        derived.append(spec(name, entity, title, cols, [[r.get(k) for k,_ in cols] for r in data],
                            source_file=file, sheet=model, template_expected=route, note=note))

    for file, title in [('odoo-product.xml','Catalog product record'), ('odoo-mrp.xml','Manufactured product demo')]:
        add(file, 'product.product', file.replace('.xml','')+'-items', 'product', title,
            [('default_code','product_id'), ('name','product_name'), ('uom_id',TRANSFORM),
             ('categ_id',UNKNOWN), ('weight',NON), ('standard_price',NON), ('list_price',NON)],
            'product', 'Demo product rows. External UOM ref needs a dictionary before direct registration.',
            row_filter={'default_code', 'name'})
    for file in ('odoo-stock.xml','odoo-mrp.xml'):
        add(file,'stock.quant',file.replace('.xml','')+'-quants','inventory','Stock quant count',
            [('product_id','item_id'),('inventory_quantity','on_hand_qty'),('location_id',NON),('lot_id',NON)],
            'inventory','Demo physical counts per item and location. No date is supplied; aggregation/location scope needs confirmation.')
    # Link BOM lines to parents; source x/y references remain intact. Qty is per Odoo BOM reference lot.
    parents = {r['@id']:r for r in records('odoo-mrp.xml','mrp.bom')}
    bom_rows = []
    for line in records('odoo-mrp.xml','mrp.bom.line'):
        parent = parents.get(line['bom_id'].split('.')[-1], {})
        bom_rows.append([line['bom_id'], parent.get('product_tmpl_id'), line['product_id'], line['product_qty'],
                         line['product_uom_id'], line.get('sequence'), line.get('operation_id')])
    derived.append(spec('odoo-bom-joined', 'bom', 'Manufacturing BoM components',
                        [('bom_id','bom_id'), ('product_tmpl_id','product_id'), ('product_id','component_id'),
                         ('product_qty',TRANSFORM), ('product_uom_id',TRANSFORM), ('sequence',UNKNOWN), ('operation_id',NON)],
                        bom_rows, source_file='odoo-mrp.xml', sheet='mrp.bom + mrp.bom.line', template_expected='bom',
                        note='Qty refers to its BOM base, which is absent from the XML values. Do not infer base qty or default sequence.'))
    add('odoo-mrp.xml','mrp.production','odoo-mfg-orders','monthly_demand','Manufacturing orders',
        [('product_id','product_id'),('product_qty',NON),('bom_id',NON),('date_start',NON),
         ('location_src_id',NON),('location_dest_id',NON)], None,
        'Manufacturing quantities are not monthly demand. The chosen route only permits measuring accidental direct suggestions.')
    add('odoo-purchase.xml','purchase.order','odoo-purchase-orders','monthly_demand','Purchase order entry',
        [('partner_id',NON),('date_order',NON),('user_id',NON),('company_id',NON)], None,
        'Document-level purchase order. Receipt scheduling is a separate contract.')

    for file, route, title, keys in [
        ('erp-purchase.json','monthly_demand','Purchase Order Item',
         ('item_code','qty','received_qty','uom','schedule_date','rate','amount')),
        ('erp-job.json','monthly_demand','Job Card manufacturing operations',
         ('production_item','for_quantity','total_completed_qty','planned_start_date','workstation','operation')),
    ]:
        schema = json.loads((directory/file).read_bytes())
        known = {f['fieldname']:f['label'] for f in schema['fields'] if f.get('label')}
        fields = [(known[key], 'product_id' if key == 'production_item' else NON) for key in keys if key in known]
        derived.append(spec(file.replace('.json',''),route,title,fields,[['']*len(fields)], source_file=file,
                            sheet=schema['name'], template_expected=None, note='Schema-only route control. No rows were published in this source.'))
    return observed, derived, sources


# One form per contract/export convention. Labels describe the visible cells in the
# stated workflow. Ambiguous internal abbreviations and out-of-scope fields stay explicit.
COMPANY_FORMS = [
 ('warehouse-free','inventory','Closing bin balances',
  [('Article no.','item_id'),('Gross stock','on_hand_qty'),('Committed to deliveries','allocated_qty'),
   ('Uncommitted to orders','available_qty'),('Effective at','as_of_date'),('Stockkeeping UoM','unit'),('Material issue price',NON)]),
 ('inventory-reservations','inventory','Physical check results',
  [('Cat. of stock','item_type'),('Inventory Part Ref','item_id'),('At date (local)','as_of_date'),
   ('Saldos contados','on_hand_qty'),('UoM','unit'),('CumOrdersQty',NON)]),
 ('warehouse-asia','inventory','창고 실사 마감 성적표',
  [('창고 자산번호','item_id'),('장부 실사 기준년월일','as_of_date'),('총 계수치','on_hand_qty'),
   ('배정 잠금수','allocated_qty'),('미배정 잔고','available_qty'),('측정 기준','unit'),('ZZ2',UNKNOWN)]),
 ('inventory-mixed','inventory','Inventar física / warehouse',
  [('Produkt-Kennz.','item_id'),('Stichtag','as_of_date'),('Istbestand','on_hand_qty'),
   ('Reserviert','allocated_qty'),('Verfügbar','available_qty'),('Einheit','unit'),('Lagerwert EUR',NON)]),
 ('inventory-return','inventory','Stock audit after customer returns',
  [('Inventory code','item_id'),('Inventory snapshot day','as_of_date'),('Counted units','on_hand_qty'),
   ('Returned units',NON),('U/M (stock)','unit'),('Pending transfer in',NON)]),
 ('balance-api','inventory','Balance extract from stores service',
  [('stock_item_ref','item_id'),('stocktake_date','as_of_date'),('count_total_q','on_hand_qty'),
   ('count_booked_q','allocated_qty'),('count_free_q','available_qty'),('count_uom','unit'),('projected_qty',NON)]),
 ('inventory-flags','inventory','在庫調査倉庫',
  [('部品番号','item_id'),('棚卸日','as_of_date'),('棚卸総数','on_hand_qty'),
   ('供給可能数','available_qty'),('基準計量単位','unit'),('着荷予定',NON),('Z9',UNKNOWN)]),
 ('catalog-prest','product','Product sales catalog',
  [('Catalog item no.','product_id'),('Public product label','product_name'),('Inventory measure','base_unit'),
   ('Safety inventory minimum','safety_stock_qty'),('Production recipe key',NON)]),
 ('catalog-fabric','product','완제품 출하 목록',
  [('판매 기준 제품 번호','product_id'),('출하 전표용 이름','product_name'),('판매품 재고 보관 단위','base_unit'),
   ('운영 보유 하한치','safety_stock_qty'),('정가',NON)]),
 ('catalog-export-mixed','product','Catalog of goods for shipping',
  [('Cód producto','product_id'),('Nombre venta','product_name'),('Unid. del item','base_unit'),
   ('Stk SS tgt','safety_stock_qty'),('External selling group',UNKNOWN)]),
 ('catalog-nounit','product','Current sellable article master',
  [('Pos. SKU','product_id'),('Short order text','product_name'),('Min inventory level','safety_stock_qty'),
   ('Sale unit price',NON)]),
 ('material-stores','material','Stores raw-material registrations',
  [('Purchasing part reference','material_id'),('Stores line description','material_name'),('Stores base measure','base_unit'),
   ('Reserve target at stores','safety_stock_qty'),('Reorder lot size',NON)]),
 ('material-names','material','자재 기준정보 원부자재표',
  [('조달용 원료 식별번호','material_id'),('원재료 전체명','material_name'),('원료의 입출고 단위','base_unit'),
   ('수급 부족 방지량','safety_stock_qty'),('공급사 관할 코드',NON)]),
 ('material-multilingual','material','Artikelregister for supplied ingredients',
  [('Rohstoff nr.','material_id'),('Texto del insumo','material_name'),('Medida base','base_unit'),
   ('Sicherheitsbestand','safety_stock_qty'),('Einkaufspreis',NON)]),
 ('material-codebook','material','Component master import',
  [('RM_NO_INT','material_id'),('RM_NOMEN','material_name'),('UM_BASIS','base_unit'),('MIN_BUFFER','safety_stock_qty'),
   ('MX12',UNKNOWN),('MinBuyPack',NON)]),
 ('monthly-sales-a','monthly_demand','Monthly demand commitments',
  [('FG reference','product_id'),('Customer order month','period'),('Month total units requested','demand_qty'),
   ('Demand measure','unit'),('Forecast amount KRW',NON)]),
 ('monthly-bucket-03','monthly_demand','라인별 월간 수요 플랜',
  [('수요관리 대상 제품 번호','product_id'),('오더 예정년월','period'),('합의된 월별 수요물량','demand_qty'),
   ('수량 집계단위','unit'),('행사 힌트',UNKNOWN)]),
 ('monthly-bucket-fr','monthly_demand','Prévision mensuelle des ventes',
  [('Réf produit fini','product_id'),('Mois de demande','period'),('Volume mensuel prévu','demand_qty'),
   ('Unité de commande','unit'),('Montant prévisionnel',NON)]),
 ('monthly-xls-extract','monthly_demand','S&OP month commitments',
  [('AID_SOP','product_id'),('M0onth','period'),('SOP committed vol.','demand_qty'),('E.U.','unit'),
   ('Ship already',NON),('Credit return',NON)]),
 ('invoice-events','monthly_demand','Invoice line transactions (daily)',
  [('Item ref (sale)','product_id'),('Line item caption','product_name'),('Posting moment',TRANSFORM),
   ('Line units',TRANSFORM),('Discount value',NON),('Cancellation reason',NON)]),
 ('yield-mix-bom','bom','Versioned assembly component matrix',
  [('BoM Ref No','bom_id'),('Host article no.','product_id'),('Row k','line_no'),('Input stock ref','component_id'),
   ('Parts per finished article','qty_per'),('Finished units per batch','base_qty'),('Issue measure','unit'),
   ('Fraction written off','scrap_rate'),('Parts price',NON)]),
 ('bom-atelier','bom','Nomenclature de fabrication et pertes',
  [('Fiche recette clé','bom_id'),('Article fabriqué réf.','product_id'),('Ingrédient réf.','component_id'),
   ('Qté par pièce','qty_per'),('Unité de dosage','unit'),('Taux chute',TRANSFORM),('Position de ligne','line_no')]),
 ('bom-jp','bom','部品表 製造部',
  [('組立明細ID','bom_id'),('親部品コード','product_id'),('子品番','component_id'),('単位当り数量','qty_per'),
   ('使用単位','unit'),('改訂符号','bom_version'),('行番号','line_no'),('副資材金額',NON)]),
 ('bom-shop','bom','Work center parts and batch release',
  [('Recipe ticket code','bom_id'),('End item stock no.','product_id'),('Issued material SKU','component_id'),
   ('Consumption factor per unit','qty_per'),('Measure in recipe','unit'),('Start applicability date','valid_from'),
   ('Revision marker','bom_version'),('Budgeted consumption',NON)]),
 ('bom-internal','bom','Approved mix specification',
  [('R-XI designation','bom_id'),('ASSY_PART','product_id'),('C-PN supply','component_id'),
   ('QNT_PROC','qty_per'),('MES_UDM','unit'),('RATIO-A',UNKNOWN),('RATIO-B',UNKNOWN)]),
 ('purchase-backlog','monthly_demand','Purchase backlog for inbound supply',
  [('Vendor order ref',NON),('Requested receipt date',NON),('Open purchase units',NON),
   ('Cost extended',NON),('Supplier item key',NON)]),
 ('mes-output','monthly_demand','Production output shift report',
  [('Process order id',NON),('Final item ref','product_id'),('Units made',NON),('Expected ship date',NON),
   ('Shift scrap rate',NON),('Machine runtime hours',NON)]),
]


def company_data():
    def sample(field, f, i, col, title):
        if field == TRANSFORM:
            if 'assembly' in title.lower() or 'nomenclature' in title.lower():
                return f'{i+2}%'
            return f'2044-01-{i+2:02} 07:10:00' if col == 2 else str(9-i)
        if field == NON:
            return ['LOCAL-P0', f'{11+i}.36', 'informational', '19', '27', f'{i+3:.2f}', f'{i+10}.78'][col%7]
        if field == UNKNOWN:
            return str(53+i) if col%2 else f'E8-{i+1:02}'
        if field.endswith('_id'):
            prefix = {'material_id':'X', 'item_id':'QT', 'product_id':'EX', 'component_id':'CP', 'bom_id':'MX'}[field]
            return f'{prefix}{f:03}/{i+8}' if f%5 else f'00{f:02}{i+8}'
        if field.endswith('_name'):
            return f'{["Fiber spool", "Die-cast stirrup", "Falzblech", "Clamp plate"][(i+f)%4]} {i+1}'
        if field == 'period':
            return f'2044-{i+1:02}'
        if field in ('as_of_date','valid_from','valid_to'):
            return f'2043-11-{i+3:02}'
        if field in ('unit','base_unit'):
            return 'EA' if f%2 else 'kg'
        return {'item_type':'PRODUCT','bom_version':f'I-{f%3}.r2','line_no':str(i*10+10),'scrap_rate':'0.0472',
                'on_hand_qty':str(102+i*9), 'available_qty':str(96+i*7),'allocated_qty':str(6+i*2),
                'safety_stock_qty':str(22+i), 'qty_per':f'{i+1}.3337', 'base_qty':'15',
                'demand_qty':str(112+33*i)}[field]

    output = []
    for index, (name, entity, title, columns) in enumerate(COMPANY_FORMS):
        route = 'sales_ledger' if name == 'invoice-events' else None if name in ('purchase-backlog','mes-output') else entity
        rows = [[sample(label, index, i, col, title) for col, (_, label) in enumerate(columns)] for i in range(6+index%4)]
        output.append(spec(name,entity,title,columns,rows,template_expected=route,sheet='CSV',
                           note='New company-like candidate; intended field independently specified in the authored table.'))
    return output


def build_packs():
    OUT.mkdir(parents=True, exist_ok=True)
    observed, derived, sources = public_data()
    packs = {'public_observed': observed, 'public_derived': derived, 'company_synthetic':company_data()}
    entries = {}
    for label, docs in packs.items():
        directory = OUT / label
        directory.mkdir(exist_ok=True)
        for doc in docs:
            raw = csv_bytes(doc)
            path = directory / (doc['id']+'.csv')
            if path.exists() and path.read_bytes() != raw:
                raise ValueError(f'Frozen form bytes have changed: {path.name}')
            if not path.exists():
                path.write_bytes(raw)
            doc['table_sha256'] = sha256(raw).hexdigest()
        entries[label] = freeze(docs, OUT / (label+'-panel.json'))
    freeze(sources, OUT/'public-provenance.json')
    return entries


if __name__ == '__main__':
    print(build_packs())

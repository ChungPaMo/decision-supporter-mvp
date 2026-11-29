"""Offline source manifests and separately authored generalization panels."""
import csv
from datetime import date, datetime
from hashlib import sha1, sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook

from app.ingest.parsing import FileError
from app.ingest.profiling import parse_analysis_file
from app.ingest.xlsx_layout import inspect_xlsx
from contracts.interfaces.xlsx import XlsxTableSelection
from mapping_research_data import sha

OUT = Path('.artifacts/mapping-research/generalization')
PUBLIC = OUT / 'public'
DIRECT = 'DIRECT'
NON = 'NON_MATCH'
TRANSFORM = 'TRANSFORM'
UNKNOWN = 'UNADJUDICATED'

SOURCES = {
    'retail.zip': ('https://archive.ics.uci.edu/static/public/352/online+retail.zip', 'CC BY 4.0'),
    'garments.zip': ('https://archive.ics.uci.edu/static/public/597/productivity+prediction+of+garment+employees.zip', 'CC BY 4.0'),
    'kicad_bom.csv': ('https://raw.githubusercontent.com/vulcan-forge/sourccey-electrical/main/manufacturing/sourccey-v1.3.8/bom/kicad_bom.csv', 'CERN-OHL-S-2.0'),
    'jlcpcb_bom.csv': ('https://raw.githubusercontent.com/vulcan-forge/sourccey-electrical/main/manufacturing/sourccey-v1.3.8/bom/jlcpcb_bom.csv', 'CERN-OHL-S-2.0'),
    **{name: ('https://raw.githubusercontent.com/frappe/erpnext/v15.0.0/' + path, 'GPL-3.0')
       for name, path in {
           'erp-bin.json': 'erpnext/stock/doctype/bin/bin.json',
           'erp-bom-item.json': 'erpnext/manufacturing/doctype/bom_item/bom_item.json',
           'erp-bom-records.json': 'erpnext/manufacturing/doctype/bom/test_records.json',
           'erp-workorder.json': 'erpnext/manufacturing/doctype/work_order/work_order.json',
       }.items()},
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def display(value):
    if isinstance(value, datetime):
        return value.isoformat(' ')
    if isinstance(value, date):
        return value.isoformat()
    return '' if value is None else str(value)


def document(key, route, title, headers, rows, labels, *, family=None, **source):
    """Keep gold beside the source on disk. The runner passes only its explicit input view to scorers."""
    cols = []
    for i, (header, label) in enumerate(zip(headers, labels, strict=True)):
        field = label if label not in (NON, TRANSFORM, UNKNOWN) else None
        cols.append({'header': header, 'values': [display(row[i]) for row in rows],
                     'expected': field, 'judgement': DIRECT if field else label})
    return dict(id=key, family=family or key, entity=route, title=title, columns=cols, **source)


def public_panels(directory=PUBLIC):
    manifest = {key: dict(url=url, license=license_, sha256=digest(directory / key))
                for key, (url, license_) in SOURCES.items()}
    metadata = json.loads((directory / 'bom-files.json').read_bytes())
    for entry in metadata:
        if entry['name'] in ('kicad_bom.csv', 'jlcpcb_bom.csv'):
            data = (directory / entry['name']).read_bytes()
            if sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest() != entry['sha']:
                raise ValueError('Upstream hardware BOM blob differs from the listed release file')
    with ZipFile(directory / 'retail.zip') as source:
        retail = load_workbook(BytesIO(source.read('Online Retail.xlsx')), read_only=True, data_only=True)
        sheet = retail.active
        headers, *rows = list(sheet.iter_rows(min_row=1, max_row=65, values_only=True))
        retail.close()
    # Documented customer identifier omitted. Quantity and date are event inputs to aggregation.
    selectors = [i for i, value in enumerate(headers) if value != 'CustomerID']
    retail_labels = {'StockCode': 'product_id', 'Description': 'product_name',
                     'Quantity': TRANSFORM, 'InvoiceDate': TRANSFORM,
                     'InvoiceNo': NON, 'UnitPrice': NON, 'Country': NON}
    actual = [document('uci-retail', 'monthly_demand', 'Sales transaction ledger',
                       [headers[i] for i in selectors], [[row[i] for i in selectors] for row in rows],
                       [retail_labels[headers[i]] for i in selectors], source_file='retail.zip',
                       scope='Partially reusable product columns. Whole file requires explicit ledger aggregation.')]
    with ZipFile(directory / 'garments.zip') as source:
        headers, *rows = list(csv.reader(StringIO(source.read('garments_worker_productivity.csv').decode('utf-8-sig'))))
    actual.append(document('uci-garments', 'monthly_demand', 'Garment floor team productivity',
                           headers, rows[:64], [NON] * len(headers), source_file='garments.zip',
                           scope='Forced-route rejection control. Shift productivity / WIP is outside the selected contract.'))
    # CAD quantities per assembly are directly interpretable. Component identifiers need a company code crosswalk.
    for name, delimiter in [('kicad_bom.csv', ';'), ('jlcpcb_bom.csv', ',')]:
        with (directory / name).open(encoding='utf-8-sig', newline='') as stream:
            headers, *rows = list(csv.reader(stream, delimiter=delimiter))
        count = len([h for h in headers if h.strip()])
        labels = {'Id': 'line_no', 'Designator': NON, 'Footprint': NON, 'Quantity': 'qty_per',
                  'Designation': UNKNOWN, 'Supplier and ref': UNKNOWN, 'Comment': UNKNOWN, 'JLCPCB Part #': TRANSFORM}
        actual.append(document(name.removesuffix('.csv'), 'bom', 'Published CAD bill of materials',
                               headers[:count], [row[:count] for row in rows], [labels[h] for h in headers[:count]],
                               family='sourccey-hardware', source_file=name,
                               scope='Single assembly counts. Vendor designators do not establish internal component identity.'))

    def erp_names(name):
        return {entry['fieldname']: entry for entry in json.loads((directory / name).read_bytes())['fields']}

    # BOM fixture has official demo rows, separate from actual commercial observations.
    child_schema = erp_names('erp-bom-item.json')
    records = json.loads((directory / 'erp-bom-records.json').read_bytes())
    flattened = []
    for record in records:
        for child in record['items']:
            flattened.append([record.get('item'), record.get('quantity'), record.get('is_active'),
                              *[child.get(name) for name in ('item_code', 'qty', 'stock_uom', 'amount', 'rate', 'source_warehouse')]])
    erp = [document('erpnext-bom', 'bom', 'ERPNext Bill of Materials',
                    ['parent.item', 'parent.quantity', 'parent.is_active',
                     *[child_schema[key]['fieldname'] for key in ('item_code', 'qty', 'stock_uom', 'amount', 'rate', 'source_warehouse')]],
                    flattened, ('product_id', 'base_qty', 'is_active', 'component_id', TRANSFORM, UNKNOWN, NON, NON, NON),
                    source_file='erp-bom-records.json', scope='Child qty is per parent batch and must be interpreted with its UOM.')]
    # For inventory and work order, only official field layouts are public here.
    # Empty values are deliberate; these panels measure header-only behavior separately.
    for key, name, route, title, annotations in [
        ('erpnext-bin', 'erp-bin.json', 'inventory', 'ERPNext warehouse bin',
         [('item_code', 'item_id'), ('warehouse', NON), ('stock_uom', 'unit'), ('actual_qty', 'on_hand_qty'),
          ('reserved_qty', TRANSFORM), ('reserved_qty_for_production', NON), ('projected_qty', NON), ('ordered_qty', NON),
          ('valuation_rate', NON), ('stock_value', NON)]),
        ('erpnext-workorder', 'erp-workorder.json', 'monthly_demand', 'ERPNext work order',
         [(key, NON) for key in ('production_item', 'qty', 'produced_qty', 'bom_no', 'stock_uom',
                                 'actual_start_date', 'planned_end_date', 'material_transferred_for_manufacturing', 'status')]),
    ]:
        schema = erp_names(name)
        names = [schema[field]['label'] for field, _ in annotations]
        erp.append(document(key, route, title, names, [[''] * len(names)], [label for _, label in annotations],
                            source_file=name, scope='Official field schema without data rows. Header-only semantic reference.'))
    return actual, erp, manifest


# Workbook-first challenge. Each row and column is specified from the source document perspective.
# Short codes without a defensible interpretation are UNKNOWN even if the intended contract is known.
WORKBOOKS = [
    ('yard-count', [('On site', 'inventory', 'Warehouse cycle count', ('Tag №','计数', '割当', 'Pack','XK-4','Close at'),
                    [('R09-7',18,4,'EA',8,'2040-11-04'),('R09-8',24,1,'EA',7,'2040-11-04')],
                    ('item_id','on_hand_qty','allocated_qty','unit',UNKNOWN,'as_of_date'))]),
    ('quality-returns', [('Disposition','inventory','Stock balance and disposition',
                         ('Item code','Quantity','Qty sold reversal','Snapshot','Count basis','Reserve code'),
                         [('QM-J7',180,-11,'2041-02-01','EA','Z143'),('QM-K2',43,-1,'2041-02-01','EA','Z242')],
                         ('item_id','on_hand_qty',NON,'as_of_date','unit',UNKNOWN))]),
    ('ambiguous-balances', [('Section A','inventory','Q3 warehouse count',
                            ('Lot tag','COL-X','COL-Y','Unit','Material number','Cutoff (YYYY-MM-DD)'),
                            [('RT-S1',150,125,'kg','MR-N42','2041-10-31'),('RT-S2',70,32,'kg','MR-N46','2041-10-31')],
                            (NON,UNKNOWN,UNKNOWN,'unit','item_id','as_of_date'))]),
    ('invoice-not-demand', [('Bookings','monthly_demand','Item sales ledger',
                           ('Article #','DocDate','Qty','Rebate','SKU descr','QTY Flag'),
                           [('ST-Q42','2042-01-04',-4,30,'Toner sample','credit'),('ST-Q49','2042-01-06',5,30,'Paper sample','paid')],
                           ('product_id',TRANSFORM,TRANSFORM,NON,'product_name',UNKNOWN))]),
    ('plan-shortcodes', [('Board','monthly_demand','M-04 demand by fiscal month',
                          ('A/P key','m-Ref','QF','E/H','CF','volume $'),
                          [('LTT-0F','2042-04',14,'EA','A',1400),('LTT-0G','2042-05',32,'EA','B',3800)],
                          (UNKNOWN,'period','demand_qty','unit',UNKNOWN,NON))]),
    ('bad-planning-column', [('Demand','monthly_demand','Quarterly demand upload',
                             ('SKU番号','Mth','volum è','Order date','Currency'),
                             [('SHIP-A','2041-04','11 ea','2041-02-02','EUR'),('SHIP-B','2041-05','pending','2041-02-03','EUR')],
                             ('product_id','period',TRANSFORM,NON,NON))]),
    ('recipe-swap', [('Drawdown','bom','Resin assembly recipe',
                     ('Build ref','Main (FP)','RM / 原料','Menge je Stück','Reste %','Zähleinheit','Platz','Total cost'),
                     [('RX-A1','OUT-L3','RAW-350',1.72,'2%','kg',10,107),('RX-B2','OUT-L8','RAW-420',3.02,'3%','kg',20,480)],
                     ('bom_id','product_id','component_id','qty_per',TRANSFORM,'unit','line_no',NON))]),
    ('ambiguous-consumption', [('Recipe','bom','Staged parts table',
                               ('Ref','Part ref','Qty','Qty 2','Mfr PN','Period','Rev.','U/M'),
                               [('REC-R','RM-K4',1.2,1.7,'VEND-T0','2040-07-08','rC','m'),
                                ('REC-S','RM-K5',1.7,1.2,'VEND-T1','2040-09-01','rD','m')],
                               ('bom_id','component_id',UNKNOWN,UNKNOWN,TRANSFORM,UNKNOWN,'bom_version','unit'))]),
    ('two-sheets', [
        ('Plant run','monthly_demand','Production shift output',('Ref','PCS','Technician','Work date','Scrap'),
         [('FN-38',132,'Shift A','2041-03-01',5),('FN-41',120,'Shift B','2041-03-02',2)],
         (NON,NON,NON,NON,NON)),
        ('Plan v B','monthly_demand','Next month demand',('Ref','PCS','Mkt','Plan Month','UOM'),
         [('FN-39',252,'West','2041-03','EA'),('FN-50',312,'West','2041-04','EA')],
         ('product_id','demand_qty',NON,'period','unit')),
    ]),
    ('same-sheet-mixed', [
        ('Memo','material','Purchase material catalogue',('Obj ro.','Libellé','UdM','Floor','Vendor #'),
         [('BZ-R7','Canvas bleu','m',20,'VX-6'),('BZ-R9','Toile orange','m',25,'VX-7')],
         ('material_id','material_name','base_unit','safety_stock_qty',NON)),
        ('Memo','inventory','Physical warehouse snapshot',('Obj ro.','Floor','Quantité nette','都合','Closed day','Ue'),
         [('BZ-R7',9,7,2,'2042-02-13','m'),('BZ-R9',23,21,2,'2042-02-13','m')],
         ('item_id',UNKNOWN,'available_qty',UNKNOWN,'as_of_date','unit')),
    ]),
    ('catalog-no-unit', [('Stock groups','product','Artikelstamm für Versand',
                          ('ArticleNr.','Benennung','Désig court','A6','Min reserve','Retail price'),
                          [('P-CL-A','Tissu special','A','Group X',20,355),('P-CL-B','Folie','B','Group Y',30,105)],
                          ('product_id','product_name',UNKNOWN,UNKNOWN,'safety_stock_qty',NON))]),
    ('raw-codes', [('Input parts','material','Raw material reference list',
                   ('Mat No.','maetiral descr','U.ö.M.','MOQ','SS-PCS','Price/Pack'),
                   [('I-655','Raw strip','EA',120,27,190.80),('I-657','Paper wrapper','EA',80,13,30.50)],
                   ('material_id','material_name','base_unit',NON,'safety_stock_qty',NON))]),
    ('duplicated-headers', [('Extract','inventory','Latest stock count',
                            ('SKU','Qty','Qty','U/M','Date'),
                            [('X-80',0,7,'EA','2040-09-05'),('X-81',22,8,'EA','2040-09-07')],
                            ('item_id',UNKNOWN,UNKNOWN,'unit','as_of_date'))]),
    ('formats-and-zero', [('Master','product','Internal product master',
                         ('Item númer','Titre produit','Uds.','SS cantidad','Date created'),
                         [('0000710','Alpha casing','EA','none','2041-02-03'),('0000711','Beta casing','EA',7,'2041-02-05')],
                         ('product_id','product_name','base_unit',TRANSFORM,NON))]),
]


def workbook_panel(directory):
    directory.mkdir(parents=True, exist_ok=True)
    docs, import_results = [], []
    for key, specs in WORKBOOKS:
        book = Workbook()
        book.remove(book.active)
        book.properties.created = book.properties.modified = datetime(2040, 1, 1)
        window = []
        next_rows = {}
        for name, entity, title, headers, rows, labels in specs:
            sheet = book[name] if name in book else book.create_sheet(name)
            starting = next_rows.get(name, 2)
            first = 2
            last = first + len(headers) - 1
            sheet.merge_cells(start_row=starting, start_column=first, end_row=starting, end_column=last)
            sheet.cell(starting, first, title)
            for j, text in enumerate(headers, first):
                sheet.cell(starting + 2, j, text)
            for k, row in enumerate(rows, starting + 3):
                for j, value in enumerate(row, first):
                    sheet.cell(k, j, value)
            stop = starting + 2 + len(rows)
            sheet.cell(stop + 1, first, 'Checked outside selected range')
            next_rows[name] = stop + 4
            window.append((name, entity, title, starting + 2, stop, first, last, headers, labels))
        stream = BytesIO()
        book.save(stream)
        raw = stream.getvalue()
        path = directory / (key + '.xlsx')
        if not path.exists():
            path.write_bytes(raw)
        raw = path.read_bytes()
        fingerprint = sha256(raw).hexdigest()
        try:
            default = parse_analysis_file(path.name, raw)
            defaults = {s.name: [h.display for h in s.header] for s in default.sheets}
        except FileError as error:
            defaults = {'error_type': type(error).__name__}
        for index, (name, entity, title, header_row, last_row, first, last, headers, labels) in enumerate(window):
            sel = XlsxTableSelection(source_sha256=fingerprint, sheet=name, header_row=header_row,
                                     data_start_row=header_row + 1, data_end_row=last_row, first_col=first, last_col=last)
            blocked = None
            try:
                parsed, = parse_analysis_file(path.name, raw, sel).sheets
                extracted = [cell.display for cell in parsed.header]
                if [cell.name for cell in parsed.header] != list(headers):
                    raise ValueError(f'Parsed columns differ from authored table {key}/{name}')
                body = [[cell.value for cell in row.cells] for row in parsed.rows]
                rows = [r.row for r in parsed.rows]
            except FileError as error:
                # Gold for otherwise valid columns stays in the end-to-end denominator.
                # A blocked table is scored without candidates.
                blocked = error.code
                extracted = headers
                rows = list(range(header_row + 1, last_row + 1))
                body = [[book[name].cell(row, col).value for col in range(first, last+1)] for row in rows]
            docs.append(document(f'{key}-{index}', entity, title, extracted, body, labels, family=key,
                                 source_file=path.name, source_sha256=fingerprint, selection=sel.model_dump(mode='json'),
                                 structure='mixed' if len(specs)>1 else 'merged_document_heading', parse_blocked=blocked))
            import_results.append({'id': docs[-1]['id'], 'default_headers': defaults.get(name, []),
                                   'selected_headers': extracted, 'source_sha256': fingerprint,
                                   'selected_range': sel.model_dump(mode='json'), 'rows': rows, 'parse_blocked': blocked})
    return docs, import_results


def composite_header_probe(directory):
    """Audit a genuine two-level header separately from the single-header ranking corpus."""
    directory.mkdir(parents=True, exist_ok=True)
    name = 'grouped-physical.xlsx'
    path = directory / name
    if not path.exists():
        book = Workbook()
        sheet = book.active
        sheet.title = 'Bin report'
        sheet.append(['Cycle count'])
        sheet.append(['Items', 'Physical', None, 'Committed', None])
        sheet.merge_cells('B2:C2')
        sheet.merge_cells('D2:E2')
        sheet.append(['Article', 'Qty', 'U/M', 'Qty', 'U/M'])
        sheet.append(['C-099', 47, 'EA', 17, 'EA'])
        sheet.append(['C-101', 28, 'EA', 6, 'EA'])
        book.save(path)
    raw = path.read_bytes()
    layout = inspect_xlsx(name, raw, 'Bin report', 1, 5, 1, 5)
    selection = XlsxTableSelection(source_sha256=layout.source_sha256, sheet='Bin report', header_row=3,
                                   data_start_row=4, data_end_row=5, first_col=1, last_col=5)
    try:
        parsed = parse_analysis_file(name, raw)
        default_headers = [h.display for h in parsed.sheets[0].header]
    except FileError as error:
        default_headers = [error.code]
    try:
        selected = parse_analysis_file(name, raw, selection)
        selected_headers = [h.display for h in selected.sheets[0].header]
        status = 'PARSED'
    except FileError as error:
        selected_headers, status = [], error.code
    return {'source_sha256': layout.source_sha256, 'merged_ranges': layout.window.merged_ranges,
            'default_headers': default_headers, 'selected_headers': selected_headers, 'selection_status': status,
            'layout_cells': [c.model_dump(mode='json') for c in layout.window.cells], 'approval_available': False}


# Independently authored flat forms for calibration. Split by complete form vocabulary.
# Candidate models and template evaluation never ingest calibration labels.
CALIBRATION = [
    ('product', 'Sales article reference', 'Full article designation', 'Primary item unit', 'Target stock floor'),
    ('inventory','Warehouse item reference','Total physical stock','Releaseable stock','Reserved for picking','Counting unit','Balance date'),
    ('material','Materials registry code','Material caption','Stock issue unit','Inventory threshold'),
    ('monthly_demand','FG registry code','Month for plan','Demand units by month','Planning unit'),
    ('bom','Recipe ref','Parent part code','Raw component code','Quantity per output','Base quantity','Component row','Dose unit'),
    ('product','出荷製品番','記事品名','基本単位','安全在庫'),
    ('inventory','部品品目番号','棚在庫総数','引当後の可用数','割当数','在庫単位','集計基準日'),
    ('material','原材料番号','材料名','材料基準単位','最低在庫'),
    ('monthly_demand','製品管理番号','受注見込月','月次所要数','集計単位'),
    ('bom','配合表番号','完成品アイテムコード','子部品番号','製品一点当たり材料数','基準ロット数','部品行番号','原料単位'),
    ('product','Vare produkt nr.','Nome de artigo vendável','Unidade de stock','Estoque mínimo'),
    ('inventory','Spare tag code','Cant. existencias físicas','Disponible neto','Reservado previo','Unidad de almacén','Fecha de corte'),
    ('material','Código insumo','Nome da matéria','Unidad material','Estoque segurança'),
    ('monthly_demand','Referência produto','Mes demanda planificada','Volumen exigido mensual','Unidad demanda'),
    ('bom','Código de receta','Artículo superior','Clave de materia','Uso por pieza','Lote de referencia','Posición componente','Unidad insumo'),
    ('product','출하 목록 관리번호','판매품 상세명','제품 수불 단위','결품 방지 기준량'),
    ('inventory','실사 장부 품목번호','재고 물리 수량','재고 출고 여유량','선정된 예약 재고','실사 수불 단위','기준 스냅샷 일자'),
    ('material','사급 자재 관리 품번','가공 자재 기록명','자재 취급 단위','자재 수급 유지량'),
    ('monthly_demand','계획 상품 관리번호','월간 계획 소속월','판매 계획 수요 물량','수요 계량 단위'),
    ('bom','배합 표준 키','조립 모품번','투입부품 코드','제품별 순소모 수량','배합 로트 표준량','부품행 일련순서','소모량 단위'),
]
CAL_TARGETS = {
    'product': ('product_id','product_name','base_unit','safety_stock_qty'),
    'inventory': ('item_id','on_hand_qty','available_qty','allocated_qty','unit','as_of_date'),
    'material': ('material_id','material_name','base_unit','safety_stock_qty'),
    'monthly_demand': ('product_id','period','demand_qty','unit'),
    'bom': ('bom_id','product_id','component_id','qty_per','base_qty','line_no','unit'),
}


def calibration_panels():
    groups = {'fit': [], 'risk': []}
    for family, (entity, *headers) in enumerate(CALIBRATION):
        split = 'fit' if family // 5 in (0, 2) else 'risk'
        for variant in range(3):
            targets = CAL_TARGETS[entity]
            rows = []
            for i in range(4 + variant):
                data = {'product_id': f'PX-{i + family:03}', 'material_id': f'MX-{i+2:02}',
                        'component_id': f'INP-{i+2:02}', 'item_id': f'TAGS-{i+4:02}', 'bom_id':f'RCP-{family+i:02}',
                        'product_name':f'Flat collar type {i+1}', 'material_name':f'Cast film {i+1}',
                        'unit':'EA','base_unit':'EA','period':f'2039-{i+1:02}','as_of_date':f'2039-03-{i+5:02}',
                        'on_hand_qty':62+i*5,'available_qty':40+i*3,'allocated_qty':22+i*2,
                        'safety_stock_qty':13+i,'qty_per': f'{i+1}.74','base_qty':10 + 5*variant,
                        'line_no':i+1,'demand_qty':80+i*8+variant}
                rows.append([data[field] for field in targets] + [4 + i, 75.5 + i] )
            out = (['Posted invoice quantity','Actual unit cost'] if split == 'fit'
                   else ['Purchase open amount','Sale return pieces'])
            labels = [*targets, NON, NON]
            cols = [*headers, *out]
            if variant == 1:
                cols.reverse()
                labels.reverse()
                rows = [r[::-1] for r in rows]
            if variant == 2:
                cols, labels = cols[1:], labels[1:]
                rows = [row[1:] for row in rows]
            groups[split].append(document(f'cal-{family}-{variant}',entity, f'{entity} ledger',cols,rows,labels,
                                          family=f'cal-form-{family}'))
    return groups


def freeze(value, path):
    payload = {'sha256': sha(value), 'data': value}
    serialized = json.dumps(payload, ensure_ascii=False, indent=2)
    if path.exists() and json.loads(path.read_bytes()) != json.loads(serialized):
        raise ValueError(f'Frozen input changed: {path.name}')
    if not path.exists():
        path.write_text(serialized + '\n', encoding='utf-8')
    return payload['sha256']

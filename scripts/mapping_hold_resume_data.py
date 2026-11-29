"""Freeze a new panel of given BOM and inventory tables before policy selection."""
import argparse
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from random import Random

from openpyxl import Workbook

from mapping_classifier_corpus import run_range
from mapping_generalization_data import freeze
from mapping_hold_reset_data import marks
from mapping_research_data import sha


OUT = Path('.artifacts/mapping-research/hold-resume-20261126')

# Independently authored forms. Roles and workbook names are never model inputs.
FORMS = (
    ('c-brake', 'bom', 'Stamped fittings, shop issue worksheet', 'U/M for purchased input|Defined lot output|Part being built|Detail sequence|Net debit for master lot|Vendor reference|Material SKU', 'unit base_qty product_id line_no qty_per !vendor component_id'),
    ('c-line', 'bom', 'Linear seal and rail issue authority', 'Part executed|Part withdrawn|Net amount per planned build|Linear measure of withdrawals|Sequence in master', 'product_id component_id qty_per ~linear_unit line_no'),
    ('c-sap', 'bom', 'Ersatzteilübersicht der Werkstufe', 'Stufe|Bauteilkennung|Menge im Unterbau|Entnahme-Einheit|Beschreibung', '~level component_id ~nested_qty unit !remark'),
    ('c-lab', 'bom', 'Blend charge standard release', 'Mix ticket ref|Feedstock identification|Article manufactured|Mass issued for nominal batch|Normal batch output|Goods made U/M|Mass U/M|Yield percentage', 'bom_id component_id product_id qty_per base_qty unit-parent unit ~yield'),
    ('c-custom', 'bom', '다품종 조립 투입 기준', '부자재 관리코드|상위 조립품 식별번호|단위 생산당 투입량|정상 생산 기준 개수|구매처 품번|소모 자재 단위', 'component_id product_id qty_per base_qty !supplier unit'),
    ('c-revision', 'bom', 'Engineering issue with a fixed shop baseline', 'Effective until|Finished part number|Master issue revision|Effective from|Purchase unit price|Child part ID|Input measure|Standard parts consumed', 'valid_to product_id bom_version valid_from !cost component_id unit qty_per'),
    ('c-tooling', 'bom', 'Fixture issue list', 'Assembly SKU|Consumable item code|Usage per set|Repeated detail position|Fraction of material scrapped|Recovery fraction', 'product_id component_id qty_per line_no scrap_rate ~yield'),
    ('c-chemical', 'bom', 'Batch control packet, process stores', 'Master recipe ID|Acabado código|Material de entrada ID|Cantidad base terminada|Input unit|Total for an arbitrary lot|Normalized withdrawal quantity per standard run', 'bom_id product_id component_id base_qty unit ~nested_qty qty_per'),
    ('c-audit', 'bom', 'Materials declaration for insulating assembly', 'Line ordinal|Material part identifier|Build article ID|Nominal completed volume|Material consumed by nominal volume|Material issue scale|Accounting value', 'line_no component_id product_id base_qty qty_per unit !cost'),
    ('c-jp', 'bom', '材料使用票 改訂', '完成品 品番|投入材料コード|基準数量あたりの消費量|投入材料計量単位|良品率|有効開始日|有効終了日', 'product_id component_id qty_per unit ~yield valid_from valid_to'),
    ('c-convert', 'bom', 'Subassembly ledger with indented material lines', 'Depth|Local line number|Component code|Subassembly debit amount|Finished item unit|Part consumed unit', '~level ~subline component_id ~nested_qty unit-parent unit'),
    ('c-rework', 'bom', 'Substitution batch requisition', 'Product to be built ID|Input stock item ID|Net consumption per scheduled unit|Finished part measure|Component unit|Secondary shop valuation', 'product_id component_id qty_per unit-parent unit !cost'),
    ('c-stock', 'inventory', 'Material stores closeout ledger', 'SKU reviewed|Balance counted on premises|Ready to issue after reservation|Booked against orders now|Inventory close date|Measurement for stock|Due in by next close', 'item_id on_hand_qty available_qty allocated_qty as_of_date unit !inbound'),
    ('c-night', 'inventory', 'Onsite materials, shift custody and commitments', 'Bin merchandise code|Allocated for dispatch|Actual balance inspected|Units of measure for storage|Date the inventory was counted|Pending arrival amount', 'item_id allocated_qty on_hand_qty unit as_of_date !inbound'),
    ('c-wip', 'inventory', 'Work cell and stores quantities', 'Stocked article code|Shop floor WIP|Confirmed physical stock count|Supply outstanding|Snapshot day|Store balance UOM', 'item_id !wip on_hand_qty !inbound as_of_date unit'),
    ('c-free', 'inventory', 'Stores: reconciliation of free and allocated material', 'SKU|Physically held units|Reserved for pending orders|Free inventory to issue|Bin location|Stock count date', 'item_id on_hand_qty allocated_qty available_qty !bin as_of_date'),
    ('c-kr-stock', 'inventory', '자재 현장 실사 및 출고 잔고', '보유 품목코드|실사 수량|즉시 출고 가용량|출고 확보량|실사 기준일|재고 계량단위|예상 입고량', 'item_id on_hand_qty available_qty allocated_qty as_of_date unit !inbound'),
    ('c-fr', 'inventory', 'Inventaire de clôture des articles', 'Identifiant article|Stock compté physiquement|Stock libre disponible|Quantité réservée|Date du comptage|Unité de stockage|Valorisation du lot', 'item_id on_hand_qty available_qty allocated_qty as_of_date unit !cost'),
    ('c-transit', 'inventory', 'Confirmed balance with transit quantity attached', 'Article number in stock|Current physical count|Expected inbound date|Delivery volume|Stock audit day|Storage U/M', 'item_id on_hand_qty !delivery_date !inbound as_of_date unit'),
    ('c-split', 'inventory', 'External procurement run and inventory record side by side', 'Vendor code|Part code on shelf|Counted actual stock|Commitments against existing balance|Space identifier|Audit date|Stock unit', '!vendor item_id on_hand_qty allocated_qty !bin as_of_date unit'),
    ('c-coil', 'inventory', 'Measured coil lengths in stores', 'Article code for reel stock|Actual count balance|Inventory date|Units of length for stock|Projected available after arrivals', 'item_id on_hand_qty as_of_date ~linear_unit ~projected'),
    ('c-minimum', 'inventory', 'Point-in-time operating balance', 'Item master reference|Recorded physical units|Open purchase order balance|Service floor reorder level|Current reservations|Physical counting date', 'item_id on_hand_qty !inbound !threshold allocated_qty as_of_date'),
    ('c-reserve', 'inventory', 'Reserve quantities from planning projection', 'Merchandise code|Physical count|Reserving department forecast|Reserved stock estimated|Receipt timing|Inventory count performed on', 'item_id on_hand_qty ~projected ~projection_reserve !delivery_date as_of_date'),
    ('c-actual', 'inventory', 'Stores audit for packed goods', 'Article key under custody|Count verified in warehouse|On hold for shipment|Available for physical release|Inventory counted on|Stock basis unit|Supplier identifier', 'item_id on_hand_qty allocated_qty available_qty as_of_date unit !supplier'),
)


def records(number):
    rng = Random(142960811 + number * 3217)
    refs = rng.sample(range(1008, 9999), 80)
    for i in range(21):
        lot = i // 6
        component = f'RM-{refs[(i * 3) % 27]:04d}-P'
        physical = rng.randint(15, 9000)
        allocated = rng.randrange(physical + 1)
        end = date(2029, 12, 31)
        scrap = round(rng.uniform(.001, .080), 4)
        yield {
            'bom_id': f'KIT-{refs[51 + lot]}', 'product_id': f'FG-{refs[55 + lot]}-L',
            'component_id': component, 'item_id': component, 'line_no': 10 + i % 6 * 10,
            'qty_per': round(rng.uniform(1.01, 280), 3), 'base_qty': (17, 32, 81, 23)[lot],
            'bom_version': f'V-{refs[64 + lot]}', 'valid_from': date(2028, 10, 1) + timedelta(days=lot * 48),
            'valid_to': end + timedelta(days=lot), 'scrap_rate': scrap,
            'unit': ('kg', 'g', 'EA', 't')[number % 4], 'unit-parent': 'EA', '~linear_unit': 'm',
            '~yield': round(1 - scrap, 4), '~level': ('.1', '..2', '...3')[i % 3], '~subline': i % 3 + 1,
            '~nested_qty': round(rng.uniform(3.05, 250), 3), '~projection_reserve': physical + i * 12,
            'on_hand_qty': physical, 'available_qty': physical - allocated, 'allocated_qty': allocated,
            'as_of_date': date(2030, (number % 12) + 1, 16), '~projected': physical + rng.randint(30, 400),
            '!bin': f'LOC-{refs[37 + i % 6]}', '!vendor': f'VEN-{refs[41 + i % 6]}',
            '!supplier': f'VEN-{refs[46 + i % 4]}', '!remark': 'Subassembly order link',
            '!cost': round(rng.uniform(63, 12500), 2), '!inbound': rng.randint(4, 1000),
            '!threshold': 17 + i % 4 * 25, '!wip': rng.randint(1, 500),
            '!delivery_date': date(2031, (number % 12) + 1, 2) + timedelta(days=i % 7),
        }


def frozen_panel():
    from evaluate_mapping_hold_reset import read_frozen

    manifest = OUT / 'challenge-panel.json'
    books = OUT / 'workbooks'
    books.mkdir(parents=True, exist_ok=True)
    if manifest.exists():
        saved = read_frozen(manifest)
        for form in saved['data']:
            if sha256((books / form['file']).read_bytes()).hexdigest() != form['source_sha256']:
                raise ValueError('Frozen workbook changed')
        return saved
    panel = []
    for i, (name, scope, title, labels, roles) in enumerate(FORMS):
        headers, fields = labels.split('|'), roles.split()
        pairs = list(zip(headers, fields, strict=True))
        rows = list(records(i))
        sheet = ('Batch chain', 'Custody audit', 'Released detail')[i % 3]
        header = 7 + (i % 4)
        first = 2 + (i % 3)
        last = first + len(pairs) - 1
        file = books / (name + '.xlsx')
        if not file.exists():
            book = Workbook()
            book.active.title = 'Document register'
            book.active['B2'] = 'For internal inspection'
            table = book.create_sheet(sheet)
            table.merge_cells(start_row=2, end_row=2, start_column=first, end_column=last)
            table.cell(2, first, title)
            for j, (label, role) in enumerate(pairs, first):
                table.cell(header, j, label)
                for k, values in enumerate(rows, header + 1):
                    cell = table.cell(k, j, values[role])
                    if isinstance(values[role], date):
                        cell.number_format = 'yyyy-mm-dd'
            table.cell(header + len(rows) + 2, first, 'Approved by materials desk')
            book.save(file)
            book.close()
        raw = file.read_bytes()
        digest = sha256(raw).hexdigest()
        geometry = {'sheet': sheet, 'header_row': header, 'first_col': first, 'last_col': last,
                    'data_start_row': header + 1, 'data_end_row': header + len(rows)}
        view, issue = run_range(file.name, raw, digest, geometry, [title])
        if view is None or [column['header'] for column in view['columns']] != headers:
            raise ValueError((name, issue))
        gold = []
        for j, (label, role) in enumerate(pairs, first):
            state, target, explanation = marks(role, scope)
            gold.append({'col': j, 'header': label, 'state': state, 'target': target, 'role': explanation})
        panel.append({'family': name, 'file': file.name, 'scope': scope, 'view': view, 'gold': gold,
                      'table': geometry, 'source_sha256': digest})
    freeze(panel, manifest)
    return {'data': panel, 'sha256': sha(panel)}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.parse_args()
    saved = frozen_panel()
    print('Frozen forms', len(saved['data']), saved['sha256'])

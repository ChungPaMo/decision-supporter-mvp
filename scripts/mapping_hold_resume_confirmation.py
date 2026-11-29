"""Validate the final repair on newly authored forms without changing the earlier study."""
import argparse
from hashlib import sha256
from pathlib import Path
import re

import joblib
from openpyxl import Workbook
from threadpoolctl import threadpool_limits

from evaluate_mapping_hold_reset import aggregate, independent_columns, original_columns, panel_columns, prep_independent, promoted, read_frozen
from evaluate_mapping_hold_resume import POLICY, code_sha, compare, is_valid, outcome_rows, prior_model, variants
from evaluate_mapping_research import write
from mapping_classifier_corpus import run_range
from mapping_generalization_data import freeze
from mapping_hold_reset_data import make_panel, marks
from mapping_hold_resume_data import OUT, frozen_panel, records
from mapping_hold_resume_policy import (
    FORECAST, OTHER_ID, REPEAT_BASE, date_shape, eligible, grouped_measure, header, identity_shape,
    is_input, is_measure, is_parent, labelled_identity, repeated_parent, table_groups, unit_shape,
)


FORMS = (
    ('fixture', 'bom', 'Assembly number|Raw materials article|Count needed for one set|Stock U/M|Revision record', 'product_id component_id qty_per unit bom_version'),
    ('stamp', 'bom', 'SKU to manufacture|Blank identifier|Quantity consumed per piece|Basis qty produced|Cost of blank|Blank unit of measure', 'product_id component_id qty_per base_qty !cost unit'),
    ('rod', 'bom', 'Material SKU|Part transformed|Usage per lot|Input linear unit|Output item U/M|Vendor part ref', 'component_id product_id qty_per ~linear_unit unit-parent !vendor'),
    ('board', 'bom', 'Reference list code|Finished product ID|Input reference code|Basis of finished run|Gross withdrawal per batch|Withdrawal unit|Shop loss fraction', 'bom_id product_id component_id base_qty qty_per unit scrap_rate'),
    ('jp', 'bom', '完成部品コード|使用資材品番|基準あたり投入量|明細番号|使用材単位|予定合計費', 'product_id component_id qty_per line_no unit !cost'),
    ('local', 'bom', '조립품 코드|소요 자재 식별|기준당 자재 사용 수량|자재 단위|폐기량 비율|거래처 관리번호', 'product_id component_id qty_per unit scrap_rate !supplier'),
    ('span', 'bom', 'Parent ID|Item pulled from stores|Start of effectivity|End of effectivity|Consumables per build|Goods received date', 'product_id component_id valid_from valid_to qty_per !delivery_date'),
    ('indent', 'bom', 'Nesting hierarchy|Part stock ID|Line position at this depth|Subassembly consumption|Component counting unit|Assembly unit', '~level component_id ~subline ~nested_qty unit unit-parent'),
    ('fr-bom', 'bom', 'Code du produit fini|Référence matière consommée|Quantité matière par série|Unité matière|Prix catalogue', 'product_id component_id qty_per unit !cost'),
    ('bins', 'inventory', 'Shelf item tag|Vendor part number|Units verified physically|Released for issue|Stock held against orders|Date of store audit|Bin code', 'item_id !vendor on_hand_qty available_qty allocated_qty as_of_date !bin'),
    ('asof', 'inventory', 'Product identifier in stock|Observed inventory count|Date expected at dock|Count date|Warehouse UoM|Arrival quantity', 'item_id on_hand_qty !delivery_date as_of_date unit !inbound'),
    ('kr', 'inventory', '품목 식별 코드|실사 완료일|실사 잔고 수량|출고 예약량|자재 출고 가능량|자재 단위|보관 위치 코드', 'item_id as_of_date on_hand_qty allocated_qty available_qty unit !bin'),
    ('forecast', 'inventory', 'Stock part identifier|On-hand actual|Projected reservation amount|Balance count day|Stock unit|Safety stock service limit', 'item_id on_hand_qty ~projection_reserve as_of_date unit !threshold'),
    ('linear', 'inventory', 'Coil stock article number|Physical quantity in stores|Count reference day|Length tracking unit|Purchase receipt count', 'item_id on_hand_qty as_of_date ~linear_unit !inbound'),
    ('fr-stock', 'inventory', 'Code article interne|Quantité comptée en magasin|Quantité réservée aux sorties|Date de comptage du stock|Unité du dépôt|Prix d’achat', 'item_id on_hand_qty allocated_qty as_of_date unit !cost'),
    ('custody', 'inventory', 'Trading company code|Store article code|Units physically present|Units pending dispatch|Stock survey day|Storage basis', '!supplier item_id on_hand_qty allocated_qty as_of_date unit'),
    ('freeqty', 'inventory', 'Merchandise identifier|Physical total balance|Available for immediate issue|Reserved quantity now|Date of physical check|Position identifier|Receipt count', 'item_id on_hand_qty available_qty allocated_qty as_of_date !bin !inbound'),
    ('separate', 'inventory', 'Part issued ID|Verified on hand|As-of date for warehouse|Future supply volume|Stores quantity U/M|Facility location code', 'item_id on_hand_qty as_of_date !inbound unit !bin'),
)

MANIFEST = OUT / 'confirmation-panel.json'
LOCK = OUT / 'confirmation-policy.json'
MATERIAL_ROLE = re.compile(r'materials?|feedstock|withdrawn|matière|bauteil|자재|材料', re.I)
OUTPUT_ROLE = re.compile(r'\bto be built\b|조립품|\bbuild.{0,12}(?:article|item)\b', re.I)
USE = re.compile(r'consum|draw|withdraw|use|usage|debit|투입|소요|사용|投入|消費', re.I)
PER = re.compile(r'\bper\b|기준|[량산]당|あたり|\bpar\b', re.I)
COUNT_DATE = re.compile(r'(?:inventory|stock|physical).{0,18}count.{0,18}(?:on|day|at|date|performed)', re.I)
EXTERNAL_ID = re.compile(r'\blocation\b|\bspace\b|supplier|vendor|customer|거래처', re.I)


def panel():
    base = OUT / 'confirmation-workbooks'
    base.mkdir(exist_ok=True, parents=True)
    if MANIFEST.exists():
        frozen = read_frozen(MANIFEST)
        for item in frozen['data']:
            if sha256((base / item['file']).read_bytes()).hexdigest() != item['source_sha256']:
                raise ValueError('Confirmation workbook changed')
        return frozen
    forms = []
    for i, (name, scope, headers, roles) in enumerate(FORMS):
        pairs = list(zip(headers.split('|'), roles.split(), strict=True))
        title = ('Controlled material issue and balance', 'Contrôle atelier et magasin', '현장 기준 제출자료')[i % 3]
        path = base / ('log-' + name + '.xlsx')
        sheet = 'Register copy'
        head = 11 + i % 3
        # Same data domains as C, new form structures, values, and a different row count.
        values = list(records(i + 300))[:17 + i % 3]
        geometry = {'sheet': sheet, 'header_row': head, 'first_col': 5, 'last_col': len(pairs) + 4,
                    'data_start_row': head + 1, 'data_end_row': head + len(values)}
        if not path.exists():
            book = Workbook()
            book.active.title = 'Notes'
            book.active['B2'] = title
            ws = book.create_sheet(sheet)
            ws['E2'] = title
            ws['E4'] = 'Issued and reviewed by stores'
            for x, (label, role) in enumerate(pairs, 5):
                ws.cell(head, x, label)
                for y, row in enumerate(values, head + 1):
                    ws.cell(y, x, row[role])
            book.save(path)
            book.close()
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        view, error = run_range(path.name, raw, digest, geometry, [title])
        if not view or [c['header'] for c in view['columns']] != [h for h, _ in pairs]:
            raise ValueError((path.name, error))
        truth = []
        for x, (label, role) in enumerate(pairs, 5):
            kind, field, why = marks(role, scope)
            truth.append({'col': x, 'header': label, 'state': kind, 'target': field, 'role': why})
        forms.append({'family': name, 'file': path.name, 'scope': scope, 'source_sha256': digest,
                      'table': geometry, 'view': view, 'gold': truth})
    freeze(forms, MANIFEST)
    return read_frozen(MANIFEST)


def refinement(column, group, mode):
    text = header(column)
    if other_role(text):
        return None
    if column.scope == 'inventory':
        return 'as_of_date' if COUNT_DATE.search(text) and date_shape(column) else None
    if mode == 'exclusions':
        return None
    parent = is_parent(text) or bool(OUTPUT_ROLE.search(text))
    component = is_input(text) or bool(MATERIAL_ROLE.search(text))
    ids = [c for c in group if c is not column and identity_shape(c) and not other_role(header(c))]
    parent_candidates = [c for c in ids if (is_parent(header(c)) or OUTPUT_ROLE.search(header(c))) and repeated_parent(c)]
    if not is_measure(text) and parent != component and identity_shape(column):
        if component and (labelled_identity(text) or parent_candidates):
            return 'component_id'
        if parent and repeated_parent(column) and (labelled_identity(text) or ids):
            return 'product_id'
    if not parent and is_measure(text) and unit_shape(column):
        free_units = [c for c in group if unit_shape(c) and not is_parent(header(c)) and not OUTPUT_ROLE.search(header(c))]
        if component or len(free_units) == 1:
            return 'unit'
    if ((PER.search(text) or REPEAT_BASE.search(text)) and USE.search(text) and not column.structure['depth']
            and len(parent_candidates) == 1 and grouped_measure(column, parent_candidates[0]) == 'per-line'):
        return 'qty_per'
    return None


def other_role(text):
    return bool(FORECAST.search(text) or OTHER_ID.search(text) or EXTERNAL_ID.search(text))


def refine(cases, prior, model):
    compared = variants(cases, prior, model)
    baseline = compared['prior'][0]
    initial, source = compared['context-correction']
    groups = table_groups(cases)
    for setting in ('exclusions', 'extra-roles'):
        results, evidence = [], []
        for column, old, chosen, meta in zip(cases, baseline, initial, source, strict=True):
            item = meta.copy()
            if column.record is not None:
                different = chosen.primary and old.primary != chosen.primary
                if different and column.scope == 'inventory' and other_role(header(column)):
                    chosen = old
                    item['veto'] = 'movement-or-external-identity'
                if chosen.primary is None:
                    peers = groups[column.identifier.rsplit(':', 1)[0]]
                    proposed = refinement(column, peers, setting)
                    if proposed and eligible(column, chosen, proposed):
                        chosen = promoted(chosen, proposed, 'context-refinement')
                        item['refined'] = proposed
            results.append(chosen)
            evidence.append(item)
        compared[setting] = results, evidence
    return compared


def sha_file(path):
    return sha256(path.read_bytes()).hexdigest()


def run(stage):
    saved = panel()
    old_c = frozen_panel()
    path = OUT / 'confirmation-features.joblib'
    if stage == 'prepare':
        if not path.exists():
            prep_independent('confirmation', panel=saved['data'], output=OUT,
                             earlier=make_panel() + make_panel('validation') + old_c['data'])
        print('Confirmation', len(saved['data']), saved['sha256'], flush=True)
        return
    prior, model = prior_model()
    prior_config = read_frozen(POLICY)
    if prior_config['data']['source_sha256'] != code_sha():
        raise ValueError('Round two source changed')
    hashes = {'panel': saved['sha256'], 'features': sha_file(path),
              'script': sha256(Path(__file__).read_bytes().replace(b'\r\n', b'\n')).hexdigest(),
              'round_two_policy': prior_config['sha256']}
    if stage == 'development':
        older_folds = {'original': original_columns()[0], 'retired-a': independent_columns(),
                       'retired-b': independent_columns('validation'),
                       'retired-c': panel_columns(old_c['data'], joblib.load(OUT/'challenge-features.joblib'), 'challenge')}
        metrics = {name: compare(cases, refine(cases, prior, model)) for name, cases in older_folds.items()}
        eligible_models = [name for name in ('exclusions', 'extra-roles', 'prior') if is_valid(metrics, name)]
        winner = min(eligible_models, key=lambda name: (metrics['retired-c'][name]['excess_hold'], metrics['retired-b'][name]['excess_hold']))
        write(OUT/'confirmation-development.json', {'metrics': metrics, 'selected': winner, 'eligible': eligible_models})
        print('Policy', winner, freeze(hashes | {'selected': winner}, LOCK), compact(metrics['retired-c']), flush=True)
        return
    locked = read_frozen(LOCK)
    if any(locked['data'][key] != value for key, value in hashes.items()):
        raise ValueError('Locked confirmation inputs changed')
    cases = panel_columns(saved['data'], joblib.load(path), 'confirmation')
    compared = refine(cases, prior, model)
    metrics = compare(cases, compared)
    selected = locked['data']['selected']
    post, evidence = compared[selected]
    base = compared['prior'][0]
    scopes = {}
    for scope in ('bom', 'inventory'):
        ids = [i for i, case in enumerate(cases) if case.scope == scope]
        scopes[scope] = {name: aggregate([cases[i] for i in ids], [decisions[i] for i in ids])
                         for name, decisions in (('prior', base), ('selected', post))}
    write(OUT/'confirmation-results.json', {'selected': selected, 'policy_sha256': locked['sha256'], 'metrics': metrics,
         'per_scope': scopes, 'column_changes': outcome_rows(cases, base, post, evidence)})
    print('Unseen confirmation', selected, compact(metrics), flush=True)


def compact(comparisons):
    return {name: tuple(m[k] for k in ('correct', 'wrong_total', 'excess_hold')) for name, m in comparisons.items()}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage', choices=('prepare', 'development', 'verify'))
    with threadpool_limits(limits=2):
        run(cli.parse_args().stage)

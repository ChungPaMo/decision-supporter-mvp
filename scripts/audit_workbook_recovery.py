"""Evaluate linkage, evidence retrieval, repair and example-driven transformation on the frozen corpus."""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from itertools import combinations
import json
from math import exp, log
from pathlib import Path
import re
from time import perf_counter
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import numpy as np
from rapidfuzz.fuzz import ratio
from sklearn.linear_model import LogisticRegression

from app.ingest.source_metadata import key_for, table_metadata
from app.ingest.validation import normalize_unit
from app.ingest.workbook_reference import preview
from app.ingest.xlsx_layout import open_selected_workbook
from contracts.interfaces.xlsx import XlsxTableSelection
from audit_workbook_link_evidence import TERMS, operation_date, operation_keys
from build_workbook_db_gold import load_fixture
from verify_midterm_corpus import INBOX, verify_inbox


GOLD_SHA = 'e972bb4260d30a839e238f43ba3ba94afa4449a7ccd653848518a4ff7348bbdf'
MASTER_FIELDS = ('품번', '품명', '계정구분', '재고단위', '안전재고량', '사용여부')
ITEM = re.compile(r'[A-Z][A-Z0-9]*-[A-Z0-9]+(?:-[A-Z0-9]+)*')
SHEET_NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
REQUIRED = {'BOM Version', 'Valid From', 'BOM Status', 'Is Active', 'as_of_date', 'snapshot_scope'}


def normalized(value):
    return str(value).strip() if value is not None else ''


def number(value):
    return Decimal(normalized(value).replace(',', ''))


@dataclass(frozen=True)
class MasterRow:
    book: str
    sheet: str
    row: int
    code: str
    name: str
    account: str
    unit: str
    safety: str
    enabled: str

    @property
    def values(self):
        return self.name, self.account, self.unit, self.safety, self.enabled


def inspect_structure(book, path, stats, findings):
    stats['files'] += 1
    stats['workbook_names'] += len(book.defined_names)
    stats['external_links'] += len(book._external_links)
    for name in ('created', 'modified', 'lastModifiedBy', 'title', 'subject', 'description', 'keywords', 'identifier'):
        stats['document_property_' + name] += bool(getattr(book.properties, name))
    with ZipFile(path) as archive:
        for name in archive.namelist():
            if not re.fullmatch(r'xl/worksheets/sheet\d+\.xml', name):
                continue
            for cell in ET.fromstring(archive.read(name)).iter(SHEET_NS + 'c'):
                if cell.find(SHEET_NS + 'f') is None:
                    continue
                value = cell.find(SHEET_NS + 'v')
                stats['formula_cache_populated'] += value is not None and bool(value.text)
    for sheet in book:
        stats['sheets_' + sheet.sheet_state] += 1
        stats['merged_ranges'] += len(sheet.merged_cells.ranges)
        stats['sheet_names'] += len(sheet.defined_names)
        stats['structured_tables'] += len(sheet.tables)
        stats['data_validation_rules'] += len(sheet.data_validations.dataValidation)
        columns = {i for dimension in sheet.column_dimensions.values() if dimension.hidden
                   for i in range(dimension.min, dimension.max + 1)}
        hidden_rows = {i for i, dimension in sheet.row_dimensions.items() if dimension.hidden}
        stats['hidden_column_slots'] += len(columns)
        stats['hidden_row_slots'] += len(hidden_rows)
        for cells in sheet.iter_rows():
            for cell in cells:
                if cell.value is None and not cell.comment:
                    continue
                if cell.hyperlink:
                    stats['hyperlinks'] += 1
                if cell.data_type == 'f':
                    expression = normalized(cell.value)
                    stats['formula_cells'] += 1
                    stats['formula_cross_sheet'] += '!' in expression
                    stats['formula_local_sum'] += bool(re.fullmatch(r'=SUM\([A-Z]+[0-9]+:[A-Z]+[0-9]+\)', expression, re.I))
                sources = []
                if sheet.sheet_state != 'visible':
                    sources.append(('hidden_sheet', normalized(cell.value)))
                elif cell.column in columns or cell.row in hidden_rows:
                    sources.append(('hidden_grid', normalized(cell.value)))
                if cell.comment:
                    sources.append(('comment', cell.comment.text))
                for kind, value in sources:
                    stats[kind + '_nonempty'] += bool(value)
                    matched = sorted(key for key, pattern in TERMS.items() if re.search(pattern, value, re.I))
                    label = key_for(value)
                    if matched or label in REQUIRED or kind in {'hidden_sheet', 'comment'}:
                        findings.append({'file': path.name, 'sheet': sheet.title, 'cell': cell.coordinate,
                                         'type': kind, 'terms': matched, 'label': label,
                                         'observed': value if kind != 'hidden_grid' or matched or label else ''})


def source_master(book, file):
    for sheet in book:
        if sheet.sheet_state != 'visible':
            continue
        columns = None
        for row_index, line in enumerate(sheet.iter_rows(values_only=True), 1):
            values = tuple(map(normalized, line))
            if all(values.count(label) == 1 for label in MASTER_FIELDS):
                columns = [values.index(label) for label in MASTER_FIELDS]
            elif not any(values):
                columns = None
            elif columns:
                code, *attrs = [values[index] for index in columns]
                if ITEM.fullmatch(code) and attrs[1] in {'제품', '원재료', '부재료'}:
                    yield MasterRow(file, sheet.title, row_index, code, *attrs)


def records_in_scope(book, area):
    sheet = book[area['sheet']]
    yield from sheet.iter_rows(min_row=area['data_start_row'], max_row=area['data_end_row'],
                               min_col=area['first_col'], max_col=area['last_col'])


def operations(book, area):
    sheet = book[area['sheet']]
    header = [c.value for c in sheet[area['header_row']][area['first_col'] - 1:area['last_col']]]
    if columns := operation_keys(header):
        for cells in records_in_scope(book, area):
            order, item, op, first, last = (cells[i] for i in columns)
            start, end = operation_date(first.value), operation_date(last.value)
            if order.value and item.value and op.value is not None and start and end:
                yield (normalized(order.value), normalized(item.value), normalized(op.value)), start, end, first.coordinate, last.coordinate


def posterior(samples):
    """Two-class Fellegi–Sunter mixture with unknown matches, fitted on blocked pairs."""
    if not len(samples):
        return np.empty(0)
    x = np.asarray(samples, dtype=float)
    m = np.array([.97, .88, .83, .80])
    u = np.array([.07, .18, .40, .35])
    prior = .12
    for _ in range(35):
        def likelihood(p):
            return (x * np.log(p) + (1 - x) * np.log1p(-p)).sum(axis=1)
        odds = likelihood(m) - likelihood(u) + log(prior / (1 - prior))
        weights = 1 / (1 + np.exp(-np.clip(odds, -30, 30)))
        m = (weights @ x + 1) / (weights.sum() + 2)
        u = ((1 - weights) @ x + 1) / ((1 - weights).sum() + 2)
        prior = (weights.sum() + 1) / (len(x) + 2)
    return weights


def master_reconciliation(master, anchored_keys):
    by_file = defaultdict(set)
    by_sheet = defaultdict(set)
    for row in master:
        by_file[row.book].add((row.code, row.values))
        by_sheet[row.book, row.sheet].add((row.code, row.values))
    canonical = {book: sorted(rows) for book, rows in by_file.items()}
    families = {book: sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest() for book, rows in canonical.items()}
    blocks = defaultdict(list)
    for row in sorted(master, key=lambda r: (r.book, r.sheet, r.row)):
        blocks[row.code.split('-')[0]].append(row)
    pairs = [(a, b) for block in blocks.values() for a, b in combinations(block, 2) if a.book != b.book]
    features = [(a.code == b.code, ratio(a.name, b.name) >= 92, a.account == b.account, a.unit == b.unit)
                for a, b in pairs]
    probabilities = posterior(features)
    # Exact observed code identity is a proxy label for this stress test, not an approved-entity truth set.
    proxy = np.asarray([row[0] for row in features])
    fit = np.asarray([row[1:] for row in features])
    active = np.flatnonzero(np.asarray([all(row[1:]) for row in features]))
    ordinary = np.flatnonzero(~np.asarray([all(row[1:]) for row in features]))
    rng = np.random.default_rng(62)
    sample = np.r_[rng.choice(active, min(100, len(active)), replace=False),
                   rng.choice(ordinary, min(100, len(ordinary)), replace=False)]
    supervised = LogisticRegression(max_iter=250, random_state=62).fit(fit[sample], proxy[sample])
    supervised_scores = supervised.predict_proba(fit)[:, 1]
    votes = defaultdict(list)
    extracted = Counter()
    for row in master:
        votes[row.code].append(row)
    for (a,b), feature, probability in zip(pairs, features, probabilities, strict=True):
        extracted['cross_file_blocked_pairs'] += 1
        extracted['exact_key_pairs'] += feature[0]
        extracted['exact_key_same_unit_pairs'] += feature[0] and feature[3]
        extracted['exact_key_same_role_pairs'] += feature[0] and feature[2]
        extracted['exact_key_role_unit_pairs'] += feature[0] and feature[2] and feature[3]
        extracted['exact_key_same_fields_pairs'] += feature[0] and a.values == b.values
        if probability >= .90:
            extracted['fs_review_pairs'] += 1
            extracted['fs_above_threshold_distinct_source_codes'] += not feature[0]
    extracted['proxy_review_pairs'] = len(sample)
    for cutoff in (.50, .65, .80):
        predicted = supervised_scores >= cutoff
        suffix = str(round(cutoff * 100))
        extracted['proxy_classifier_pairs_at_' + suffix] = int(predicted.sum())
        extracted['proxy_classifier_same_codes_at_' + suffix] = int((predicted & proxy).sum())
    sheet_pairs = [(one, two) for one, two in combinations(by_sheet.values(), 2) if one and two]
    extracted['exact_sheet_copy_pairs'] = sum(one == two for one, two in sheet_pairs)
    extracted['near_sheet_copy_pairs_jaccard_085'] = sum(len(one & two) / len(one | two) >= .85 for one, two in sheet_pairs)
    conflicts = []
    for code, rows in sorted(votes.items()):
        if len({r.values for r in rows}) < 2 or code not in anchored_keys:
            continue
        source_content = Counter(r.values for r in rows)
        evidence = defaultdict(set)
        for row in rows:
            evidence[row.values].add(families[row.book])
        copy_weighted = {v: len(origins) for v, origins in evidence.items()}
        # Equal reliability prior. Each independent source can count only once per value.
        # Multiple competing values from a single source do not add independent corroboration.
        weights = {v: sum(1 / sum(org in other for other in evidence.values()) for org in origins)
                   for v, origins in evidence.items()}
        likelihoods = {v: exp(min(40, n * log(4))) for v, n in weights.items()}
        conflicts.append({'code': code, 'variants': len(source_content),
                          'worksheets': len({(r.book, r.sheet) for r in rows}),
                          'raw_vote_has_unique_winner': unique_winner(source_content),
                          'copy_group_vote_has_unique_winner': unique_winner(copy_weighted),
                          'bayes_best': round(max(likelihoods.values()) / sum(likelihoods.values()), 5),
                          'explicit_effective_version': False})
    extracted['master_rows'] = len(master)
    extracted['master_documents'] = len(by_file)
    extracted['exact_source_signature_groups'] = len(set(families.values()))
    extracted['items_cross_file'] = sum(len({r.book for r in rows}) > 1 for rows in votes.values())
    extracted['conflicting_anchored_item_ids'] = len(conflicts)
    return dict(extracted), conflicts, votes


def unique_winner(votes):
    return sum(value == max(votes.values()) for value in votes.values()) == 1


def arithmetic(values, counts):
    relations = (
        ('stock_balance', 'stock_qty', ('opening_qty', 'received_qty', 'issued_qty'), lambda a,b,c: a+b-c),
        ('remaining_capacity', 'remaining_hours', ('available_hours', 'required_hours'), lambda a,b: a-b),
        ('operation_total', 'required_hours', ('setup_hours', 'run_hours'), lambda a,b: a+b),
        ('gross_minus_inventory', 'net_qty', ('gross_qty', 'stock_qty'), lambda a,b: max(0,a-b)),
    )
    for label, target, sources, rule in relations:
        if all(field in values for field in sources):
            counts[label]['premises_present'] += 1
            if target not in values:
                counts[label]['candidate_on_blank'] += 1
            else:
                counts[label]['known_target'] += 1
                counts[label]['agrees'] += number(values[target]) == rule(*(number(values[field]) for field in sources))


def transforms(programs, raw):
    for name, transform in programs.items():
        try:
            yield name, transform(raw)
        except (InvalidOperation, ValueError, TypeError, AttributeError, IndexError):
            yield name, None


def fit_transform_rules(examples):
    """Enumerate restricted pure functions and retain those that exactly fit all known values."""
    candidates = {
        'date': {'identity': normalized, 'iso_date': lambda raw: operation_date(raw).isoformat(),
                 'date_prefix': lambda raw: normalized(raw).split('T')[0].split(' ')[0]},
        'level': {'identity': normalized, 'dot_suffix': lambda raw: str(int(normalized(raw).lstrip('.'))),
                  'dot_count': lambda raw: str(normalized(raw).count('.'))},
        'decimal': {'identity': normalized, 'decimal': lambda raw: format(number(raw).normalize(), 'f'),
                    'as_float': lambda raw: str(float(raw))},
        'period_axis': {'preserve_label': normalized, 'month_number': lambda raw: str(int(str(raw).removesuffix('월')))},
        'unit': {'preserve_source': normalized, 'normalize_unit': normalize_unit,
                 'force_base_unit': lambda raw: 'EA'},
        'bom_parent': {'nearest_ancestor': lambda raw: raw[0], 'root_only': lambda raw: raw[1],
                       'previous_component': lambda raw: raw[2]},
        'split_account': {'explicit_account': lambda raw: {'제품': 'product', '원재료': 'material', '부재료': 'material'}.get(raw),
                          'all_products': lambda raw: 'product'},
    }
    result = {}
    for role, rules in candidates.items():
        counts = Counter()
        for raw, target in examples[role]:
            for name, result_value in transforms(rules, raw):
                counts[name] += result_value == target
        count = len(examples[role])
        result[role] = {'examples': count, 'correct': dict(counts),
                        'exact_programs': [name for name, score in counts.items() if score == count and count]}
    return result


def scan(gold, fingerprints):
    structural = Counter()
    findings, master = [], set()
    valid, reversed_rows = defaultdict(list), []
    checks, examples = defaultdict(Counter), defaultdict(list)
    item_edges = set()
    bom_parents = set()
    source_row_matches = 0
    by_file = defaultdict(list)
    for key, target in zip(gold['keys'], gold['candidates'], strict=True):
        by_file[key[0]].append((key[3], target))
    review_codes = defaultdict(set)
    for file, digest in fingerprints.items():
        path = INBOX / file
        with open_selected_workbook(file, path.read_bytes()) as source:
            workbook = source.layout
            inspect_structure(workbook, path, structural, findings)
            doc_master = set(source_master(workbook, file))
            master.update(doc_master)
            for m in doc_master:
                examples['split_account'].append((m.account, 'product' if m.account == '제품' else 'material'))
            seen = set()
            for area, response in by_file[file]:
                if not area:
                    continue
                assert area['source_sha256'] == digest
                sheet = workbook[area['sheet']]
                if response['reason'] == 'MASTER_DUPLICATE_OR_CONFLICT_REQUIRES_RECONCILIATION':
                    review_codes[response['id']].update(m.code for m in doc_master if m.sheet == sheet.title)
                if response.get('reference_kind') == 'CAPACITY_OPERATION':
                    for key, first, last, start_cell, end_cell in operations(workbook, area):
                        item = (file, sheet.title, start_cell, end_cell, key, first, last)
                        if item in seen:
                            continue
                        seen.add(item)
                        if first > last:
                            reversed_rows.append(item)
                        else:
                            valid[key].append((file, first, last))
                expected_rows = {row['row']: row for row in response['rows']}
                if not expected_rows:
                    continue
                selection = XlsxTableSelection.model_validate(area)
                observed = preview(source.parse(selection), response['expected_category'], data=source.data, layout=workbook)
                actual_rows = observed.sheets[0].records
                assert expected_rows.keys() == {row.location.row for row in actual_rows}
                root, stack, previous = None, {}, None
                if response['expected_category'] == 'BOM':
                    root = table_metadata(source.data, selection, layout=workbook)[0].get('Material')
                for rendered in actual_rows:
                    row = expected_rows[rendered.location.row]
                    values, cells = row['values'], row['cells']
                    assert values == rendered.values and row['periods'] == [p.model_dump() for p in rendered.periods], (
                        file, sheet.title, rendered.location.row)
                    source_row_matches += 1
                    arithmetic(rendered.values, checks)
                    for identity in ('item', 'parent_item', 'component_item'):
                        if value := rendered.values.get(identity):
                            item_edges.add((file, response.get('reference_kind'), identity, value))
                    if 'parent_item' in values and 'component_item' in values:
                        bom_parents.add((values['parent_item'], values['component_item']))
                    for field in values.keys() & cells.keys():
                        raw = sheet[cells[field]].value
                        if field in {'date','end_date','reschedule_date','required_date'}:
                            examples['date'].append((raw, values[field]))
                        if field == 'level':
                            examples['level'].append((raw, values[field]))
                        if field == 'unit':
                            examples['unit'].append((raw, values[field]))
                        if field.endswith(('_qty','_hours')) or field == 'qty':
                            examples['decimal'].append((raw, values[field]))
                    for period in row['periods']:
                        raw = sheet.cell(area['header_row'], period['source_col']).value
                        examples['period_axis'].append((raw, period['period_label']))
                    if 'component_item' in cells and 'level' in cells:
                        depth = int(normalized(sheet[cells['level']].value).lstrip('.'))
                        component = normalized(sheet[cells['component_item']].value)
                        ancestor = root if depth == 1 else stack.get(depth - 1)
                        if 'parent_item' in values:
                            examples['bom_parent'].append(((ancestor, root, previous), values['parent_item']))
                        stack[depth] = component
                        previous = component
    # Link identities for review. An exact code joins a reference to the observed code domain,
    # and does not confer an effective date, planner approval or organizational ownership.
    key_scope = set().union(*review_codes.values())
    methods, conflicts, votes = master_reconciliation(master, key_scope)
    conflict_codes = {entry['code'] for entry in conflicts}
    by_item = defaultdict(set)
    for file, kind, role, item in item_edges:
        by_item[item].add((file, kind, role))
    cross_link = {'item_codes_cross_file': sum(len({link[0] for link in evidence}) > 1 for evidence in by_item.values()),
                  'item_codes_cross_kind': sum(len({link[1] for link in evidence}) > 1 for evidence in by_item.values()),
                  'distinct_reference_edges': len(item_edges), 'bom_parent_component_edges': len(bom_parents),
                  'exact_reference_edges_to_master_key_in_other_file': sum(any(row.book != file for row in votes.get(item, ()))
                                                                          for file, _, _, item in item_edges),
                  'exact_reference_edges_to_conflicting_master_key': sum(item in conflict_codes for _, _, _, item in item_edges),
                  'edges_proven_to_share_effective_org_scope': 0}
    date_repair = Counter()
    per_sheet = Counter()
    for file, sheet, _, _, key, start, end in reversed_rows:
        date_repair['detected'] += 1
        date_repair['denial_constraint_swap_candidates'] += int(end <= start)
        date_repair['unique_same_key_other_file_values'] += len({(a,b) for f,a,b in valid[key] if f != file}) == 1
        date_repair['unique_same_key_any_value'] += len({(a,b) for _,a,b in valid[key]}) == 1
        date_repair['same_item_operation_values_any_order'] += any((other[1],other[2]) == (key[1],key[2]) for other in valid)
        per_sheet[file, sheet] += 1
    return {'workbook_structure':dict(structural), 'structural_cells':findings, 'source_row_matches':source_row_matches,
            'master_linkage':methods, 'master_conflicts':conflicts, 'cross_table_retrieval':cross_link,
            'date_repair':{**date_repair, 'groups': [{'file':f,'sheet':s,'rows':n} for (f,s),n in sorted(per_sheet.items())],
                           'rows_with_proven_replacement': 0},
            'arithmetic_checks':checks, 'example_transforms':fit_transform_rules(examples)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('gold', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    assert sha256(args.gold.read_bytes()).hexdigest() == GOLD_SHA
    gold, fingerprints = load_fixture(args.gold), verify_inbox()
    assert {doc['file']:doc['sha256'] for doc in gold['documents']} == fingerprints
    start = perf_counter()
    result = scan(gold, fingerprints)
    result['seconds'] = round(perf_counter() - start, 3)
    with args.output.open('x', encoding='utf-8') as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
    for key, value in result.items():
        print(key, len(value) if isinstance(value, list) else value)


if __name__ == '__main__':
    main()

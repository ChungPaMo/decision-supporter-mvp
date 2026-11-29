"""Expand read-only template selection and field projection over real example contracts."""
import csv
from collections import Counter
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path

from openpyxl import Workbook

from app.ingest.mapping import ENTITY_FIELDS, map_sheet
from app.ingest.pipeline import run_preview
from app.ingest.profiling import parse_analysis_file
from contracts.interfaces.xlsx import XlsxTableSelection
from evaluate_mapping_research import write
from mapping_hold_recall_workflow import EXAMPLES, SOURCES, catalog, nearest_template, project_preview


OUTPUT = Path('.artifacts/mapping-research/hold-recall-followup/templates')


def choose_template(parsed, templates):
    """Show a template only when required support distinguishes it from alternatives."""
    ranks = nearest_template(parsed, templates)
    sheet, = parsed.sheets
    for candidate in ranks:
        entity = candidate['template']
        if entity not in ENTITY_FIELDS:
            continue
        mapping = map_sheet(sheet, entity=entity)
        required = {f for f, value in ENTITY_FIELDS[entity].items() if value['required']}
        if mapping.status == 'MAPPED' and required <= mapping.fields.keys():
            candidate['required_headers_matched'] = len(required)
            candidate['score'] = max(candidate['score'], .79 + .18 * len(mapping.fields) / len(ENTITY_FIELDS[entity]))
    ranks.sort(key=lambda item: (-item['score'], item['template']))
    first, *alternates = ranks
    required_count = sum(f['required'] for f in templates[first['template']]['fields'])
    winner = (first['required_headers_matched'] == required_count and first['score'] >= .78 and
              (not alternates or first['score'] - alternates[0]['score'] >= .08))
    return dict(template=first['template'] if winner else None, candidates=ranks[:3],
                state='REVIEW_REQUIRED' if winner else 'UNRESOLVED')


def create_input(headers, records, *, workbook):
    if not workbook:
        stream = StringIO(newline='')
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerows([headers, *records])
        return 'variant.csv', stream.getvalue().encode(), None, 1
    book = Workbook()
    book.properties.created = book.properties.modified = datetime(2036, 1, 1)
    book.active.title = 'Readme'
    book.active['A1'] = 'Synthetic ERP export'
    table = book.create_sheet('Selected data')
    table.merge_cells(start_row=1, start_column=2, end_row=1, end_column=len(headers) + 1)
    table['B1'] = 'ERP export'
    table['B2'] = 'Use the audited range on this sheet.'
    table.append([None, *headers])
    for row in records:
        table.append([None, *row])
    table.cell(len(records) + 4, 2, 'Totals excluded from selection')
    stream = BytesIO()
    book.save(stream)
    raw = stream.getvalue()
    selection = XlsxTableSelection(sheet=table.title, source_sha256=sha256(raw).hexdigest(),
                                   header_row=3, data_start_row=4, data_end_row=3+len(records),
                                   first_col=2, last_col=len(headers)+1)
    return 'variant.xlsx', raw, selection, 2


def run_templates(directory=OUTPUT):
    directory.mkdir(parents=True, exist_ok=True)
    templates = catalog()
    counts = {}
    cases = []
    for entity, schema in ENTITY_FIELDS.items():
        counts[entity] = Counter()
        path = EXAMPLES / SOURCES[entity][0]
        source = path.read_bytes()
        headers, *body = list(csv.reader(StringIO(source.decode('utf-8-sig'))))
        original_check = run_preview(path.name, source, entity)
        known = {m.col - 1: m.field for m in original_check.sheets[0].mapping}
        first_required = next(f for f, options in schema.items() if options['required'])
        for mode in ('existing', 'reordered', 'selected_xlsx', 'missing_required', 'opaque_headers'):
            columns = [i for i in range(len(headers)) if mode != 'missing_required' or known.get(i) != first_required]
            if mode in ('reordered', 'selected_xlsx', 'opaque_headers'):
                columns.reverse()
            labels = [f'Field {i+1}' if mode == 'opaque_headers' else headers[i] for i in columns]
            values = [[row[i] for i in columns] for row in body]
            if mode == 'reordered':
                labels.append('Operator comment')
                values = [row + ['Unmapped note'] for row in values]
            if mode == 'existing':
                file, raw, selection, start = path.name, source, None, 1
            else:
                file, raw, selection, start = create_input(labels, values, workbook=mode in ('selected_xlsx', 'opaque_headers'))
            parsed = parse_analysis_file(file, raw, selection)
            template = choose_template(parsed, templates)
            # For this offline experiment the fields are explicitly confirmed from the
            # known original example. The recommendation does not supply confirmation.
            confirmed = {known[index]: pos for pos, index in enumerate(columns, start=start) if index in known}
            projected, result = project_preview(file, raw, entity, confirmed, selection=selection)
            result['missing_required_state'] = [{'field': f, 'state': 'MISSING_REQUIRED_FIELD'}
                                                for f in result['missing_required']]
            expected = {field: [row[index] for row in body] for index, field in known.items() if index in columns}
            output = list(csv.DictReader(StringIO(projected.decode())))
            equal = sum(row[field] == source_values[i] for i, row in enumerate(output)
                        for field, source_values in expected.items())
            validation_pass = result['blocking_errors'] == 0 and result['validation'] == 'READY_FOR_APPROVAL'
            counts[entity].update({'documents': 1, 'template_top1': int(template['candidates'][0]['template'] == entity),
                                   'template_recommended_correctly': int(template['template'] == entity),
                                   'template_hold': int(template['template'] is None), 'converted': int(bool(output)),
                                   'validation_pass': int(validation_pass), 'rows': len(output), 'source_values': sum(map(len, expected.values())),
                                   'exact_values': equal})
            (directory / f'{entity}-{mode}.csv').write_bytes(projected)
            cases.append({'entity': entity, 'mode': mode, 'source_example': str(path), 'input': file,
                          'selected_range': selection.model_dump(mode='json') if selection else None,
                          'confirmed': confirmed, 'template': template, 'validation_pass': validation_pass,
                          'exact_values': equal, **result})
    # Explicit transformations are measured separately from exact-value copying.
    reference = EXAMPLES / 'sample_bom.csv'
    original = reference.read_bytes()
    confirmed = {m.field: m.col for m in run_preview(reference.name, original, 'bom').sheets[0].mapping}
    changed = original.decode('utf-8-sig').replace('kg,0.05', 'KG,5%').replace('2026-01-01', '2026/01/01').encode()
    projected, normalized = project_preview(reference.name, changed, 'bom', confirmed,
                                              percentage_fields=('scrap_rate',), iso_date_fields=('valid_from',), unit_fields=('unit',))
    observed = normalized['lineage']
    percentages = [row for row in observed if row['field'] == 'scrap_rate' and
                   (row['original'] or '').endswith('%')]
    normalized['losses_match_original_percent'] = bool(percentages) and all(
        Decimal(row['original'][:-1]) / 100 == Decimal(row['preview']) for row in percentages)
    (directory / 'bom-explicit-unit-date-ratio.csv').write_bytes(projected)
    result = dict(by_entity=counts, cases=cases, explicit_normalization=normalized,
                  not_run=['CAPA', 'Routing', 'C02 scheduled receipts', 'Sales ledger'])
    write(directory / 'results.json', result)
    return result


if __name__ == '__main__':
    print({key: dict(value) for key, value in run_templates()['by_entity'].items()})

"""Research-only template assistance with partial fit and a separate approval gate."""
import csv
from collections import Counter
from io import StringIO
import json

from app.ingest.mapping import ENTITY_FIELDS, map_sheet, norm_header
from app.ingest.parsing import FileError
from app.ingest.pipeline import run_preview
from app.ingest.profiling import parse_analysis_file
from app.integrations.modules import classify, descriptor
from contracts.interfaces.xlsx import XlsxTableSelection
from evaluate_mapping_research import write
from mapping_generalization_data import OUT
from mapping_hold_followup_templates import choose_template as previous_recommendation, create_input
from mapping_hold_recall_workflow import EXAMPLES, SOURCES, catalog, nearest_template, project_preview
from mapping_research_data import csv_bytes


def reference_signatures():
    """Index repository-approved form headers. No customer values or evaluation labels."""
    result = {}
    for entity, sources in SOURCES.items():
        for filename in sources:
            if entity in ENTITY_FIELDS:
                source = EXAMPLES / filename
                parsed = parse_analysis_file(filename, source.read_bytes())
                result[entity] = {norm_header(h.display) for h in parsed.sheets[0].header}
    return result


def recommend(parsed, templates, references):
    sheet, = parsed.sheets
    layout = {norm_header(col.display) for col in sheet.header}
    nearest = nearest_template(parsed, templates)
    decisions = []
    for item in nearest:
        name = item['template']
        required = {f['field'] for f in templates[name]['fields'] if f['required']}
        if name not in ENTITY_FIELDS:
            decisions.append({'template': name, 'score': item['score'], 'required_hits': item['required_headers_matched'],
                              'complete': item['required_headers_matched'] == len(required),
                              'missing': None, 'conflict': False, 'reference_overlap': 0.})
            continue
        mapping = map_sheet(sheet, entity=name)
        conflict = any(h.code in ('AMBIGUOUS_COLUMNS', 'DUPLICATE_HEADER') for h in mapping.holds)
        hits = required & mapping.fields.keys()
        strong = sum(m.method == 'ALIAS_STRONG' for f, m in mapping.fields.items() if f in hits)
        reference = references.get(name, set())
        overlap = len(layout & reference) / max(len(reference), 1)
        coverage = len(hits) / max(len(required), 1)
        score = (.62 * coverage + .12 * strong / max(len(required), 1) +
                 .14 * len(mapping.fields) / len(ENTITY_FIELDS[name]) + .12 * overlap)
        decisions.append({'template': name, 'score': score, 'required_hits': len(hits), 'complete': not required - hits,
                          'missing': sorted(required - hits), 'conflict': conflict, 'reference_overlap': overlap})
    decisions.sort(key=lambda r: (-r['score'], r['template']))
    lead, second = decisions[:2]
    classification = classify(descriptor(parsed, sample_row_limit=2))
    classified = classification.recommended_entity if not classification.hold else None
    # Independently recognized document type can corroborate a structural lead near the threshold.
    # A classifier alone cannot start a projection and cannot rescue a conflicting header.
    two_sources = classified == lead['template'] and lead['score'] >= .42
    supported = (lead['required_hits'] >= 2 and (lead['score'] >= .55 or two_sources) and
                 lead['score'] - second['score'] >= .09 and not lead['conflict'])
    route = lead['template'] if supported else None
    state = 'REVIEW_REQUIRED' if route and lead['complete'] else 'FORM_SUGGESTED_INCOMPLETE' if route else 'UNRESOLVED'
    return {'template': route, 'state': state, 'candidates': decisions[:3],
            'missing_candidates': lead['missing'] if route else None,
            'classification': {'entity': classified, 'hold_kind': classification.hold_kind,
                               'reasons': classification.reasons}, 'approval_available': False}


def make_projection(filename, raw, entity, confirmed, selection=None):
    csv_out, summary = project_preview(filename, raw, entity, confirmed, selection=selection)
    # The projection's CSV and existing validators own the approval eligibility.
    # Completeness of the template recommendation confers no approval permission.
    return {'status': summary['validation'], 'blocking_errors': summary['blocking_errors'],
            'missing_required': summary['missing_required'], 'source_sha256': summary['source_sha256'],
            'preview_sha256': summary['preview_sha256'], 'source_preserved': summary['source_preserved'],
            'copied': summary['copied'], 'changed': summary['changed'], 'lineage': summary['lineage'],
            'rows': len(list(csv.DictReader(StringIO(csv_out.decode('utf-8'))))), 'approval_available': False}


def old_cases(templates, references):
    records = []
    for entity, schema in ENTITY_FIELDS.items():
        file = EXAMPLES / SOURCES[entity][0]
        raw = file.read_bytes()
        headers, *body = list(csv.reader(StringIO(raw.decode('utf-8-sig'))))
        original = run_preview(file.name, raw, entity)
        mapped = {r.col-1: r.field for r in original.sheets[0].mapping}
        first_required = next(key for key, value in schema.items() if value['required'])
        for mode in ('existing', 'reordered', 'selected_xlsx', 'missing_required', 'opaque_headers'):
            ordered = [i for i in range(len(headers)) if mode != 'missing_required' or mapped.get(i) != first_required]
            if mode in ('reordered', 'selected_xlsx', 'opaque_headers'):
                ordered.reverse()
            labels = [f'Field {i+1}' if mode == 'opaque_headers' else headers[i] for i in ordered]
            data = [[row[i] for i in ordered] for row in body]
            if mode == 'reordered':
                labels.append('Operator comment')
                data = [row + ['Unmapped note'] for row in data]
            filename, contents, selection, start = (file.name, raw, None, 1) if mode == 'existing' else create_input(
                labels, data, workbook=mode in ('selected_xlsx', 'opaque_headers'))
            parsed = parse_analysis_file(filename, contents, selection)
            old = previous_recommendation(parsed, templates)
            new = recommend(parsed, templates, references)
            confirmed = {mapped[order]: pos for pos, order in enumerate(ordered, start=start) if order in mapped}
            projection = make_projection(filename, contents, entity, confirmed, selection=selection)
            failure = None
            if not old['template']:
                failure = ('DISTINGUISHABLE_BUT_MISSING_REQUIRED' if mode == 'missing_required'
                           else 'NO_SEMANTIC_EVIDENCE_FOR_OPAQUE_HEADERS' if mode == 'opaque_headers' else 'OTHER')
            records.append({'expected': entity, 'variant': mode, 'headers': labels, 'old': old, 'new': new,
                            'previous_failure': failure, 'confirmed_projection': projection})
    return records


def novel_case(d, templates, references):
    selection = d.get('selection')
    raw = (OUT / 'workbooks' / d['source_file']).read_bytes() if selection else csv_bytes(d)
    if selection:
        filename = d['source_file']
        selection = XlsxTableSelection.model_validate(selection)
    else:
        filename = 'table.csv'
    doc_scope = {'uci-retail': 'sales_ledger', 'invoice-not-demand-0': 'sales_ledger',
                 'uci-garments': None, 'erpnext-workorder': None, 'two-sheets-0': None}
    target = doc_scope.get(d['id'], d['entity'])
    try:
        parsed = parse_analysis_file(filename, raw, selection)
    except FileError as error:
        return {'expected': target, 'doc': d['id'], 'parse_blocked': error.code, 'old': None, 'new': None}
    case = {'expected': target, 'doc': d['id'], 'old': previous_recommendation(parsed, templates),
            'new': recommend(parsed, templates, references)}
    if selection and target in ENTITY_FIELDS:
        # Explicit source coordinates are a simulated user confirmation of adjudicated cells only.
        confirmed = {c['expected']: i for i, c in enumerate(d['columns'], selection.first_col) if c['expected']}
        case['confirmed_projection'] = make_projection(filename, raw, target, confirmed, selection=selection)
    return case


def summarize(records):
    stats = Counter(cases=len(records), old_correct=0, new_correct=0, new_partial=0, old_wrong=0, new_wrong=0,
                    old_unresolved=0, new_unresolved=0, converted=0, validation_passed=0, copied=0, changed=0,
                    parse_blocked=0, classifier_correct=0, classifier_wrong=0)
    for d in records:
        stats['parse_blocked'] += bool(d.get('parse_blocked'))
        for key in ('old', 'new'):
            result = d[key] or {}
            predicted = result.get('template')
            stats[key + '_correct'] += bool(predicted and predicted == d['expected'])
            stats[key + '_wrong'] += bool(predicted and predicted != d['expected'])
            stats[key + '_unresolved'] += not predicted
        stats['new_partial'] += (d['new'] or {}).get('state') == 'FORM_SUGGESTED_INCOMPLETE'
        classifier = (d['new'] or {}).get('classification', {}).get('entity')
        stats['classifier_correct'] += bool(classifier and classifier == d['expected'])
        stats['classifier_wrong'] += bool(classifier and classifier != d['expected'])
        if report := d.get('confirmed_projection'):
            stats['converted'] += report['rows'] > 0
            stats['validation_passed'] += report['status'] == 'READY_FOR_APPROVAL' and not report['blocking_errors']
            stats['copied'] += report['copied']
            stats['changed'] += report['changed']
    return dict(stats)


def main():
    templates, references = catalog(), reference_signatures()
    datasets = {'prior_25': old_cases(templates, references)}
    for key in ('workbook', 'public_actual', 'public_erp'):
        panel = json.loads((OUT / f'{key}-panel.json').read_bytes())['data']
        datasets[key] = [novel_case(doc, templates, references) for doc in panel]
    results = {name: {'overall': summarize(records), 'by_type': {
        label or 'unsupported': summarize([r for r in records if r['expected'] == label])
        for label in sorted({d['expected'] for d in records}, key=str)}, 'cases': records}
               for name, records in datasets.items()}
    write(OUT / 'template-results.json', results)
    print({name: r['overall'] for name, r in results.items()})


if __name__ == '__main__':
    main()

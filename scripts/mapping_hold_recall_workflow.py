"""Research-only recommendation DTOs, template projection and reuse checks."""
from collections import Counter
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from typing import Literal
from datetime import date
import csv
import re

from openpyxl import Workbook
from pydantic import Field

from app.ingest.mapping import ENTITY_FIELDS, norm_header
from app.ingest.parsing import col_letter
from app.ingest.pipeline import run_preview
from app.ingest.profiling import parse_analysis_file, value_formats
from app.ingest.validation import normalize_unit
from contracts.interfaces.base import StrictModel
from contracts.interfaces.capacity import HoursBudget, QuantityLimit, Resource, RoutingStep
from contracts.interfaces.ingestion import SalesColumns
from contracts.interfaces.receipts import ReceiptRevisionInput
from contracts.interfaces.xlsx import XlsxTableSelection
from contracts.mapping_knowledge import BUSINESS_WORDS, CONFLICTS
from evaluate_mapping_research import write
from mapping_phase5_local import prepare_local
from mapping_phase5_evidence import negative_roles
from mapping_phase5_structure import ConfirmedMemory
from mapping_research_features import CATALOG, Lexicon

OUTPUT = Path('.artifacts/mapping-research/hold-recall')
EXAMPLES = Path('contracts/examples')


class ReviewCandidate(StrictModel):
    field: str
    score: float = Field(ge=0, le=1)
    positive_evidence: str
    contrasting_evidence: str


class ColumnReview(StrictModel):
    column: int
    header: str
    sample: list[str]
    state: Literal['HIGH_CONFIDENCE', 'REVIEW_REQUIRED', 'TRANSFORM_REQUIRED', 'NO_MATCH', 'UNRESOLVED']
    candidates: list[ReviewCandidate] = Field(max_length=5)
    estimated_top1_correctness: float | None = Field(default=None, ge=0, le=1)
    reason: str


class RequiredFieldReview(StrictModel):
    field: str
    state: Literal['MISSING_REQUIRED_FIELD'] = 'MISSING_REQUIRED_FIELD'
    reason: str


class DocumentReview(StrictModel):
    source_file: str
    source_sha256: str
    columns: list[ColumnReview]
    missing_required: list[RequiredFieldReview]
    approval_available: Literal[False] = False


def has_explicit_bom_ratio_conversion(entity, header, values):
    labels_loss = re.search(r'\b(?:scrap|loss|wastage|discard(?:ed)?)\b|폐기|손실|불용|스크랩', header.casefold())
    sample = [value for value in values if value.strip()]
    return bool(entity == 'bom' and labels_loss and sample and
                all(re.fullmatch(r'\d+(?:\.\d+)?%', value) and Decimal(value[:-1]) <= 100 for value in sample))


def document_review(doc, frame, matrix, ranked, probs, high):
    columns, covered = [], set()
    for i, ranks in enumerate(ranked):
        col = doc['columns'][i]
        candidates = [
            ReviewCandidate(field=name, score=min(1., max(0., float(matrix[i, j]))),
                            positive_evidence=BUSINESS_WORDS.get(name, name),
                            contrasting_evidence=CONFLICTS.get(name, 'Compare with the alternatives.'))
            for j in ranks[:5] for name in [frame.item.fields[j]]
        ]
        reason = 'Choose a candidate after checking source values and units.'
        if has_explicit_bom_ratio_conversion(doc['entity'], col['header'], col['values']):
            state = 'TRANSFORM_REQUIRED'
            reason = 'BOM loss share is explicitly represented as a percentage. Preview percentage-to-ratio conversion.'
            candidates = []
        elif high[i] is not None:
            state = 'HIGH_CONFIDENCE'
            reason = 'Suggested default. The user must still confirm the mapping.'
        elif ranks:
            state = 'REVIEW_REQUIRED'
        else:
            if frame.item.route_suspect or negative_roles(col['header']):
                state, reason = 'NO_MATCH', 'Source role is outside this registration sheet.'
            else:
                state, reason = 'UNRESOLVED', 'No candidate with sufficient usable evidence.'
        columns.append(ColumnReview(column=i + 1, header=col['header'], sample=col['values'][:3],
                                    state=state, candidates=candidates, estimated_top1_correctness=probs[i] if candidates else None,
                                    reason=reason))
        covered.update(candidate.field for candidate in candidates)
    missing = [RequiredFieldReview(field=f, reason='No usable candidate was found. Ask for a source or user input.')
               for f, spec in ENTITY_FIELDS[doc['entity']].items() if spec['required'] and f not in covered]
    return DocumentReview(source_file=doc['id']+'.csv', source_sha256=doc['csv_sha256'], columns=columns,
                          missing_required=missing)


SOURCES = {
    'product': ('sample_products.csv',),
    'material': ('sample_materials.csv',),
    'bom': ('sample_bom.csv',),
    'inventory': ('sample_inventory.csv',),
    'monthly_demand': ('tissue_demand.csv',),
    'capacity.resources': ('tissue_capacity/resources.csv',),
    'capacity.quantity_limits': ('tissue_capacity/quantity_limits.csv',),
    'capacity.hours_budgets': ('tissue_capacity/hours_budgets.csv',),
    'routing': ('tissue_capacity/routing_steps.csv',),
}
EXTRA = {'capacity.resources': Resource, 'capacity.quantity_limits': QuantityLimit, 'capacity.hours_budgets': HoursBudget,
         'routing': RoutingStep, 'scheduled_receipt': ReceiptRevisionInput, 'sales_ledger': SalesColumns}
OPERATIONAL_UNIT_FIELDS = ('unit', 'base_unit', 'quantity_unit', 'time_unit')


def catalog():
    templates = {}
    for entity in sorted(set(ENTITY_FIELDS) | set(EXTRA)):
        sources = list(SOURCES.get(entity, ()))
        if entity in ENTITY_FIELDS:
            fields = [{
                'field': field, 'required': options['required'],
                'header': field, 'description': BUSINESS_WORDS.get(field, field),
                'label_ko': next((s for s in options['strong'] if re.search(r'[가-힣]', s)), None),
                'type': CATALOG[entity][field]['kind'], 'aliases': options['strong'],
                'registered_unit_codes': ['EA', 'kg', 'g', 't', 'h', 'min'] if field in OPERATIONAL_UNIT_FIELDS else None,
            } for field, options in ENTITY_FIELDS[entity].items()]
        else:
            model = EXTRA[entity]
            schema = model.model_json_schema()
            fields = [{
                'field': field, 'required': options.is_required() or model is SalesColumns,
                'header': options.default if model is SalesColumns else field,
                'description': BUSINESS_WORDS.get(field, field), 'constraints': schema['properties'][field],
            } for field, options in model.model_fields.items()]
        templates[entity] = {'fields': fields, 'examples': sources, 'write_status': 'READ_ONLY_PREVIEW'}
    return templates


def nearest_template(parsed, templates, *, entity=None):
    # Compare only to known synthetic samples. A suspected entity is a scoping hint, not a label.
    sheet, = parsed.sheets
    sample_headers = {norm_header(header.display): i for i, header in enumerate(sheet.header)}
    result = []
    for template, spec in templates.items():
        if entity is not None and template != entity and not template.startswith(entity + '.'):
            continue
        matched = required = total = 0
        type_support = []
        for field in spec['fields']:
            options = {norm_header(name) for name in [field['header'], *field.get('aliases', [])]}
            hits = sorted(options & sample_headers.keys())
            hit = bool(hits)
            matched += hit
            required += hit and field['required']
            total += field['required']
            kind = field.get('type')
            if len(hits) == 1 and kind in ('number', 'ratio', 'month', 'date', 'unit'):
                col = sample_headers[hits[0]]
                samples = [row.cells[col].value for row in sheet.rows[:12] if row.cells[col].value]
                for value in samples:
                    is_num, _, date_format, unit = value_formats(value)
                    type_support.append(bool({'number': is_num, 'ratio': is_num, 'unit': unit,
                        'month': date_format and date_format.endswith('_MONTH'),
                        'date': date_format and date_format.endswith('_DATE')}[kind]))
        support = .75 * required / max(1, total) + .2 * matched / len(spec['fields'])
        support += .05 * sum(type_support) / max(1, len(type_support))
        result.append({'template': template, 'score': support, 'required_headers_matched': required})
    return sorted(result, key=lambda item: (-item['score'], item['template']))


def project_preview(filename, data, entity, confirmed, *, selection=None, percentage_fields=(),
                    iso_date_fields=(), unit_fields=()):
    """Copy explicitly confirmed field coordinates. Unavailable required values remain blank."""
    parsed = parse_analysis_file(filename, data, selection)
    sheet, = parsed.sheets
    schema = ENTITY_FIELDS[entity]
    if set(confirmed) - schema.keys() or len(confirmed.values()) != len(set(confirmed.values())):
        raise ValueError('Select one distinct source column per standard field')
    available = {h.col: index for index, h in enumerate(sheet.header)}
    if set(confirmed.values()) - available.keys():
        raise ValueError('A selected column is outside the source sheet or table range')
    if set(percentage_fields) - set(confirmed) or set(percentage_fields) - {'scrap_rate'}:
        raise ValueError('Only confirmed BOM ratio fields may be converted from percent')
    if set(iso_date_fields) - (set(confirmed) & {'as_of_date', 'valid_from', 'valid_to'}):
        raise ValueError('Select confirmed date fields for normalization')
    if set(unit_fields) - (set(confirmed) & set(OPERATIONAL_UNIT_FIELDS)):
        raise ValueError('Select confirmed fields for unit normalization')
    fields = [f for f, c in schema.items() if c['required'] or f in confirmed]
    buffer = StringIO(newline='')
    writer = csv.DictWriter(buffer, fields, lineterminator='\n')
    writer.writeheader()
    lineage = []
    for row in sheet.rows:
        result = {}
        for field, source in confirmed.items():
            original = row.cells[available[source]].value
            next_value = original
            if isinstance(original, str) and original.startswith('='):
                raise ValueError('A formula-like text source needs manual review')
            if field in percentage_fields and original not in (None, ''):
                if not re.fullmatch(r'\d+(?:\.\d+)?%', original):
                    raise ValueError('Ambiguous percentage representation')
                try:
                    value = Decimal(original[:-1]).scaleb(-2)
                except InvalidOperation as exc:
                    raise ValueError('Invalid percentage') from exc
                if value > 1:
                    raise ValueError('Percentage exceeds the field range')
                next_value = format(value, 'f')
            elif field in iso_date_fields and original not in (None, ''):
                if not re.fullmatch(r'\d{4}[-/]\d{2}[-/]\d{2}', original):
                    raise ValueError('Use an unambiguous year, month and day')
                next_value = date.fromisoformat(original.replace('/', '-')).isoformat()
            elif field in unit_fields and original not in (None, ''):
                next_value = normalize_unit(original)
                if next_value is None:
                    raise ValueError('The source unit is not a recognized registration unit')
            result[field] = next_value
            lineage.append({'field': field, 'original': original, 'preview': next_value,
                            'cell': f'{col_letter(source)}{row.row}', 'sheet': sheet.name or 'CSV'})
        writer.writerow(result)
    raw = buffer.getvalue().encode('utf-8')
    validation = run_preview('standard-preview.csv', raw, entity)
    return raw, {
        'source_sha256': parsed.sha256, 'preview_sha256': sha256(raw).hexdigest(), 'source_preserved': parsed.sha256 == sha256(data).hexdigest(),
        'missing_required': [f for f in fields if schema[f]['required'] and f not in confirmed],
        'validation': validation.status, 'blocking_errors': validation.blocking_error_count,
        'copied': sum(row['original'] == row['preview'] for row in lineage),
        'changed': sum(row['original'] != row['preview'] for row in lineage),
        'lineage': lineage, 'approval_available': False,
    }


def workbook_example():
    book = Workbook()
    book.active.title = '설명'
    book.active['A1'] = '합성 테스트 설명 자료'
    sheet = book.create_sheet('원장')
    sheet.merge_cells('B1:D1')
    sheet['B1'] = '실사 재고 원장'
    sheet.append([None, '식별', '수량', '계량'])
    sheet.append([None, '자재 참조', '계수', '단위 이름'])
    sheet.append([None, '000017', '10.1250', 'kg'])
    sheet.append([None, '000018', '6.1200', 'kg'])
    stream = BytesIO()
    book.save(stream)
    data = stream.getvalue()
    selection = XlsxTableSelection(source_sha256=sha256(data).hexdigest(), sheet='원장', header_row=3,
                                   data_start_row=4, data_end_row=5, first_col=2, last_col=4)
    return data, selection


def reuse_experiment():
    lexicon = Lexicon(CATALOG)
    headers = ('월 고객 필요량', '제품 출고 관리키', '수요 귀속 연월', '기록 단위 기호')
    raw = {'월 고객 필요량': ['7', '8'], '제품 출고 관리키': ['FG-01','FG-02'],
           '수요 귀속 연월': ['2035-01','2035-02'], '기록 단위 기호': ['EA','EA']}
    truth = {norm_header(k): v for k, v in zip(headers, ('demand_qty','product_id','period','unit'), strict=True)}

    def item(keys=headers, replacements=None, title='월간 수요 장표'):
        replacements = replacements or {}
        return prepare_local({'entity': 'monthly_demand', 'title': title,
                             'columns':[{'header': k, 'values': replacements.get(k, raw.get(k, ['4','5']))} for k in keys]}, lexicon)

    memory = ConfirmedMemory()
    memory.remember('SYNTHETIC-ONE', 'v1', item(), truth, 0, confirmed=True)
    frozen = item()
    cases = {
        'same': (frozen, 'SYNTHETIC-ONE', 'v1', 1),
        'reordered': (item(tuple(reversed(headers))), 'SYNTHETIC-ONE', 'v1', 1),
        'replacement_header': (item(('익월 필요 수량', *headers[1:])), 'SYNTHETIC-ONE', 'v1', 1),
        'added_column': (item((*headers, '참고 항목')), 'SYNTHETIC-ONE', 'v1', 1),
        'changed_format': (item(replacements={headers[0]: ['₩90','₩100']}), 'SYNTHETIC-ONE', 'v1', 1),
        'different_business_route': (item(title='창고 재고 실사'), 'SYNTHETIC-ONE', 'v1', 1),
        'different_schema': (frozen, 'SYNTHETIC-ONE', 'v2', 1),
        'different_dataset': (frozen, 'SYNTHETIC-TWO', 'v1', 1),
        'different_company_scope': (frozen, 'SYNTHETIC-ONE-OTHER-COMPANY', 'v1', 1),
        'expired': (frozen, 'SYNTHETIC-ONE', 'v1', 365),
    }
    result = {}
    for label, (prepared, scope, version, tick) in cases.items():
        result[label] = {kind: dict(zip([h.display for h in prepared.headers],
            memory.suggest(scope, version, prepared, tick, similar=similar), strict=True))
            for kind, similar in [('exact', False), ('similar', True)]}
    bad = ConfirmedMemory()
    # A semantically wrong but type-compatible quantity can survive evidence guards.
    corrupted = item((*headers, '업무 보조 물량'))
    wrong = {k:v for k,v in truth.items() if v != 'demand_qty'}
    wrong[norm_header('업무 보조 물량')] = 'demand_qty'
    bad.remember('SYNTHETIC-ONE', 'v1', corrupted, wrong, 0, confirmed=True)
    result['incorrect_user_mapping'] = dict(zip([h.display for h in corrupted.headers],
        bad.suggest('SYNTHETIC-ONE', 'v1', corrupted, 1, verified=True, similar=True), strict=True))
    assert not any(any(result[k][kind].values()) for k in ('different_dataset','different_schema','expired','different_company_scope')
                   for kind in ('exact','similar'))
    return result


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    templates = catalog()
    reference = {}
    directory = OUTPUT / 'templates'
    directory.mkdir(exist_ok=True)
    for entity, spec in templates.items():
        buffer = StringIO(newline='')
        writer = csv.writer(buffer, lineterminator='\n')
        writer.writerow([field['header'] for field in spec['fields']])
        (directory / (entity + '.csv')).write_text(buffer.getvalue(), encoding='utf-8', newline='\n')
        for source in spec['examples']:
            file = EXAMPLES / source
            parsed = parse_analysis_file(file.name, file.read_bytes())
            reference[source] = {'gold': entity, 'top3': nearest_template(parsed, templates)[:3]}
    stock, selection = workbook_example()
    projected, inventory = project_preview('complex-inventory.xlsx', stock, 'inventory',
        {'item_id':2, 'on_hand_qty':3, 'unit':4}, selection=selection)
    (directory / 'inventory-missing-fields-preview.csv').write_bytes(projected)
    ground = EXAMPLES / 'sample_bom.csv'
    blob = ground.read_bytes()
    original = run_preview(ground.name, blob, 'bom')
    columns = {item.field: item.col for item in original.sheets[0].mapping}
    replay, bom = project_preview(ground.name, blob, 'bom', columns)
    (directory / 'bom-preservation-preview.csv').write_bytes(replay)
    changed = blob.decode('utf-8-sig').replace('kg,0.05', 'KG,5%').replace('2026-01-01', '2026/01/01').encode('utf-8')
    transformed, normalized = project_preview(ground.name, changed, 'bom', columns, percentage_fields=('scrap_rate',),
                                              iso_date_fields=('valid_from',), unit_fields=('unit',))
    (directory / 'bom-normalization-preview.csv').write_bytes(transformed)
    write(OUTPUT / 'workflow-results.json', {'catalog': templates, 'template_retrieval': reference,
          'transformations': {'inventory': inventory, 'bom': bom, 'bom_normalization': normalized},
          'confirmed_memory': reuse_experiment()})


if __name__ == '__main__':
    main()

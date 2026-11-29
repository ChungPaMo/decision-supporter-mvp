"""Development comparison on the existing 200 workbooks and frozen role annotations."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path
from time import perf_counter

import numpy as np
from rapidfuzz import fuzz
from sklearn.model_selection import GroupKFold

from app.ingest.mapping import norm_header
from app.ingest.reference_profiles import PROFILES
from app.ingest.workbook_reference import PERIOD_HEADER, preview
from app.ingest.xlsx_layout import parse_selected_xlsx
from contracts.interfaces.xlsx import XlsxTableSelection
from verify_midterm_corpus import INBOX, verify_inbox


CATALOG = Path('.artifacts/mapping-research/classifier-corpus/original-catalog.json')
MODELS = Path('.artifacts/mapping-research/models')
# Frozen source-role names define expected business meaning independently of header matching.
ROLES = dict(entry.split(':') for entry in """
parent_item:parent_item child_item:component_item component_usage:qty component_unit:unit bom_line:position
hierarchy_depth:level erp_item_category:category loss_percent:loss_pct
planned_item:item schedule_start:date schedule_end:end_date planned_production:qty daily_production:daily_qty
production_unit:unit plan_measure:metric workday_bucket:period period_bucket:period
material_code:item material_unit:unit gross_requirements:gross_qty on_hand_snapshot:stock_qty
safety_stock:safety_qty allocated_stock:reserved_qty open_purchase:order_qty net_requirements:net_qty
lead_time:lead_days planned_purchase:order_suggestion_qty planning_date:date mrp_element:event_kind document_ref:order
reschedule_date:reschedule_date incoming_or_required:net_change_qty projected_inventory:available_qty mrp_measure:metric
planned_item:item operation_seq:operation resource:resource required_hours:required_hours
basis_quantity:run_qty load_basis:time_basis total_hours:total_hours source_item:parent_item
planning_week:date available_hours:available_hours capacity_load:load_pct schedule_date:date
required_date:required_date capacity_measure:metric
production_order:order setup_hours:setup_hours processing_hours:run_hours load_hours:required_hours
earliest_start:date latest_finish:end_date time_unit:unit remaining_hours:remaining_hours
work_time:reported_time actual_units:qty operation:operation report_month:bucket weekday:bucket
good_units:good_qty defect_units:scrap_qty defect_rate:defect_pct resource_code:resource
load_minutes:load_duration run_minutes:run_duration stop_minutes:idle_duration availability:availability_pct
performance:performance_pct quality_rate:quality_pct oee:oee_pct posting_date:date
sales_item:item order_date:date sales_order:order ordered_qty:qty promised_date:required_date
purchase_date:date purchase_order:order po_state:order_status stock_item:item warehouse:location stock_unit:unit
initial_stock:opening_qty receipts:received_qty issues:issued_qty closing_stock:stock_qty
physical_stock:stock_qty shopfloor_stock:floor_qty reserved_stock:reserved_qty reorder_level:reorder_qty
""".split())
NO_REFERENCE = {'erp_kr_item', 'erp_kr_price', 'erp_customer_kurbel', 'erp_supplier_kurbel'}


def expected(doc, role):
    template = doc['template']
    if template.startswith('etc_') or template in NO_REFERENCE:
        return ''
    if template.startswith('mes_'):
        if role == 'product_name':
            return 'item_name'
        if role == 'work_center':
            return 'resource'
    if role == 'planning_week' and template == 'crp_sap_cm01':
        return 'bucket'
    if role == 'planning_week' and template.startswith('rccp_oracle_'):
        return 'week_start'
    if template != 'bom_sap_multilevel' and role == 'bom_line' and template != 'bom_kr_form':
        return ''
    return ROLES.get(role, '')


def catalog():
    payload = json.loads(CATALOG.read_text(encoding='utf8'))
    documents = payload['data']
    encoded = json.dumps(documents, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    assert sha256(encoded).hexdigest() == payload['sha256']
    assert {d['file']: d['sha256'] for d in documents} == verify_inbox()
    assert sum(len(d['tables']) for d in documents) == 422
    assert sum(len(t['columns']) for d in documents for t in d['tables']) == 3605
    return documents, payload['sha256']


def candidates_by_document():
    candidates = defaultdict(lambda: defaultdict(set))
    for profile in PROFILES:
        for field, names in profile.fields.items():
            candidates[profile.document][field].update(names.split('|'))
        if profile.wide:
            candidates[profile.document]['period'].update(('Period 1', 'WK 1', '1월', '01/04'))
    return candidates


def grams(text):
    normalized = norm_header(text)
    return {normalized[i:i+n] for n in (2, 3) for i in range(len(normalized)-n+1)}


def bm25(query, documents):
    tokens = grams(query)
    counts = [grams(d) for d in documents]
    return np.array([sum(math.log1p((len(counts) - freq + .5)/(freq + .5))
                         for term in (tokens & terms)
                         if (freq := sum(term in other for other in counts))) / (1 + .015 * len(terms))
                     for terms in counts])


def features(doc, header, context, samples, fields, candidates):
    names_list = sorted(set().union(*candidates.values())) if candidates else []
    sparse = dict(zip(names_list, bm25(header, names_list), strict=True))
    rows = []
    for field in fields:
        names = sorted(candidates.get(field, []))
        keys = {norm_header(name) for name in names}
        rows.append([
            int(field == norm_header(header)),
            int(norm_header(header) in keys),
            max((fuzz.ratio(norm_header(header), norm_header(name))/100 for name in names), default=0),
            max((sparse[name] for name in names), default=0),
            int(field == 'period' and PERIOD_HEADER.fullmatch(header.strip()) is not None),
            int(doc != '미분류' and field in candidates),
            len(keys & context), len(context),
            sum(isinstance(v, (int, float)) for v in samples), sum(isinstance(v, str) for v in samples),
            int(bool(field)),
        ])
    return rows


def benchmark(documents, *, learned, neural):
    candidates = candidates_by_document()
    fields = sorted({''} | set().union(*(set(c) for c in candidates.values())))
    features_ = []
    actual = []
    groups = []
    queries = []
    scopes = []
    result = {}
    for doc in documents:
        for table in doc['tables']:
            context = {norm_header(str(c['header'] or '')) for c in table['columns']}
            for c in table['columns']:
                header = str(c['header'] if c['header'] is not None else '')
                features_.append(features(doc['category'], header, context, c['samples'], fields, candidates[doc['category']]))
                actual.append(expected(doc, c['role']))
                groups.append(doc['template'])
                queries.append(header)
                scopes.append(doc['category'])
    X = np.asarray(features_, dtype=np.float32)
    y = np.array([[v == f for f in fields] for v in actual], dtype=np.int16)
    valid = (X[:, :, 5] > 0)
    valid[:, 0] = True

    def record(name, scores, floor=None):
        scores = np.where(valid, scores, -np.inf)
        rank = scores.argsort(axis=1)[:, ::-1]
        top = [fields[i] if floor is None or scores[r, i] >= floor else '' for r, i in enumerate(rank[:, 0])]
        counts = defaultdict(Counter)
        for index, (truth, pick, scope) in enumerate(zip(actual, top, scopes, strict=True)):
            state = ('exact' if truth == pick else 'wrong') if pick else ('hold' if truth else 'protected')
            for bucket in ('all', scope):
                counts[bucket][state] += 1
                counts[bucket]['direct'] += bool(truth)
                counts[bucket]['top3'] += bool(truth) and fields.index(truth) in rank[index, :3]
        result[name] = dict(counts)

    record('exact', X[:, :, 0], 1)
    record('alias and explicit periods', X[:, :, 1] + X[:, :, 4], 1)
    record('RapidFuzz', X[:, :, 2], .82)
    record('BM25', X[:, :, 3], 1.0)

    if learned:
        from sklearn.ensemble import HistGradientBoostingClassifier
        from lightgbm import LGBMClassifier, LGBMRanker
        models = [
            ('HistGradientBoosting', lambda: HistGradientBoostingClassifier(max_iter=40, max_leaf_nodes=15), False),
            ('LightGBM pointwise', lambda: LGBMClassifier(n_estimators=40, num_leaves=15, n_jobs=2, verbosity=-1), False),
            ('LightGBM LambdaRank', lambda: LGBMRanker(n_estimators=40, num_leaves=15, n_jobs=2, verbosity=-1), True),
        ]
        try:
            from catboost import CatBoostClassifier
            models.append(('CatBoost', lambda: CatBoostClassifier(iterations=45, thread_count=2, verbose=False, allow_writing_files=False), False))
        except ImportError:
            result['CatBoost'] = {'unavailable': 'package missing'}
        try:
            from xgboost import XGBClassifier
            models.append(('XGBoost', lambda: XGBClassifier(n_estimators=40, max_depth=4, n_jobs=2), False))
        except ImportError:
            result['XGBoost'] = {'unavailable': 'package missing'}
        for name, create, ranker in models:
            started = perf_counter()
            scores = np.zeros(y.shape, dtype=np.float32)
            for train, test in GroupKFold(n_splits=5).split(X, y, groups):
                model = create()
                fit = {'group': [len(fields)] * len(train)} if ranker else {}
                model.fit(X[train].reshape(-1, X.shape[2]), y[train].ravel(), **fit)
                subset = X[test].reshape(-1, X.shape[2])
                predictions = model.predict(subset) if ranker else model.predict_proba(subset)[:, 1]
                scores[test] = predictions.reshape(len(test), -1)
            record(name, scores, None if ranker else .5)
            result[name]['seconds'] = round(perf_counter() - started, 2)
            print(name, result[name]['all'], flush=True)

    if neural:
        from evaluate_mapping_embeddings import OnnxEncoder
        from mapping_research_neural import CrossEncoder
        passages = {
            f: ' '.join((f.replace('_', ' '), *sorted({a for c in candidates.values() for a in c.get(f, [])})))
            for f in fields if f
        }
        passages[''] = 'no match irrelevant administrative notes or insufficient evidence'
        unique = list(dict.fromkeys(queries))
        qindex = {q: i for i, q in enumerate(unique)}
        ordered = [passages[field] for field in fields]
        for key, folder in (('e5', MODELS/'e5'), ('bge', Path('.artifacts/mapping-bge-eval/onnx'))):
            started = perf_counter()
            try:
                model = OnnxEncoder(folder, key, 2)
                vectors = np.concatenate([model.embed(unique[i:i+32], True) for i in range(0,len(unique),32)])
                scores = (vectors @ model.embed(ordered, False).T)[[qindex[q] for q in queries]]
                record(key, scores, .7)
                result[key]['seconds'] = round(perf_counter() - started, 2)
                del model
            except (ImportError, OSError, ValueError, RuntimeError) as error:
                result[key] = {'unavailable': type(error).__name__}
        started = perf_counter()
        try:
            model = CrossEncoder(MODELS/'bge-reranker', 2)
            shortlist = {q: [i for i in np.argsort(X[queries.index(q), :, 2])[-5:] if i != 0] for q in unique}
            pairs = [(q, i) for q in unique for i in shortlist[q]]
            scores_by_pair = {}
            for start in range(0, len(pairs), 32):
                chunk = pairs[start:start+32]
                predictions = model.predict([(q, ordered[i]) for q, i in chunk])
                scores_by_pair.update(zip(chunk, predictions, strict=True))
            scores = np.array([[scores_by_pair.get((q, i), -np.inf) for i in range(len(fields))] for q in queries])
            record('CrossEncoder BGE (fuzzy top 5)', scores, 0)
            result['CrossEncoder BGE (fuzzy top 5)']['seconds'] = round(perf_counter()-started, 2)
        except (ImportError, OSError, ValueError, RuntimeError) as error:
            result['CrossEncoder BGE (fuzzy top 5)'] = {'unavailable': type(error).__name__}
    return result


def reference_results(documents):
    counts, errors = defaultdict(Counter), Counter()
    for doc in documents:
        data = (INBOX/doc['file']).read_bytes()
        for table in doc['tables']:
            area = XlsxTableSelection(source_sha256=doc['sha256'], **{
                key: value for key, value in table['range'].items() if key in XlsxTableSelection.model_fields})
            parsed = parse_selected_xlsx(doc['file'], data, area)
            result = preview(parsed, doc['category'], data=data)
            bucket = counts[doc['category']]
            bucket['tables'] += 1
            bucket['columns'] += len(table['columns'])
            selected = {} if result is None else {m.col: m.field for m in result.sheets[0].mapping}
            if result is not None and 'period' in {expected(doc, col['role']) for col in table['columns']}:
                for h in parsed.sheets[0].header:
                    if h.name and PERIOD_HEADER.fullmatch(h.name.strip()):
                        selected[h.col] = 'period'
            for column in table['columns']:
                truth = expected(doc, column['role'])
                pick = selected.get(column['col'])
                bucket['direct'] += bool(truth)
                bucket['right' if pick and pick == truth else 'wrong' if pick else 'hold' if truth else 'protected'] += 1
            bucket[result.status if result else 'NO_SCHEMA'] += 1
            if result:
                bucket['rows_valid_in_preview'] += result.sheets[0].valid_records
                for i in result.sheets[0].issues:
                    errors[(doc['template'], i.field, i.code, i.message)] += 1
    return dict(counts), [(list(key), total) for key, total in errors.most_common()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--learned', action='store_true')
    parser.add_argument('--neural', action='store_true')
    args = parser.parse_args()
    docs, digest = catalog()
    counts, issues = reference_results(docs)
    print('Reference profiles:', dict(counts), flush=True)
    result = {'catalog_sha256': digest, 'reference_profiles': counts, 'issues': issues,
              'comparison': benchmark(docs, learned=args.learned, neural=args.neural)}
    with args.output.open('x', encoding='utf8') as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
    print('Compared:', ', '.join(result['comparison']), flush=True)


if __name__ == '__main__':
    main()

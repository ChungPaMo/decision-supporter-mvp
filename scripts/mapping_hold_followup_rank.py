"""Research-only candidate expansion and document-level reranking."""
from collections import Counter
from dataclasses import dataclass
import re

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.special import expit
from sklearn.linear_model import LogisticRegression

from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.parsing import Cell
from app.ingest.validation import parse_qty
from evaluate_mapping_hold_recall import matrix_features
from mapping_hold_recall_workflow import has_explicit_bom_ratio_conversion
from mapping_phase5_evidence import format_issue, negative_roles
from mapping_phase6_rank import ordered
from mapping_research_data import norm


def terms(label, expression):
    return bool(re.search(expression, re.sub(r'[\W_]+', ' ', label.casefold())))


def outside_role(header):
    # The registered material master may legitimately call its identifier a purchased component.
    if terms(header, r'\b(po|rma|memo|notes?|cost|valuation|replenishment|returns?|returned)\b|반품|평가 금액|발주 수량|비고'):
        return True
    if terms(header, r'\b(so entry|transaction|order captured|supplier order|open purchase|purchase (count|requested)|financial)\b|전표 입력일'):
        return True
    return bool(negative_roles(header) & {'MONEY', 'COUNTERPARTY', 'RETURNS', 'ORDER_EVENT'})


def role_fields(entity, label):
    """ERP meaning cues. Native formats are still checked independently for each field."""
    if terms(label, r'\b(uom|u m|unit of measure|counting unit|booking measure|reference measure)\b|단위'):
        return ('base_unit',) if entity in ('product', 'material') else ('unit',)
    # Match identity and categorical attributes before the broader lead-word rules.
    if terms(label, r'\b(description|caption|title|name)\b|표기명|명칭|품명'):
        return {'product': ('product_name',), 'material': ('material_name',),
                'monthly_demand': ('product_name',)}.get(entity, ())
    if entity == 'inventory':
        for field, pattern in (
            ('item_type', r'\b(class|classification|item type)\b|재고품 구분'),
            ('as_of_date', r'\b(snapshot|as of|closing day|cutoff|observed)\b|기준일'),
            ('available_qty', r'\b(atp|net|uncommitted|available|after reservations)\b|차감 가용'),
            ('on_hand_qty', r'\b(qoh|gross|physical|including reserved)\b|현재 보유'),
            ('allocated_qty', r'\b(committed|tied to open picks|reserved|reservation|blocked)\b|예약 수량'),
            ('item_id', r'\b(itemno|number|identifier|key|article reference)\b|재고코드'),
        ):
            if terms(label, pattern):
                return (field,)
    if entity == 'bom':
        for field, pattern in (
            ('scrap_rate', r'\b(loss|waste|scrap|discarded|wastage|shrinkage)\b|감모율|손실률'),
            ('base_qty', r'\b(lot size|batch yield|lot output|yield reference|per batch|per order)\b|배치 기준'),
            ('qty_per', r'\b(per|for one|one output)\b|개당'),
            ('line_no', r'\b(position|seq|ordinal|line no)\b|항목 순서'),
            ('valid_from', r'\b(effective from|start of applicability|valid from)\b|시작일'),
            ('valid_to', r'\b(effective to|end of applicability|valid to)\b|종료일'),
            ('is_active', r'\b(current(?: recipe| use)? flag|enabled flag|is active|is current)\b|사용 여부'),
            ('status', r'\b(status|release state)\b|승인 구분'),
            ('bom_version', r'\b(rev|revision|version)\b|개정차수'),
            ('component_type', r'\b(comp kind|item class|article class|component (type|class))\b|품목 유형'),
            ('bom_id', r'\b(formula no|recipe registration|composition ledger|specification identifier|recipe (master|identifier)|bom master)\b|(?:명세|배합) 등록번호'),
            ('component_id', r'\b(constituent|component|ingredient|comp)\b|하위 자재'),
            ('product_id', r'\b(fg|parent|finished article|finished product|product id)\b|상위 완성품'),
        ):
            if terms(label, pattern):
                return (field,)
    if entity == 'monthly_demand':
        if terms(label, r'\b(yyyymm|bucket|month|period)\b|귀속월|대상월|계획월'):
            return ('period',)
        if terms(label, r'\b(fcst units|forecast requirement|customer requirement|demand qty|anticipated demand)\b|예상 물량|예상 출고 수량|요구량|필요 물량'):
            return ('demand_qty',)
    if entity in ('product', 'material') and terms(
            label, r'\b(ss|buffer|service floor|safety stock|reserve target)\b|결품방지|비상 보유'):
        return ('safety_stock_qty',)
    if entity == 'product' and terms(label, r'\b(fg kind|family flag|product type)\b|제조품 유형'):
        return ('product_type',)
    if terms(label, r'\b(sku|skuno|partno|identifier|number|key|code|article no)\b|코드'):
        return {'product': ('product_id',), 'material': ('material_id',),
                'monthly_demand': ('product_id',)}.get(entity, ())
    return ()


@dataclass
class Evidence:
    eligible: np.ndarray
    role: np.ndarray
    excluded: tuple
    overrides: tuple
    features: np.ndarray


def decimal_review(observation):
    """Recognize repository-native plain decimal syntax, with no inferred locale conversion."""
    values = observation.scalar_values
    return bool(values and all(re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', value) and
                               parse_qty(Cell(value, 'text'), scale=6)[1] is None for value in values))


def corroborated_bom_quantity(header, observation, paired_unit):
    """The word 'amount' may mean material consumption per manufactured unit."""
    return (paired_unit and negative_roles(header) == {'MONEY'} and
            terms(header, r'\b(material|issued|consumed|ingredient)\b') and
            terms(header, r'\b(per|for one)\b.*\b(output|finished|yielded|manufactured)\b') and
            not terms(header, r'\b(price|cost|value|invoiced|currency|krw|usd|eur|jpy)\b|금액|단가') and
            decimal_review(observation))


def evidence(doc, frame):
    fields, entity = frame.item.fields, frame.item.entity
    headers = [column['header'] for column in doc['columns']]
    counts = Counter(map(norm, headers))
    ready = frame.ready.copy()
    role = np.zeros_like(frame.raw)
    excluded, overrides = [], []
    monthly_period = entity == 'monthly_demand' and any(
        role_fields(entity, header) == ('period',) and not outside_role(header) and
        obs.ratio('explicit_month') == 1
        for header, obs in zip(headers, frame.item.observations, strict=True))
    paired_unit = entity == 'bom' and any(
        role_fields(entity, header) == ('unit',) and obs.ratio('recognized_unit') == 1
        for header, obs in zip(headers, frame.item.observations, strict=True))
    for i, c in enumerate(doc['columns']):
        header = c['header']
        observation = frame.item.observations[i]
        consumption = entity == 'bom' and corroborated_bom_quantity(header, observation, paired_unit)
        native_loss = entity == 'bom' and role_fields(entity, header) == ('scrap_rate',)
        pct = bool(c['values'] and all(re.fullmatch(r'\d+(?:\.\d+)?%', v) for v in c['values']))
        pct_conversion = native_loss and pct and frame.item.hard[i, fields.index('scrap_rate')] == 'PERCENT_NEEDS_CONVERSION'
        if has_explicit_bom_ratio_conversion(entity, header, c['values']) or pct_conversion:
            reason = 'TRANSFORM_REQUIRED'
        elif counts[norm(header)] > 1:
            reason = 'UNRESOLVED'
        elif frame.item.route_suspect or (outside_role(header) and not consumption):
            reason = 'NO_MATCH'
        else:
            reason = None
        excluded.append(reason)
        if reason:
            ready[i] = False
            continue
        for field in role_fields(entity, header):
            if field not in fields:
                continue
            j = fields.index(field)
            # Permit only a review candidate for a business-role false positive. Native
            # validation and explicit non-mapping/duplicate/route checks still hold.
            hard = frame.item.hard[i, j]
            role_false_positive = hard == 'SOURCE_ROLE_CONFLICT' and format_issue(field, observation, header) is None
            decimal_review_only = (field == 'qty_per' and hard == 'LOCALE_NEEDS_CONFIRMATION' and
                                   decimal_review(observation))
            monthly_forecast = (field == 'demand_qty' and hard == 'OTHER_BUSINESS_MEASURE_IS_NOT_DEMAND' and monthly_period
                                and terms(header, r'예상|예측|\b(forecast|planned|anticipated)\b')
                                and format_issue(field, observation, header) is None)
            bom_quantity = field == 'qty_per' and hard == 'MONEY_IS_NOT_QUANTITY' and consumption
            if not ready[i, j] and (role_false_positive or decimal_review_only or monthly_forecast or bom_quantity):
                ready[i, j] = True
                overrides.append((i, j, hard))
            role[i, j] = float(ready[i, j])
    context = np.stack((role, frame.item.relations, frame.neighborhood, frame.alias), axis=-1)
    has_anchor = np.broadcast_to(role.max(axis=0), role.shape)
    return Evidence(ready, role, tuple(excluded), tuple(overrides),
                    np.concatenate((matrix_features(frame), context, (has_anchor - role)[:, :, None]), axis=-1))


def fit_models(docs, frames, evs):
    """Shared typed pairwise verifier and entity-specific pointwise classifiers."""
    pairs, labels = [], []
    specialist = {}
    for doc, frame, ev in zip(docs, frames, evs, strict=True):
        gold = np.asarray([[c['expected'] == f for f in frame.item.fields] for c in doc['columns']])
        xs, ys = specialist.setdefault(doc['entity'], ([], []))
        xs.extend(ev.features[ev.eligible])
        ys.extend(gold[ev.eligible])
        for i, j in zip(*np.where(gold & ev.eligible), strict=True):
            for u, v in [(i, k) for k in np.flatnonzero(ev.eligible[i] & ~gold[i])] + [
                    (t, j) for t in np.flatnonzero(ev.eligible[:, j] & ~gold[:, j])]:
                delta = ev.features[i, j] - ev.features[u, v]
                pairs.extend((delta, -delta))
                labels.extend((1, 0))
    pair = LogisticRegression(C=1., fit_intercept=False, max_iter=400).fit(pairs, labels)
    return pair, {entity: LogisticRegression(C=1., max_iter=400).fit(xs, ys)
                  for entity, (xs, ys) in specialist.items()}


def union_mask(frame, ev, scores, embedding=None):
    allowed = ev.eligible
    pool = np.zeros_like(allowed)
    scorers = [scores[x] for x in ('rapidfuzz_pairs', 'bm25', 'raw_hgb', 'direct', 'two_stage')]
    if embedding is not None:
        scorers.append(embedding)
    for score in scorers:
        for i, row in enumerate(ordered(score, allowed)):
            pool[i, list(row[:3])] = True
    for j, rows in enumerate(ordered(scores['two_stage'].T, allowed.T)):
        pool[list(rows[:2]), j] = True
    return (pool | (ev.role > 0) | (frame.alias >= .82)) & allowed


def market_scores(frame, ev, prior, models):
    pair, specialists = models
    shape = frame.raw.shape
    x = ev.features.reshape(-1, ev.features.shape[-1])
    point = specialists[frame.item.entity].predict_proba(x)[:, 1].reshape(shape)
    utility = pair.decision_function(x).reshape(shape)
    pairwise = np.zeros_like(point)
    for i in range(shape[0]):
        js = np.flatnonzero(ev.eligible[i])
        if len(js):
            p = expit(utility[i, js, None] - utility[i, js][None, :])
            pairwise[i, js] = (p.sum(axis=1) - .5) / max(1, len(js)-1) if len(js) > 1 else .9
    base = prior['two_stage']
    return point, pairwise, base


def with_locks(lines, locks):
    return [(locked, *[j for j in row if j != locked]) if locked is not None else row
            for row, locked in zip(lines, locks, strict=True)]


def joint(matrix, lines, locks, required, gate=.16):
    """One lead per standard field when available. Other options still need review."""
    n, m = matrix.shape
    used = {j for j in locks if j is not None}
    weights = np.full((n, m+n), -1e6)
    for i, row in enumerate(lines):
        weights[i, m+i] = 0.
        if locks[i] is None:
            for j in row:
                if j not in used and matrix[i, j] >= gate:
                    weights[i, j] = matrix[i, j] - gate + .03 * required[j]
    _, assigned = linear_sum_assignment(weights, maximize=True)
    return with_locks(lines, [old if old is not None else int(j) if j < m else None
                              for old, j in zip(locks, assigned, strict=True)])


def variants(frame, ev, old_scores, embedding, models, locks):
    mask = union_mask(frame, ev, old_scores, embedding)
    lexical = union_mask(frame, ev, old_scores)
    point, pair, base = market_scores(frame, ev, old_scores, models)
    by_field = np.where(ev.eligible, base, -1.)
    inverse = np.argsort(np.argsort(-by_field, axis=0, kind='stable'), axis=0, kind='stable')
    requires = [ENTITY_FIELDS[frame.item.entity][field]['required'] for field in frame.item.fields]
    semantic = .30 * base + .26 * point + .21 * pair + .27 * ev.role + .06 * frame.item.relations
    role_first = .24 * base + .24 * point + .20 * pair + .39 * ev.role + .06 * frame.item.relations
    normal_forms = .06 * frame.alias
    reverse = semantic + normal_forms + np.where(base >= .08, .05 / (1 + inverse), 0.)
    score = {
        'no_gate': base, 'union_no_e5': base, 'union_e5': base,
        'pairwise': .46 * base + .40 * pair, 'specialist': .45 * base + .45 * point,
        'role_only': .65 * base + .35 * ev.role,
        'typed_no_e5': semantic, 'typed_no_examples': semantic, 'typed_examples': semantic + normal_forms,
        'typed_inverse': reverse, 'typed_joint': reverse, 'typed_role_first': role_first,
    }
    ranked = {}
    for label, matrix in score.items():
        offline = label in ('union_no_e5', 'typed_no_e5', 'typed_role_first')
        eligible = ev.eligible if label == 'no_gate' else lexical if offline else mask
        if label not in ('no_gate', 'union_no_e5', 'union_e5'):
            # Pairwise margins are relative and cannot establish existence of a match.
            rows = (base.max(axis=1) >= .035) | (ev.role.max(axis=1) > 0) | (point.max(axis=1) >= .70)
            eligible = eligible & rows[:, None]
        lines = ordered(matrix, eligible)
        ranked[label] = joint(matrix, lines, locks, requires) if label == 'typed_joint' else with_locks(lines, locks)
    return ranked, score

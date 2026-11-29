"""Evidence-based recovery for a given BOM or inventory table. Offline research only."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re

from app.ingest.validation import normalize_unit
from evaluate_mapping_hold_reset import DATE, UNIT_FORMS, Decision, promoted
from mapping_hold_reset_transfer import (
    ALLOCATED, AVAILABLE, BASEWORD, CHILD, DOSAGE, IDENTITY, MEASURE, PARENT, RECIPE, caps_code,
    samples, typed_choice,
)


PARENT_ROLE = re.compile(r'assembly|being built|assembled|manufactur|finished|produced|executed|goods made|출력|상위|完成|acabado', re.I)
INPUT_ROLE = re.compile(r'draw|charge|consum|withdraw|source (?:article|part)|debit|feedstock|part inventory|bauteil|child|entnahme|consumable|부자재|소모|投入|material de entrada', re.I)
OTHER_ID = re.compile(r'vendor|supplier|customer|warehouse (?:code|identifier)|(?:bin|space|location) (?:code|location|identifier)|구매처|공급사|거래처', re.I)
FORECAST = re.compile(r'forecast|project|estimat|expected|delivery|arrival|transit|^due in|receiv|inbound|incoming|supply outstanding|open (?:purchase|order)|re.?order|threshold|valuation|price|cost|yield|wip|금액|단가|예상|예정|발주|入荷|発注|valorisation', re.I)
CURRENT = re.compile(r'physic|actual|counted|verified|on.hand|onsite|held units|real balance|existan|실사|실물|실재고|実在庫|実棚|compt', re.I)
RESERVATION = re.compile(r'commitment|booked against|reservation|allocated|on hold for shipment|출고 확보|réserv', re.I)
AVAILABLE_EXPLICIT = re.compile(r'available|release|ready to issue|stock libre|가용', re.I)
DATE_LABEL = re.compile(r'\bdate\b|\bday\b|snapshot|closing|effective|inventory counted on|기준일|실사일|대조일|실시일|일자|日', re.I)
ORDINAL = re.compile(r'ordina|sequence|position|line (?:no|number)|항번|순번|明細番号', re.I)
REPEAT_BASE = re.compile(r'defined lot|standard|planned build|nominal|normal batch|normali[sz]ed|basis|reference|scheduled unit|기준|표준|\bper\b|基準|nominale|cantidad base', re.I)
FRACTION = re.compile(r'fraction|decimal|소수|比率', re.I)
WASTE = re.compile(r'loss|scrap|wastage|폐기|손실|廃棄', re.I)
TOKEN_ID = re.compile(r'part number|article number|token|(?:part|article|material).{0,18}(?:\bref\b|kennung)|ref$|식별|품번', re.I)
MEASURE_LABEL = re.compile(r'\bu/?m\b|scale|dimension|measurement|measure|units?\b|단위|単位|einheit|unité', re.I)
ACTIVE_BALANCE = re.compile(r'(?:physical|actual|counted|inventory).{0,14}(?:balance|stock|quantity|count|units)|실사|실물|実棚|実在庫|stock compt', re.I)
CONTROLLED_DOC = re.compile(r'\b(?:master|approved|released)\b.{0,24}\b(?:issue|sheet|form|ticket|record)\b', re.I)


@dataclass(frozen=True)
class Evidence:
    field: str
    reason: str
    strength: int


def header(column):
    return column.record['header']


def is_parent(text):
    return bool(PARENT.search(text) or PARENT_ROLE.search(text))


def is_input(text):
    return bool(CHILD.search(text) or INPUT_ROLE.search(text))


def is_measure(text):
    return bool(MEASURE.search(text) or MEASURE_LABEL.search(text))


def nums(column):
    values = column.record.get('aligned', [])
    try:
        parsed = [Decimal(v) if v.strip() else None for v in values]
    except InvalidOperation:
        return []
    return parsed if all(v is None or v.is_finite() for v in parsed) else []


def identity_shape(column):
    values = samples(column)
    return len(values) >= 4 and sum(caps_code(v) for v in values) >= .72 * len(values)


def labelled_identity(text):
    return bool(IDENTITY.search(text) or TOKEN_ID.search(text))


def vector(column):
    return column.record.get('aligned', [])


def repeated_parent(column):
    values = samples(column)
    counts = len(set(values))
    return len(values) >= 6 and 2 <= counts <= len(values) // 2


def grouped_measure(column, parent):
    groups = defaultdict(set)
    for code, value in zip(vector(parent), nums(column)):
        if code and value is not None:
            groups[code].add(value)
    if len(groups) < 2 or any(not entries for entries in groups.values()):
        return 'unknown'
    sets = list(groups.values())
    if all(len(entries) == 1 for entries in sets):
        return 'per-parent'
    if sum(len(entries) > 1 for entries in sets) >= 2:
        return 'per-line'
    return 'unknown'


def paired_code(column, peer):
    pairs = {(first, second) for first, second in zip(vector(column), vector(peer)) if first and second}
    return (len(pairs) >= 2 and len({first for first, _ in pairs}) == len(pairs)
            and len({second for _, second in pairs}) == len(pairs)
            and all(first != second for first, second in pairs))


def line_sequence(values):
    if len(values) < 6 or any(v is None or v <= 0 or v != v.to_integral_value() for v in values):
        return False
    steps = [y - x for x, y in zip(values, values[1:])]
    return bool(steps.count(0) == 0 and any(s < 0 for s in steps) and sum(s > 0 for s in steps) >= 4)


def arithmetic_stock(column, role, columns):
    values = nums(column)
    if len(values) < 5:
        return False
    actual = [pe for pe in columns if pe.physical != column.physical and CURRENT.search(header(pe))
              and not (FORECAST.search(header(pe)) or AVAILABLE.search(header(pe)) or AVAILABLE_EXPLICIT.search(header(pe)))]
    counterparts = ([pe for pe in columns if AVAILABLE.search(header(pe)) or AVAILABLE_EXPLICIT.search(header(pe))]
                    if role == 'allocated_qty' else [pe for pe in columns if ALLOCATED.search(header(pe)) or RESERVATION.search(header(pe))])
    for physical in actual:
        for peer in counterparts:
            if peer.physical == column.physical or peer.physical == physical.physical or FORECAST.search(header(peer)):
                continue
            triples = [(x, y, z) for x, y, z in zip(values, nums(physical), nums(peer)) if None not in (x, y, z)]
            if len(triples) >= 5 and all(x >= 0 and x + z == y for x, y, z in triples) and len({x for x, _, _ in triples}) >= 2:
                return True
    return False


def explicit_stock_anchor(column, columns):
    dates = any(DATE_LABEL.search(header(c)) and not FORECAST.search(header(c)) and date_shape(c) for c in columns)
    physical = any(c.physical != column.physical and (CURRENT.search(header(c)) or ACTIVE_BALANCE.search(header(c)))
                   and not FORECAST.search(header(c)) and nums(c) for c in columns)
    return dates and physical


def date_shape(column):
    values = samples(column)
    return len(values) >= 4 and all(DATE.match(v) for v in values)


def unit_shape(column):
    values = samples(column)
    return len(values) >= 4 and all(normalize_unit(v) is not None or v.casefold() in UNIT_FORMS for v in values)


def missing_unit_semantics(column, columns):
    if 'unit' not in column.record['fields'] or not unit_shape(column):
        return False
    idx = column.record['fields'].index('unit')
    if column.record['guard'][idx] != 'UNREGISTERED_OR_MIXED_UNIT':
        return False
    text = header(column)
    if not is_measure(text) or FORECAST.search(text) or is_parent(text):
        return False
    return column.scope == 'inventory' or is_input(text) or sum(unit_shape(c) for c in columns) == 1


def choose_evidence(column, peers, mode):
    text = header(column)
    hints = []
    typed = typed_choice(column)
    if typed and (column.scope != 'inventory' or typed != 'allocated_qty'
                  or arithmetic_stock(column, typed, peers) or explicit_stock_anchor(column, peers)):
        if typed != 'unit' or (is_measure(text) and not is_parent(text)):
            hints.append(Evidence(typed, 'typed-header-and-profile', 3))
    if mode == 'typed':
        return hints[0] if hints else None

    is_code = identity_shape(column) and labelled_identity(text) and not is_measure(text) and not OTHER_ID.search(text)
    amounts = nums(column)
    if column.scope == 'bom':
        parent = is_parent(text)
        child = is_input(text)
        if is_code and not FORECAST.search(text):
            parent_peers = [c for c in peers if c is not column and is_parent(header(c))
                            and identity_shape(c) and repeated_parent(c)]
            if (CONTROLLED_DOC.search(text) and len(parent_peers) == 1 and repeated_parent(column)
                    and paired_code(column, parent_peers[0])
                    and any(c is not column and is_input(header(c)) and identity_shape(c) for c in peers)):
                hints.append(Evidence('bom_id', 'document-identifier-aligned-to-distinct-parent', 6))
            if RECIPE.search(text) and not parent and not child:
                hints.append(Evidence('bom_id', 'recipe-identity', 4))
            if parent and not child:
                hints.append(Evidence('product_id', 'parent-identity', 5))
            if child and not parent:
                hints.append(Evidence('component_id', 'input-identity', 5))
        if is_measure(text) and unit_shape(column) and not parent and not FORECAST.search(text):
            if child or sum(unit_shape(c) for c in peers) == 1:
                hints.append(Evidence('unit', 'material-measure-and-values', 4))
        if amounts and not FORECAST.search(text) and not is_measure(text):
            if ORDINAL.search(text) and not column.structure['depth'] and line_sequence(amounts):
                hints.append(Evidence('line_no', 'observed-repeating-ordinal', 5))
            parents = [c for c in peers if c.physical != column.physical and is_parent(header(c))
                       and not is_input(header(c)) and identity_shape(c) and repeated_parent(c)]
            grouped = grouped_measure(column, parents[0]) if len(parents) == 1 else 'unknown'
            if REPEAT_BASE.search(text) and not ORDINAL.search(text) and not column.structure['depth']:
                if (parent and not child and grouped == 'per-parent') or (
                    not child and grouped == 'per-parent' and BASEWORD.search(text)
                ):
                    hints.append(Evidence('base_qty', 'constant-within-output-identifier', 5))
                if grouped == 'per-line' and (child or DOSAGE.search(text)) and not WASTE.search(text):
                    hints.append(Evidence('qty_per', 'varies-within-output-identifier', 5))
            if WASTE.search(text) and FRACTION.search(text) and all(n is not None and 0 <= n <= 1 for n in amounts):
                hints.append(Evidence('scrap_rate', 'observed-loss-fraction', 5))
        if date_shape(column) and re.search(r'effectiv|valid|applicab|효력|적용|有効', text, re.I):
            if re.search(r'from|start|begin|시작|개시|開始', text, re.I):
                hints.append(Evidence('valid_from', 'effective-date-start', 4))
            if re.search(r'until|ends?|through|종료|終了', text, re.I):
                hints.append(Evidence('valid_to', 'effective-date-end', 4))
    elif column.scope == 'inventory' and not FORECAST.search(text):
        if is_code:
            hints.append(Evidence('item_id', 'observed-item-identifier', 4))
        if date_shape(column) and DATE_LABEL.search(text) and not re.search(r'posting|ship|dispatch|expiration', text, re.I):
            hints.append(Evidence('as_of_date', 'stock-dated-observation', 4))
        if is_measure(text) and unit_shape(column) and sum(unit_shape(c) for c in peers) == 1:
            hints.append(Evidence('unit', 'stock-measure-and-values', 4))
        if amounts:
            if AVAILABLE.search(text) or AVAILABLE_EXPLICIT.search(text):
                hints.append(Evidence('available_qty', 'available-quantity-role', 4))
            elif ALLOCATED.search(text) or RESERVATION.search(text):
                if arithmetic_stock(column, 'allocated_qty', peers):
                    hints.append(Evidence('allocated_qty', 'available-plus-reserved-equals-on-hand', 6))
                elif explicit_stock_anchor(column, peers):
                    hints.append(Evidence('allocated_qty', 'reserved-with-observed-count-and-date', 4))
            elif CURRENT.search(text) or ACTIVE_BALANCE.search(text):
                hints.append(Evidence('on_hand_qty', 'observed-physical-quantity', 4))
    if not hints:
        return None
    top = max(hints, key=lambda h: h.strength)
    return top if all(h.field == top.field for h in hints if h.strength == top.strength) else None


def table_groups(columns):
    groups = defaultdict(list)
    for c in columns:
        if c.record is not None:
            groups[c.identifier.rsplit(':', 1)[0]].append(c)
    return groups


def eligible(column, decision, field):
    return (field in decision.review and field in column.record['fields']
            and bool(column.record['allowed'][column.record['fields'].index(field)]))


def assign_evidence(columns, anchors, groups, *, mode, correction):
    revised = []
    metadata = []
    for column, prior in zip(columns, anchors, strict=True):
        if column.record is None:
            revised.append(prior)
            metadata.append({})
            continue
        peers = groups[column.identifier.rsplit(':', 1)[0]]
        evidence = choose_evidence(column, peers, mode)
        semantic = 'unit' if missing_unit_semantics(column, peers) else None
        new = prior
        if evidence and not prior.primary and eligible(column, prior, evidence.field):
            new = promoted(prior, evidence.field, evidence.reason)
        if correction and (column.scope == 'bom' and prior.primary == 'component_id' and evidence
                           and evidence.field == 'product_id' and evidence.strength >= 5
                           and eligible(column, prior, evidence.field) and repeated_parent(column)
                           and any(c is not column and is_input(header(c)) and identity_shape(c) and not is_parent(header(c))
                                   for c in peers)):
            new = Decision(evidence.field, prior.review, prior.raw, 'parent-identity-corrected')
        revised.append(new)
        item = {'semantic_only': semantic}
        if evidence:
            item.update(field=evidence.field, rule=evidence.reason, strength=evidence.strength)
        metadata.append(item)
    return revised, metadata

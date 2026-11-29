"""Common, document-local decision rules for the v2 research replay."""

from collections import Counter
import re


POLICY = {'version': 'common-single-20261128-v2', 'robust': .92, 'verifier': .60,
          'review': .45, 'strong_verifier': .90, 'margin': .10,
          'stages': ['verified-row-relations', 'preview', 'mini-on-conflict', 'pro-on-conflict',
                     'exact-cache-corroboration', 'typed-pair-on-residual']}
KEYS = {'bom_id', 'product_id', 'component_id'}
STOCK = {'on_hand_qty', 'allocated_qty', 'available_qty'}
VULNERABLE = KEYS | STOCK | {'qty_per', 'base_qty', 'scrap_rate', 'bom_version'}
OTHER = {'NON_MAPPING', 'NON_MATCH', 'TRANSFORM_REQUIRED', 'NEEDS_TRANSFORM', 'TRANSFORM'}
TICKET = re.compile(r'\b(?:work[ -]?order|instruction ticket|tracking tag|fixture(?:\s+id)?|'
                    r'operator (?:id|code)|routing ticket)\b|작업\s*지시|치공구|담당자|사용\s*형틀', re.I)
EQUIVALENT = re.compile(r'\b(?:equivalents?|converted (?:stock|balance)|package equivalents?)\b|환산|포장\s*환산', re.I)
LOT_TOTAL = re.compile(r'\b(?:total (?:lot|shift|batch)|(?:lot|shift|batch) total|'
                       r'(?:total|entire) (?:material )?(?:charge|requirement|consumption))\b|'
                       r'(?:전체|누계)\s*[^\n]{0,10}(?:투입|소요)|(?:투입|소요)\s*누계', re.I)
DEPTH = re.compile(r'\b(?:depth|level of nesting|hierarchy|tree level)\b|계층|적층\s*참조|단계\s*참조', re.I)
PERSON = re.compile(r'\b(?:clerk|employee|operator|assignee)\b|담당자|작업자|검수원', re.I)
RELEASE_FREE = re.compile(r'\b(?:uncommitted|unallocated|unreserved|untied|available|unassigned)\b|'
                          r'\b(?:not|never)\s+(?:tied|tagged|assigned|committed|allocated|reserved)\b|'
                          r'\b(?:after|less|net of|minus)\s+(?:the\s+)?(?:allocation|reservation|commitment)|'
                          r'가용|미할당|미배정|미확약|(?:확약|예약|할당)\s*차감\s*후', re.I)
RELEASE_RESERVED = re.compile(r'\b(?:allocated|allocation|committed|commitment|reserved|reserved for|'
                              r'tagged to|tied to|earmarked|assigned)\b|할당|확약|예약|약정', re.I)
COUNTED = re.compile(r'\b(?:physical|on.hand|counted|stocktake|gross)\b|실사|현재고|계수|실물', re.I)
BILL_KEY = re.compile(r'\b(?:bill|recipe|formula|composition|debit sheet|material index|drawing index)\b.*'
                      r'\b(?:key|reference|identifier|index|no\.?|number)\b|'
                      r'(?:배합|조합|구성|소요|충진|구비)\s*(?:표|문서|근거|전표|서|관리)'
                      r'[^\n]{0,9}(?:키|관리번호|참조|원본|철|전표)|구성\s*전표', re.I)
OUTPUT_KEY = re.compile(r'\b(?:built|finished|finish item|formed|output|outcome|top item|parent item)\b|'
                        r'완성|완제품|완료품|산출품|출고재|상위\s*품목', re.I)
LOT_OUTPUT = re.compile(r'\b(?:rated|nominal|standard)\b.*\b(?:output|yield|(?:lot|batch) size)\b|'
                        r'(?:표준|기준)\s*[^\n]{0,14}(?:수량|(?:묶음|모듈)\s*수|산출량|생산량)', re.I)
ORDINAL = re.compile(r'\b(?:ordinal|sequence|entry number|line number|line no\.?|row order)\b|'
                     r'기재\s*순|순번|순서|행\s*번호', re.I)
DATE_END = re.compile(r'\b(?:end(?:ing)?|expires?|expiration|valid\s+to|until)\b|종료|만료|유효\s*종료', re.I)
DATE_START = re.compile(r'\b(?:start(?:ing)?|commences?|valid\s+from|effective\s+from)\b|시작|개시|유효\s*시작', re.I)
AS_OF = re.compile(r'\b(?:as[- ]of|snapshot|(?:closing|count|inventory|stock)\s+(?:day|date))\b|'
                   r'기준\s*일|(?:실사|계수|재고)\s*(?:효력|기준|마감)?\s*일', re.I)


def enforce_observed_roles(rows):
    """Retain every format restriction and add only explicit role contradictions."""
    out = []
    for row in rows:
        blocked = dict(row['guard'])
        header = row['header']
        fields = (set(KEYS) if row['scope'] == 'bom' and TICKET.search(header) else set())
        if row['scope'] == 'inventory' and EQUIVALENT.search(header):
            fields |= STOCK
        if row['scope'] == 'bom' and LOT_TOTAL.search(header):
            fields |= {'qty_per', 'base_qty', 'scrap_rate', 'line_no'}
        if row['scope'] == 'bom' and DEPTH.search(header):
            fields.add('line_no')
        if row['scope'] == 'inventory' and PERSON.search(header):
            fields.add('item_id')
        if row['scope'] == 'bom' and DATE_END.search(header) and not DATE_START.search(header):
            fields.add('valid_from')
        if row['scope'] == 'bom' and DATE_START.search(header) and not DATE_END.search(header):
            fields.add('valid_to')
        for field in fields & blocked.keys():
            blocked[field] = blocked[field] or 'OBSERVED_ROLE_CONTRADICTION'
        out.append(row | {'guard': blocked})
    return out


def allowed(row, field):
    return field in row['guard'] and row['guard'][field] is None


def lead(scores):
    return max(scores, key=lambda name: (scores[name], name))


def margin(scores, field):
    return scores.get(field, 0.) - max((value for name, value in scores.items() if name != field), default=0.)


def structural_anchors(rows, exact, neural, verifier):
    """Add a role only when lexical direction and same-table values agree."""
    from evaluate_mapping_single_optimization import repeated_bom_key
    from mapping_literature_evidence import direct_decisions
    from optimize_mapping_single_document import numbers, stock_relation

    offers = [{} for _ in rows]
    if rows[0]['scope'] == 'inventory':
        if relation := stock_relation(rows):
            total, left, right = relation
            free = [i for i in (left, right) if RELEASE_FREE.search(rows[i]['header'])]
            reserved = [i for i in (left, right) if RELEASE_RESERVED.search(rows[i]['header']) and i not in free]
            counting = (COUNTED.search(rows[total]['header']) or exact[total] == 'on_hand_qty' or
                        'on_hand_qty' in (lead(neural[total]), lead(verifier[total])))
            if len(free) == len(reserved) == 1 and counting:
                trio = {total: 'on_hand_qty', free[0]: 'available_qty', reserved[0]: 'allocated_qty'}
                if all(exact[i] in (None, role) and allowed(rows[i], role) for i, role in trio.items()):
                    for i, role in trio.items():
                        offers[i] = {role: 2.}
        for i, row in enumerate(rows):
            if AS_OF.search(row['header']) and allowed(row, 'as_of_date'):
                offers[i] = {'as_of_date': 1.}
    else:
        for i, row in enumerate(rows):
            header = row['header']
            values = numbers(row['sample'])
            if LOT_OUTPUT.search(header) and allowed(row, 'base_qty') and values:
                if all(value > 0 and value == value.to_integral_value() for value in values):
                    offers[i] = {'base_qty': 2.}
                    continue
            if ORDINAL.search(header) and allowed(row, 'line_no') and values:
                ascents = sum(a < b for a, b in zip(values, values[1:]))
                if ascents >= len(values) / 2:
                    offers[i] = {'line_no': 1.}
            if DATE_END.search(header) and allowed(row, 'valid_to') and not DATE_START.search(header):
                offers[i] = {'valid_to': 1.}
            if DATE_START.search(header) and allowed(row, 'valid_from') and not DATE_END.search(header):
                offers[i] = {'valid_from': 1.}
            if bool(BILL_KEY.search(header)) == bool(OUTPUT_KEY.search(header)):
                continue
            role = 'bom_id' if BILL_KEY.search(header) else 'product_id'
            if not values and repeated_bom_key(row, role, rows):
                offers[i] = {role: 1.}
    votes = Counter(role for proposal in offers for role in proposal)
    return direct_decisions(rows, [{r: v for r, v in proposal.items() if votes[r] == 1}
                                   for proposal in offers], 0., exact)


def local_options(rows, neural, verifier):
    offers = []
    for row, n, v in zip(rows, neural, verifier, strict=True):
        first, second = lead(n), lead(v)
        strong_neural = n[first] >= POLICY['robust'] and (first == second or v[second] < POLICY['verifier'])
        agreement = first == second and first not in STOCK and n[first] >= .65 and v[first] >= POLICY['verifier']
        confirmed_verifier = (first == second and first not in STOCK and n[first] >= POLICY['review'] and
                              v[first] >= POLICY['strong_verifier'] and margin(v, first) >= POLICY['margin'])
        accept = allowed(row, first) and (strong_neural or agreement or confirmed_verifier)
        offers.append({first: n[first] + v.get(first, 0.)} if accept else {})
    return offers


def relation_recovery(rows, decisions, n, v, service_views=()):
    from optimize_mapping_single_document import stock_structure

    if rows[0]['scope'] != 'inventory':
        return decisions
    signals = [[lead(options) if allowed(row, lead(options)) else None
                for row, options in zip(rows, values, strict=True)] for values in (n, v)]
    return stock_structure(rows, decisions, [*signals, *service_views])


def review_targets(rows, current, exact, n, v):
    present = set(current)
    targets = []
    for i, (row, old, fixed, robust, judge) in enumerate(zip(rows, current, exact, n, v, strict=True)):
        if fixed:
            continue
        candidate = lead(robust)
        second = lead(judge)
        viable = any(allowed(row, field) and field not in present and
                     (robust.get(field, 0.) >= POLICY['review'] or judge.get(field, 0.) >= POLICY['verifier'])
                     for field in set(robust) | set(judge))
        disagreement = (old in VULNERABLE and (candidate != old or second != old) and
                        robust[candidate] >= POLICY['review'] and judge[second] >= POLICY['verifier'])
        if (old is None and viable) or disagreement:
            targets.append(i)
    return targets


def view_support(views, position):
    families = {}
    routes = Counter()
    explicit = {}
    for model, semantic in views:
        field = semantic.get(position)
        if field:
            families.setdefault(field, set()).add(model)
            routes[field] += 1
            if field in OTHER:
                explicit.setdefault(model, set()).add(field)
    return families, routes, explicit


def decide(rows, current, exact, neural, verifier, views, active):
    """Resolve competing roles jointly. Only explicit counterevidence unlocks a recommendation."""
    from mapping_literature_evidence import direct_decisions

    locks = list(current)
    offers = [{} for _ in rows]
    events = ['local' if value else 'hold' for value in current]
    active = set(active)
    for i, (row, old, fixed, n, v) in enumerate(zip(rows, current, exact, neural, verifier, strict=True)):
        if fixed or i not in active:
            continue
        families, counts, explicit = view_support(views, i)
        leading = lead(n)
        supported = {}
        for role, models in families.items():
            if not allowed(row, role):
                continue
            pair = len(models) >= 2
            strong = n.get(role, 0.) >= POLICY['review'] or v.get(role, 0.) >= POLICY['verifier']
            strong_pro = ('pro' in models and leading == role and n[role] >= POLICY['review'] and
                          (v.get(role, 0.) >= POLICY['verifier'] or counts[role] >= 2))
            if (pair and (strong or counts[role] >= 3)) or strong_pro:
                supported[role] = 2.*len(models) + .30*counts[role] + n.get(role, 0.) + v.get(role, 0.)
        if not old:
            offers[i] = supported
            if supported:
                events[i] = 'corroborated-recovery'
            continue
        counter = {field: value for field, value in supported.items() if field != old and
                   len(families[field]) >= 2 and counts[field] >= counts[old]+2 and
                   (n.get(field, 0.) >= POLICY['review'] or v.get(field, 0.) >= POLICY['verifier'])}
        if counter and not (n.get(old, 0.) >= POLICY['robust'] and v.get(old, 0.) >= POLICY['verifier']):
            locks[i] = None
            offers[i] = counter | {old: .2 + counts[old]}
            events[i] = 'role-counterevidence'
        elif len(explicit) >= 2 and not families.get(old) and (
                lead(n) in OTHER or lead(v) in OTHER or n.get(old, 0.) < POLICY['robust']):
            locks[i] = None
            events[i] = 'explicit-nondirect'
    picks = direct_decisions(rows, offers, 0., locks)
    return picks, events


def unresolved(rows, decisions, active, views):
    """Escalate active columns with a vacant role or incompatible claims."""
    for i in active:
        current = decisions[i]
        primary = {semantic.get(i) for _, semantic in views if allowed(rows[i], semantic.get(i))}
        if current is None or len(primary) > 1 and primary != {current}:
            return True
    return False


def apply_typed(rows, current, protected, neural, verifier, views, active, statuses):
    """Use candidate-specific verdicts only when another observable signal corroborates them."""
    from mapping_literature_evidence import direct_decisions

    locks = list(current)
    proposals = [{} for _ in rows]
    for i in active:
        row, old, n, v = rows[i], current[i], neural[i], verifier[i]
        if protected[i]:
            continue
        families, _, _ = view_support(views, i)
        candidates = [role for role in row['guard'] if statuses.get(f'{i}:{role}') == 'DIRECT' and allowed(row, role)]
        if len(candidates) == 1:
            field, = candidates
            supported = bool(families.get(field)) and (n.get(field, 0.) >= POLICY['review'] or
                         v.get(field, 0.) >= POLICY['verifier'] or len(families.get(field, ())) >= 2)
            contested = old and statuses.get(f'{i}:{old}') not in ('CONTRADICTED', 'DERIVED')
            if supported and not contested:
                proposals[i] = {field: 2. + n.get(field, 0.) + v.get(field, 0.)}
                locks[i] = None
        elif old and statuses.get(f'{i}:{old}') == 'DERIVED' and (lead(n) in OTHER or lead(v) in OTHER):
            locks[i] = None
    return direct_decisions(rows, proposals, 0., locks)

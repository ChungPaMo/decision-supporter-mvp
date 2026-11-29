"""Inference-only form-independent evidence fusion.

A single caller-supplied table is the assignment scope. No file identifier, label,
archived prediction, or provider cache is part of the input contract.
"""
from collections import Counter
from itertools import permutations
from math import log

from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.mapping_fusion_rules import (
    AS_OF, BILL_KEY, COUNTED, DATE_END, DATE_START, KEYS, LOT_OUTPUT, ORDINAL, OUTPUT_KEY,
    RELEASE_FREE, RELEASE_RESERVED, NON, NON_DIRECT, STOCK, TRANSFORM, allowed, lead, margin, numbers, partitions, stock_relation,
)

POLICY = {'robust': .92, 'verifier': .60, 'review': .45, 'strong_verifier': .90, 'margin': .10}
VULNERABLE = KEYS | STOCK | {'qty_per', 'base_qty', 'scrap_rate', 'bom_version'}
OTHER = NON_DIRECT
NONE = '__NO_DIRECT__'
STOCK_DIRECTIONS = ('on_hand_qty', 'allocated_qty', 'available_qty')
# Frozen development-fold calibration, only used in the original no-vote branch.
DEVELOPMENT_COEFFICIENTS = (
    2.932765907264909, 6.3585453334440025, 1.1067159165504725, .9008036350021026,
    1.2568877619659093, 1.129181503098549, -.33330405058100865, -.07508263326262478,
    .6868901653790791, -2.1678053410785827, -2.693103488381267,
)


def joint_choice(rows, values, threshold):
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    targets = sorted(set().union(*(set(choices) - {NONE} for choices in values)))
    cost = np.full((len(rows), len(rows) + len(targets)), 1000.)
    for i, scores in enumerate(values):
        cost[i, len(targets) + i] = 0.
        for j, field in enumerate(targets):
            if field in scores and scores[field] - scores[NONE] > threshold:
                cost[i, j] = -(scores[field] - scores[NONE] - threshold)
    result = [None] * len(rows)
    for i, j in zip(*linear_sum_assignment(cost), strict=True):
        if j < len(targets):
            result[i] = targets[j]
    return result


def direct_decisions(rows, scores, threshold, anchors):
    occupied = set(anchors) - {None}
    offers = []
    for row, values, anchor in zip(rows, scores, anchors, strict=True):
        floor = max(threshold, values.get(NON, 0.), values.get(TRANSFORM, 0.))
        choices = {f: p - floor for f, p in values.items() if not anchor and f not in occupied
                   and allowed(row, f) and p > floor}
        offers.append(choices | {NONE: 0.})
    return [old or new for old, new in zip(anchors, joint_choice(rows, offers, 0.), strict=True)]


def repeated_bom_key(row, role, peers):
    if role not in ('bom_id','product_id') or not allowed(row,role):
        return False
    own = partitions(row['sample'])
    count = len(set(own))
    # Shared repeated blocks support document/output granularity, not their direction.
    if not (1<count<len(own) and count==1+sum(a!=b for a,b in zip(own,own[1:]))):
        return False
    return any(own==partitions(p['sample']) for p in peers if p is not row)


def stock_structure(rows, base, signals):
    """Resolve the symmetric pair only with observed role evidence or a safe anchor."""
    relation = stock_relation(rows)
    if relation is None:
        return list(base)
    total,*parts = relation
    candidates = []
    for reserve,free in permutations(parts):
        assignments = tuple(zip((total,reserve,free),STOCK_DIRECTIONS,strict=True))
        if any(not allowed(rows[i],f) or base[i] not in (None,*STOCK) for i,f in assignments):
            continue
        anchors = sum(base[i]==f for i,f in assignments[1:])
        votes = [sum(vector[i]==f for vector in signals) for i,f in assignments]
        if votes[0]<2 and base[total]!='on_hand_qty':
            continue
        if not anchors and min(votes[1:])<2:
            continue
        if any(base[i] in STOCK and base[i]!=f for i,f in assignments):
            continue
        candidates.append(((anchors,min(votes[1:]),sum(votes[1:])),assignments))
    candidates.sort(reverse=True)
    if not candidates or len(candidates)>1 and candidates[0][0]==candidates[1][0]:
        return list(base)
    out = [None if p in STOCK else p for p in base]
    for i,f in candidates[0][1]:
        out[i] = f
    return out


def structural_anchors(rows, exact, neural, verifier):
    """Add a role only when lexical direction and same-table values agree."""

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
    """Apply the frozen v2 candidate verdict gate with independent corroboration."""
    locks = list(current)
    proposals = [{} for _ in rows]
    for i in active:
        row, old, n, v = rows[i], current[i], neural[i], verifier[i]
        if protected[i]:
            continue
        families, _, _ = view_support(views, i)
        direct = [role for role in row['guard'] if allowed(row, role) and statuses.get((i, role)) == 'DIRECT']
        old_status = statuses.get((i, old))
        if len(direct) == 1:
            field = direct[0]
            support = families.get(field, ())
            corroborated = support and (n.get(field, 0.) >= POLICY['review'] or
                                        v.get(field, 0.) >= POLICY['verifier'] or len(support) >= 2)
            if corroborated and (not old or old_status in {'CONTRADICTED', 'DERIVED'}):
                proposals[i][field] = 2. + n.get(field, 0.) + v.get(field, 0.)
                locks[i] = None
        elif old_status == 'DERIVED' and (lead(n) in OTHER or lead(v) in OTHER):
            locks[i] = None
    return direct_decisions(rows, proposals, 0., locks)


def evidence(observed, views, *, mode, local_floor, provider_floor):
    offers, locks, states = [], [], []
    for i, col in enumerate(observed):
        votes = Counter(view.get(i) for view in views if i in view)
        non_votes = sum(votes[k] for k in NON_DIRECT)
        variant = {}
        # Schema/structural anchors are hard constraints. Statistical local picks are revisable.
        lock = col['exact'] if not (col['nonmap'] or col['transform']) else None
        if not (col['nonmap'] or col['transform'] or lock):
            for field in col['roles']:
                stat, word = col['stat'][field], col['words'][field]
                typed = field in col['typed']
                support = votes[field]
                local = col['local'] == field
                if support and non_votes and support <= non_votes:
                    continue
                if support:
                    # Separate correspondence from registration. A provider proposal still requires support.
                    if not (support >= 2 or stat >= provider_floor or word >= .22 or typed):
                        continue
                    score = .68*support+.55*stat+.38*word+.28*typed+.08*local
                else:
                    if non_votes or not (local or (stat >= local_floor and (word >= .22 or typed))):
                        continue
                    score = .40*stat+.37*word+.28*typed+.50*local
                if mode != 'pairwise' or word >= -.44 or support >= 2 or local:
                    variant[field] = score
        offers.append(variant)
        locks.append(lock)
        reviewable = any(votes[f] or col['words'][f] >= .22 or col['stat'][f] >= local_floor for f in col['roles'])
        states.append('TRANSFORM_REQUIRED' if col['transform'] or any(votes[f] for f in {'NEEDS_TRANSFORM', 'TRANSFORM', 'TRANSFORM_REQUIRED'}) else
                      'NON_MAPPING' if col['nonmap'] or non_votes else 'REVIEW_CANDIDATE' if variant or reviewable else 'HOLD')
    return offers, locks, states


def assign(observed, views, *, mode, local_floor, provider_floor):
    offers, locks, states = evidence(observed, views, mode=mode, local_floor=local_floor, provider_floor=provider_floor)
    occupied = set(locks) - {None}
    offers = [{f: s for f,s in choices.items() if f not in occupied and s > 0.} for choices in offers]
    if mode == 'pairwise':
        proposal = [max(choices, key=lambda f: (choices[f], f)) if choices else None for choices in offers]
        counts = Counter(proposal)
        picked = [f if counts[f] == 1 else None for f in proposal]
    else:
        picked = joint_choice([col['row'] for col in observed], [c | {NONE: 0.} for c in offers], 0.)
    result = [locked or fresh for locked, fresh in zip(locks, picked, strict=True)]
    return result, ['DIRECT' if field else state for field,state in zip(result, states, strict=True)], offers


def review(observed, picks, offers, first=None):
    """Assess columns within one document, then use its one existing whole-document response."""
    required = {f for f,v in ENTITY_FIELDS[observed[0]['row']['scope']].items() if v['required']}
    missing = required - set(picks)
    output = []
    for i, (col, choice, roster) in enumerate(zip(observed, picks, offers, strict=True)):
        if col['exact'] or col['nonmap'] or col['transform'] or not col['roles']:
            continue
        scores = sorted(roster.values(), reverse=True)
        close = len(scores) > 1 and scores[0]-scores[1] < .20
        disagrees = first is not None and first.get(i) != choice and first.get(i) not in NON_DIRECT
        key_without_anchor = choice in KEYS and col['words'].get(choice, 0.) < .22
        if close or disagrees or key_without_anchor or (not choice and (missing.intersection(col['roles']) or roster)):
            output.append(i)
    return output


def features(observed):
    """Candidate features shared by development OOF scores and frozen replays."""
    rows = [item['row'] for item in observed]
    stock = stock_relation(rows) if rows[0]['scope'] == 'inventory' else None
    signals = []
    for i,item in enumerate(observed):
        sample = [str(v) for v in rows[i]['sample'] if v not in ('', None)]
        unique = len(set(sample))/max(1, len(sample))
        for role in item['roles']:
            recurrence = bool(role in KEYS and rows[i]['scope']=='bom' and repeated_bom_key(rows[i], role, rows))
            arithmetic = bool(stock and role in STOCK and i in stock and (role == 'on_hand_qty') == (i == stock[0]))
            x = (item['words'][role], item['stat'][role], float(role in item['typed']), float(recurrence), float(arithmetic),
                 unique, min(len(sample),14)/14., min(len(rows),24)/24.,
                 float(ENTITY_FIELDS[rows[i]['scope']][role]['required']), float(item['nonmap']), float(item['transform']))
            signals.append((i, role, x))
    return signals


def per_column_evidence(observed, source_claims):
    rows = [item['row'] for item in observed]
    signals = [dict() for _ in rows]
    for i, role, vector in features(observed):
        by_model = source_claims[i]
        signals[i][role] = {'head': vector[0], 'stat': vector[1], 'typed': bool(vector[2]),
                            'relation': bool(vector[3] or vector[4]),
                            'families': tuple(sorted(m for m,vals in by_model.items() if role in vals)),
                            'rejecters': tuple(sorted(m for m,vals in by_model.items() if vals & NON_DIRECT)),
                            'strong_calibrated_evidence': sum(w*x for w, x in zip(DEVELOPMENT_COEFFICIENTS, vector, strict=True))
                            - 5.466306223462194 >= log(4.)}
    return signals


def choose(observed, reference, challenger, claims):
    """Combine evidence without using input paths, document IDs, family labels or gold."""
    evidence = per_column_evidence(observed, claims)
    offers, explanations = [], []
    occupied = set()
    for i, (item, previous, alternative) in enumerate(zip(observed, reference, challenger, strict=True)):
        old_guard = item['row']['guard']
        safe_reference = previous is not None and previous in old_guard and old_guard[previous] is None
        anchor = item['exact'] if item['exact'] in (previous, alternative) and item['exact'] is not None else None
        if anchor:
            occupied.add(anchor)
            offers.append({anchor: 20.})
            explanations.append({'decision': 'schema-anchor', 'signals': evidence[i]})
            continue
        incumbent = evidence[i].get(previous, {})
        proposal = evidence[i].get(alternative, {})
        local = item['local']
        choices = {previous: 4.} if safe_reference else {}
        if previous == alternative or not proposal or item['nonmap'] or item['transform']:
            offers.append(choices)
            explanations.append({'decision': 'preserve-or-hold', 'signals': evidence[i]})
            continue
        voters = len(proposal['families'])
        rejection = len(proposal['rejecters'])
        old_voters = len(incumbent.get('families', ()))
        has_independent = proposal['head'] >= .22 or proposal['typed'] or proposal['relation']
        # Correlated local estimates are one statistical channel. Two Solar aliases are distinct
        # observations, and still do not grant permission to ignore explicit opposing evidence.
        acceptable = voters > rejection and (voters >= 2 or has_independent or proposal['stat'] >= .42)
        if not claims[i]:
            acceptable = has_independent and (proposal['stat'] >= .72 or proposal['strong_calibrated_evidence'])
        replace = (acceptable and voters >= 2 and voters > old_voters and not incumbent.get('relation')
                   and (has_independent or (local == previous and incumbent.get('head', 0.) < .22)))
        if safe_reference and replace:
            choices[alternative] = 5. + min(1., voters*.15)
        elif not safe_reference and acceptable:
            choices[alternative] = 1. + .45*voters+.15*has_independent+.10*proposal['stat']
        offers.append(choices)
        explanations.append({'decision': 'challenge' if replace else 'add' if alternative in choices else 'preserve-or-hold',
                             'signals': evidence[i]})
    rows = [item['row'] for item in observed]
    if occupied:
        offers = [{f:w for f,w in scores.items() if f not in occupied or w == 20.} for scores in offers]
    result = joint_choice(rows, [scores | {NONE: 0.} for scores in offers], 0.)
    return result, explanations


def needs_review(observed, current):
    """Local-only risk evidence. Optional external claims are never prerequisites to this step."""
    required = {f for f,d in ENTITY_FIELDS[observed[0]['row']['scope']].items() if d['required']}
    missing = required - set(current)
    for item, role in zip(observed, current, strict=True):
        if item['exact'] or item['nonmap'] or item['transform']:
            continue
        if role in KEYS and item['words'].get(role, 0.) < .22:
            return True
        if role is None and missing.intersection(item['roles']):
            return True
        if role and any(role != f and w >= item['words'].get(role, 0.)+.44 for f,w in item['words'].items()):
            if item['stat'][role] < .85:
                return True
    return False

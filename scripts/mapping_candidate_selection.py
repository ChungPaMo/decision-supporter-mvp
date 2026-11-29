"""Research-only correspondence validation using frozen local and Solar candidate evidence."""

from collections import Counter
from functools import lru_cache
import re

from app.ingest.mapping import ENTITY_FIELDS
from contracts.mapping_knowledge import BUSINESS_WORDS, CONFLICTS
from mapping_common_v2 import DEPTH, EQUIVALENT, KEYS, LOT_TOTAL, OUTPUT_KEY, PERSON, STOCK, TICKET
from mapping_fixed_h_models import NONE, joint_choice
from mapping_literature_model import ROLE
from mapping_phase5_evidence import FIELD_ENUMS, negative_roles, role_signal
from mapping_research_data import FIELDS, norm
from optimize_mapping_single_document import stock_relation


NON_DIRECT = {'NON_MAPPING', 'NON_MATCH', 'NEEDS_TRANSFORM', 'TRANSFORM', 'TRANSFORM_REQUIRED'}
TRANSFORM = {'NEEDS_TRANSFORM', 'TRANSFORM', 'TRANSFORM_REQUIRED'}
TYPED = frozenset(FIELD_ENUMS) | {'unit', 'line_no', 'valid_from', 'valid_to', 'as_of_date'}
CARD = re.compile(r'[a-z0-9]+|[가-힣]+')
HEADER_LEVEL = re.compile(r'\s+(?:/|\||›|>)\s+')
QUALITY_FAILURE = ('defect', 'defective', 'reject rate', 'quality failure', '불량', '부적합')
INPUT_MATERIAL = ('input material', 'component', 'ingredient', 'consumable', 'material input',
                  '구성품', '원자재', '원재료', '투입재', '자재 사용')
CONSUMPTION = ('usage', 'debit', 'consumption', 'used', 'used up', '사용량', '차감', '소모', '투입량', '소요량')
DIMENSION = ('length', 'area', 'mass', 'volume', '길이', '면적', '질량', '부피')
AGGREGATE = ('total', 'aggregate', 'cumulative', 'shift', 'grand total', '합계', '총', '누계', '교대')


def leaf_headers(rows):
    """Treat a repeated, delimited level as table context only when it is positively identified."""
    levels = [HEADER_LEVEL.split(row['header'], maxsplit=1) for row in rows]
    common = Counter(norm(parts[0]) for parts in levels if len(parts) == 2)
    return [parts[-1] if len(parts) == 2 and common[norm(parts[0])] >= max(3, .75*len(rows)) else parts[0]
            for parts in levels]


@lru_cache(maxsize=8192)
def word_alignment(scope, header, field):
    specs = ENTITY_FIELDS[scope][field]
    name = norm(header)
    aliases = (field, *specs['strong'], *specs['weak'])
    if name in {norm(alias) for alias in (field, *specs['strong'])}:
        return 1.0
    positive, negative = ROLE[field]
    positive += ' ' + BUSINESS_WORDS.get(field, '')
    negative += ' ' + CONFLICTS.get(field, '')
    def count(card):
        return sum(role_signal(header, (word,)) for word in set(CARD.findall(card.casefold())) if len(word) >= 2)
    return max(-1., min(1., .23*count(positive) - .22*count(negative) +
                       .18*any(name == norm(alias) for alias in aliases)))


def applicability(row, header, *, scoped=False):
    """Keep observed value constraints, and distinguish a field's label from its table caption."""
    semantic = negative_roles(header)
    safe = dict(row['guard'])
    out_of_scope = bool(semantic & {'MONEY', 'COUNTERPARTY', 'PURCHASE_ORDER', 'ORDER_EVENT', 'RETURNS'})
    if row['scope'] == 'bom':
        out_of_scope |= bool(TICKET.search(header) or DEPTH.search(header))
    else:
        out_of_scope |= bool(PERSON.search(header))
    for field, cause in safe.items():
        # MONEY_ROLE is added after the value-format check. Only the hierarchical lexical case can be reconsidered.
        if cause == 'MONEY_ROLE' and header != row['header'] and 'MONEY' not in semantic:
            safe[field] = None
    transform = bool(EQUIVALENT.search(header) or any(safe[f] == 'PERCENT_NEEDS_CONVERSION' for f in safe))
    if scoped and row['scope'] == 'bom':
        output_defect = OUTPUT_KEY.search(header) and role_signal(header, QUALITY_FAILURE) and not role_signal(header, INPUT_MATERIAL)
        transform |= ('%' in header or '％' in header or bool(LOT_TOTAL.search(header)) or
                      (role_signal(header, CONSUMPTION) and (role_signal(header, DIMENSION) or role_signal(header, AGGREGATE))))
        out_of_scope |= bool(output_defect)
    return safe, out_of_scope, transform


def rank_value(values, role):
    if role not in values:
        return 0.
    ranks = sum(value > values[role] for value in values.values())
    margin = values[role] - max((v for f,v in values.items() if f != role), default=0.)
    return max(0., 1./(ranks+1) + min(.55, max(0., margin)) - .25*(ranks > 1))


def observations(rows, exact, local, neural, verifier, *, scoped=False):
    headers = leaf_headers(rows)
    result = []
    stock = stock_relation(rows) if rows[0]['scope'] == 'inventory' else None
    for i, (row, header, locked, picked, n, v) in enumerate(zip(rows, headers, exact, local, neural, verifier, strict=True)):
        safe, nonmap, transform = applicability(row, header, scoped=scoped)
        roles = [f for f in ENTITY_FIELDS[row['scope']] if f in safe and safe[f] is None and not (row['scope'] == 'inventory' and
                 f in STOCK and (EQUIVALENT.search(header) or (stock and i not in stock)))]
        if stock:
            roles = [f for f in roles if f not in STOCK or (f == 'on_hand_qty') == (i == stock[0])]
        doc_role = {f: word_alignment(row['scope'], header, f) for f in roles}
        typed = {f for f in roles if f in TYPED and not any(FIELDS[g][0] == FIELDS[f][0] for g in roles if g != f)}
        ranked = {f: .34*rank_value(n, f)+.30*rank_value(v, f) for f in roles}
        result.append({'row': row | {'guard': safe}, 'header': header, 'roles': roles, 'words': doc_role,
                       'typed': typed, 'stat': ranked, 'exact': locked if locked in roles else None,
                       'local': picked if picked in roles else None, 'nonmap': nonmap, 'transform': transform})
    return result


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
        states.append('TRANSFORM_REQUIRED' if col['transform'] or any(votes[f] for f in TRANSFORM) else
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

"""Research-only, content-based selection between two frozen mapping policies."""

from collections import Counter

from app.ingest.mapping import ENTITY_FIELDS
from evaluate_mapping_single_optimization import repeated_bom_key
from mapping_candidate_selection import NON_DIRECT
from mapping_common_v2 import KEYS, STOCK
from mapping_fixed_h_models import NONE, joint_choice
from optimize_mapping_single_document import stock_relation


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


def per_column_evidence(observed, source_claims, confidence):
    rows = [item['row'] for item in observed]
    signals = [dict() for _ in rows]
    for i, role, vector in features(observed):
        by_model = source_claims[i]
        signals[i][role] = {'head': vector[0], 'stat': vector[1], 'typed': bool(vector[2]),
                            'relation': bool(vector[3] or vector[4]),
                            'families': tuple(sorted(m for m,vals in by_model.items() if role in vals)),
                            'rejecters': tuple(sorted(m for m,vals in by_model.items() if vals & NON_DIRECT)),
                            'probability': confidence[i].get(role, 0.)}
    return signals


def choose(observed, reference, challenger, claims, confidence, *, mode):
    """Combine evidence without using input paths, document IDs, family labels or gold."""
    evidence = per_column_evidence(observed, claims, confidence)
    offers, explanations = [], []
    occupied = set()
    for i, (item, previous, alternative) in enumerate(zip(observed, reference, challenger, strict=True)):
        old_guard = item['row']['guard']
        safe_reference = previous is not None and previous in old_guard and old_guard[previous] is None
        if mode == 'agreement':
            kept = previous if safe_reference and previous == alternative else None
            offers.append({kept: 1.} if kept else {})
            explanations.append({'decision': 'agreement' if kept else 'abstain', 'signals': evidence[i]})
            continue
        if mode == 'union':
            pool = {f: 1. for f in (previous, alternative) if f is not None and old_guard.get(f) is None and f in old_guard}
            offers.append(pool)
            explanations.append({'decision': 'union', 'signals': evidence[i]})
            continue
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
        if mode == 'calibrated':
            acceptable = acceptable and (voters >= 2 or has_independent or proposal['probability'] >= .65)
        if not claims[i]:
            acceptable = has_independent and (proposal['stat'] >= .72 or proposal['probability'] >= .80)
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
    # The optimizer uses IDs only to group one caller-supplied table. Never use an ID as evidence.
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

"""Audit both fixed policies and evaluate single-table and batch alternatives."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import product
from math import isfinite
from time import perf_counter

from app.ingest.mapping import norm_header

from evaluate_mapping_fixed_h import locally_complete, telemetry
from evaluate_mapping_fixed_h_bottlenecks import load_frozen_h
from evaluate_mapping_literature import score
from evaluate_mapping_literature_followup import OUTPUT as RELATIONAL
from evaluate_mapping_literature_fusion import apply_votes, billing, columns_for, costs
from mapping_classifier_corpus import DIRECT, TRANSFORM
from mapping_hybrid_local import allowed
from mapping_literature_evidence import direct_decisions, rank_by_score
from mapping_official_settlement import study_exposure
from mapping_research_data import sha
from mapping_solar_study_budget import OUT, PREVIEW, PRO, read_json, store_new
from mapping_target_consensus import aggregate, neighbors, recommend
from run_mapping_target_optimization import FROZEN, OUT_TARGET, SAFE_POLICY, WIDE_POLICY, archived_inputs
from train_mapping_target_optimization import OUTPUT


def observed(value):
    if isinstance(value,float) and not isfinite(value):
        return None
    return value if value is None or isinstance(value,(str,float,int)) else str(value)


def expected(row):
    return row['gold'] if row['state']==DIRECT else None


def state(truth, guess):
    if guess is None:
        return 'HOLD' if truth else 'NO_DIRECT'
    return 'CORRECT' if truth==guess else 'WRONG'


def provider_votes(rows,groups,entries):
    raw, concepts = [Counter() for _ in rows], [Counter() for _ in rows]
    for entry in entries.values():
        for doc,data in entry['offers'].items():
            for pos,field in data['choices'].items():
                i = groups[doc][int(pos)]
                if field:
                    raw[i][field] += 1
                elif concept := data['concepts'].get(pos):
                    concepts[i][concept] += 1
    return raw,concepts


def audit(rows, groups, safe, wide, claims, entries, scores, evidence):
    group_ids = {i:xs for xs in groups.values() for i in xs}
    raw, concepts = provider_votes(rows,groups,entries)
    counts, failures, movement = Counter(), Counter(), []
    for i,row in enumerate(rows):
        truth = expected(row)
        left,right = safe[i],wide[i]
        transition = state(truth,left)+'→'+state(truth,right)
        counts[transition] += 1
        predicted = {name: values[i] for name,values in claims.items()}
        scope = row['scope']
        occurrence = evidence[i]
        cause = None
        if truth!=left:
            counter = Counter(p for p in predicted.values() if p)
            if truth and not allowed(row,truth):
                cause = 'registration-restricted'
            elif not truth:
                cause = 'transformation-accepted' if row['state']==TRANSFORM else 'non-mapping-accepted'
            elif any(safe[j]==truth for j in group_ids[i] if j!=i):
                cause = 'occupied-target'
            elif left:
                cause = 'wrong-business-role'
            elif not raw[i][truth] and all(truth not in rank[:5] for rank in scores[i].values()):
                cause = 'no-model-or-top5-candidate'
            elif not counter[truth] and set(concepts[i]) & {'HOLD','NON_MAPPING','NEEDS_TRANSFORM'}:
                cause = 'semantic-abstention-or-rank'
            elif any(guess!=truth for guess in counter):
                cause = 'conflicting-model-decisions'
            else:
                cause = 'insufficient-corroboration'
            failures[cause] += 1
        movement.append({'id':row['id'],'scope':scope,'header':row['header'],'gold':truth,'source_state':row['state'],
                         'values':[observed(v) for v in row['sample']],'safe':left,'wide':right,'transition':transition,
                         'failure_of_safe':cause,'legal_gold':bool(truth and allowed(row,truth)),
                         'restriction':row['guard'].get(truth),'claims':predicted,'raw_claims':dict(raw[i]),
                         'abstention_concepts':dict(concepts[i]),'local_ranks':scores[i],
                         'peer_count':occurrence.count,'peer_votes':dict(occurrence.votes),
                         'peer_distinct_document_support':dict(occurrence.support)})
    return dict(counts),dict(failures),movement


def response_suite(rows, names):
    output, usage, cases = {}, [], {}
    ids = [r['id'] for r in rows]
    for method in names:
        reports = sorted(OUT_TARGET.glob(method+'-*/result.json'))
        if len(reports)!=1:
            raise ValueError(f'One completed run is required for {method}')
        report = reports[0]
        measures = read_json(report)
        predictions = read_json(report.with_name('predictions.json'))
        plan = read_json(report.with_name('plan.json'))
        if method!='teacher':
            if predictions['ids']!=ids:
                raise ValueError('Target-verifier columns differ from frozen H')
            output.update(predictions['policies'])
        cases[method] = {'responses':measures['response_count'],'attempted':len(plan['requests']),
                         'fails':measures['failures'],'seconds':measures['elapsed'],'stats':costs(measures['new_usage']),
                         'result':{k:v['additive'] for k,v in measures['results'].items()}}
        usage.extend(measures['new_usage'])
    return output,usage,cases


def select_seeds(rows,groups,near,local):
    """Greedily cover comparable columns with paid seed documents."""
    reverse = {i:doc for doc,ids in groups.items() for i in ids}
    coverage = defaultdict(set)
    for i,similar in enumerate(near):
        for j in similar:
            if not local[i]:
                coverage[reverse[j]].add(i)
    pending, chosen, seen = set(groups),[],set()
    fingerprint = {doc:sha(sorted(norm_header(rows[i]['header']) for i in ids)) for doc,ids in groups.items()}
    while pending:
        doc = max(pending,key=lambda name:(len(coverage[name]-seen),sum(not local[i] for i in groups[name]),
                                          fingerprint[name],name))
        seen.update(coverage[doc])
        pending.remove(doc)
        chosen.append(doc)
    return chosen


def route(rows,groups,near,safe,local,claim_sets,prefix_metrics):
    order = select_seeds(rows,groups,near,local)
    prior, _ = billing(('clean','clean-pro'))
    historic = telemetry()
    results = {}
    for fraction in (0,.1,.2,.3,.5,.75,1.):
        paid = set(order[:round(fraction*len(groups))])
        ids = {i for doc in paid for i in groups[doc]}
        local_mix = [safe[i] if i in ids else col for i,col in enumerate(local)]
        paid_claims = [[col if i in ids else None for i,col in enumerate(values)] for values in claim_sets]
        # Usage for the replay is one historic Pro and two revised all-table requests.
        costs_for_docs = [meter for key,meter in prior.items() if key[3] in paid]
        costs_for_docs.extend(meter for doc,meter in historic.items() if doc in paid)
        # Use all local predictions for the local version. A second, more conservative version
        # learns from paid seed predictions only and preserves the single-document local result.
        for use_local_peers in (False,True):
            votes = aggregate(near,[safe[i] if i in ids else None for i in range(len(rows))],
                              paid_claims+([local] if use_local_peers else []))
            choices = recommend(rows,local_mix,votes,minimum=4,agreement=.75,source_minimum=2)
            details = score(rows,choices,prefix_metrics)
            free_ids = [i for doc,positions in groups.items() if doc not in paid for i in positions]
            results[f'{use_local_peers}/{fraction}'] = details|costs(costs_for_docs)|{
                'paid_documents':len(paid),'doc_fraction':fraction,
                'no_call_exact_documents':locally_complete(rows,groups,choices,paid),
                'no_call_correct_columns':sum(expected(rows[i]) is not None and choices[i]==expected(rows[i])
                                              for i in free_ids),
                'pure_free_correct_columns':sum(expected(rows[i]) is not None and local[i]==expected(rows[i])
                                                for i in free_ids)}
    return results


def gated_routes(rows, groups, near, safe, g_local, cautious_local, authoritative_claims):
    """Compare paid seed counts and use only available signals outside paid documents."""
    order = select_seeds(rows,groups,near,g_local)
    pro,preview = authoritative_claims
    offered = {'three-reviewed':(safe,[pro,preview],{PRO,PREVIEW},True,cautious_local),
               'three-no-local':(safe,[pro,preview],{PRO,PREVIEW},True,[None]*len(rows)),
               'two-reviewed':(apply_votes(rows,[None]*len(rows),[pro,preview,g_local],support=2,
                                           edit=2,protect=True),[pro,preview],{PRO,PREVIEW},False,cautious_local),
               'preview-reviewed':(apply_votes(rows,[None]*len(rows),[preview,g_local],support=2,
                                               edit=2,protect=True),[preview],{PREVIEW},False,cautious_local)}
    prior, _ = billing(('clean','clean-pro'))
    historic = telemetry()
    comparable = {}
    selected_variants = {}
    counts = sorted({0,12,24,36,48} | set(range(60,len(groups)+1)))
    for name,(seed,claims,models,use_historic,free) in offered.items():
        for count in counts:
            active = set(order[:count])
            ids = {i for doc in active for i in groups[doc]}
            def mask(values):
                return [column if i in ids else None for i,column in enumerate(values)]
            observed = aggregate(near,mask(seed),[mask(values) for values in claims])
            local = [seed[i] if i in ids else value for i,value in enumerate(free)]
            decisions = recommend(rows,local,observed,minimum=4,source_minimum=2,agreement=.75,edit=True)
            usage = [v for key,v in prior.items() if key[1] in models and key[3] in active]
            if use_historic:
                usage.extend(historic[doc] for doc in active)
            result = score(rows,decisions,safe)|costs(usage)|{
                'documents':count,'paid_ratio':count/len(groups),
                'fully_correct_no_api_documents':locally_complete(rows,groups,decisions,active),
                'correct_no_api_columns':sum(i not in ids and expected(r) is not None and decisions[i]==expected(r)
                                             for i,r in enumerate(rows))}
            key = f'{name}/{count}'
            comparable[key] = result
            if satisfies_target(result):
                selected_variants[key] = {'documents':sorted(active),'choices':decisions}
    return comparable,selected_variants


def satisfies_target(metrics):
    return (metrics['correct']>=730 and metrics['hold']<=38 and
            metrics['precision'] is not None and metrics['precision']>=.98 and metrics['recall']>=.95)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--name',default='comparison')
    args = parser.parse_args()
    start = perf_counter()
    panel, rows, _ = load_frozen_h()
    groups, policies, old_claims, archived = archived_inputs(rows)
    safe,wide = policies[SAFE_POLICY],policies[WIDE_POLICY]
    local = read_json(OUTPUT/'predictions.json')
    if local['ids']!=[r['id'] for r in rows]:
        raise ValueError('Local study rows differ')
    prior_local = read_json(RELATIONAL/'predictions.json')['policies']
    base = prior_local['pairs']
    selected = read_json(OUTPUT/'g-selection.json')['selection']
    chosen = selected['mode']+'/'+str(selected['threshold'])
    g_free = local['policies'][chosen]
    high_free = prior_local['pairs/teacher/0.9/0.97']
    scope_ids = dict.fromkeys(groups,'synthetic-H-authorized')
    near = neighbors(rows,groups,scope_ids,.35)
    old_evidence = aggregate(near,safe,list(old_claims.values()))
    local_ranks = {name:rank_by_score(maps) for name,maps in local['semantic'].items()}
    target, usage, batches = response_suite(rows,('verify','pro-bom','teacher'))
    fresh = {name:columns_for(rows,groups,data) for name,data in target.items()}
    movement, failures, details = audit(
        rows,groups,safe,wide,old_claims|fresh,archived|target,
        [{name:ranks[i] for name,ranks in local_ranks.items()} for i in range(len(rows))],old_evidence)
    if sum(movement.values())!=960 or sum(failures.values())!=84:
        raise ValueError('Frozen H disagreements do not partition the expected columns')

    variants = {'prior-safe':safe,'prior-wide':wide,'prior-free-preserve':base,'prior-free-edit':high_free,
                'new-free-G-selected':g_free}
    for key,choices in local['policies'].items():
        variants['free/'+key] = choices
    for mode,maps in local['semantic'].items():
        for floor in (.75,.85,.92,.97):
            variants[f'free-refine/{mode}/{floor}'] = direct_decisions(rows,maps,floor,high_free)
    for support,edit in product((1,2,3),(False,True)):
        variants[f'single-verifiers/{support}/{edit}'] = apply_votes(
            rows,safe,list(fresh.values()),support=support,edit=2,protect=not edit)
    # The three ranges independently ablate cluster size, agreement, and editing.
    for base_name, locked, claims in (
        ('batch-archived',safe,list(old_claims.values())),
        ('batch-new-verification',safe,[*old_claims.values(),*fresh.values()]),
        ('batch-free',high_free,[base,g_free,high_free,local['policies']['aligned-evidence/0.85']]),
    ):
        evidence = aggregate(near,locked,claims)
        for minimum, agreement, edit in product((3,4,5),(.65,.75,.85), (False,True)):
            variants[f'{base_name}/{minimum}/{agreement}/{edit}'] = recommend(
                rows,locked,evidence,minimum=minimum,agreement=agreement,edit=edit)
    # The two-policy oracle may discard wrong recommendations using truth. It is diagnostic only.
    oracle = [expected(r) if expected(r) in (a,b) else None for r,a,b in zip(rows,safe,wide,strict=True)]
    metrics = {}
    for name,decisions in variants.items():
        metrics[name] = score(rows,decisions,safe)
        if name.startswith(('free/','free-refine/')) or name=='new-free-G-selected':
            key = name.split('/')[1] if name!='new-free-G-selected' else selected['mode']
            metrics[name]['candidate_top'] = {
                str(k):sum(r['state']==DIRECT and r['gold'] in ranks[:k] for r,ranks in zip(rows,local_ranks[key]))
                for k in (1,3,5)}
    target_names = [name for name,metrics_ in metrics.items() if satisfies_target(metrics_)]
    routes = route(rows,groups,near,safe,g_free,list(old_claims.values())[:2],safe)
    gated,passed = gated_routes(rows,groups,near,safe,g_free,local['policies']['teacher-contrast/0.85'],
                               list(old_claims.values())[:2])
    updated_gated,updated_passed = gated_routes(rows,groups,near,safe,g_free,
        variants['free-refine/teacher-contrast/0.85'],list(old_claims.values())[:2])
    gated.update({'refined-free/'+name:result for name,result in updated_gated.items()})
    passed.update({'refined-free/'+name:result for name,result in updated_passed.items()})
    best_cost = min(passed,key=lambda name:(float(gated[name]['published_token_estimate_usd']),
                                          -gated[name]['correct'])) if passed else None
    ledger = OUT/'study-billing.jsonl'
    current, reference = sha256(),read_json(FROZEN.parent/'metrics.json')['ledger_sha256']
    with ledger.open('rb') as fp:
        for raw in fp:
            current.update(raw)
            if current.hexdigest()==reference:
                break
    if current.hexdigest()!=reference:
        raise ValueError('Prior ledger bytes did not survive intact')
    directory = OUT_TARGET/args.name
    directory.mkdir()
    store_new(directory/'column-audit.json',details)
    store_new(directory/'decisions.json',{'ids':local['ids'],'policies':variants,'successful_paid_routes':passed})
    exposure = study_exposure(ledger.read_bytes())
    result = {'h':panel['sha256'],'transitions':movement,'prior_safe_failures':failures,
              'oracle':score(rows,oracle,safe),'measured':metrics,'meets_target':target_names,'routes':routes,
              'gated_routes':gated,'best_cost_at_target':best_cost,
              'actual':costs(usage),'batches':batches,'selection':chosen,'ledger_sha':sha256(ledger.read_bytes()).hexdigest(),
              'exposure':{k:str(v) for k,v in exposure.items()},'comparison_seconds':perf_counter()-start}
    store_new(directory/'metrics.json',result)
    ranking = sorted(metrics.items(),key=lambda item:(item[1]['correct']-4*item[1]['wrong'],item[1]['correct']),reverse=True)[:12]
    print('target',target_names,'rates',[(n,m['correct'],m['wrong'],m['hold']) for n,m in ranking],flush=True)
    if best_cost:
        print('lowest cost target',best_cost,[(k,gated[best_cost][k]) for k in
              ('correct','wrong','hold','requests','published_token_estimate_usd')],flush=True)
    print('new token-based usage',result['actual'],flush=True)


if __name__=='__main__':
    main()

"""Evaluate scoped arrivals, prior confirmation and budgeted representative routes."""

import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from time import perf_counter

from evaluate_mapping_fixed_h import locally_complete, telemetry
from evaluate_mapping_fixed_h_bottlenecks import load_frozen_h
from evaluate_mapping_literature import score
from evaluate_mapping_literature_fusion import CLEAN_PREVIEW, CLEAN_PRO, apply_votes, billing, columns_for, costs
from freeze_mapping_routing import RESULT, TARGET, verify
from mapping_hybrid_local import allowed
from mapping_literature_workflow import replay_history
from mapping_routing_evidence import Context, apply_peer_decision, count_votes, evidence_graph, model_signals, representative_order
from mapping_research_features import CATALOG
from mapping_research_data import sha
from mapping_solar_study_budget import PREVIEW, PRO, OUT, read_json, store_new
from mapping_official_settlement import study_exposure
from run_mapping_target_optimization import archived_inputs
from evaluate_mapping_target_optimization import expected, satisfies_target, select_seeds
from mapping_target_consensus import aggregate, recommend
from train_mapping_routing_local import OUT_LOCAL


def measure_subset(rows, values, base, ids):
    return score([rows[i] for i in ids],[values[i] for i in ids],[base[i] for i in ids]) if ids else None


def single_verification(rows, groups, base, claims, *, support=2, protect=False):
    result = list(base)
    for positions in groups.values():
        source = [rows[i] for i in positions]
        local = [base[i] for i in positions]
        selected = [[view[i] for i in positions] for view in claims]
        repaired = apply_votes(source,local,selected,support=support,edit=2,protect=protect)
        for i,decision in zip(positions,repaired,strict=True):
            result[i] = decision
    return result


def scoped_arrivals(rows,groups,sha_by_doc,local,seed,claims):
    metrics = {}
    # Each proposed upload is processed separately. Date/time ordering and labels
    # cannot create an edge outside the files actually submitted together.
    for kind in ('shuffled','title-grouped'):
        order = sorted(groups,key=lambda d:(str(rows[groups[d][0]]['title']) if kind=='title-grouped' else '',
                                          sha_by_doc[d]))
        for batch_size in (1,2,4,8,16,120):
            vectors = list(seed)
            edges = 0
            isolated = []
            for start in range(0,len(order),batch_size):
                docs = {d:groups[d] for d in order[start:start+batch_size]}
                positions = {i for ids in docs.values() for i in ids}
                scope = dict.fromkeys(docs,Context('authorized-h','current-v1',f'upload-{start}'))
                graph = evidence_graph(rows,docs,scope,{d:sha_by_doc[d] for d in docs})
                if any(any(j not in positions for j in peers) for i,peers in enumerate(graph) if i in positions):
                    raise ValueError('Evidence outside actual upload')
                inputs = model_signals(rows,docs,claims,active=docs,base=seed)
                votes = count_votes(graph,inputs)
                related = apply_peer_decision(rows,seed,votes,minimum=2)
                edges += sum(len(graph[i]) for i in positions)
                for i in positions:
                    vectors[i] = related[i]
                for d,ids in docs.items():
                    if not any(graph[i] for i in ids):
                        isolated.extend(ids)
            metrics[f'{kind}/{batch_size}'] = score(rows,vectors,seed)|{
                'edges':edges,'isolated_columns':len(isolated),'isolated':measure_subset(rows,vectors,local,isolated)}
    return metrics


def history_cases(rows,groups,local):
    choices, timeline = replay_history(rows,groups,local,'scope-isolated-confirmation-simulation')
    temporal = {record['document']:i for i,record in enumerate(timeline)}
    for record in timeline:
        earlier = record['source_document']
        if earlier is not None and temporal[earlier]>=temporal[record['document']]:
            raise ValueError('History uses present or future confirmation')
    sets = {}
    for kind in ('new','repeat','changed'):
        cases = [record for record in timeline if record['cohort']==kind]
        ids = [i for doc in cases for i in doc['indexes']]
        sets[kind] = {'documents':len(cases),'reused':sum(doc['reused'] for doc in cases),
                      'local':measure_subset(rows,local,local,ids),'history':measure_subset(rows,choices,local,ids)}
    return score(rows,choices,local),sets,timeline


def counterfactual(rows,groups,hashes,graph,typed,base,signals):
    # No synthetic workbook is generated. Flip eligible donor signals
    # deterministically to exercise propagation in the existing input.
    natural = [(i,j) for i,peers in enumerate(graph) for j in peers if i<j and
               expected(rows[i])!=expected(rows[j])]
    stress = {}
    for variant,near in (('headers',graph),('profile',typed)):
        for single in (False,True):
            votes = count_votes(near,signals,by_document=single)
            normal = apply_peer_decision(rows,base,votes,minimum=2)
            count = 0
            affected = []
            # Use real H document signals, looping one attacker at a time to
            # measure its independent maximum effect.
            for donor,indices in groups.items():
                changed = list(signals)
                faulted = 0
                for i in indices:
                    current = signals[i].most_common(1)
                    if not current:
                        continue
                    alternatives = sorted(f for f in CATALOG[rows[i]['scope']]
                                          if allowed(rows[i],f) and f!=current[0][0])
                    if alternatives:
                        changed[i] = Counter({alternatives[0]:20})
                        faulted += 1
                if not faulted:
                    continue
                injected = apply_peer_decision(rows,base,count_votes(near,changed,by_document=single),minimum=2)
                false = sum(i not in indices and a!=b and b is not None and b!=expected(rows[i])
                            for i,(a,b) in enumerate(zip(normal,injected,strict=True)))
                count += false
                affected.append({'donor':donor,'faulted_columns':faulted,'downstream_wrong':false})
            stress[f'{variant}/one-document-vote-{single}'] = {
                'runs':len(affected),'total_new_downstream_wrong':count,
                'max_new_downstream_wrong':max((r['downstream_wrong'] for r in affected),default=0),
                'trials':affected}
    # Deliberate tenant/schema/upload collisions on actual file identities.
    revisions = {doc:Context('tenant-'+str(i%2),'schema-'+str((i//2)%2),'batch-'+str((i//4)%2))
                 for i,doc in enumerate(groups)}
    isolated = evidence_graph(rows,groups,revisions,hashes)
    owners = {i:doc for doc,ids in groups.items() for i in ids}
    denied = [(i,j) for i,peers in enumerate(graph) for j in peers if revisions[owners[i]]!=revisions[owners[j]]]
    leaks = [(i,j) for i,peers in enumerate(isolated) for j in peers if revisions[owners[i]]!=revisions[owners[j]]]
    if leaks:
        raise ValueError('Cross-scope evidence edge')
    coordinated = {}
    for label,near in (('headers',graph),('profile',typed)):
        cases = 0
        one_false = 0
        twice_false = 0
        strict_false = 0
        for i,peers in enumerate(near):
            if base[i] is not None or len(peers)<2:
                continue
            # Restrict the counterfactual upload to the two matching donors.
            # Select a wrong alternative from an observable contract and current votes.
            known = set(signals[peers[0]]) | set(signals[peers[1]])
            legal = sorted(f for f in CATALOG[rows[i]['scope']] if allowed(rows[i],f) and f not in known)
            if not legal:
                continue
            field = legal[0]
            cases += 1
            for threshold,documents in ((2,1),(2,2),(3,2)):
                vote = count_votes([list(range(documents))],[Counter({field:20})]*documents)
                decision = apply_peer_decision([rows[i]],[None],vote,minimum=threshold)[0]
                falsified = decision is not None and decision!=expected(rows[i])
                if documents==1:
                    one_false += falsified
                elif threshold==2:
                    twice_false += falsified
                else:
                    strict_false += falsified
        coordinated[label] = {'cases':cases,'one_donor_false':one_false,'two_donors_false':twice_false,
                              'two_donors_with_three_required_false':strict_false}
    return {'natural_mixed_role_edges':natural,'scoped_denials':len(denied),
            'cross_scope_leaks':len(leaks),'injection':stress,'sparse_conflicting_donors':coordinated}


def route_stats(rows,groups,choice,local,reference,active,meters,elapsed):
    no_api = [i for d,ids in groups.items() if d not in active for i in ids]
    return score(rows,choice,reference)|costs(meters)|{
        'paid_documents':len(active),'api_doc_ratio':len(active)/len(groups),
        'no_call_complete_docs':locally_complete(rows,groups,choice,active),
        'correct_in_no_call_docs':sum(expected(rows[i]) is not None and choice[i]==expected(rows[i]) for i in no_api),
        'pure_local_correct_in_no_call_docs':sum(expected(rows[i]) is not None and local[i]==expected(rows[i])
                                                for i in no_api),
        'replay_seconds':elapsed}


def planned_routes(rows,groups,graph,typed,local,reference,seed,raw,entries):
    ordered = representative_order(rows,groups,graph,local,2)
    order_typed = representative_order(rows,groups,typed,local,2)
    meter, _ = billing(('clean','clean-pro'))
    historic = telemetry()
    preview = raw[CLEAN_PREVIEW]
    pro = raw[CLEAN_PRO]
    single = apply_votes(rows,[None]*len(rows),[preview,local],support=2,edit=2,protect=True)
    double = apply_votes(rows,[None]*len(rows),[pro,preview,local],support=2,edit=2,protect=True)
    variants = {
        'one-preview':(single,[entries[CLEAN_PREVIEW]['offers']],{PREVIEW},False),
        'two-models':(double,[entries[k]['offers'] for k in (CLEAN_PRO,CLEAN_PREVIEW)],{PRO,PREVIEW},False),
        'three-calls':(seed,[entries[k]['offers'] for k in (CLEAN_PRO,CLEAN_PREVIEW)],{PRO,PREVIEW},True),
    }
    result = {}
    successful = {}
    for key,(initial,offers,models,old) in variants.items():
        for mode,near,order in (('weighted-headers',graph,ordered),('scoped-single-vote',graph,ordered),
                                ('scoped-value-vote',typed,order_typed)):
            for count in (0,12,24,36,48,60,66,72,76,79,84,90,100,120):
                start = perf_counter()
                active = set(order[:count])
                ids = {i for doc in active for i in groups[doc]}
                mixed = [initial[i] if i in ids else local[i] for i in range(len(rows))]
                eligible = [i not in ids for i in range(len(rows))]
                signals = model_signals(rows,groups,offers,active=active,base=initial,
                                        veto=mode!='weighted-headers')
                votes = count_votes(near,signals,by_document=mode!='weighted-headers')
                choices = apply_peer_decision(rows,mixed,votes,minimum=2,reject=mode!='weighted-headers',
                                              editable=eligible)
                current = [entry for item,entry in meter.items() if item[1] in models and item[3] in active]
                if old:
                    current.extend(historic[d] for d in active)
                name = f'{key}/{mode}/{count}'
                result[name] = route_stats(rows,groups,choices,local,reference,active,current,perf_counter()-start)
                if satisfies_target(result[name]):
                    successful[name] = {'sources':sorted(active),'choices':choices}
    return result,successful


def staged_routes(rows,groups,graph,local,older_free,base,reference,raw):
    """Preview first. Only escalate a representative based on its local and Preview results."""
    preview,pro = raw[CLEAN_PREVIEW],raw[CLEAN_PRO]
    agreed = apply_votes(rows,[None]*len(rows),[preview,local],support=2,edit=2,protect=True)
    route_orders = {'old-cover':select_seeds(rows,groups,graph,older_free),
                    'repeated-cover':representative_order(rows,groups,graph,local,2)}
    meter, _ = billing(('clean','clean-pro'))
    historic = telemetry()
    metrics, passed = {},{}
    for policy,order in route_orders.items():
        for count in (36,48,54,60,62,64,66,68,70,71,72,73,74,75,76,78,79,84,90,120):
            active = set(order[:count])
            indexes = {i for doc in active for i in groups[doc]}
            def risk(doc):
                ids = groups[doc]
                return (sum(not agreed[i] and (preview[i] or local[i]) is not None for i in ids),
                        sum(local[i]!=preview[i] for i in ids),doc)
            uncertainty = sorted(active,key=risk,reverse=True)
            for fraction in (.35,.45,.50,.60,.70,.80,.90,1.):
                start = perf_counter()
                upgraded = set(uncertainty[:round(count*fraction)])
                high = {i for doc in upgraded for i in groups[doc]}
                first = [base[i] if i in high else agreed[i] if i in indexes else None for i in range(len(rows))]
                present = [[value if i in eligible else None for i,value in enumerate(claim)]
                           for claim,eligible in ((preview,indexes),(pro,high))]
                observed = aggregate(graph,first,present)
                direct = [first[i] if i in indexes else local[i] for i in range(len(rows))]
                answers = recommend(rows,direct,observed,minimum=4,agreement=.75,source_minimum=2,edit=True)
                usage = [v for key,v in meter.items() if (key[1]==PREVIEW and key[3] in active)
                         or (key[1]==PRO and key[3] in upgraded)]
                usage.extend(historic[doc] for doc in upgraded)
                key = f'staged/{policy}/{count}/{len(upgraded)}'
                metrics[key] = route_stats(rows,groups,answers,local,reference,active,usage,perf_counter()-start)|{
                    'escalated_documents':len(upgraded)}
                if satisfies_target(metrics[key]):
                    passed[key] = {'sources':sorted(active),'escalated':sorted(upgraded),'choices':answers}
    return metrics,passed


def three_donor_ablation(rows,groups,graph,typed,local,seed,reference,raw,entries,passed,selected):
    agreed = apply_votes(rows,[None]*len(rows),[raw[CLEAN_PREVIEW],local],support=2,edit=2,protect=True)
    results = {}
    for name in selected:
        route = passed[name]
        active, high = route['sources'],route['escalated']
        positions = {i for doc in active for i in groups[doc]}
        upgraded = {i for doc in high for i in groups[doc]}
        first = [seed[i] if i in upgraded else agreed[i] if i in positions else local[i] for i in range(len(rows))]
        one = model_signals(rows,groups,[entries[CLEAN_PREVIEW]['offers']],active=active,base=first)
        two = model_signals(rows,groups,[entries[CLEAN_PRO]['offers']],active=high)
        combined = [a+b for a,b in zip(one,two,strict=True)]
        for mode,near in (('headers',graph),('value',typed)):
            votes = count_votes(near,combined)
            choices = apply_peer_decision(rows,first,votes,minimum=3,reject=True,
                                          editable=[i not in positions for i in range(len(rows))])
            results[name+'/'+mode] = score(rows,choices,reference)
    return results


def pareto(results):
    values = {}
    for name,m in results.items():
        values[name] = Decimal(m['published_token_estimate_usd']),m['correct'],m['wrong']
    return [name for name,(cost,correct,wrong) in values.items()
            if not any(a<=cost and b>=correct and c<=wrong and (a,b,c)!=(cost,correct,wrong)
                       for a,b,c in values.values())]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--name',default='comparison')
    args = parser.parse_args()
    frozen = verify()
    panel,rows,_ = load_frozen_h()
    groups,previous,raw,entries = archived_inputs(rows)
    targets = read_json(TARGET/'decisions.json')
    local = targets['policies']['free-refine/teacher-contrast/0.85']
    seed = previous['corrected-plus-local/2']
    reference = targets['successful_paid_routes']['refined-free/three-reviewed/79']['choices']
    scope = dict.fromkeys(groups,Context('authorized-h','current-bom-inventory-v1','research-upload-h'))
    hashes = {doc['family']:doc['source_sha256'] for doc in panel['data']}
    graph = evidence_graph(rows,groups,scope,hashes)
    typed = evidence_graph(rows,groups,scope,hashes,value_check=True)
    prior_local = read_json(OUT_LOCAL/'predictions.json')['variants']
    if read_json(OUT_LOCAL/'predictions.json')['ids']!=targets['ids']:
        raise ValueError('Cold local outputs differ from fixed H')
    new_local = max(((name,vals) for name,vals in prior_local.items() if name!='g-cold'),
                    key=lambda pair:(score(rows,pair[1],local)['correct']-3*score(rows,pair[1],local)['wrong']))
    h_gate = score(rows,new_local[1],local)
    chosen = local if h_gate['wrong']>score(rows,local,local)['wrong'] else new_local[1]

    live = next(RESULT.glob('representative-*/result.json'))
    live_metrics = read_json(live)
    live_answers = read_json(live.with_name('predictions.json'))['policies']
    provider = {k:columns_for(rows,groups,v) for k,v in live_answers.items()}
    subset = set().union(*(v['offers'] for v in live_answers.values()))
    live_plan = read_json(live.with_name('plan.json'))
    live_hits = {}
    for model,answers in live_answers.items():
        trial = single_verification(rows,groups,local,[provider[model]],support=1,protect=True)
        source_metrics = [m for m in live_metrics['usage'] if m['model']==model.split(':')[0]]
        for policy,graph_seen in (('headers',graph),('profile',typed)):
            claim = model_signals(rows,groups,[answers['offers']],active=subset,base=trial)
            recommendation = apply_peer_decision(rows,trial,count_votes(graph_seen,claim),
                                                 minimum=2,reject=True,editable=[True]*len(rows))
            live_hits[model+'/'+policy] = route_stats(rows,groups,recommendation,local,reference,subset,source_metrics,0.)

    all_inputs = [entries[n]['offers'] for n in raw]
    observables = [{k:v for k,v in row.items() if k not in ('gold','state','meaning','annotation','group','base','scores')}
                   for row in rows]
    proof_graph = evidence_graph(observables,groups,scope,hashes)
    proof_signals = model_signals(observables,groups,all_inputs,active=groups,base=seed)
    if (proof_graph!=graph or proof_signals!=model_signals(rows,groups,all_inputs,active=groups,base=seed)
            or representative_order(observables,groups,proof_graph,chosen,2)!=representative_order(rows,groups,graph,chosen,2)
            or apply_peer_decision(observables,seed,count_votes(proof_graph,proof_signals))!=
               apply_peer_decision(rows,seed,count_votes(graph,proof_signals))):
        raise ValueError('Peer output changed after removing evaluation labels')
    shared_local = apply_peer_decision(rows,chosen,count_votes(graph,
        [Counter(pattern[i] for pattern in (chosen,local,prior_local['g-cold']) if pattern[i])
         for i in range(len(rows))]),minimum=2)
    check_scope = [i for i,peers in enumerate(graph) if not peers]
    confirm,history,chronology = history_cases(rows,groups,chosen)
    if single_verification(rows,groups,previous['prior-pro-dual-evidence'],
            [raw[CLEAN_PRO],raw[CLEAN_PREVIEW],previous['g-selected-free']],protect=True)!=seed:
        raise ValueError('The 695 single-document policy did not reproduce in isolation')
    independent = {}
    for stage in ('verify','pro-bom'):
        prior_path = next((TARGET.parent).glob(stage+'-*/predictions.json'))
        independent.update(read_json(prior_path)['policies'])
    independent_vectors = [columns_for(rows,groups,entry) for entry in independent.values()]
    isolated_solar = single_verification(rows,groups,seed,independent_vectors)
    actual_start = perf_counter()
    routed,passed = planned_routes(rows,groups,graph,typed,chosen,reference,seed,raw,entries)
    staged,staged_passed = staged_routes(rows,groups,graph,chosen,targets['policies']['new-free-G-selected'],
                                         seed,reference,raw)
    guard_ablation = three_donor_ablation(rows,groups,graph,typed,chosen,seed,reference,raw,entries,staged_passed,
                                         ('staged/repeated-cover/71/32','staged/old-cover/79/47'))
    routed.update(staged)
    passed.update(staged_passed)
    scenario = scoped_arrivals(rows,groups,hashes,chosen,seed,all_inputs)
    stress = counterfactual(rows,groups,hashes,graph,typed,seed,model_signals(
        rows,groups,all_inputs,active=groups,base=seed))
    target_metrics = read_json(TARGET/'metrics.json')
    previous_routing = {n:target_metrics['gated_routes'][f'refined-free/three-reviewed/{n}'] for n in (76,79,120)}
    for tag,value in previous_routing.items():
        routed[f'prior/{tag}'] = value
    for tag,value in live_hits.items():
        routed[f'live/{tag}'] = value
    combined = {'free-single':score(rows,chosen,reference),'free-batch':score(rows,shared_local,reference),
                'single-solar-replay':score(rows,isolated_solar,reference),'confirmed-simulation':confirm,
                'none_in_full_pool':measure_subset(rows,chosen,reference,check_scope)}
    directory = RESULT/args.name
    directory.mkdir()
    costs_now = costs(live_metrics['usage'])
    result = {'freeze_sha':frozen['sha'],'h':panel['sha256'],'policies':combined,
              'new_local_selection':{"policy":new_local[0],"adopted_for_H_comparison":chosen is not local},
              'peer_choice_invariant_after_label_redaction':True,
              'arrivals':scenario,'history_subsets':history,'isolation_and_faults':stress,
              'peer_edges':{'headers':sum(map(len,graph)),'profile':sum(map(len,typed))},
              'measured_live':dict(costs_now, elapsed=live_metrics['elapsed'], failures=live_metrics['failed'],
                                   targets=sum(len(job['source_columns']) for job in live_plan['requests'])//2,
                                   docs=len(subset)),
              'ledger_exposure':{k:str(v) for k,v in study_exposure((OUT/'study-billing.jsonl').read_bytes()).items()},
              'routes':routed,'target_routes':sorted(n for n,m in routed.items() if satisfies_target(m)),
              'pareto':pareto(routed),'three_donor_ablation':guard_ablation,
              'analysis_elapsed':perf_counter()-actual_start}
    store_new(directory/'metrics.json',result)
    store_new(directory/'scoped-history-trace.json',chronology)
    store_new(directory/'route-predictions.json',{'ids':targets['ids'],'policies':passed})
    print('H targets:',result['target_routes'],'free',combined['free-single']['correct'],
          'edges',result['peer_edges'],'live',costs_now,flush=True)


if __name__=='__main__':
    main()

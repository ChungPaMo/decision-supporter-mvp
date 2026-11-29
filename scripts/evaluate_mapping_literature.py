"""Evaluate separate literature mechanisms and the free-first cascade on locked H."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
import torch

from evaluate_mapping_fixed_h import H_SHA, cost, locally_complete, metric, rewrite, telemetry
from evaluate_mapping_fixed_h_bottlenecks import ART as BOTTLE, load_frozen_h
from evaluate_mapping_fixed_h_oof import CAPS, check_counts, fit_document_risk, frontier, route_features, wrong
from evaluate_mapping_fixed_h_verified_recovery import candidate_gates
from evaluate_mapping_low_cost_hybrid import split
from evaluate_mapping_solar_study import final_rows, sha_file
from mapping_classifier_corpus import DIRECT, NON, TRANSFORM
from mapping_fixed_h_oof import ART as PRIOR
from mapping_fixed_h_oof import archived_base, development_rows, original_scores
from mapping_hybrid_local import allowed
from mapping_literature_evidence import (direct_decisions, evidence, evidence_maps, infer_evidence,
                                        neural_maps, profile_prototypes, rank_by_score, statuses, train_evidence)
from mapping_literature_model import TableMatcher, infer, table_data
from mapping_literature_workflow import replay_history, simulate_anchor
from mapping_solar_study_budget import OUT, read_json, store_new
from train_mapping_literature import ART, EXPERIMENTS, observable


THRESHOLDS = (.4,.55,.70,.82,.93,.97)
BASELINE_NAME = 'hard-hgb/correct/hungarian'


def artifact_models(metadata):
    for name,(mode,_) in EXPERIMENTS.items():
        file = ART/(name+'.pt')
        if sha_file(file)!=metadata['models'][name]['sha256']:
            raise ValueError('Literature checkpoint changed')
        model = TableMatcher(mode)
        model.load_state_dict(torch.load(file,weights_only=True,map_location='cpu'))
        yield name,model.eval()


def eval_inputs(rows, models, prototype, typers=None):
    data = table_data(rows)
    scopes = {}
    clocks = {}
    relationship = None
    for name,model in models.items():
        start = perf_counter()
        raw,matrix = infer(model,data)
        scopes[name] = neural_maps(rows,raw)
        if name=='joint':
            relationship,prob = matrix,raw
        clocks[name] = perf_counter()-start
    start = perf_counter()
    features = evidence(rows,prototype,prob)
    if typers is None:
        typers = train_evidence(rows,features)
    learn,review = evidence_maps(rows,features,infer_evidence(features,typers))
    clocks['evidence-four-batched'] = perf_counter()-start
    return scopes|learn,relationship,typers,clocks,review


def score(rows,predictions,base,ranks=None):
    outcome = metric(rows,predictions,base)
    outcome['wrong'] = wrong(outcome)
    precision,recall = outcome['precision'] or 0.,outcome['recall'] or 0.
    outcome['f1'] = 2*precision*recall/(precision+recall) if precision+recall else 0.
    if ranks is not None:
        ordered = rank_by_score(ranks)
        outcome['candidate_top'] = {str(n):sum(r['state']==DIRECT and r['gold'] in fields[:n]
                                              for r,fields in zip(rows,ordered,strict=True)) for n in (1,3,5)}
    return outcome


def select(rows, maps, previous):
    trials, policies = [], {}
    base = score(rows,previous,previous)
    for name,values in maps.items():
        for operation in ('direct','locked-add'):
            track = []
            for floor in THRESHOLDS:
                guesses = direct_decisions(rows,values,floor,previous if operation=='locked-add' else None)
                m = score(rows,guesses,previous)
                track.append({'name':name,'operation':operation,'threshold':floor,'correct':m['correct'],
                              'wrong':m['wrong'],'lost':m['lost'],'precision':m['precision']})
            trials.extend(track)
            relevant = [x for x in track if x['wrong']<=base['wrong'] and x['lost']<=2 and x['correct']>0]
            best = max(relevant or track,key=lambda x:(x['correct']-3*x['wrong']-x['lost'],x['correct'],x['threshold']))
            policies[name+'/'+operation] = best | {'g_safety_pass':bool(relevant)}
    winners = [p for p in policies.values() if p['operation']=='locked-add' and p['g_safety_pass']]
    if not winners:
        raise ValueError('No G-approved preservation policy')
    final = max(winners,key=lambda x:(x['correct']-3*x['wrong'],x['correct'],x['threshold']))
    return policies,trials,final


def prior_g(rows,raw,reference):
    meta = joblib.load(PRIOR/'oof-meta-weights.joblib')
    model = joblib.load(BOTTLE/'verifier.joblib')
    calibrated = joblib.load(BOTTLE/'calibrators.joblib')['calibrators']
    spec = read_json(BOTTLE/'g-policy.json')['selected']['hard-hgb/correct']
    return candidate_gates(rows,raw,reference,meta,model,calibrated,spec)[1]


def evaluate_history(rows,local):
    grouped = split(rows)
    enhanced,history = replay_history(rows,grouped,local,'synthetic-h-organization')
    counts = {}
    for kind in ('new','repeat','changed'):
        records = [r for r in history if r['cohort']==kind]
        ids = [i for r in records for i in r['indexes']]
        if ids:
            base = [local[i] for i in ids]
            rows_ = [rows[i] for i in ids]
            counts[kind] = {'documents':len(records),'columns':len(ids),'reused':sum(r['reused'] for r in records),
                            'without_history':score(rows_,base,base),
                            'with_history':score(rows_,[enhanced[i] for i in ids],base)}
        else:
            counts[kind] = {'documents':0,'columns':0}
    return enhanced,history,counts


def evaluate_anchors(rows,base,maps,relations,threshold,meter_cap_docs):
    results, detail = {}, {}
    for method in ('least-confidence','smallest-margin','highest-influence','business-anchor','all-unresolved'):
        prediction,stat = simulate_anchor(rows,base,maps,relations,threshold,method,
                                         query_count=32 if method=='all-unresolved' else 1)
        queried = set(stat['questions'])
        recovered = sum(i not in queried and r['state']==DIRECT and base[i]!=r['gold'] and prediction[i]==r['gold']
                        for i,r in enumerate(rows))
        spent = set(stat['potential_paid_document_bypass']) & set(meter_cap_docs)
        verified = set(stat['verified_potential_bypass']) & set(meter_cap_docs)
        results[method] = score(rows,prediction,base) | {
            'questions':stat['asked'],'unqueried_additional_correct':recovered,
            'unqueried_additional_correct_per_question':recovered/max(1,stat['asked']),
            'simulated_potential_paid_bypass':len(spent),'simulated_correct_paid_bypass':len(verified)}
        detail[method] = stat | {'predictions':prediction}
    return results,detail


def hybrid(rows,local,base,ranks,old_raw,review,risk):
    grouped = split(rows)
    archive = read_json(BOTTLE/'verified-recovery/h-verified-predictions.json')
    if archive['ids']!=[r['id'] for r in rows]:
        raise ValueError('Prior Pro cache columns changed')
    pro = archive['decisions']['duplicates-only']
    projected = {doc:{str(k):pro[i] for k,i in enumerate(ids)} for doc,ids in grouped.items()}
    features = route_features(rows,local,old_raw)
    estimated = dict(zip(features,risk.predict([v[0] for v in features.values()]),strict=True))
    active = set(review)
    sequence = sorted(grouped,key=lambda doc:(-(estimated[doc]+.08*sum(i in active for i in grouped[doc])),doc))
    meter = telemetry()
    records = {}
    for strategy in ('whole-table','fill-unresolved'):
        for level in CAPS:
            start = perf_counter()
            docs = sequence[:level*len(grouped)//100]
            chosen = set(docs)
            targets = {i for doc in docs for i in grouped[doc] if strategy=='whole-table' or local[i] is None}
            if strategy=='whole-table':
                final = rewrite(rows,grouped,local,projected,docs)
            else:
                locks = list(local)
                offers = [{pro[i]:1.} if i in targets and pro[i] else {} for i in range(len(rows))]
                final = direct_decisions(rows,offers,.5,locks)
            m = score(rows,final,base,ranks)
            check_counts(m)
            charge = cost(docs,meter)
            improvement = m['correct']-score(rows,local,base)['correct']
            m.update(charge,documents_selected=docs,requested_columns=len(targets),
                     paid_review_column_rate=len(targets)/len(rows),
                     no_api_correct_columns=sum(i not in targets and r['state']==DIRECT and final[i]==r['gold']
                                                for i,r in enumerate(rows)),
                     free_solved_column_rate=sum(i not in targets and r['state']==DIRECT and final[i]==r['gold']
                                                 for i,r in enumerate(rows))/len(rows),
                     fully_correct_local_only_documents=locally_complete(rows,grouped,local,chosen),
                     historical_requests_per_selected_document=(len(docs)/len(docs) if docs else 0),
                     historical_mean_input_tokens=charge['input_tokens']/len(docs) if docs else 0.,
                     historical_mean_output_tokens=charge['output_tokens']/len(docs) if docs else 0.,
                     historical_usd_per_extra_correct=str(Decimal(charge['historical_tokens_calculated_usd'])/improvement)
                     if improvement>0 else None,postprocess_seconds=perf_counter()-start)
            records[strategy+'/'+str(level)] = m
    return records


def failures(rows,base,local,review,ranks):
    ordered = rank_by_score(ranks)
    output = []
    for i,(r,old,new,row_review) in enumerate(zip(rows,base,local,review,strict=True)):
        expect = r['gold'] if r['state']==DIRECT else None
        if new==expect and old==new:
            continue
        output.append({'id':r['id'],'scope':r['scope'],'state':r['state'],'gold':expect,
                       'header':r['header'],'sample':r['sample'][:4],'baseline':old,'prediction':new,
                       'semantic_review':row_review,'candidate_top5':ordered[i][:5]})
    return output


def main():
    torch.set_num_threads(3)
    metadata = read_json(ART/'training.json')
    if metadata['source']!=sha_file(Path(__file__).with_name('mapping_literature_model.py')):
        raise ValueError('Training source changed after freezing the models')
    models = dict(artifact_models(metadata))
    dev = development_rows()
    prototype = profile_prototypes(dev)
    data = table_data(dev)
    fresh_evidence = train_evidence(dev,evidence(dev,prototype,infer(models['joint'],data)[0]))
    # The typed branch trains on feature views only. Joint probabilities are
    # used later as a fixed local refinement signal, not as typed training input.
    g = final_rows()
    reference = archived_base()
    g_raw = original_scores(g,reference)
    g_base = prior_g(g,g_raw,reference)
    g_maps,_,_,_,_ = eval_inputs(g,models,prototype,fresh_evidence)
    rules,trials,chosen = select(g,g_maps,g_base)
    g_local = direct_decisions(g,g_maps[chosen['name']],chosen['threshold'],g_base)
    risk = fit_document_risk(g,g_local,g_raw)
    policy = {'g_rows':len(g),'g_groups':len({r['group'] for r in g}),'selected':chosen,'policies':rules,'trials':trials}
    store_new(ART/'g-sealed-policy.json',policy)
    with (ART/'typed-and-routing.joblib').open('xb') as stream:
        joblib.dump({'prototype':prototype,'evidence':fresh_evidence,'risk':risk},stream,compress=3)
    print('G policy sealed',chosen,flush=True)
    ledger = OUT/'study-billing.jsonl'
    before = sha_file(ledger)
    panel,rows,h_features = load_frozen_h()
    overlap = set(map(observable,rows)) & set(map(observable,dev+g))
    if overlap:
        raise ValueError('Development observables overlap H')
    anchor = read_json(BOTTLE/'predictions.json')
    if anchor['ids']!=[r['id'] for r in rows] or panel['sha256']!=H_SHA:
        raise ValueError('Frozen benchmark IDs changed')
    base = anchor['policies'][BASELINE_NAME]
    maps,relations,_,runtime,listwise_rows = eval_inputs(rows,models,prototype,fresh_evidence)
    base_score = score(rows,base,base)
    if (base_score['correct'],base_score['wrong'],base_score['hold'])!=(473,41,258):
        raise ValueError('Frozen H base no longer reproduces')
    outcomes = {'current-free':base_score}
    predictions = {}
    for name,spec in rules.items():
        values = maps[spec['name']]
        result = direct_decisions(rows,values,spec['threshold'],base if spec['operation']=='locked-add' else None)
        m = score(rows,result,base,values)
        check_counts(m)
        outcomes[name] = m
        predictions[name] = result
    local = predictions[chosen['name']+'/locked-add']
    primary_data = maps[chosen['name']]
    prior_pro_plan = read_json(BOTTLE/'verified-recovery/h-verified-comparison.json')['routes']['resolve-duplicate-75']
    routed = hybrid(rows,local,base,primary_data,original_scores(rows,reference),listwise_rows,risk)
    for named in ('resolve-duplicate-75','resolve-duplicate-100'):
        routed['prior/'+named] = read_json(BOTTLE/'verified-recovery/h-verified-comparison.json')['routes'][named]
    no_api_base = read_json(BOTTLE/'verified-recovery/h-verified-comparison.json')['routes']['resolve-duplicate-0']
    routed['prior/free'] = no_api_base
    semantic = statuses(rows,maps['joint'],local,rules['joint/direct']['threshold'])
    history_result,chronology,history = evaluate_history(rows,local)
    anchor_modes,anchor_detail = evaluate_anchors(rows,local,maps['joint'],relations,
                                                  rules['joint/direct']['threshold'],prior_pro_plan['routed'])
    report = {'h':H_SHA,'rows':len(rows),'feature_sha256':sha_file(h_features),'ledger_sha256':before,
              'h_policy':chosen,'metrics':outcomes,'local_inference_seconds':runtime,
              'h_exact_observable_overlap':len(overlap),'listwise_columns':len(listwise_rows),
              'semantic_states':dict(Counter(a['status'] for a in semantic)),
              'semantic_gold_blocked':sum(r['state']==DIRECT and r['gold']==s['semantic_candidate']
                                          and not allowed(r,r['gold']) for r,s in zip(rows,semantic,strict=True)),
              'confirmed_history_simulation':history,'anchor_simulation':anchor_modes,'routes':routed,
              'pareto':frontier(routed)}
    if sha_file(ledger)!=before:
        raise ValueError('Offline experiments changed the ledger')
    store_new(ART/'h-literature-comparison.json',report)
    store_new(ART/'h-literature-predictions.json',{'ids':anchor['ids'],'models':predictions,'history':history_result})
    store_new(ART/'h-failure-audit.json',failures(rows,base,local,semantic,primary_data))
    store_new(ART/'history-chronology.json',chronology)
    store_new(ART/'anchor-simulation.json',anchor_detail)
    print({k:(v['correct'],v['wrong'],v['hold']) for k,v in outcomes.items()},flush=True)


if __name__=='__main__':
    main()

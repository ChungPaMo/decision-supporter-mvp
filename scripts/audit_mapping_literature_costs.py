"""Separate historical requests, projected cost and paid-column coverage."""
from collections import Counter
from decimal import Decimal
from time import perf_counter
import sys

import torch

from evaluate_mapping_fixed_h import cost, locally_complete, telemetry
from evaluate_mapping_fixed_h_bottlenecks import ART as PRIOR, load_frozen_h
from evaluate_mapping_fixed_h_oof import check_counts, frontier
from evaluate_mapping_literature import artifact_models, score
from evaluate_mapping_literature_solar import RESULT
from evaluate_mapping_low_cost_hybrid import split
from mapping_classifier_corpus import DIRECT
from mapping_hybrid_local import allowed
from mapping_literature_evidence import direct_decisions, neural_maps, rank_by_score
from mapping_literature_model import infer, table_data
from mapping_fixed_h_pro_replay import events
from mapping_solar_study_budget import OUT, read_json, store_new
from train_mapping_literature import ART


def historic_granularity():
    archive = OUT/'low-cost-hybrid'
    requests = read_json(archive/'live-plan-H.json')['requests']
    shared = read_json(archive/'h-live.json')['methods']
    bill = events()
    grouped = [r for r in requests if r['style']=='generic']
    one_at_a_time = [r for r in requests if r['style']=='single']
    individual_docs = {r['document'] for r in one_at_a_time}
    # Historic runner reuses the generic cache for documents with one review
    # ID. Count that equivalent request once in the single strategy too.
    one_at_a_time += [r for r in grouped if r['document'] not in individual_docs]
    summary = {}
    for mode,plan in (('one-document',grouped),('one-column',one_at_a_time)):
        model = 'generic' if mode=='one-document' else 'single'
        metering = [bill[r['request_sha256']] for r in plan if r['request_sha256'] in bill]
        documents = len({r['document'] for r in plan})
        outcome = shared[model]
        summary[mode] = {
            'documents':documents,'planned_requests':len(plan),'receipted_requests':len(metering),
            'document_mean_requests':len(plan)/documents,'target_columns':outcome['api_columns'],
            'input_tokens':sum(e['input_tokens'] for e in metering),
            'output_tokens':sum(e['output_tokens'] for e in metering),
            'token_calculated_usd':str(sum(Decimal(e['calculated_usd']) for e in metering)),
            'provider_response_seconds_sum':sum(e['ms'] for e in metering)/1000,
            'accuracy':outcome['correct'],'wrong':outcome['recommendations']-outcome['correct'],
            'hold':outcome['hold'],
        }
    return summary


def main():
    panel,h,_ = load_frozen_h()
    grouped = split(h)
    archive = read_json(RESULT/'comparison.json')
    outcomes = read_json(RESULT/'predictions.json')['decisions']
    historical = read_json(ART/'h-literature-predictions.json')
    if historical['ids']!=[r['id'] for r in h]:
        raise ValueError('Frozen H columns changed')
    local = historical['models']['table/locked-add']
    base = read_json(PRIOR/'predictions.json')['policies']['hard-hgb/correct/hungarian']
    paths = dict(read_json(ART/'h-literature-comparison.json')['routes'])
    fixed = outcomes['published-pro-duplicates']
    safe = outcomes['development-comparison-0.93-True']
    wider = outcomes['development-comparison-0.93-False']
    tempo = telemetry()
    baseline = score(h,local,base)
    for name,style in (('strict-pro',fixed),('dual-evidence-recovery',safe),('table-recovery',wider)):
        for cap in (0,10,20,30,50,75,100):
            docs = archive['route_results'][f'resolve-duplicate-{cap}']['routed']
            old_only, prediction, selected = list(local),list(local),set()
            for doc in docs:
                for i in grouped[doc]:
                    old_only[i] = fixed[i]
                    prediction[i] = style[i]
                    selected.add(i)
            m = score(h,prediction,base)
            check_counts(m)
            bill = cost(docs,tempo)
            paid = bill['historical_tokens_calculated_usd']
            delta = m['correct']-baseline['correct']
            free_correct = sum(i not in selected and row['state']==DIRECT and prediction[i]==row['gold']
                               for i,row in enumerate(h))
            m.update(bill,requested_columns=len(selected),paid_review_column_rate=len(selected)/len(h),
                     free_exact_columns=free_correct,free_solved_column_rate=free_correct/len(h),
                     free_documents_correct=locally_complete(h,grouped,local,set(docs)),
                     document_mean_requests=(1 if docs else 0),
                     historical_mean_input_tokens=bill['input_tokens']/len(docs) if docs else 0,
                     historical_mean_output_tokens=bill['output_tokens']/len(docs) if docs else 0,
                     historical_usd_per_extra_correct=str(Decimal(paid)/delta) if delta>0 else None,
                     added_correct_after_pro=sum(row['state']==DIRECT and old_only[i]!=row['gold'] and
                                                 prediction[i]==row['gold'] for i,row in enumerate(h)),
                     chosen_documents=docs)
            paths[f'{name}/{cap}'] = m
    reasons = read_json(PRIOR/'pro-hold-214.json')
    raw_holds = {r['id']:r['cause'] for r in reasons}
    recovered = Counter(raw_holds[r['id']] for i,r in enumerate(h) if r['state']==DIRECT
                        and fixed[i] is None and safe[i]==r['gold'])
    output = {'h':panel['sha256'],'historical_single_vs_group':historic_granularity(),'routes':paths,
              'frontier':frontier(paths),'recovered_by_pro_cause':dict(recovered)}
    store_new(RESULT/'cost-and-coverage-audit.json',output)
    print(output['historical_single_vs_group'],flush=True)


def complete_failures():
    torch.set_num_threads(3)
    _,rows,_ = load_frozen_h()
    metadata = read_json(ART/'training.json')
    models = dict(artifact_models(metadata))
    previous = read_json(ART/'h-literature-predictions.json')
    prior = read_json(PRIOR/'predictions.json')['policies']['hard-hgb/correct/hungarian']
    if previous['ids']!=[r['id'] for r in rows]:
        raise ValueError('Failure audit column order changed')
    threshold = read_json(ART/'g-sealed-policy.json')['policies']['table/locked-add']['threshold']
    input_data = table_data(rows)
    primary = neural_maps(rows,infer(models['table'],input_data)[0])
    ordered = rank_by_score(primary)
    errors = {}
    cases = {'full-table-local':previous['models']['table/locked-add'],'historical-with-feedback':previous['history']}
    pro = read_json(RESULT/'predictions.json')['decisions']
    cases['pro-dual-evidence'] = pro['development-comparison-0.93-True']
    cases['pro-table-recovery'] = pro['development-comparison-0.93-False']
    held = {row['id']:row['cause'] for row in read_json(PRIOR/'pro-hold-214.json')}
    for method,choices in cases.items():
        remaining = []
        for i,(r,pick) in enumerate(zip(rows,choices,strict=True)):
            target = r['gold'] if r['state']==DIRECT else None
            if target==pick:
                continue
            if target is None:
                why = 'transform-recommendation' if r['state']=='TRANSFORM' else 'non-mapping-recommendation'
            elif not allowed(r,target):
                why = 'registration-format'
            elif pick:
                why = 'wrong-field'
            elif method.startswith('pro-') and r['id'] in held:
                why = held[r['id']]
            elif primary[i].get(target,0.)<threshold:
                why = 'local-probability-below-floor'
            else:
                why = 'eligible-unselected-or-collision'
            remaining.append({'id':r['id'],'scope':r['scope'],'header':r['header'],'gold':target,'actual':pick,
                              'reason':why,'state':r['state'],'baseline':prior[i],'top5':ordered[i][:5],
                              'semantic_scores':primary[i]})
        errors[method] = remaining
    counterfactuals = {}
    reverse = [i for indexes in split(rows).values() for i in reversed(indexes)]
    views = {'reversed-column-serialization':([rows[i] for i in reverse],reverse),
             'three-representative-values':([r|{'sample':r['sample'][:3]} for r in rows],list(range(len(rows))))}
    for mode in ('table','joint','crf'):
        default = neural_maps(rows,infer(models[mode],input_data)[0])
        baseline = direct_decisions(rows,default,threshold,prior)
        for variant,(inputs,indices) in views.items():
            start = perf_counter()
            raw = neural_maps(inputs,infer(models[mode],table_data(inputs))[0])
            restored = [None]*len(rows)
            for i,values in zip(indices,raw,strict=True):
                restored[i] = values
            result = direct_decisions(rows,restored,threshold,prior)
            counterfactuals[mode+'/'+variant] = score(rows,result,prior,restored) | {
                'score_seconds_including_features':perf_counter()-start,
                'changed_recommendations':sum(a!=b for a,b in zip(baseline,result,strict=True)),
                'changed_first_semantic_field':sum(max(a,key=a.get)!=max(b,key=b.get)
                                                    for a,b in zip(default,restored,strict=True))}
    result = {'errors':errors,'failure_counts':{name:dict(Counter(r['reason'] for r in records))
                                                for name,records in errors.items()},
              'input_ablation':counterfactuals}
    store_new(RESULT/'remaining-failures-and-input-ablation.json',result)
    print(result['failure_counts'],flush=True)


def common_gate_ablation():
    torch.set_num_threads(3)
    _,rows,_ = load_frozen_h()
    metadata = read_json(ART/'training.json')
    data = table_data(rows)
    base = read_json(PRIOR/'predictions.json')['policies']['hard-hgb/correct/hungarian']
    threshold = read_json(ART/'g-sealed-policy.json')['policies']['table/locked-add']['threshold']
    comparison = {}
    for name,model in artifact_models(metadata):
        probabilities = neural_maps(rows,infer(model,data)[0])
        picks = direct_decisions(rows,probabilities,threshold,base)
        comparison[name] = score(rows,picks,base,probabilities)
    store_new(RESULT/'same-gate-ablation.json',{'threshold':threshold,'h_results':comparison})
    print({key:(m['correct'],m['wrong'],m['hold']) for key,m in comparison.items()},flush=True)


if __name__=='__main__':
    action = {'--failures':complete_failures,'--ablation':common_gate_ablation}
    if len(sys.argv)>2 or len(sys.argv)==2 and sys.argv[1] not in action:
        raise SystemExit('Use --failures, --ablation, or no arguments.')
    (action[sys.argv[1]] if len(sys.argv)==2 else main)()

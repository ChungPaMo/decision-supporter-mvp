"""Check whether agreement-based recovery survives a stricter error budget."""
from collections import Counter
from pathlib import Path
from time import perf_counter

import joblib

from evaluate_mapping_fixed_h import H_SHA, choose, measure, metric
from evaluate_mapping_fixed_h_oof import (
    check_counts, evaluation_choices, fit_document_risk, frontier, routing, wrong,
)
from evaluate_mapping_low_cost_hybrid import raw_replay, split
from evaluate_mapping_solar_study import final_rows, independent_rows, sha_file
from mapping_classifier_corpus import DIRECT, NON, TRANSFORM
from mapping_fixed_h_models import NONE
from mapping_fixed_h_oof import ART, all_meta, archived_base, original_scores
from mapping_hybrid_local import allowed
from mapping_solar_study_budget import OUT, read_json, store_new


REFINED=ART/'agreement'
AGREEMENT_MODELS=('weighted-vote','stack-catboost','stack-logit','scope-specialist','field-specialist','stack-rank')


def enrich(rows, base, scores, frozen, relations, votes, threshold):
    picks=[evaluation_choices(rows,scores,base,relations,frozen[name+'-joint'])
           for name in AGREEMENT_MODELS]
    selections=[]
    weights=scores['weighted-vote']
    for i in range(len(rows)):
        offers=Counter(choice[i] for choice in picks if choice[i] is not None)
        if not offers:
            selections.append(None)
            continue
        (best,count),*rest=offers.most_common()
        supported=(not rest or count>rest[0][1]) and count>=votes
        margin=weights[i][best]-weights[i][NONE]
        selections.append(best if supported and margin>=threshold else None)
    return selections


def safe_changes(rows, base, selections, mode):
    """Apply distinct eligible fields. Correction mode requires unanimous support upstream."""
    result=list(base)
    for indexes in split(rows).values():
        fixed=Counter(base[i] for i in indexes if base[i] is not None)
        proposals=Counter(selections[i] for i in indexes if selections[i] is not None and base[i]!=selections[i])
        for i in indexes:
            field=selections[i]
            if field is None or field==base[i] or fixed[field] or proposals[field]!=1 or not allowed(rows[i],field):
                continue
            if base[i] is None or mode=='correct-and-add':
                result[i]=field
    return result


def evaluate_choices(rows,base,scores,frozen,relations,policy):
    if policy['mode']=='anchor':
        return base
    selections=enrich(rows,base,scores,frozen,relations,policy['votes'],policy['margin'])
    return safe_changes(rows,base,selections,policy['mode'])


def pick(rows,base,scores,frozen,relations):
    good,bad=measure(rows,base)
    anchor={'mode':'anchor','votes':0,'margin':0.,'correct':good,'wrong':bad}
    all_trials=[anchor]
    acceptable={'add-only':[anchor],'correct-and-add':[anchor]}
    baseline_wrong={}
    for group in {r['group'] for r in rows}:
        ids=[i for i,r in enumerate(rows) if r['group']==group]
        baseline_wrong[group]=measure([rows[i] for i in ids],[base[i] for i in ids])[1]
    for votes in (3,4,5,6):
        for margin in (-.15,0.,.12,.25,.4):
            selections=enrich(rows,base,scores,frozen,relations,votes,margin)
            for mode in ('add-only','correct-and-add'):
                if mode=='correct-and-add' and votes!=6:
                    continue
                predicted=safe_changes(rows,base,selections,mode)
                ok,wrong_count=measure(rows,predicted)
                group_errors=Counter(row['group'] for row,field in zip(rows,predicted,strict=True)
                                     if field is not None and (row['state']!=DIRECT or row['gold']!=field))
                worst=max(group_errors[group]-prior for group,prior in baseline_wrong.items())
                item={'mode':mode,'votes':votes,'margin':margin,'correct':ok,'wrong':wrong_count,
                      'maximum_family_wrong_increase':worst}
                all_trials.append(item)
                if wrong_count<=bad+1 and worst<=1:
                    acceptable[mode].append(item)
    return {mode:max(options,key=lambda item:(item['correct'],-item['wrong'],item['votes'],item['margin']))
            for mode,options in acceptable.items()}, all_trials


def main():
    reference=archived_base()
    reference_threshold=reference['candidates']['column-point'][3]
    weight_file=ART/'oof-meta-weights.joblib'
    if sha_file(weight_file)!=read_json(ART/'oof-training.json')['weights_sha256']:
        raise ValueError('Changed meta-model weights')
    learned=joblib.load(weight_file)
    relations=learned['relations']
    frozen=read_json(ART/'g-selected-policy.json')['selected']
    g=final_rows()
    g_raw=original_scores(g,reference)
    g_scores=all_meta(g,g_raw,learned['models'])
    g_base=choose(g,g_raw['column'],reference_threshold,False)
    specs,trials=pick(g,g_base,g_scores,frozen,relations)
    REFINED.mkdir(exist_ok=True)
    saved={'chosen':specs,'trials':trials}
    plan=REFINED/'g-agreement-policy.json'
    if plan.exists():
        if read_json(plan)!=saved:
            raise ValueError('Changed agreement policy')
    else:
        store_new(plan,saved)
    print('Agreement selections on G:',specs,flush=True)

    ledger=OUT/'study-billing.jsonl'
    before=sha_file(ledger)
    panel,h,_=independent_rows()
    if panel['sha256']!=H_SHA or Counter(r['state'] for r in h)!={DIRECT:768,NON:144,TRANSFORM:48}:
        raise ValueError('H changed')
    shared=perf_counter()
    h_raw=original_scores(h,reference)
    h_scores=all_meta(h,h_raw,learned['models'])
    base=choose(h,h_raw['column'],reference_threshold,False)
    shared=perf_counter()-shared
    replay,_,_=raw_replay(panel,h)
    policies={name:None for name in ('column-point','weighted-vote-joint','weighted-vote-column')}|specs
    comparison={}
    predictions={}
    all_routes={}
    for label,config in policies.items():
        start=perf_counter()
        if config is None:
            g_local=evaluation_choices(g,g_scores,g_base,relations,frozen[label])
            local=evaluation_choices(h,h_scores,base,relations,frozen[label])
        else:
            g_local=evaluate_choices(g,g_base,g_scores,frozen,relations,config)
            local=evaluate_choices(h,base,h_scores,frozen,relations,config)
        result=metric(h,local,base)
        check_counts(result)
        comparison[label]=result|{'selection_seconds_including_g':perf_counter()-start}
        predictions[label]=local
        model=fit_document_risk(g,g_local,g_raw)
        routes=routing(h,base,local,h_raw,replay['pro-D'],model)
        all_routes.update({label+'/'+key:value for key,value in routes.items()})
    prior=read_json(ART/'fixed-h-oof-comparison.json')
    all_routes.update({'rank-backfill/'+k:v for k,v in prior['route_results'].items()})
    models=read_json(ART.parent/'fixed-h-optimization/h-comparison.json')['routes']
    historical=models['conflict-document-100%']
    if (historical['correct'],wrong(historical),historical['documents'])!=(531,36,65):
        raise ValueError('Missing previous 65-document comparison')
    all_routes['previous-conflict-65']=historical
    if sha_file(ledger)!=before or before!=prior['ledger_sha256']:
        raise ValueError('Ledger changed during offline replay')
    store_new(REFINED/'h-agreement-predictions.json',{'columns':[r['id'] for r in h],'predictions':predictions})
    store_new(REFINED/'h-agreement-comparison.json',{'h':H_SHA,'ledger':before,'g_plan_sha256':sha_file(plan),
              'local':comparison,'routes':all_routes,'frontier':frontier(all_routes),'h_feature_seconds':shared,
              'source_sha256':sha_file(Path(__file__))})
    print({key:(value['correct'],wrong(value),value['hold']) for key,value in comparison.items()},flush=True)


if __name__=='__main__':
    main()

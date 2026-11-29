"""Calibrate on G, then compare local stacking and cached Pro routes on fixed H."""
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from time import perf_counter

import joblib
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from evaluate_mapping_fixed_h import (ART as PRIOR, H_SHA, choose, cost, evaluate_locals,
                                      locally_complete, measure, metric, rewrite, telemetry)
from evaluate_mapping_hybrid_v2 import keep_on_hold
from evaluate_mapping_low_cost_hybrid import raw_replay, split
from evaluate_mapping_solar_study import final_rows, independent_rows, sha_file
from mapping_classifier_corpus import DIRECT, NON, TRANSFORM
from mapping_fixed_h_models import NONE
from mapping_fixed_h_oof import ART, all_meta, archived_base, joint_with_relations, original_scores
from mapping_hybrid_local import allowed
from mapping_solar_study_budget import OUT, read_json, store_new


CAPS=(0,10,20,30,50,75,100)
GRID=(0.,.04,.10,.18,.30,.45,.60,.75,.90)
RANK_GRID=(0.,.25,.65,1.1,1.7,2.4,3.25,4.)


def wrong(score):
    return score['wrong_direct']+score['wrong_non_mapping']+score['wrong_transform']


def check_counts(score):
    if (score['direct']!=768
        or score['correct']+score['wrong_direct']+score['hold']!=768
        or score['normal_hold']+score['wrong_non_mapping']!=144
        or score['held_transform']+score['wrong_transform']!=48
        or score['recommendations']!=score['correct']+wrong(score)):
        raise ValueError('Inconsistent H scoring partitions')


def candidate_backfill(rows, base, proposal):
    """Keep every provisionally selected field and fill only unique eligible HOLDs."""
    values=list(base)
    for indexes in split(rows).values():
        occupied={base[i] for i in indexes if base[i] is not None}
        offers=Counter(proposal[i] for i in indexes if base[i] is None and proposal[i] is not None)
        for i in indexes:
            field=proposal[i]
            if base[i] is None and field not in occupied and offers[field]==1 and allowed(rows[i],field):
                values[i]=field
    return values


def evaluation_choices(rows,scores,base,relations,policy):
    name=policy['algorithm']
    if name=='column-point':
        return base
    options=scores[name]
    threshold=policy['threshold']
    if policy['relation']:
        value=joint_with_relations(rows,options,threshold,relations,policy['relation'])
    else:
        value=choose(rows,options,threshold,policy['joint'])
    if policy['preserve']:
        value=candidate_backfill(rows,base,value)
    return value


def calibration(rows,scores,base,relations):
    trials=[]
    saved={}
    def add(name,parameters):
        pred=evaluation_choices(rows,scores,base,relations,parameters)
        good,bad=measure(rows,pred)
        item=parameters|{'name':name,'correct':good,'wrong':bad}
        trials.append(item)
        return item

    reference={'algorithm':'column-point','threshold':0.,'joint':False,'relation':0.,'preserve':False}
    saved['column-point']=add('column-point',reference)
    for name in scores:
        grid=RANK_GRID if name=='stack-rank' else GRID
        for mode,joint,preserve in (('column',False,False),('joint',True,False),('backfill',True,True)):
            label=name+'-'+mode
            variants=[add(label,{'algorithm':name,'threshold':cut,'joint':joint,
                                'relation':0.,'preserve':preserve}) for cut in grid]
            saved[label]=max(variants,key=utility)
    for name in ('stack-logit','stack-catboost','scope-specialist'):
        spec=saved[name+'-joint']
        label=name+'-pairwise'
        variants=[add(label,{k:v for k,v in spec.items() if k not in ('name','correct','wrong')}|{'relation':w})
                  for w in (.12,.24,.40)]
        saved[label]=max(variants,key=utility)
    finalists={name:cfg for name,cfg in saved.items() if cfg['preserve'] or name=='column-point'}
    return saved,trials,max(finalists,key=lambda name:utility(finalists[name]))


def utility(item):
    return item['correct']-2*item['wrong'],item['correct'],-item['wrong']


def record_delta(rows,base,old_gate,oracle,signals,raw,selected):
    result=[]
    for i,row in enumerate(rows):
        target=row['gold']
        direct=row['state']==DIRECT
        previous,pick=base[i],old_gate[i]
        achievable=bool(oracle.get(row['id'],{}).get('hits'))
        if previous==pick and not (achievable and direct and pick!=target):
            continue
        candidates=signals[i]
        if not direct:
            stage='transform-recommendation' if row['state']==TRANSFORM else 'non-mapping-recommendation'
        elif target==pick:
            stage='correct-recovery' if previous is None else 'correct-replacement'
        elif not allowed(row,target):
            stage='registration-format'
        elif target not in candidates:
            stage='old-gate-proposal-coverage'
        elif any(signals[i][f]>signals[i][target] for f in candidates if f!=NONE):
            stage='candidate-ranking'
        elif signals[i][target]-signals[i][NONE]<=raw:
            stage='recommendation-gate'
        else:
            stage='joint-role-conflict'
        result.append({'id':row['id'],'scope':row['scope'],'state':row['state'],'header':row['header'],
                       'expected':target,'old_catboost':previous,'old_gate':pick,'new_local':selected[i],
                       'gate_candidates':candidates,'reason':stage,'oracle_hit':achievable,
                       'gained':direct and pick==target and previous!=target,
                       'lost':direct and previous==target and pick!=target,
                       'new_wrong':pick is not None and pick!=previous and (not direct or pick!=target)})
    return result


def route_features(rows, local, raw):
    tops={name:choose(rows,values,0.,False) for name,values in raw.items()}
    records={}
    for document,indexes in split(rows).items():
        disagreement={}
        dissent={}
        for i in indexes:
            votes=[fields[i] for fields in tops.values()]
            identities=set(f for f in votes if f is not None)
            disagreement[i]=len(identities)>1
            dissent[i]=local[i] is not None and any(vote is not None and vote!=local[i] for vote in votes)
        hold=[i for i in indexes if local[i] is None and any(fields[i] is not None for fields in tops.values())]
        risk=[i for i in indexes if dissent[i]]
        conflicts=sum(disagreement.values())
        n=len(indexes)
        bom=rows[indexes[0]]['scope']=='bom'
        vector=[n,bom,len(hold)/n,len(risk)/n,conflicts/n,conflicts,
                sum(local[i] is None for i in indexes)/n]
        records[document]=(vector,hold,risk,conflicts,bom)
    return records


def fit_document_risk(rows,local,raw):
    features=route_features(rows,local,raw)
    targets=[]
    for indexes in split(rows).values():
        targets.append(sum(local[i]!=(rows[i]['gold'] if rows[i]['state']==DIRECT else None)
                           for i in indexes)/len(indexes))
    return make_pipeline(StandardScaler(),Ridge(alpha=4.)).fit([v[0] for v in features.values()],targets)


def routing(rows,base,local,raw,pro,risk_model):
    groups=split(rows)
    features=route_features(rows,local,raw)
    predicted=risk_model.predict([v[0] for v in features.values()])
    priority=sorted(zip(features,predicted,strict=True),key=lambda x:(-x[1],x[0]))
    meter=telemetry()
    info=[(f,False,False,0.) for f in local]
    routes={}
    for style in ('hold-only','risk-recheck','conflict-only','bom-only','whole-table'):
        def targets(doc):
            _,held,risk,conflict,bom=features[doc]
            if style=='hold-only':
                return held
            if style=='risk-recheck':
                return risk
            if (style=='conflict-only' and not conflict) or (style=='bom-only' and not bom):
                return []
            return groups[doc]

        eligible={doc:targets(doc) for doc,_ in priority if targets(doc)}
        for cap in CAPS:
            start=perf_counter()
            selected=dict(list(eligible.items())[:cap*len(groups)//100])
            if style in ('hold-only','risk-recheck'):
                choices=keep_on_hold(rows,groups,selected,info,pro,baseline=base)['choices']
            else:
                choices=rewrite(rows,groups,local,pro,selected)
            score=metric(rows,choices,base)
            check_counts(score)
            routes[f'{style}-{cap}']=score|cost(list(selected),meter)|{
                'route_compute_seconds':perf_counter()-start,
                'target_columns':sum(map(len,selected.values())),
                'fully_correct_local_only_documents':locally_complete(rows,groups,local,set(selected)),
                'selected_documents':list(selected)}
    return routes


def frontier(routes):
    def objectives(row):
        return (Decimal(row['historical_tokens_calculated_usd']),-row['correct'],wrong(row),row['hold'])
    distinct={}
    for name,row in routes.items():
        distinct.setdefault(objectives(row),name)
    return [name for obj,name in sorted(distinct.items()) if not any(
        other!=obj and all(y<=x for x,y in zip(obj,other,strict=True)) for other in distinct)]


def pro_review(audit, rows, new, old):
    groups=split(rows)
    claims=defaultdict(list)
    for item in audit:
        if item['candidate']:
            claims[item['document'],item['candidate']].append(item['header'])
    review=[]
    for item in audit:
        field=item['expected']
        if not field or field!=item['candidate'] or item['final'] is not None:
            continue
        indexes=groups[item['document']]
        record={}
        for name,prediction in (('old',old),('new',new)):
            record[name]=[rows[i]['header'] for i in indexes if prediction[i]==field]
        review.append(item|{'claim_headers':claims[item['document'],field],
                            'local_support':record,'review_only':True})
    if Counter(x['reason'] for x in review)!={'DUPLICATE_TARGET':15,'LOCALE_NEEDS_CONFIRMATION':7}:
        raise ValueError('Archived correct Pro rejection split did not reproduce')
    return review


def main():
    reference=archived_base()
    training=read_json(ART/'oof-training.json')
    weights=ART/'oof-meta-weights.joblib'
    if sha_file(weights)!=training['weights_sha256']:
        raise ValueError('OOF model hash mismatch')
    learned=joblib.load(weights)
    g=final_rows()
    g_raw=original_scores(g,reference)
    g_scores=all_meta(g,g_raw,learned['models'])
    g_base=choose(g,g_raw['column'],reference['candidates']['column-point'][3],False)
    policies,trials,chosen=calibration(g,g_scores,g_base,learned['relations'])
    g_local=evaluation_choices(g,g_scores,g_base,learned['relations'],policies[chosen])
    risk=fit_document_risk(g,g_local,g_raw)
    frozen={'g_columns':len(g),'weights':sha_file(weights),'local_route_base':chosen,
            'selected':policies,'development_trials':trials,
            'chosen_model_g_coefficients':risk.named_steps['ridge'].coef_.tolist()}
    freeze=ART/'g-selected-policy.json'
    if freeze.exists():
        if read_json(freeze)!=frozen:
            raise ValueError('Changed published G choices')
    else:
        store_new(freeze,frozen)
    print('Calibration before H:',chosen,flush=True)

    panel,rows,features=independent_rows()
    if panel['sha256']!=H_SHA or Counter(r['state'] for r in rows)!={DIRECT:768,NON:144,TRANSFORM:48}:
        raise ValueError('Frozen H changed')
    ledger=OUT/'study-billing.jsonl'
    ledger_sha=sha_file(ledger)
    old,_,_,_,signals=evaluate_locals(rows,reference)
    base,old_gate=old['column-point'],old['local-gate']
    expected=((452,44,276),(500,89,202))
    if tuple((m['correct'],wrong(m),m['hold']) for m in (metric(rows,base,base),metric(rows,old_gate,base)))!=expected:
        raise ValueError('Archived CatBoost and gate no longer reproduce')
    start=perf_counter()
    raw=original_scores(rows,reference)
    scores=all_meta(rows,raw,learned['models'])
    shared_seconds=perf_counter()-start
    local_predictions={}
    local_report={}
    for name,policy in policies.items():
        start=perf_counter()
        prediction=evaluation_choices(rows,scores,base,learned['relations'],policy)
        local_predictions[name]=prediction
        result=metric(rows,prediction,base)
        check_counts(result)
        local_report[name]=result|{'selection_seconds':perf_counter()-start}
    local=local_predictions[chosen]
    oracle={x['id']:x for x in read_json(PRIOR/'local-column-complement.json')['including_new']['by_column']}
    if sum(bool(x['hits']) for x in oracle.values())!=591:
        raise ValueError('Archived oracle changed')
    delta=record_delta(rows,base,old_gate,oracle,signals,reference['gate_joint'],local)
    records=[x for x in delta if x['oracle_hit'] and x['old_gate']!=x['expected']]
    if len(records)!=91:
        raise ValueError('Gate/oracle gap did not reproduce')
    replay,audit,hashes=raw_replay(panel,rows)
    review=pro_review(audit,rows,local,old_gate)
    routes=routing(rows,base,local,raw,replay['pro-D'],risk)
    endpoint=routes['whole-table-100']
    if (endpoint['correct'],wrong(endpoint),endpoint['hold'])!=(552,9,214):
        raise ValueError('Archived Pro no longer reproduces')
    if sha_file(ledger)!=ledger_sha:
        raise ValueError('Study ledger changed during cache-only replay')
    sources=[Path('scripts')/name for name in ('mapping_fixed_h_oof.py','evaluate_mapping_fixed_h_oof.py',
             'mapping_fixed_h_models.py','evaluate_mapping_fixed_h.py','evaluate_mapping_low_cost_hybrid.py')]
    payload={'benchmark':H_SHA,'h_feature_sha256':sha_file(features),'g_policy_sha256':sha_file(freeze),
             'ledger_sha256':ledger_sha,'cache_response_sha256':hashes,'h_columns':len(rows),
             'source_sha256':{p.as_posix():sha_file(p) for p in sources},
             'local_base_selected_on_g':chosen,'local_results':local_report,'route_results':routes,
             'frontier':frontier(routes),'feature_and_score_seconds':shared_seconds,
             'old_gate_oracle_gap':dict(Counter(x['reason'] for x in records)),
             'old_gate_delta':{event:dict(Counter(x['reason'] for x in delta if x[event]))
                               for event in ('gained','lost','new_wrong')}}
    store_new(ART/'old-gate-column-audit.json',delta)
    store_new(ART/'pro-22-review.json',review)
    store_new(ART/'h-oof-predictions.json',{'ids':[r['id'] for r in rows],'predictions':local_predictions})
    store_new(ART/'fixed-h-oof-comparison.json',payload)
    print('Local model metrics:',{key:(m['correct'],wrong(m),m['hold']) for key,m in local_report.items()})
    print('Pareto:',{key:(routes[key]['correct'],wrong(routes[key]),routes[key]['hold'],
                        routes[key]['historical_tokens_calculated_usd']) for key in payload['frontier']})


if __name__=='__main__':
    main()

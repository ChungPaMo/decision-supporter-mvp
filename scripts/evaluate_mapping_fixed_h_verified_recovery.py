"""Develop guarded Pro HOLD recovery on G cache and compare it on the same H."""
from collections import Counter
from time import perf_counter

import joblib

from evaluate_mapping_fixed_h import cost, locally_complete, metric, telemetry
from evaluate_mapping_fixed_h_bottlenecks import (
    ART, load_frozen_h, prior_local, variants,
)
from evaluate_mapping_fixed_h_oof import (
    CAPS, check_counts, fit_document_risk, frontier, route_features, wrong,
)
from evaluate_mapping_low_cost_hybrid import guard, split
from evaluate_mapping_solar_study import development, final_rows, sha_file
from mapping_classifier_corpus import DIRECT
from mapping_fixed_h_models import NONE, joint_choice
from mapping_fixed_h_oof import ART as PRIOR
from mapping_fixed_h_oof import archived_base, original_scores
from mapping_fixed_h_pro_replay import decoded_reply, full_archive, slice_metrics
from mapping_fixed_h_verifier import apply_calibration, features, predict
from mapping_hybrid_local import allowed
from mapping_solar_study_budget import OUT, read_json, store_new


RESULT = ART/'verified-recovery'
CASES = ('HOLD','NON_MAPPING','NEEDS_TRANSFORM')


def g_archive(rows):
    _,_,_,jobs = development()
    request_plan = read_json(OUT/'development-request-plan-v2-first-pass.json')['requests']
    requests = {(r['document'],r['method']):r['request_sha256'] for r in request_plan}
    groups = split(rows)
    selected = {}
    for doc,style,request in jobs:
        if style not in ('pro-D','pro-open'):
            continue
        name = doc['family']
        digest = requests[name,style]
        answer = decoded_reply(digest,*request)
        if answer is None:
            raise ValueError('Missing matched G Pro cache')
        selected[name,style] = answer
    active = {name:ids for name,ids in groups.items() if (name,'pro-D') in selected}
    baseline,trace,contrast = [None]*len(rows),{},[None]*len(rows)
    for name,ids in active.items():
        reply = selected[name,'pro-D']
        expert = selected[name,'pro-open']
        accepted,rejected = guard(rows,ids,reply.values)
        leading,_ = guard(rows,ids,expert.values)
        for pos,i in enumerate(ids):
            key = str(pos)
            baseline[i] = accepted.get(key)
            contrast[i] = leading.get(key)
            trace[i] = {'reason':rejected.get(key) or reply.rejected.get(key) or reply.concepts.get(key),
                        'proposed_field':reply.values.get(key)}
    return active,baseline,trace,contrast


def confirmed_candidates(rows,pro,trace,hgb,field,raw,config):
    minimum, count, strategies = config
    values = {i:{NONE:0.} for i in range(len(rows))}
    for i,item in trace.items():
        if pro[i] is not None:
            continue
        reason = item['reason']
        duplicate = reason=='DUPLICATE_TARGET'
        if (not duplicate and reason not in CASES) or (not duplicate and strategies=='duplicates'):
            continue
        for target in hgb[i]:
            if not allowed(rows[i],target):
                continue
            if duplicate and target!=item['proposed_field']:
                continue
            models = (scores[i] for scores in raw.values())
            support = sum(p[target]>=max(p.values()) for p in models)
            if hgb[i][target]>=minimum and field[i][target]>=minimum and support>=count:
                values[i][target] = min(hgb[i][target],field[i][target])
    for indexes in split(rows).values():
        occupied = {pro[i] for i in indexes if pro[i] is not None}
        unresolved = Counter(f for i in indexes if trace.get(i,{}).get('reason')=='DUPLICATE_TARGET'
                             for f in values[i] if f!=NONE)
        for i in indexes:
            values[i] = {f:p for f,p in values[i].items() if f not in occupied and unresolved[f]<2}
    choices = joint_choice(rows,values,0.)
    return [anchor or offer for anchor,offer in zip(pro,choices,strict=True)]


def candidate_gates(rows,raw,reference,meta,bundle,model,reliable):
    design = features(rows,raw)
    inferred = predict(rows,design,bundle)
    calibrated = apply_calibration(rows,design,inferred,model)
    base = prior_local(rows,raw,reference,meta)
    g_90 = dict(reliable,verifier='hard-hgb')
    choices,hgb,_ = variants(rows,design,inferred[0],calibrated,base,g_90)
    _,field,_ = variants(rows,design,inferred[0],calibrated,base,dict(reliable,verifier='field'))
    return base,choices['hungarian'][reliable['mode']],hgb,field


def choose_on_g(rows,raw,active,pro,trace,hgb,field):
    compared = []
    for score in (.65,.75,.85,.90,.93,.96,.98):
        for votes in (1,2,3):
            for mode in ('duplicates','all-model-holds'):
                config = (score,votes,mode)
                choices = confirmed_candidates(rows,pro,trace,hgb,field,raw,config)
                counts = {name:slice_metrics(rows,pro,choices,ids) for name,ids in active.items()}
                bad = sum(pro[i] is None and choices[i] is not None
                          and (rows[i]['state']!=DIRECT or choices[i]!=rows[i]['gold']) for i in trace)
                compared.append({'config':list(config),'added_correct':sum(c['recovered'] for c in counts.values()),
                                 'added_wrong':bad,'by_document':counts})
    viable = [item for item in compared if item['added_wrong']==0]
    if not viable:
        return None,compared
    return max(viable,key=lambda c:(c['added_correct'],c['config'][0],c['config'][1]))['config'],compared


def routes(rows,anchor,local,raw,pro,approved,combined,risk):
    groups = split(rows)
    metadata = route_features(rows,local,raw)
    priority = sorted(zip(metadata,risk.predict([m[0] for m in metadata.values()]),strict=True),
                      key=lambda key:(-key[1],key[0]))
    output = {}
    meter = telemetry()
    for column,source in (
        ('whole-pro',pro),('resolve-duplicate',approved),('dual-hold',combined),
    ):
        for cap in CAPS:
            start = perf_counter()
            docs = [doc for doc,_ in priority[:cap*len(groups)//100]]
            choices = list(local)
            for doc in docs:
                for i in groups[doc]:
                    choices[i] = source[i]
            score = metric(rows,choices,anchor)
            check_counts(score)
            output[f'{column}-{cap}'] = score | cost(docs,meter) | {
                'fully_correct_local_only_documents':locally_complete(rows,groups,local,set(docs)),
                'route_seconds':perf_counter()-start,'routed':docs}
    return output


def main():
    reference = archived_base()
    bundle = joblib.load(ART/'verifier.joblib')
    meta = joblib.load(PRIOR/'oof-meta-weights.joblib')
    calibrated = joblib.load(ART/'calibrators.joblib')['calibrators']
    config = read_json(ART/'g-policy.json')['selected']['hard-hgb/correct']
    g = final_rows()
    raw = original_scores(g,reference)
    _,local,hgb,field = candidate_gates(g,raw,reference,meta,bundle,calibrated,config)
    active,pro,trace,expert = g_archive(g)
    target = [i for ids in active.values() for i in ids]
    paired = [i for i in target if pro[i] is None]
    spec,trials = choose_on_g(g,raw,active,pro,trace,hgb,field)
    risk = fit_document_risk(g,local,raw)
    RESULT.mkdir(exist_ok=True)
    ledger = OUT/'study-billing.jsonl'
    before = sha_file(ledger)
    locked = {'selected':spec,'trials':trials,'documents':len(active),'cells':len(target),
              'expert_same_holds':slice_metrics(g,pro,expert,paired)}
    store_new(RESULT/'g-cached-correction-plan.json',locked)
    print('G verified Pro fallback plan:',spec,'on',len(active),'docs',flush=True)

    start = perf_counter()
    panel,rows,_ = load_frozen_h()
    raw = original_scores(rows,reference)
    base,local,hgb,field = candidate_gates(rows,raw,reference,meta,bundle,calibrated,config)
    measured = perf_counter()-start
    pro,trace = full_archive(panel,rows)
    first = read_json(ART/'predictions.json')
    if first['ids'] != [r['id'] for r in rows] or first['policies']['hard-hgb/correct/hungarian']!=local:
        raise ValueError('Frozen free-policy columns no longer align')
    duplicate = first['policies']['resolve-duplicate']
    dual = confirmed_candidates(rows,duplicate,trace,hgb,field,raw,spec) if spec is not None else duplicate
    alternatives = {'pro':pro,'duplicates-only':duplicate,'dual-recovery':dual}
    costed = routes(rows,base,local,raw,pro,duplicate,dual,risk)
    comparison = read_json(ART/'comparison.json')
    all_routes = dict(comparison['routes'],**costed)
    if sha_file(ledger)!=before:
        raise ValueError('Cache-only experiment changed the cost ledger')
    record = {'ledger_sha256':before,'h_feature_and_scoring_seconds':measured,
              'pro_only':{k:metric(rows,p,pro) for k,p in alternatives.items()},
              'local':metric(rows,local,base),'routes':costed,'combined_frontier':frontier(all_routes)}
    store_new(RESULT/'h-verified-comparison.json',record)
    store_new(RESULT/'h-verified-predictions.json',{'ids':first['ids'],'decisions':alternatives})
    print({k:(v['correct'],wrong(v),v['hold']) for k,v in record['pro_only'].items()},flush=True)


if __name__=='__main__':
    main()

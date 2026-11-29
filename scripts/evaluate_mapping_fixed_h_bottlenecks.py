"""Fixed H research. Train on development OOF, then replay archived Pro without calls."""
from collections import Counter
from pathlib import Path
from time import perf_counter

import joblib

from evaluate_mapping_fixed_h import H_SHA, choose, cost, existing, locally_complete, metric, rewrite, telemetry
from evaluate_mapping_fixed_h_oof import (
    CAPS, candidate_backfill, check_counts, fit_document_risk, frontier, route_features, wrong,
)
from evaluate_mapping_fixed_h_oof_refine import evaluate_choices, safe_changes
from evaluate_mapping_low_cost_hybrid import guard, split
from evaluate_mapping_solar_study import final_rows, independent_rows, sha_file
from mapping_classifier_corpus import DIRECT, NON, TRANSFORM
from mapping_fixed_h_models import NONE, joint_choice
from mapping_fixed_h_oof import ART as PRIOR
from mapping_fixed_h_oof import all_meta, archived_base, development_rows, original_scores
from mapping_fixed_h_pro_replay import full_archive, hold_reason, slice_metrics, targeted_archive
from mapping_fixed_h_verifier import (
    apply_calibration, assemble, calibrate, comparisons, features, learn, predict,
)
from mapping_research_data import sha
from mapping_solar_study_budget import OUT, read_json, store_new
from mapping_solar_study_panel import MANIFEST


ART = OUT/'fixed-h-bottlenecks-20261127-v2'
THRESHOLDS = (.55,.65,.75,.82,.88,.93,.97)


def load_frozen_h():
    if not MANIFEST.is_file():
        raise ValueError('Frozen H manifest required. Generation is disabled for this experiment.')
    panel,rows,payload = independent_rows()
    if panel['sha256']!=H_SHA or Counter(r['state'] for r in rows)!={DIRECT:768,NON:144,TRANSFORM:48}:
        raise ValueError('Frozen H partitions or digest changed')
    return panel,rows,payload


def train_weights():
    start = perf_counter()
    dev = development_rows()
    saved = read_json(PRIOR/'oof-predictions.json')
    if saved['ids']!=[r['id'] for r in dev]:
        raise ValueError('The OOF scores no longer align with development data')
    oof = {name:dict(enumerate(saved['scores'][name])) for name in ('column','context','rank','bom')}
    design = features(dev,oof)
    weights = learn(dev,design)
    ART.mkdir(exist_ok=True)
    target = ART/'verifier.joblib'
    with target.open('xb') as stream:
        joblib.dump(weights,stream,compress=3)
    info = {'source_oof_sha256':sha_file(PRIOR/'oof-predictions.json'),'train_rows':len(dev),
            'train_candidates':len(design.candidates.fields),'weights_sha256':sha_file(target),
            'weights_bytes':target.stat().st_size,'seconds':perf_counter()-start,
            'families':len({r['oof_group'] for r in dev}),
            'head_specialists':{k:sorted(v) for k,v in weights['specialists'].items()}}
    store_new(ART/'training.json',info)
    print(info,flush=True)


def prior_local(rows,raw,old,meta):
    frozen = read_json(PRIOR/'g-selected-policy.json')['selected']
    config = read_json(PRIOR/'agreement/g-agreement-policy.json')['chosen']['correct-and-add']
    base = choose(rows,raw['column'],old['candidates']['column-point'][3],False)
    return evaluate_choices(rows,base,all_meta(rows,raw,meta['models']),frozen,meta['relations'],config)


def variants(rows, design, rank, scores, anchor, policy, relations=None):
    values,gates = assemble(design,rank,scores[policy['verifier']],threshold=policy['threshold'],
                            priority=policy['priority'])
    if relations is None:
        proposal = joint_choice(rows,values,0.)
        outputs,status = {'hungarian':proposal},[]
    else:
        outputs,status = comparisons(rows,values,relations,.28)
    return {key:{
        'replace':picks,'add':candidate_backfill(rows,anchor,picks),
        'correct':safe_changes(rows,anchor,picks,'correct-and-add'),
    } for key,picks in outputs.items()},gates,status


def count_wrong(rows, selections, indexes):
    return sum(selections[i] is not None and (rows[i]['state']!=DIRECT or selections[i]!=rows[i]['gold'])
               for i in indexes)


def calibrate_policy(rows, design, rank, scores, baseline):
    chosen, trials = {}, []
    groups = {label:[i for i,r in enumerate(rows) if r['group']==label] for label in {r['group'] for r in rows}}
    baseline_groups = {label:count_wrong(rows,baseline,idx) for label,idx in groups.items()}
    anchor_score = metric(rows,baseline,baseline)
    for name in scores:
        for priority in ('rank','safe'):
            for threshold in THRESHOLDS:
                policy = {'verifier':name,'threshold':threshold,'priority':priority}
                proposals,_,_ = variants(rows,design,rank,scores,baseline,policy)
                for mode,predicted in proposals['hungarian'].items():
                    score = metric(rows,predicted,baseline)
                    worst = max(count_wrong(rows,predicted,idx)-baseline_groups[label]
                                for label,idx in groups.items())
                    trials.append(policy | {'mode':mode,'correct':score['correct'],'wrong':wrong(score),
                                            'lost':score['lost'],'hold':score['hold'],'worst_family_error_delta':worst})
        for mode in ('replace','add','correct'):
            candidates = [t for t in trials if t['mode']==mode and t['verifier']==name]
            eligible = [t for t in candidates if t['wrong']<=wrong(anchor_score)+1
                        and t['lost']<=max(2,anchor_score['correct']*.02) and t['worst_family_error_delta']<=1]
            key = lambda t:(t['correct']-2*t['wrong']-t['lost'],t['correct'],-t['hold'],t['threshold'])
            best = max(eligible or candidates,key=key)
            chosen[name+'/'+mode] = best | {'passes_development_budget':bool(eligible)}
    route_options = [t for t in chosen.values() if t['mode']!='replace' and t['passes_development_budget']]
    if not route_options:
        raise ValueError('No conservative G route candidate')
    final = max(route_options,key=lambda p:(p['correct']-2*p['wrong']-p['lost'],p['correct'],-p['hold']))
    return chosen,trials,final


def audit_gap(rows, prior, final, gates, raw, threshold):
    by_id = {r['id']:i for i,r in enumerate(rows)}
    original = read_json(PRIOR/'old-gate-column-audit.json')
    output = []
    for item in original:
        expected = item['expected']
        if not item['oracle_hit'] or item['old_gate']==expected:
            continue
        i = by_id[item['id']]
        row = rows[i]
        options = gates[i]
        where = [raw[method][i].get(expected) for method in raw]
        direct_probability = options.get(expected)
        if final[i] == expected:
            stage = 'anchor-already-correct' if prior[i]==expected else 'recovered'
        elif direct_probability is None:
            stage = 'registration-format'
        elif direct_probability < threshold:
            stage = 'below-learned-verifier'
        else:
            stage = 'eligible-but-unselected'
        output.append(item | {'new_failure_stage':stage,'calibrated_candidates':options,
                              'anchor':prior[i],'new_recommendation':final[i], 'base_scores_for_gold':where,
                              'gold_sample':row['sample'][:4],
                              'neighbor_headers':[p['header'] for p in row['neighbors']],
                              'normalized_types':row['types']})
    if Counter(x['reason'] for x in output)!={'candidate-ranking':25,'joint-role-conflict':4,
                                             'recommendation-gate':61,'registration-format':1}:
        raise ValueError('Archived 91-gap did not reproduce')
    return output


def targeted_comparison(panel,rows,pro,baseline):
    groups,targets,answers,prices = targeted_archive(panel,rows)
    benchmark = {}
    target_idx = [i for indexes in targets.values() for i in indexes]
    global_overlay = {}
    for name,mapped in answers.items():
        flat = [None]*len(rows)
        for doc,ids in targets.items():
            idx = groups[doc]
            offers = {str(k):mapped[doc].get(str(k)) for k,i in enumerate(idx) if i in ids}
            accepted,_ = guard(rows,idx,offers)
            for k,i in enumerate(idx):
                if i in ids:
                    flat[i] = accepted.get(str(k))
        overlay = candidate_backfill(rows,pro,flat)
        global_overlay[name] = overlay
        benchmark[name] = {
            'target_match':slice_metrics(rows,pro,flat,target_idx),
            'bom_target_match':slice_metrics(rows,pro,flat,[i for i in target_idx if rows[i]['scope']=='bom']),
            'pro_add_on':metric(rows,overlay,pro),'local_add_on':metric(rows,candidate_backfill(rows,baseline,flat),baseline),
            'historical':prices[name],
        }
    benchmark['current-pro-same-target'] = {'target_match':slice_metrics(rows,pro,pro,target_idx)}
    return benchmark,global_overlay


def improve_pro(rows, pro, local, gates, trace, threshold, style):
    proposal = [None]*len(rows)
    for i,f in enumerate(local):
        if f is None or pro[i] is not None or gates[i].get(f,0.)<threshold:
            continue
        reason = trace[i]['reason']
        if style=='resolve-duplicate' and reason=='DUPLICATE_TARGET' and trace[i]['proposed_field']==f:
            proposal[i] = f
        if style=='pro-hold-fallback' and (reason in ('HOLD','NON_MAPPING','NEEDS_TRANSFORM')
                                           or reason=='DUPLICATE_TARGET' and trace[i]['proposed_field']==f):
            proposal[i] = f
    return candidate_backfill(rows,pro,proposal)


def hybrids(rows,base,local,raw,pro,pro_fixed,g_risk):
    groups = split(rows)
    route = route_features(rows,local,raw)
    priority = sorted(zip(route,g_risk.predict([v[0] for v in route.values()]),strict=True),
                      key=lambda v:(-v[1],v[0]))
    meter = telemetry()
    options = {}
    for style in ('risk-pro','conflict-pro','bom-pro','risk-pro-and-local-verify'):
        eligible = [doc for doc,_ in priority if (style!='conflict-pro' or route[doc][3])
                    and (style!='bom-pro' or route[doc][4])]
        response = pro_fixed if style=='risk-pro-and-local-verify' else pro
        replay = {doc:{str(k):response[i] for k,i in enumerate(idx)} for doc,idx in groups.items()}
        for cap in CAPS:
            start = perf_counter()
            docs = eligible[:cap*len(groups)//100]
            choices = rewrite(rows,groups,local,replay,docs)
            score = metric(rows,choices,base)
            check_counts(score)
            options[f'{style}/{cap}'] = score | cost(docs,meter) | {
                'selected_documents':docs,'new_route_seconds':perf_counter()-start,
                'fully_correct_local_only_documents':locally_complete(rows,groups,local,set(docs))}
    return options


def evaluate():
    metadata = read_json(ART/'training.json')
    weight_path = ART/'verifier.joblib'
    if sha_file(weight_path)!=metadata['weights_sha256']:
        raise ValueError('Changed verifier weights')
    bundle = joblib.load(weight_path)
    old = archived_base()
    meta = joblib.load(PRIOR/'oof-meta-weights.joblib')
    start = perf_counter()
    g = final_rows()
    raw = original_scores(g,old)
    g_anchor = prior_local(g,raw,old,meta)
    design = features(g,raw)
    g_predict = predict(g,design,bundle)
    oof,models,diagnostics = calibrate(g,design,g_predict)
    selected,trials,policy = calibrate_policy(g,design,g_predict[0],oof,g_anchor)
    g_preds,_,_ = variants(g,design,g_predict[0],oof,g_anchor,policy)
    g_local = g_preds['hungarian'][policy['mode']]
    risk = fit_document_risk(g,g_local,raw)
    freeze = {'selected':selected,'route_policy':policy,'g_trials':trials,'calibration':diagnostics,
              'g_columns':len(g),'g_families':len({r['group'] for r in g})}
    calibration_seconds = perf_counter()-start
    store_new(ART/'g-policy.json',freeze)
    cal_file = ART/'calibrators.joblib'
    with cal_file.open('xb') as stream:
        joblib.dump({'calibrators':models,'risk':risk},stream,compress=3)
    print('Sealed G policy before reading H:',policy,flush=True)

    ledger = OUT/'study-billing.jsonl'
    ledger_sha = sha_file(ledger)
    panel,rows,h_feature = load_frozen_h()
    started = perf_counter()
    h_raw = original_scores(rows,old)
    base = prior_local(rows,h_raw,old,meta)
    if base!=read_json(PRIOR/'agreement/h-agreement-predictions.json')['predictions']['correct-and-add']:
        raise ValueError('Prior local anchor failed to reproduce')
    design = features(rows,h_raw)
    predicted = predict(rows,design,bundle)
    scores = apply_calibration(rows,design,predicted,models)
    inference_seconds = perf_counter()-started
    decisions = {'local-anchor':base}
    semantic_gates = {}
    statuses = {}
    selections_seconds = {}
    for label,spec in selected.items():
        started = perf_counter()
        proposals,gate,status = variants(rows,design,predicted[0],scores,base,spec,
                                         meta['relations'] if spec==policy else None)
        decisions.update({label+'/'+key:picks[spec['mode']] for key,picks in proposals.items()})
        semantic_gates[label] = gate
        selections_seconds[label] = perf_counter()-started
        if status:
            statuses[label] = dict(Counter(map(str,status)))
    policy_key = policy['verifier']+'/'+policy['mode']
    local = decisions[policy_key+'/hungarian']
    gate = semantic_gates[policy_key]
    picks,_,timing = existing(rows)
    rules = [x or y for x,y in zip(picks['exact'],picks['alias'],strict=True)]
    decisions.update({'exact-then-alias':rules,'rules-then-frozen-local':candidate_backfill(rows,rules,base)})
    pro,trace = full_archive(panel,rows)
    pro_reference = metric(rows,pro,base)
    if (pro_reference['correct'],wrong(pro_reference),pro_reference['hold'])!=(552,9,214):
        raise ValueError('Original Pro metrics failed to reproduce')
    pro_cases = [trace[i] | {'gold':row['gold'],'gold_sample':row['sample'][:4],
                             'local_recommendation':local[i],'local_candidates':gate[i],
                             'cause':hold_reason(trace[i],row)}
                 for i,row in enumerate(rows) if row['state']==DIRECT and pro[i] is None]
    gap = audit_gap(rows,base,local,gate,h_raw,policy['threshold'])
    careful = 'hard-hgb/correct'
    strict_gap = audit_gap(rows,base,decisions[careful+'/hungarian'],semantic_gates[careful],
                           h_raw,selected[careful]['threshold'])
    targets,_ = targeted_comparison(panel,rows,pro,base)
    decisions['pro-archive'] = pro
    for style in ('resolve-duplicate','pro-hold-fallback'):
        decisions[style] = improve_pro(rows,pro,local,gate,trace,policy['threshold'],style)
    pro_fixed = decisions['resolve-duplicate']
    route = hybrids(rows,base,local,h_raw,pro,pro_fixed,risk)
    comparison = {k:metric(rows,picks,base) for k,picks in decisions.items()}
    for m in comparison.values():
        check_counts(m)
    archived = read_json(PRIOR/'agreement/h-agreement-comparison.json')['routes']
    route.update({'prior-free-plus-pro-90':archived['correct-and-add/whole-table-75'],
                  'prior-pro-120':archived['correct-and-add/whole-table-100'],
                  'prior-free':archived['correct-and-add/whole-table-0']})
    if sha_file(ledger)!=ledger_sha:
        raise ValueError('Offline replay changed the ledger')
    report = {'h_sha256':H_SHA,'h_features_sha256':sha_file(h_feature),'policy_sha256':sha(freeze),
              'calibrators_sha256':sha_file(cal_file),'ledger_sha256':ledger_sha,
              'calibration_seconds':calibration_seconds,'inference_seconds':inference_seconds,
              'selection_seconds':selections_seconds,'rule_inference_seconds':timing.get('alias'),
              'local_policy':policy_key,'exact_solver_status':statuses,'policies':comparison,
              'prior_gap_stages':{reason:dict(Counter(x['new_failure_stage'] for x in gap if x['reason']==reason))
                                  for reason in sorted({x['reason'] for x in gap})},
              'strict_gap_stages':{reason:dict(Counter(x['new_failure_stage'] for x in strict_gap if x['reason']==reason))
                                    for reason in sorted({x['reason'] for x in strict_gap})},
              'pro_hold_causes':dict(Counter(x['cause'] for x in pro_cases)),
              'pro_hold_scopes':dict(Counter(x['scope'] for x in pro_cases)),
              'targeted_archive':targets,'routes':route,'frontier':frontier(route)}
    store_new(ART/'gap-91.json',gap)
    store_new(ART/'gap-91-hard-hgb.json',strict_gap)
    store_new(ART/'pro-hold-214.json',pro_cases)
    store_new(ART/'predictions.json',{'ids':[r['id'] for r in rows],'policies':decisions})
    store_new(ART/'comparison.json',report)
    print({k:(v['correct'],wrong(v),v['hold']) for k,v in comparison.items()},flush=True)


if __name__=='__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('train','evaluate'))
    action = parser.parse_args().action
    train_weights() if action=='train' else evaluate()

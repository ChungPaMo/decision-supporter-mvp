"""Learn local model selection and replay document routing on the unchanged H benchmark."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np
from sklearn.linear_model import Ridge
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from evaluate_mapping_fixed_h_neural import ART
from evaluate_mapping_low_cost_hybrid import BASE, apply_backfill, raw_replay, split
from evaluate_mapping_hybrid_v2 import keep_on_hold
from evaluate_mapping_solar_study import G_ROOT, LOCK, final_rows, independent_rows, read_frozen, sha_file
from evaluate_mapping_generalization_model import WEIGHTS
from mapping_classifier_corpus import DIRECT, UNKNOWN
from mapping_fixed_h_models import (NONE, NON_ROLE, ROLE_WORDS, decision_gate_features, doc_groups, estimates,
    gate_scores, joint_choice, learn, make_candidates, ranked_choice, train_decision_gate)
from mapping_generalization_model_rank import make_predictions
from mapping_hybrid_local import allowed, model_inputs, priority, probabilities, route_docs, summary
from mapping_research_data import sha
from mapping_research_features import CATALOG
from mapping_solar_study_budget import OUT, read_json, store_new


H_SHA = '62b6056bec61e81df8c655843d83e4edeb70684738db3cfbe1cbd7147b71b918'
CORE = ('Lee-training','Lee-extra-seed','A','B','C','D','E','F')
VOTES = ('alias','rapid','bm25','catboost','xgboost','lightgbm','hgb','lambdarank','ensemble')
LEVELS = (.10,.20,.30,.50,.70,1.)


def existing(rows):
    picks, scores,timing=model_inputs(rows)
    state=joblib.load(WEIGHTS)
    config=read_frozen(LOCK)['data']
    setting=config['options'][config['defaults']['xgboost']]
    picks['xgboost']=[a.primary for a in make_predictions(rows,scores,'xgboost',state['gates']['xgboost'],
                                                          setting['cut'],setting['mode'])]
    return picks,scores,timing


def rule_context(row):
    text=' '+row['header'].casefold()+' '
    if any(term in text for term in NON_ROLE):
        return None
    hits=[field for field,terms in ROLE_WORDS.items() if field in CATALOG[row['scope']] and allowed(row,field)
          and any(term in text for term in terms)]
    return hits[0] if len(hits)==1 else None


def measure(rows,assigns):
    good=sum(r['state']==DIRECT and f==r['gold'] for r,f in zip(rows,assigns,strict=True))
    wrong=sum(f is not None for f in assigns)-good
    return good,wrong


def tune(rows, values, grid, joint):
    for threshold in grid:
        picks=joint_choice(rows,values,threshold) if joint else [ranked_choice(v,threshold) for v in values.values()]
        good,bad=measure(rows,picks)
        yield {'threshold':threshold,'correct':good,'wrong':bad,'precision':good/(good+bad) if good+bad else 0}


def select_threshold(rows, values, grid, joint=False):
    trials=list(tune(rows,values,grid,joint))
    selected=max(trials,key=lambda t:(t['correct']-2*t['wrong'],t['precision'],t['correct']))
    reliable=[x for x in trials if x['precision']>=.98 and x['correct']>=20]
    return selected, max(reliable,key=lambda x:x['correct']) if reliable else None, trials


def choose(rows, scores, threshold, joint):
    if joint:
        return joint_choice(rows,scores,threshold)
    return [ranked_choice(scores[i],threshold) for i in range(len(rows))]


def learn_suite(train, dev):
    methods = {'column-point':(False,'point',False), 'context-point':(True,'point',False),
               'context-rank':(True,'rank',False), 'context-joint':(True,'rank',True)}
    train_sets = {flag:make_candidates(train,flag) for flag in (False,True)}
    check = {flag:make_candidates(dev,flag) for flag in (False,True)}
    models = {}
    rows = {}
    choices={}
    model_cache={}
    runtime = {}
    for name,(context,engine,joint) in methods.items():
        if (context,engine) not in model_cache:
            start=perf_counter()
            model_cache[context,engine]=learn(train,train_sets[context],engine)
            runtime[name]=perf_counter()-start
        model=model_cache[context,engine]
        signals=estimates(model,check[context])
        grid=(0,.05,.12,.25,.4,.55,.7) if engine=='point' else (0,.25,.5,1.,1.5,2.25,3.25)
        selected, strict, grid_results = select_threshold(dev,signals,grid,joint)
        models[name]=(model,context,joint,selected['threshold'])
        rows[name]={'balanced':selected,'strict':strict,'grid':grid_results}
        choices[name]=choose(dev,signals,selected['threshold'],joint)
    # Specialization changes training strata as well as the shared row features.
    bom_train=[row for row in train if row['scope']=='bom']
    bom_check=[row for row in dev if row['scope']=='bom']
    start=perf_counter()
    specialist=learn(bom_train,make_candidates(bom_train,True),'rank')
    runtime['bom-specialist']=perf_counter()-start
    signals=estimates(specialist,make_candidates(bom_check,True))
    selected,strict,grid_results=select_threshold(bom_check,signals,(0,.25,.5,1.,1.5,2.25,3.25),True)
    rows['bom-specialist']={'balanced':selected,'strict':strict,'grid':grid_results}
    selected_bom=iter(choose(bom_check,signals,selected['threshold'],True))
    choices['bom-specialist']=[next(selected_bom) if r['scope']=='bom' else choices['context-joint'][i]
                              for i,r in enumerate(dev)]
    return models,(specialist,selected['threshold']),rows,choices,runtime


def oof_gate(rows, options):
    ids = np.arange(len(rows))
    groups = [r['group'] for r in rows]
    result = {i:{NONE:0.} for i in ids}
    checks = []
    for train,test in GroupKFold(5).split(ids,groups=groups):
        allowed=set(train)
        held=set(test)
        assert not ({groups[i] for i in train}&{groups[i] for i in test})
        model=train_decision_gate(rows,[p for p in options if p[0] in allowed])
        predicted=gate_scores(len(rows),model,[p for p in options if p[0] in held])
        result.update({i:predicted[i] for i in test})
        checks.append({'train':len(train),'validation':len(test),'held_out_families':len({groups[i] for i in test})})
    return result,checks,train_decision_gate(rows,options)


def doc_features(rows, choices, votes, signals):
    records=[]
    for key,indices in doc_groups(rows).items():
        uncertainty=[1-signals[i].get(choices[i],0.) if choices[i] else 1. for i in indices]
        disagreements=[len({p[i] for p in votes.values() if p[i]})>1 for i in indices]
        metrics=[len(indices),float(rows[indices[0]]['scope']=='bom'),
                 sum(choices[i] is None for i in indices)/len(indices),float(np.mean(uncertainty)),
                 float(np.mean(disagreements)),sum(disagreements),min(uncertainty)]
        records.append((key,indices,metrics))
    return records


def training():
    ART.mkdir(parents=True,exist_ok=True)
    source=joblib.load(G_ROOT/'development-data.joblib')
    core=[row|{'id':key+'/'+row['id']} for key in CORE for row in source[key]
          if row.get('header') and row['scope'] in CATALOG and row['state']!=UNKNOWN]
    dev=final_rows()
    candidates,routing,details,learned,fit_seconds=learn_suite(core,dev)
    votes,_,_=existing(dev)
    votes={k:votes[k] for k in VOTES} | learned
    general,context,_,_=candidates['context-point']
    prob=estimates(general,make_candidates(dev,context))
    selector=decision_gate_features(dev,votes,prob)
    start=perf_counter()
    oof,folds,gate=oof_gate(dev,selector)
    fit_seconds['selection-gate-and-cv']=perf_counter()-start
    grid=(.15,.30,.45,.55,.65,.75,.85,.92,.97,.99)
    best,precision,options=select_threshold(dev,oof,grid,True)
    best_ind,_,_=select_threshold(dev,oof,grid)
    calibrated=choose(dev,oof,best['threshold'],True)
    metrics={key:measure(dev,value) for key,value in votes.items()}
    metrics['local-gate']=measure(dev,calibrated)
    risk_rows=doc_features(dev,calibrated,votes,oof)
    scores=[sum((dev[i]['state']==DIRECT and (calibrated[i]!=dev[i]['gold'])) or
                (dev[i]['state']!=DIRECT and calibrated[i] is not None)
                for i in indexes)/len(indexes) for _,indexes,_ in risk_rows]
    doc_model=make_pipeline(StandardScaler(),Ridge(alpha=4.)).fit([f for _,_,f in risk_rows],scores)
    state={'candidates':candidates,'bom':routing,'gate':gate,'gate_joint':best['threshold'],
           'gate_independent':best_ind['threshold'],'gate_strict':precision['threshold'] if precision else None,
           'document_risk':doc_model,'dev_vote_names':list(votes),'dev_metrics':metrics}
    target=ART/'new-local-models.joblib'
    with target.open('xb') as stream:
        joblib.dump(state,stream,compress=3)
    record={'fit_rows':len(core),'bom_rows':sum(r['scope']=='bom' for r in core),'g_rows':len(dev),
            'method_trials':details,'outer_folds':folds,'gate_threshold_trials':options,'gate_chosen':best,
            'gate_strict':precision,'g_oof_metrics':metrics,'training_seconds':fit_seconds,
            'weights_sha256':sha_file(target),'weights_size':target.stat().st_size}
    store_new(ART/'training.json',record)
    print(record['fit_rows'],record['bom_rows'],metrics,record['gate_chosen'],record['gate_strict'],flush=True)


def evaluate_locals(rows,state):
    models,ranks,elapsed=existing(rows)
    votes={name:models[name] for name in VOTES}
    context_scores={}
    for name,(model,flag,joint,threshold) in state['candidates'].items():
        start=perf_counter()
        candidate=make_candidates(rows,flag)
        scores=estimates(model,candidate)
        context_scores[name]=scores
        votes[name]=choose(rows,scores,threshold,joint)
        elapsed[name]=perf_counter()-start
    idx=[i for i,row in enumerate(rows) if row['scope']=='bom']
    subset=[rows[i] for i in idx]
    specialist,cut=state['bom']
    start=perf_counter()
    spec=estimates(specialist,make_candidates(subset,True))
    by_bom=dict(zip(idx,choose(subset,spec,cut,True),strict=True))
    votes['bom-specialist']=[by_bom.get(i,field) for i,field in enumerate(votes['context-joint'])]
    elapsed['bom-specialist']=perf_counter()-start+elapsed['context-joint']
    if list(votes)!=state['dev_vote_names']:
        raise ValueError('Changed model vocabulary')
    start=perf_counter()
    options=decision_gate_features(rows,votes,context_scores['context-point'])
    signals=gate_scores(len(rows),state['gate'],options)
    gate=choose(rows,signals,state['gate_joint'],True)
    elapsed['local-gate']=perf_counter()-start+sum(elapsed[k] for k in ('column-point','context-point',
       'context-rank','bom-specialist','catboost','xgboost','lightgbm','hgb','lambdarank'))
    predictions=models | votes | {'local-gate':gate,
                   'local-gate-column':choose(rows,signals,state['gate_independent'],False),
                   'business-rule':[rule_context(r) for r in rows]}
    if state['gate_strict'] is not None:
        predictions['local-gate-strict']=choose(rows,signals,state['gate_strict'],True)
    return predictions,ranks,elapsed,votes,signals


def complement(rows,predictions,ranks):
    results=Counter()
    examples=[]
    picks=Counter()
    baseline=predictions[BASE]
    for i,row in enumerate(rows):
        if row['state']!=DIRECT:
            continue
        winners=[k for k,value in predictions.items() if value[i]==row['gold']]
        disagreements={p[i] for p in predictions.values() if p[i] is not None}
        results['all_models_correct']+=len(winners)==len(predictions)
        results['all_learned_models_correct']+=all(
            name in winners for name in predictions if name not in ('alias','rapid','bm25','exact'))
        results['positive_models_all_correct']+=bool(winners) and all(
            p[i]==row['gold'] for p in predictions.values() if p[i] is not None)
        results['only_one_correct']+=len(winners)==1
        results['oracle_at_least_one_correct']+=bool(winners)
        results['none_correct']+=not winners
        results['conflicting_assigned_fields']+=len(disagreements)>1
        cat=ranks[row['id']].get('catboost',[])
        ranked=[c['field'] for c,_ in sorted(zip(row['candidates'],cat),key=lambda x:x[1],reverse=True)]
        results['catboost_hold_gold_in_raw_candidates']+=baseline[i] is None and row['gold'] in ranked
        results['catboost_hold_gold_is_top1']+=baseline[i] is None and ranked[:1]==[row['gold']]
        results['gold_format_incompatible']+=not allowed(row,row['gold'])
        if len(winners)==1:
            picks[winners[0]]+=1
        examples.append({'id':row['id'],'scope':row['scope'],'gold':row['gold'],
                         'hits':winners,'conflict':sorted(disagreements),'catboost_top':ranked[:3]})
    return {'counts':dict(results),'exclusive_hits':dict(picks),'by_column':examples}


def metric(rows, predictions, baseline):
    report=summary(rows,predictions,baseline)
    fully=0
    for indexes in doc_groups(rows).values():
        fully+=all((predictions[i]==rows[i]['gold'] if rows[i]['state']==DIRECT else predictions[i] is None)
                  for i in indexes)
    return report | {'fully_correct_documents':fully}


def locally_complete(rows, groups, choices, routed):
    return sum(all((choices[i]==rows[i]['gold'] if rows[i]['state']==DIRECT else choices[i] is None)
                   for i in indexes) for name,indexes in groups.items() if name not in routed)


def rewrite(rows, group, local, pro, selected):
    result=list(local)
    for name in selected:
        for pos,i in enumerate(group[name]):
            result[i]=pro.get(name,{}).get(str(pos))
    return result


def telemetry():
    plan=read_json(OUT/'independent-h-request-plan.json')
    on_wire={r['request_sha256']:r['document'] for r in plan['requests'] if r['method']=='pro-D'}
    rows=(OUT/'study-billing.jsonl').read_bytes().splitlines()
    from contracts.mapping_review import strict_json
    meter={}
    for item in map(strict_json,rows):
        key=item['request_sha256']
        if key in on_wire and item['state']=='RECEIVED':
            meter[on_wire[key]]=item
    if len(meter)!=120:
        raise ValueError('Incomplete Pro metering')
    return meter


def cost(docs,meter):
    selected=[meter[doc] for doc in docs]
    summed=lambda key:sum(m[key] for m in selected)
    amount=sum(Decimal(m['calculated_usd']) for m in selected)
    rate=sum(Decimal(m['published_rate_estimate_usd']) for m in selected)
    return {'documents':len(docs),'api_document_ratio':len(docs)/120,'no_api_document_ratio':1-len(docs)/120,
            'historical_cache_reused_requests':len(selected),'new_calls':0,'input_tokens':summed('input_tokens'),
            'output_tokens':summed('output_tokens'),'cached_tokens':summed('cached_tokens'),
            'observed_provider_seconds_sum':summed('ms')/1000, 'new_cost_usd':'0',
            'historical_tokens_calculated_usd':str(amount),'published_rate_equivalent_usd':str(rate)}


def table_experiments(rows, local, votes, signals, risk_model, pro):
    groups=split(rows)
    sizes=doc_features(rows,local,votes,signals)
    doc_risk=dict(zip((k for k,_,_ in sizes),risk_model.predict([f for _,_,f in sizes]),strict=True))
    conflicts={k:f[5] for k,_,f in sizes}
    bom={name for name,indices in groups.items() if rows[indices[0]]['scope']=='bom'}
    meter=telemetry()
    results={}
    for label,rank in [('learned-document',sorted(groups,key=lambda d:(-doc_risk[d],d))),
                       ('bom-document',sorted(bom,key=lambda d:(-doc_risk[d],d))),
                       ('conflict-document',sorted((d for d in groups if conflicts[d]>0),
                                                    key=lambda d:(-conflicts[d],-doc_risk[d],d)))]:
        for cap in LEVELS:
            n=int(len(groups)*cap+.5)
            docs=rank[:n]
            result=rewrite(rows,groups,local,pro,docs)
            fully=locally_complete(rows,groups,local,set(docs))
            measurement=cost(docs,meter)|{'fully_correct_local_only_documents':fully}
            results[f'{label}-{cap:.0%}']=metric(rows,result,local)|measurement
            if label=='learned-document':
                broad={k:groups[k] for k in docs}
                retained=keep_on_hold(rows,groups,broad,[(f,False,False,0.) for f in local],pro,baseline=local)
                results[f'learned-document-merge-{cap:.0%}']=metric(rows,retained['choices'],local)|measurement
    return results,doc_risk


def targeted_history(rows):
    prior_cache=OUT/'low-cost-hybrid'
    plan=read_json(prior_cache/'live-plan-H-v2.json')
    latest=read_json(prior_cache/'h-v2.json')['methods']['relationship']
    mapped=latest['choices']
    prior_local=read_json(prior_cache/'h-live.json')['methods']['local']['choices']
    from contracts.mapping_review import strict_json
    traced={r['request_sha256']:r['document'] for r in plan['requests'] if r['style']=='relationship'}
    events={traced[e['request_sha256']]:e for e in map(strict_json,(OUT/'study-billing.jsonl').read_bytes().splitlines())
            if e['request_sha256'] in traced and e['state']=='RECEIVED'}
    # Archived metrics describe the original validated merge, without splicing it into newly held fields.
    return metric(rows,mapped,prior_local)|cost(list(events),events)


def evaluate():
    state=joblib.load(ART/'new-local-models.joblib')
    train=read_json(ART/'training.json')
    if sha_file(ART/'new-local-models.joblib')!=train['weights_sha256']:
        raise ValueError('New model hash changed')
    h,rows,features=independent_rows()
    if h['sha256']!=H_SHA:
        raise ValueError('H changed')
    picks,ranks,elapsed,votes,signals=evaluate_locals(rows,state)
    archived=dict(picks)
    for model in ('e5','bge','cross'):
        frozen=read_json(ART/(model+'-predictions.json'))
        if frozen['panel']!=H_SHA or frozen['column_ids']!=[r['id'] for r in rows]:
            raise ValueError('Neural rows changed')
        archived[model]=frozen['predictions']
        elapsed[model]=frozen['elapsed_seconds']
    controls={k:archived[k] for k in (*VOTES,'e5','bge','cross','exact')}
    diagnostics=complement(rows,controls,ranks)
    augmented=complement(rows,archived,ranks)
    replay, audit, body_hashes=raw_replay(h,rows)
    pro=replay['pro-D']
    meter=telemetry()
    groups=split(rows)
    base=picks[BASE]
    regression=metric(rows,base,base)
    if (regression['correct'],regression['hold'],len(audit))!=(319,433,223):
        raise ValueError('Published H values no longer reproduce')
    models={name:metric(rows,out,base) for name,out in archived.items()}
    g=final_rows()
    g_picks,_,_,_,_=evaluate_locals(g,state)
    race=('bom-specialist','column-point','context-point','context-rank','context-joint',
          'catboost','xgboost','lightgbm','hgb','lambdarank')
    scope_policy={}
    for scope in ('bom','inventory'):
        indices=[i for i,r in enumerate(g) if r['scope']==scope]
        def value(name):
            good,bad=measure([g[i] for i in indices],[g_picks[name][i] for i in indices])
            return good-2*bad,good
        scope_policy[scope]=max(race,key=value)
    scoped=[picks[scope_policy[r['scope']]][i] for i,r in enumerate(rows)]
    models['scope-selected']=metric(rows,scoped,base)
    best_name = max(('local-gate','bom-specialist','catboost','context-joint','context-rank',
                     'context-point','column-point','xgboost','lightgbm','hgb','lambdarank','ensemble'),
                    key=lambda key:state['dev_metrics'][key][0]-2*state['dev_metrics'][key][1])
    routes,risk=table_experiments(rows,picks[best_name],votes,signals,state['document_risk'],pro)
    for cap in (.05,.10,.20,.30,.50):
        learned=joblib.load(OUT/'low-cost-hybrid/routing-gate.joblib')
        probs=probabilities(learned,rows,picks,ranks)
        info=list(priority(rows,picks,probs,BASE))
        selected=route_docs(rows,info,cap)
        m=apply_backfill(rows,groups,selected,info,pro,baseline=base)
        m.pop('choices')
        routes[f'previous-column-{cap:.0%}']=m|cost(list(selected),meter)|{
            'fully_correct_local_only_documents':locally_complete(rows,groups,base,set(selected))}
    routes['previous-live-targeted-H']=targeted_history(rows)
    routes['pro-whole']=metric(rows,rewrite(rows,groups,base,pro,groups),base)|cost(list(groups),meter)
    local_chosen=picks[best_name]
    review,occupied = [],Counter()
    for item in audit:
        if item['expected'] is None or item['expected']!=item['candidate'] or item['final'] is not None:
            continue
        indexes=groups[item['document']]
        matches=[i for i in indexes if rows[i]['header']==item['header']]
        if len(matches)!=1:
            raise ValueError('The archived source header cannot be identified uniquely')
        i=matches[0]
        candidate=item['candidate']
        corroborated=[rows[ix]['header'] for ix in indexes if local_chosen[ix]==candidate]
        outcome='registration-format' if not allowed(rows[i],candidate) else 'multiple-claims'
        occupied[outcome]+=1
        review.append(item|{'registration_guard':rows[i]['guard'].get(candidate),
                            'local_support':corroborated,'review_category':outcome,
                            'unique_local_corroboration':corroborated==[rows[i]['header']],
                            'review_only':True})
    if len(review)!=22:
        raise ValueError('Published rejection count did not reproduce')
    store_new(ART/'pro-rejected-correct-22.json',review)
    store_new(ART/'local-column-complement.json',{'existing':diagnostics,'including_new':augmented})
    locked={'h':H_SHA,'features':sha_file(features),'responses':body_hashes,'local_models':train['weights_sha256'],
            'sources':{p:sha_file(Path(p)) for p in ('scripts/mapping_fixed_h_models.py','scripts/evaluate_mapping_fixed_h.py',
                       'scripts/evaluate_mapping_fixed_h_neural.py','contracts/mapping_review.py')}}
    record={'h':locked|{'sha256':sha(locked)},'models':models,'h_local_seconds':elapsed,'chosen_local_on_g':best_name,
            'scope_selected_on_g':scope_policy,
            'routes':routes,'risk_by_document':risk,'original_correct_review_status':dict(occupied)}
    store_new(ART/'h-comparison.json',record)
    print({name:(r['correct'],r['recommendations']-r['correct'],r['hold']) for name,r in models.items()})
    print('complement',diagnostics['counts'],diagnostics['exclusive_hits'])
    print('chosen on G',best_name,'rejections',dict(occupied))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('train','evaluate'))
    if parser.parse_args().action=='train':
        training()
    else:
        evaluate()

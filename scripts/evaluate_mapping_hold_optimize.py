"""Compare blocked, calibrated and learned HOLD recovery on fixed workbook cohorts."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from app.ingest.parsing import Cell
from app.ingest.validation import parse_qty
from evaluate_mapping_hold_reset import (aggregate, independent_columns, learned_options, original_columns,
                                        panel_columns, read_frozen, read_json, verify_inputs)
from evaluate_mapping_hold_resume import prior_model
from evaluate_mapping_research import write
from mapping_classifier_corpus import DIRECT, NON, TRANSFORM, UNKNOWN
from mapping_generalization_data import freeze
from mapping_hold_reset_data import make_panel
from mapping_hold_resume_confirmation import LOCK, MANIFEST, panel as panel_d, refine, sha_file
from mapping_hold_resume_data import OUT as PREVIOUS, frozen_panel as panel_c
from mapping_hold_resume_policy import header, table_groups
from mapping_hold_optimize_data import OUT, final_panel, prepare
from mapping_hold_optimize_policy import MODELS, adjusted, block_role, native_fields, ranking_evidence, roles, scores_for, semantic_unit
from mapping_training_common import NONE, RunClock


LOCKED = OUT/'policy-lock.json'
SOURCE = ('evaluate_mapping_hold_optimize.py','mapping_hold_optimize_data.py','mapping_hold_optimize_policy.py')
MIN_COUNT = 6


def prior_lock():
    lock = read_frozen(LOCK)
    script = Path(__file__).with_name('mapping_hold_resume_confirmation.py')
    from hashlib import sha256
    digest = sha256(script.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
    if digest != lock['data']['script'] or sha_file(PREVIOUS/'confirmation-features.joblib') != lock['data']['features']:
        raise ValueError('Previously frozen program or features changed')
    return lock


def old_predictions(cases, previous):
    name, recovery = prior_model()
    return refine(cases, name, recovery)[previous['data']['selected']]


def development_folds():
    original, seed_train = original_columns()
    a = independent_columns()
    b = independent_columns('validation')
    c = panel_columns(panel_c()['data'],joblib.load(PREVIOUS/'challenge-features.joblib'),'retired-c')
    d = panel_columns(panel_d()['data'],joblib.load(PREVIOUS/'confirmation-features.joblib'),'retired-d')
    return {'original': original, 'A': a, 'B': b, 'C': c, 'D': d}, seed_train


def records(cases, previous):
    old, details = old_predictions(cases, previous)
    groups = table_groups(cases)
    result = []
    for c, decision, detail in zip(cases, old, details, strict=True):
        item = {'old':decision, 'detail':detail, 'candidates':[], 'semantic': detail.get('semantic_only'), 'veto':None,
                'role_headers':[]}
        if c.record is not None:
            peers = groups[c.identifier.rsplit(':',1)[0]]
            item['role_headers'] = [header(peer) for peer in peers if peer is not c]
            hints = roles(c, peers)
            item['semantic'] = semantic_unit(c, peers, hints) or item['semantic']
            if decision.primary:
                item['veto'] = block_role(c,decision.primary,peers)
            for f in native_fields(c):
                veto = block_role(c,f,peers)
                item['candidates'].append({'field':f, 'role':hints.get(f),'veto':veto,
                                           'native_guard':c.record['guard'][c.record['fields'].index(f)],
                                           'features':scores_for(c,f,hints.get(f),decision,veto)})
            ranking_evidence(c,item['candidates'])
        result.append(item)
    return result


def snapshot(previous):
    verify_inputs()
    root = Path('.artifacts/mapping-research')
    sources = [Path(__file__).with_name('mapping_hold_resume_confirmation.py'),
               Path(__file__).with_name('mapping_hold_resume_policy.py'), Path(__file__).with_name('mapping_hold_resume_data.py'),
               Path(__file__).with_name('evaluate_mapping_hold_resume.py'), Path(__file__).with_name('evaluate_mapping_hold_reset.py')]
    sources.extend((LOCK,MANIFEST,PREVIOUS/'confirmation-results.json',PREVIOUS/'confirmation-error-audit.json',
                    PREVIOUS/'confirmation-features.joblib',PREVIOUS/'frozen-policy-v2.json',
                    root/'hold-redefinition/transfer-policy.json',root/'hold-redefinition/hgb-compact.joblib',
                    root/'hold-redefinition/validation-panel.json',root/'hold-redefinition/validation-features.joblib',
                    root/'classifier-corpus/scored.joblib',root/'classifier-corpus/original-catalog.json'))
    sources.extend(sorted((PREVIOUS/'confirmation-workbooks').glob('*.xlsx')))
    info = {str(f.as_posix() if not f.is_absolute() else Path('scripts')/f.name):sha_file(f) for f in sources}
    print('Previous SHA',freeze({'policy_sha256':previous['sha256'],'files':info},OUT/'baseline-snapshot.json'),flush=True)


def fit(cases, items):
    features, labels, weights = [],[],[]
    hard = 0
    for c,item in zip(cases,items,strict=True):
        if c.state == UNKNOWN:
            continue
        old = item['old']
        for candidate in item['candidates']:
            field = candidate['field']
            correct = c.state == DIRECT and field == c.field
            difficult = not correct and (candidate['veto'] or field in old.review[:2] or candidate['role'])
            hard += bool(difficult)
            weight = 1. if old.primary else 1.35
            features.append(candidate['features'])
            labels.append(correct)
            weights.append(weight*1.8 if difficult else weight)
    x,y,w = np.asarray(features), np.asarray(labels), np.asarray(weights)
    setups = {'logistic':make_pipeline(StandardScaler(), LogisticRegression(C=.5,class_weight='balanced',max_iter=350)),
              'hgb-shallow':HistGradientBoostingClassifier(max_iter=70,max_leaf_nodes=7,min_samples_leaf=18,l2_regularization=4.,class_weight='balanced',random_state=20261126),
              'hgb-deep':HistGradientBoostingClassifier(max_iter=120,max_leaf_nodes=15,min_samples_leaf=12,l2_regularization=2.,class_weight='balanced',random_state=20261126)}
    study = {'source_columns':len(cases),'pairs':len(y),'positive':int(y.sum()),'hard_negative':hard,'models':{}}
    for name,model in setups.items():
        clock = RunClock()
        if name == 'logistic':
            model.fit(x,y,logisticregression__sample_weight=w)
        else:
            model.fit(x,y,sample_weight=w)
        path = OUT/(name+'.joblib')
        joblib.dump(model,path,compress=3)
        study['models'][name] = {'sha256':sha_file(path),**clock.finish()}
    write(OUT/'training.json',study)
    return setups,study


def attach_scores(items, models):
    pairs = [candidate for item in items for candidate in item['candidates']]
    if not pairs:
        return
    x = np.asarray([candidate['features'] for candidate in pairs])
    for name,model in models.items():
        for candidate,value in zip(pairs,model.predict_proba(x)[:,1],strict=True):
            candidate[name] = float(value)
    if len(models) > 1:
        for candidate in pairs:
            candidate['ensemble'] = float(np.mean([candidate[key] for key in models]))


def nominees(item):
    return [c for c in item['candidates'] if not c['veto'] and can_promote(c,item)]


def can_promote(candidate,item):
    if candidate['native_guard']!='LOCALE_NEEDS_CONFIRMATION':
        return True
    values = item.get('source_samples',[])
    if len(values)<4:
        return False
    scale = 6 if candidate['field'] in ('qty_per','scrap_rate') else 4
    return all(kind=='number' and parse_qty(Cell(str(value),'number'),scale=scale)[0] is not None
               for value,kind in values)


def select_best(options, key, *, role=False):
    if not options:
        return None,0.
    rank = (lambda v: v[key] + (v['role'].strength/10 if v['role'] else 0)) if role else (lambda v: v[key])
    pairs = sorted(options,key=lambda v:(rank(v),v['support']),reverse=True)
    return pairs[0], float(rank(pairs[0])-rank(pairs[1])) if len(pairs)>1 else 1.


def calibration(cases, items):
    diagnostics = defaultdict(list)
    for c,item in zip(cases,items,strict=True):
        if c.state == UNKNOWN:
            continue
        typed = [o for o in nominees(item) if o['role'] and o['role'].strength >= 3 and o['field'] in item['old'].review]
        winner,gap = select_best(typed, 'relative', role=True)
        if winner and gap >= .06:
            record = (winner['relative'], c.state == DIRECT and c.field == winner['field'])
            diagnostics['scope:'+c.scope].append(record)
            diagnostics['field:'+c.scope+':'+winner['field']].append(record)
    results = {}
    for key, candidates in diagnostics.items():
        eligible = []
        for cut in (-.70,-.45,-.30,-.15,0.,.15,.30):
            yes = [hit for score,hit in candidates if score>=cut]
            if len(yes)>=MIN_COUNT:
                accuracy = sum(yes)/len(yes)
                if accuracy>=.95:
                    eligible.append((len(yes),accuracy,cut))
        if eligible:
            count,accuracy,value = max(eligible)
            results[key] = {'cut':value,'accepted':count,'accuracy':accuracy,'cases':len(candidates)}
    return results


def choose(item, scope, config, cuts):
    old = item['old']
    mode = config['kind']
    if mode == 'baseline':
        return old,item['detail'].get('semantic_only')
    meaning = item['semantic']
    if old.primary:
        return (adjusted(old,None,item['veto']) if item['veto'] else old),meaning
    options = nominees(item)
    if mode == 'role' or mode == 'blend':
        typed = [c for c in options if c['role'] and c['role'].strength >= config['min_role']
                 and (c['field'] in old.review or c['role'].strength >= config['expand'])]
        if typed:
            rank = sorted(typed,key=lambda c:(c['role'].strength,c['relative'],c['support']),reverse=True)
            first = rank[0]
            if len(rank)==1 or first['role'].strength>rank[1]['role'].strength or first['relative']-rank[1]['relative'] >= .10:
                return adjusted(old,first['field'],first['role'].why),meaning
    if mode.startswith('relative'):
        typed = [c for c in options if c['role'] and c['role'].strength>=3 and c['field'] in old.review]
        first,gap = select_best(typed,'relative',role=True)
        if first and gap >= .06:
            key = 'field:'+scope+':'+first['field'] if mode.endswith('field') else 'scope:'+scope
            if key in cuts and first['relative'] >= cuts[key]['cut']:
                return adjusted(old,first['field'],key),meaning
    if mode in ('learned','blend'):
        candidates = [c for c in options if c['field'] in old.review
                      and (c['role'] or (config['allow_weak'] and c['support']>=2))]
        score = config['score']
        first,gap = select_best(candidates,score)
        if first and first[score]>=config['threshold'] and gap>=config['margin']:
            return adjusted(old,first['field'],'calibrated-'+score),meaning
    return old,meaning


def semantic_reference(c, item):
    if c.state == DIRECT:
        return c.field
    return 'unit' if c.state == TRANSFORM and item.get('annotation') == 'linear_unit' else None


def metrics(cases,items,decisions,meanings):
    values = aggregate(cases,decisions)
    counts = Counter()
    for c,item,pred,semantic in zip(cases,items,decisions,meanings,strict=True):
        old = item['old']
        counts['retained'] += c.state == DIRECT and old.primary == pred.primary == c.field
        counts['lost'] += c.state == DIRECT and old.primary == c.field and pred.primary != c.field
        counts['recovered'] += c.state == DIRECT and old.primary is None and pred.primary == c.field
        counts['new_errors'] += pred.primary is not None and pred.primary != old.primary and pred.primary != c.field
        counts['old_errors_cleared'] += old.primary is not None and old.primary != c.field and pred.primary is None
        candidate = semantic_reference(c,item)
        if candidate is not None:
            counts['semantic_gold'] += 1
            counts['semantic_correct'] += (pred.primary or semantic)==candidate
            is_native = any(o['field']==candidate and can_promote(o,item) for o in item['candidates'])
            counts['native_gold'] += is_native
            counts['contract_blocked_gold'] += not is_native
            counts['direct_native_correct'] += is_native and pred.primary == candidate
            counts['excess_hold_native'] += c.state == DIRECT and is_native and pred.primary is None
            counts['semantic_only_correct'] += pred.primary is None and semantic == candidate
        counts['transform_required'] += c.state == TRANSFORM
        counts['review_uncertain_gold'] += c.state == UNKNOWN
    values.update({k:counts[k] for k in ('retained','lost','recovered','new_errors','old_errors_cleared','semantic_gold',
                   'semantic_correct','native_gold','contract_blocked_gold','direct_native_correct','excess_hold_native',
                   'semantic_only_correct','transform_required','review_uncertain_gold')})
    values['normal_hold_rate'] = values['normal_hold']/values['non_match'] if values['non_match'] else None
    values['semantic_rate'] = counts['semantic_correct']/counts['semantic_gold'] if counts['semantic_gold'] else None
    values['direct_native_rate'] = counts['direct_native_correct']/counts['semantic_gold'] if counts['semantic_gold'] else None
    values['native_coverage'] = counts['native_gold']/counts['semantic_gold'] if counts['semantic_gold'] else None
    return values


def measured(cases,items,option,cuts):
    decisions,meaning = zip(*(choose(item,c.scope,option,cuts) for c,item in zip(cases,items,strict=True)),strict=True)
    return metrics(cases,items,decisions,meaning),decisions,meaning


def configurations():
    methods = {'prior':{'kind':'baseline'},'role-veto':{'kind':'veto'},'field-threshold':{'kind':'relative-field'},
               'scope-threshold':{'kind':'relative-scope'}}
    for threshold in (5,6,7):
        for expanded in (5,7,9):
            methods[f'role-{threshold}-{expanded}'] = {'kind':'role','min_role':threshold,'expand':expanded}
    for score in ('logistic','hgb-shallow','hgb-deep','ensemble'):
        for t in (.62,.74,.85,.92):
            for margin in (.04,.12):
                methods[f'{score}-{t}-{margin}'] = {'kind':'learned','score':score,'threshold':t,'margin':margin,'allow_weak':True}
                methods[f'blend-{score}-{t}-{margin}'] = {'kind':'blend','min_role':6,'expand':7,'score':score,
                                                          'threshold':t,'margin':margin,'allow_weak':True}
    return methods


def rendered(c,item,chosen=None,semantic=None):
    return {'id':c.identifier,'file':c.file,'scope':c.scope,'sheet':c.record['sheet'],'column':c.physical,
            'header':header(c),'surrounding_columns':item['role_headers'],'sample':c.record['aligned'][:8],
            'gold':c.field,'gold_kind':c.state,'before':item['old'].primary,'after':chosen.primary if chosen else None,
            'semantic_candidate':semantic,'raw':item['old'].raw,'review':item['old'].review,'veto':item['veto'],
            'legacy_evidence':item['detail'],'guard':dict(zip(c.record['fields'],c.record['guard'],strict=True)),
            'candidate_evidence':[{k:(v.__dict__ if k=='role' and v else v) for k,v in o.items() if k!='features'}
                                  for o in item['candidates']]}


def attach_truth(items,cases,panel):
    refs = {(d['family']+':'+str(g['col'])):(g,v) for d in panel for g,v in zip(d['gold'],d['view']['columns'],strict=True)}
    for item,c in zip(items,cases,strict=True):
        if c.identifier in refs:
            gold,observed = refs[c.identifier]
            item['annotation'] = gold['role']
            item['types'] = observed['types']
            item['source_samples'] = [(value,kind) for value,kind in zip(observed['values'],observed['types'],strict=True)
                                      if value is not None and str(value).strip()]


def audit_d(cases,items):
    _,model = prior_model()
    hgb = learned_options(cases,{'hgb':model})['hgb']
    failures = []
    for c,item,learned in zip(cases,items,hgb,strict=True):
        old = item['old']
        if (c.state!=DIRECT or old.primary) and (old.primary is None or old.primary==c.field):
            continue
        row = rendered(c,item)
        row['observed_data_types'] = item['types'][:8]
        row['previous_hgb_probabilities'] = dict(learned)
        row['native_eligible'] = any(o['field']==c.field and can_promote(o,item) for o in item['candidates'])
        row['model_ranks_and_scores'] = {}
        for key in MODELS:
            r = c.scores[key]
            ranking = np.argsort(-r,kind='stable')
            row['model_ranks_and_scores'][key] = [{'rank':i+1,'field':c.record['fields'][k],'score':float(r[k])}
                                                  for i,k in enumerate(ranking)]
        if old.primary:
            reason = item['veto'] or 'wrong-role-approved-by-research-policy'
        elif not row['native_eligible']:
            reason = 'native-registration-guard'
        elif c.field not in old.review:
            reason = 'outside-reviewed-five'
        else:
            reason = 'legacy-role-not-supported'
        row['first_blocker'] = reason
        failures.append(row)
    assert sum(x['before'] is None for x in failures)==17 and sum(x['before'] is not None for x in failures)==5
    write(OUT/'d-all-22-errors.json',failures)
    return Counter(row['first_blocker'] for row in failures)


def policy_selection(folds,trials):
    registry = {name:result['D'] for name,result in trials.items()
                if all(result[fold]['lost']==0 and result[fold]['wrong_total']<=trials['prior'][fold]['wrong_total']
                       and result[fold]['normal_hold']>=trials['prior'][fold]['normal_hold']
                       for fold in folds)}
    verified = {name:m for name,m in registry.items() if m['precision'] is not None and m['precision']>=.95}
    options = verified or registry
    return max(options,key=lambda key:(options[key]['correct'],-options[key]['excess_hold'],options[key]['precision'],
                                       -options[key]['new_errors'], config_preference(key)))


def config_preference(name):
    return 2 if name.startswith('role') else (0 if name.startswith('blend') else 1)


def development():
    previous = prior_lock()
    previous_panel = panel_d()
    new_panel = final_panel()
    snapshot(previous)
    folds,extra = development_folds()
    rows = {name:records(cases,previous) for name,cases in folds.items()}
    for name,source in (('A',make_panel()),('B',make_panel('validation')),('C',panel_c()['data']),('D',previous_panel['data'])):
        attach_truth(rows[name],folds[name],source)
    for name,expected in (('original',(283,0,0)),('B',(70,0,5)),('D',(65,5,17))):
        base = aggregate(folds[name],[r['old'] for r in rows[name]])
        if tuple(base[k] for k in ('correct','wrong_total','excess_hold'))!=expected:
            raise ValueError('Archived baseline changed: '+name)
    replay = {name:{c.identifier:{'recommended':item['old'].primary,'review':item['old'].review,
                                'raw':item['old'].raw,'semantic_only':item['detail'].get('semantic_only')}
                    for c,item in zip(cases,rows[name],strict=True)} for name,cases in folds.items()}
    freeze(replay,OUT/'baseline-replay.json')
    print('Prior D audit',audit_d(folds['D'],rows['D']),flush=True)
    lee = [(c,r) for c,r in zip(folds['original'],rows['original'],strict=True) if c.partition=='train']
    lee.extend(zip(extra,records(extra,previous),strict=True))
    lee.extend(zip(folds['A'],rows['A'],strict=True))
    lee.extend(zip(folds['B'],rows['B'],strict=True))
    training,inputs = zip(*lee,strict=True)
    models,telemetry = fit(training,inputs)
    calibration_columns,calibration_inputs = zip(*([(c,r) for c,r in zip(folds['original'],rows['original'],strict=True)
                                                      if c.partition in ('development','calibration')]
                                                     +list(zip(folds['C'],rows['C'],strict=True))),strict=True)
    cuts = calibration(calibration_columns,calibration_inputs)
    for data in rows.values():
        attach_scores(data,models)
    options = configurations()
    results = {method:{name:measured(cases,rows[name],option,cuts)[0] for name,cases in folds.items()}
               for method,option in options.items()}
    chosen = policy_selection(folds,results)
    d = folds['D']
    metrics_d,out,sem = measured(d,rows['D'],options[chosen],cuts)
    write(OUT/'development-results.json',{'trials':results,'chosen':chosen,'cut_calibration':cuts,
                                          'D_changed_or_failed':[rendered(c,item,o,s) for c,item,o,s in zip(d,rows['D'],out,sem,strict=True)
                                               if c.record is not None and (item['old'].primary!=o.primary or o.primary!=c.field or s)]})
    policy = {'method':chosen,'configurations':options,'thresholds':cuts,'data_sha256':new_panel['sha256'],
            'features_sha256':sha_file(OUT/'external-features.joblib'),'previous_policy':previous['sha256'],
            'source_sha256':{name:sha_file(Path(__file__).with_name(name)) for name in SOURCE},
            'models':{key:v['sha256'] for key,v in telemetry['models'].items()}}
    write(OUT/'policy-proposal.json',policy)
    print('Development',chosen,metrics_d,flush=True)


def lock():
    proposal = read_json(OUT/'policy-proposal.json')
    print('Locked', proposal['method'],freeze(proposal,LOCKED),flush=True)


def evaluate():
    locked = read_frozen(LOCKED)
    rules = locked['data']
    saved = final_panel()
    previous = prior_lock()
    features = OUT/'external-features.joblib'
    if (rules['data_sha256']!=saved['sha256'] or rules['previous_policy']!=previous['sha256']
            or rules['features_sha256']!=sha_file(features)
            or any(sha_file(Path(__file__).with_name(name))!=expected for name,expected in rules['source_sha256'].items())):
        raise ValueError('Locked inputs changed')
    models = {}
    for name,expected in rules['models'].items():
        path = OUT/(name+'.joblib')
        if sha_file(path)!=expected:
            raise ValueError('Locked learned weights changed')
        models[name] = joblib.load(path)
    cases = panel_columns(saved['data'],joblib.load(features),'final-unseen')
    items = records(cases,previous)
    attach_truth(items,cases,saved['data'])
    attach_scores(items,models)
    measured_policies = {name:measured(cases,items,rule,rules['thresholds']) for name,rule in rules['configurations'].items()}
    selected = rules['method']
    _,out,semantic = measured_policies[selected]
    report = {'policy_sha256':locked['sha256'],'selected':selected,'trials':{k:v[0] for k,v in measured_policies.items()},
              'errors_and_changes':[rendered(c,item,o,s) for c,item,o,s in zip(cases,items,out,semantic,strict=True)
                                    if c.record is not None and (o.primary!=c.field or item['old'].primary!=o.primary or s)]}
    families = {d['family']:d['source_family'] for d in saved['data']}
    groups = defaultdict(list)
    for i,c in enumerate(cases):
        groups[families[c.identifier.rsplit(':',1)[0]]].append(i)
    report['by_family'] = {family:{name: aggregate([cases[i] for i in positions],[observed[i] for i in positions])
                      for name,observed in (('prior',[r['old'] for r in items]),('selected',out))}
                      for family,positions in groups.items()}
    write(OUT/'final-results.json',report)
    print('Unseen',selected,report['trials']['prior'],report['trials'][selected],flush=True)


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage',choices=('prepare','development','lock','evaluate'))
    with threadpool_limits(limits=2):
        {'prepare':prepare,'development':development,'lock':lock,'evaluate':evaluate}[cli.parse_args().stage]()

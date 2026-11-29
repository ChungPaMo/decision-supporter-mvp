"""Evaluate raw model errors and single-document decisions on sealed H and I."""

import argparse
from collections import Counter
from statistics import mean

from evaluate_mapping_literature import score
from evaluate_mapping_literature_fusion import columns_for, costs, pure
from evaluate_mapping_low_cost_hybrid import split
from freeze_mapping_routing import file_sha
from mapping_classifier_corpus import DIRECT
from mapping_hybrid_local import allowed
from mapping_literature_evidence import direct_decisions
from mapping_official_settlement import study_exposure
from mapping_solar_study_budget import OUT, read_json, store_new
from run_mapping_single_document import MODELS, RESULT, dataset, freeze_previous
from run_mapping_target_optimization import archived_inputs
from train_mapping_single_document import MODEL_DIR


def hydrate(panel, rows):
    entries, usage, meta = {},[],{}
    for path in sorted(RESULT.glob(panel+'-*/result.json')):
        result = read_json(path)
        predictions = read_json(path.with_name('predictions.json'))
        if predictions['ids']!=[r['id'] for r in rows]:
            raise ValueError('Provider rows differ from the frozen input')
        key = result['model']+'/'+result.get('orientation','direct')
        if key in entries:
            raise ValueError('Ambiguous provider counterpart')
        entries[key] = next(iter(predictions['policies'].values()))
        usage.extend(result['new_usage'])
        meta[key] = costs(result['new_usage'])|{
            'responses':result['responses'],'seconds':result['elapsed'],'failures':result['failures'],
            'contract_issues':next(iter(result['results'].values()))['contract_issues']}
    if not {'mini/direct','preview/direct','pro/direct'} <= entries.keys():
        raise ValueError('Missing one of the paired direct comparisons')
    return entries,usage,meta


def supported_policy(rows, base, predictions, local_scores, *, vote_min, local_floor=None, lock=False):
    """Assign only roles proposed for that column of the current table."""
    locks = list(base) if lock else [None]*len(rows)
    proposed = []
    for i,r in enumerate(rows):
        votes = Counter(vector[i] for vector in predictions if vector[i] and allowed(r,vector[i]))
        values = (local_scores[i] if local_scores is not None else {})
        offered = {f:float(count) for f,count in votes.items() if count>=vote_min}
        if local_floor is not None:
            for f,count in votes.items():
                if count>=1 and values.get(f,0.)>=local_floor and f==max(values,key=values.get):
                    offered[f] = count+values[f]
        proposed.append(offered)
    return direct_decisions(rows,proposed,0.,locks)


def filewise(rows, groups, base, predictions, local_scores, **policy):
    picks = [None]*len(rows)
    for indexes in groups.values():
        group = [rows[i] for i in indexes]
        choice = supported_policy(group,[base[i] for i in indexes],
            [[vector[i] for i in indexes] for vector in predictions],
            [local_scores[i] for i in indexes] if local_scores is not None else None,**policy)
        for i,value in zip(indexes,choice,strict=True):
            picks[i] = value
    return picks


def verified_residual(rows, groups, locked, observations, local, floor, minimum):
    """Require the local lead role to be observed and legally assignable."""
    result = list(locked)
    for indexes in groups.values():
        offers = []
        for i in indexes:
            scores = local[i]
            role = max(scores,key=scores.get)
            support = sum(vector[i]==role for vector in observations)
            offers.append({role:support+scores[role]} if scores[role]>=floor and support>=minimum else {})
        added = direct_decisions([rows[i] for i in indexes],offers,0.,[locked[i] for i in indexes])
        for i,field in zip(indexes,added,strict=True):
            result[i] = field
    return result


def raw_audit(rows,groups,entry,picks):
    matters, audit = Counter(),[]
    for document,indices in groups.items():
        reported = entry['offers'].get(document,{})
        choices = reported.get('choices',{})
        duplicate = Counter(field for field in choices.values() if field)
        for pos,i in enumerate(indices):
            row = rows[i]
            target = row['gold'] if row['state']==DIRECT else None
            token = choices.get(str(pos))
            winner = picks[i]
            if not target:
                reason = 'false-direct' if winner else 'correct-exclusion'
            elif target==winner:
                reason = 'correct'
            elif not allowed(row,target):
                reason = 'registration-guard'
            elif reported.get('inverse_duplicates',{}).get(str(pos)):
                reason = 'reverse-source-conflict'
            elif token==target and duplicate[token]>1:
                reason = 'duplicate-target'
            elif token:
                reason = 'wrong-semantic-role'
            elif not reported:
                reason = 'provider-or-contract-missing'
            else:
                reason = 'provider-abstention-or-missing-role'
            matters[reason]+=1
            if reason not in ('correct','correct-exclusion'):
                audit.append({'id':row['id'],'scope':row['scope'],'family':row['group'],'expected':target,
                              'claim':token,'recommendation':winner,'reason':reason})
    return dict(matters),audit


def overlap_summary(audit):
    bins = {}
    for key in ('bom','inventory'):
        direct = [r for r in audit if r['scope']==key and r['gold']]
        ranks = [r['top5'] for r in direct]
        table = {'direct':len(direct),'top1':sum(r['gold']==p[0] for r,p in zip(direct,ranks)),
                 'top3':sum(r['gold'] in p[:3] for r,p in zip(direct,ranks)),
                 'top5':sum(r['gold'] in p for r,p in zip(direct,ranks)),
                 'mean_header_similarity':mean(r['nearest'][0] for r in direct),
                 'mean_joint_similarity':mean(r['nearest'][3] for r in direct),
                 'family':{family:dict(Counter(r['category'] for r in direct if r['family']==family))
                           for family in sorted({r['family'] for r in direct})}}
        bins[key] = table
    return bins


def route_policy(rows, groups, base, hybrid, local_scores, count):
    # The rank is computed from each document's free results before a provider call.
    priority = sorted(groups,key=lambda key:(
        -sum(not base[i] for i in groups[key]),
        sum(max(local_scores[i].values()) for i in groups[key]),key))
    selected = set(priority[:count])
    output = list(base)
    for name in selected:
        for i in groups[name]:
            output[i] = hybrid[i]
    return output,selected


def select_local(rows, prior, new):
    candidates = {name:picks for name,picks in new.items() if '/preserve/' in name}
    base = score(rows,prior,prior)
    return max(candidates,key=lambda name: (
        score(rows,candidates[name],prior)['wrong']<=base['wrong'],
        score(rows,candidates[name],prior)['correct']-3*score(rows,candidates[name],prior)['wrong']))


def run(panel_name):
    panel, rows = dataset(panel_name)
    groups = split(rows)
    first = read_json(MODEL_DIR/(panel_name+'-outputs.json'))
    if first['ids'] != [r['id'] for r in rows]:
        raise ValueError('Locally classified columns differ from the submission panels')
    local = first['predictions']['free-anchor']
    selected = select_local(rows,local,first['predictions'])
    strong_free = first['predictions'][selected]
    cold = first['predictions']['g-cold']
    route_scores = first['probabilities']['legacy-cold']
    entries,usage,provider = hydrate(panel_name,rows)
    raw = {name:columns_for(rows,groups,data) for name,data in entries.items()}
    guarded = {name:pure(rows,groups,data) for name,data in entries.items()}
    output = {'free-prior':local,'free-g-cold':cold,'free-preserve':strong_free} | {
        'solar-'+name:p for name,p in guarded.items()}
    found = {}
    for name,data in entries.items():
        bins, failed = raw_audit(rows,groups,data,guarded[name])
        provider[name]['diagnosis'] = bins
        found[name] = failed
    direct = [raw[name+'/direct'] for name in ('mini','preview','pro')]
    pools = {'direct':direct, 'preview-pro':[raw[name+'/direct'] for name in ('preview','pro')]}
    inverse = [raw[name] for name in ('preview/inverse','pro/inverse') if name in raw]
    if inverse:
        pools['all-orientations'] = [*direct,*inverse]
        pools['inverse-only'] = inverse
    adjudication = [raw[name] for name in ('preview/review','pro/review') if name in raw]
    if adjudication:
        pools['with-review'] = [*direct,*inverse,*adjudication]
        pools['pro-orientations-review'] = [raw['pro/direct'],*inverse,*adjudication]
    for name,vectors in pools.items():
        for votes in range(1,len(vectors)+1):
            for additional in (None,.92):
                anchors = {'provider':(False,strong_free), 'preserve-chain':(True,strong_free),
                           'preserve-g-cold':(True,cold)}
                for ruling,(locked,baseline) in anchors.items():
                    tag = f'{name}/{votes}/local-{additional}/{ruling}'
                    output[tag] = filewise(rows,groups,baseline,vectors,route_scores,
                                           vote_min=votes,local_floor=additional,lock=locked)
    if panel_name=='H':
        _, historical, old_signals, _ = archived_inputs(rows)
        anchor = historical['corrected-plus-local/2']
        output['frozen-same-file-anchor'] = anchor
        residual_bank = raw|old_signals
    else:
        anchor = output['pro-orientations-review/3/local-0.92/provider']
        output['precision-first-anchor'] = anchor
        residual_bank = raw
    g_floor = read_json(MODEL_DIR/'g-policy.json')['choice']['floor']
    sources = {'pro':[vector for name,vector in residual_bank.items() if 'pro' in name],
               'strong':[vector for name,vector in residual_bank.items() if 'pro' in name or 'preview' in name],
               'all':list(residual_bank.values())}
    if panel_name=='H':
        sources['fresh-no-review'] = [vector for name,vector in raw.items() if not name.endswith('/review')]
    delta = {}
    for name,values in sources.items():
        for floor in (.45,.75,.85,g_floor):
            for minimum in (1,2,3):
                key = f'residual/{name}/{floor}/{minimum}'
                output[key] = verified_residual(rows,groups,anchor,values,first['probabilities']['robust'],
                                                 floor,minimum)
                delta[key] = score(rows,output[key],anchor)
    oracle = [r['gold'] if r['state']==DIRECT and allowed(r,r['gold']) and
              (strong_free[i]==r['gold'] or any(vector[i]==r['gold'] for vector in raw.values())) else None
              for i,r in enumerate(rows)]
    summary = {key:score(rows,p,local) for key,p in output.items()}
    precise = [name for name,data in summary.items()
               if data['precision'] is not None and data['precision']>=.98]
    best_precise = max(precise,key=lambda key: summary[key]['correct']) if precise else None
    best_balanced = max(summary,key=lambda key:summary[key]['f1'])
    goal = [name for name,v in summary.items() if (v['precision'] or 0.)>=.98 and v['recall']>=.95
            and v['hold_rate']<=.05]
    # Route only one Pro and one Preview call per selected document, same orientation
    # and same isolated output as the direct-pair replay.
    route_name = 'preview-pro/2/local-0.92/preserve-g-cold'
    api_total = {}
    plan_entries = {}
    for path in sorted(RESULT.glob(panel_name+'-*/plan.json')):
        plan = read_json(path)
        for req in plan['requests']:
            plan_entries[req['request_sha256']] = (req['document'],req['model'],req['style'])
    for fraction in (0.,.25,.5,.75,1.):
        picked,active = route_policy(rows,groups,cold,output[route_name],route_scores,round(len(groups)*fraction))
        billed = []
        for item in usage:
            document,model,style = plan_entries[item['request_sha256']]
            if document in active and style=='direct' and model in (MODELS['pro'],MODELS['preview']):
                billed.append(item)
        api_total[str(fraction)] = score(rows,picked,local)|costs(billed)|{'documents':len(active)}
    return {'dataset':panel['sha256'],'provider':provider,'policies':summary,'free_selection':selected,
            'oracle':score(rows,oracle,local),'best_precise':best_precise,'best_f1':best_balanced,
            'goal_policies':goal,'residual_transitions':delta,
            'local_gap':overlap_summary(read_json(MODEL_DIR/(panel_name+'-audit.json'))),
            'free_first_routes':api_total,'usage':costs(usage)},output,found,usage


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--name',default='comparison')
    args = parser.parse_args()
    original = freeze_previous()
    target = RESULT/args.name
    target.mkdir()
    combined,usage = {},[]
    for panel in ('H','I'):
        report,prediction,failures,used = run(panel)
        combined[panel] = report
        usage.extend(used)
        store_new(target/(panel+'-predictions.json'),prediction)
        store_new(target/(panel+'-solar-audit.json'),failures)
        print(panel,[(name,(m['correct'],m['wrong'],m['hold'])) for name,m in report['policies'].items()
                     if name.startswith(('free-','solar-')) or name in (report['best_precise'], report['best_f1'])],flush=True)
    ledger = OUT/'study-billing.jsonl'
    combined['actual'] = costs(usage)
    combined['ledger'] = {'sha':file_sha(ledger),'prior':original['ledger_sha'],
                         'amounts':{key:str(value) for key,value in study_exposure(ledger.read_bytes()).items()}}
    store_new(target/'summary.json',combined)
    print('Actual API usage',combined['actual'],flush=True)


if __name__=='__main__':
    main()

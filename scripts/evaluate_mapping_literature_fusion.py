"""Compare independent Solar judgments, protected assignments and free-first routes."""

from collections import Counter
from decimal import Decimal
from hashlib import sha256
from statistics import median
from time import perf_counter

import numpy as np
import torch

from evaluate_mapping_fixed_h import locally_complete, telemetry
from evaluate_mapping_fixed_h_bottlenecks import load_frozen_h
from evaluate_mapping_literature import artifact_models, evaluate_anchors, score
from evaluate_mapping_solar_study import sha_file
from evaluate_mapping_low_cost_hybrid import guard, split
from mapping_classifier_corpus import DIRECT
from mapping_hybrid_local import allowed
from mapping_literature_evidence import direct_decisions, neural_maps
from mapping_literature_model import infer, table_data
from mapping_literature_relational import RelationalMatcher, inputs_for, predict_relational
from mapping_literature_workflow import replay_history
from mapping_official_settlement import study_exposure
from mapping_research_data import sha
from mapping_solar_study_budget import MINI, OUT, PREVIEW, PRO, read_json, store_new
from evaluate_mapping_literature_followup import OUTPUT as RELATIONAL, mean_maps
from run_mapping_literature_followup import RESULTS, RESULT, prior_stage, stage_artifacts
from train_mapping_literature import ART


FULL_PRO = PRO + ':specialist'
FULL_PREVIEW = PREVIEW + ':specialist'
REPAIR_PRO = PRO + ':field-first'
REPAIR_MINI = MINI + ':field-first'
EVIDENCE_PRO = PRO + ':observed-evidence'
EVIDENCE_PREVIEW = PREVIEW + ':observed-evidence'
CLEAN_PRO = PRO + ':schema-specialist'
CLEAN_PREVIEW = PREVIEW + ':schema-specialist'


def columns_for(rows, groups, entry):
    choices = [None]*len(rows)
    for doc, answer in entry['offers'].items():
        for key, field in answer['choices'].items():
            index = groups[doc][int(key)]
            if field and allowed(rows[index], field):
                choices[index] = field
    return choices


def apply_votes(rows, base, claims, *, support, edit, protect, pair_required=False):
    """Use model agreement without letting a conflict displace protected fields."""
    alternatives = []
    anchors = list(base)
    for i, row in enumerate(rows):
        tally = Counter(values[i] for values in claims if values[i])
        funded = {}
        source_pair = {claims[0][i], claims[1][i]} if len(claims) >= 2 else set()
        for field, votes in tally.items():
            if not allowed(row,field):
                continue
            if votes >= support and (not pair_required or source_pair == {field}):
                funded[field] = float(votes)
        current = base[i]
        if current:
            new = max(funded, key=lambda f:(funded[f], f)) if funded else None
            if (not protect and new and new != current and funded[new] >= edit
                    and funded[new] > tally[current] + 1):
                anchors[i] = None
                funded[current] = max(.5, tally[current] + .25)
        alternatives.append(funded)
    return direct_decisions(rows, alternatives, .0, anchors)


def pure(rows, groups, entry):
    decisions = [None]*len(rows)
    for doc, answer in entry['offers'].items():
        indexes = groups[doc]
        approved, _ = guard(rows,indexes,answer['choices'])
        for pos,i in enumerate(indexes):
            decisions[i] = approved.get(str(pos))
    return decisions


def provider_audit(rows, groups, entry):
    claims = Counter()
    for doc, answer in entry['offers'].items():
        indexes = groups[doc]
        accepted, rejected = guard(rows,indexes,answer['choices'])
        for position, field in answer['choices'].items():
            row = rows[indexes[int(position)]]
            if field:
                status = rejected.get(position, 'direct-candidate')
                claims[status] += 1
                claims['non-field-state-as-candidate'] += field in ('NON_MATCH','TRANSFORM')
                if row['state']==DIRECT and row['gold']==field:
                    claims['semantic-correct'] += 1
                    claims['semantic-correct-blocked'] += position not in accepted
            else:
                concept = answer['concepts'].get(position)
                claims[concept or 'provider-abstention'] += 1
    return dict(claims)


def billing(stage_names):
    meter = {}
    result = {}
    for stage in stage_names:
        for path in stage_artifacts(stage, 'result.json'):
            data = read_json(path)
            plan = read_json(path.with_name('plan.json'))
            entries = {item['request_sha256']: item for item in plan['requests']}
            for bill in data['new_usage']:
                request = entries[bill['request_sha256']]
                key = (stage, request['model'], request['style'], request['document'])
                meter[key] = bill
            result[path.parent.name] = {
                'plan_sha256': plan['plan_sha256'], 'planned': len(entries), 'responses':data['response_count'],
                'usage_records':len(data['new_usage']), 'wall_seconds':data['seconds'], 'failures':data['failures']}
    return meter,result


def costs(usage):
    telemetry_rows = list(usage)
    latencies = [item['ms']/1000 for item in telemetry_rows]
    return {'requests':len(telemetry_rows),
            'input_tokens':sum(t['input_tokens'] for t in telemetry_rows),
            'output_tokens':sum(t['output_tokens'] for t in telemetry_rows),
            'cached_tokens':sum(t['cached_tokens'] for t in telemetry_rows),
            'conservative_usd':str(sum(Decimal(t['calculated_usd']) for t in telemetry_rows)),
            'published_token_estimate_usd':str(sum(Decimal(t['published_rate_estimate_usd']) for t in telemetry_rows)),
            'provider_sum_seconds':sum(latencies),
            'p50_seconds':median(latencies) if latencies else None,
            'p95_seconds':float(np.percentile(latencies,95)) if latencies else None}


def diagnostics(rows, variants, prior):
    outcomes = {}
    for name, picks in variants.items():
        group = {}
        for scope in sorted({r['scope'] for r in rows}):
            indices = [i for i, row in enumerate(rows) if row['scope'] == scope]
            group[scope] = score([rows[i] for i in indices],[picks[i] for i in indices],[prior[i] for i in indices])
        outcomes[name] = score(rows, picks, prior)|{'by_scope':group,
                         'manual_confirmation_columns':sum(f is not None for f in picks)}
    return outcomes


def route(rows, groups, local, reviewed, meter):
    start = perf_counter()
    # The pre-call key uses the expected field coverage of the free model. No
    # teacher votes or paid results influence which documents are sent.
    def priority(pair):
        name, ids = pair
        return (-(sum(not local[i] for i in ids) / len(ids)),
                rows[ids[0]]['scope'] != 'bom', name)
    queue = [name for name, _ in sorted(groups.items(), key=priority)]
    variants = {}
    old = telemetry()
    for ratio in (0, .1, .2, .3, .5, .75, 1.):
        active = set(queue[:round(ratio*len(queue))])
        for name, policy in reviewed.items():
            decisions, methods = policy
            picks = list(local)
            for doc in active:
                for i in groups[doc]:
                    picks[i] = decisions[i]
            # A route can use already-metered historic Pro and newer methods.
            calls = [item for key,item in meter.items() if key[:3] in methods and key[3] in active]
            if 'historic-pro' in methods:
                calls += [item for doc,item in old.items() if doc in active]
            variants[f'{name}/{ratio}'] = (score(rows,picks,local) | costs(calls) | {
                'paid_documents':len(active), 'paid_ratio':ratio, 'free_documents':len(groups)-len(active),
                'free_fully_correct_documents':locally_complete(rows,groups,picks,active),
                'free_correct_columns':sum(local[i] is not None and local[i]==rows[i]['gold'] and rows[i]['state']==DIRECT
                                           for name_,idx in groups.items() if name_ not in active for i in idx),
                'seconds_for_all_routes':perf_counter()-start})
    return variants


def anchors(rows, groups, model_summary, local):
    data, pairs = inputs_for(rows, targets=False)
    raw = []
    for name in ('pairs', 'pairs-verified-teacher'):
        path = RELATIONAL/(name + '.pt')
        if sha_file(path) != model_summary['training'][name]['sha256']:
            raise ValueError('Changed relational weights')
        model = RelationalMatcher(True)
        model.load_state_dict(torch.load(path, weights_only=True, map_location='cpu'))
        raw.append(neural_maps(rows,predict_relational(model.eval(),data,pairs)))
    previous = dict(artifact_models(read_json(ART/'training.json')))['joint']
    _, relations = infer(previous,table_data(rows))
    paid_comparison = sorted(groups, key=lambda doc:(-sum(local[i] is None for i in groups[doc]),doc))[:90]
    return evaluate_anchors(rows,local,mean_maps(*raw),relations,.70,paid_comparison)[0]


def prove_more(rows, base, claims, primary):
    """Retest unresolved fields against corroboration across distinct prompt views."""
    early_pro, early_preview, reverse_pro, reverse_mini, numeric_pro, numeric_preview = claims
    evidence = []
    for i,row in enumerate(rows):
        tally = Counter(view[i] for view in claims if view[i])
        strong = Counter(field for field in (early_pro[i],early_preview[i]) if field)
        reversed_view = Counter(field for field in (reverse_pro[i],reverse_mini[i]) if field)
        observed = Counter(field for field in (numeric_pro[i],numeric_preview[i]) if field)
        evidence.append({field:(votes, strong[field], reversed_view[field], observed[field],
                                sum(view[i]==field for view in primary))
                         for field,votes in tally.items() if allowed(row,field)})
    trials = {}
    for floor in (2,3,4):
        for independent_views in (2,3):
            offers = [{f:float(votes)+extra/4 for f,(votes,first,second,third,extra) in vector.items()
                       if votes+extra>=floor and sum(bool(x) for x in (first,second,third,extra))>=independent_views}
                      for vector in evidence]
            trials[f'corroborate/{floor}/{independent_views}'] = direct_decisions(rows,offers,0.,base)
    # A precise cross-view correction may replace an original error even if a
    # second model occasionally still claims the old role. Preserve the old
    # assignment as an alternative when another column occupies the new field.
    corrected, scores = list(base), []
    for i,vector in enumerate(evidence):
        options = {field:float(votes+extra) for field,(votes,a,b,c,extra) in vector.items()
                   if votes+extra>=4 and sum(bool(x) for x in (a,b,c,extra))>=3}
        if base[i] and options:
            leading = max(options,key=lambda f:(options[f],f))
            old_support = sum(view[i]==base[i] for view in [*claims,*primary])
            if leading!=base[i] and options[leading]>=old_support+3:
                corrected[i] = None
                options[base[i]] = max(.25,old_support+.25)
        scores.append(options)
    trials['corroborate-edit'] = direct_decisions(rows,scores,0.,corrected)
    return trials


def main():
    torch.set_num_threads(3)
    panel, rows, _ = load_frozen_h()
    ids = [r['id'] for r in rows]
    groups = split(rows)
    previous = read_json(RESULT / 'predictions.json')
    relational = read_json(RELATIONAL / 'predictions.json')
    g = read_json(RELATIONAL / 'metrics.json')
    base = previous['decisions']['development-comparison-0.93-True']
    if previous['ids'] != ids or relational['ids'] != ids:
        raise ValueError('H column order differs from archives')
    frozen_local = read_json(ART / 'h-literature-predictions.json')['models']['table/locked-add']
    local = relational['policies'][g['g_selected_policy']]
    stages = ('pilot','models','full','repair','evidence','clean') + (
        ('clean-pro',) if stage_artifacts('clean-pro', 'predictions.json') else ())
    entries = {}
    for stage in stages:
        origin = prior_stage(stage)
        if origin['ids'] != ids:
            raise ValueError('H order differs from provider results')
        entries.update(origin['policies'])
    claims = {name:columns_for(rows,groups,result) for name,result in entries.items()}
    paid = [claims[name] for name in (FULL_PRO,FULL_PREVIEW,REPAIR_PRO,REPAIR_MINI)]
    output = {'prior-pro-dual-evidence':base,'prior-free':frozen_local,'g-selected-free':local,
              'pure-full-pro':pure(rows,groups,entries[FULL_PRO]),
              'pure-full-preview':pure(rows,groups,entries[FULL_PREVIEW]),
              'pure-clean-preview':pure(rows,groups,entries[CLEAN_PREVIEW]),
              'additive-clean-preview':entries[CLEAN_PREVIEW]['additive']}
    if CLEAN_PRO in entries:
        output['pure-clean-pro'] = pure(rows,groups,entries[CLEAN_PRO])
        output['additive-clean-pro'] = entries[CLEAN_PRO]['additive']
    for use_local in (False,True):
        views = paid + ([local] if use_local else [])
        for votes in (1,2,3):
            for disposition in ('locked','edit'):
                label = f'votes-{votes}-{disposition}-local-{use_local}'
                output[label] = apply_votes(rows,base,views,support=votes,edit=3,protect=disposition=='locked')
    pools = {'evidence': [*paid, claims[EVIDENCE_PRO], claims[EVIDENCE_PREVIEW]],
             'corrected-plus-evidence': [claims.get(CLEAN_PRO,claims[FULL_PRO]), claims[CLEAN_PREVIEW],
                                        claims[EVIDENCE_PRO], claims[EVIDENCE_PREVIEW]],
             'corrected-and-repair': [claims.get(CLEAN_PRO,claims[FULL_PRO]), claims[CLEAN_PREVIEW],
                                     claims[REPAIR_PRO], claims[REPAIR_MINI]],
             'corrected-plus-local': [claims.get(CLEAN_PRO,claims[FULL_PRO]), claims[CLEAN_PREVIEW], local]}
    for pool_name, views in pools.items():
        for support in range(1, len(views)+1):
            output[f'{pool_name}/{support}'] = apply_votes(
                rows,base,views,support=support,edit=3,protect=True)
    output.update(prove_more(rows,output['corrected-plus-local/2'],
                             [*paid,claims[EVIDENCE_PRO],claims[EVIDENCE_PREVIEW]],
                             pools['corrected-plus-local']))
    historic_views = {'historic-pro',('full',PRO,'specialist'),('full',PREVIEW,'specialist')}
    variants = {
        'full-pro': (entries[FULL_PRO]['additive'], {'historic-pro',('full',PRO,'specialist')}),
        'full-preview': (entries[FULL_PREVIEW]['additive'], {'historic-pro',('full',PREVIEW,'specialist')}),
        'free-plus-mini': (apply_votes(rows,local,[claims[REPAIR_MINI]],support=1,edit=3,protect=True),
                           {('repair',MINI,'field-first')}),
        'free-plus-pro': (apply_votes(rows,local,[claims[REPAIR_PRO]],support=1,edit=3,protect=True),
                          {('repair',PRO,'field-first')}),
        'free-plus-mini-pro': (apply_votes(rows,local,[claims[REPAIR_MINI],claims[REPAIR_PRO]],support=2,
                                           edit=3,protect=True), {('repair',MINI,'field-first'),('repair',PRO,'field-first')}),
        'free-plus-preview-full': (
            apply_votes(rows,local,[claims[CLEAN_PREVIEW]],support=1,edit=3,protect=True),
            {('clean',PREVIEW,'schema-specialist')}),
        'free-plus-pro-full': (
            apply_votes(rows,local,[claims.get(CLEAN_PRO,claims[FULL_PRO])],support=1,edit=3,protect=True),
            {('clean-pro',PRO,'schema-specialist') if CLEAN_PRO in entries else ('full',PRO,'specialist')}),
        'free-plus-preview-pro-full': (
            apply_votes(rows,local,[claims[CLEAN_PREVIEW],claims.get(CLEAN_PRO,claims[FULL_PRO])],support=2,
                        edit=3,protect=True),
            {('clean',PREVIEW,'schema-specialist'),
             ('clean-pro',PRO,'schema-specialist') if CLEAN_PRO in entries else ('full',PRO,'specialist')}),
        'all-models-protected': (output['votes-2-locked-local-False'],
                                 {'historic-pro',('full',PRO,'specialist'),('full',PREVIEW,'specialist'),
                                  ('repair',PRO,'field-first'),('repair',MINI,'field-first')}),
        'clean-preview': (output['additive-clean-preview'],
                          {'historic-pro',('clean',PREVIEW,'schema-specialist')}),
        'clean-two-review': (output['corrected-plus-evidence/3'], {'historic-pro',
            ('clean',PREVIEW,'schema-specialist'),
            ('clean-pro',PRO,'schema-specialist') if CLEAN_PRO in entries else ('full',PRO,'specialist'),
            ('evidence',PRO,'observed-evidence'),('evidence',PREVIEW,'observed-evidence')}),
        'corrected-pair': (output['corrected-plus-local/2'], {'historic-pro',
            ('clean',PREVIEW,'schema-specialist'),
            ('clean-pro',PRO,'schema-specialist') if CLEAN_PRO in entries else ('full',PRO,'specialist')}),
    }
    meter, batches = billing(stages)
    report = diagnostics(rows,output,base)
    actual = costs(meter.values())
    ledger = OUT/'study-billing.jsonl'
    old_digest = read_json(RESULT/'pilot-readiness.json')['ledger_sha256']
    original = sha256()
    with ledger.open('rb') as stream:
        for line in stream:
            original.update(line)
            if original.hexdigest() == old_digest:
                break
    if original.hexdigest() != old_digest:
        raise ValueError('Prior billing prefix must be byte-identical')
    settlement = {k:str(v) for k,v in study_exposure(ledger.read_bytes()).items() if isinstance(v,(int, Decimal))}
    historical, chronology = replay_history(rows,groups,local,'synthetic-followup')
    history_metrics = {}
    for label in ('new','repeat','changed'):
        selected = [record for record in chronology if record['cohort']==label]
        indexes = [i for record in selected for i in record['indexes']]
        if indexes:
            expected_rows = [rows[i] for i in indexes]
            latest = [historical[i] for i in indexes]
            before = [local[i] for i in indexes]
            history_metrics[label] = {'documents':len(selected),'reused':sum(r['reused'] for r in selected),
                                      'before':score(expected_rows,before,before),'after':score(expected_rows,latest,before)}
    result = {'h':panel['sha256'],'outcomes':report,'new_requests':actual,'batches':batches,
              'guard_after':settlement,'prior_ledger_prefix_sha256':old_digest,'ledger_sha256':sha_file(ledger),
              'route':route(rows,groups,local,variants,meter),
              'history_simulation':history_metrics,
              'anchor_simulation':anchors(rows,groups,g,local),
              'provider_audit':{name:provider_audit(rows,groups,data) for name,data in entries.items()},
              'request_costs_by_stage':{stage:costs(item for key,item in meter.items() if key[0]==stage)
                                        for stage in stages}}
    suffix = sha({'ledger': result['ledger_sha256'], 'route': list(variants), 'policies': list(output)})[:10]
    target = RESULTS / ('fusion-' + suffix)
    target.mkdir()
    store_new(target/'metrics.json',result)
    store_new(target/'decisions.json',{'ids':ids,'policies':output})
    print({k:(v['correct'],v['wrong'],v['hold']) for k,v in report.items()},flush=True)
    print(actual, flush=True)


if __name__ == '__main__':
    main()

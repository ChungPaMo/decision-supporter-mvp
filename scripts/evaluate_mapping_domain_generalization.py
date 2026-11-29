"""Run development-only group calibration and compare two frozen mapping policies offline."""

from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from statistics import mean
import sys
from time import perf_counter

from evaluate_mapping_candidate_selection import DIAG, DIAG_LEDGER, DIAG_SHA, load_models, phase9_records, xlsx_record
from evaluate_mapping_common_policy import offline
from evaluate_mapping_independent_validation import FREEZE, PHASE, REG, ROOT, SPLITS, digest, read, require, runtime, store, verify
from run_mapping_phase9_diagnostic import PREVIOUS, check_original, event_rows
from score_mapping_independent_validation import measures, score_doc, timed


REFERENCE = REG / 'candidate-selection-scoped-20261129/comparison.json'
REFERENCE_SHA = '7551616887027a73b964b5c8810ee1dbc1c7520bef1f8d91a6351d5f9d158abd'
UNSCOPED = REG / 'candidate-selection-20261129/comparison.json'
UNSCOPED_SHA = '2bcd9d75d64dccd542e493ead2d7be2a0bf0462ae04e55461bad1c2dc9a3bf24'
OUTPUT = REG / 'domain-generalization-20261129'


def folded_calibration():
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from mapping_candidate_selection import observations
    from mapping_classifier_corpus import DIRECT
    from mapping_domain_generalization import features
    from mapping_fixed_h_oof import ART, development_rows

    source = ART / 'oof-predictions.json'
    saved = read(source)
    data = development_rows()
    require(saved['ids'] == [r['id'] for r in data], 'development OOF identity mismatch')
    families = [set(f['held_families']) for f in saved['folds']]
    require(sum(map(len, families)) == len(set.union(*families)) == 99, 'development family overlap')
    family_to_fold = {g:i for i, groups in enumerate(families) for g in groups}
    docs = defaultdict(list)
    for i, row in enumerate(data):
        docs[row['id'].rsplit(':', 1)[0]].append(i)
    x, y, g, row_ids = [], [], [], []
    for indexes in docs.values():
        rows = [data[i] for i in indexes]
        absent = [None]*len(rows)
        signals = observations(rows, absent, absent, [saved['scores']['context'][i] for i in indexes],
                               [saved['scores']['rank'][i] for i in indexes], scoped=True)
        for i, field, vector in features(signals):
            row = rows[i]
            x.append(vector)
            y.append(int(row['state'] == DIRECT and row['gold']==field))
            g.append(row['oof_group'])
            row_ids.append(indexes[i])
    x, y, g, row_ids = map(np.asarray, (x,y,g,row_ids))
    folded = np.asarray([family_to_fold[name] for name in g])

    def fit(mask, mode):
        selected = g[mask]
        frequencies = Counter(selected)
        weights = np.asarray([1./frequencies[name] if mode=='group-balanced' else 1. for name in selected])
        weights /= weights.mean()
        return LogisticRegression(C=.5, max_iter=400).fit(x[mask], y[mask], sample_weight=weights)

    def loss_values(values):
        by_group = {name: float(np.mean((values[g==name]-y[g==name])**2)) for name in sorted(set(g))}
        bins = np.minimum(9, (values*10).astype(int))
        ece = sum(float((bins==k).mean()) * abs(float(values[bins==k].mean()-y[bins==k].mean()))
                  for k in range(10) if (bins==k).any())
        strict = values >= .80
        selected = {r:i for r,i in sorted(((r,i) for i,r in enumerate(row_ids) if strict[i]), key=lambda q: values[q[1]])}
        return {'macro_brier': mean(by_group.values()), 'worst_brier': max(by_group.values()), 'ece_equal_width_10': ece,
                'candidate_brier': float(np.mean((values-y)**2)), 'threshold_080_columns': len(selected),
                'threshold_080_correct': int(sum(y[i] for i in selected.values())), 'group_brier': by_group}

    quality = {}
    for mode in ('empirical', 'group-balanced'):
        predicted = np.zeros(len(y))
        for k in range(5):
            test = folded==k
            predicted[test] = fit(~test, mode).predict_proba(x[test])[:,1]
            print(f'CALIBRATION {mode} fold={k+1}/5 families={len(families[k])} candidates={sum(test)} API=0', flush=True)
        quality[mode] = loss_values(predicted)
    selection = min(quality, key=lambda mode: (quality[mode]['worst_brier'], quality[mode]['macro_brier']))
    model = fit(np.ones(len(y), dtype=bool), selection)
    return model, {'selection': selection, 'quality': quality, 'families': len(families),
                   'development_families': sum(map(len,families)), 'development_columns': len(data),
                   'candidates': len(y), 'oof_sha256': digest(source), 'intercept': model.intercept_.tolist(),
                   'coefficients': model.coef_[0].tolist(), 'threshold': .80}


def claims_by_column(count, receipts):
    out = [defaultdict(set) for _ in range(count)]
    for family, mapping in receipts:
        for i, field in mapping.items():
            if type(i) is int and 0 <= i < count and isinstance(field, str):
                out[i][family].add(field)
    return out


def xlsx_reference_receipts(cache):
    from mapping_solar_study_budget import MINI, OUT, PREVIEW, PRO, PUBLISHED_RATES, read_response, usage_cost

    model_ids = {'mini': MINI, 'preview': PREVIEW, 'pro': PRO}
    receipts, costs = [], {}
    for key, entry in cache.entries.items():
        if not entry['hit']:
            continue
        require(entry['model'] in model_ids, 'unknown archived Solar model')
        body = read_response(OUT / f'{key}.json', key)
        usage = usage_cost(body, '/chat/completions', model_ids[entry['model']], PUBLISHED_RATES)
        require(usage is not None, 'XLSX original token metering unavailable')
        if entry['style'] != 'typed-pair':
            receipts.append((entry['model'], entry['semantic']))
        costs[key] = str(usage[3])
    return receipts, costs


def phase_reference_receipts():
    received = defaultdict(list)
    trace = event_rows(PREVIOUS/'solar/request-trace.jsonl')
    costs = {r['request_sha256']:r['published_rate_estimate_usd']
             for r in event_rows(PREVIOUS/'solar/billing.jsonl') if r.get('usage_verified')}
    for row in trace:
        if row['state']=='RECEIVED':
            received[row['source_sha256']].append(row['request_sha256'])
    return received, costs


def infer(model, rows, predictions, previous, stage, reference_receipts, archive_cost):
    from mapping_candidate_selection import observations
    from mapping_domain_generalization import choose, features, needs_review

    start = perf_counter()
    obs = observations(rows, previous['exact'], previous['local'], previous['neural'], previous['scores'], scoped=True)
    items = features(obs)
    probabilities = [dict() for _ in rows]
    if items:
        for (i, role, _), p in zip(items, model.predict_proba([x for _,_,x in items])[:,1], strict=True):
            probabilities[i][role] = float(p)
    receipts, costs = reference_receipts
    available = previous['providers']
    used_names = stage['used']
    external = [(name, available[name]['claims']) for name in used_names]
    costs = costs | {available[name]['request_sha256']: available[name]['usd'] for name in used_names}
    claims = claims_by_column(len(rows), receipts+external)
    neutral = claims_by_column(len(rows), [])
    old, new, free_new = predictions
    results = {'v2': (old, archive_cost, []), 'staged': (new, {available[name]['request_sha256']:available[name]['usd']
                                                            for name in used_names}, [])}
    free = choose(obs, previous['local'], free_new, neutral, probabilities, mode='weighted')
    results['free-evidence'] = (free[0], {}, free[1])
    for mode in ('agreement','union','weighted','calibrated'):
        final, reasons = choose(obs, old, new, claims, probabilities, mode=mode)
        results[mode] = (final, costs, reasons)
    results['free-first'] = results['calibrated'] if needs_review(obs, free[0]) else results['free-evidence']
    return results, obs, claims, (perf_counter()-start)*1000


def score_document(labels, outputs, obs, claims, stage, family, source):
    old, new = (outputs[name][0] for name in ('v2','staged'))
    overlaps = Counter()
    classes = defaultdict(Counter)
    for i, (label, a, b) in enumerate(zip(labels, old, new, strict=True)):
        gold = label['expected']
        if gold:
            key = 'both' if a == b == gold else 'only-v2' if a == gold else 'only-staged' if b == gold else 'neither'
            overlaps[key] += 1
            overlaps['v2-correct-staged-wrong'] += a == gold and b not in (None,gold)
            overlaps['staged-correct-v2-wrong'] += b == gold and a not in (None,gold)
            item = obs[i]
            classes[key].update({'unmodified-header': item['header']==item['row']['header'],
                                 'has-exact-anchor': item['exact'] is not None, 'candidate-typed': gold in item['typed'],
                                 'repeated-cell-values': len(set(item['row']['sample'])) < len(item['row']['sample']),
                                 'has-positive-field-words': item['words'].get(gold,0) >= .22,
                                 'has-v2-confirming-providers': any(gold in values for values in claims[i].values())})
        else:
            prefix = label['state']
            overlaps[prefix+'-both-protected'] += not a and not b
            overlaps[prefix+'-v2-protected-staged-false-direct'] += not a and bool(b)
            overlaps[prefix+'-staged-protected-v2-false-direct'] += not b and bool(a)
            overlaps[prefix+'-both-false-direct'] += bool(a) and bool(b)
    union = []
    shortlist = []
    for i, (a,b,item) in enumerate(zip(old,new,obs,strict=True)):
        union.append({a,b}-{None})
        ranked = sorted(item['stat'], key=lambda role: (item['stat'][role],role), reverse=True)[:3]
        providers = set().union(*claims[i].values())
        shortlist.append(union[-1] | set(ranked) | set(stage['offers'][i]) | (providers & set(item['roles'])))
    outputs |= {name: ([label['expected'] if label['expected'] in options else None
                       for label, options in zip(labels, roster, strict=True)], {}, [])
                for name, roster in (('oracle-decisions', union), ('oracle-shortlist',shortlist))}
    results = {}
    for name, (picks, calls, details) in outputs.items():
        selected = [f for f in picks if f]
        require(len(set(selected))==len(selected), 'duplicate role assignment')
        count, errors = score_doc(labels,picks,[tuple()]*len(labels))
        results[name] = {'counts': count, 'errors': errors, 'predictions': picks, 'trace': details,
                         'calls': len(calls), 'usd': str(sum(map(Decimal,calls.values()))),
                         'retained_v2': sum(f is not None and f==a==l['expected'] for f,a,l in zip(picks,old,labels,strict=True)),
                         'retained_staged': sum(f is not None and f==b==l['expected'] for f,b,l in zip(picks,new,labels,strict=True))}
    return {'family': family, 'source_sha256': source, 'variants': results, 'overlaps': overlaps, 'observable_by_overlap': classes}


def summary(docs):
    def population(rows, name):
        counts = sum((Counter(r['variants'][name]['counts']) for r in rows), Counter())
        return dict(counts) | measures(counts)

    families = defaultdict(list)
    for record in docs:
        families[record['family']].append(record)
    variants = {}
    for mode in docs[0]['variants']:
        aggregate = population(docs,mode)
        rows = [r['variants'][mode] for r in docs]
        family_values = {key: population(group,mode) for key,group in families.items()}
        positive = [k for k, m in family_values.items() if m.get('direct')]
        precision = [k for k in positive if family_values[k]['precision'] is not None]
        worst_recall = min(positive, key=lambda k:(family_values[k]['recall'],k))
        worst_precision = min(precision, key=lambda k:(family_values[k]['precision'],k)) if precision else None
        variants[mode] = {'metrics': aggregate, 'groups': family_values, 'worst_recall': worst_recall,
                          'worst_precision': worst_precision, 'precision_undefined_groups': len(positive)-len(precision),
                          'min_recall': family_values[worst_recall]['recall'],
                          'min_precision': family_values[worst_precision]['precision'] if worst_precision else None,
                          'group_macro_recall': mean(family_values[k]['recall'] for k in positive),
                          'paid_documents': sum(bool(r['calls']) for r in rows), 'projected_calls': sum(r['calls'] for r in rows),
                          'complete_free_documents': sum(not r['calls'] and not (r['counts']['wrong'] or r['counts']['over_hold']) for r in rows),
                          'usd': str(sum(Decimal(r['usd']) for r in rows)), 'retained_v2': sum(r['retained_v2'] for r in rows),
                          'retained_staged': sum(r['retained_staged'] for r in rows)}
    observational = defaultdict(Counter)
    for doc in docs:
        for status, counts in doc['observable_by_overlap'].items():
            observational[status].update(counts)
    return {'variants': variants, 'family_count': len(families), 'docs': len(docs),
            'overlaps': sum((Counter(r['overlaps']) for r in docs), Counter()), 'observables': observational,
            'fusion_ms': timed([r['fusion_ms'] for r in docs])}


def main(archive):
    sys.addaudithook(offline)
    plan, checkpoint, verifier_file = verify(archive)
    check_original()
    pins = {REFERENCE: REFERENCE_SHA, UNSCOPED: UNSCOPED_SHA, DIAG/'analysis.json': DIAG_SHA, DIAG/'billing.jsonl': DIAG_LEDGER}
    for path, want in pins.items():
        require(digest(path)==want, 'candidate policy or diagnostic mutated')
    runtime(archive)
    from evaluate_mapping_common_v2 import CheckedCache
    from evaluate_mapping_hold_reset import read_frozen
    from freeze_mapping_routing import I_BOOKS, verified_i
    from mapping_solar_study_panel import BOOKS, MANIFEST

    OUTPUT.mkdir(exist_ok=True)
    require(not any(OUTPUT.iterdir()), 'domain generalization output already exists')
    learned, calibration = folded_calibration()
    calibration['policy_source_sha256'] = digest(ROOT/'scripts/mapping_domain_generalization.py')
    store(OUTPUT/'calibration.json', calibration)
    replay = read(REFERENCE)['predictions']
    model, verifier = load_models(checkpoint, verifier_file)
    docs = {'H': [], 'I': [], 'phase9': []}
    for name, panel, directory in (('H',read_frozen(MANIFEST),BOOKS),('I',verified_i(),I_BOOKS)):
        gold_path = FREEZE.parent / f'{name}-audit.json'
        require(digest(gold_path)==read(FREEZE)['panels'][name]['audit_file_sha256'], 'reference XLSX audit modified')
        frozen = iter(read(gold_path))
        for i, (doc, replayed) in enumerate(zip(panel['data'], replay[name], strict=True),1):
            cache = CheckedCache()
            rows, values, old = xlsx_record(doc,directory,model,verifier,name,cache)
            require(replayed['source']==doc['source_sha256'], 'XLSX replay mismatch')
            observed_old = [next(frozen) for _ in rows]
            require(old == [a['v2'] for a in observed_old], 'XLSX reference outcome mismatch')
            stage = replayed['variants']['preview-selective-pro']
            receipts, costs = xlsx_reference_receipts(cache)
            results, obs, claims, ms = infer(learned,rows,(old,stage['predictions'],replayed['variants']['free']['predictions']),
                                             values,stage,(receipts,costs),costs)
            labels = [dict(expected=a['gold'], state='DIRECT_MAPPING_READY' if a['state']=='DIRECT' else
                           'TRANSFORM_REQUIRED' if a['state']=='TRANSFORM' else 'HOLD') for a in observed_old]
            docs[name].append(score_document(labels,results,obs,claims,stage,doc['source_family'],doc['source_sha256']) | {'fusion_ms':ms})
            print(f'{name} {i}/{len(panel["data"])} API=0', flush=True)
        require(next(frozen,None) is None, 'unexpected tail of frozen audit')
    subjects = {s['id']:s for split in SPLITS for s in plan['scope'][f'{split}_order']}
    gold = {d['id']: d['columns'] for split in SPLITS for d in read(PHASE/f'{split}.json')['documents']}
    received, billed = phase_reference_receipts()
    for i, (record,replayed) in enumerate(zip(phase9_records(plan),replay['phase9'],strict=True)):
        rows, values, solar, _, original, _ = record
        require(original['id']==replayed['id'], 'Phase 9 replay mismatch')
        subject = subjects[original['id']]
        source = subject['csv_sha256']
        stage = replayed['variants']['preview-selective-pro']
        for name, identifier in zip(('preview','mini','pro'),plan['protocol']['request_stage_order'],strict=True):
            values['providers'][name]['request_sha256']=read(DIAG/f'{i:03}-{identifier}-claims.json')['request']['request_sha256']
        receipts = [(name,{int(j):v for j,v in claim.items()}) for name,claim in solar['views']]
        costs = {key:billed[key] for key in received[source]}
        results, obs, claims, ms = infer(learned, rows, (solar['predictions'],stage['predictions'],replayed['variants']['free']['predictions']),
                                         values,stage,(receipts,costs),costs)
        docs['phase9'].append(score_document(gold[original['id']],results,obs,claims,stage,subject['family'],source) |
                              {'fusion_ms':ms, 'split':original['split'], 'scope':subject['entity']})
        print(f'PHASE9 {i+1}/100 API=0', flush=True)
    columns = {'H': ((735,0,33),(686,6,78)), 'I': ((681,0,9),(623,4,64)), 'phase9': ((560,14,466),(1029,0,11))}
    results = {panel:summary(data) for panel,data in docs.items()}
    for panel, expected in columns.items():
        actual = tuple(tuple(results[panel]['variants'][name]['metrics'].get(k,0) for k in ('correct','wrong','over_hold'))
                       for name in ('v2','staged'))
        require(actual==expected, f'frozen baselines do not reproduce for {panel}')
    store(OUTPUT/'replay.json', {'panels':results, 'documents':docs, 'new_api_calls':0, 'new_usd':'0'})
    check_original()
    require(all(digest(k)==v for k,v in pins.items()), 'original evidence changed during replay')


if __name__=='__main__':
    main(Path(sys.argv[1]).resolve(strict=True))

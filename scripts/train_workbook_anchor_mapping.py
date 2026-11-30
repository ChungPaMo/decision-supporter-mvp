"""Train a single-field resolver and test anchored and absent-field views of original tables."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from lightgbm import LGBMClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold, GroupShuffleSplit

from app.ingest.reference_learning import BUCKET_HEADER, VERSION, WITNESSED_FIELDS, anchored_choices
from app.ingest.reference_profiles import PROFILES, aliases
from train_workbook_db_mapping import cross_fitted_rows, learned_aliases, tables_from_gold, template_groups


def probes(tables, *, witnessed=False):
    for table in tables:
        if table.decision not in ('AUTO', 'PARTIAL'):
            continue
        for profile in PROFILES:
            if profile.document != table.category or len(profile.required) < 3:
                continue
            golden = set(table.labels)
            if not set(profile.required) <= golden or not (golden - {None, 'period'}) <= profile.fields.keys():
                continue
            policy = aliases(profile)
            fixed = {i: policy.get(c.normalized) for i, c in enumerate(table.columns) if policy.get(c.normalized)}
            if len(fixed.values()) != len(set(fixed.values())) or not set(profile.required) <= set(fixed.values()):
                continue
            for i, field in fixed.items():
                if field not in profile.required or table.labels[i] != field:
                    continue
                if witnessed and field not in WITNESSED_FIELDS:
                    continue
                open_columns = [j for j, col in enumerate(table.columns) if (j not in fixed or j == i)
                                and not (profile.wide and BUCKET_HEADER.fullmatch(col.name))]
                yield table.category, field, table.columns, open_columns, i
                # Remove the target from the admissible choices on this real table.
                yield table.category, field, table.columns, [j for j in open_columns if j != i], None
            break


def features(cases, vocabulary, *, witnessed=False):
    X, y, groups = [], [], []
    for category, field, columns, available, target in cases:
        bound = len(X)
        choices = list(anchored_choices(columns, field, vocabulary, category, available, require_witness=witnessed))
        X.extend(vector for _, vector in choices)
        y.extend(index == target for index, _ in choices)
        groups.append((bound, len(X), [index for index, _ in choices], target))
    return np.asarray(X, dtype=np.float32), np.asarray(y, dtype=np.int8), groups


def top_results(probabilities, groups):
    result = []
    for start, stop, columns, target in groups:
        order = sorted(zip(probabilities[start:stop], columns, strict=True), reverse=True)
        if not order:
            result.append((0., 0., None, target))
            continue
        score, picked = order[0]
        margin = score - order[1][0] if len(order) > 1 else score
        result.append((float(score), float(margin), picked, target))
    return result


def score_rows(ranked, threshold, margin):
    result = Counter(total=len(ranked))
    for score, lead, picked, target in ranked:
        offered = picked if score >= threshold and lead >= margin else None
        if target is None:
            result['protected'] += 1
            result['wrong_protected' if offered is not None else 'normal_hold'] += 1
        else:
            result['expected'] += 1
            result['hold' if offered is None else 'right' if offered == target else 'wrong_direct'] += 1
    return result


def threshold_for(ranked, precision=.97):
    above = sorted(entry[0] for entry in ranked if entry[2] is not None)
    if not above:
        return 1.01, 0.
    choices = sorted(set([.25, .5, .75, .9, *[above[int(point*(len(above)-1))] for point in np.linspace(0, 1, 41)]]))
    maximum, gate = (0, 0), (1.01, 0.)
    for threshold in choices:
        for margin in (0., .03, .08, .15, .25):
            counter = score_rows(ranked, threshold, margin)
            errors, good = counter['wrong_direct'] + counter['wrong_protected'], counter['right']
            if good >= 5 and good/(good+errors) >= precision and (good, -errors) > maximum:
                gate = float(threshold), margin
                maximum = good, -errors
    return gate


def logistic():
    return LogisticRegression(C=3, max_iter=350, random_state=111)


def lightgbm():
    return LGBMClassifier(n_estimators=65, num_leaves=15, max_depth=5, verbosity=-1, n_jobs=2, random_state=111)


def predict(model, subset):
    start = perf_counter()
    X, _, groups = subset
    probabilities = model.predict_proba(X)[:, 1] if len(X) else []
    return top_results(probabilities, groups), perf_counter() - start


def fit(create, data):
    x, y, _ = data
    return create().fit(x, y)


def prepared(tables, vocabulary):
    return features(probes(tables), vocabulary)


def compare(tables, family, *, witnessed=False, cross_fit=False):
    totals, folds, latencies = defaultdict(Counter), [], defaultdict(float)
    oof = defaultdict(list)
    groups = np.array([family[t.template] for t in tables])
    for n, (develop, test_ids) in enumerate(GroupKFold(n_splits=5).split(tables, groups=groups)):
        build, tune = next(GroupShuffleSplit(n_splits=1, test_size=.25, random_state=71+n).split(develop, groups=groups[develop]))
        training, calibration, testing = ([tables[i] for i in ix] for ix in (develop[build], develop[tune], test_ids))
        assert set(groups[develop]).isdisjoint(groups[test_ids])
        vocab = learned_aliases(training)
        train, cal, test = [features(probes(tables_, witnessed=witnessed), vocab, witnessed=witnessed)
                            for tables_ in (training, calibration, testing)]
        fit_data = cross_fitted_rows(training, family, prepared) if cross_fit else prepared(training, vocab) if witnessed else train
        fold = {'fit_pairs': len(train[0]), 'calibration_probes': len(cal[2]), 'test_probes': len(test[2]), 'results': {}}
        for label, create in (('lexical', None), ('logistic', logistic), ('LightGBM', lightgbm)):
            started = perf_counter()
            if create is None:
                def score(x):
                    return np.maximum.reduce([x[:, 0], x[:, 2], x[:, 3]]) if len(x) else []

                a, b = [top_results(score(part[0]), part[2]) for part in (cal, test)]
                inference = perf_counter() - started
                trained = 0.
            else:
                # Keep difficult controls even when the final acceptance condition requires a typed witness.
                model = fit(create, fit_data)
                trained = perf_counter() - started
                a, _ = predict(model, cal)
                b, inference = predict(model, test)
            control = threshold_for(a)
            counts = score_rows(b, *control)
            totals[label].update(counts)
            oof[label].extend(b)
            latencies[label] += inference
            fold['results'][label] = {'threshold':control, 'counts': dict(counts), 'fit_seconds': trained, 'inference_seconds': inference}
        folds.append(fold)
        print('Anchored fold', n+1, {k:v['counts'] for k,v in fold['results'].items()}, flush=True)
    return totals, folds, latencies, oof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('gold', type=Path)
    parser.add_argument('results', type=Path)
    parser.add_argument('--weights', type=Path)
    parser.add_argument('--witnessed', action='store_true')
    parser.add_argument('--cross-fit-features', action='store_true')
    args = parser.parse_args()
    if args.results.exists() or (args.weights and args.weights.exists()):
        parser.error('Choose fresh output paths.')
    tables = tables_from_gold(args.gold)
    family = template_groups(tables)
    totals, folds, timings, oof = compare(tables, family, witnessed=args.witnessed, cross_fit=args.cross_fit_features)
    summary = {'counts': dict(totals), 'folds': folds, 'inference_seconds': dict(timings), 'witnessed': args.witnessed}
    if args.weights:
        candidate = totals['logistic']
        errors = candidate['wrong_direct'] + candidate['wrong_protected']
        lexical = totals['lexical']
        if (args.witnessed and candidate['right'] and candidate['right'] / (candidate['right']+errors) >= .95
                and candidate['right'] >= lexical['right'] and errors <= lexical['wrong_direct'] + lexical['wrong_protected']):
            vocabulary = learned_aliases(tables)
            data = cross_fitted_rows(tables, family, prepared) if args.cross_fit_features else prepared(tables, vocabulary)
            started = perf_counter()
            model = fit(logistic, data)
            weights = {'version': VERSION, 'classifier': 'logistic', 'coefficients': model.coef_[0].tolist(),
                       'bias': float(model.intercept_[0]), 'gate': threshold_for(oof['logistic']), 'vocabulary': vocabulary}
            with args.weights.open('x', encoding='utf8', newline='\n') as handle:
                json.dump(weights, handle, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
                handle.write('\n')
            summary['weights'] = {'sha256':sha256(args.weights.read_bytes()).hexdigest(), 'fit_seconds': perf_counter()-started,
                                  'fit_pairs':len(data[0]), 'probe_count':len(data[2]), 'bytes':args.weights.stat().st_size,
                                  'gate':weights['gate']}
        else:
            summary['weights'] = {'decision': 'NOT_EXPORTED: logistic did not improve the lexical resolver at 95% precision'}
    with args.results.open('x', encoding='utf8') as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)
    print(dict(totals), summary.get('weights'), flush=True)


if __name__ == '__main__':
    main()

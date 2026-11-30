"""Fit and compare local mappers on grouped folds of the frozen workbook gold."""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from catboost import CatBoostClassifier
from lightgbm import LGBMClassifier, LGBMRanker
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from xgboost import XGBClassifier

from app.ingest.reference_learning import (BUCKET_HEADER, column_evidence, compatible,
                                           rank_probabilities, score_matrix)
from app.ingest.reference_profiles import PROFILES
from app.ingest.xlsx_layout import parse_selected_xlsx
from contracts.interfaces.xlsx import XlsxTableSelection
from build_workbook_db_gold import geometry, load_fixture
from verify_midterm_corpus import INBOX, verify_inbox


FIELDS = {category: tuple(sorted({field for profile in PROFILES if profile.document == category
                                 for field in (*profile.fields, *(['period'] if profile.wide else []))}))
          for category in sorted({profile.document for profile in PROFILES})}


@dataclass(frozen=True)
class Table:
    template: str
    category: str
    columns: list
    labels: tuple
    actions: tuple
    decision: str

    @property
    def fields(self):
        return FIELDS.get(self.category, ())


def tables_from_gold(path):
    gold = load_fixture(path)
    assert {doc['file']: doc['sha256'] for doc in gold['documents']} == verify_inbox()
    keyed = defaultdict(list)
    for key, row in zip(gold['keys'], gold['candidates'], strict=True):
        keyed[key[0], geometry(key[3])].append(row)
    tables = []
    for doc in gold['documents']:
        raw = (INBOX / doc['file']).read_bytes()
        for scope in doc['tables']:
            selection = XlsxTableSelection(source_sha256=doc['sha256'], **{
                key: value for key, value in scope['range'].items() if key in XlsxTableSelection.model_fields})
            parsed = parse_selected_xlsx(doc['file'], raw, selection).sheets[0]
            candidates = keyed[doc['file'], geometry(scope['range'])]
            reference = next((row for row in candidates if row['target_table'] == 'workbook_reference_record'), None)
            expected = {col['col']: col.get('db_field') for col in reference['columns']} if reference else {}
            legacy = {col['col']: col['state'] for col in scope['columns']}
            observed = column_evidence(parsed)
            assert [head.col for head in parsed.header] == [c['col'] for c in scope['columns']]
            tables.append(Table(doc['template'], doc['category'], observed, tuple(expected.get(h.col) for h in parsed.header),
                                tuple(legacy[h.col] for h in parsed.header),
                                reference['decision'] if reference else (candidates[0]['decision'] if candidates else 'NON_TARGET')))
    assert len(tables) == 422 and sum(len(t.labels) for t in tables) == 3605
    assert sum(y is not None for t in tables for y in t.labels) == 2903
    return tables


def template_groups(tables):
    parents = {t.template: t.template for t in tables}

    def root(t):
        while t != parents[t]:
            t = parents[t]
        return t

    signatures = defaultdict(set)
    for table in tables:
        signature = tuple('#period' if BUCKET_HEADER.fullmatch(c.name) else c.normalized for c in table.columns)
        signatures[table.template].add(signature)
    templates = sorted(signatures)
    for i, left in enumerate(templates):
        for right in templates[i+1:]:
            similar = any(a == b or (abs(len(a)-len(b)) <= 1 and len(a) >= 5
                                      and SequenceMatcher(None, a, b, autojunk=False).ratio() >= .9)
                          for a in signatures[left] for b in signatures[right])
            if similar:
                parents[root(right)] = root(left)
    return {key: root(key) for key in templates}


def learned_aliases(tables):
    vocabulary = defaultdict(Counter)
    for table in tables:
        for column, field in zip(table.columns, table.labels, strict=True):
            if column.normalized and field:
                vocabulary[field][column.normalized] += 1
    return {field: [alias for alias, _ in counter.most_common(64)] for field, counter in sorted(vocabulary.items())}


def pair_arrays(tables, vocabulary, context=True):
    xs, ys, sizes = [], [], []
    for t in tables:
        if not t.fields:
            continue
        xs.extend(score_matrix(t.columns, t.fields, vocabulary, t.category, context=context))
        for target in t.labels:
            ys.extend(field == target for field in t.fields)
            sizes.append(len(t.fields))
    return np.asarray(xs, dtype=np.float32), np.asarray(ys, dtype=np.int8), sizes


def cross_fitted_rows(tables, families, prepare):
    """Train against features produced without aliases from the same layout family."""
    group = [families[t.template] for t in tables]
    blocks = [prepare([tables[i] for i in held], learned_aliases([tables[i] for i in known]))
              for known, held in GroupKFold(n_splits=3).split(tables, groups=group)]
    populated = [block for block in blocks if len(block[0])]
    return (np.concatenate([block[0] for block in populated]), np.concatenate([block[1] for block in populated]),
            sum((block[2] for block in blocks), []))


def column_vectors(tables, *, use_context=True):
    vectors = []
    for t in tables:
        for i, c in enumerate(t.columns):
            x = {f'profile{i}': p for i, p in enumerate(c.profile)}
            x.update({f'gram:{c.normalized[j:j+n]}': 1 for n in (2, 3) for j in range(len(c.normalized)-n+1)})
            x['category=' + t.category] = 1
            if use_context:
                x['relative_position'] = i / max(1, len(t.columns) - 1)
                x.update({f'neighbor={h.normalized}': .4 for h in t.columns if h is not c and h.normalized})
            vectors.append(x)
    return vectors


def rank_columns(tables, scores):
    start = 0
    ranked = []
    for t in tables:
        count = len(t.fields)*len(t.columns)
        if not count:
            ranked.extend([] for _ in t.columns)
        else:
            columns = rank_probabilities(scores[start:start+count], t.columns, t.fields)
            ranked.extend([(field, score) for field, score in ranks if compatible(column, field)]
                          for column, ranks in zip(t.columns, columns, strict=True))
        start += count
    assert start == len(scores)
    return ranked


def decisions(ranking, threshold, margin):
    return [row[0][0] if row and row[0][1] >= threshold and
            (len(row) == 1 or row[0][1] - row[1][1] >= margin) else None for row in ranking]


def evaluate(picks, gold, ranking=None):
    counts = Counter(columns=len(gold), expected=sum(field is not None for field in gold))
    for pick, expected in zip(picks, gold, strict=True):
        counts['right' if pick is not None and pick == expected else 'wrong_direct' if pick and expected else
               'wrong_protected' if pick else 'hold' if expected else 'normal_hold'] += 1
    if ranking is not None:
        counts['top3'] = sum(field is not None and field in {f for f, _ in row[:3]}
                             for row, field in zip(ranking, gold, strict=True))
    return counts


def calibrate(ranking, labels, *, target=.95):
    top = sorted(row[0][1] for row in ranking if row)
    thresholds = sorted(set([float('-inf'), *(float(top[int(q * (len(top)-1))]) for q in np.linspace(0, 1, 31))])) if top else []
    margins = [0., .01, .03, .06, .10, .17, .25]
    chosen = (float('inf'), 0.)
    best = (0, 0)
    for threshold in thresholds:
        for margin in margins:
            result = evaluate(decisions(ranking, threshold, margin), labels)
            errors = result['wrong_direct'] + result['wrong_protected']
            if result['right'] and result['right']/(result['right'] + errors) >= target and (result['right'], -errors) > best:
                best = result['right'], -errors
                chosen = threshold, margin
    return chosen


def labels(tables):
    return [label for t in tables for label in t.labels]


def hard_weights(X, y):
    strongest = np.maximum(X[:, 0], X[:, 3])
    return np.where(y == 1, 2., np.where(strongest >= .55, 2.2, .65))


def makers():
    return {
        'pair_logistic': lambda: LogisticRegression(C=2, max_iter=400, random_state=7),
        'LightGBM': lambda: LGBMClassifier(n_estimators=85, num_leaves=23, n_jobs=2, verbosity=-1, random_state=7),
        'CatBoost': lambda: CatBoostClassifier(iterations=95, depth=5, learning_rate=.11, thread_count=2,
                                               allow_writing_files=False, verbose=False, random_seed=7),
        'HGB': lambda: HistGradientBoostingClassifier(max_iter=85, max_leaf_nodes=23, random_state=7),
        'XGBoost': lambda: XGBClassifier(n_estimators=95, max_depth=5, tree_method='hist', n_jobs=2, random_state=7),
        'LambdaRank': lambda: LGBMRanker(objective='lambdarank', n_estimators=85, num_leaves=23, n_jobs=2, verbosity=-1,
                                       random_state=7, label_gain=[0, 1]),
        'table_relation_HGB': lambda: HistGradientBoostingClassifier(max_iter=95, max_leaf_nodes=25, random_state=7),
    }


def multiclass_scores(train, cal, test):
    vectorizer = DictVectorizer()
    X = vectorizer.fit_transform(column_vectors(train))
    model = LogisticRegression(C=3, max_iter=225, random_state=7).fit(X, [x or '' for x in labels(train)])
    all_labels = dict(zip(model.classes_, range(len(model.classes_)), strict=True))
    predictions = []
    for tables in (cal, test):
        prob = model.predict_proba(vectorizer.transform(column_vectors(tables)))
        i = 0
        ranked = []
        for t in tables:
            for column in t.columns:
                ranked.append(sorted(((f, prob[i, all_labels[f]]) for f in t.fields if f in all_labels and compatible(column, f)),
                                     key=lambda pick: (-pick[1], pick[0])))
                i += 1
        predictions.append(ranked)
    return predictions


def predict_actions(train, test):
    vectorizer = DictVectorizer()
    train_features = vectorizer.fit_transform(column_vectors(train))
    test_features = vectorizer.transform(column_vectors(test))
    model = LogisticRegression(C=2, max_iter=200, random_state=7).fit(train_features, [v for t in train for v in t.actions])
    expected = [v for t in test for v in t.actions]
    observed = model.predict(test_features)
    return Counter({key: int(sum(x == key and x == y for x, y in zip(expected, observed, strict=True))) for key in set(expected)})


def separate_gate(training_rank, training_truth, ranking):
    def features(row):
        return (row[0][1], row[0][1] - row[1][1] if len(row) > 1 else 1., len(row)) if row else (0., 0., 0.)
    label = [bool(row and row[0][0] == expected) for row, expected in zip(training_rank, training_truth, strict=True)]
    if len(set(label)) < 2:
        return ranking
    gate = LogisticRegression(C=1, max_iter=150).fit([features(row) for row in training_rank], label)
    belief = gate.predict_proba([features(row) for row in ranking])[:, 1]
    return [[(row[0][0], belief[i]), *[(name, min(score, belief[i])) for name, score in row[1:]]] if row else []
            for i, row in enumerate(ranking)]


def combine(rank_sets):
    return [sorted(((field, np.mean([dict(row).get(field, 0.) for row in column_ranks]))
                    for field in set().union(*(dict(row) for row in column_ranks))), key=lambda pair: (-pair[1], pair[0]))
            for column_ranks in zip(*rank_sets, strict=True)]


def compare(tables, groups, *, cross_fit=False):
    group_ids = np.array([groups[t.template] for t in tables])
    counts, history, timings = defaultdict(Counter), [], defaultdict(float)
    for fold, (develop, test_ids) in enumerate(GroupKFold(n_splits=5).split(tables, groups=group_ids)):
        fit, tune = next(GroupShuffleSplit(n_splits=1, test_size=.25, random_state=71+fold).split(develop, groups=group_ids[develop]))
        train, cal, test = ([tables[i] for i in ix] for ix in (develop[fit], develop[tune], test_ids))
        assert not (set(group_ids[develop]) & set(group_ids[test_ids]))
        assert not (set(group_ids[develop[fit]]) & set(group_ids[develop[tune]]))
        vocab = learned_aliases(train)
        train_arrays = cross_fitted_rows(train, groups, pair_arrays) if cross_fit else pair_arrays(train, vocab)
        cal_arrays, test_arrays = (pair_arrays(subset, vocab) for subset in (cal, test))
        cal_labels, test_labels = labels(cal), labels(test)
        fold_metrics = {}

        def collect(name, cal_ranking, test_ranking, preferred=None):
            threshold, margin = preferred or calibrate(cal_ranking, cal_labels)
            predictions = decisions(test_ranking, threshold, margin)
            result = evaluate(predictions, test_labels, test_ranking)
            counts[name].update(result)
            fold_metrics[name] = {'scores': dict(result), 'threshold': threshold if np.isfinite(threshold) else str(threshold),
                                  'margin': float(margin)}

        def lexical(values):
            return np.maximum.reduce([values[:, 0], values[:, 2] * .85, values[:, 6] * .95])

        collect('lexical_train_only', rank_columns(cal, lexical(cal_arrays[0])), rank_columns(test, lexical(test_arrays[0])))
        ensemble = []
        for name, create in makers().items():
            start = perf_counter()
            model = create()
            X, y, size = train_arrays
            cx, tx = cal_arrays[0], test_arrays[0]
            if name == 'HGB':
                X, cx, tx = X[:, :36], cx[:, :36], tx[:, :36]
            if name == 'LambdaRank':
                model.fit(X, y, group=size)
                cal_score, test_score = model.predict(cx), model.predict(tx)
            else:
                model.fit(X, y, sample_weight=hard_weights(X, y) if name in ('LightGBM', 'table_relation_HGB') else None)
                cal_score, test_score = model.predict_proba(cx)[:, 1], model.predict_proba(tx)[:, 1]
            timings[name] += perf_counter() - start
            first, second = rank_columns(cal, cal_score), rank_columns(test, test_score)
            collect(name, first, second)
            if name in ('LightGBM', 'CatBoost', 'table_relation_HGB'):
                ensemble.append((first, second))
            if name == 'LightGBM':
                cut = max(1, len(cal_ranking := first)//2)
                threshold_set = separate_gate(cal_ranking[:cut], cal_labels[:cut], cal_ranking[cut:])
                measured = separate_gate(cal_ranking[:cut], cal_labels[:cut], second)
                collect('LightGBM_separate_gate', threshold_set, measured,
                        preferred=calibrate(threshold_set, cal_labels[cut:]))
        start = perf_counter()
        collect('role_multiclass', *multiclass_scores(train, cal, test))
        timings['role_multiclass'] += perf_counter() - start
        collect('ensemble', combine([pair[0] for pair in ensemble]), combine([pair[1] for pair in ensemble]))
        actions = predict_actions(train, test)
        history.append({'fold': fold+1, 'train_tables': len(train), 'calibration_tables': len(cal), 'test_tables': len(test),
                        'train_columns': len(labels(train)), 'calibration_columns': len(cal_labels),
                        'test_templates': sorted({t.template for t in test}), 'models': fold_metrics,
                        'action_correct_by_label': dict(actions)})
        print('Fold', fold+1, {name: (v['scores'].get('right', 0), v['scores'].get('hold', 0)) for name, v in fold_metrics.items()}, flush=True)
    return {'groups': groups, 'counts': dict(counts), 'folds': history, 'model_seconds': dict(timings), 'cross_fitted_features':cross_fit}


def route_benchmark(path, families):
    """Fit table destinations and registration decisions without giving the route to the classifier."""
    gold = load_fixture(path)
    documents = {d['file']: d for d in gold['documents']}
    records = defaultdict(list)
    areas = {}
    for key, row in zip(gold['keys'], gold['candidates'], strict=True):
        identity = key[0], geometry(key[3])
        areas[identity] = key[3]
        records[identity].append((row['target_table'] or 'outside', row['decision']))
    features, route, action, groups = [], [], [], []
    for (name, span), decisions_ in records.items():
        doc = documents[name]
        parsed = parse_selected_xlsx(name, (INBOX / name).read_bytes(), XlsxTableSelection.model_validate(areas[name, span])).sheets[0]
        cols = column_evidence(parsed)
        x = {f'column:{c.normalized}': 1 for c in cols if c.normalized}
        x.update({f'char:{c.normalized[i:i+3]}': .5 for c in cols for i in range(len(c.normalized)-2)})
        x.update({f'profile{i}': float(np.mean([c.profile[i] for c in cols])) for i in range(len(cols[0].profile))})
        x.update({'category=' + doc['category']: 1, 'rows': min(len(parsed.rows), 100)/100, 'columns': len(cols)/64})
        features.append(x)
        route.append('|'.join(sorted({r for r, _ in decisions_})))
        action.append('|'.join(sorted({status for _, status in decisions_})))
        groups.append(families[doc['template']])
    measurements = []
    for train, test in GroupKFold(n_splits=5).split(features, groups=groups):
        vectorizer = DictVectorizer()
        X = vectorizer.fit_transform([features[i] for i in train])
        Y = vectorizer.transform([features[i] for i in test])
        counts = {'tables':len(test)}
        for name, targets in (('target_table_set', route), ('registration_state_set', action)):
            model = LogisticRegression(C=2, max_iter=300, random_state=17).fit(X, [targets[i] for i in train])
            counts[name] = int(sum(model.predict(Y) == [targets[i] for i in test]))
        measurements.append(counts)
    return {'physical_ranges': len(records), 'candidate_labels': len(gold['keys']), 'folds': measurements,
            'totals': {key: sum(item[key] for item in measurements) for key in measurements[0]}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('gold', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--gates-only', action='store_true')
    parser.add_argument('--cross-fit-features', action='store_true')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new output file.')
    tables = tables_from_gold(args.gold)
    groups = template_groups(tables)
    result = route_benchmark(args.gold, groups) if args.gates_only else compare(tables, groups, cross_fit=args.cross_fit_features)
    print(result.get('counts', result.get('totals')), flush=True)
    with args.output.open('x', encoding='utf8') as output:
        json.dump(result, output, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    main()

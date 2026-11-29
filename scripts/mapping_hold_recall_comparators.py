"""Additional CPU retrieval and ranking baselines on the frozen HOLD-recall panel."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace

import numpy as np
from scipy.special import expit
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from evaluate_mapping_hold_recall import OUT, P5, P6, DATA, ROOT, direct_labels, flatten, matrix_features, rank_metrics
from evaluate_mapping_phase6 import setup
from evaluate_mapping_embeddings import OnnxEncoder
from evaluate_mapping_research import write
from mapping_hold_recall_data import VERSION, build_panels, panel_manifest
from mapping_phase6_data import read_panel
from mapping_phase6_rank import build_frames, ordered
from mapping_research_features import CATALOG
from mapping_research_neural import embed_set, embed_scores


def focal(raw, data_or_labels):
    # Gradient of binary focal loss (gamma=2), with a positive Hessian floor for tree fitting.
    labels = data_or_labels.get_label()
    sign = 2 * labels - 1
    p = np.clip(expit(sign * raw), 1e-7, 1 - 1e-7)
    q = 1 - p
    log_p = np.log(p)
    grad = sign * (2 * p * q**2 * log_p - q**3)
    hess = p * q * (2 * q**2 * log_p - 4 * p * q * log_p + 5 * q**2)
    return grad, np.maximum(hess, 1e-5)


def run(action):
    docs_by_split = build_panels()
    manifest = panel_manifest(docs_by_split)
    recorded = json.loads((OUT / 'new-panel-manifest.json').read_bytes())
    if recorded != {'version': VERSION, 'splits': manifest}:
        raise ValueError('Frozen panels differ from the comparator inputs')
    lex, base, _, alias, _, _ = setup(SimpleNamespace(phase5=P5, output=P6, data=DATA))
    docs = docs_by_split['independent']
    held = build_frames(docs, lex, base, alias)
    results = {}
    if action == 'rank':
        import lightgbm as lgb
        from catboost import CatBoostRanker

        train_docs = read_panel(P6, 'development')[0] + docs_by_split['train']
        train = build_frames(train_docs, lex, base, alias)
        x = np.concatenate([flatten(matrix_features(f)) for f in train])
        y = np.concatenate([direct_labels(d, f.item.fields).ravel() for d, f in zip(train_docs, train, strict=True)])
        group_sizes = [len(f.item.fields) for f in train for _ in f.item.headers]
        group_ids = np.repeat(np.arange(len(group_sizes)), group_sizes)
        source_scores = np.concatenate([f.raw.ravel() for f in train])
        difficult = np.flatnonzero((y == 1) & (source_scores < .78))
        params = {'learning_rate': .08, 'num_leaves': 16, 'min_data_in_leaf': 14, 'verbosity': -1,
                  'seed': 297, 'num_threads': 2, 'force_col_wise': True}
        starters = {
            'LightGBM_binary': lambda: lgb.train({**params, 'objective': 'binary'}, lgb.Dataset(x, y), num_boost_round=85),
            'LightGBM_LambdaRank': lambda: lgb.train({**params, 'objective': 'lambdarank'},
                lgb.Dataset(x, y, group=group_sizes), num_boost_round=85),
            'LightGBM_focal': lambda: lgb.train({**params, 'objective': focal}, lgb.Dataset(x, y), num_boost_round=85),
            'LightGBM_oversample_hard_positives': lambda: lgb.train({**params, 'objective': 'binary'},
                lgb.Dataset(np.concatenate((x, x[difficult], x[difficult])), np.concatenate((y, y[difficult], y[difficult]))),
                num_boost_round=85),
            'CatBoost_PairLogit': lambda: CatBoostRanker(iterations=85, depth=5, learning_rate=.08, thread_count=2,
                random_seed=297, loss_function='PairLogit', verbose=False, allow_writing_files=False).fit(x, y, group_id=group_ids),
        }
        matrices = {}
        for name, fit in starters.items():
            started = perf_counter()
            model = fit()
            train_ms = (perf_counter() - started) * 1000
            started = perf_counter()
            scores = [np.asarray(model.predict(flatten(matrix_features(f)))).reshape(f.raw.shape) for f in held]
            matrices[name] = scores
            results[name] = {'training_ms': train_ms, 'inference_ms': (perf_counter() - started) * 1000,
                             'score_sha256': sha256(b''.join(m.astype('<f8').tobytes() for m in scores)).hexdigest(),
                             **measure(docs, held, scores)}
        source_ranks = []
        for frame, lgbm, focal_scores in zip(held, matrices['LightGBM_binary'], matrices['LightGBM_focal'], strict=True):
            fused = np.zeros_like(frame.raw)
            for values in (frame.raw, lgbm, focal_scores):
                tops = np.argsort(-values, axis=1, kind='stable')[:, :3]
                np.add.at(fused, (np.arange(len(tops))[:, None], tops), 1 / np.arange(3, 3 + tops.shape[1]))
            source_ranks.append(fused)
        results['RRF_union_of_three_top3_lists'] = measure(docs, held, source_ranks, selected=True)
        results['evidence_and_entity_models'] = local_ablation(train_docs, train, docs, held)
    else:
        encoder = OnnxEncoder(ROOT / 'models' / 'e5', 'e5', 2)
        cache = OUT / 'e5-vectors'
        cache.mkdir(exist_ok=True)
        for mode in ('header', 'neighbors'):
            source, targets, measured = embed_set(encoder, docs, mode, cache, 12)
            raw = embed_scores(source, targets, docs)
            # CATALOG iteration order is aligned explicitly to the benchmark's field order.
            scores = [m[:, [tuple(CATALOG[d['entity']]).index(field) for field in f.item.fields]]
                      for d, f, m in zip(docs, held, raw, strict=True)]
            results['E5_' + mode] = {'snapshot': encoder.revision, 'vectors': measured, **measure(docs, held, scores)}
    write(OUT / f'comparators-{action}.json', {'dataset_sha': manifest['independent']['sha256'], 'models': results})


def local_ablation(train_docs, train, docs, held):
    def pair_features(frame, omitted):
        # Keep the historical HGB score separate, so an ablation only claims an incremental feature effect.
        boxes = {
            'header': frame.schema, 'value_type': frame.instance, 'business': frame.cues[:, :, None],
            'neighborhood': np.stack((frame.neighborhood, frame.item.relations), axis=-1),
            'examples': frame.alias[:, :, None], 'base_hgb': frame.raw[:, :, None],
        }
        return flatten(np.concatenate([block for name, block in boxes.items() if name != omitted], axis=-1))

    def fit_for(items, frames, omitted):
        y = np.concatenate([direct_labels(d, f.item.fields).ravel() for d, f in zip(items, frames, strict=True)])
        x = np.concatenate([pair_features(f, omitted) for f in frames])
        return LogisticRegression(C=2., max_iter=350).fit(x, y)

    result = {}
    for skip in ('none', 'header', 'value_type', 'business', 'neighborhood', 'examples', 'base_hgb'):
        model = fit_for(train_docs, train, skip)
        matrices = [model.predict_proba(pair_features(f, skip))[:, 1].reshape(f.raw.shape) for f in held]
        result['without_' + skip if skip != 'none' else 'all'] = measure(docs, held, matrices)
    specialists = {}
    for entity in sorted(CATALOG):
        paired = [(d, f) for d, f in zip(train_docs, train, strict=True) if d['entity'] == entity]
        filtered_doc, filtered_frame = zip(*paired, strict=True)
        specialists[entity] = fit_for(filtered_doc, filtered_frame, 'none')
    predictions = [specialists[f.item.entity].predict_proba(pair_features(f, 'none'))[:, 1].reshape(f.raw.shape)
                   for f in held]
    result['entity_specialists'] = measure(docs, held, predictions)
    return result


def measure(docs, frames, scores, *, selected=False):
    pools = [m > 0 if selected else np.ones_like(m, dtype=bool) for m in scores]
    return {
        'raw': rank_metrics(docs, frames, [ordered(m, pool) for m, pool in zip(scores, pools, strict=True)]),
        'semantic_filtered': rank_metrics(docs, frames, [ordered(m, f.semantic & pool)
                                                        for m, f, pool in zip(scores, frames, pools, strict=True)]),
        'type_role_filtered': rank_metrics(docs, frames, [ordered(m, f.ready & pool)
                                                        for m, f, pool in zip(scores, frames, pools, strict=True)]),
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('rank', 'embedding'))
    with threadpool_limits(limits=2):
        run(parser.parse_args().action)

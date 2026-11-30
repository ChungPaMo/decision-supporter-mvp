"""Evaluate previously cached E5, BGE and Cross-Encoder weights on the same grouped corpus."""
import argparse
from collections import defaultdict, Counter
from hashlib import file_digest
import json
from pathlib import Path
from time import perf_counter

import numpy as np
from rapidfuzz.fuzz import ratio
from sklearn.model_selection import GroupKFold, GroupShuffleSplit

from app.ingest.reference_learning import compatible, description
from evaluate_mapping_embeddings import OnnxEncoder
from mapping_research_neural import CrossEncoder
from train_workbook_db_mapping import calibrate, decisions, evaluate, labels, tables_from_gold, template_groups


def encode(encoder, texts, query):
    return np.concatenate([encoder.embed(texts[i:i+16], query) for i in range(0, len(texts), 16)])


def identity(directory):
    files = {}
    for name in ('model.onnx', 'tokenizer.json'):
        with (directory / name).open('rb') as handle:
            files[name] = file_digest(handle, 'sha256').hexdigest()
    return files, (directory / 'revision.txt').read_text(encoding='ascii').strip()


def rank_embeddings(tables, vectors, reference, ids, field_ids):
    result = []
    for table in tables:
        fields = [field_ids[f] for f in table.fields]
        for column in table.columns:
            if not fields or not column.name:
                result.append([])
                continue
            similarity = reference[fields] @ vectors[ids[column.name]]
            result.append(sorted([(f, float(s)) for f, s in zip(table.fields, similarity, strict=True) if compatible(column, f)],
                                 key=lambda x: (-x[1], x[0])))
    return result


def validate_grouped(tables, families, rankings):
    group = np.array([families[t.template] for t in tables])
    offsets = np.cumsum([0, *(len(t.columns) for t in tables)])
    counts, folds = Counter(), []
    for fold, (develop, test_ids) in enumerate(GroupKFold(n_splits=5).split(tables, groups=group)):
        _, tune = next(GroupShuffleSplit(n_splits=1, test_size=.25, random_state=71+fold).split(develop, groups=group[develop]))
        cal_ids = develop[tune]
        cal = [row for i in cal_ids for row in rankings[offsets[i]:offsets[i+1]]]
        test = [row for i in test_ids for row in rankings[offsets[i]:offsets[i+1]]]
        settings = calibrate(cal, labels([tables[i] for i in cal_ids]))
        outcome = evaluate(decisions(test, *settings), labels([tables[i] for i in test_ids]), test)
        folds.append(dict(outcome))
        counts.update(outcome)
    return {'counts': dict(counts), 'folds': folds}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('gold', type=Path)
    parser.add_argument('model_root', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new output file.')
    tables = tables_from_gold(args.gold)
    families = template_groups(tables)
    heads = list(dict.fromkeys(c.name for t in tables if t.fields for c in t.columns if c.name))
    labels_ = sorted({f for t in tables for f in t.fields})
    queried = {head: i for i, head in enumerate(heads)}
    field_ids = {field: i for i, field in enumerate(labels_)}
    fields = [description(field) for field in labels_]
    result, ranks = {}, {}
    for label, dirname in [('e5', 'e5'), ('bge', 'bge-q4')]:
        directory = args.model_root / dirname
        started = perf_counter()
        encoder = OnnxEncoder(directory, label, 2, **({'artifact_identity': identity(directory)} if label == 'bge' else {}))
        vectors = encode(encoder, heads, True)
        reference = encode(encoder, fields, False)
        ranked = rank_embeddings(tables, vectors, reference, queried, field_ids)
        ranks[label] = ranked
        result[dirname] = dict(validate_grouped(tables, families, ranked), seconds=perf_counter()-started,
                               bytes=encoder.bytes, revision=encoder.revision)
        del encoder
        print(dirname, result[dirname]['counts'], flush=True)
    start = perf_counter()
    cross = CrossEncoder(args.model_root / 'bge-reranker', 2)
    pairs = set()
    shortlist = []
    for column, e5, bge in zip((c for t in tables for c in t.columns), ranks['e5'], ranks['bge'], strict=True):
        available = set(f for f, _ in e5[:3]) | set(f for f, _ in bge[:3])
        if e5:
            available |= {f for f, _ in sorted(e5, key=lambda row: -ratio(column.name.casefold(), description(row[0]).casefold()))[:2]}
        keys = [(column.name, f) for f in sorted(available)]
        pairs.update(keys)
        shortlist.append(keys)
    keys = sorted(pairs)
    scores = {}
    for i in range(0, len(keys), 24):
        batch = keys[i:i+24]
        prediction = cross.predict([(name, description(field)) for name, field in batch])
        scores.update((key, float(value)) for key, value in zip(batch, prediction, strict=True))
    ranked = [sorted(((key[1], scores[key]) for key in available), key=lambda x: (-x[1], x[0])) for available in shortlist]
    result['CrossEncoder shortlist'] = dict(validate_grouped(tables, families, ranked), seconds=perf_counter()-start,
                                             pairs=len(scores), identity=cross.identity)
    print('CrossEncoder', result['CrossEncoder shortlist']['counts'], flush=True)
    with args.output.open('x', encoding='utf8') as out:
        json.dump(result, out, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    main()

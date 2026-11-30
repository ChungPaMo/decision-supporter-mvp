"""Development-fit comparisons on the original XLSX gold, including constrained whole-table assignment."""
import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path
from time import perf_counter
import json
import re

import numpy as np
from rapidfuzz import fuzz
from rapidfuzz.distance import JaroWinkler, Levenshtein
from scipy.optimize import linear_sum_assignment
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

from app.ingest.mapping import norm_header
from app.ingest.reference_learning import BUCKET_HEADER, description
from train_workbook_db_mapping import (calibrate, decisions, evaluate, hard_weights, labels, learned_aliases,
                                      makers, pair_arrays, rank_columns, tables_from_gold)


def document_terms(text, mode):
    if mode == 'word':
        return re.findall(r'[^\W_]+', text.casefold())
    plain = norm_header(text)
    return [plain[i:i+n] for n in (2, 3) for i in range(len(plain)-n+1)]


def sparse_scores(tables, lexicon, variant):
    fields = sorted(lexicon)
    sources = list(dict.fromkeys(c.name for t in tables for c in t.columns))
    index = {name:i for i,name in enumerate(sources)}
    targets = [' '.join((description(field), *lexicon[field])) for field in fields]
    if variant.startswith('TF-IDF'):
        mode = variant.split()[-1]
        vectorizer = TfidfVectorizer(analyzer=lambda text: document_terms(text, mode))
        matrix = vectorizer.fit_transform(targets)
        scores = (vectorizer.transform(sources) @ matrix.T).toarray()
    else:
        corpus = [Counter(document_terms(text, 'char')) for text in targets]
        counts = Counter(word for row in corpus for word in row)
        avg = np.mean([sum(row.values()) for row in corpus])
        scores = np.zeros((len(sources), len(fields)))
        for i, source in enumerate(sources):
            for j, row in enumerate(corpus):
                norm = 1.2 * (.25 + .75 * sum(row.values()) / avg)
                scores[i,j] = sum(np.log1p((len(corpus)-counts[w]+.5)/(counts[w]+.5)) * (row[w]*2.2)/(row[w]+norm)
                                  for w in set(document_terms(source, 'char')) & row.keys())
        scores /= np.maximum(1, scores.max(axis=1, keepdims=True))
    by_field = dict(zip(fields, range(len(fields)), strict=True))
    return np.asarray([scores[index[c.name], by_field[field]] for t in tables for c in t.columns for field in t.fields])


def text_similarity(tables, voc, algorithm):
    score = {'Exact': lambda left, right: float(left == right),
             'Alias': lambda left, right: float(left == right),
             'RapidFuzz': lambda left, right: fuzz.ratio(left, right)/100,
             'Levenshtein': Levenshtein.normalized_similarity,
             'Jaro-Winkler': JaroWinkler.normalized_similarity}[algorithm]
    flattened = []
    for table in tables:
        for c in table.columns:
            for field in table.fields:
                choices = (norm_header(field),) if algorithm == 'Exact' else voc.get(field, ())
                value = max((score(c.normalized, target) for target in choices), default=0.)
                if algorithm == 'Alias' and field == 'period' and BUCKET_HEADER.fullmatch(c.name):
                    value = 1.
                flattened.append(value)
    return np.asarray(flattened)


def roles(tables, ranking, gate):
    """Allow repeated period columns and separate no-match slots in rectangular assignment."""
    picks, start = [], 0
    threshold, margin = gate
    for table in tables:
        count = len(table.columns)
        candidates = ranking[start:start+count]
        slots = [f for f in table.fields if f != 'period'] + ['period'] * count + [None] * count
        score = np.full((count, len(slots)), -1e6)
        for i, row in enumerate(candidates):
            evidence = dict(row)
            for j, field in enumerate(slots):
                if field is None:
                    score[i,j] = threshold
                elif field in evidence and evidence[field] >= threshold:
                    score[i,j] = evidence[field]
            if len(row) > 1 and row[0][1] - row[1][1] < margin:
                score[i,:-count] = -1e6
        pos, matches = linear_sum_assignment(score, maximize=True)
        assert list(pos) == list(range(count))
        picks.extend(slots[choice] for choice in matches)
        start += count
    return picks


def normalize_query(values, widths):
    sections, start = [], 0
    for width in widths:
        row = values[start:start+width]
        spread = row.max() - row.min()
        sections.append((row-row.min())/spread if spread > 0 else np.zeros(width))
        start += width
    return np.concatenate(sections)


def rrf(arrays, widths):
    start, fused = 0, []
    for width in widths:
        result = np.zeros(width)
        for values in arrays:
            row = values[start:start+width]
            ranks = np.searchsorted(-np.sort(row)[::-1], -row)
            result += 1/(4+ranks)
        fused.extend(result/len(arrays))
        start += width
    return np.asarray(fused)


def fit_projection(features, sizes, y, train_mode, output):
    """Fine-tune a shared projection of existing source and destination embeddings."""
    import torch
    torch.set_num_threads(2)
    torch.manual_seed(77)
    sources, destinations, row_ids, field_ids, similarity = features
    source_tensor, field_tensor = (torch.from_numpy(v.astype(np.float32)) for v in (sources,destinations))
    model = torch.nn.Linear(sources.shape[1],32,bias=False)
    optimizer = torch.optim.AdamW(model.parameters(), lr=.012)
    positives = np.flatnonzero(y)
    offsets = np.cumsum([0, *sizes])
    query_ids = np.searchsorted(offsets[1:], positives, side='right')
    negative = []
    for index, query in zip(positives, query_ids, strict=True):
        choices = [j for j in range(offsets[query], offsets[query+1]) if j != index]
        negative.append(sorted(choices, key=lambda j: -float(similarity[j]))[:3])
    selected = np.asarray([row for row in negative])
    gold = torch.tensor(y.astype(np.float32))
    def affinity():
        left = torch.nn.functional.normalize(model(source_tensor),dim=1)
        right = torch.nn.functional.normalize(model(field_tensor),dim=1)
        return (left[row_ids]*right[field_ids]).sum(1)

    for _ in range(22):
        optimizer.zero_grad()
        scores = affinity()
        if train_mode == 'contrastive':
            loss = (5*gold*(1-scores).square() + (1-gold)*(scores-.2).relu().square()).mean()
        elif train_mode == 'triplet':
            loss = torch.nn.functional.relu(.25 + scores[selected[:,0]] - scores[positives]).mean()
        else:
            logits = torch.cat([scores[positives,None], scores[selected]], dim=1) / .15
            loss = torch.nn.functional.cross_entropy(logits, torch.zeros(len(logits), dtype=torch.long))
        loss.backward()
        optimizer.step()
    with output.open('xb') as handle:
        np.save(handle,model.weight.detach().numpy(),allow_pickle=False)
    with torch.no_grad():
        return affinity().numpy(), {'file':output.name, 'bytes':output.stat().st_size,
                                   'sha256':sha256(output.read_bytes()).hexdigest(),'loss':float(loss.detach())}


def dense_arrays(tables, model_dir):
    import psutil
    from evaluate_workbook_db_neural import encode, identity
    from evaluate_mapping_embeddings import OnnxEncoder

    def rss():
        return psutil.Process().memory_info().rss

    heads = list(dict.fromkeys(c.name for t in tables if t.fields for c in t.columns))
    fields = sorted({f for t in tables for f in t.fields})
    header_ids, indices = [{name:i for i,name in enumerate(seq)} for seq in (heads, fields)]
    flat = [(header_ids[c.name],indices[f]) for t in tables for c in t.columns for f in t.fields]
    a,b = (np.asarray(v) for v in zip(*flat, strict=True))
    matrix, timings, dense_features = {},{},None
    for name, model, method in [('E5','e5','e5'), ('BGE-M3 Q4','bge-q4','bge'), ('Sentence-BERT MiniLM','minilm','minilm')]:
        start=perf_counter()
        entry_rss=rss()
        folder=model_dir/model
        artifact=identity(folder) if model!='e5' else None
        encoder=OnnxEncoder(folder, method, 2, artifact_identity=artifact)
        source=encode(encoder,heads,True)
        target=encode(encoder,[description(f) for f in fields],False)
        matrix[name]=(source @ target.T)[a,b]
        if method=='bge':
            dense_features=(source,target,a,b,matrix[name])
        timings[name]={'seconds':perf_counter()-start, 'weight_bytes':encoder.bytes, 'revision':encoder.revision,
                       'rss_before_bytes':entry_rss,'rss_after_inference_bytes':rss()}
        del encoder
    from mapping_research_neural import CrossEncoder
    start=perf_counter()
    entry_rss=rss()
    cross = CrossEncoder(model_dir / 'bge-reranker',2)
    span=np.cumsum([0, *(len(t.fields) for t in tables for _ in t.columns if t.fields)])
    shortlist=np.concatenate([i+np.argsort(-matrix['BGE-M3 Q4'][i:j])[:4] for i,j in zip(span[:-1],span[1:],strict=True)])
    requests = sorted({(int(a[index]),int(b[index])) for index in shortlist})
    retrieved={}
    for offset in range(0,len(requests),24):
        group=requests[offset:offset+24]
        response=cross.predict([(heads[i],description(fields[j])) for i,j in group])
        retrieved.update(zip(group,response,strict=True))
    scores=np.full(len(a),-100.)
    scores[shortlist]=[retrieved[(a[i],b[i])] for i in shortlist]
    matrix['BGE-M3 + Cross-Encoder']=scores
    timings['BGE-M3 + Cross-Encoder']={'seconds':perf_counter()-start,'distinct_pairs':len(requests),
                                     'rss_before_bytes':entry_rss,'rss_after_inference_bytes':rss(),**cross.identity}
    del cross
    tiny=model_dir.parent/'model-training/weights/tinybert'
    if (tiny/'model.safetensors').is_file():
        start=perf_counter()
        entry_rss=rss()
        try:
            source, target = tiny_vectors(tiny,heads,[description(field) for field in fields])
            matrix['TinyBERT']=(source @ target.T)[a,b]
            timings['TinyBERT']={'seconds':perf_counter()-start, 'weight_bytes':(tiny/'model.safetensors').stat().st_size,
                                'rss_before_bytes':entry_rss,'rss_after_inference_bytes':rss()}
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            timings['TinyBERT']={'not_run':type(exc).__name__}
    return matrix,timings,dense_features


def tiny_vectors(directory, headers, meanings):
    import torch
    from transformers import AutoModel, AutoTokenizer

    torch.set_num_threads(2)
    tokenizer=AutoTokenizer.from_pretrained(directory,local_files_only=True,trust_remote_code=False)
    model=AutoModel.from_pretrained(directory,local_files_only=True,trust_remote_code=False).eval()

    def vectors(texts):
        result=[]
        with torch.inference_mode():
            for i in range(0,len(texts),24):
                tokens=tokenizer(texts[i:i+24],return_tensors='pt',truncation=True,padding=True,max_length=96)
                values=model(**tokens).last_hidden_state
                mask=tokens['attention_mask'].unsqueeze(-1)
                result.append(torch.nn.functional.normalize((values*mask).sum(1)/mask.sum(1),dim=1).numpy())
        return np.concatenate(result)
    return vectors(headers),vectors(meanings)


def teacher_fit(tables, gold_path, journal, X, y):
    from build_workbook_db_gold import load_fixture
    from compare_frozen_workbook_solar import select

    records = [json.loads(line) for line in journal.read_text(encoding='utf8').splitlines()]
    support = {}
    for _, expect in select(load_fixture(gold_path)):
        category = expect['expected_category']
        for column in expect['columns']:
            key = f"c{column['col']}"
            field = column.get('db_field')
            votes=sum(row.get('claims',{}).get(key)==field for row in records if row['category']==category) if field else 0
            if votes>=4:
                support[category,norm_header(str(column['header'])),field]=votes/6
    probabilities=np.asarray([support.get((t.category,col.normalized,f),0.)
                              for t in tables for col in t.columns for f in t.fields])
    chosen=np.flatnonzero((probabilities>0) & (y==1))
    model=LogisticRegression(C=2,max_iter=300,random_state=33)
    model.fit(np.concatenate((X,X[chosen],X[chosen])),np.concatenate((y,np.ones(len(chosen)),np.zeros(len(chosen)))),
              sample_weight=np.concatenate((hard_weights(X,y),probabilities[chosen],1-probabilities[chosen])))
    return model.predict_proba(X)[:,1],{'verified_header_field_pairs':len(support),'weighted_fit_pairs':len(chosen)}


def fit_listwise(features, targets, widths):
    """Learn one softmax over each column's fields and its no-match option."""
    import torch
    import torch.nn.functional as functional

    max_fields = max(widths)
    slots = np.full((len(widths), max_fields), -1, dtype=np.int64)
    choices = np.full(len(widths), max_fields, dtype=np.int64)
    start = 0
    for index, width in enumerate(widths):
        slots[index, :width] = np.arange(start, start + width)
        matches = np.flatnonzero(targets[start:start + width])
        if matches.size:
            choices[index] = matches.item()
        start += width
    torch.manual_seed(47)
    torch.set_num_threads(2)
    values = torch.from_numpy(np.asarray(features, dtype=np.float32))
    indices = torch.from_numpy(slots)
    missing = indices < 0
    scorer = torch.nn.Sequential(torch.nn.Linear(values.shape[1], 32), torch.nn.ReLU(), torch.nn.Linear(32, 1))
    optimizer = torch.optim.AdamW(scorer.parameters(), lr=.02)

    def logits():
        scores = scorer(values).flatten()[indices.clamp_min(0)].masked_fill(missing, float('-inf'))
        return torch.cat((scores, scores.new_zeros((len(scores), 1))), dim=1)

    for _ in range(80):
        optimizer.zero_grad()
        loss = functional.cross_entropy(logits(), torch.from_numpy(choices))
        loss.backward()
        optimizer.step()
    with torch.no_grad():
        return logits().softmax(dim=1)[:, :max_fields][~missing].numpy(), loss.item()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('gold',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--model-dir',type=Path)
    parser.add_argument('--solar-journal',type=Path)
    parser.add_argument('--resources-only',action='store_true')
    args=parser.parse_args()
    if args.output.exists():
        parser.error('Choose a new path.')
    tables=tables_from_gold(args.gold)
    if args.resources_only:
        if not args.model_dir:
            parser.error('--resources-only requires --model-dir.')
        _, resources, _ = dense_arrays(tables,args.model_dir)
        with args.output.open('x',encoding='utf8') as result:
            json.dump(resources,result,ensure_ascii=False,indent=2)
        print(resources,flush=True)
        return
    y_labels=labels(tables)
    vocab=learned_aliases(tables)
    X,y,widths=pair_arrays(tables,vocab)
    summaries={}

    def add(name,raw,*,global_match=False):
        tic=perf_counter()
        ranks=rank_columns(tables,raw)
        gate=calibrate(ranks,y_labels)
        picks=roles(tables,ranks,gate) if global_match and np.isfinite(gate[0]) else decisions(ranks,*gate)
        summaries[name]={**dict(evaluate(picks,y_labels,ranks)), 'decision_seconds':perf_counter()-tic}
        print(name,summaries[name],flush=True)

    lexicon={f: vocab.get(f, [norm_header(f)]) for t in tables for f in t.fields}
    texts={}
    for name in ('Exact','Alias','RapidFuzz','Levenshtein','Jaro-Winkler','TF-IDF char','TF-IDF word','BM25 char'):
        raw=text_similarity(tables,lexicon,name) if name in ('Exact','Alias','RapidFuzz','Levenshtein','Jaro-Winkler') else sparse_scores(tables,lexicon,name)
        texts[name]=raw
        add(name,raw)
    add('Lexical RRF',rrf([texts[x] for x in ('RapidFuzz','TF-IDF char','BM25 char')],widths))
    methods=makers() | {'Random Forest':lambda:RandomForestClassifier(n_estimators=72,max_depth=14,n_jobs=2,random_state=6),
                       'Extra Trees':lambda:ExtraTreesClassifier(n_estimators=72,max_depth=14,n_jobs=2,random_state=6)}
    predictions, model_timings={},{}
    for name, create in methods.items():
        start=perf_counter()
        model=create()
        if name=='LambdaRank':
            model.fit(X,y,group=widths)
            raw=normalize_query(model.predict(X),widths)
        else:
            model.fit(X,y,sample_weight=hard_weights(X,y) if name in ('LightGBM','pair_logistic') else None)
            raw=model.predict_proba(X)[:,1]
        model_timings[name]=perf_counter()-start
        predictions[name]=raw
        add(name,raw)
    rng=np.random.default_rng(19)
    blocks=np.cumsum([0,*widths])
    slopes, targets=[],[]
    for start,stop in zip(blocks[:-1],blocks[1:],strict=True):
        positive=np.flatnonzero(y[start:stop])+start
        if not len(positive): continue
        others=np.flatnonzero(y[start:stop]==0)+start
        hardest=others[np.argsort(-X[others,0])[:3]]
        for neg in set(hardest.tolist()+rng.choice(others,size=min(2,len(others)),replace=False).tolist()):
            delta=X[positive[0]]-X[neg]
            slopes.extend([delta,-delta]); targets.extend([1,0])
    ranker=LogisticRegression(max_iter=200,random_state=9).fit(slopes,targets)
    add('Pairwise hard negatives',1/(1+np.exp(-np.clip(ranker.decision_function(X),-80,80))))
    start = perf_counter()
    raw, listwise_loss = fit_listwise(X, y, widths)
    model_timings['Listwise softmax'] = perf_counter() - start
    add('Listwise softmax', raw)
    trees=[predictions[x] for x in ('LightGBM','XGBoost','Extra Trees')]
    add('Voting ensemble',np.mean([v>=.5 for v in trees],axis=0))
    weighted=(trees[0]+2*trees[1]+trees[2])/4
    add('Weighted ensemble',weighted)
    add('Weighted + Hungarian',weighted,global_match=True)
    # Cross-fit only the stacking inputs; all reported scores are development-fit.
    groups=[i for i,t in enumerate(tables) for _c in t.columns for _f in t.fields]
    factories=[methods[x] for x in ('pair_logistic','LightGBM','Extra Trees')]
    oof=np.zeros((len(y),len(factories)))
    for train,test in GroupKFold(n_splits=3).split(X,groups=groups):
        for j,create in enumerate(factories):
            oof[test,j]=create().fit(X[train],y[train]).predict_proba(X[test])[:,1]
    stacker=LogisticRegression(max_iter=200).fit(oof,y)
    final=np.column_stack([factory().fit(X,y).predict_proba(X)[:,1] for factory in factories])
    add('Stacking',stacker.predict_proba(final)[:,1])
    teacher=None
    if args.solar_journal:
        raw,teacher=teacher_fit(tables,args.gold,args.solar_journal,X,y)
        add('Verified Solar soft targets',raw)
    dense_info, projections={},{}
    if args.model_dir:
        vectors,dense_info,dense_features=dense_arrays(tables,args.model_dir)
        for name, values in vectors.items(): add(name,values)
        dense=vectors['BGE-M3 Q4']
        add('Sparse + Dense weighted', .55*texts['TF-IDF char']+.45*dense)
        add('Sparse + Dense RRF',rrf([dense,texts['TF-IDF char'],texts['BM25 char']],widths))
        for mode in ('contrastive','triplet','supervised_contrastive'):
            raw, projections[mode]=fit_projection(dense_features,widths,y,mode,args.output.with_suffix(f'.{mode}.npy'))
            add('Dense projection '+mode,raw)
    with args.output.open('x',encoding='utf8') as f:
        json.dump({'evaluation':'development-fit','pairs':len(y),'metrics':summaries,'estimator_seconds':model_timings,
                   'local_dense':dense_info,'projections':projections,'solar_teacher':teacher,
                   'listwise_loss':listwise_loss},f,ensure_ascii=False,indent=2)


if __name__=='__main__':
    main()

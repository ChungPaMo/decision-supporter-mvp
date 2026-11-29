"""Feature transforms for the frozen BOM/inventory checkpoints.

Inference-only extraction from the research feature contract. A table has no
document identifier, source location, expected mapping, or training label.
"""
from collections import Counter
from decimal import localcontext
from itertools import groupby
import math
import re

import numpy as np
from sklearn.feature_extraction.text import HashingVectorizer

from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.mapping_fusion_rules import NON, ROLE, TRANSFORM, numbers, partitions, stock_relation


SCOPES = ('bom', 'inventory')
FIELDS = (*sorted(set().union(*(ENTITY_FIELDS[s] for s in SCOPES))), NON, TRANSFORM)
FIELD_INDEX = {f: i for i, f in enumerate(FIELDS)}
WIDTH = 512
HIDDEN = 64
PAIR_WIDTH = 14
SKETCH_WIDTH = 16
MAX_COLUMNS = 32
VALUE_ROWS = 12
VECTORIZER = HashingVectorizer(analyzer='char', ngram_range=(2, 4), n_features=WIDTH,
                               alternate_sign=True, norm='l2', dtype=np.float32)
NUMBER = re.compile(r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)')
ISO = re.compile(r'\d{4}[-./]\d{1,2}[-./]\d{1,2}')


RELATED = (
    ('product_id','component_id'), ('bom_id','bom_version'), ('bom_id','product_id'),
    ('product_id','base_qty'), ('base_qty','qty_per'), ('component_id','qty_per'),
    ('qty_per','unit'), ('qty_per','scrap_rate'), ('item_id','on_hand_qty'),
    ('item_id','as_of_date'), ('on_hand_qty','available_qty'),
    ('on_hand_qty','allocated_qty'), ('available_qty','allocated_qty'),
)
RELATED_SET = {frozenset(pair) for pair in RELATED}


def numeric(value):
    if NUMBER.fullmatch(value):
        return float(value)
    return None


def profile(row):
    cells = [str(v).strip().casefold() for v in row['sample']]
    present = [v for v in cells if v]
    n = max(1,len(present))
    numbers = [v for c in present if (v:=numeric(c)) is not None]
    code = sum(any(c.isdigit() for c in v) and any(c.isalpha() for c in v) and not ISO.fullmatch(v)
               for v in present)/n
    return cells, np.array([len(present)/max(1,len(cells)),len(set(present))/n,len(numbers)/n,
                            sum(v.is_integer() for v in numbers)/n,sum(0<=v<=1 for v in numbers)/n,
                            code,sum(bool(ISO.fullmatch(v)) for v in present)/n,
                            max((len(list(run)) for _,run in groupby(present)),default=0)/n,
                            math.log1p(max(map(abs,numbers),default=0))/15,
                            sum(len(x) for x in present)/(30*n)],dtype=float)


def sample_text(values):
    # Normalize transient digit sequences in example values, retaining lexical
    # and formatting shapes. Source row order remains available to numeric features.
    return ' I '.join(re.sub(r'\d+', '0', str(v).strip().casefold())[:36] for v in values[:VALUE_ROWS])


def numeric_shape(samples):
    """Use a bounded sketch of observable magnitudes, shape and repetition."""
    text = [str(v).strip().casefold() for v in samples if v not in (None,'')]
    numbers = []
    for value in text:
        try:
            x = float(value.replace(',',''))
        except ValueError:
            continue
        if np.isfinite(x) and abs(x)<1.e12:
            numbers.append(x)
    counts = Counter(text)
    n = max(1,len(text))
    z = np.asarray(numbers,dtype=np.float64)
    scale = np.median(abs(z)) if z.size else 0.
    quantiles = np.quantile(np.log1p(abs(z)),[0,.25,.5,.75,1])/24 if z.size else np.zeros(5)
    relative = abs(z)/max(scale,1.e-8)
    return [len(text)/max(1,len(samples)),len(counts)/n,max(counts.values(),default=0)/n,
            len(numbers)/n,float(np.mean(z<0)) if z.size else 0.,
            float(np.mean((z>=0)&(z<=1))) if z.size else 0.,
            float(np.mean(z==np.floor(z))) if z.size else 0.,
            sum(x.isdigit() for x in text)/n,
            sum(any(c.isdigit() for c in x) and any(c.isalpha() for c in x) for x in text)/n,
            *quantiles,float(np.mean(relative>4)) if z.size else 0.,
            float(np.mean(relative==0)) if z.size else 0.]


def as_number(value):
    try:
        number = float(str(value).replace(',', '').strip())
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) and abs(number) < 1e12 else None


def aligned_evidence(samples):
    """Evidence is computed on aligned rows, including explicit missing values."""
    canonical = [[str(v).strip().casefold() if v is not None else '' for v in s[:12]] for s in samples]
    numeric = [[as_number(v) for v in s] for s in canonical]
    width = len(canonical)
    features = np.zeros((width, width, PAIR_WIDTH), dtype=np.float32)
    for i, left in enumerate(canonical):
        for j, right in enumerate(canonical):
            sets = [(a, b) for a, b in zip(left, right) if a and b]
            if not sets:
                continue
            a, b = (set(values) for values in zip(*sets))
            count = len(sets)
            numbers = [(x, y) for x, y in zip(numeric[i], numeric[j]) if x is not None and y is not None]
            vector = features[i, j]
            vector[:7] = [float(i == j), count / max(len(left), len(right)), len(a) / count,
                          len(b) / count, len(a & b) / len(a | b),
                          sum(x == y for x, y in sets) / count, len(numbers) / count]
            if numbers:
                x, y = np.asarray(numbers).T
                magnitudes = np.maximum(1., np.maximum(abs(x), abs(y)))
                tol = 1e-6 * magnitudes
                vector[7:12] = [np.mean(x > y + tol), np.mean(abs(x-y) <= tol), np.mean(x < y - tol),
                                 np.mean(x > 0), np.mean(abs(x) <= 1)]
                if len(x) > 2 and x.std() > 1e-12 and y.std() > 1e-12:
                    vector[12] = np.corrcoef(x, y)[0, 1]
                # For an inventory quantity triple, test an actual aligned identity.
                for k in range(width):
                    if k in (i, j):
                        continue
                    triples = np.array([(u, v, z) for u, v, z in zip(numeric[i], numeric[j], numeric[k])
                                        if u is not None and v is not None and z is not None])
                    if len(triples) < 3:
                        continue
                    u, v, z = triples.T
                    if z.std() > 1e-12:
                        vector[13] = max(vector[13], np.mean(np.isclose(u - v, z, rtol=1e-5, atol=1e-7)))
    return features


def exact_features(rows):
    indices = range(len(rows))
    results = {}
    samples = [rows[i]['sample'] for i in indices]
    parts = [partitions(v) for v in samples]
    numeric = [numbers(v) for v in samples]
    stock = stock_relation([rows[i] for i in indices]) if rows[indices[0]]['scope']=='inventory' else None
    with localcontext() as ctx:
        ctx.prec = 40
        for pos,i in enumerate(indices):
            own = parts[pos]
            clusters = len(set(own))
            peers = [p for j,p in enumerate(parts) if j!=pos and p and len(p)==len(own)]
            run_share = sum(a==b for a,b in zip(own,own[1:]))/max(1,len(own)-1)
            repeated_block = 1<clusters<len(own) and clusters==1+sum(a!=b for a,b in zip(own,own[1:]))
            scaled = [sum(y==k*x for x,y,k in zip(numeric[pos],p,r,strict=True))
                      for r in numeric for p in numeric if numeric[pos] and len(p)==len(r)==len(numeric[pos])
                      and r!=numeric[pos] and p!=r and p!=numeric[pos]
                      and all(k>=1 and k==k.to_integral_value() for k in r)]
            results[i] = (float(bool(own)),clusters/max(1,len(own)),run_share,float(repeated_block),
                          sum(p==own for p in peers)/max(1,len(peers)),
                          float(stock is not None and stock[0]==pos),
                          float(stock is not None and pos in stock[1:]),
                          max(scaled,default=0)/max(1,len(own)))
    return results


def feature_matrix(rows):
    """Return candidate identifiers and the frozen verifier feature matrix."""
    indexes = range(len(rows))
    views = [VECTORIZER.transform(source).toarray() for source in (
        [r['header'] for r in rows], [sample_text(r['sample']) for r in rows],
        [str(r['title'] or '') for r in rows],
    )]
    positive = VECTORIZER.transform([ROLE[f][0] for f in FIELDS]).toarray()
    opposites = VECTORIZER.transform([ROLE[f][1] for f in FIELDS]).toarray()
    support = [x @ positive.T for x in views]
    oppose = [x @ opposites.T for x in views]
    stats = [profile(row)[1] for row in rows]
    relations = {}
    features = aligned_evidence([rows[i]['sample'] for i in indexes])
    for pos,i in enumerate(indexes):
        other = [j for j in range(len(indexes)) if pos!=j]
        relations[i] = features[pos,other] if other else np.zeros((1,features.shape[-1]))
    prototypes = np.eye(len(FIELDS),dtype=np.float32)
    candidates, extended = [], []
    for i in indexes:
        row = rows[i]
        peers = [j for j in indexes if i!=j]
        for field in (*sorted(ENTITY_FIELDS[row['scope']]),NON,TRANSFORM):
            fn = FIELD_INDEX[field]
            self_support = support[0][i,fn]
            cross = max((support[0][j,fn] for j in peers),default=0.)
            baseline = [*prototypes[fn],float(row['scope']=='bom'),*stats[i],
                        *(x[i,fn] for x in support),*(x[i,fn] for x in oppose),self_support-cross]
            observed = relations[i]
            co_roles = [FIELD_INDEX[f] for f in FIELDS if frozenset((field,f)) in RELATED_SET]
            if peers and co_roles:
                # A compatible partner's lexical role score weights the aligned row evidence.
                weights = np.maximum(.01,support[0][np.ix_(peers,co_roles)].max(axis=1))
                aligned = np.average(observed,axis=0,weights=weights)
            else:
                aligned = observed.mean(axis=0)
            candidates.append((i,field))
            extended.append([*baseline,*observed.max(axis=0),*observed.mean(axis=0),*aligned])
    extras = exact_features(rows)
    return candidates, np.column_stack((np.asarray(extended), np.asarray([extras[i] for i, _ in candidates], dtype=np.float32)))

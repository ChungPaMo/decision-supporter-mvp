"""Column sketches and layout perturbations for a one-table matching model."""

from collections import Counter
from time import perf_counter

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from mapping_literature_model import FIELD_INDEX, FIELDS, batch, hard_triplet
from mapping_literature_relational import RelationalMatcher, inputs_for, pair_batch


SKETCH_WIDTH = 16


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


def build(rows, *, targets):
    tables,pairs = inputs_for(rows,targets=targets)
    sketches = torch.tensor(np.asarray([numeric_shape(r['sample'][:14]) for r in rows]),dtype=torch.float32)
    return tables,pairs,sketches


class SketchMatcher(RelationalMatcher):
    def __init__(self, sketch):
        super().__init__(True)
        self.sketch_enabled = sketch
        if sketch:
            self.summarize = nn.Sequential(nn.Linear(SKETCH_WIDTH,32),nn.GELU(),nn.Linear(32,10))

    def forward(self, view, pairs, sketches):
        if self.sketch_enabled:
            view = (*view[:3],view[3]+self.summarize(sketches),*view[4:])
        return super().forward(view,pairs)


def extension(data, selected, sketches):
    ids = [data.groups[i] for i in selected]
    width = max(map(len,ids))
    return sketches[torch.tensor([g+[g[0]]*(width-len(g)) for g in ids])]


def augment(view, pair, sketches, rng):
    """Only training features change. Labels and row relations follow the same permutation."""
    first, width = view[6].shape
    order = torch.tensor(np.stack([rng.permutation(width) for _ in range(first)]))
    items = torch.arange(first)[:,None]
    output = [v[items,order] for v in view]
    pair = pair[items,order][torch.arange(first)[:,None,None],torch.arange(width)[None,:,None],order[:,None,:]]
    header_drop = torch.tensor(rng.random((first,width,1))<.15)
    context_drop = torch.tensor(rng.random((first,1,1))<.22)
    output[0] = output[0].masked_fill(header_drop,0.)
    output[2] = output[2].masked_fill(context_drop,0.)
    return tuple(output),pair,sketches[items,order]


def fit_single(rows, *, mode, teacher=None, epochs=35, seed=271127):
    start = perf_counter()
    data,pairs,sketches = build(rows,targets=True)
    teacher = teacher or (set(),set())
    good,bad = teacher
    families = [row.get('oof_group','g/'+row['group']) for row in rows]
    family_counts = Counter(families)
    scale = np.median(list(family_counts.values()))
    by_example = torch.tensor([np.sqrt(scale/family_counts[f]) for f in families],dtype=torch.float32).clamp(.45,2.5)
    by_example *= torch.tensor([1.5 if (r['id'],r['gold'] or r['state']) in good else 1. for r in rows])
    negative = {source:field for source,field in sorted(bad)}
    negative_fields = torch.tensor([FIELD_INDEX.get(negative.get(r['id']),-1) for r in rows])
    rng = np.random.default_rng(seed)
    torch.manual_seed(seed)
    model = SketchMatcher(mode!='control')
    optim = torch.optim.AdamW(model.parameters(),lr=.0023,weight_decay=.003)
    losses = []
    for _ in range(epochs):
        epoch = []
        order = rng.permutation(len(data.groups))
        for offset in range(0,len(order),24):
            selected = order[offset:offset+24]
            view = batch(data,selected)
            pairs_view = pair_batch(pairs,selected)
            sketches_view = extension(data,selected,sketches)
            mask = view[6]
            labels = view[4][mask]
            idx = [i for position in selected for i in data.groups[position]]
            logits,embedded,cosine = model(view,pairs_view,sketches_view)
            loss = F.cross_entropy(logits[mask],labels,reduction='none')
            if mode=='robust':
                weights = by_example[idx]
                loss = (loss*weights).sum()/weights.sum()
                supplement = augment(view,pairs_view,sketches_view,rng)
                shifted = model(*supplement)[0]
                loss += .28*F.cross_entropy(shifted.flatten(0,1),supplement[0][4].flatten())
                false_roles = negative_fields[idx]
                has_false_role = false_roles>=0
                if has_false_role.any():
                    scores = logits[mask][has_false_role]
                    proper = scores.gather(1,labels[has_false_role,None]).flatten()
                    improper = scores.gather(1,false_roles[has_false_role,None]).flatten()
                    loss += .20*F.softplus(.8+improper-proper).mean()
            else:
                loss = loss.mean()
            loss += .18*hard_triplet(embedded,cosine,view[4],mask & (view[4]<len(FIELDS)-2))
            optim.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(),2.)
            optim.step()
            epoch.append(float(loss.detach()))
        losses.append(float(np.mean(epoch)))
    return model.eval(),{'seconds':perf_counter()-start,'losses':losses}


@torch.inference_mode()
def infer_single(model, prepared):
    data,pairs,sketches = prepared
    logits = np.empty((len(data.truth),len(FIELDS)),dtype=np.float32)
    for offset in range(0,len(data.groups),24):
        selected = list(range(offset,min(offset+24,len(data.groups))))
        values = model(batch(data,selected),pair_batch(pairs,selected),extension(data,selected,sketches))[0].softmax(-1)
        if not torch.isfinite(values).all():
            raise ValueError('Invalid posterior in the one-table model')
        for pos,index in enumerate(selected):
            group = data.groups[index]
            logits[group] = values[pos,:len(group)].numpy()
    return logits

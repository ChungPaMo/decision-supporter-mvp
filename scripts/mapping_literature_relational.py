"""Pair-aware attention with observed same-row evidence and verified teacher labels."""

from time import perf_counter

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from mapping_literature_model import (
    FIELD_INDEX, FIELDS, HIDDEN, NO_GUESS, TableMatcher, batch, hard_triplet, table_data,
)
from mapping_classifier_corpus import DIRECT


PAIR_WIDTH = 14
HEADS = 4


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


class RelationalMatcher(TableMatcher):
    def __init__(self, pairwise):
        super().__init__('table')
        self.pairwise = pairwise
        if pairwise:
            self.pair_bias = nn.Sequential(nn.Linear(PAIR_WIDTH, 24), nn.GELU(), nn.Linear(24, HEADS))
            self.pair_value = nn.Sequential(nn.Linear(PAIR_WIDTH, HIDDEN), nn.Tanh())
            self.mix = nn.Linear(HIDDEN, HIDDEN)

    def forward(self, inputs, pairs):
        if not self.pairwise:
            return super().forward(inputs)
        head, values, near, nums, _, pool, mask, scope = inputs
        hidden = self.norm(self.dropout(self.header(head) + self.sample(values) + self.numeric(nums)
                                       + self.neighbor(near) + self.sides(scope)))
        bias = self.pair_bias(pairs).permute(0, 3, 1, 2).masked_fill(~mask[:, None, None, :], -1e4)
        row_messages = (bias.mean(1).softmax(-1).unsqueeze(-1) * self.pair_value(pairs)).sum(-2)
        hidden = hidden + self.mix(row_messages)
        layer = self.table
        # The optimized TransformerEncoderLayer path does not preserve a
        # per-head floating attention bias on this PyTorch version.
        attention = layer.self_attn(hidden, hidden, hidden, attn_mask=bias.flatten(0, 1),
                                    need_weights=False)[0]
        hidden = layer.norm1(hidden + layer.dropout1(attention))
        update = layer.linear2(layer.dropout(layer.activation(layer.linear1(hidden))))
        hidden = layer.norm2(hidden + layer.dropout2(update))
        encoded = F.normalize(hidden, dim=-1)
        cards = F.normalize(self.lex(self.target_text) + self.target_delta - .25*self.lex(self.contrasts), dim=-1)
        raw = (encoded @ cards.T).masked_fill(~pool, NO_GUESS)
        return (9*raw+self.bias).masked_fill(~pool, NO_GUESS), encoded, raw


def inputs_for(rows, *, targets):
    data = table_data(rows, targets=targets)
    pairs = [torch.from_numpy(aligned_evidence([rows[i]['sample'] for i in group]))
             for group in data.groups]
    return data, pairs


def pair_batch(pairs, chosen):
    sample = [pairs[i] for i in chosen]
    width = max(len(item) for item in sample)
    return torch.stack([F.pad(item, (0, 0, 0, width-len(item), 0, width-len(item))) for item in sample])


def fit_relational(rows, pairwise=True, *, teacher=None, epochs=36, seed=261127):
    start = perf_counter()
    data, pairs = inputs_for(rows, targets=True)
    teacher = teacher or {}
    teaching = torch.full((len(rows),), -1, dtype=torch.long)
    hard = teaching.clone()
    for i, row in enumerate(rows):
        if row['id'] not in teacher:
            continue
        correct, rejected = teacher[row['id']]
        if correct is not None:
            if row['state'] != DIRECT or row['gold'] != correct:
                raise ValueError('Unverified teacher positive')
            teaching[i] = FIELD_INDEX[correct]
        if rejected is not None:
            if rejected == row.get('gold'):
                raise ValueError('A correct field cannot be a teacher negative')
            hard[i] = FIELD_INDEX[rejected]
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    model = RelationalMatcher(pairwise)
    optimizer = torch.optim.AdamW(model.parameters(), lr=.0025, weight_decay=.003)
    losses = []
    for _ in range(epochs):
        seen = []
        order = rng.permutation(len(data.groups))
        for offset in range(0, len(order), 24):
            chosen = order[offset:offset + 24]
            view = batch(data, chosen)
            mask = view[6]
            gold = view[4][mask]
            positions = [i for j in chosen for i in data.groups[j]]
            logits, embeddings, cosine = model(view, pair_batch(pairs, chosen))
            weights = 1. + .8*(teaching[positions] >= 0)
            loss = (F.cross_entropy(logits[mask], gold, reduction='none')*weights).sum()/weights.sum()
            loss = loss + .2*hard_triplet(embeddings, cosine, view[4], mask & (view[4] < len(FIELDS)-2))
            rejected = hard[positions]
            selected = rejected >= 0
            if selected.any():
                s = logits[mask][selected]
                winning = s.gather(1, gold[selected, None]).flatten()
                losing = s.gather(1, rejected[selected, None]).flatten()
                loss = loss + .22*F.softplus(1.2 + losing - winning).mean()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 2.)
            optimizer.step()
            seen.append(float(loss.detach()))
        losses.append(float(np.mean(seen)))
    return model.eval(), {'seconds': perf_counter()-start, 'losses': losses,
                          'teacher_positive': int((teaching >= 0).sum()), 'teacher_negative': int((hard >= 0).sum())}


@torch.inference_mode()
def predict_relational(model, data, pairs):
    result = np.empty((len(data.truth), len(FIELDS)), dtype=np.float32)
    for offset in range(0, len(data.groups), 24):
        chosen = list(range(offset, min(offset+24, len(data.groups))))
        values = model(batch(data, chosen), pair_batch(pairs, chosen))[0].softmax(dim=-1)
        if not torch.isfinite(values).all():
            raise ValueError('Nonfinite relational predictions')
        for j, group_index in enumerate(chosen):
            group = data.groups[group_index]
            result[group] = values[j, :len(group)].numpy()
    return result

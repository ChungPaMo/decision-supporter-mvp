"""Load the two frozen CPU models only for the enabled recommendation path."""
from hashlib import sha256
from io import BytesIO

import joblib
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.mapping_model_features import (
    FIELDS, HIDDEN, MAX_COLUMNS, NON, PAIR_WIDTH, SCOPES, SKETCH_WIDTH, TRANSFORM, VECTORIZER, WIDTH,
    aligned_evidence, feature_matrix, numeric_shape, profile, sample_text,
)


CHECKPOINT_SHA = '722e4e62b8b02ba4b4dd5adb3a8e1c707b1097104623ccd818340c76e7c1f681'
VERIFIER_SHA = 'e82835cc2ed43b5ad18c4f71a3946aedf486deb5ab6df250658b03272445f4d0'


def verified_bytes(directory, name, fingerprint, limit):
    with (directory / name).open('rb') as model:
        raw = model.read(limit + 1)
    if len(raw) > limit or sha256(raw).hexdigest() != fingerprint:
        raise ValueError('Frozen mapping model fingerprint mismatch')
    return BytesIO(raw)


def characters(texts):
    return torch.from_numpy(VECTORIZER.transform(texts).toarray())


class FrozenMatcher(nn.Module):
    """Inference graph for the pinned relational sketch encoder state dict."""

    def __init__(self):
        super().__init__()
        self.header = nn.Linear(WIDTH, HIDDEN)
        self.sample = nn.Linear(WIDTH, HIDDEN)
        self.neighbor = nn.Linear(WIDTH, HIDDEN)
        self.numeric = nn.Linear(10, HIDDEN)
        self.sides = nn.Embedding(len(SCOPES), HIDDEN)
        self.lex = nn.Linear(WIDTH, HIDDEN)
        self.norm = nn.LayerNorm(HIDDEN)
        self.target_delta = nn.Parameter(torch.empty(len(FIELDS), HIDDEN))
        self.bias = nn.Parameter(torch.empty(len(FIELDS)))
        self.register_buffer('target_text', torch.empty(len(FIELDS), WIDTH))
        self.register_buffer('contrasts', torch.empty(len(FIELDS), WIDTH))
        self.table = nn.TransformerEncoderLayer(HIDDEN, 4, dim_feedforward=128, dropout=.1, batch_first=True)
        self.pair_bias = nn.Sequential(nn.Linear(PAIR_WIDTH, 24), nn.GELU(), nn.Linear(24, 4))
        self.pair_value = nn.Sequential(nn.Linear(PAIR_WIDTH, HIDDEN), nn.Tanh())
        self.mix = nn.Linear(HIDDEN, HIDDEN)
        self.summarize = nn.Sequential(nn.Linear(SKETCH_WIDTH, 32), nn.GELU(), nn.Linear(32, 10))

    def forward(self, headers, samples, neighbors, numbers, scope, pairs, sketches):
        hidden = self.norm(self.header(headers) + self.sample(samples) + self.numeric(numbers + self.summarize(sketches))
                           + self.neighbor(neighbors) + self.sides(scope))
        bias = self.pair_bias(pairs).permute(0, 3, 1, 2)
        messages = (bias.mean(1).softmax(-1).unsqueeze(-1) * self.pair_value(pairs)).sum(-2)
        hidden = hidden + self.mix(messages)
        layer = self.table
        # Preserve the explicit attention-bias path from the frozen inference graph.
        attention = layer.self_attn(hidden, hidden, hidden, attn_mask=bias.flatten(0, 1), need_weights=False)[0]
        hidden = layer.norm1(hidden + attention)
        hidden = layer.norm2(hidden + layer.linear2(layer.activation(layer.linear1(hidden))))
        cards = F.normalize(self.lex(self.target_text) + self.target_delta - .25 * self.lex(self.contrasts), dim=-1)
        return 9 * (F.normalize(hidden, dim=-1) @ cards.T) + self.bias


class FrozenModels:
    def __init__(self, directory):
        neural = verified_bytes(directory, 'robust.pt', CHECKPOINT_SHA, 2_000_000)
        verifier = verified_bytes(directory, 'exact-relations.joblib', VERIFIER_SHA, 3_000_000)
        torch.set_num_threads(min(2, torch.get_num_threads()))
        self.neural = FrozenMatcher().eval()
        self.neural.load_state_dict(torch.load(neural, map_location='cpu', weights_only=True))
        # joblib accepts executable objects, so only the exact, built-in digest can reach this loader.
        self.verifier = joblib.load(verifier)

    @torch.inference_mode()
    def predict(self, rows):
        scope = rows[0]['scope']
        if not 1 <= len(rows) <= MAX_COLUMNS or any(row['scope'] != scope for row in rows):
            raise ValueError('Frozen model accepts one bounded table')
        headers = characters([row['header'][:120] for row in rows])
        samples = characters([sample_text(row['sample']) for row in rows])
        context = [[peer['header'][:50] for peer in rows if peer is not row] for row in rows]
        neighbors = characters([' I '.join(headers[:5]) for headers in context])
        numbers = torch.tensor(np.asarray([profile(row)[1] for row in rows]), dtype=torch.float32)
        sketches = torch.tensor(np.asarray([numeric_shape(row['sample'][:14]) for row in rows]), dtype=torch.float32)
        pairs = torch.from_numpy(aligned_evidence([row['sample'] for row in rows]))
        scopes = torch.full((1, len(rows)), SCOPES.index(scope), dtype=torch.long)
        logits = self.neural(headers[None], samples[None], neighbors[None], numbers[None], scopes,
                             pairs[None], sketches[None])[0]
        fields = frozenset(ENTITY_FIELDS[scope]) | {NON, TRANSFORM}
        invalid = torch.tensor([field not in fields for field in FIELDS], dtype=torch.bool)
        probabilities = logits.masked_fill(invalid, -1e4).softmax(-1).numpy()
        keys, features = feature_matrix(rows)
        estimates = self.verifier.predict_proba(features)[:, 1]
        if not np.isfinite(probabilities).all() or not np.isfinite(estimates).all():
            raise ValueError('Non-finite frozen model output')
        neural = [{field: float(p) for field, p in zip(FIELDS, row, strict=True) if field in fields}
                  for row in probabilities]
        verifier = [{} for _ in rows]
        for (index, field), score in zip(keys, estimates, strict=True):
            verifier[index][field] = float(score)
        return neural, verifier

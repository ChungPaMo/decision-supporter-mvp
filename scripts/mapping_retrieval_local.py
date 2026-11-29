"""CPU research models for bounded schema retrieval and correspondence ranking."""

from collections import Counter
from dataclasses import dataclass

import numpy as np
import torch
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from torch import nn
from torch.nn import functional as F

from contracts.mapping_knowledge import DESCRIPTIONS
from mapping_candidate_selection import leaf_headers, word_alignment
from mapping_classifier_corpus import DIRECT, NON, TRANSFORM
from mapping_fixed_h_models import doc_groups, profile
from mapping_literature_model import ROLE, characters, sample_text
from mapping_research_features import CATALOG
from train_mapping_single_verifier import exact_features, matrix


ROLES = (*sorted(set(CATALOG['bom']) | set(CATALOG['inventory'])), NON, TRANSFORM)
IDS = {role: i for i,role in enumerate(ROLES)}
WIDTH = 48
POSITIVE = tuple((role+' '+DESCRIPTIONS.get(role,'')+' '+ROLE[role][0]+' '+
                  ' '.join(sorted({alias for catalog in CATALOG.values() if role in catalog
                                   for alias in catalog[role]['aliases']}))) for role in ROLES)
NEGATIVE = tuple(ROLE[role][1] for role in ROLES)


@dataclass
class Prepared:
    rows: list
    header: torch.Tensor
    context: torch.Tensor
    shapes: torch.Tensor
    valid: torch.Tensor
    lexical: np.ndarray
    pair_ids: list
    plain: np.ndarray
    contextual: np.ndarray


def prepare(rows):
    leaves = [None]*len(rows)
    for indexes in doc_groups(rows).values():
        for i, header in zip(indexes,leaf_headers([rows[i] for i in indexes]),strict=True):
            leaves[i] = header
    sparse = TfidfVectorizer(analyzer='char', ngram_range=(2,4), sublinear_tf=True, dtype=np.float32)
    cards = sparse.fit_transform([*POSITIVE,*NEGATIVE])
    matches = (sparse.transform(leaves)@cards.T).toarray()
    lexical = matches[:,:len(ROLES)]-.24*matches[:,len(ROLES):]
    valid = torch.tensor([[role in CATALOG[r['scope']] or role in (NON,TRANSFORM) for role in ROLES] for r in rows])
    lexical = np.where(valid.numpy(), lexical, -100.)
    relations = exact_features(rows)
    shapes = torch.tensor(np.asarray([np.r_[profile(r)[1],relations[i]] for i,r in enumerate(rows)]),dtype=torch.float32)
    keys, plain, detailed = matrix(rows)
    auxiliary = np.asarray([(lexical[i,IDS[f]], word_alignment(rows[i]['scope'],leaves[i],f) if f not in (NON,TRANSFORM) else 0.)
                            for i,f in keys],dtype=np.float32)
    return Prepared(rows,characters(leaves),characters([sample_text(r['sample'])+' | '+
                    ' | '.join(n['header'][:72] for n in r['neighbors'][:8]) for r in rows]),
                    shapes,valid,lexical,keys,np.column_stack((plain,auxiliary)),np.column_stack((detailed,auxiliary)))


class DualEncoder(nn.Module):
    def __init__(self, context, width, shapes):
        super().__init__()
        self.header = nn.Linear(width, WIDTH)
        self.context = nn.Linear(width, WIDTH) if context else None
        self.shapes = nn.Linear(shapes, WIDTH) if context else None
        self.cards = nn.Linear(width, WIDTH)
        self.bias = nn.Parameter(torch.zeros(len(ROLES)))
        self.dropout = nn.Dropout(.12)
        self.register_buffer('cards_positive',characters(POSITIVE))
        self.register_buffer('cards_negative',characters(NEGATIVE))

    def forward(self, data, idx):
        query = self.header(data.header[idx])
        if self.context is not None:
            query = query+.65*self.context(data.context[idx])+.35*self.shapes(data.shapes[idx])
        cards = self.cards(self.cards_positive)-.23*self.cards(self.cards_negative)
        scores = 9.*(F.normalize(self.dropout(query),dim=-1)@F.normalize(cards,dim=-1).T)+self.bias
        return scores.masked_fill(~data.valid[idx],-100.)


def fit_dense(data, labels, indices, *, context, hard, seed):
    torch.manual_seed(seed)
    model = DualEncoder(context,data.header.shape[1],data.shapes.shape[1])
    idx = torch.as_tensor(indices)
    y = torch.as_tensor(labels)
    rng = torch.Generator().manual_seed(seed)
    optimizer = torch.optim.AdamW(model.parameters(),lr=.003,weight_decay=.008)
    for _ in range(17):
        for batch in idx[torch.randperm(len(idx),generator=rng)].split(96):
            z = model(data,batch)
            target = y[batch]
            loss = F.cross_entropy(z,target)
            if hard:
                rivals = z.masked_fill(F.one_hot(target,len(ROLES)).bool(),-100.)
                negatives = rivals.max(dim=1).values
                correct = z.gather(1,target[:,None]).flatten()
                loss = loss+.28*F.relu(.8+negatives-correct).mean()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
    return model.eval()


def predicted_dense(model, data, indices):
    with torch.inference_mode():
        return model(data,torch.as_tensor(indices)).cpu().numpy()


def targets(rows):
    return np.asarray([IDS[r['gold'] if r['state']==DIRECT else r['state']] for r in rows],dtype=np.int64)


def fit_pairs(data, labels, indices, *, mode, teacher=None):
    active = set(indices)
    selected = [j for j,(i,_) in enumerate(data.pair_ids) if i in active]
    keys = [data.pair_ids[j] for j in selected]
    y = np.asarray([labels[i]==IDS[f] for i,f in keys])
    weights = np.where(y,2.2,1.)
    if mode != 'plain':
        best = np.argsort(data.lexical,axis=1)[:,-3:]
        for j, (i, field) in enumerate(keys):
            if not y[j] and (IDS[field] in best[i] or (field not in (NON,TRANSFORM) and
                    ROLES[labels[i]] in CATALOG[data.rows[i]['scope']] and
                    CATALOG[data.rows[i]['scope']][field]['kind']==CATALOG[data.rows[i]['scope']][ROLES[labels[i]]]['kind'])):
                weights[j] *= 1.9
    if mode=='balanced':
        group_count = Counter(data.rows[i]['oof_group'] for i in active)
        balance = np.asarray([group_count[data.rows[i]['oof_group']]**-.5 for i,_ in keys])
        weights *= balance/balance.mean()
    if teacher is not None:
        affirmed, rejected = teacher
        for j,(i,f) in enumerate(keys):
            key = data.rows[i]['id'],f
            if key in affirmed:
                weights[j] *= 1.8
            if key in rejected and not y[j]:
                weights[j] *= 2.2
    x = data.plain if mode=='plain' else data.contextual
    return HistGradientBoostingClassifier(max_iter=95,max_leaf_nodes=17,min_samples_leaf=17,learning_rate=.11,
                                         l2_regularization=1.1,random_state=291129).fit(x[selected],y,sample_weight=weights)


def predicted_pairs(model, data, indices, mode):
    idx = {i:k for k,i in enumerate(indices)}
    use = [j for j,(i,_) in enumerate(data.pair_ids) if i in idx]
    features = data.plain if mode=='plain' else data.contextual
    score = np.full((len(indices),len(ROLES)),-100.)
    for j,p in zip(use,model.predict_proba(features[use])[:,1],strict=True):
        i, role = data.pair_ids[j]
        score[idx[i],IDS[role]] = p
    return score


def hybrid(lexical, dense):
    ranks = [np.argsort(np.argsort(-values,axis=1),axis=1) for values in (lexical,dense)]
    return 1./(8+ranks[0])+1./(8+ranks[1])


def ranked(row, scores, *, eligible=None):
    choices = CATALOG[row['scope']] if eligible is None else eligible
    return sorted(choices,key=lambda r:(-scores[IDS[r]],r))

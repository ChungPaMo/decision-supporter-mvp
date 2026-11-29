"""Holdout-safe candidate preference, recommendation verification and assignment."""
from collections import defaultdict
from dataclasses import dataclass
from itertools import accumulate

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import lil_matrix
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from mapping_classifier_corpus import DIRECT
from mapping_fixed_h_models import NONE, doc_groups, joint_choice, make_candidates, truth
from mapping_fixed_h_oof import fit_linear, pair_samples, score_profile
from mapping_hybrid_local import allowed


@dataclass
class Design:
    candidates: object
    slices: list
    verify: np.ndarray


def features(rows, raw):
    candidates = make_candidates(rows, True)
    breaks = [0, *accumulate(candidates.groups)]
    slices = [slice(a, b) for a, b in zip(breaks[:-1], breaks[1:], strict=True)]
    rank, interactions = [], []
    for i, field in zip(candidates.indexes, candidates.fields, strict=True):
        profiles = [score_profile(scores[i], field) for scores in raw.values()]
        rank.append([value for model in profiles for value in model])
        support = sum(p[0] > 0 for p in profiles)
        top_votes = sum(p[-1] for p in profiles)
        interactions.append([support, top_votes, min(p[0] for p in profiles),
                             max(p[0] for p in profiles), np.std([p[0] for p in profiles])])
    model_signals = np.asarray(rank)
    x = np.column_stack((candidates.features, model_signals, interactions))
    return Design(candidates, slices, x)


def learn_preference(rows, design, labels):
    x, y, weights = [], [], []
    for row, block in zip(rows, design.slices, strict=True):
        indexes = list(range(block.start, block.stop))
        winner = next(i for i in indexes if labels[i])
        rivals = [i for i in indexes if i != winner]
        # Highest base consensus gets more weight. Keep HOLD and all remaining
        # candidates in training so abstention and rare alternatives are learned.
        hard = sorted(rivals, key=lambda i: -design.verify[i, -4])[:2]
        for i in rivals:
            diff = design.verify[winner] - design.verify[i]
            x.extend((diff, -diff))
            sample_weight = 2.5 if i in hard or design.candidates.fields[i] == NONE else 1.
            if row['state'] != DIRECT and i in hard:
                sample_weight *= 1.4
            weights.extend((sample_weight, sample_weight))
            y.extend((1, 0))
    fit = make_pipeline(StandardScaler(),LogisticRegression(C=.5,max_iter=380))
    return fit.fit(x,y,logisticregression__sample_weight=weights)


def learn(rows, design):
    labels = truth(rows, design.candidates)
    active = np.asarray(design.candidates.fields) != NONE
    x, y = design.verify, labels
    linear = fit_linear(x[active],y[active])
    hard = np.where((y == 0) & (x[:, -4] >= 2),2.5,1.)
    tree = HistGradientBoostingClassifier(max_iter=95, max_leaf_nodes=15, l2_regularization=2.,
                                          min_samples_leaf=20, random_state=261127)
    tree.fit(x[active],y[active],sample_weight=hard[active])
    specialists = {}
    for name, identities in {
        'scope': np.asarray([rows[i]['scope'] for i in design.candidates.indexes]),
        'field': np.asarray(design.candidates.fields),
    }.items():
        specialists[name] = {}
        for value in sorted(set(identities[active])):
            mask = active & (identities == value)
            if sum(y[mask]) >= 15 and sum(1-y[mask]) >= 15:
                specialists[name][str(value)] = fit_linear(x[mask],y[mask])
    return {'rank':learn_preference(rows,design,labels), 'logit':linear, 'hard-hgb':tree,
            'specialists':specialists}


def predict(rows, design, bundle):
    fields = design.candidates.fields
    independent = bundle['logit'].predict_proba(design.verify)[:,1]
    result = {'logit':independent, 'hard-hgb':bundle['hard-hgb'].predict_proba(design.verify)[:,1]}
    for label, identity in (
        ('scope',np.asarray([rows[i]['scope'] for i in design.candidates.indexes])),
        ('field',np.asarray(fields)),
    ):
        result[label] = independent.copy()
        for name, model in bundle['specialists'][label].items():
            mask = identity == name
            if mask.any():
                result[label][mask] = model.predict_proba(design.verify[mask])[:,1]
    ranks = []
    preference = bundle['rank']
    for block in design.slices:
        candidate = design.verify[block]
        differences = candidate[:,None,:] - candidate[None,:,:]
        probs = preference.predict_proba(differences.reshape(-1,candidate.shape[-1]))[:,1]
        ranks.append(probs.reshape(len(candidate),-1).mean(axis=1))
    return np.concatenate(ranks), result


def confidence_features(rows, design, prediction):
    rank, scores = prediction
    items = defaultdict(list)
    for i, block in enumerate(design.slices):
        fields = design.candidates.fields[block]
        indices = range(block.start,block.stop)
        winner = max(rank[j] for j in indices)
        none_score = rank[block.start+fields.index(NONE)]
        for j, value in zip(indices,fields,strict=True):
            if value != NONE:
                for method, prob in scores.items():
                    # Calibrates a recommendation using its candidate-level score and
                    # the separate ranker's margin relative to HOLD and to its winner.
                    items[method].append([float(np.log(np.clip(prob[j],1e-6,1-1e-6) /
                                                       np.clip(1-prob[j],1e-6,1-1e-6))),
                                          rank[j]-none_score,rank[j]-winner,float(rows[i]['scope']=='bom')])
    return {method:np.asarray(values) for method,values in items.items()}


def calibrate(rows, design, prediction):
    families = np.asarray([rows[i]['group'] for i in design.candidates.indexes])
    direct = np.asarray(design.candidates.fields) != NONE
    families = families[direct]
    expected = truth(rows,design.candidates)[direct]
    x = confidence_features(rows,design,prediction)
    outputs, models, diagnostics = {}, {}, {}
    for name, design_columns in x.items():
        oof = np.empty(len(expected))
        for fit, test in GroupKFold(n_splits=5).split(design_columns,expected,families):
            if set(families[fit]) & set(families[test]):
                raise ValueError('Calibration family overlap')
            oof[test] = fit_linear(design_columns[fit],expected[fit]).predict_proba(design_columns[test])[:,1]
        outputs[name] = oof
        models[name] = fit_linear(design_columns,expected)
        diagnostics[name] = {'before':float(np.mean((prediction[1][name][direct]-expected)**2)),
                             'out_of_family':float(np.mean((oof-expected)**2))}
    return outputs, models, diagnostics


def apply_calibration(rows,design,prediction,models):
    x = confidence_features(rows,design,prediction)
    return {name:model.predict_proba(x[name])[:,1] for name,model in models.items()}


def assemble(design, rank, probabilities, *, threshold, priority):
    selected, gates = {}, {}
    start = 0
    for i,block in enumerate(design.slices):
        fields = design.candidates.fields[block]
        direct = len(fields)-1
        relevant = probabilities[start:start+direct]
        start += direct
        rank_scores = dict(zip(fields,rank[block],strict=True))
        gates[i] = dict(zip((f for f in fields if f!=NONE),relevant,strict=True))
        weights = {}
        for f,p in gates[i].items():
            if p >= threshold:
                weights[f] = float(.35*(p-threshold)+rank_scores[f]+1e-5 if priority=='rank'
                                   else p-threshold+1e-5)
        selected[i] = weights | {NONE:0.}
    return selected,gates


def exact_assignment(rows, values, relation_models, strength):
    """Solve optional BOM pair bonuses globally under per-column and per-field capacities."""
    output = joint_choice(rows,values,0.)
    statuses = []
    for indexes in doc_groups(rows).values():
        if rows[indexes[0]]['scope'] != 'bom':
            continue
        edges = [(i,f,score) for i in indexes for f,score in values[i].items()
                 if f!=NONE and score>0. and allowed(rows[i],f)]
        if not edges:
            continue
        pair_edges = [(a,b,relation_models[f,g].predict_proba([pair_samples(rows[i],rows[j])])[0,1]-.5)
                      for a,(i,f,_) in enumerate(edges) for b,(j,g,_) in enumerate(edges)
                      if i!=j and (f,g) in relation_models]
        if not pair_edges:
            continue
        capacity = defaultdict(list)
        for k,(i,f,_) in enumerate(edges):
            capacity[('row',i)].append(k)
            capacity[('field',f)].append(k)
        count = len(edges)+len(pair_edges)
        at_most = lil_matrix((len(capacity)+3*len(pair_edges), count))
        limits = np.ones(at_most.shape[0])
        for line,indices in enumerate(capacity.values()):
            at_most[line,indices] = 1
        for k,(a,b,_) in enumerate(pair_edges):
            z = len(edges)+k
            line = len(capacity)+3*k
            at_most[line,[z,a]] = [1,-1]
            at_most[line+1,[z,b]] = [1,-1]
            at_most[line+2,[a,b,z]] = [1,1,-1]
            limits[line:line+2] = 0.
        objective = -np.asarray([score for _,_,score in edges]+[strength*bonus for _,_,bonus in pair_edges])
        solve = milp(objective, integrality=np.ones(count), bounds=Bounds(0.,1.),
                     constraints=LinearConstraint(at_most.tocsr(),-np.inf,limits),
                     options={'time_limit':1.})
        statuses.append(solve.status)
        if solve.success:
            for i in indexes:
                output[i] = None
            for (i,f,_),value in zip(edges,solve.x[:len(edges)],strict=True):
                if value>.5:
                    output[i] = f
    return output,statuses


def comparisons(rows, values, related, strength):
    independent = [max(score,key=score.get) for score in values.values()]
    independent = [f if f!=NONE else None for f in independent]
    # Unresolved duplicates in independent recommendations must remain HOLD.
    for indexes in doc_groups(rows).values():
        counts = defaultdict(int)
        for i in indexes:
            counts[independent[i]] += 1
        for i in indexes:
            if counts[independent[i]] > 1:
                independent[i] = None
    joint = joint_choice(rows,values,0.)
    exact,status = exact_assignment(rows,values,related,strength)
    return {'independent':independent,'hungarian':joint,'exact-bom':exact},status

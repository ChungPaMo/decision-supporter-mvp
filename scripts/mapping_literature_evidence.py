"""Independently scored correspondence evidence and registration-safe selection."""
from collections import defaultdict
from dataclasses import dataclass

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from mapping_classifier_corpus import DIRECT, NON, TRANSFORM
from mapping_fixed_h_models import NONE, doc_groups, inventory_relations, joint_choice, profile, relationships
from mapping_hybrid_local import allowed
from mapping_literature_model import FIELD_INDEX, FIELDS, ROLE, SCOPES, characters, sample_text
from mapping_research_features import CATALOG


ROLE_FIELDS = FIELDS[:-2]
EYE = np.eye(len(ROLE_FIELDS))


@dataclass
class Evidence:
    ids: list
    values: np.ndarray
    slices: dict
    semantic: np.ndarray


def profile_prototypes(rows):
    buckets = defaultdict(list)
    for r in rows:
        if r['state']==DIRECT:
            buckets[(r['scope'],r['gold'])].append(profile(r)[1])
    return {k:np.median(v,axis=0) for k,v in buckets.items()}


def evidence(rows, prototype, neural):
    head = characters([r['header'] for r in rows]).numpy()
    values = characters([sample_text(r['sample']) for r in rows]).numpy()
    neighbor = characters([' '.join(n['header'] for n in r['neighbors'][:5]) for r in rows]).numpy()
    positive = characters([ROLE[f][0] for f in ROLE_FIELDS]).numpy()
    counter = characters([ROLE[f][1] for f in ROLE_FIELDS]).numpy()
    profiles = [profile(r) for r in rows]
    pairs = {}
    for indexes in doc_groups(rows).values():
        contents = [profiles[i][0] for i in indexes]
        for i in indexes:
            cell = profiles[i][0]
            pairs[i] = [*relationships(cell,contents),
                        *inventory_relations(cell,[other for other in contents if other is not cell])]
    head_s, value_s, near_s = head@positive.T, values@positive.T, neighbor@positive.T
    head_n,value_n = head@counter.T, values@counter.T
    ids, matrix, vector = [], [], []
    counts = defaultdict(list)
    for i,r in enumerate(rows):
        evidence_scope = SCOPES.index(r['scope'])
        for f in CATALOG[r['scope']]:
            j = FIELD_INDEX[f]
            stat = profiles[i][1]
            typical = prototype.get((r['scope'],f))
            agreement = float(np.exp(-3*np.mean(abs(stat-typical)))) if typical is not None else 0.
            x = [*EYE[j],evidence_scope,head_s[i,j],value_s[i,j],near_s[i,j],agreement,
                 float(typical is not None),*stat,*pairs[i],head_n[i,j],value_n[i,j]]
            matrix.append(x)
            counts[i].append(len(ids))
            ids.append((i,f))
            vector.append(neural[i,j])
    return Evidence(ids,np.array(matrix),dict(counts),np.asarray(vector))


def train_evidence(rows, signal):
    labels = np.array([r['state']==DIRECT and r['gold']==f for i,f in signal.ids for r in (rows[i],)])
    # Each candidate is a separate binary example. A column with no semantic
    # field contributes only negative examples, with no cross-candidate softmax.
    views = {'typed':signal.values[:,:len(ROLE_FIELDS)+3],
             'combined':signal.values[:,:-2], 'counter-evidence':signal.values}
    return {view:make_pipeline(StandardScaler(),LogisticRegression(C=.40,max_iter=300)).fit(x,labels)
            for view,x in views.items()}


def infer_evidence(signal, models):
    result = {}
    matrix = {'typed':signal.values[:,:len(ROLE_FIELDS)+3],
              'combined':signal.values[:,:-2], 'counter-evidence':signal.values}
    for mode,model in models.items():
        probabilities = model.predict_proba(matrix[mode])[:,1]
        result[mode] = probabilities
    return result


def local_listwise(signal, independent, complementary, *, margin=.08):
    """Reorder only Top-3 when affirmative branches genuinely disagree."""
    scores = .55*independent+.45*complementary
    refined = scores.copy()
    routed = []
    for i,positions in signal.slices.items():
        if len(positions)<2:
            continue
        lead = sorted(positions,key=lambda k:-scores[k])
        local = max(positions,key=lambda k:independent[k])
        other = max(positions,key=lambda k:complementary[k])
        if local==other or complementary[other] <= 0. or scores[lead[0]]-scores[lead[1]]>=margin:
            continue
        shortlist = lead[:3]
        contextual = sorted(shortlist,key=lambda k:(-signal.semantic[k],-scores[k]))
        for k,original in zip(contextual,shortlist,strict=True):
            refined[k] = scores[original]
        routed.append(i)
    return refined,routed


def evidence_maps(rows, signal, independent):
    probabilities = dict(independent)
    fused, review = local_listwise(signal,probabilities['counter-evidence'],probabilities['combined'])
    probabilities['optional-listwise'] = fused
    return ({
        name:[{signal.ids[j][1]:float(scores[j]) for j in signal.slices[k]} for k in range(len(rows))]
        for name,scores in probabilities.items()
    },review)


def neural_maps(rows, values):
    return [{f:float(values[i,FIELD_INDEX[f]]) for f in (*CATALOG[r['scope']],NON,TRANSFORM)}
            for i,r in enumerate(rows)]


def rank_by_score(values):
    return [sorted((f for f in scores if f not in (NON,TRANSFORM)),key=lambda f:(-scores[f],f))
            for scores in values]


def direct_decisions(rows, scores, threshold, anchors=None):
    """Use existing compatibility and unique destinations only after semantic scoring."""
    locks = anchors if anchors is not None else [None]*len(rows)
    candidates = {}
    for indexes in doc_groups(rows).values():
        occupied = {locks[i] for i in indexes if locks[i] is not None}
        for i in indexes:
            s = scores[i]
            floor = max(threshold,s.get(NON,0.),s.get(TRANSFORM,0.))
            candidates[i] = {NONE:0.}
            if locks[i] is None:
                candidates[i].update({f:p-floor for f,p in s.items()
                                      if f not in occupied and allowed(rows[i],f) and p>floor})
    result = joint_choice(rows,candidates,0.)
    return [old or fresh for old,fresh in zip(locks,result,strict=True)]


def statuses(rows, semantic, predictions, threshold):
    result = []
    for r,s,predicted in zip(rows,semantic,predictions,strict=True):
        winner = max(s,key=s.get)
        if predicted:
            outcome = 'DIRECT_RECOMMENDATION'
        elif winner==NON:
            outcome = 'NON_MAPPING'
        elif winner==TRANSFORM:
            outcome = 'NEEDS_TRANSFORM'
        elif s[winner]>=threshold and not allowed(r,winner):
            outcome = 'REGISTRATION_RESTRICTED'
        elif s[winner]>=.25:
            outcome = 'REVIEW_CANDIDATE'
        else:
            outcome = 'SEMANTIC_UNRESOLVED'
        result.append({'status':outcome,'semantic_candidate':winner,'score':s[winner],
                       'restriction':r['guard'].get(winner),'direct':predicted})
    return result

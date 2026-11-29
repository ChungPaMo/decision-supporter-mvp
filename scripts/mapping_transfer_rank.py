"""Local semantic candidate and reranking research; no header-specific role additions."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from types import SimpleNamespace

import numpy as np
from scipy.optimize import linear_sum_assignment
from sklearn.ensemble import HistGradientBoostingClassifier

from evaluate_mapping_embeddings import OnnxEncoder, normalized
from evaluate_mapping_generalization import Frozen, legacy_judgement, model_input, read, row_view
from evaluate_mapping_hold_recall import ROOT
from mapping_generalization_data import DIRECT, NON, TRANSFORM, UNKNOWN
from mapping_phase5_evidence import format_issue
from mapping_research_data import csv_bytes, norm
from mapping_research_features import CATALOG
from mapping_research_neural import embed_scores, embed_set
from mapping_transfer_data import OUT

METHODS = ('semantic_definition', 'semantic_context', 'existing_plus_embedding', 'reverse_search',
           'similar_examples', 'trained_no_context', 'trained', 'trained_reverse', 'trained_review_veto',
           'staged_recovery')


def native_and_review(frame, source):
    """Keep format legality separate from semantic ranking and review eligibility."""
    hard = np.empty(frame.raw.shape, dtype=object)
    review = np.zeros(frame.raw.shape, dtype=bool)
    fields = frame.item.fields
    duplicates = Counter(norm(c['header']) for c in source['columns'])
    for i, c in enumerate(source['columns']):
        observation = frame.item.observations[i]
        for j, field in enumerate(fields):
            issue = format_issue(field, observation, c['header'])
            if not c['header'].strip() or duplicates[norm(c['header'])] > 1:
                issue = 'AMBIGUOUS_HEADER'
            hard[i, j] = issue
            if issue is None:
                review[i,j] = True
            elif issue == 'INVALID_OR_DATE_LIKE_IDENTIFIER' and not observation.flags['currency']:
                # Free-form ERP IDs can be preserved verbatim. Reserve them for review;
                # fully numeric date/month columns stay incompatible.
                review[i,j] = bool(observation.nonempty and not observation.flags['calendar_date']
                                   and observation.ratio('registration_period') < .2
                                   and not observation.flags['formula_or_error']
                                   and not observation.flags['native_number'])
            elif issue == 'LOCALE_NEEDS_CONFIRMATION':
                review[i,j] = all('.' in v and v.replace('.', '', 1).isdigit() for v in observation.scalar_values)
    return hard, review


def ranking(matrix, allowed, fields):
    return [[fields[j] for j in np.argsort(-row, kind='stable') if eligible[j]]
            for row, eligible in zip(matrix, allowed, strict=True)]


def raw_order(matrix, allowed, fields):
    return [line[:5] for line in ranking(matrix, allowed, fields)]


def reverse_bonus(matrix, allowed):
    eligible = np.where(allowed, matrix, -1)
    ranks = np.argsort(np.argsort(-eligible, axis=0, kind='stable'), axis=0, kind='stable')
    return 1 / (1+ranks)


def joint_ranks(matrix, allowed, fields, *, base=.18):
    """One-to-one lead with a private abstain option; alternatives remain visible."""
    rows, width = matrix.shape
    weights = np.full((rows, width+rows), -1.)
    weights[:, :width] = np.where(allowed, matrix-base, -1.)
    weights[np.arange(rows), width+np.arange(rows)] = 0.
    rr, cc = linear_sum_assignment(weights, maximize=True)
    result = ranking(matrix, allowed, fields)
    for i,j in zip(rr,cc,strict=True):
        if j < width:
            field = fields[j]
            result[i] = [field, *[x for x in result[i] if x != field]]
    return [line[:5] for line in result]


def select_sample(docs, each):
    groups = defaultdict(list)
    for doc in docs:
        groups[doc['entity']].append(doc)
    sampled = []
    for grouped in groups.values():
        ordered = sorted(grouped, key=lambda doc: sha256(doc['id'].encode()).hexdigest())
        sampled.extend(ordered[:each])
    return sampled


@dataclass
class Bundle:
    raw: dict
    frame: object
    hard: np.ndarray
    allowed: np.ndarray
    header: np.ndarray
    context: np.ndarray
    vectors: np.ndarray
    doc_vector: np.ndarray
    legacy: np.ndarray
    features: np.ndarray | None = None
    neighbors: np.ndarray | None = None


class SemanticTransfer:
    def __init__(self):
        self.baseline = Frozen()
        self.encoder = OnnxEncoder(ROOT / 'models/e5','e5',2)
        self.cache = OUT / 'vectors'
        self.cache.mkdir(exist_ok=True)

    def material(self, docs):
        valid = [(i,model_input(d)) for i,d in enumerate(docs) if not d.get('parse_blocked')]
        if not valid:
            return [None] * len(docs)
        sources = [x for _,x in valid]
        frames = self.baseline.frames(sources)
        head_vec, head_bank, _ = embed_set(self.encoder, sources, 'header', self.cache, 24)
        ctx_vec, ctx_bank, _ = embed_set(self.encoder, sources, 'confusion', self.cache, 24)
        head_scores = embed_scores(head_vec,head_bank,sources)
        ctx_scores = embed_scores(ctx_vec,ctx_bank,sources)
        result = [None] * len(docs)
        for (index,source),frame,h,c,head,ctx in zip(valid, frames, head_scores, ctx_scores, head_vec, ctx_vec, strict=True):
            order = [list(CATALOG[source['entity']]).index(f) for f in frame.item.fields]
            hard,review = native_and_review(frame, source)
            result[index] = Bundle(source,frame,hard,review,h[:,order],c[:,order],head,
                                   normalized(ctx.mean(axis=0, keepdims=True))[0],
                                   self.baseline.predict(frame)['two_stage'])
        return result

    def add_features(self, items):
        for item in items:
            if item is None:
                continue
            frame = item.frame
            scope = item.raw['entity']
            fields = frame.item.fields
            memo = self.examples[scope]
            sims = item.vectors @ memo['columns'].T
            form_sim = item.doc_vector @ memo['forms'].T
            consistent = sims + .18*form_sim[memo['row_form']][None,:]
            candidates, context = [], []
            for field in fields:
                subset = memo['targets']==field
                candidates.append(sims[:,subset].max(axis=1) if subset.any() else np.zeros(len(item.header)))
                context.append(consistent[:,subset].max(axis=1) if subset.any() else np.zeros(len(item.header)))
            items_ex = np.stack(candidates,axis=1)
            item.neighbors = np.stack(context,axis=1)
            shape = frame.item.features
            vectors = [item.header,item.context,items_ex,item.neighbors,frame.raw,item.legacy,
                       frame.item.relations,reverse_bonus(item.context,item.allowed),item.allowed.astype(float)]
            # Includes numeric/date/unit profile and field identity. No learned manual role or hand header features.
            raw_extras = shape[:,:,[0,1,2,3,4,5,9,10,11,12,13,14,15,16,17,18,19]]
            item.features = np.concatenate((np.stack(vectors,axis=-1),raw_extras,shape[:,:,20:]),axis=-1)

    def fit(self, mem_docs, train_docs):
        def memory(items, docs, scope):
            columns, forms, labels, owners = [],[],[],[]
            for item,doc in zip(items,docs,strict=True):
                if doc['entity'] != scope:
                    continue
                for k,col in enumerate(doc['columns']):
                    if col['expected']:
                        columns.append(item.vectors[k])
                        labels.append(col['expected'])
                        owners.append(len(forms))
                forms.append(item.doc_vector)
            return {'columns':np.asarray(columns),'forms':np.asarray(forms),
                    'targets':np.asarray(labels),'row_form':np.asarray(owners)}
        mem = self.material(mem_docs)
        self.examples = {scope:memory(mem,mem_docs,scope) for scope in CATALOG}
        items = self.material(train_docs)
        self.add_features(items)
        x, y, weights, columns, labels = [],[],[],[],[]
        for item, doc in zip(items,train_docs,strict=True):
            fields = item.frame.item.fields
            for i,col in enumerate(doc['columns']):
                if col['judgement']==UNKNOWN:
                    continue
                gold = col['expected']
                pairs = item.features[i]
                x.extend(pairs)
                y.extend([int(field==gold) for field in fields])
                weights.extend([3 if field==gold else 1 for field in fields])
                columns.append(pairs.max(axis=0))
                labels.append(col['judgement'])
        args = dict(max_iter=110,max_leaf_nodes=23,min_samples_leaf=12,l2_regularization=.3,random_state=544)
        x = np.asarray(x)
        self.learned = HistGradientBoostingClassifier(**args).fit(x,y,sample_weight=weights)
        self.local_fit = HistGradientBoostingClassifier(**args).fit(self.no_context(x),y,sample_weight=weights)
        self.applicable = HistGradientBoostingClassifier(**args).fit(columns,labels)
        return {'memory_documents':len(mem_docs),'train_documents':len(train_docs),
                'training_pairs':len(y),'column_labels':dict(Counter(labels))}

    @staticmethod
    def no_context(x):
        return np.delete(x,[1,3,6,7],axis=-1)

    def weigh(self,item):
        f = item.frame
        fields = f.item.fields
        x = item.features
        x2 = x.reshape(-1,x.shape[-1])
        learned = self.learned.predict_proba(x2)[:,1].reshape(f.raw.shape)
        local = self.local_fit.predict_proba(self.no_context(x2))[:,1].reshape(f.raw.shape)
        app = self.applicable.predict_proba(x.max(axis=1))
        label_order = list(self.applicable.classes_)
        # The existing prior is retained here only for the explicit ensemble comparator.
        combo = .60*item.legacy + .40*(np.clip(.5+2*item.context,0,1))
        matrix = {
            'semantic_definition': item.header,'semantic_context': .5*item.header+.5*item.context,
            'existing_plus_embedding': combo,
            'reverse_search': .5*item.context+.5*item.header+.045*reverse_bonus(combo,item.allowed),
            'similar_examples': .5*item.context+.5*item.neighbors,
            'trained_no_context': local,'trained':learned,
            'trained_reverse':learned+.035*reverse_bonus(learned,item.allowed),
            'trained_review_veto':learned,
        }
        # Explicit negative evidence from the learned applicability head. Score confidence alone does not drop candidates.
        adverse = app[:,label_order.index(NON)] > .85
        transform = app[:,label_order.index(TRANSFORM)] > .85 if TRANSFORM in label_order else np.zeros_like(adverse)
        veto = (adverse | transform) & (learned.max(axis=1) < .55)
        orders = {k:raw_order(v,item.allowed,fields) for k,v in matrix.items()}
        orders['trained_reverse'] = joint_ranks(matrix['trained_reverse'],item.allowed,fields)
        orders['trained_review_veto'] = raw_order(learned,item.allowed & ~veto[:,None],fields)
        # Existing reviewed suggestions retain a visible path. A learned negative vote can
        # withhold only newly introduced review candidates, leaving the full audit ranking.
        legacy_order, _ = self.baseline.rank(item.raw)
        old = legacy_order[self.baseline.policy['method']]
        staged = .82*learned + .18*item.legacy
        mask = item.allowed & (~veto[:,None] | np.array([bool(r) for r in old])[:,None])
        orders['staged_recovery'] = raw_order(staged,mask,fields)
        matrix['staged_recovery'] = staged
        return orders,matrix,[{k:float(v) for k,v in zip(label_order,row,strict=True)} for row in app]

    def score(self, docs):
        bundles = self.material(docs)
        self.add_features(bundles)
        scored = []
        for doc,b in zip(docs,bundles,strict=True):
            scored.append((doc,*self.weigh(b),b) if b is not None else (doc,{}, {}, [], None))
        return scored


def comparison(scored, method):
    c = Counter(documents=len(scored),direct=0,top1=0,top3=0,empty=0,wrong_first=0,non=0,non_visible=0,
                transform=0,transform_visible=0,unknown=0,unknown_visible=0)
    for d,orders,_,_,_ in scored:
        for col,row in zip(d['columns'],orders.get(method,[[]]*len(d['columns'])),strict=True):
            label = col['judgement']
            gold = col['expected']
            if gold:
                c['direct'] += 1
                c['top1'] += row[:1]==[gold]
                c['top3'] += gold in row[:3]
                c['empty'] += not row
                c['wrong_first'] += bool(row) and row[0]!=gold
            else:
                key = {NON:'non',TRANSFORM:'transform',UNKNOWN:'unknown'}[label]
                c[key] += 1
                c[key+'_visible'] += bool(row)
    return dict(c)


def training_corpora(engine, parent):
    sources = engine.baseline.splits
    memory = select_sample(sources['Phase 5 extra train'],13) + select_sample(sources['HOLD train'],7)
    train = (select_sample(sources['Phase 1 generator train'],32) + select_sample(sources['Phase 6 development'],14) +
             select_sample(sources['Phase 5 development'],10) + sources['HOLD development'] +
             read(parent/'cal_fit-panel.json')['data'] + read(parent/'cal_risk-panel.json')['data'])
    memory = [legacy_judgement(d) for d in memory]
    train = [d if all('judgement' in c for c in d['columns']) else legacy_judgement(d) for d in train]
    if {d['id'] for d in memory} & {d['id'] for d in train}:
        raise ValueError('Memory examples overlap discriminator training')
    return memory,train


def inspected(scored, method):
    """Broad suggestions are review-only. Do not promote new, semantically recovered pairs."""
    return { (d['id'],i): rank[0] for d,orders,_,_,b in scored if b is not None
             for i,rank in enumerate(orders[method],1) if rank }

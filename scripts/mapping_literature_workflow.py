"""Confirmed mapping reuse and explicitly simulated user queries."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import re

from app.ingest.mapping import norm_header
from mapping_classifier_corpus import DIRECT, NON, TRANSFORM
from mapping_fixed_h_models import doc_groups, profile
from mapping_hybrid_local import allowed
from mapping_literature_evidence import direct_decisions, rank_by_score
from mapping_literature_model import RELATED_SET
from mapping_research_data import sha


FORMAT_UNITS = frozenset(('ea','kg','g','lb','m','cm','mm','l','ml','set','pcs','박스','개','kgf','%'))
ANCHORS = {'bom':('bom_id','product_id','component_id','bom_version','qty_per'),
           'inventory':('item_id','as_of_date','on_hand_qty','available_qty')}


def signature(row):
    observed = tuple(sorted({str(t).casefold() for t in row['types'] if t is not None}))
    shapes = profile(row)[1]
    values = {str(v).strip().casefold() for v in row['sample'] if v is not None}
    tokens = set(re.findall(r'[a-z%가-힣]+',row['header'].casefold()))
    units = sorted((values|tokens)&FORMAT_UNITS)
    return norm_header(row['header']),observed,tuple(units),bool(shapes[2]>.8),bool(shapes[6]>.8)


@dataclass(frozen=True)
class ConfirmedTable:
    namespace: tuple
    document: str
    confirmed_at: int
    fingerprint: str
    observations: frozenset
    approved: tuple


class ConfirmedHistory:
    def __init__(self):
        self.tables = defaultdict(list)

    def remember(self, namespace, document, at, rows, confirmed, *, verified):
        if not verified:
            raise ValueError('Explicit confirmation is required')
        if len(rows)!=len(confirmed) or any(rows[i]['scope']!=namespace[1] for i in range(len(rows))):
            raise ValueError('Inconsistent confirmed mapping scope')
        signatures = [signature(row) for row in rows]
        counts = Counter(signatures)
        targets = Counter(f for f in confirmed if f)
        suitable = tuple((s,f) for s,f,r in zip(signatures,confirmed,rows,strict=True)
                         if f and counts[s]==1 and targets[f]==1 and allowed(r,f))
        rec = ConfirmedTable(namespace,document,at,sha(sorted(signatures)),frozenset(signatures),suitable)
        self.tables[namespace].append(rec)

    def suggestions(self, namespace, document, at, rows, *, minimum=.60):
        if any(row['scope']!=namespace[1] for row in rows):
            raise ValueError('History lookup scope mismatch')
        signatures = [signature(r) for r in rows]
        shapes = frozenset(signatures)
        fingerprint = sha(sorted(signatures))
        previous = [r for r in self.tables[namespace] if r.confirmed_at<at and r.document!=document]
        similarities = [(len(shapes&rec.observations)/max(len(shapes|rec.observations),1),rec) for rec in previous]
        similar = [(similarity,rec) for similarity,rec in similarities if similarity>=minimum]
        if not similar:
            return [None]*len(rows),'new',None
        value,source = max(similar,key=lambda x:(x[0],x[1].confirmed_at,x[1].document))
        contenders = [rec for v,rec in similar if v==value]
        recorded = dict(source.approved)
        counts = Counter(norm_header(r['header']) for r in rows)
        offers = []
        for s,r in zip(signatures,rows,strict=True):
            candidate = recorded.get(s)
            claims = {f for rec in contenders for signature_,f in rec.approved if signature_==s}
            offers.append(candidate if candidate and len(claims)==1 and counts[s[0]]==1 and allowed(r,candidate) else None)
        duplicates = Counter(f for f in offers if f)
        return [f if duplicates[f]<=1 else None for f in offers],(
            'repeat' if source.fingerprint==fingerprint else 'changed'),source.document


def replay_history(rows, groups, local, scope_key):
    """Each spreadsheet is scored before its simulated confirmation is recorded."""
    engine = ConfirmedHistory()
    results = list(local)
    registration = []
    for at,(doc,indexes) in enumerate(groups.items()):
        sample = [rows[i] for i in indexes]
        namespace = (scope_key,sample[0]['scope'],'h-registered-schema-v1')
        reuse,kind,prior_doc = engine.suggestions(namespace,doc,at,sample)
        check = {f for f in reuse if f}
        result = [old or (local[i] if local[i] not in check else None)
                  for i,old in zip(indexes,reuse,strict=True)]
        for i,f in zip(indexes,result,strict=True):
            results[i] = f
        registration.append({'document':doc,'cohort':kind,'source_document':prior_doc,
                             'indexes':indexes,'reused':sum(f is not None for f in reuse)})
        accepted = [row['gold'] if row['state']==DIRECT else None for row in sample]
        engine.remember(namespace,doc,at,sample,accepted,verified=True)
    return results,registration


def anchor_priority(rows, candidates, active, relations, method):
    def margin(k):
        lead = sorted(candidates[k].values(),reverse=True)
        return lead[0]-lead[1] if len(lead)>1 else 1.
    def influence(k):
        return sum(float(relations[k,j]) for j in active if k!=j) if relations is not None else 0.
    if method=='least-confidence':
        return min(active,key=lambda k:(max(candidates[k].values()),k))
    if method=='smallest-margin':
        return min(active,key=lambda k:(margin(k),k))
    if method=='highest-influence':
        return min(active,key=lambda k:(-influence(k),margin(k),k))
    rank = rank_by_score(candidates)
    def key(k):
        fields = ANCHORS[rows[k]['scope']]
        priorities = [fields.index(f) for f in rank[k][:2] if f in fields]
        return (min(priorities,default=len(fields)),margin(k),k)
    return min(active,key=key)


def simulate_anchor(rows, baseline, scores, relations, threshold, method, *, query_count=1):
    output = list(baseline)
    queried, saved_questions = [], 0
    spared, fully_resolved_spared = [], []
    for doc,indexes in doc_groups(rows).items():
        local = [rows[i] for i in indexes]
        prior = [baseline[i] for i in indexes]
        choices = [i for i,p in enumerate(prior) if p is None]
        if not choices:
            continue
        r = relations.get(indexes[0])
        proposals = [dict(scores[i]) for i in indexes]
        remaining = list(choices)
        locks = list(prior)
        for _ in range(min(query_count,len(choices))):
            q = anchor_priority(local,proposals,remaining,r,method)
            remaining.remove(q)
            queried.append(indexes[q])
            answer = local[q]['gold'] if local[q]['state']==DIRECT else None
            if answer and allowed(local[q],answer):
                for j,f in enumerate(locks):
                    if f==answer and j!=q:
                        locks[j] = None
                locks[q] = answer
                for peer in remaining:
                    weight = float(r[q,peer]) if r is not None else .5
                    for field in proposals[peer]:
                        if frozenset((field,answer)) in RELATED_SET:
                            proposals[peer][field] = min(1.,proposals[peer][field]+.18*max(0.,weight-.35))
            else:
                proposals[q] = {TRANSFORM:1.} if local[q]['state']==TRANSFORM else {NON:1.}
        new = direct_decisions(local,proposals,threshold,locks)
        for i,f in zip(indexes,new,strict=True):
            output[i] = f
        if all(new[j] is not None or max(proposals[j],key=proposals[j].get) in (NON,TRANSFORM)
               for j in remaining):
            spared.append(doc)
            if all((gold['state']==DIRECT and f==gold['gold']) or (gold['state']!=DIRECT and f is None)
                   for gold,f in zip(local,new,strict=True)):
                fully_resolved_spared.append(doc)
        saved_questions += sum(new[j] is not None for j in remaining)
    return output,{'asked':len(queried),'questions':queried,'deferred_questions_replaced_by_suggestions':saved_questions,
                   'potential_paid_document_bypass':spared,'verified_potential_bypass':fully_resolved_spared}

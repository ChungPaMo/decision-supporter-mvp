"""Scoped, non-transitive evidence for representative-document mapping research."""

from collections import Counter, defaultdict
from dataclasses import dataclass

import numpy as np

from app.ingest.mapping import norm_header
from mapping_fixed_h_models import profile
from mapping_hybrid_local import allowed
from mapping_literature_evidence import direct_decisions
from mapping_literature_workflow import signature
from mapping_target_consensus import neighbors


REJECT = 'REJECT_DIRECT'


@dataclass(frozen=True)
class Context:
    organization: str
    schema_version: str
    upload_batch: str


def evidence_graph(rows, documents, contexts, source_digests, overlap=.35, value_check=False):
    if any(not isinstance(context,Context) or any(not x for x in
           (context.organization,context.schema_version,context.upload_batch)) for context in contexts.values()):
        raise ValueError('Full server-side evidence scope is required')
    if set(source_digests)!=set(documents) or any(not digest for digest in source_digests.values()):
        raise ValueError('Source fingerprints are required to exclude aliases')
    source = {i:source_digests[doc] for doc,ids in documents.items() for i in ids}
    graph = neighbors(rows,documents,contexts,overlap)
    filtered = []
    for i,peers in enumerate(graph):
        seen = {source[i]} if i in source else set()
        eligible = []
        for j in sorted(peers):
            if source[j] not in seen:
                seen.add(source[j])
                eligible.append(j)
        filtered.append(eligible)
    graph = filtered
    if not value_check:
        return graph
    signatures = [signature(row) for row in rows]
    shapes = [profile(row)[1] for row in rows]
    # Compare observed types, units and shape, with tolerance for quantity drift.
    return [[j for j in peers if signatures[i][1:]==signatures[j][1:]
             and np.mean(np.abs(shapes[i]-shapes[j]))<=.26] for i,peers in enumerate(graph)]


def representative_order(rows, groups, graph, local, redundancy):
    owner = {i:doc for doc,ids in groups.items() for i in ids}
    coverage = defaultdict(set)
    for i,peers in enumerate(graph):
        for j in peers:
            coverage[owner[j]].add(i)
    weights = [2 if value is None else 1 for value in local]
    covered = Counter()
    keys = {doc:tuple(sorted(norm_header(rows[i]['header']) for i in ids)) for doc,ids in groups.items()}
    remaining, order = set(groups), []
    while remaining:
        best = max(remaining,key=lambda d:(sum(weights[i] for i in coverage[d] if covered[i]<redundancy),
                                           sum(local[i] is None for i in groups[d]),keys[d],d))
        order.append(best)
        remaining.remove(best)
        covered.update(coverage[best])
    return order


def count_votes(graph, signals, *, by_document=True):
    """One donor may provide diverse model answers but only one lead vote."""
    counted = []
    for peers in graph:
        votes = Counter()
        for j in peers:
            choices = signals[j]
            if not choices:
                continue
            ranked = choices.most_common()
            if by_document:
                if len(ranked)==1 or ranked[0][1]>ranked[1][1]:
                    votes[ranked[0][0]] += 1
            else:
                votes.update(choices)
        counted.append(votes)
    return counted


def apply_peer_decision(rows, baseline, votes, *, minimum=2, fraction=.75, reject=False, editable=None):
    locked = list(baseline)
    proposed = []
    for i, choices in enumerate(votes):
        offers = {}
        top = choices.most_common(1)
        if top:
            field,hits = top[0]
            strength = hits/choices.total()
            if strength>=fraction and hits>=minimum:
                may_edit = editable is not None and editable[i]
                if field==REJECT:
                    if reject and may_edit and strength>=.8:
                        locked[i] = None
                elif allowed(rows[i],field):
                    if may_edit and strength>=.85 and locked[i] and locked[i]!=field and not choices[locked[i]]:
                        locked[i] = None
                    offers[field] = hits
        proposed.append(offers)
    return direct_decisions(rows,proposed,0.,locked)


def model_signals(rows, groups, grouped_responses, *, active, base=None, veto=True):
    """Convert direct claims and explicit provider abstention concepts to per-source evidence."""
    output = [Counter() for _ in rows]
    for doc in active:
        positions = groups[doc]
        for pos,i in enumerate(positions):
            if base and base[i]:
                output[i][base[i]] += 3
            for entry in grouped_responses:
                detail = entry.get(doc,{}).get('choices',{})
                key = str(pos)
                field = detail.get(key)
                concept = entry.get(doc,{}).get('concepts',{}).get(key)
                if field and allowed(rows[i],field):
                    output[i][field] += 1
                elif veto and concept in ('NON_MAPPING','NEEDS_TRANSFORM'):
                    output[i][REJECT] += 1
    return output

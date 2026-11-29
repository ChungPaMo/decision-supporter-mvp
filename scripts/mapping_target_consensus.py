"""Role evidence across a batch of comparable, authorized spreadsheet layouts."""

from collections import Counter
from dataclasses import dataclass

from app.ingest.mapping import norm_header
from mapping_hybrid_local import allowed
from mapping_literature_evidence import direct_decisions


@dataclass(frozen=True)
class PeerEvidence:
    count: int
    votes: Counter
    support: Counter


def neighbors(rows, documents, partitions, overlap):
    """Use observable names and scope only. No file-name or template-ID feature."""
    if set(partitions)!=set(documents):
        raise ValueError('Every document must have an authorized peer partition')
    keys = [norm_header(r['header']) for r in rows]
    lookups = {}
    for document,indexes in documents.items():
        header_counts = Counter(keys[i] for i in indexes)
        lookups[document] = {keys[i]:i for i in indexes if keys[i] and header_counts[keys[i]]==1}
    neighbors_by_column = [[] for _ in rows]
    for document,indexes in documents.items():
        left = lookups[document]
        for other,lookup in lookups.items():
            if (other == document or partitions[document]!=partitions[other] or
                    rows[indexes[0]]['scope']!=rows[documents[other][0]]['scope']):
                continue
            common = left.keys() & lookup.keys()
            union = left.keys() | lookup.keys()
            if union and len(common)/len(union)>=overlap:
                for header in sorted(common):
                    neighbors_by_column[left[header]].append(lookup[header])
    return neighbors_by_column


def aggregate(peers, locked, claims):
    evidence = []
    for other_columns in peers:
        counts, support = Counter(), Counter()
        for index in other_columns:
            votes = Counter(values[index] for values in claims if values[index])
            if locked[index]:
                votes[locked[index]] += 3
            counts.update(votes)
            support.update(votes.keys())
        evidence.append(PeerEvidence(len(other_columns),counts,support))
    return evidence


def recommend(rows, current, evidence, *, minimum, agreement, edit=False, source_minimum=1):
    """Only direct legal, uniquely assigned fields enter the existing recommender."""
    base, offers = list(current), []
    for i,(row,item) in enumerate(zip(rows,evidence,strict=True)):
        proposal = {}
        if item.count>=minimum and item.votes:
            field,count = item.votes.most_common(1)[0]
            total = item.votes.total()
            if count/total>=agreement and item.support[field]>=source_minimum and allowed(row,field):
                proposal[field] = count
                if (edit and base[i] and base[i]!=field and count/total>=.90
                        and item.support[field]>=minimum and item.votes[base[i]]/total<=.10):
                    proposal[base[i]] = max(.25,item.votes[base[i]])
                    base[i] = None
        offers.append(proposal)
    return direct_decisions(rows,offers,0.,base)

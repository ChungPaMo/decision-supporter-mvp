"""Read archived Pro prompts, column decisions and billing without network writes."""
from collections import Counter, defaultdict

import joblib

from contracts.mapping_review import decode_mapping, strict_json
from evaluate_mapping_fixed_h import cost
from evaluate_mapping_hybrid_v2 import job_for
from evaluate_mapping_low_cost_hybrid import ENDPOINT, guard, make_job, split
from evaluate_mapping_solar_study import solar_job
from mapping_hybrid_local import METHODS, model_inputs, priority, probabilities, route_docs
from mapping_solar_study_budget import OUT, read_json, read_response, request_sha


ARCHIVE = OUT/'low-cost-hybrid'


def events():
    return {s['request_sha256']:s for s in map(strict_json,(OUT/'study-billing.jsonl').read_bytes().splitlines())
            if s['state']=='RECEIVED'}


def decoded_reply(digest,endpoint,wire,ids,vocab):
    if request_sha(endpoint,wire) != digest:
        raise ValueError('Archived wire changed')
    cache = OUT/(digest+'.json')
    if not cache.exists():
        return None
    return decode_mapping(read_response(cache,digest),endpoint,ids,vocab,keyed=True)


def full_archive(panel,rows):
    groups = split(rows)
    source = {book['family']:book for book in panel['data']}
    plan = read_json(OUT/'independent-h-request-plan.json')['requests']
    choices, trace = [None]*len(rows), {}
    for item in plan:
        if item['method'] != 'pro-D':
            continue
        doc = item['document']
        indexes = groups[doc]
        digest = item['request_sha256']
        request = solar_job(source[doc],[(rows[i],None,[]) for i in indexes],'pro-D')
        decoded = decoded_reply(digest,*request)
        fields = decoded.values if decoded else {}
        mapped, rejected = guard(rows,indexes,fields)
        for position,i in enumerate(indexes):
            key = str(position)
            choices[i] = mapped.get(key)
            candidate = fields.get(key)
            concept = decoded.concepts.get(key) if decoded else None
            reason = (rejected.get(key) or (decoded.rejected.get(key) if decoded else 'PROVIDER_FAILURE')
                      or concept or 'NO_RESPONSE_FIELD')
            claims = [rows[indexes[int(other)]]['id'] for other,target in fields.items() if target==candidate]
            trace[i] = {'document':doc,'id':rows[i]['id'],'scope':rows[i]['scope'],'header':rows[i]['header'],
                        'request_sha256':digest,'model_concept':concept,'proposed_field':candidate,
                        'accepted_field':choices[i],'reason':reason,'claim_ids':claims}
    if len(trace)!=len(rows):
        raise ValueError('Incomplete historical Pro replay')
    return choices,trace


def targeted_archive(panel, rows):
    """Replay equal target IDs across the five historical strategies."""
    picks,ranked,_ = model_inputs(rows)
    method,cap = read_json(ARCHIVE/'h-offline.json')['candidate_for_live'].split(':')
    model = joblib.load(ARCHIVE/'routing-gate.joblib')
    info = list(priority(rows,picks,probabilities(model,rows,picks,ranked),METHODS[method]))
    groups = split(rows)
    wanted = route_docs(rows,info,float(cap))
    source = {book['family']:book for book in panel['data']}
    styles = ('generic','specialist','hint','explicit','relationship')
    outputs, requested, costs = defaultdict(dict), defaultdict(dict), defaultdict(dict)
    bill = events()
    for name in ('live-plan-H.json','live-plan-H-v2.json'):
        for request in read_json(ARCHIVE/name)['requests']:
            doc,style = request['document'],request['style']
            if style not in styles:
                continue
            builder = (job_for(source[doc],rows,groups[doc],wanted[doc],info,style)
                       if style in ('explicit','relationship')
                       else make_job(rows,groups[doc],wanted[doc],info,style))
            digest = request['request_sha256']
            decoded = decoded_reply(digest,ENDPOINT,*builder)
            if decoded is None:
                continue
            outputs[style][doc] = decoded.values
            requested[style][doc] = list(builder[1])
            costs[style][doc] = bill[digest]
    common = set.intersection(*(set(outputs[style]) for style in styles))
    indexes = {doc:[i for i in wanted[doc] if all(str(groups[doc].index(i)) in requested[style][doc]
                                                    for style in styles)] for doc in sorted(common)}
    if not indexes or not any(indexes.values()):
        raise ValueError('No comparable targeted requests in cache')
    comparable = {style:{doc:outputs[style][doc] for doc in indexes} for style in styles}
    return groups,indexes,comparable,{style:cost(list(indexes),costs[style]) for style in styles}


def hold_reason(trace, row):
    if trace['reason']=='PROVIDER_FAILURE':
        return 'provider-failure'
    if trace['proposed_field']==row['gold']:
        return 'matching-field-blocked-by-'+trace['reason']
    if trace['proposed_field']:
        return 'wrong-field-blocked-by-'+trace['reason']
    return 'model-'+trace['reason']


def slice_metrics(rows,pro, proposed, indexes):
    counts = Counter()
    for i in indexes:
        expected = rows[i]['gold'] if rows[i]['state']=='DIRECT' else None
        counts['target_rows'] += 1
        counts['pro_hold_direct'] += expected is not None and pro[i] is None
        counts['correct'] += expected is not None and proposed[i]==expected
        counts['wrong'] += proposed[i] is not None and proposed[i]!=expected
        counts['recovered'] += expected is not None and pro[i] is None and proposed[i]==expected
    return dict(counts)

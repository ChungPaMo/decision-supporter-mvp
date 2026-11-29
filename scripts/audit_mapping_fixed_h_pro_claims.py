"""Trace every claimant for Pro's 22 archived correct-but-rejected fields."""
from collections import Counter

from contracts.mapping_review import decode_mapping
from evaluate_mapping_fixed_h import H_SHA
from evaluate_mapping_low_cost_hybrid import guard, split
from evaluate_mapping_solar_study import independent_rows, solar_job
from mapping_fixed_h_oof import ART
from mapping_solar_study_budget import OUT, read_json, read_response, request_sha, store_new


def audit():
    panel, rows, _ = independent_rows()
    if panel['sha256'] != H_SHA:
        raise ValueError('H changed')
    groups = split(rows)
    documents = {value['family']: value for value in panel['data']}
    plan = {item['document']: item['request_sha256']
            for item in read_json(OUT/'independent-h-request-plan.json')['requests'] if item['method'] == 'pro-D'}
    expected = read_json(ART/'pro-22-review.json')
    local = read_json(ART/'agreement/h-agreement-predictions.json')
    if local['columns'] != [row['id'] for row in rows]:
        raise ValueError('Changed column alignment')
    results = []
    for document in sorted({item['document'] for item in expected}):
        indexes = groups[document]
        endpoint, wire, fields, choices = solar_job(
            documents[document], [(rows[i], None, []) for i in indexes], 'pro-D')
        digest = plan[document]
        if request_sha(endpoint, wire) != digest:
            raise ValueError('Changed historical wire')
        reply = read_response(OUT/(digest+'.json'), digest)
        decoded = decode_mapping(reply, endpoint, fields, choices, keyed=True)
        _, rejected = guard(rows, indexes, decoded.values)
        for item in (value for value in expected if value['document'] == document):
            target = item['candidate']
            claimants = [str(pos) for pos in range(len(indexes)) if decoded.values.get(str(pos)) == target]
            sources = [rows[indexes[int(key)]] for key in claimants]
            match = [key for key, row in zip(claimants, sources, strict=True) if row['header'] == item['header']]
            if len(match) != 1 or rejected.get(match[0]) != item['reason']:
                raise ValueError('Archived rejection does not reproduce')
            if item['reason'] == 'DUPLICATE_TARGET' and len(sources) < 2:
                raise ValueError('Missing competing source columns')
            support = [rows[i]['id'] for i in indexes if local['predictions']['correct-and-add'][i] == target]
            source_id = rows[indexes[int(match[0])]]['id']
            results.append(item | {'id': source_id, 'request_sha256': digest,
                                   'raw_claimants': [{'id': row['id'], 'header': row['header'],
                                                      'state': row['state']} for row in sources],
                                   'strict_local_support': support, 'strict_supports_gold': support == [source_id]})
    store_new(ART/'pro-22-full-claims.json', {'h': H_SHA, 'columns': results})
    print('Full Pro review:', dict(Counter((item['reason'], item['strict_supports_gold']) for item in results)))


if __name__ == '__main__':
    audit()

"""Resume the frozen H requests while preserving uncertain reservations."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Event

from contracts.mapping_review import decode_mapping, strict_json
from evaluate_mapping_solar_study import (create_plan, development, final_panel_plan, score_g_study)
from mapping_solar_phase8_sync import inspect_snapshot
from mapping_research_data import sha
from mapping_solar_study_budget import (OUT, PREVIEW, SHARED_CACHE, paid_transport, read_json, snapshot_path, store_new)


def is_transient_failure(row):
    status = row.get('http_status')
    return row['state']=='FAILED' and (row.get('error')=='TimeoutError' or status in (408,429,500,502,503,504))


def failed_events(audit):
    return {row['request_sha256']:row for row in map(strict_json,audit.read_bytes().splitlines())
            if row['state']=='FAILED'}


def same_experiment(old, current):
    omitted = {'study_code_sha256','plan_sha256'}
    return (old['plan_sha256'] == sha({key:value for key,value in old.items() if key!='plan_sha256'}) and
            {key:value for key,value in old.items() if key not in omitted} ==
            {key:value for key,value in current.items() if key not in omitted})


def response_for(transport, request, approved, failures, unresolved):
    doc,name,(endpoint,wire,allowed,vocab) = request
    digest = approved['request_sha256']
    if digest in unresolved:
        return {'document':doc['family'],'method':name,'values':{},'concepts':{},
                'contract_issues':{'PROVIDER_UNRESOLVED':1}}
    prior_failure = failures.get(digest)
    if prior_failure is None:
        try:
            body = transport.call(endpoint,wire,approved,stage='final')
        except ValueError as error:
            if str(error)!='Provider failed; reservation retained':
                raise
            with transport.accounting_lock:
                prior_failure = failed_events(transport.ledger).get(digest)
            if prior_failure is None:
                raise
    if prior_failure is not None:
        if not is_transient_failure(prior_failure):
            raise ValueError('Non-transient provider failure requires review; no retry')
        result = {'values':{},'concepts':{},'contract_issues':{'PROVIDER_FAILURE':1}}
    else:
        decoded = decode_mapping(body,endpoint,allowed,vocab,keyed=True)
        result = {'values':decoded.values,'concepts':decoded.concepts,'contract_issues':decoded.issues}
    return {'document':doc['family'],'method':name,**result}


def resume():
    source = snapshot_path()
    snapshot = inspect_snapshot(SHARED_CACHE,source)
    product, _, baseline, jobs = development()
    dev = create_plan(product,baseline,jobs,snapshot)
    checked, grouped, jobs = final_panel_plan(dev,snapshot)
    frozen = read_json(OUT/'independent-h-request-plan.json')
    if not same_experiment(frozen,checked):
        raise ValueError('Cannot resume a different H request plan')
    result_path = OUT/'independent-h-solar-results.json'
    if result_path.exists():
        raise ValueError('H result already exists')
    continuation = OUT/'independent-h-execution-continuation.json'
    payload = {'original_plan_sha256':frozen['plan_sha256'],'continued_plan':checked}
    if continuation.exists():
        if read_json(continuation) != payload:
            raise ValueError('Cannot change a resumed execution plan')
    else:
        store_new(continuation,payload)
    indexed, queues = {}, defaultdict(list)
    for index,(job,approval) in enumerate(zip(jobs,checked['requests'],strict=True)):
        model = approval['model']
        lane = index//3%3 if model==PREVIEW else 0
        queues[(model,lane)].append((index,job,approval))
    with paid_transport(checked,source=source) as transport:
        failures = failed_events(transport.ledger)
        prior = list(map(strict_json,transport.ledger.read_bytes().splitlines()))
        unresolved = ({row['request_sha256'] for row in prior if row['state']=='RESERVED'} -
                      {row['request_sha256'] for row in prior if row['state']!='RESERVED'})
        stop = Event()

        def run(queue):
            try:
                return {idx:response_for(transport,job,approval,failures,unresolved)
                        for idx,job,approval in queue if not stop.is_set()}
            except BaseException:
                stop.set()
                raise

        with ThreadPoolExecutor(max_workers=len(queues)) as pool:
            for done in as_completed([pool.submit(run,queue) for queue in queues.values()]):
                indexed.update(done.result())
                print(f'H frozen requests accounted for: {len(indexed)}/{len(jobs)}',flush=True)
    results = [indexed[i] for i in range(len(jobs))]
    store_new(result_path,{'development_plan_sha256':frozen['plan_sha256'],'selection':frozen['selection'],
                           'continued_plan_sha256':checked['plan_sha256'],
                           'responses':results,'metrics':score_g_study(results,grouped)})


if __name__ == '__main__':
    resume()

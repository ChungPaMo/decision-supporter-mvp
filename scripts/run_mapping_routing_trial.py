"""Guarded live Mini/Preview comparison on the same H representative documents."""

import argparse
from collections import Counter
from time import perf_counter

from evaluate_mapping_fixed_h_bottlenecks import load_frozen_h
from evaluate_mapping_literature_fusion import costs
from freeze_mapping_routing import RESULT, TARGET, verify
from mapping_fixed_h_pro_replay import events
from mapping_routing_evidence import Context, evidence_graph, representative_order
from mapping_solar_study_budget import MINI, PREVIEW, read_json, store_new
from mapping_research_data import sha
from run_mapping_literature_followup import collect, execute, plan_jobs
from run_mapping_target_optimization import archived_inputs, build_verification


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--execute',action='store_true')
    args = parser.parse_args()
    frozen = verify()
    panel,rows,_ = load_frozen_h()
    groups,_,_,_ = archived_inputs(rows)
    path = read_json(TARGET/'decisions.json')
    local = path['policies']['free-refine/teacher-contrast/0.85']
    earlier = path['policies']['prior-free-preserve']
    scope = dict.fromkeys(groups,Context('authorized-h','bom-inventory-v1','research-upload-h'))
    digests = {d['family']:d['source_sha256'] for d in panel['data']}
    graph = evidence_graph(rows,groups,scope,digests)
    sources = representative_order(rows,groups,graph,local,2)[:24]
    jobs = []
    for doc in sources:
        ids = groups[doc]
        targets = [pos for pos,i in enumerate(ids) if not local[i] or local[i]!=earlier[i]]
        if not targets:
            continue
        for model in (MINI,PREVIEW):
            job = build_verification(rows,ids,targets,{},'contrast',model,doc)
            job[2]['messages'][0]['content'] += (
                ' Treat this as an independent spreadsheet. A value that could pass a datatype check is '
                'insufficient evidence of the same business role. Make exclusions explicit when supported. '
                'A description, total, control code, or output report must not be mapped from proximity.'
            )
            jobs.append(job)
    plan = plan_jobs(jobs,panel['sha256'])
    print('Representative jobs',len(jobs),'upper USD',plan['maximum_uncached_usd'],flush=True)
    if not args.execute:
        return
    at = perf_counter()
    output = RESULT/('representative-'+sha(plan)[:12])
    output.mkdir()
    store_new(output/'plan.json',plan|{'plan_sha256':sha(plan),'start_freeze_sha':frozen['sha']})
    store_new(output/'payloads.json',[{'wire':job[2],'sha':spec['request_sha256']}
                for job,spec in zip(jobs,plan['requests'],strict=True)])
    before = events()
    responses,failed = execute(jobs,plan,4)
    compared,predictions = collect(rows,jobs,plan,responses,local)
    actual = [meter for key,meter in events().items() if key in responses and key not in before]
    store_new(output/'predictions.json',{'ids':path['ids'],'policies':predictions})
    store_new(output/'result.json',{'requests':len(jobs),'responses':len(responses),'failed':failed,
                                    'evaluation':compared,'usage':actual,'elapsed':perf_counter()-at})
    print('Representative live',len(responses),Counter(failed.values()),costs(actual),flush=True)


if __name__=='__main__':
    main()

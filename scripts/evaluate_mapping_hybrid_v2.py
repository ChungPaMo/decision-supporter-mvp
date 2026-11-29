"""Targeted re-evaluation with explicit column IDs and abstention-safe backfill."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import json
from pathlib import Path

import joblib

from contracts.mapping_review import mapping_schema
from evaluate_mapping_low_cost_hybrid import (ART, BASE, GUIDE, METHODS, apply_backfill, call_frozen,
                                             frozen_batch, independent_rows, split)
from evaluate_mapping_solar_study import sha_file, solar_job
from mapping_hybrid_local import allowed, model_inputs, priority, probabilities, route_docs
from mapping_research_data import canonical, sha
from mapping_solar_study_budget import read_json, store_new


def job_for(doc,rows,indexes,targets,info,style):
    _, wire, prior, vocab = solar_job(doc,[(rows[i],None,[]) for i in indexes],'pro-D')
    review = {str(k) for k,i in enumerate(indexes) if i in targets}
    allowed = {str(k):prior[str(k)] for k,i in enumerate(indexes) if i in targets}
    content=json.loads(wire['messages'][1]['content'])
    for key,item in content['columns'].items():
        item['requires_review']=key in review
    content['output_column_ids']=list(allowed)
    wire['messages'][0]['content'] += (
        ' Review column IDs correspond to the keyed columns. Use the entire table as evidence. '
        'Only return IDs in output_column_ids. A clear native match has priority over abstention; '
        'leave genuinely absent, ambiguous, or conversion-dependent meanings for confirmation.')
    if style=='relationship':
        content['business_distinctions']=GUIDE[doc['scope']]
        content['contrastive_examples']=(
            ['Approval user code is unrelated even if formatted like a document key.',
             'Consumption per finished piece is a direct candidate; the entire shift total needs conversion.']
            if doc['scope']=='bom' else
            ['An assigned quantity for a confirmed work order is allocated; a planned reorder is unrelated.',
             'A location identifier is not the stock item even when IDs have the same format.'])
    wire['messages'][1]['content']=canonical(content).decode('utf-8')
    wire['response_format']['json_schema']['schema']=mapping_schema(allowed,vocab,keyed=True)
    wire['max_tokens']=min(1250,110*len(allowed)+32)
    return wire,allowed,vocab


def keep_on_hold(rows, groups, targets, info, proposed, *, baseline):
    # Only explicit field proposals may replace a local recommendation. Existing guard
    # still controls schema, occupied targets and format.
    eligible={}
    for doc,ids in targets.items():
        index=groups[doc]
        mask=set(ids)
        keys=proposed.get(doc,{})
        counts=Counter(f for f in keys.values() if f is not None)
        eligible[doc]=[i for pos,i in enumerate(index) if i in mask and (f:=keys.get(str(pos))) and
                       counts[f]==1 and f!=info[i][0] and allowed(rows[i],f) and
                       all(info[peer][0]!=f for peer in index if peer!=i)]
    resolved=apply_backfill(rows,groups,eligible,info,proposed,baseline=baseline)
    routed = sum(map(len,targets.values()))
    return resolved | {'api_columns':routed,'api_column_ratio':routed/len(rows),
                       'api_documents':len(targets),'api_document_ratio':len(targets)/len(groups)}


def experiment(run):
    panel,rows,_=independent_rows()
    cfg=read_json(ART/'h-offline.json')['candidate_for_live']
    method,cap=cfg.split(':')
    picks,ranked,_=model_inputs(rows)
    probability=probabilities(joblib.load(ART/'routing-gate.joblib'),rows,picks,ranked)
    info=list(priority(rows,picks,probability,METHODS[method]))
    groups=split(rows)
    source={d['family']:d for d in panel['data']}
    wanted=route_docs(rows,info,float(cap))
    selected=defaultdict(list)
    for doc in sorted(wanted):
        selected[source[doc]['source_family']].append(doc)
    targets={doc:wanted[doc] for docs in selected.values() for doc in docs[:2]}
    jobs=[(doc,style,*job_for(source[doc],rows,groups[doc],ids,info,style))
          for doc,ids in targets.items() for style in ('explicit','relationship')]
    initial=frozen_batch('H',jobs)
    content={key:value for key,value in initial.items() if key!='sha256'}
    content.update(label='H-v2',variant_code_sha256=sha_file(Path(__file__)))
    plan=content | {'sha256':sha(content)}
    if not run:
        store_new(ART/'live-plan-H-v2.json',plan)
        print(len(jobs),plan['maximum_uncached_usd'],plan['sha256'])
        return
    by_style=defaultdict(dict)
    issues=Counter()
    for doc,style,values,faults in call_frozen(plan,jobs):
        by_style[style][doc]=values
        issues.update(faults)
    metrics={style:keep_on_hold(rows,groups,targets,info,values,baseline=picks[BASE])
             for style,values in by_style.items()}
    chosen=max(metrics,key=lambda key:((metrics[key]['precision'] or 0)>=.98,
        metrics[key]['correct']-2*(metrics[key]['recommendations']-metrics[key]['correct'])))
    result={'policy':cfg,'selected_prompt':chosen,'methods':metrics,'issues':dict(issues)}
    store_new(ART/'h-v2.json',result)
    print({k:(v['correct'],v['recommendations']-v['correct'],v['hold'],v['correct_solar']) for k,v in metrics.items()},chosen)


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('plan','run'))
    experiment(parser.parse_args().action=='run')

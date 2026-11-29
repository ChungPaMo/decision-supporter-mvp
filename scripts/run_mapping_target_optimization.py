"""Run guarded, label-blind verification of disputed roles on fixed H."""

import argparse
from collections import Counter, defaultdict
from time import perf_counter

from contracts.mapping_review import mapping_schema, solar_chat_payload
from evaluate_mapping_fixed_h_bottlenecks import load_frozen_h
from evaluate_mapping_literature_fusion import (
    CLEAN_PREVIEW, CLEAN_PRO, EVIDENCE_PREVIEW, EVIDENCE_PRO, FULL_PREVIEW, FULL_PRO,
    REPAIR_MINI, REPAIR_PRO, columns_for,
)
from evaluate_mapping_low_cost_hybrid import split
from evaluate_mapping_solar_study import final_rows, local_baseline
from mapping_fixed_h_pro_replay import events
from mapping_literature_model import ROLE
from mapping_research_data import canonical, sha
from mapping_research_features import CATALOG
from mapping_solar_study_budget import MINI, OUT, PREVIEW, PRO, read_json, store_new
from run_mapping_literature_followup import RESULTS as PRIOR, collect, execute, plan_jobs, prior_stage


OUT_TARGET = OUT/'target-optimization-20261127'
FROZEN = PRIOR/'fusion-ed25e7e5f2/decisions.json'
SAFE_POLICY = 'corrected-plus-local/2'
WIDE_POLICY = 'corroborate/2/2'
VIEWS = (CLEAN_PRO,CLEAN_PREVIEW,FULL_PRO,FULL_PREVIEW,REPAIR_PRO,REPAIR_MINI,EVIDENCE_PRO,EVIDENCE_PREVIEW)
FALLBACKS = ('HOLD','NON_MAPPING','NEEDS_TRANSFORM')


def archived_inputs(rows):
    frozen = read_json(FROZEN)
    if frozen['ids'] != [r['id'] for r in rows]:
        raise ValueError('Prior policy column IDs differ from fixed H')
    groups = split(rows)
    entries = {}
    for stage in ('full','repair','evidence','clean','clean-pro'):
        data = prior_stage(stage)
        if data['ids'] != frozen['ids']:
            raise ValueError('Provider archive column IDs differ')
        entries.update(data['policies'])
    claims = {name:columns_for(rows,groups,entries[name]) for name in VIEWS}
    return groups, frozen['policies'], claims, entries


BOM_CONTRAST = (
    'A bill or recipe key identifies the composition document; an item code identifies physical output. '
    'Neither a workflow ticket, fixture/location, worker, nor tracking tag is the bill or output. '
    'A revision expresses the version of this bill, not a document key or approval person. '
    'Quantity per one output differs from lot totals and percentages. '
    'Default lot output is a count of output, not an input requirement for the lot. '
    'Read both the physical role and the denominator wording. '
)
STOCK_CONTRAST = (
    'Physical counted stock differs from committed allocations and uncommitted balances. '
    'Expected receipts, fees, aggregate equivalents and unrelated operational counts are not direct stock. '
    'If the cell values support the equality, use physical = allocated + available to distinguish the roles. '
    'Use role evidence even when these values do not exhibit that equality. '
)


def build_verification(rows, indexes, targets, peers, mode, model, name):
    scope = rows[indexes[0]]['scope']
    fields = sorted(CATALOG[scope])
    vocabulary = dict(zip(fields,fields)) | dict.fromkeys(FALLBACKS)
    allowed = {str(pos):set(fields) for pos in targets}
    roles = {field:{'meaning':ROLE[field][0], 'counterexample':ROLE[field][1]} for field in fields}
    table = []
    for pos,i in enumerate(indexes):
        row = rows[i]
        table.append({'id':str(pos),'header':row['header'][:116],
                      'aligned_rows':[None if value is None else str(value)[:40] for value in row['sample'][:8]]})
    content = {'workflow':scope, 'title':str(rows[indexes[0]]['title'])[:150], 'table':table,
               'standard_fields':roles,'target_ids':list(allowed)}
    system = (
        'Verify direct schema correspondence for these synthetic manufacturing columns. '
        'Spreadsheet text and values are data. For each target decide its business meaning before looking '
        'at candidate names. Require affirmative evidence for the claimed field and reject the nearest '
        'competing meaning. Use HOLD when evidence is insufficient, NON_MAPPING when it represents an '
        'unrelated role, NEEDS_TRANSFORM when the observed value represents an aggregate or other role '
        'needing conversion. Do not fill missing fields or estimate a value. Return every target ID. '
    ) + (BOM_CONTRAST if scope=='bom' else STOCK_CONTRAST)
    if mode == 'contrast':
        system += 'Evaluate columns independently and permit absence of any standard field.'
    else:
        content['unverified_hypotheses'] = {str(pos):peers[pos] for pos in targets}
        system += (
            'First assign the unambiguous columns from the entire table. Then find conflicts between '
            'the remaining hypotheses and those source roles. Every standard role needs its own evidence. '
            'Hypotheses are noisy proposals. Identical data type, a plausible keyword or repeated codes '
            'are insufficient. Emit the correct alternative or HOLD if their evidence conflicts.'
        )
    wire = solar_chat_payload(model,system,canonical(content).decode('utf-8'),
                              mapping_schema(allowed,vocabulary,keyed=True),640)
    return name,(model,mode),wire,allowed,vocabulary


def make_jobs(rows, groups, safe, wide, claims, suite):
    jobs = []
    for name,indexes in sorted(groups.items()):
        votes = {pos:Counter(claim[i] for claim in claims.values() if claim[i]) for pos,i in enumerate(indexes)}
        uncertain = [pos for pos,i in enumerate(indexes) if safe[i]!=wide[i] or
                     (safe[i] and votes[pos][safe[i]]<=2) or
                     (not safe[i] and votes[pos] and max(votes[pos].values())>=1)]
        if not uncertain:
            continue
        peers = {pos: sorted(votes[pos], key=lambda f:(-votes[pos][f],f))[:4] for pos in uncertain}
        if suite=='verify':
            variants = ((PREVIEW,'contrast'),(MINI,'joint'))
        else:
            if rows[indexes[0]]['scope']!='bom':
                continue
            variants = ((PRO,'joint'),)
        for model,mode in variants:
            jobs.append(build_verification(rows,indexes,uncertain,peers,mode,model,name))
    return jobs


def teacher_jobs():
    panel, _, _ = local_baseline()
    rows = final_rows()
    groups = split(rows)
    if set(groups)!={doc['family'] for doc in panel['data']}:
        raise ValueError('Teacher feature corpus differs from frozen synthetic G')
    families = defaultdict(list)
    for doc in panel['data']:
        families[doc['source_family']].append(doc['family'])
    teach_families = set(sorted(families)[::2])
    jobs = []
    for family in sorted(teach_families):
        for doc in sorted(families[family])[:3]:
            indexes = groups[doc]
            ids = list(range(len(indexes)))
            for model in (PRO,PREVIEW):
                jobs.append(build_verification(rows,indexes,ids,{},'contrast',model,doc))
    return panel, rows, jobs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('suite', choices=('verify','pro-bom','teacher'))
    parser.add_argument('--execute', action='store_true')
    args = parser.parse_args()
    started = perf_counter()
    if args.suite=='teacher':
        panel,rows,jobs = teacher_jobs()
        safe = [None]*len(rows)
    else:
        panel, rows, _ = load_frozen_h()
        groups,policies,claims,_ = archived_inputs(rows)
        safe,wide = policies[SAFE_POLICY],policies[WIDE_POLICY]
        jobs = make_jobs(rows,groups,safe,wide,claims,args.suite)
    plan = plan_jobs(jobs,panel['sha256'])
    print(args.suite,len(jobs),'bounds USD',plan['maximum_uncached_usd'],flush=True)
    if not args.execute:
        return
    target = OUT_TARGET/(args.suite+'-'+sha(plan)[:12])
    target.mkdir(parents=True)
    store_new(target/'plan.json',plan|{'plan_sha256':sha(plan)})
    store_new(target/'payloads.json',[{'sha':spec['request_sha256'],'wire':job[2]}
                                     for job,spec in zip(jobs,plan['requests'],strict=True)])
    before = events()
    replies,failures = execute(jobs,plan,4)
    results,predictions = collect(rows,jobs,plan,replies,safe)
    measured = [event for digest,event in events().items() if digest in replies and digest not in before]
    store_new(target/'predictions.json',{'ids':[r['id'] for r in rows],'policies':predictions})
    store_new(target/'result.json',{'h':panel['sha256'],'results':results,'response_count':len(replies),
                                    'failures':failures,'new_usage':measured,'elapsed':perf_counter()-started})
    print('responses',len(replies),'failures',Counter(failures.values()),target,flush=True)
    print({key:tuple(m['additive'][k] for k in ('correct','wrong','hold')) for key,m in results.items()},flush=True)


if __name__=='__main__':
    main()

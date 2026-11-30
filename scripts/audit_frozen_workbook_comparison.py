"""Check before/after matching equivalence and record each frozen confirmation item."""
import argparse
from collections import Counter
from pathlib import Path
import json

from build_workbook_db_gold import load_fixture
from score_workbook_db_gold import field_counts, matching_result


def behavior(row):
    """The isolated datasets have different UUIDs and corresponding empty-master digests."""
    if not row['mapping']:
        return row
    ignored = {'dataset_id','master_scope','master_digest'}
    return {**row, 'mapping': {k:v for k,v in row['mapping'].items() if k not in ignored}}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('gold','before','after','output'):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    gold,before,after=[load_fixture(f) for f in (args.gold,args.before,args.after)]
    expected_categories={d['file']:d['category'] for d in gold['documents']}
    assert before['documents']==after['documents']
    assert expected_categories=={row['file']:row['category'] for row in after['documents']}
    states, count_by_group, predictions=Counter(), Counter(), Counter()
    reviews=[]
    for key, truth, left, right in zip(gold['keys'],gold['candidates'],before['candidates'],after['candidates'],strict=True):
        assert matching_result(key,left) and matching_result(key,right)
        assert behavior(left)==behavior(right), (truth['id'],key[0])
        states[right['status']]+=1
        preview=right['preview'] or {}
        partial=preview.get('file',{}).get('meta',{}).get('reference_partial')
        if truth['target_table']=='workbook_reference_record' and truth['decision']!='NON_TARGET':
            field_counts(truth,preview,predictions)
            table, = preview['sheets']
            expected={r['row']:r for r in truth['rows']}
            for actual in table['records']:
                gold_row=expected[actual['location']['row']]
                assert actual['values']==gold_row['values'] and actual['periods']==gold_row['periods']
                predictions['preview_rows_exact']+=1
        if right['status']!='REVIEW' and not partial:
            continue
        group=truth['reason'] if truth['decision']=='REVIEW' else truth['target_table'] or 'outside'
        count_by_group[group]+=1
        reviews.append({'candidate_id':truth['id'],'source':key[0],'area':key[3],'target':truth['target_table'],
                        'expected_state':truth['decision'],'status':right['status'],'missing_facts':truth['unknown_facts'],
                        'validation_codes':sorted({issue['code'] for sheet in preview.get('sheets',[])
                                                   for issue in [*sheet['holds'],*sheet['issues']]}),
                        'excluded_source_rows':partial['excluded_rows'] if partial else []})
    assert len(reviews)==119 and sum(states.values())==590
    assert predictions['expanded_correct']==predictions['expanded_expected']==predictions['expanded_predicted']==2903
    report={'before':before['match_timing'],'after':after['match_timing'],'statuses':dict(states),'direct':after['direct'],
            'predictions':dict(predictions),'approval_review_counts':dict(count_by_group),'review_cases':reviews}
    with args.output.open('x',encoding='utf8') as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
    print({k:v for k,v in report.items() if k!='review_cases'})


if __name__=='__main__':
    main()

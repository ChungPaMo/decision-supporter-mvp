"""Compare conservative local consensus and anchor safeguards on frozen H."""
from collections import Counter
from time import perf_counter

import joblib

from evaluate_mapping_fixed_h import ART, H_SHA, evaluate_locals, metric, measure
from evaluate_mapping_solar_study import G_ROOT, final_rows, independent_rows, sha_file
from mapping_fixed_h_models import doc_groups
from mapping_hybrid_local import allowed
from mapping_research_features import CATALOG
from mapping_solar_study_budget import read_json, store_new


VOTERS = ('column-point','context-point','context-joint','bom-specialist','local-gate')


def consensus(rows, predictions, required, preserve=False):
    originals=predictions['catboost']
    proposals=[]
    for i,r in enumerate(rows):
        votes=Counter(predictions[m][i] for m in VOTERS if predictions[m][i] and allowed(r,predictions[m][i]))
        leaders=[field for field,n in votes.items() if n>=required]
        proposals.append(leaders[0] if len(leaders)==1 else None)
    choices=[None]*len(rows)
    for group in doc_groups(rows).values():
        anchors={originals[i] for i in group if preserve and originals[i]}
        candidates=Counter(proposals[i] for i in group if proposals[i] and proposals[i] not in anchors)
        for i in group:
            field=proposals[i]
            choices[i]=originals[i] if preserve and originals[i] else field if field and candidates[field]==1 else None
    return choices


def main():
    state=joblib.load(ART/'new-local-models.joblib')
    device=read_json(ART/'training.json')
    if sha_file(ART/'new-local-models.joblib')!=device['weights_sha256']:
        raise ValueError('Model changed')
    g=final_rows()
    dev,*_=evaluate_locals(g,state)
    controls=[(preserve,count) for preserve in (False,True) for count in (3,4,5)]
    config={}
    for preserve,count in controls:
        key=('anchor' if preserve else 'consensus')+f'-{count}'
        good,wrong=measure(g,consensus(g,dev,count,preserve))
        config[key]={'preserve':preserve,'votes':count,'g_correct':good,'g_errors':wrong}
    policy=max(config,key=lambda k:config[k]['g_correct']-2*config[k]['g_errors'])
    h,rows,_=independent_rows()
    if h['sha256']!=H_SHA:
        raise ValueError('H changed')
    tested,*_=evaluate_locals(rows,state)
    output={}
    for key,mode in config.items():
        start=perf_counter()
        assignments=consensus(rows,tested,mode['votes'],mode['preserve'])
        timing=perf_counter()-start
        output[key]=mode|metric(rows,assignments,tested['catboost'])|{'merge_seconds':timing}
    source=joblib.load(G_ROOT/'development-data.joblib')['Lee-regression']
    roster=[r for r in source if r['scope'] in CATALOG and r.get('header')]
    lee,*_=evaluate_locals(roster,state)
    lee_runs={}
    for k,m in config.items():
        picks=consensus(roster,lee,m['votes'],m['preserve'])
        lee_runs[k]=metric(roster,picks,lee['catboost'])
    store_new(ART/'conservative-local-comparison.json',{'chosen_on_g':policy,'h':output,'lee_regression':lee_runs,
                 'h_sha256':H_SHA,'models_sha256':device['weights_sha256']})
    for k,m in output.items():
        print(k,m['g_correct'],m['g_errors'],m['correct'],m['recommendations']-m['correct'],m['hold'],
              m['lost'],m['new_errors'],m['precision'],lee_runs[k]['correct'],flush=True)


if __name__=='__main__':
    main()

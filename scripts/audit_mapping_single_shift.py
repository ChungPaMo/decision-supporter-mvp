"""Measure layout, row relation and pipeline differences on the existing H/I files."""

from collections import Counter
from statistics import mean, median

import joblib
import numpy as np
import torch

from app.ingest.mapping import norm_header
from evaluate_mapping_literature import score
from evaluate_mapping_low_cost_hybrid import split
from mapping_classifier_corpus import DIRECT
from mapping_fixed_h_oof import development_rows
from mapping_literature_relational import as_number
from mapping_solar_study_budget import read_json, store_new
from run_mapping_single_document import RESULT, dataset
from train_mapping_routing_local import OUT_LOCAL, maps, matrix
from train_mapping_single_document import MODEL_DIR, baseline_chain
from train_mapping_target_optimization import teacher_examples


def layouts(rows):
    return [(rows[ids[0]]['scope'],set(norm_header(rows[i]['header']) for i in ids))
            for ids in split(rows).values()]


def table_geometry(rows, train_layouts):
    metrics = {}
    for scope in ('bom','inventory'):
        all_docs = [ids for ids in split(rows).values() if rows[ids[0]]['scope']==scope]
        summaries = []
        pattern_count = opportunities = 0
        for ids in all_docs:
            headers = set(norm_header(rows[i]['header']) for i in ids)
            similarities = [len(headers&candidate)/max(1,len(headers|candidate))
                            for domain,candidate in train_layouts if domain==scope]
            summaries.append(max(similarities,default=0.))
            labels = {rows[i]['gold']:rows[i]['sample'] for i in ids if rows[i]['state']==DIRECT}
            if scope=='inventory' and {'on_hand_qty','allocated_qty','available_qty'} <= labels.keys():
                columns = [labels[f] for f in ('on_hand_qty','allocated_qty','available_qty')]
                values = [[as_number(v) for v in row] for row in zip(*columns)]
                valid = [p for p in values if all(x is not None for x in p)]
                opportunities += bool(len(valid)>=3)
                pattern_count += len(valid)>=3 and np.mean([abs(a-b-c)<1.e-7 for a,b,c in valid])>=.80
            if scope=='bom' and {'product_id','component_id'} <= labels.keys():
                parent,child = labels['product_id'],labels['component_id']
                opportunities += 1
                pattern_count += len(set(parent))<len(set(child))
        metrics[scope] = {'documents':len(all_docs),'widths':dict(Counter(len(ids) for ids in all_docs)),
                          'median_best_train_jaccard':median(summaries),'mean_best_train_jaccard':mean(summaries),
                          'max_train_jaccard':max(summaries),'train_layouts_exact':sum(x==1. for x in summaries),
                          'observed_relation_cases':int(pattern_count),'relation_opportunities':int(opportunities)}
    return metrics


def main():
    torch.set_num_threads(3)
    dev = development_rows()
    more,_,_,_ = teacher_examples()
    domain = Counter(r['oof_group'] for r in dev)
    before = joblib.load(OUT_LOCAL/'out-of-family-retrieval.joblib')
    threshold = read_json(OUT_LOCAL/'g-choice.json')['threshold']
    output = {'train_shape_count':len(layouts(dev+more)),'largest_training_family_columns':max(domain.values()),
              'dev_columns':len(dev),'dev_families':len(domain)}
    for name in ('H','I'):
        _,rows = dataset(name)
        domains = table_geometry(rows,layouts(dev+more))
        ids,x = matrix(rows,before['reference'])
        p = maps(before['model'],ids,x,len(rows))
        chain = baseline_chain(rows,p,floor=threshold)
        recorded = read_json(MODEL_DIR/(name+'-outputs.json'))
        if recorded['predictions']['portable-chain']!=chain['free-chain']:
            raise ValueError('Same portable pipeline did not reproduce')
        stages = {n:score(rows,v,recorded['predictions']['prior-cold']) for n,v in chain.items()}
        output[name] = domains|{'portable_pipeline':stages}
    store_new(RESULT/'shift-audit.json',output)
    print('Data shift:',{k:{s:{p:v for p,v in a.items() if p!='portable_pipeline'} for s,a in d.items()
                            if s in ('bom','inventory')} for k,d in output.items() if k in ('H','I')},flush=True)


if __name__=='__main__':
    main()

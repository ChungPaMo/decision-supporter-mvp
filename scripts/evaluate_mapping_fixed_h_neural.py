"""Recover column-level predictions from the original H neural baselines."""
from argparse import ArgumentParser
import joblib

from evaluate_mapping_hybrid_neural import bge, classifier
from evaluate_mapping_solar_study import G_ROOT, independent_rows
from mapping_hybrid_local import model_inputs
from mapping_solar_study_budget import OUT, store_new


ART = OUT/'fixed-h-optimization'


def main():
    parser = ArgumentParser()
    parser.add_argument('name',choices=('bge','e5','cross'))
    name = parser.parse_args().name
    ART.mkdir(exist_ok=True)
    panel, rows, _ = independent_rows()
    dev = joblib.load(G_ROOT/'development-data.joblib')
    calibration = [r for r in dev['A']+dev['C'] if r['candidates'] and 'header' in r]
    result = bge(rows,calibration) if name=='bge' else classifier(name,rows,calibration)
    picks,ranked,elapsed = model_inputs(rows, {name:result},calibration)
    store_new(ART/(name+'-predictions.json'),{'panel':panel['sha256'],'elapsed_seconds':elapsed[name],
              'column_ids':[r['id'] for r in rows], 'predictions':picks[name],
              'candidates':[sorted(zip([c['field'] for c in r['candidates']],ranked[r['id']].get(name,[])),
                                       key=lambda pair:pair[1],reverse=True) for r in rows]})
    print(name,len(picks[name]),elapsed[name],flush=True)


if __name__=='__main__':
    main()

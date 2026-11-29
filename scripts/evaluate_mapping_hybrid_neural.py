"""Replay the saved local neural weights on unchanged H columns."""
from argparse import ArgumentParser
from pathlib import Path
from time import perf_counter

import joblib
import numpy as np

from evaluate_mapping_low_cost_hybrid import ART, G_ROOT, independent_rows
from mapping_hybrid_local import model_inputs, summary
from mapping_solar_study_budget import store_new


def classifier(name, rows, calibration):
    import torch
    from mapping_generalization_model_neural import evaluate_scores, restored

    torch.set_num_threads(2)
    checkpoint = {'e5':'e5-context','cross':'cross-context'}[name]
    model, tokenizer, is_e5 = restored(checkpoint,'full')
    values, seconds = evaluate_scores(checkpoint,model,tokenizer,rows,is_e5)
    training, _ = evaluate_scores(checkpoint,model,tokenizer,calibration,is_e5)
    return {r:score[checkpoint] for r,score in values.items() if score}, seconds, {
        r:score[checkpoint] for r,score in training.items() if score}


def bge(rows, calibration):
    from evaluate_mapping_embeddings import OnnxEncoder, file_sha
    from mapping_training_common import target_text

    source = Path('.artifacts/mapping-research/models/bge-q4')
    identity=({k:file_sha(source/k) for k in ('model.onnx','tokenizer.json')},
              (source/'revision.txt').read_text().strip())
    encoder=OnnxEncoder(source,'bge',2,artifact_identity=identity)
    combined=rows+calibration
    fields = sorted({(r['scope'],f['field']) for r in combined for f in r['candidates']})
    targets = dict(zip(fields,encoder.embed([target_text(s,f) for s,f in fields],False),strict=True))
    def predict(data):
        start=perf_counter()
        result={}
        # Headers and surrounding header evidence, kept short for the local quantized encoder.
        items=[r for r in data if r['candidates']]
        for offset in range(0,len(items),12):
            batch=items[offset:offset+12]
            queries=[f"{r['scope']} {r['header']} | "+' | '.join(p['header'] for p in r['neighbors'][:2]) for r in batch]
            for row, vector in zip(batch,encoder.embed(queries,True),strict=True):
                result[row['id']]=[float(np.dot(vector,targets[row['scope'],c['field']])) for c in row['candidates']]
        return result,perf_counter()-start
    values, seconds=predict(rows)
    training,_=predict(calibration)
    return values,seconds,training


def main():
    cli=ArgumentParser()
    cli.add_argument('name',choices=('cross','e5','bge'))
    name=cli.parse_args().name
    panel,rows,_=independent_rows()
    data=joblib.load(G_ROOT/'development-data.joblib')
    calibration=[r for r in data['A']+data['C'] if r['candidates'] and 'header' in r]
    experiment=bge(rows,calibration) if name=='bge' else classifier(name,rows,calibration)
    picks,_,elapsed=model_inputs(rows,{name:experiment},calibration)
    result=summary(rows,picks[name],picks['catboost'])
    store_new(ART/(name+'-h.json'),{'h':panel['sha256'],'candidate_gate_calibration':len(calibration),
                                  'results':result,'seconds':elapsed[name]})
    print(name,result['correct'],result['recommendations']-result['correct'],result['hold'],elapsed[name])


if __name__=='__main__':
    main()

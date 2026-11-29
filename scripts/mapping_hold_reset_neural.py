"""Replay and fine-tune small Cross-Encoders in the fixed mapping-only experiment."""
import argparse
from collections import defaultdict
from copy import deepcopy
import random

import numpy as np
from safetensors.torch import load_file
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

from evaluate_mapping_hold_reset import BASE, OUT, baseline, independent_columns, original_columns
from evaluate_mapping_research import write
from mapping_bom_neural import target as bom_target
from mapping_classifier_corpus import UNKNOWN
from mapping_training_common import NONE, RunClock, center_by_column, hash_file, input_text, load_groups, target_text
from mapping_training_data import OUT as PAST
from mapping_training_neural import capture, cross_loss, model_source, save_delta, thaw


def describe(row,field):
    return bom_target(field) if row['entity']=='bom' else target_text(row['entity'],field)


def training_set(original,extra):
    folds=defaultdict(list)
    rng=random.Random(40199)
    for c in original+extra:
        if c.record is None or c.state==UNKNOWN:
            continue
        a=baseline(c,BASE)
        kind=('held' if not a.primary else 'shown') if c.field else 'negative'
        fields=list(dict.fromkeys([c.field or NONE,*a.review[:4],NONE]))
        if len(fields)<2 or (c.field is not None and c.field not in a.review):
            continue
        folds[c.scope,c.field or NONE,kind].append((c.record,fields))
    result=[]
    for key,rows in folds.items():
        rng.shuffle(rows)
        result.extend(rows[:30 if key[-1]=='negative' else 18])
    rng.shuffle(result)
    return result


def teacher_rows():
    source=load_groups('teacher')[0]
    result=[]
    for row in source:
        if row['teacher'] and row['gold'] and row['entity'] in ('bom','inventory'):
            result.append((row,list(dict.fromkeys([row['gold'],NONE,*row['fields'][:3]]))))
    return random.Random(301).sample(result,min(32,len(result)))


def scores(net,tok,examples):
    pairs=[(row,f) for row,fields in examples for f in fields]
    tokens=tok([input_text(r) for r,f in pairs],[describe(r,f) for r,f in pairs],
               padding=True,truncation=True,max_length=94,return_tensors='pt')
    return net(**tokens).logits.reshape(-1)


def evaluate(model,tok,columns):
    usable=[]
    for c in columns:
        candidates=baseline(c,BASE).review[:5]
        if c.record and candidates:
            usable.append((c.identifier,c.record,[*candidates,NONE]))
    model.eval()
    result={}
    timer=RunClock()
    with torch.inference_mode():
        for i in range(0,len(usable),12):
            batch=usable[i:i+12]
            logits=scores(model,tok,[(r,f) for _,r,f in batch]).numpy()
            grouped=center_by_column(logits,[len(f) for _,_,f in batch])
            for (key,_,fields),a in zip(batch,grouped,strict=True):
                # A signed contrast against NO_DIRECT is deterministic here.
                # The sigmoid is used as a score and has no calibration claim.
                gap=np.clip(a[:-1]-a[-1],-70,70)
                probs=1/(1+np.exp(-gap))
                order=np.argsort(-probs,kind='stable')
                result[key]=[(fields[j],float(probs[j])) for j in order]
    return result,{'called_columns':len(usable),'pairs':sum(len(f) for _,_,f in usable),**timer.finish()}


def base_model(path):
    return AutoModelForSequenceClassification.from_pretrained(path,local_files_only=True)


def archives():
    return {'cross-archived-focal':PAST/'cross-encoder/focal.safetensors',
            'cross-archived-corpus':OUT.parent/'classifier-corpus/neural/cross-specialist.safetensors'}


def run(stage):
    torch.set_num_threads(3)
    torch.manual_seed(401)
    path,source=model_source('tinybert')
    tokenizer=AutoTokenizer.from_pretrained(path,local_files_only=True)
    base=base_model(path)
    study={}
    telemetry={}
    if stage=='original':
        columns,extra=original_columns()
        current=training_set(columns,extra)
        teachers=teacher_rows()
        for label,case,mode in (('cross-pairwise-rescue',current,'pairwise'),
                                 ('cross-cached-teacher-rescue',current+teachers,'listwise')):
            model=deepcopy(base)
            thaw(model)
            before=capture(model)
            opt=torch.optim.AdamW((p for p in model.parameters() if p.requires_grad),lr=1.2e-4,weight_decay=.02)
            timer=RunClock()
            model.train()
            losses=[]
            for i in range(0,len(case),10):
                batch=case[i:i+10]
                logits=scores(model,tokenizer,batch)
                loss=cross_loss(logits,[len(ids) for _,ids in batch],mode)
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad],1.)
                opt.step()
                losses.append(float(loss.detach()))
            record=save_delta(before,model,OUT/(label+'.safetensors'))
            elapsed=timer.finish()
            study[label],evidence=evaluate(model,tokenizer,columns)
            telemetry[label]={'train_columns':len(case),'teacher_columns':len(case)-len(current),
                              'train_pairs':sum(len(f) for _,f in case),'losses':losses,
                              'training':elapsed,'inference':evidence,**record}
    else:
        if not (OUT/'fixed-policy.json').exists():
            raise ValueError('Select the policy before evaluating the independent corpus')
        columns=independent_columns()
        for label in ('cross-pairwise-rescue','cross-cached-teacher-rescue'):
            model=deepcopy(base)
            snap=OUT/(label+'.safetensors')
            model.load_state_dict(load_file(str(snap)),strict=False)
            study[label],telemetry[label]=evaluate(model,tokenizer,columns)
            telemetry[label]['checkpoint_sha256']=hash_file(snap)
    for label,ckp in archives().items():
        model=deepcopy(base)
        model.load_state_dict(load_file(str(ckp)),strict=False)
        study[label],telemetry[label]=evaluate(model,tokenizer,columns)
        telemetry[label]['checkpoint_sha256']=hash_file(ckp)
    write(OUT/f'neural-{stage}.json',{'scores':study,'telemetry':telemetry,'source':source})
    print(stage,{k:v.get('train_columns',v.get('called_columns')) for k,v in telemetry.items()},flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage',choices=('original','independent'))
    run(cli.parse_args().stage)

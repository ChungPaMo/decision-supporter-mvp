"""CPU-only BOM Cross-Encoder and E5 adaptation on frozen research splits."""
from collections import defaultdict
from copy import deepcopy
import random

import numpy as np
import torch
import torch.nn.functional as F
from transformers import AutoModel, AutoModelForSequenceClassification, AutoTokenizer

from evaluate_mapping_bom import EVAL, get_data, policy_key, score_kind
from evaluate_mapping_research import write
from mapping_bom_data import OUT
from mapping_generalization_data import UNKNOWN, freeze
from mapping_training_common import NONE, RunClock, center_by_column, input_text, target_text
from mapping_training_neural import capture, cross_loss, embeds, hard_indices, model_source, save_delta, thaw

DEFINITIONS = {
    'bom_id':'recipe / assembly document identifier, shared across the detail lines of that recipe',
    'product_id':'finished parent article identifier / made assembly item key, shared by its children; no descriptive caption',
    'component_id':'consumed child material or subassembly item key; never the finished parent, recipe id or item name',
    'base_qty':'reference number of finished output units used by the BOM dosage, never component quantity',
    'qty_per':'component amount required for the indicated BOM reference output quantity, excluding order total and normalized per-one rate when reference output differs from one',
    'scrap_rate':'decimal additive component wastage factor; yield fraction or loss percentage requires different interpretation',
    'line_no':'identifier of recipe detail ordering, not a usage quantity or hierarchy depth',
    'unit':'component stock draw measurement unit; avoid finished product output dimension',
    'bom_version':'approved recipe revision tag; not the order date or application date',
    'valid_from':'inclusive first date this precise recipe revision is effective',
    'valid_to':'last date this recipe revision is applicable',
}


def target(field):
    if field not in DEFINITIONS:
        return target_text('bom',field)
    return field+' | '+DEFINITIONS[field]


def select_training(limit,curated):
    old=[r for split in ('train','errors') for r in get_data(split)[0]
         if r['entity']=='bom' and r['kind']!=UNKNOWN]
    new=[r for split in ('augmentation','extension') for r in get_data(split)[0]]
    rng=random.Random(4419)
    buckets=defaultdict(list)
    for r in old:
        buckets[r['gold'] or NONE].append(r)
    for bucket in buckets.values():
        rng.shuffle(bucket)
    chosen=[]
    while len(chosen)<limit:
        chosen.extend(bucket.pop() for bucket in buckets.values() if bucket)
    chosen=chosen[:limit]
    if curated:
        rng.shuffle(new)
        chosen+=new[:curated]
    rng.shuffle(chosen)
    return chosen


def pairs(rows,tokenizer,model,indices=None):
    chosen=[list(range(len(r['fields']))) for r in rows] if indices is None else indices
    text=[input_text(r) for r,ids in zip(rows,chosen,strict=True) for _ in ids]
    fields=[target(r['fields'][j]) for r,ids in zip(rows,chosen,strict=True) for j in ids]
    tokens=tokenizer(text,fields,padding=True,truncation=True,max_length=104,return_tensors='pt')
    logits=model(**tokens).logits.reshape(-1)
    return logits,[len(ids) for ids in chosen]


def cross_scores(rows,tokenizer,model):
    model.eval()
    with torch.inference_mode():
        outputs=[]
        for i in range(0,len(rows),4):
            scores,sizes=pairs(rows[i:i+4],tokenizer,model)
            outputs.extend(center_by_column(scores.numpy(),sizes))
        return outputs


def train_cross(splits):
    work=OUT/'cross'
    work.mkdir(exist_ok=True)
    path,source=model_source('tinybert')
    tokenizer=AutoTokenizer.from_pretrained(path,local_files_only=True)
    base=AutoModelForSequenceClassification.from_pretrained(path,local_files_only=True)
    training=select_training(104,40)
    candidates={}
    trained={}
    for objective,lr in (('pairwise',1.1e-4),('listwise',1.4e-4)):
        net=deepcopy(base)
        thaw(net)
        initial=capture(net)
        timer=RunClock()
        optimizer=torch.optim.AdamW((p for p in net.parameters() if p.requires_grad),lr=lr,weight_decay=.02)
        net.train()
        losses=[]
        trained_pairs=0
        for i in range(0,len(training),8):
            batch=training[i:i+8]
            sequence=[hard_indices(r,4) for r in batch]
            logits,sizes=pairs(batch,tokenizer,net,sequence)
            loss=cross_loss(logits,sizes,objective)
            optimizer.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_([p for p in net.parameters() if p.requires_grad],1.)
            optimizer.step()
            trained_pairs+=sum(sizes)
            losses.append(float(loss.detach()))
        checkpoint=save_delta(initial,net,work/(objective+'.safetensors'))
        end=timer.finish()
        m=score_kind(splits['independent'],cross_scores(splits['independent'],tokenizer,net))
        candidates[objective]={'development':m,'columns':len(training),'pairs':trained_pairs,'lr':lr,
                               'loss':losses,'start_loss':losses[0],'last_loss':losses[-1],
                               **checkpoint,**end}
        trained[objective]=net
        print('cross',objective,m,flush=True)
    choice=max(candidates,key=lambda k:policy_key(candidates[k]['development']))
    selection_record(source,choice,candidates,work)
    result={'source':source,'winner':choice,'trials':candidates,'splits':{}}
    for name,rows in splits.items():
        a=cross_scores(rows,tokenizer,base)
        b=cross_scores(rows,tokenizer,trained[choice])
        result['splits'][name]={'before':score_kind(rows,a),'after':score_kind(rows,b)}
        np.savez_compressed(work/(name+'.npz'),before=np.concatenate(a),after=np.concatenate(b),
                            sizes=[len(r['fields']) for r in rows])
    write(work/'results.json',result)


def selection_record(source,choice,candidates,work):
    freeze({'loss':choice,'source':source,'trial_sha256':{k:v['checkpoint_sha256'] for k,v in candidates.items()}},
           work/'selection-policy.json')


def encode_rows(rows,net,tokenizer):
    net.eval()
    with torch.inference_mode():
        fields=list(dict.fromkeys(f for r in rows for f in r['fields']))
        targets=embeds(net,tokenizer,['passage: '+target(f) for f in fields],device='cpu')
        bank={f:t for f,t in zip(fields,targets,strict=True)}
        result=[]
        for i in range(0,len(rows),12):
            batch=rows[i:i+12]
            features=embeds(net,tokenizer,['query: '+input_text(r) for r in batch],device='cpu')
            result.extend((q @ torch.stack([bank[f] for f in r['fields']]).T).numpy()
                          for q,r in zip(features,batch,strict=True))
        return result


def train_e5(splits):
    work=OUT/'e5'
    work.mkdir(exist_ok=True)
    path,source=model_source('e5')
    tokenizer=AutoTokenizer.from_pretrained(path,local_files_only=True)
    net=AutoModel.from_pretrained(path,local_files_only=True)
    before={k:encode_rows(rows,net,tokenizer) for k,rows in splits.items()}
    thaw(net)
    initial=capture(net)
    optimizer=torch.optim.AdamW((p for p in net.parameters() if p.requires_grad),lr=4e-5,weight_decay=.01)
    training=select_training(80,36)
    timer=RunClock()
    losses=[]
    positives=[r for r in training if len(r['fields'])>1]
    net.train()
    for i in range(0,len(positives),6):
        batch=positives[i:i+6]
        fields=list(dict.fromkeys(r['fields'][j] for r in batch for j in hard_indices(r,3)))
        q=embeds(net,tokenizer,['query: '+input_text(r) for r in batch],device='cpu')
        t=embeds(net,tokenizer,['passage: '+target(f) for f in fields],device='cpu')
        labels=torch.tensor([fields.index(r['gold'] or NONE) for r in batch])
        loss=F.cross_entropy((q@t.T)/.06,labels)
        optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_([p for p in net.parameters() if p.requires_grad],1.)
        optimizer.step()
        losses.append(float(loss.detach()))
    state=save_delta(initial,net,work/'last-layer.safetensors')
    result={'source':source,'columns':len(positives),'steps':len(losses),'lr':4e-5,
            'temperature':.06,'losses':losses,**state,**timer.finish(),'splits':{}}
    for name,rows in splits.items():
        after=encode_rows(rows,net,tokenizer)
        result['splits'][name]={'before':score_kind(rows,before[name]),'after':score_kind(rows,after)}
        np.savez_compressed(work/(name+'.npz'),before=np.concatenate(before[name]),after=np.concatenate(after),
                            sizes=[len(r['fields']) for r in rows])
    write(work/'results.json',result)
    print('e5',result['splits']['holdout'],flush=True)


if __name__=='__main__':
    torch.set_num_threads(2)
    torch.manual_seed(5510)
    partitions={k:[r for r in get_data(k)[0] if r['entity']=='bom'] for k in EVAL}
    train_cross(partitions)
    train_e5(partitions)

"""CPU-only contextual Cross-Encoder and contrastive E5 adaptation experiments."""
from collections import Counter, defaultdict
import argparse
from random import Random
from time import perf_counter

import numpy as np
import torch
from safetensors.torch import load_file
from torch.nn import functional as F
from transformers import AutoModel, AutoModelForSequenceClassification, AutoTokenizer

from evaluate_mapping_research import write
from mapping_classifier_corpus import DIRECT, UNKNOWN
from mapping_generalization_model_data import training_rows
from mapping_generalization_model_panel import OUT
from mapping_generalization_model_rank import fit_gates, make_predictions, summarize, families
from mapping_training_common import NONE, RunClock, target_text
from mapping_training_neural import adapter, capture, cross_loss, model_source, save_delta, thaw


MODES={'cross-header':'header','cross-values':'values','cross-neighbors':'neighbors',
       'cross-scope':'scope','cross-context':'context','e5-context':'context'}


def words(row,mode):
    raw=row['header']
    shown=' | '.join(map(str,row.get('sample',[])[:4]))
    adjacent=' | '.join(c['header'] for c in row.get('neighbors',[])[:5])
    if mode=='header':
        return raw
    if mode=='values':
        return f'{raw}. Values: {shown}'
    if mode=='neighbors':
        return f'{raw}. Fields: {adjacent}'
    if mode=='scope':
        return f'{row["scope"]} table. Header: {raw}. Values: {shown}'
    info=row['structure']['cols']
    col=int(row['id'].rsplit(':',1)[1])
    profile=info.get(col,info.get(str(col),{}))
    relation = 'hierarchical' if row['structure']['depth'] else 'flat'
    return f'{row["scope"]} {relation}. {raw}. Values: {shown}. Repetition: {profile.get("repeat",0):.2f}. Neighbors: {adjacent}'


def shortlist(row):
    truth=row['gold'] if row['state']==DIRECT else NONE
    fields={c['field'] for c in row['candidates']}
    if truth!=NONE and truth not in fields:
        return []
    others=[f for f in row['base'].review if f in fields and f!=truth]
    if row['base'].primary in fields and row['base'].primary!=truth:
        others.insert(0,row['base'].primary)
    others.extend(sorted(fields-{truth}))
    if truth!=NONE:
        others.insert(1,NONE)
    return [truth,*list(dict.fromkeys(others))[:3]]


def sampled(rows,limit):
    groups=defaultdict(list)
    for r in rows:
        if r['state']!=UNKNOWN and len(shortlist(r))>=2:
            groups[r['scope'],r['gold'] or NONE].append(r)
    rng=Random(261126)
    ranks=[]
    for k,v in groups.items():
        rng.shuffle(v)
        # Take difficult labels and a small stable set of successful recommendations.
        v.sort(key=lambda r:r['base'].primary==r['gold'])
        ranks.extend(v[:max(3,limit//len(groups))])
    rng.shuffle(ranks)
    return ranks[:limit]


def tokens(tokenizer,a,b=None,limit=80):
    return tokenizer(a,text_pair=b,truncation=True,padding=True,max_length=limit,return_tensors='pt')


def embeddings(model,tokenizer,text):
    data=tokens(tokenizer,text,limit=72)
    pooled=model(**data).last_hidden_state
    mask=data['attention_mask'].unsqueeze(-1)
    return F.normalize((pooled*mask).sum(dim=1)/mask.sum(dim=1).clamp_min(1),dim=1)


def pair_batch(model,tokenizer,rows,lists,mode,is_e5):
    queries=[words(r,mode) for r in rows]
    definitions=[target_text(r['scope'],f) for r,fields in zip(rows,lists,strict=True) for f in fields]
    repeated=[q for q,fields in zip(queries,lists,strict=True) for _ in fields]
    if is_e5:
        vec=embeddings(model,tokenizer,['query: '+q for q in queries])
        refs=embeddings(model,tokenizer,['passage: '+f for f in definitions])
        ids=torch.repeat_interleave(torch.arange(len(rows)),torch.tensor([len(l) for l in lists]))
        return (vec[ids]*refs).sum(dim=1)/.075
    return model(**tokens(tokenizer,repeated,definitions)).logits.reshape(-1)


def load(name):
    e5=name.startswith('e5')
    directory,source=model_source('e5' if e5 else 'tinybert')
    tokenizer=AutoTokenizer.from_pretrained(directory,local_files_only=True)
    cls=AutoModel if e5 else AutoModelForSequenceClassification
    model=cls.from_pretrained(directory,local_files_only=True)
    return model,tokenizer,source,e5


def evaluate_scores(name,model,tokenizer,rows,is_e5):
    scores={r['id']:{} for r in rows}
    work=[r for r in rows if r['candidates']]
    mode=MODES[name]
    model.eval()
    timer=perf_counter()
    with torch.inference_mode():
        if is_e5:
            bank=sorted({(r['scope'],c['field']) for r in work for c in r['candidates']})
            definitions=['passage: '+target_text(scope,f) for scope,f in bank]
            packed=torch.cat([embeddings(model,tokenizer,definitions[i:i+16]) for i in range(0,len(bank),16)])
            ref=dict(zip(bank,packed,strict=True))
            for i in range(0,len(work),12):
                block=work[i:i+12]
                matrix=embeddings(model,tokenizer,['query: '+words(r,mode) for r in block])
                for r,q in zip(block,matrix,strict=True):
                    scores[r['id']][name]=[float(q@ref[r['scope'],c['field']]/.075) for c in r['candidates']]
        else:
            for i in range(0,len(work),4):
                block=work[i:i+4]
                fields=[[c['field'] for c in r['candidates']] for r in block]
                logits=pair_batch(model,tokenizer,block,fields,mode,False)
                for r,vec in zip(block,torch.split(logits,[len(f) for f in fields]),strict=True):
                    scores[r['id']][name]=vec.tolist()
    return scores,perf_counter()-timer


def fit(name,rows,suffix):
    torch.manual_seed(261126)
    model,tokenizer,source,is_e5=load(name)
    if is_e5:
        adapter(model)
    else:
        thaw(model)
    previous=capture(model)
    selected=sampled(rows,92 if is_e5 else 120)
    optimizer=torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],lr=.002 if is_e5 else .00013,weight_decay=.02)
    clock=RunClock(); losses=[]
    model.train()
    for offset in range(0,len(selected),4):
        block=selected[offset:offset+4]
        fields=[shortlist(row) for row in block]
        logits=pair_batch(model,tokenizer,block,fields,MODES[name],is_e5)
        loss=cross_loss(logits,[len(x) for x in fields],'listwise')
        optimizer.zero_grad(); loss.backward(); optimizer.step()
        losses.append(float(loss.detach()))
    path=OUT/f'{name}-{suffix}.safetensors'
    evidence=save_delta(previous,model,path)|clock.finish()
    return model,tokenizer,is_e5,evidence|{'samples':len(selected),'batches':len(losses),'loss_first':losses[0],
           'loss_last':losses[-1],'base_model':source,'max_tokens':72 if is_e5 else 80,'learning_rate':.002 if is_e5 else .00013}


def restored(name,suffix):
    model,tokenizer,_,is_e5=load(name)
    if is_e5:
        adapter(model)
    delta=load_file(str(OUT/f'{name}-{suffix}.safetensors'))
    _,unexpected=model.load_state_dict(delta,strict=False)
    if unexpected:
        raise ValueError('Unexpected neural delta keys')
    return model,tokenizer,is_e5


def assess(name,model,tokenizer,is_e5,calibration,held):
    scores,time=evaluate_scores(name,model,tokenizer,calibration+held,is_e5)
    gates,counts=fit_gates(calibration,scores,[name])
    predicted=make_predictions(held,scores,name,gates[name],.88,'fallback')
    return {'result':summarize(held,predicted),'families':families(held,predicted),'scoring_seconds':time,'calibration':counts}


def trial():
    torch.set_num_threads(2)
    data=training_rows()
    core=sum((data[k] for k in ('Lee-training','Lee-extra-seed','B','D','E')),[])
    cal=data['A']+data['C']
    docs=data['F']
    separate=set(sorted({r['group'] for r in docs})[::3])
    work=core+[r for r in docs if r['group'] not in separate]
    hold=[r for r in docs if r['group'] in separate]
    results={}
    for name in MODES:
        initial,tok,source,flag=load(name)
        before=assess(name,initial,tok,flag,cal,hold)
        del initial
        new,tok,flag,details=fit(name,work,'fold')
        after=assess(name,new,tok,flag,cal,hold)
        del new
        results[name]={'source':source,'before':before,'after':after,'training':details}
        write(OUT/'neural-comparison.json',{'held_families':sorted(separate),'models':results})
        print(name,'before',before['result']['correct'],'after',after['result']['correct'],flush=True)
    for name in ('e5-context','cross-context'):
        model,_,_,details=fit(name,core+docs,'full')
        del model
        results[name]['final_training']=details
    write(OUT/'neural-comparison.json',{'held_families':sorted(separate),'models':results})


def rank_ablation():
    from evaluate_mapping_generalization_model import rank_quality
    from evaluate_mapping_hold_reset import read_json

    torch.set_num_threads(2)
    previous=read_json(OUT/'neural-comparison.json')
    rows=[r for r in training_rows()['F'] if r['group'] in previous['held_families']]
    output={}
    for name in MODES:
        model,tokenizer,_,flag=load(name)
        before,start=evaluate_scores(name,model,tokenizer,rows,flag)
        del model
        model,tokenizer,flag=restored(name,'fold')
        after,end=evaluate_scores(name,model,tokenizer,rows,flag)
        del model
        output[name]={'pretrained':{'rank':rank_quality(rows,before,name),'inference_seconds':start},
                      'tuned':{'rank':rank_quality(rows,after,name),'inference_seconds':end}}
    write(OUT/'neural-rank-ablation.json',output)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--rank-ablation',action='store_true')
    rank_ablation() if cli.parse_args().rank_ablation else trial()

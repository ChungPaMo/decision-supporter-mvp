"""CPU neural experiments with actual parameter updates and local safetensor artifacts."""
import argparse
from collections import defaultdict
from copy import deepcopy
import json
import random

import numpy as np
import psutil
from safetensors.torch import save_file
import torch
from torch import nn
import torch.nn.functional as F
from transformers import AutoModel, AutoModelForCausalLM, AutoModelForSequenceClassification, AutoTokenizer

from evaluate_mapping_research import write
from mapping_training_common import NONE, RunClock, center_by_column, details, dev_key, hash_file, input_text, load_groups, target_text
from mapping_training_data import OUT, WEIGHTS


class LowRank(nn.Module):
    def __init__(self, base, rank=8):
        super().__init__()
        self.base=base
        self.down=nn.Linear(base.in_features,rank,bias=False,device=base.weight.device)
        self.up=nn.Linear(rank,base.out_features,bias=False,device=base.weight.device)
        nn.init.zeros_(self.up.weight)
        self.scale=4/rank

    def forward(self, x):
        delta=self.up(self.down(x.float()))*self.scale
        return self.base(x)+delta.to(dtype=x.dtype)


def model_source(name):
    path=WEIGHTS/name
    meta=json.loads((path/'hub-metadata.json').read_text(encoding='utf-8-sig'))
    weight=path/'model.safetensors'
    expected=next(x for x in meta['siblings'] if x['rfilename']==weight.name)
    checksum=hash_file(weight)
    if checksum!=expected['lfs']['sha256'] or weight.stat().st_size!=expected['size']:
        raise ValueError('Checkpoint checksum differs from the public revision')
    return path,{'revision':meta['sha'],'repo':meta['id'],'sha256':checksum,'bytes':expected['size'],
                 'license':meta['cardData']['license']}


def thaw(model):
    model.requires_grad_(False)
    base=model.base_model
    base_ids={id(p) for p in base.parameters()}
    block=base.encoder.layer[-1]
    block.requires_grad_(True)
    for p in model.parameters():
        if id(p) not in base_ids:
            p.requires_grad_(True)


def adapter(model, *, causal=False):
    model.requires_grad_(False)
    if causal:
        for block in model.model.layers[-2:]:
            for name in ('q_proj','v_proj'):
                setattr(block.self_attn,name,LowRank(getattr(block.self_attn,name),rank=4))
    else:
        block=model.encoder.layer[-1].attention.self
        for name in ('query','value'):
            setattr(block,name,LowRank(getattr(block,name)))


def capture(model):
    return {n:p.detach().cpu().clone() for n,p in model.named_parameters() if p.requires_grad}


def save_delta(previous, model, path):
    current=capture(model)
    changed={key:value.contiguous() for key,value in current.items() if not torch.equal(value,previous[key])}
    if not changed:
        raise ValueError('No neural parameter was updated')
    save_file(changed,str(path))
    return {'parameter_names':list(changed),'changed_parameters':sum(v.numel() for v in changed.values()),
            'trained_parameters':sum(v.numel() for v in current.values()),
            'size_bytes':path.stat().st_size,'checkpoint_sha256':hash_file(path)}


def score_inputs(rows, tokenizer, model, *, encoder=False, device='cpu'):
    model.eval()
    results=[]
    with torch.no_grad():
        if encoder:
            bank={}
            for r in rows:
                for f in r['fields']:
                    bank.setdefault((r['entity'],f),target_text(r['entity'],f))
            keys=list(bank)
            matrix={}
            for chunk in range(0,len(keys),32):
                sl=keys[chunk:chunk+32]
                vec=embeds(model,tokenizer,['passage: '+bank[key] for key in sl],device=device)
                matrix.update(dict(zip(sl,vec.cpu(),strict=True)))
            for start in range(0,len(rows),16):
                batch=rows[start:start+16]
                vec=embeds(model,tokenizer,['query: '+input_text(r) for r in batch],device=device).cpu()
                for r,z in zip(batch,vec,strict=True):
                    results.append(np.array([float(z @ matrix[r['entity'],f]) for f in r['fields']]))
        else:
            sources=[]
            targets=[]
            for r in rows:
                sources.extend([input_text(r)]*len(r['fields']))
                targets.extend([target_text(r['entity'],f) for f in r['fields']])
            for start in range(0,len(sources),32):
                inputs=tokenizer(sources[start:start+32],targets[start:start+32],padding=True,truncation=True,
                                 max_length=112,return_tensors='pt').to(device)
                results.extend(model(**inputs).logits.squeeze(-1).cpu().float().numpy())
            results=center_by_column(np.asarray(results),[len(r['fields']) for r in rows])
    return results


def hard_indices(row, limit):
    gold=row['gold'] or NONE
    idx=row['fields'].index(gold)
    hgb=row['reference_ranks'].get('hgb',[])
    e5=row['reference_ranks'].get('e5',[])
    shortlist=[]
    for a,b in zip(hgb,e5,strict=True):
        shortlist.extend([a,b])
    shortlist=list(dict.fromkeys([len(row['fields'])-1,*shortlist]))
    negatives=[j for j in shortlist if j!=idx][:limit]
    if row['gold'] in ('product_id','product_name'):
        opposite='product_name' if gold=='product_id' else 'product_id'
        if opposite in row['fields']:
            negatives=list(dict.fromkeys([row['fields'].index(opposite),*negatives]))[:limit]
    return [idx,*negatives]


def training_rows(count=320):
    base=load_groups('train')[0]
    error=load_groups('errors')[0]
    verified=[r for r in load_groups('teacher')[0] if r['teacher']]
    group=defaultdict(list)
    for r in base:
        if len(r['fields'])>1 and r['kind']!='UNADJUDICATED':
            group[r['entity'],r['gold'] or NONE].append(r)
    chosen=[]
    rng=random.Random(8473)
    for rr in group.values():
        rng.shuffle(rr)
        chosen+=rr[:max(4,count//len(group))]
    chosen.extend(r for r in error if r['kind']!='UNADJUDICATED')
    chosen.extend(verified[:max(8,count//10)])
    rng.shuffle(chosen)
    return chosen


def pretrained_scores(model,tokenizer,rows,*, device):
    arrays=score_inputs(rows,tokenizer,model,device=device)
    return details(rows,arrays)[0],arrays


def cross_loss(logits,sizes,mode):
    blocks=torch.split(logits,sizes)
    if mode=='pairwise':
        return torch.stack([F.softplus((b[1:]-b[0])).mean() for b in blocks if len(b)>1]).mean()
    if mode=='listwise':
        return torch.stack([-F.log_softmax(b,dim=0)[0] for b in blocks]).mean()
    labels=torch.cat([torch.tensor([1]+[0]*(len(b)-1),device=b.device) for b in blocks]).float()
    losses=F.binary_cross_entropy_with_logits(logits,labels,reduction='none')
    if mode=='focal':
        p=torch.where(labels.bool(),logits.sigmoid(),1-logits.sigmoid())
        losses=losses*(1-p).square()
    return losses.mean()


def tiny(device, *, multilingual=False):
    stage=OUT/('multilingual-cross' if multilingual else 'cross-encoder')
    stage.mkdir(exist_ok=True)
    path,source=model_source('mmini' if multilingual else 'tinybert')
    tokenizer=AutoTokenizer.from_pretrained(path,local_files_only=True)
    base=AutoModelForSequenceClassification.from_pretrained(path,local_files_only=True).to(device)
    splits={name:load_groups(name)[0] for name in ('development','calibration','independent','public_regression')}
    base_dev,base_scores=pretrained_scores(base,tokenizer,splits['development'],device=device)
    report={'source':source,'pretrained':{'development':base_dev},'trials':[]}
    rows=training_rows()
    if multilingual:
        rows=rows[:190]
    trial_models=[]
    objectives=([('listwise',5e-5)] if multilingual else
                [('bce',1.2e-4),('pairwise',1e-4),('listwise',1.5e-4),('focal',9e-5)])
    for task,lr in objectives:
        model=deepcopy(base)
        thaw(model)
        params=capture(model)
        optimizer=torch.optim.AdamW([v for v in model.parameters() if v.requires_grad],lr=lr,weight_decay=.02)
        steps=[]
        timer=RunClock()
        model.train()
        for start in range(0,len(rows),9):
            padded=rows[start:start+9]
            srcs,tgts,sizes=[],[],[]
            for r in padded:
                indices=hard_indices(r,3)
                sizes.append(len(indices))
                srcs.extend([input_text(r)]*len(indices))
                tgts.extend(target_text(r['entity'],r['fields'][j]) for j in indices)
            tokens=tokenizer(srcs,tgts,padding=True,truncation=True,max_length=112,return_tensors='pt').to(device)
            logits=model(**tokens).logits.squeeze(-1)
            loss=cross_loss(logits,sizes,task)
            optimizer.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad],1.)
            optimizer.step()
            steps.append(float(loss.detach()))
            timer.sample()
        metadata=save_delta(params,model,stage/(task+'.safetensors'))
        dev,_=pretrained_scores(model,tokenizer,splits['development'],device=device)
        trial={'loss':task,'lr':lr,'columns':len(rows),'steps':len(steps),'mean_loss':float(np.mean(steps)),
               'development':dev,**metadata,**timer.finish()}
        report['trials'].append(trial)
        trial_models.append(model)
        print(task,dev['top1'],dev['top3'],flush=True)
    idx=max(range(len(trial_models)),key=lambda i:dev_key(report['trials'][i]['development']))
    report['winner']=report['trials'][idx]['loss']
    report['finetuned']={}
    for name,examples in splits.items():
        orig,original=pretrained_scores(base,tokenizer,examples,device=device)
        fine,array=pretrained_scores(trial_models[idx],tokenizer,examples,device=device)
        report['pretrained'][name]=orig
        report['finetuned'][name]=fine
        np.savez_compressed(stage/(name+'-scores.npz'),before=np.concatenate(original),after=np.concatenate(array))
    write(stage/'results.json',report)


def embeds(model,tokenizer,text,*,device):
    tokens=tokenizer(text,padding=True,truncation=True,max_length=96,return_tensors='pt').to(device)
    hidden=model(**tokens).last_hidden_state
    mask=tokens.attention_mask[...,None]
    mean=(hidden*mask).sum(1)/mask.sum(1).clamp(min=1)
    return F.normalize(mean,dim=-1)


def train_encoder(model,tokenizer,rows,kind,device):
    optimizer=torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],lr=.002 if kind=='lora' else 4e-5)
    by_scope=defaultdict(list)
    for r in rows:
        by_scope[r['entity']].append(r)
    ordered=[seq[i:i+5] for seq in by_scope.values() for i in range(0,len(seq),5)]
    random.Random(27).shuffle(ordered)
    losses=[]
    model.train()
    for seq in ordered:
        entity=seq[0]['entity']
        fields=list(dict.fromkeys(field for r in seq for field in [r['gold'] or NONE]+[r['fields'][i] for i in hard_indices(r,2)]))
        source=embeds(model,tokenizer,['query: '+input_text(r) for r in seq],device=device)
        targets=embeds(model,tokenizer,['passage: '+target_text(entity,f) for f in fields],device=device)
        logits=(source @ targets.T)/.055
        correct=torch.tensor([fields.index(r['gold'] or NONE) for r in seq],device=device)
        if kind!='lora':
            loss=F.cross_entropy(logits,correct)
        else:
            positives=logits.gather(1,correct[:,None])
            negatives=logits.masked_fill(F.one_hot(correct,len(fields)).bool(),-100.).max(dim=1).values
            loss=F.relu(2.+negatives-positives.squeeze(1)).mean()
        optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_([p for p in model.parameters() if p.requires_grad],1.)
        optimizer.step()
        losses.append(float(loss.detach()))
    return losses


def e5(device,kind):
    stage=OUT/('e5-'+kind)
    stage.mkdir(exist_ok=True)
    path,source=model_source('e5')
    tokenizer=AutoTokenizer.from_pretrained(path,local_files_only=True)
    model=AutoModel.from_pretrained(path,local_files_only=True).to(device)
    splits={k:load_groups(k)[0] for k in ('development','calibration','independent','public_regression')}
    raw={k:score_inputs(v,tokenizer,model,encoder=True,device=device) for k,v in splits.items()}
    if kind=='layer':
        thaw(model)
    elif kind=='full':
        model.requires_grad_(True)
    else:
        adapter(model)
    params=capture(model)
    rows=[r for r in training_rows(210) if len(r['fields'])>1][:180]
    timer=RunClock()
    losses=train_encoder(model,tokenizer,rows,kind,device)
    result={'source':source,'type':{'layer':'last transformer layer','full':'full transformer','lora':'last-layer query/value LoRA'}[kind],
             'objective':'hard triplet margin' if kind=='lora' else 'multiple negatives / group cross entropy',
             'training_columns':len(rows),'steps':len(losses),'start_loss':losses[0],'end_loss':losses[-1],
             **save_delta(params,model,stage/'updated.safetensors'),**timer.finish(),'partitions':{}}
    for k,v in splits.items():
        after=score_inputs(v,tokenizer,model,encoder=True,device=device)
        result['partitions'][k]={'before':details(v,raw[k])[0],'after':details(v,after)[0]}
        np.savez_compressed(stage/(k+'-scores.npz'),before=np.concatenate(raw[k]),after=np.concatenate(after))
    write(stage/'results.json',result)
    print(kind,result['partitions']['independent'],flush=True)


def projection(device):
    stage=OUT/'e5-projection'
    stage.mkdir(exist_ok=True)
    path,source=model_source('e5')
    tokenizer=AutoTokenizer.from_pretrained(path,local_files_only=True)
    model=AutoModel.from_pretrained(path,local_files_only=True).to(device).eval()
    rows=training_rows()
    splits={k:load_groups(k)[0] for k in ('development','calibration','independent','public_regression')}

    def vectors(texts):
        with torch.no_grad():
            return torch.cat([embeds(model,tokenizer,texts[i:i+16],device=device) for i in range(0,len(texts),16)])

    keys=list(dict.fromkeys((r['entity'],f) for r in rows+sum(splits.values(),[]) for f in r['fields']))
    bank=dict(zip(keys,vectors(['passage: '+target_text(e,f) for e,f in keys]),strict=True))
    features={k:vectors(['query: '+input_text(r) for r in examples]) for k,examples in splits.items()}
    x=vectors(['query: '+input_text(r) for r in rows])
    width=x.shape[1]
    projector=nn.Linear(width,width,bias=False,device=device)
    with torch.no_grad():
        projector.weight.copy_(torch.eye(width,device=device))
    before=capture(projector)
    opt=torch.optim.AdamW(projector.parameters(),lr=.002,weight_decay=.03)
    timer=RunClock()
    losses=[]
    for _ in range(3):
        for i in range(0,len(rows),16):
            loss=[]
            for r,z in zip(rows[i:i+16],x[i:i+16],strict=True):
                fields=r['fields']
                logits=F.normalize(projector(z),dim=-1) @ torch.stack([bank[r['entity'],f] for f in fields]).T
                gold=fields.index(r['gold'] or NONE)
                loss.append(-F.log_softmax(logits/.045,dim=0)[gold])
            value=torch.stack(loss).mean()
            opt.zero_grad()
            value.backward()
            opt.step()
            losses.append(float(value.detach()))
    result={'source':source,'type':'frozen encoder / learned linear output projection',
            'training_columns':len(rows),'steps':len(losses),'end_loss':losses[-1],
            **save_delta(before,projector,stage/'updated.safetensors'),**timer.finish(),'partitions':{}}
    for k,examples in splits.items():
        outputs=[]
        with torch.no_grad():
            for v in (features[k],F.normalize(projector(features[k]),dim=-1)):
                outputs.append([np.array([float(vec @ bank[r['entity'],f]) for f in r['fields']])
                                for r,vec in zip(examples,v,strict=True)])
        result['partitions'][k]={'before':details(examples,outputs[0])[0],'after':details(examples,outputs[1])[0]}
        np.savez_compressed(stage/(k+'-scores.npz'),before=np.concatenate(outputs[0]),after=np.concatenate(outputs[1]))
    write(stage/'results.json',result)
    print('projection',result['partitions']['independent'],flush=True)


def qwen(device, full, *, fp32=False):
    stage=OUT/('qwen-fp32' if fp32 else 'qwen')
    stage.mkdir(exist_ok=True)
    path,source=model_source('qwen05')
    if device=='cpu' and psutil.virtual_memory().available < 1.6*2**30:
        raise MemoryError('Available RAM is below the bounded Qwen CPU probe limit')
    tokenizer=AutoTokenizer.from_pretrained(path,local_files_only=True)
    tokenizer.padding_side='left'
    dtype=torch.bfloat16 if device=='cuda' else torch.float32 if fp32 else torch.float16
    model=AutoModelForCausalLM.from_pretrained(path,local_files_only=True,torch_dtype=dtype).to(device)
    model.config.use_cache=False
    adapter(model,causal=True)
    initial=capture(model)
    a=tokenizer.encode(' A',add_special_tokens=False)
    b=tokenizer.encode(' B',add_special_tokens=False)
    if len(a)!=1 or len(b)!=1:
        raise ValueError('SFT response labels are not single tokens')
    def logits(batch):
        messages=['Decide whether the source column matches the manufacturing field. Return A if yes or B if no.\n'
                  f"Source: {input_text(r)}\nField: {target_text(r['entity'],r['fields'][j])}\nAnswer:"
                  for r,j in batch]
        x=tokenizer(messages,padding=True,truncation=True,max_length=112,return_tensors='pt').to(device)
        return model(**x,logits_to_keep=1).logits[:,-1,[a[0],b[0]]].float()
    def infer(examples):
        model.eval()
        with torch.no_grad():
            pairs=[(r,j) for r in examples for j in range(len(r['fields']))]
            scores=np.concatenate([(logits_cached[:,0]-logits_cached[:,1]).cpu().numpy()
                                   for i in range(0,len(pairs),4)
                                   for logits_cached in [logits(pairs[i:i+4])]])
        return center_by_column(scores,[len(r['fields']) for r in examples])
    # A bounded CPU pilot; CUDA full mode uses broader training/holdout coverage.
    count=25 if not full else 120
    holdout=load_groups('independent')[0]
    document_ids=list(dict.fromkeys(r['id'] for r in holdout))
    evaluation=[r for r in holdout if r['id'] in document_ids[::7 if not full else 2]]
    before=infer(evaluation)
    before_metrics=details(evaluation,before)[0]
    print('Qwen pretrained pilot evaluated',len(evaluation),'columns',before_metrics,flush=True)
    rows=training_rows(160)[:count]
    pack=[(r,j,not k) for r in rows for k,j in enumerate(hard_indices(r,1))]
    optimizer=torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],lr=.0015)
    losses=[]
    timer=RunClock()
    model.train()
    for i in range(0,len(pack),2):
        chunk=pack[i:i+2]
        prediction=logits([(r,j) for r,j,_ in chunk])
        label=torch.tensor([0 if is_positive else 1 for _,_,is_positive in chunk],device=device)
        loss=F.cross_entropy(prediction,label)
        if not torch.isfinite(loss):
            raise FloatingPointError('Qwen pilot training loss is not finite')
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        losses.append(float(loss.detach()))
        timer.sample()
    result={'source':source,'device':device,'precision':str(dtype),
            'mode':'causal label-token SFT / last two blocks Q,V LoRA',
            'training_columns':len(rows),'training_pairs':len(pack),'steps':len(losses),
            'holdout_documents':len({r['id'] for r in evaluation}),
            'mean_loss':float(np.mean(losses)),**save_delta(initial,model,stage/'adapter.safetensors'),
            **timer.finish(),'before':before_metrics}
    write(stage/'training.json',result)
    print('Qwen adapter saved',result['changed_parameters'],'parameters',flush=True)
    after=infer(evaluation)
    result['after']=details(evaluation,after)[0]
    with np.load(OUT/'independent-prior-scores.npz',allow_pickle=False) as data:
        prior=center_by_column(data['scores'],data['sizes'])
    prior={ (r['id'],r['col']): p for r,p in zip(holdout,prior,strict=True) }
    subset=[prior[r['id'],r['col']] for r in evaluation]
    gated=[n if np.argmax(p)==len(p)-1 else p for p,n in zip(subset,after,strict=True)]
    result['prior_subset']=details(evaluation,subset)[0]
    result['prior_plus_adapter_on_hold']=details(evaluation,gated)[0]
    result['adapter_routed_columns']=sum(int(np.argmax(p)==len(p)-1) for p in subset)
    write(stage/'results.json',result)
    print(result,flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('model',choices=('tiny','mmini','full','layer','lora','projection','qwen'))
    parser.add_argument('--device',choices=('cpu','cuda'),default='cpu')
    parser.add_argument('--full',action='store_true')
    parser.add_argument('--fp32',action='store_true',help='use float32 for the Qwen CPU pilot')
    args=parser.parse_args()
    torch.set_num_threads(3)
    torch.manual_seed(8473)
    if args.model in ('tiny','mmini'):
        tiny(args.device,multilingual=args.model=='mmini')
    elif args.model=='qwen':
        qwen(args.device,args.full,fp32=args.fp32)
    elif args.model=='projection':
        projection(args.device)
    else:
        e5(args.device,args.model)

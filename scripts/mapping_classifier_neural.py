"""Train local neural specialists and compare frozen adapters on source-blind shortlists."""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import random

import joblib
import numpy as np
from safetensors.torch import load_file
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
import torch
import torch.nn.functional as F
from transformers import AutoModel, AutoModelForCausalLM, AutoModelForSequenceClassification, AutoTokenizer

from evaluate_mapping_classifier_corpus import SCOPES, neural_metrics, train_rows
from evaluate_mapping_research import write
from evaluate_mapping_training import normalized
from mapping_bom_neural import target as bom_target
from mapping_classifier_corpus import DIRECT, OUT, SEED
from mapping_classifier_workflow import semantic_structure, view_text
from mapping_training_common import NONE, RunClock, center_by_column, input_text, target_text, hash_file
from mapping_training_data import OUT as PREVIOUS
from mapping_training_neural import adapter, capture, cross_loss, embeds, hard_indices, model_source, save_delta, thaw


def target(row,field):
    return bom_target(field) if row['entity']=='bom' else target_text(row['entity'],field)


def shortlist(row,score):
    compatible=[int(i) for i in np.argsort(-score,kind='stable')
                if row['fields'][int(i)]!=NONE and row['allowed'][int(i)]]
    return list(dict.fromkeys([*compatible[:4],len(row['fields'])-1]))


def gate(views,refs):
    texts=[]
    labels=[]
    for case in refs:
        key=case['view_keys'].get('reference')
        if case['partition']!='train' or key is None:
            continue
        texts.append(view_text(views[key]))
        targets={c['target'].partition('.')[0] for c in case['columns'] if c['state']==DIRECT}
        labels.append(next(iter(targets)) if len(targets)==1 else 'outside')
    vect=TfidfVectorizer(analyzer='char',ngram_range=(2,4),min_df=2,max_features=9500)
    model=LogisticRegression(C=2.4,max_iter=350,class_weight='balanced').fit(vect.fit_transform(texts),labels)
    vkeys=sorted({c['view_keys']['reference'] for c in refs if c['seed']!=SEED and 'reference' in c['view_keys']})
    probs=model.predict_proba(vect.transform([view_text(views[k]) for k in vkeys]))
    guesses={}
    for key,ps in zip(vkeys,probs,strict=True):
        j=int(ps.argmax())
        if semantic_structure(views[key])=='BOM_HIERARCHY':
            guesses[key]='bom'
        elif ps[j]>=.60 and model.classes_[j] in SCOPES:
            guesses[key]=str(model.classes_[j])
    return guesses


def select_train(refs,blocks):
    rng=random.Random(16089)
    batches=defaultdict(list)
    for entity in SCOPES:
        candidates=train_rows(refs,blocks,entity,'train',True)
        for row,x in candidates:
            if row['gold']:
                batches[entity,row['gold']].append(row)
            elif float(x[:-1,1].max(initial=0.))>.69:
                batches[entity,NONE].append(row)
    chosen=[]
    for (entity,role),rows in batches.items():
        rng.shuffle(rows)
        chosen.extend(rows[:min(len(rows),45 if role==NONE else 25)])
    rng.shuffle(chosen)
    return chosen[:235]


def cross_input(pairs,tok,net):
    inputs=tok([input_text(row) for row,_ in pairs],[target(row,row['fields'][f]) for row,f in pairs],
               padding=True,truncation=True,max_length=94,return_tensors='pt')
    return net(**inputs).logits.reshape(-1)


def cross_results(net,tokenizer,jobs):
    net.eval()
    pairs=[(row,j) for _,row,indices in jobs for j in indices]
    with torch.inference_mode():
        scores=np.concatenate([cross_input(pairs[i:i+48],tokenizer,net).cpu().numpy() for i in range(0,len(pairs),48)])
    return dict(zip((job[0] for job in jobs),center_by_column(scores,[len(job[2]) for job in jobs]),strict=True))


def fit_cross(training,jobs):
    here=OUT/'neural'
    path,source=model_source('tinybert')
    tok=AutoTokenizer.from_pretrained(path,local_files_only=True)
    base=AutoModelForSequenceClassification.from_pretrained(path,local_files_only=True)
    original=cross_results(base,tok,jobs)
    existing=deepcopy(base)
    existing.load_state_dict(load_file(str(PREVIOUS/'cross-encoder/focal.safetensors')),strict=False)
    archived=cross_results(existing,tok,jobs)
    del existing
    thaw(base)
    initial=capture(base)
    optimizer=torch.optim.AdamW((p for p in base.parameters() if p.requires_grad),lr=1.3e-4,weight_decay=.02)
    base.train()
    timer=RunClock()
    losses=[]
    count=0
    for i in range(0,len(training),10):
        batch=training[i:i+10]
        groups=[hard_indices(r,4) for r in batch]
        scores=cross_input([(r,p) for r,ids in zip(batch,groups,strict=True) for p in ids],tok,base)
        loss=cross_loss(scores,[len(ids) for ids in groups],'listwise')
        optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_([p for p in base.parameters() if p.requires_grad],1.)
        optimizer.step()
        count+=sum(map(len,groups))
        losses.append(float(loss.detach()))
    check=save_delta(initial,base,here/'cross-specialist.safetensors')
    note={'source':source,'columns':len(training),'pairs':count,'loss':losses,
          'adamw_lr':1.3e-4,**check,**timer.finish()}
    print('cross-specialist',note['columns'],count,note['seconds'],flush=True)
    return {'cross-base':original,'cross-finetuned-legacy':archived,
            'cross-finetuned-corpus':cross_results(base,tok,jobs)},note


def e5_results(net,tok,jobs):
    net.eval()
    values={}
    fields=sorted({(r['entity'],r['fields'][i]) for _,r,ids in jobs for i in ids})
    with torch.inference_mode():
        embeddings=embeds(net,tok,['passage: '+target({'entity':e},f) for e,f in fields],device='cpu')
        aligned=dict(zip(fields,embeddings,strict=True))
        for i in range(0,len(jobs),24):
            batch=jobs[i:i+24]
            sources=embeds(net,tok,['query: '+input_text(r) for _,r,_ in batch],device='cpu')
            for item,(k,row,indices) in zip(sources,batch,strict=True):
                values[k]=(torch.stack([aligned[row['entity'],row['fields'][j]] for j in indices])@item).numpy()
    return values


def fit_e5(training,jobs):
    here=OUT/'neural'
    path,source=model_source('e5')
    tok=AutoTokenizer.from_pretrained(path,local_files_only=True)
    net=AutoModel.from_pretrained(path,local_files_only=True)
    original=e5_results(net,tok,jobs)
    # Use the recorded last-layer checkpoint to keep the legacy comparison reproducible on CPU.
    altered=deepcopy(net)
    altered.load_state_dict(load_file(str(PREVIOUS/'e5-layer/updated.safetensors')),strict=False)
    archived=e5_results(altered,tok,jobs)
    del altered
    thaw(net)
    initial=capture(net)
    optimizer=torch.optim.AdamW((p for p in net.parameters() if p.requires_grad),lr=4e-5)
    chosen=training[:132]
    by_entity=defaultdict(list)
    for row in chosen:
        by_entity[row['entity']].append(row)
    net.train()
    losses=[]
    timer=RunClock()
    for rows in by_entity.values():
        for i in range(0,len(rows),6):
            samples=rows[i:i+6]
            fields=list(dict.fromkeys(r['fields'][j] for r in samples for j in hard_indices(r,3)))
            q=embeds(net,tok,['query: '+input_text(r) for r in samples],device='cpu')
            t=embeds(net,tok,['passage: '+target(r,f) for f in fields for r in samples[:1]],device='cpu')
            y=torch.tensor([fields.index(r['gold'] or NONE) for r in samples])
            loss=F.cross_entropy((q@t.T)/.06,y)
            optimizer.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_([p for p in net.parameters() if p.requires_grad],1.)
            optimizer.step()
            losses.append(float(loss.detach()))
    check=save_delta(initial,net,here/'e5-specialist.safetensors')
    note={'source':source,'columns':len(chosen),'learning_rate':4e-5,'temperature':.06,'loss':losses,**check,**timer.finish()}
    print('e5-specialist',len(chosen),note['seconds'],flush=True)
    return {'embedding-base-window':original,'embedding-finetuned-legacy':archived,
            'embedding-finetuned-corpus':e5_results(net,tok,jobs)},note


def qwen_jobs(refs,jobs,blocks):
    keys=defaultdict(list)
    for k,row,ids in jobs:
        entity,view,i=k
        if len(ids)<3:
            continue
        scene=blocks[entity][view]
        a=normalized(scene['scores']['new-ensemble'][i])
        first,second=sorted(ids,key=lambda j:-a[j])[:2]
        if a[first]-a[second]>.18:
            continue
        # The shortlister reads uncertainty only. Each raw workbook gets one
        # most ambiguous column as a bounded reranking workflow.
        keys[view].append((float(a[first]-a[second]),(k,row,[first,second,ids[-1]])))
    by_file=defaultdict(list)
    for c in refs:
        if c['seed']!=SEED:
            by_file[c['file']].extend(keys.get(c['view_keys'].get('reference'),[]))
    seen={}
    for candidates in by_file.values():
        if candidates:
            _,item=min(candidates,key=lambda x:(x[0],x[1][0]))
            k,r,ids=item
            seen[k]=(r,list(dict.fromkeys(ids)))
    return [(k,*v) for k,v in sorted(seen.items())]


def qwen_infer(jobs):
    path,source=model_source('qwen05')
    tok=AutoTokenizer.from_pretrained(path,local_files_only=True)
    tok.padding_side='left'
    model=AutoModelForCausalLM.from_pretrained(path,local_files_only=True,torch_dtype=torch.float32)
    model.config.use_cache=False
    adapter(model,causal=True)
    checkpoint=PREVIOUS/'qwen-fp32/adapter.safetensors'
    model.load_state_dict(load_file(str(checkpoint)),strict=False)
    model.eval()
    a=tok.encode(' A',add_special_tokens=False)[0]
    b=tok.encode(' B',add_special_tokens=False)[0]
    pairs=[(r,i) for _,r,ids in jobs for i in ids]
    all_scores=[]
    timer=RunClock()
    for j in range(0,len(pairs),8):
        few=pairs[j:j+8]
        texts=['Decide whether the source column matches the manufacturing field. Return A if yes or B if no.\n'
               f"Source: {input_text(r)}\nField: {target_text(r['entity'],r['fields'][i])}\nAnswer:" for r,i in few]
        with torch.inference_mode():
            x=tok(texts,padding=True,truncation=True,max_length=90,return_tensors='pt')
            logits=model(**x,logits_to_keep=1).logits[:,-1,[a,b]]
            all_scores.append((logits[:,0]-logits[:,1]).numpy())
        if j%96==0:
            print('qwen',min(j+len(few),len(pairs)),'/',len(pairs),flush=True)
    values=center_by_column(np.concatenate(all_scores),[len(j[2]) for j in jobs]) if pairs else []
    return dict(zip((j[0] for j in jobs),values,strict=True)),{'source':source,'columns':len(jobs),
          'pairs':len(pairs),'adapter_sha256':hash_file(checkpoint),**timer.finish()}


def run(method):
    torch.set_num_threads(3)
    torch.manual_seed(1219)
    (OUT/'neural').mkdir(exist_ok=True)
    views,ref,blocks=joblib.load(OUT/'scored.joblib')
    enabled=gate(views,ref)
    job=[]
    for view,entity in enabled.items():
        block=blocks[entity][view]
        for i,(r,a) in enumerate(zip(block['rows'],block['scores'].get('new-ensemble',[]),strict=True)):
            ids=shortlist(r,a)
            if len(ids)>1:
                job.append(((entity,view,i),r,ids))
    if method=='qwen':
        job=qwen_jobs(ref,job,blocks)
        s,note=qwen_infer(job)
        outputs={'qwen-legacy-adapter':s}
    else:
        training=select_train(ref,blocks)
        outputs,note=fit_cross(training,job) if method=='cross' else fit_e5(training,job)
    report={'methods':{k:neural_metrics(ref,blocks,job,s) for k,s in outputs.items()},
            'note':note,'scope_guesses':Counter(enabled.values()),'visited_columns':len(job)}
    write(OUT/'neural'/(method+'-results.json'),report)
    print(method,'done',len(job),flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('method',choices=('cross','e5','qwen'))
    run(cli.parse_args().method)

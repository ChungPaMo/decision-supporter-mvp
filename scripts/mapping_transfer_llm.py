"""Read-only Solar replay, local Qwen comparison, and a future-run approval plan."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import re
import socket
import subprocess
from time import perf_counter, sleep

import httpx

from threadpoolctl import threadpool_limits

from app.ingest.mapping import ENTITY_FIELDS
from contracts.mapping_knowledge import BUSINESS_WORDS
from evaluate_mapping_embeddings import file_sha
from evaluate_mapping_generalization import Frozen, read
from evaluate_mapping_hold_recall import DATA, ROOT
from evaluate_mapping_research import write
from mapping_generalization_data import OUT as PARENT
from mapping_research_data import csv_bytes, sha
from mapping_research_phase3 import RECIPES, build_request, collision_guard, decode_response, make_jobs, request_key
from mapping_transfer_data import OUT
from verify_upstage_backend_replay import load_panel

CONFIRM=ROOT/'phase2/confirmatory'
CACHE=ROOT/'upstage'
LOCAL_IDS=('yard-count-0','recipe-swap-0','erpnext-bom')


def hybrid(local, answer, indexes, policy):
    """Promote at most one review candidate, with no automatic mapping/default."""
    protected = {row[0] for i,row in enumerate(local) if row and i in indexes['high']}
    proposed = [list(row) for row in local]
    for i, field in sorted(answer.items()):
        if field in protected or i in indexes['high']:
            continue
        row = proposed[i]
        accept = (policy=='recover' and not row) or (policy=='recheck' and field in row[:3])
        if accept:
            proposed[i]=[field,*[f for f in row if f!=field]][:5]
            protected.add(field)
    return proposed


def measure(doc, ranks):
    counts=Counter(direct=0,top1=0,top3=0,empty=0,non_direct_visible=0,wrong_top1=0)
    for c,row in zip(doc['columns'],ranks,strict=True):
        target=c['expected']
        if target:
            counts['direct']+=1
            counts['top1']+=row[:1]==[target]
            counts['top3']+=target in row[:3]
            counts['empty']+=not row
            counts['wrong_top1']+=bool(row) and row[0]!=target
        else:
            counts['non_direct_visible']+=bool(row)
    return counts


def cache_read(key):
    path=CACHE/(key+'.json')
    if not path.is_file():
        return None
    item=read(path)
    if item['request_sha256']!=key or item['body_sha256']!=sha(item['body']):
        raise ValueError('Cached Solar response failed integrity check')
    return item['body']


def solar():
    engine=Frozen()
    recorded={}
    for split in ('final','confirmatory'):
        panel=load_panel(split,DATA,CONFIRM)
        references=engine.score(panel.docs)
        if any(sha256(csv_bytes(d)).hexdigest()!=d['csv_sha256'] for d in panel.docs):
            raise ValueError('Solar replay source changed')
        totals={name:Counter() for name in ('local','solar_only','local_plus_missing','local_plus_low_confidence')}
        delta={name:Counter() for name in ('local_plus_missing','local_plus_low_confidence')}
        faults=Counter()
        for j,(endpoint,payload,allowed,vocab,keyed) in make_jobs(panel,range(len(panel.docs)),'concept',None):
            doc, candidates, status=references[j]
            original=candidates[engine.policy['method']]
            high={i for i,row in enumerate(status) if row['legacy_high']}
            key=request_key(endpoint,payload)
            cached=cache_read(key)
            if cached is None:
                faults['CACHE_MISS']+=1
                continue
            faults['VERIFIED_HIT']+=1
            answer,issues=decode_response(cached,endpoint,allowed,vocab,keyed)
            safe, reject=collision_guard(answer,{},panel.records[j])
            faults.update(issues)
            faults.update(reject)
            decoded={int(i):field for i,field in safe.items() if field is not None}
            options={'local':original,'solar_only':[[decoded[i]] if i in decoded else [] for i in range(len(original))],
                     'local_plus_missing':hybrid(original,decoded,{'high':high},'recover'),
                     'local_plus_low_confidence':hybrid(original,decoded,{'high':high},'recheck')}
            for name,ranks in options.items():
                totals[name].update(measure(doc,ranks))
                if name in delta:
                    for c,a,b in zip(doc['columns'],original,ranks,strict=True):
                        target=c['expected']
                        delta[name]['top1_fixed']+=bool(target and a[:1]!=[target] and b[:1]==[target])
                        delta[name]['top1_regressed']+=bool(target and a[:1]==[target] and b[:1]!=[target])
                        delta[name]['new_non_direct']+=bool(not target and not a and b)
        recorded[split]={'data_sha256':panel.digest,'documents':len(panel.docs),'methods':totals,
                         'repair_and_regression':delta,'cache':faults}
    write(OUT/'solar-cache-replay.json',recorded)
    print({key:(value['cache']['VERIFIED_HIT'],value['cache']['CACHE_MISS']) for key,value in recorded.items()})


def retired():
    old=read(PARENT/'workbook-panel.json')['data']
    erp=read(PARENT/'public_erp-panel.json')['data'][:1]
    return old+erp


def future_plan():
    targets=retired()
    requests=[]
    for doc in targets:
        if doc.get('parse_blocked'):
            continue
        raw={k:doc[k] for k in ('entity','title')}
        raw['columns']=[{'header':c['header'],'values':c['values']} for c in doc['columns']]
        endpoint,payload,_,_,_=build_request(raw,list(range(len(raw['columns']))),RECIPES['concept'])
        key=request_key(endpoint,payload)
        requests.append({'document':doc['id'],'source_sha256':doc.get('source_sha256') or sha256(csv_bytes(doc)).hexdigest(),
                         'request_sha256':key,'existing_cache_hit':cache_read(key) is not None,
                         'approval_scope':'ERPNext_PUBLIC_DEMO' if doc['id']=='erpnext-bom' else 'SYNTHETIC_XLSX'})
    recipes=[
        ('solo','Same frozen source columns and full allowlisted target vocabulary.'),
        ('recover_missing','Only columns without displayed local candidates. Keep default assessments intact.'),
        ('verify_low','Review low or conflicting top-three candidates. LLM can abstain and cannot promote a default.'),
        ('bidirectional','Compare source-to-field and target-to-source proposals. Reject duplicate targets and contradictory IDs.'),
        ('document_context','Keep sheet/table summaries, neighboring headers and value/format profiles, retain source IDs.'),
        ('business_concept','Use versioned target definitions and negative business meanings to produce evidence.'),
        ('similar_templates','Comparison against locally stored reviewed normal forms. Keep examples out of the independent test families.'),
    ]
    ledger=CACHE/'billing.jsonl'
    result={'state':'NOT_AUTHORIZED_FOR_NEW_REQUESTS','purpose':'Measure real recovery on retired XLSX and ERPNext, then a fresh frozen set.',
            'cache_probes_only':requests,'recipes':recipes,'first_pass_request_max':len(requests)*len(recipes),
            'current_auxiliary_ledger_sha256':file_sha(ledger),'cost_usd_new_calls':0,
            'main_pc_preflight':['Acquire authoritative latest shared ledger and reconcile paid and reserved usage.',
                                 'Confirm provider snapshot, rates, remaining cap and approved source-file scope.',
                                 'Freeze exact sanitized traffic, token/output caps, retry policy and maximum USD.',
                                 'Separate synthetic approval from licensed demo data approval; machine/company data stays local.',
                                 'Request user approval of request SHAs and maximum charge before network execution.'],
            'metrics':['Correct recovery among no-candidate/Top-3 misses','False recovery and existing correct lost',
                       'Top-1/Top-3','Invalid/duplicate response','Non-direct exposure','Time and cost'],
            'wire_rules':'No gold labels, ORM tags, secrets, original workbooks or approval actions. Use stable column IDs and HOLD.',
            'new_requests_executed':0}
    result['plan_sha256']=sha(result)
    write(OUT/'solar-future-plan.json',result)
    print({'probe_documents':len(requests),'cache_hits':sum(r['existing_cache_hit'] for r in requests),
           'plan_sha256':result['plan_sha256']})


def qwen():
    binary=(ROOT/'models/llama/llama-server.exe').resolve()
    model=(ROOT/'models/qwen25-15b/model.gguf').resolve()
    expected=retired()
    cases={d['id']:d for d in expected}
    engine=Frozen()
    results=[]
    out=OUT/'local-qwen'
    out.mkdir(exist_ok=True)
    old=OUT/'local-qwen-results.json'
    prior=OUT/'local-qwen-cli-attempt.json'
    if old.exists() and not prior.exists():
        prior.write_bytes(old.read_bytes())
    # Local completion avoids the chat CLI grammar-initialization conflict.
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as listener:
        listener.bind(('127.0.0.1',0))
        port=listener.getsockname()[1]
    with (out/'loopback-runtime.log').open('w',encoding='utf-8') as log:
        server=subprocess.Popen([str(binary),'-m',str(model),'--host','127.0.0.1','--port',str(port),
                                 '-c','3072','-t','3','--parallel','1'],cwd=binary.parent,
                                stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            with httpx.Client(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=140) as client:
                deadline=perf_counter()+60
                while perf_counter()<deadline:
                    if server.poll() is not None:
                        raise RuntimeError('Local Qwen server exited before initialization')
                    try:
                        if client.get('/health',timeout=2).is_success:
                            break
                    except httpx.RequestError:
                        pass
                    sleep(.35)
                else:
                    raise RuntimeError('Local Qwen startup timeout')
                qwen_examples(client,cases,engine,out,results)
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=10)
    write(OUT/'local-qwen-results.json',{'model_sha256':file_sha(model),'documents':results})
    print([(r['id'],r['status'],r['qwen_standalone']['top1']) for r in results])


def qwen_examples(client,cases,engine,out,results):
    for key in LOCAL_IDS:
        doc=cases[key]
        ids=[str(i) for i in range(len(doc['columns']))]
        fields=list(ENTITY_FIELDS[doc['entity']])
        schema={'type':'object','properties':{i:{'enum':fields+['HOLD']} for i in ids},
                'required':ids,'additionalProperties':False}
        prompt=('Map columns to manufacturing fields. Respond with a JSON object whose keys are source column IDs. '
                'Use HOLD for incompatible, ambiguous, duplicate or unsupported targets. No invented values. '
                'Distinguish quantities, monetary amounts, statuses and codes.\n' +
                json.dumps({'title':doc['title'],
                            'fields':{f:BUSINESS_WORDS.get(f,f) for f in fields},
                            'columns':[{'id':i,'header':c['header'],'samples':c['values'][:3]}
                                       for i,c in zip(ids,doc['columns'],strict=True)]},ensure_ascii=False))
        prompt_file=(out/(key+'-prompt.txt')).resolve()
        schema_file=(out/(key+'-schema.json')).resolve()
        prompt_file.write_text(prompt,encoding='utf-8')
        schema_file.write_text(json.dumps(schema),encoding='utf-8')
        start=perf_counter()
        code = None
        try:
            response=client.post('/completion',json={'prompt':prompt+'\nJSON:\n','json_schema':schema,
                                  'n_predict':175,'temperature':0,'seed':24,'cache_prompt':False})
            code=response.status_code
            raw=response.json().get('content','') if response.is_success else ''
        except httpx.RequestError:
            raw=''
        (out/(key+'-loopback-output.txt')).write_text(raw,encoding='utf-8')
        candidates=re.findall(r'\{[^{}]*\}',raw,re.S)
        options=[]
        for option in candidates:
            try:
                obj=json.loads(option)
            except json.JSONDecodeError:
                continue
            if (set(obj)==set(ids) and all(v in fields or v=='HOLD' for v in obj.values())):
                options.append(obj)
        answer=options[-1] if options and code==200 else {}
        compatible=[(int(i),f) for i,f in answer.items() if f!='HOLD']
        duplicate=Counter(f for _,f in compatible)
        safe={i:f for i,f in compatible if duplicate[f]==1}
        _, baseline, status=engine.score([doc])[0]
        original=baseline[engine.policy['method']]
        # Lead changes still require a compatible local suggestion. Pure Qwen rows are a separate diagnostic.
        local_allowed={i:f for i,f in safe.items() if f in original[i]}
        local_plus=hybrid(original,local_allowed,{'high':{i for i,r in enumerate(status) if r['legacy_high']}},'recheck')
        standalone=[[safe[i]] if i in safe else [] for i in range(len(ids))]
        results.append({'id':key,'elapsed_seconds':perf_counter()-start,'status':'VALID' if answer else 'CONTRACT_FAILURE_OR_TIMEOUT',
                        'local_status':code,'duplicates':sum(v for v in duplicate.values() if v>1),
                        'baseline':measure(doc,original),'qwen_standalone':measure(doc,standalone),
                        'local_plus_low':measure(doc,local_plus),'candidates':standalone})


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=('cache','plan','local-qwen'))
    with threadpool_limits(limits=2):
        {'cache':solar,'plan':future_plan,'local-qwen':qwen}[parser.parse_args().stage]()

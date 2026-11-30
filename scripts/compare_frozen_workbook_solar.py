"""Compare real Solar responses on a bounded panel of SHA-verified original workbooks."""
import argparse
from collections import Counter, defaultdict
from contextlib import closing
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from time import perf_counter
from uuid import uuid4

from app.config import get_settings
from app.ingest import workbook_reference
from app.ingest.reference_learning import column_evidence, description
from app.ingest.reference_profiles import PROFILES
from app.ingest.xlsx_layout import parse_selected_xlsx
from app.integrations.upstage import ApprovedSource, ProviderError, UpstageClient, check_permission
from app.integrations.upstage_budget import SolarChatBudget
from contracts.interfaces.xlsx import XlsxTableSelection
from contracts.mapping_review import SOLAR_PREVIEW, finished_text, strict_json
from build_workbook_db_gold import load_fixture
from train_workbook_db_mapping import evaluate
from verify_midterm_corpus import INBOX, verify_inbox


MODELS = (SOLAR_PREVIEW, 'solar-mini4-260922', 'solar-pro4-260806')
SCOPES = ('BOM', 'MRP', 'RCCP', 'ERP')


def select(fixture):
    used = set()
    accepted = {'bom_sap_multilevel', 'mrp_kr_form', 'rccp_oracle_bill_of_resources', 'erp_stock_kurbel'}
    for key, expected in zip(fixture['keys'], fixture['candidates'], strict=True):
        cat = expected['expected_category']
        if (cat not in used and cat in SCOPES and expected['decision'] == 'AUTO'
                and expected['target_table'] == 'workbook_reference_record' and expected['template'] in accepted):
            used.add(cat)
            yield key, expected
    assert used == set(SCOPES)


def payload_for(source, category):
    fields = sorted({field for profile in PROFILES if profile.document == category for field in profile.fields})
    sheet = source.sheets[0]
    headers = {f'c{h.col}':e for h,e in zip(sheet.header,column_evidence(sheet),strict=True)}
    schema = {f:description(f) for f in fields}
    columns = {key:{'header':e.name,'profile': dict(zip(('present','numeric','date','unit','code','unique',
                 'integer','percent','dotted_depth','normalized_length'), (round(v,3) for v in e.profile),strict=True))}
               for key,e in headers.items()}
    return {'business_type':category,'columns':columns,'field_definitions':schema}


def call(provider, source, data, model, mode):
    keys = list(data['columns'] if mode == 'forward' else data['field_definitions'])
    options = list(data['field_definitions'] if mode == 'forward' else data['columns']) + ['HOLD']
    shape = {'type':'object','properties':{key:{'type':'string','enum':options} for key in keys},
             'required':keys,'additionalProperties':False}
    system = ('From this synthetic manufacturing table, match each source column to a destination business field. '
              if mode == 'forward' else
              'From this synthetic manufacturing table, match each destination business field to a source column. ')
    system += ('Use HOLD for ambiguous, missing or unrelated columns. Each match must be unique, and never invent values, '
               'units, revisions, approval dates or operational facts. Return only the specified keyed JSON object.')
    config = provider.settings.model_copy(update={'ai_mapping_model':model})
    started=perf_counter()
    details={'model':model,'mode':mode, 'request_sha256':sha256(json.dumps([mode,data],sort_keys=True,ensure_ascii=False).encode()).hexdigest()}
    try:
        result = provider.with_settings(config).chat(source, requested=True, system=system, data=data, schema=shape, max_tokens=900)
        details['request_id']=result.run.request_id
        details['usage']=result.run.usage.model_dump(mode='json')
        value, error = finished_text(result.body, result.endpoint)
        if error:
            details['outcome']=error
            return details
        observed = strict_json(value)
        if not isinstance(observed,dict) or set(observed)!=set(keys) or any(value not in options for value in observed.values()):
            raise ValueError('Invalid mapping contract')
        counts = Counter(v for v in observed.values() if v!='HOLD')
        mappings = {k:v for k,v in observed.items() if v!='HOLD' and counts[v]==1}
        details.update(outcome='RECEIVED', claims=mappings if mode=='forward' else {v:k for k,v in mappings.items()},
                       conflicts=sum(n for n in counts.values() if n>1))
    except ProviderError as e:
        details.update(outcome=e.code, request_id=e.request_id)
    except (ValueError,KeyError,TypeError,AttributeError):
        details['outcome']='UNUSABLE_CONTRACT'
    finally:
        details['seconds']=round(perf_counter()-started,3)
    return details


def meter(path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
        if db.execute('PRAGMA quick_check').fetchone() != ('ok',):
            raise ValueError('Existing cost ledger failed its integrity check')
        return {r[0]:r[1:] for r in db.execute('SELECT request_id,model,reserved,charged,outcome FROM solar_usage')}


def main():
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('gold',type=Path)
    args.add_argument('journal',type=Path,help='Exclusive per-call checkpoint. Existing journals are preserved.')
    args.add_argument('report',type=Path)
    a=args.parse_args()
    if a.journal.exists() or a.report.exists():
        args.error('Choose a fresh path and preserve earlier request records.')
    cfg=get_settings()
    if cfg.upstage_cost_ledger is None or not cfg.upstage_cost_ledger.is_absolute() or not cfg.upstage_cost_ledger.is_file() or not cfg.upstage_cost_limit_usd:
        args.error('The existing configured durable cost ledger and its limit are required.')
    gold=load_fixture(a.gold)
    hashes=verify_inbox()
    assert {doc['file']:doc['sha256'] for doc in gold['documents']}==hashes
    scope='UPLOAD-'+uuid4().hex.upper()
    prepared=[]
    for key, selection_truth in select(gold):
        name, _, _, area=key
        assert area['source_sha256']==hashes[name]
        authorized=ApprovedSource(scope,hashes[name])
        check_permission(cfg,'chat',authorized,requested=True)
        raw=(INBOX/name).read_bytes()
        parsed=parse_selected_xlsx(name,raw,XlsxTableSelection.model_validate(area))
        category=selection_truth['expected_category']
        expected={f"c{c['col']}":c.get('db_field') for c in selection_truth['columns']}
        local={f'c{f.col}':f.field for f in workbook_reference.preview(parsed,category,data=raw).sheets[0].mapping}
        prepared.append((authorized,category,payload_for(parsed,category),expected,local))
    before=meter(cfg.upstage_cost_ledger)
    provider=UpstageClient(cfg,SolarChatBudget(cfg.upstage_cost_ledger,cfg.upstage_cost_limit_usd))
    scores=defaultdict(Counter)
    disagreements=Counter()
    with a.journal.open('x',encoding='utf8') as journal:
        for authorized,category,data,expected,local in prepared:
            results=[]
            for model in MODELS:
                for mode in ('forward','reverse'):
                    r=call(provider,authorized,data,model,mode)
                    journal.write(json.dumps({'category':category, **r},ensure_ascii=False)+'\n')
                    journal.flush()
                    results.append(r)
                    claims=r.get('claims',{})
                    scores[model+' '+mode].update(evaluate([claims.get(k) for k in expected],list(expected.values())))
                    disagreements['wrong_external_challenges']+=sum(1 for k,v in claims.items() if k in local and v!=local[k] and v!=expected[k])
            votes={k:Counter(r['claims'][k] for r in results if k in r.get('claims',{})) for k in expected}
            agreed={k: counts.most_common(1)[0][0] for k,counts in votes.items() if counts and counts.most_common(1)[0][1]>=4}
            safeguarded=agreed | local
            for method,result in (('local',local),('four-of-six consensus',agreed),('local with guarded Solar',safeguarded)):
                scores[method].update(evaluate([result.get(k) for k in expected],list(expected.values())))
            disagreements['extra_verified_recommendations']+=sum(1 for k,v in agreed.items() if k not in local and expected[k]==v)
            disagreements['extra_wrong']+=sum(1 for k,v in agreed.items() if k not in local and expected[k]!=v)
            print(category,'completed',[(r['model'],r['mode'],r['outcome']) for r in results],flush=True)
    seen={record.get('request_id') for record in (json.loads(line) for line in a.journal.read_text(encoding='utf8').splitlines())}
    costs=defaultdict(Counter)
    for key,(model,cap,charge,status) in meter(cfg.upstage_cost_ledger).items():
        if key not in before and key in seen:
            costs[model].update(calls=1,charged_nanos=charge,reserved_nanos=cap,received=int(status=='RECEIVED'))
    totals={'scores':dict(scores),'disagreements':dict(disagreements),'costs':dict(costs),'charged_usd':
            str(Decimal(sum(v['charged_nanos'] for v in costs.values()))/10**9),'panel_tables':len(prepared)}
    with a.report.open('x',encoding='utf8') as out:
        json.dump(totals,out,ensure_ascii=False,indent=2)
    print(totals,flush=True)


if __name__=='__main__':
    main()

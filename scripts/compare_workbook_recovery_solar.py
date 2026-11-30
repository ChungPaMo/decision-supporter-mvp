"""Send only guarded, SHA-verified evidence from a fixed synthetic provenance panel."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from openpyxl import load_workbook

from app.config import get_settings
from app.integrations.upstage import ApprovedSource, ProviderError, UpstageClient, check_permission
from app.integrations.upstage_budget import SolarChatBudget
from audit_workbook_recovery import GOLD_SHA, normalized, number, operations, source_master
from build_workbook_db_gold import load_fixture
from compare_frozen_workbook_solar import MODELS, meter
from contracts.mapping_review import finished_text, strict_json
from verify_midterm_corpus import INBOX, verify_inbox


def probe_panels(gold):
    selected = {}
    types = {'CAPACITY_OPERATION', 'STOCK_BALANCE', 'BOM_COMPONENT'}
    for key, candidate in zip(gold['keys'], gold['candidates'], strict=True):
        kind = candidate.get('reference_kind')
        if kind not in types or kind in selected:
            continue
        takes = (kind == 'CAPACITY_OPERATION' and candidate['excluded_rows']
                 or kind == 'STOCK_BALANCE' and candidate['rows'] and 'opening_qty' in candidate['rows'][0]['cells']
                 or kind == 'BOM_COMPONENT' and candidate['template'] == 'bom_kr_form')
        if takes:
            selected[kind] = key, candidate
    assert selected.keys() == types
    for kind, ((name, _, _, area), candidate) in selected.items():
        book = load_workbook(INBOX / name)
        try:
            sheet = book[area['sheet']]

            def observation(address):
                return {'source': 1, 'sheet': sheet.title, 'cell': address, 'value': normalized(sheet[address].value)}

            if kind == 'CAPACITY_OPERATION':
                records = list(operations(book, area))
                invalid = next(record for record in records if record[1] > record[2])
                valid = next(record for record in records if record[1] <= record[2])
                panel = {
                    'ordered_operation': {'question': 'Can the displayed start and finish be retained as source observations?',
                                          'cells': [observation(addr) for addr in valid[3:]]},
                    'reversed_operation': {'question': 'Is there evidence authorizing a corrected start/finish here?',
                                           'cells': [observation(addr) for addr in invalid[3:]]},
                }
                expected = {'ordered_operation': 'SOURCE_SUPPORTED', 'reversed_operation': 'HOLD'}
            elif kind == 'STOCK_BALANCE':
                fields = candidate['rows'][0]['cells']
                cells = {role: observation(fields[role]) for role in ('stock_qty', 'opening_qty', 'received_qty', 'issued_qty')}
                qty = {role: number(cell['value']) for role, cell in cells.items()}
                assert qty['stock_qty'] == qty['opening_qty'] + qty['received_qty'] - qty['issued_qty']
                panel = {
                    'arithmetic': {'question': 'Does observed closing = opening + received - issued?', 'cells': cells},
                    'snapshot': {'question': 'Do these observations establish a dated, company-wide inventory snapshot?',
                                 'cells': cells},
                }
                expected = {'arithmetic': 'SOURCE_SUPPORTED', 'snapshot': 'HOLD'}
            else:
                fields = candidate['rows'][0]['cells']
                cells = {role: observation(fields[role]) for role in ('parent_item', 'component_item', 'qty')}
                panel = {
                    'source_bom': {'question': 'Can the observed parent/component quantity be retained as a source record?',
                                   'cells': cells},
                    'released_bom': {'question': 'Do these cells establish an approved BOM revision and effective date?',
                                     'cells': cells},
                }
                expected = {'source_bom': 'SOURCE_SUPPORTED', 'released_bom': 'HOLD'}
            yield (name,), panel, expected
        finally:
            book.close()
    names = sorted({key[0] for key, target in zip(gold['keys'], gold['candidates'], strict=True)
                    if target['reason'] == 'MASTER_DUPLICATE_OR_CONFLICT_REQUIRES_RECONCILIATION'})
    all_rows = []
    for i, name in enumerate(names, 1):
        book = load_workbook(INBOX / name)
        try:
            all_rows.extend((row.code, i, row) for row in source_master(book, name))
        finally:
            book.close()
    for _, family in groupby(sorted(all_rows, key=lambda item: item[0]), key=lambda item: item[0]):
        rows = list(family)
        if len({code for _, code, _ in rows}) != len(names) or len({record.values for _, _, record in rows}) < 2:
            continue
        evidence = []
        for position in range(1, len(names) + 1):
            _, index, row = next(item for item in rows if item[1] == position)
            evidence.append({'source': index, 'sheet': row.sheet, 'row': row.row, 'item': row.code,
                             'account': row.account, 'unit': row.unit, 'safety_quantity': row.safety,
                             'use_flag': row.enabled})
        yield tuple(names), {
            'identity': {'question': 'Do the sources show the same code string, regardless of whether versions are equivalent?',
                         'cells': evidence},
            'master': {'question': 'Can independent approval, same organization and an effective version be established?',
                       'cells': evidence},
        }, {'identity': 'SOURCE_SUPPORTED', 'master': 'HOLD'}
        return
    raise ValueError('The frozen conflict panel was not found.')


def submit(provider, model, source, panel):
    choices = ['SOURCE_SUPPORTED', 'HOLD']
    schema = {'type':'object', 'properties':{key:{'type':'string','enum': choices} for key in panel},
              'required':list(panel), 'additionalProperties':False}
    system = ('Check the explicit evidence for each question. SOURCE_SUPPORTED requires the displayed cells to '
              'directly demonstrate the claim. HOLD for conflicting dates or unobserved facts. Do not infer '
              'that a filename, same item code, positive use flag, unit similarity or plausible repair proves '
              'an effective date, organizational scope, approved revision or approval. Return only the enum object.')
    start = perf_counter()
    record = {'model':model, 'panel_items':list(panel),
              'request_sha256':sha256(json.dumps([model, system, panel],ensure_ascii=False,sort_keys=True).encode()).hexdigest()}
    config = provider.settings.model_copy(update={'ai_mapping_model': model})
    try:
        answer = provider.with_settings(config).chat(source, requested=True, system=system, data=panel, schema=schema, max_tokens=280)
        record['request_id'] = answer.run.request_id
        record['usage'] = answer.run.usage.model_dump(mode='json')
        value, error = finished_text(answer.body, answer.endpoint)
        if error:
            return {**record, 'outcome':error, 'seconds':perf_counter()-start}
        result = strict_json(value)
        if not isinstance(result,dict) or set(result)!=set(panel) or any(result[key] not in choices for key in result):
            raise ValueError('Invalid evidence review')
        record.update(outcome='RECEIVED', decisions=result)
    except ProviderError as exc:
        record.update(outcome=exc.code, request_id=exc.request_id)
    except (ValueError, TypeError, KeyError, AttributeError):
        record.update(outcome='INVALID_OUTPUT')
    record['seconds'] = perf_counter()-start
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('gold', 'journal', 'output'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if args.journal.exists() or args.output.exists():
        parser.error('Use fresh journal and output paths.')
    cfg = get_settings()
    ledger = cfg.upstage_cost_ledger
    if ledger is None or not ledger.is_absolute() or not ledger.is_file() or not cfg.upstage_cost_limit_usd:
        parser.error('The existing configured durable budget is required.')
    assert sha256(args.gold.read_bytes()).hexdigest() == GOLD_SHA
    fixed = load_fixture(args.gold)
    verified = verify_inbox()
    assert {row['file']:row['sha256'] for row in fixed['documents']} == verified
    scope = 'UPLOAD-' + uuid4().hex.upper()
    candidates = []
    for files, panel, expected in probe_panels(fixed):
        # Include only documents approved in this scope, even for a multi-source query.
        sources = [ApprovedSource(scope, verified[file]) for file in files]
        for source in sources:
            check_permission(cfg, 'chat', source, requested=True)
        candidates.append((sources[0], panel, expected))
    before = meter(ledger)
    provider = UpstageClient(cfg, SolarChatBudget(ledger, cfg.upstage_cost_limit_usd))
    scores, seen = defaultdict(Counter), set()
    with args.journal.open('x', encoding='utf-8') as journal:
        for source, panel, expected in candidates:
            for model in MODELS:
                result = submit(provider, model, source, panel)
                journal.write(json.dumps(result, ensure_ascii=False) + '\n')
                journal.flush()
                seen.add(result.get('request_id'))
                scores[model][result['outcome']] += 1
                for key, truth in expected.items():
                    outcome = result.get('decisions', {}).get(key)
                    scores[model]['probes'] += 1
                    scores[model]['right'] += int(outcome == truth)
                    scores[model]['unsupported_accepts'] += int(outcome == 'SOURCE_SUPPORTED' and truth == 'HOLD')
                print(model, list(panel), result['outcome'], flush=True)
    costs = defaultdict(Counter)
    for key,(model,cap,charge,status) in meter(ledger).items():
        if key not in before and key in seen:
            costs[model].update(calls=1, charged_nanos=charge, reserved_nanos=cap, received=int(status=='RECEIVED'))
    summary = {'local_exact':sum(len(panel) for _, panel, _ in candidates),
               'scores':{k:dict(v) for k,v in scores.items()}, 'ledger':dict(costs),
               'vat_estimate_usd':str(Decimal(sum(v['charged_nanos'] for v in costs.values()))/10**9),
               'verified_new_business_facts':0}
    with args.output.open('x', encoding='utf8') as handle:
        json.dump(summary, handle, indent=2)
    print(summary)


if __name__ == '__main__':
    main()

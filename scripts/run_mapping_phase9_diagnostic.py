"""Collect one direct Solar response per frozen Phase 9 document and model."""

import argparse
from collections import Counter
from datetime import datetime
from decimal import Decimal
import os
from pathlib import Path
from time import perf_counter
from urllib.request import build_opener

from evaluate_mapping_independent_validation import (ENDPOINT, PREREG, REG, ROOT, SPLITS, STUDY, digest,
                                                      ledger_paths, read, require, runtime, sha, store, verify)
from run_mapping_independent_solar import MAX_CALLS, PHASE_CAP, SCOPE_CAPS


PREVIOUS = REG / 'run-01'
OUTPUT = REG / 'diagnostic-20261129'
SEAL_SHA = '840f0e70656ac2793193aacf728c5ae30c6bd76653a8c373df8f0f414833d601'
SCORES_SHA = '9d139a7ab048fc34f778a19e542ff2fc087bd81ca692c68b09b296c16f10bc91'
PRICE_KST = '2026-11-29'


def event_rows(path):
    from contracts.mapping_review import strict_json

    return [strict_json(line) for line in path.read_bytes().splitlines()]


def check_original():
    require(digest(PREVIOUS / 'seal.json') == SEAL_SHA and digest(PREVIOUS / 'scores.json') == SCORES_SHA,
            'original evidence SHA changed')
    seal = read(PREVIOUS / 'seal.json')
    require(seal['preregistration_sha256'] == PREREG and len(seal['files']) == 296, 'original seal mismatch')
    for name, fingerprint in seal['files'].items():
        require(digest(PREVIOUS / name) == fingerprint, f'original evidence changed: {name}')


def check_date(plan):
    cutoff = datetime.fromisoformat(plan['protocol']['preview_cutoff_kst'])
    now = datetime.now(cutoff.tzinfo)
    require(now.date().isoformat() == PRICE_KST and now < cutoff, 'current pricing date or model cutoff changed')


def prepare(plan):
    from mapping_official_settlement import SETTLEMENT_NAME, adjusted_usage
    from mapping_research_accounting import SHARED_CAP, ledger_balance
    from mapping_research_remote import PRICE_DATE, SHARED_CACHE
    from mapping_solar_study_budget import APPROVED_CAP, LIMIT, OUT, PUBLISHED_RATES, RATES, bound, read_response, request_sha
    from run_mapping_single_document import build_job

    check_date(plan)
    check_original()
    require(not OUTPUT.exists(), 'diagnostic already started; no automatic retry')
    current = {k: ledger_balance(p.read_bytes()) for k, p in ledger_paths().items()}
    adjusted_usage(ledger_paths()['shared'].read_bytes(), read(ROOT / STUDY / SETTLEMENT_NAME))
    previous, previous_ids = ledger_balance((PREVIOUS / 'solar/billing.jsonl').read_bytes())
    historical = current['study'][1] | current['shared'][1]
    require(previous == Decimal('0.0168517602') and len(previous_ids) == 88 and not (previous_ids & historical),
            'original reservations differ')
    trace = {r['request_sha256']: r for r in event_rows(PREVIOUS / 'solar/request-trace.jsonl') if r['state'] == 'RECEIVED'}
    require(trace.keys() == previous_ids, 'original trace does not cover billed responses')
    frozen = read(PREVIOUS / 'direct-allowlist.json')
    models = plan['protocol']['request_stage_order']
    for name in models:
        prices = plan['billing']['rates_per_million_in_cached_out'][name]
        require(tuple(map(Decimal, prices['console'])) == PUBLISHED_RATES[name], 'official published rate mismatch')
        require(tuple(map(Decimal, prices['reserve'])) == RATES[models[1] if name == models[0] else name],
                'reservation rate mismatch')
    allowed = {r['request_sha256']: r for r in frozen['requests']}
    require(frozen['preregistration_sha256'] == PREREG and len(allowed) == len(frozen['requests']) == 300,
            'mismatched frozen request list')
    jobs, gross, calls = [], Counter(), Counter()
    for index, subject in enumerate(s for split in SPLITS for s in plan['scope'][f'{split}_order']):
        source = subject['csv_sha256']
        group = 'risk' if index < 20 else 'holdout-' + subject['entity']
        rows = read(PREVIOUS / 'local' / f'{index:03}.json')['rows']
        for name in models:
            job = build_job(rows, list(range(len(rows))), source, name)
            wire = job[2]
            request = request_sha(ENDPOINT, wire)
            bytes_proxy, out_limit, reserve = bound(ENDPOINT, wire)
            require(bytes_proxy <= 24512 and out_limit == 650 and allowed.get(request) == {
                'request_sha256': request, 'source_sha256': source, 'model': name, 'reserve_usd': str(reserve)},
                    'request exceeds frozen approval')
            existing = None
            old_id = sha({'endpoint': ENDPOINT, 'payload': wire, 'priced_at': PRICE_DATE})
            if request in trace:
                before = trace[request]
                existing = read_response(PREVIOUS / 'solar' / f'{request}.json', request)
                require(before['source_sha256'] == source and before['body_sha256'] == sha(existing)
                        and before['model'] == before['reply_model'] == existing.get('model') == name,
                        'cache source, wire or version mismatch')
            else:
                require(request not in historical and old_id not in historical and not any(path.exists() for path in (
                    OUT / f'{request}.json', ROOT / STUDY / f'{request}.json', SHARED_CACHE / f'{old_id}.json',
                    ledger_paths()['shared'].parent / f'{old_id}.json')), 'unreconciled prior request or unattested cache')
            gross[group] += reserve
            calls[group] += 1
            jobs.append((index, group, job, allowed[request], existing))
    require(len({item[3]['request_sha256'] for item in jobs}) == 300 and calls == MAX_CALLS and
            all(gross[k] <= SCOPE_CAPS[k] for k in MAX_CALLS) and sum(gross.values()) <= PHASE_CAP,
            'scope or gross cap exceeded')
    missing = [Decimal(approved['reserve_usd']) for _, _, _, approved, old in jobs if old is None]
    new_max = sum(missing)
    combined = sum(x[0] for x in current.values()) + previous
    require(len(missing) == 212 and APPROVED_CAP == SHARED_CAP == Decimal('20.00') and LIMIT == Decimal('3.00')
            and combined + new_max <= SHARED_CAP and current['study'][0] + previous + new_max <= LIMIT,
            'shared or study maximum exceeded')
    return jobs, combined, new_max, gross


def collect(plan, archive):
    from contracts.mapping_review import decode_mapping
    from mapping_research_remote import SHARED_CACHE, RejectRedirect, load_local_key, lock_paid_cache
    from mapping_solar_study_budget import StudyTransport, append, ledger_state

    with lock_paid_cache(ledger_paths()['shared'].parent), lock_paid_cache(SHARED_CACHE):
        plan, _, _ = verify(archive)
        jobs, combined, new_max, gross = prepare(plan)
        require(load_local_key(ROOT), 'local credential unavailable')
        OUTPUT.mkdir()
        ledger = OUTPUT / 'billing.jsonl'
        ledger.touch(exist_ok=False)
        store(OUTPUT / 'execution.json', {'preregistration_sha256': PREREG, 'original_seal_sha256': SEAL_SHA,
              'runner_sha256': digest(Path(__file__)), 'pricing_checked_on_kst': PRICE_KST, 'requests_max': 212,
              'gross_with_cache_usd': str(sum(gross.values())), 'new_reservation_max_usd': str(new_max),
              'previous_guard_usd': str(combined)})
        client = StudyTransport(ledger, combined, os.environ.pop('UPSTAGE_API_KEY'), build_opener(RejectRedirect()))
        sent, cached, reserved, stop = 0, 0, Decimal(0), None
        start = perf_counter()
        print(f'PREFLIGHT existing=88 fresh=212 new_reservation_max_usd={new_max} cumulative_guard_usd={combined}', flush=True)
        for pos, (index, group, job, approved, old) in enumerate(jobs, 1):
            source, (name, _), wire, fields, vocabulary = job
            entry = {'request': approved, 'index': index, 'group': group}
            try:
                started = perf_counter()
                if old is None:
                    check_date(plan)
                    amount = Decimal(approved['reserve_usd'])
                    require(sent < 212 and reserved + amount <= new_max, 'diagnostic budget exhausted')
                    reserved += amount
                    sent += 1
                    append(OUTPUT / 'trace.jsonl', entry | {'state': 'ATTEMPT', 'elapsed_s': perf_counter()-start})
                    body = client.call(ENDPOINT, wire, approved, stage='final')
                else:
                    cached += 1
                    body = old
                require(body.get('model') == name, 'provider changed model version')
                decoded = decode_mapping(body, ENDPOINT, fields, vocabulary, keyed=True)
                store(OUTPUT / f'{index:03}-{name}-claims.json', entry | {
                    'mode': 'exact_cache' if old is not None else 'live', 'ms': (perf_counter()-started)*1000,
                    'body_sha256': sha(body), 'raw': decoded.concepts, 'values': decoded.values,
                    'issues': dict(decoded.issues), 'fatal': decoded.fatal})
            except (OSError, ValueError) as error:
                stop = type(error).__name__ if isinstance(error, OSError) else str(error)
                append(OUTPUT / 'trace.jsonl', entry | {'state': 'STOP', 'reason': stop})
                break
            spent = ledger_state(ledger)[0]
            print(f'DIAG {pos}/300 actual={sent} cache={cached} new_usd={spent} cumulative_usd={combined+spent}', flush=True)
        check_original()
        verify(archive)
        spent, booked = ledger_state(ledger)
        store(OUTPUT / 'summary.json', {'stop': stop, 'http_attempts': sent, 'cache_hits': cached,
              'reserve_sent_usd': str(reserved), 'ledger_usd': str(spent), 'reserved_events': len(booked),
              'elapsed_s': perf_counter()-start})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('check', 'collect'))
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    archive = args.archive.resolve(strict=True)
    os.environ.pop('UPSTAGE_API_KEY', None)
    plan, _, _ = verify(archive)
    runtime(archive)
    if args.action == 'check':
        _, cumulative, maximum, gross = prepare(plan)
        print('frozen requests 300; exact cache 88; fresh 212;', 'maximum', maximum, 'groups', dict(gross),
              'existing booked', cumulative)
    else:
        collect(plan, archive)


if __name__ == '__main__':
    main()

"""Apply the frozen Phase 9 v2 service through the existing guarded Solar transport."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
import os
from pathlib import Path
from time import perf_counter, process_time
from urllib.request import build_opener

from evaluate_mapping_common_v2 import service
from evaluate_mapping_independent_validation import (ENDPOINT, PREREG, REG, ROOT, STUDY, check_picks, digest,
                                                      ledger_paths, read, require, runtime, sha, store, verify)


PHASE_CAP = Decimal('1.49116000')
SCOPE_CAPS = {'risk': Decimal('.29823200'), 'holdout-bom': Decimal('.59646400'),
              'holdout-inventory': Decimal('.59646400')}
MAX_CALLS = {'risk': 60, 'holdout-bom': 120, 'holdout-inventory': 120}


def preflight(plan, output):
    from mapping_official_settlement import SETTLEMENT_NAME, adjusted_usage
    from mapping_research_accounting import SHARED_CAP, ledger_balance
    from mapping_solar_study_budget import APPROVED_CAP, LIMIT

    shared, study = (ledger_paths()[name].read_bytes() for name in ('shared', 'study'))
    adjustment = read(ROOT / STUDY / SETTLEMENT_NAME)
    shared_used = adjusted_usage(shared, adjustment)['guard_used']
    study_total, study_seen = ledger_balance(study)
    raw_shared, shared_seen = ledger_balance(shared)
    require(not (shared_seen & study_seen), 'shared/study reservation overlap')
    require(SHARED_CAP == APPROVED_CAP == Decimal('20.00') and LIMIT == Decimal('3.00'), 'existing cap mismatch')
    require(study_total + PHASE_CAP <= LIMIT and raw_shared + study_total + PHASE_CAP <= SHARED_CAP,
            'existing cumulative cap exceeded')
    cutoff = datetime.fromisoformat(plan['protocol']['preview_cutoff_kst'])
    now = datetime.now(cutoff.tzinfo)
    require(now.date().isoformat() == plan['billing']['last_public_pricing_read_kst'] and now < cutoff,
            'pricing date or preview cutoff changed')
    require(not (output / 'seal.json').exists() and not (output / 'solar').exists(), 'one-shot run already started')
    identity = read(output / 'identity.json')
    require(identity == {'preregistration_sha256': PREREG, 'runner_sha256': digest(
        ROOT / 'scripts/evaluate_mapping_independent_validation.py')}, 'local execution source changed')
    requests = read(output / 'direct-allowlist.json')
    require(requests['preregistration_sha256'] == PREREG, 'request list is outside approved scope')
    subjects = [entry for split in ('risk', 'holdout') for entry in plan['scope'][f'{split}_order']]
    allow = {(item['source_sha256'], item['model']): item for item in requests['requests']}
    models = plan['protocol']['request_stage_order']
    require(set(allow) == {(doc['csv_sha256'], model) for doc in subjects for model in models}
            and len(allow) == len(requests['requests']) == 300
            and len({item['request_sha256'] for item in allow.values()}) == 300, 'request membership mismatch')
    by_group = Counter()
    for index, doc in enumerate(subjects):
        group = 'risk' if index < 20 else 'holdout-' + doc['entity']
        record = read(output / 'local' / f'{index:03}.json')
        require(record['source_sha256'] == doc['csv_sha256'], 'saved local observation mismatch')
        reserve = sum(Decimal(allow[doc['csv_sha256'], name]['reserve_usd']) for name in models)
        require(0 < reserve <= Decimal(plan['billing']['per_document_reservation_ceiling']), 'document cap exceeded')
        by_group[group] += reserve
    require(all(0 < by_group[k] <= limit for k, limit in SCOPE_CAPS.items()) and sum(by_group.values()) <= PHASE_CAP,
            'batch cap exceeded')
    return (shared_used, study_total, shared_seen | study_seen, raw_shared, allow, subjects, by_group,
            adjustment['adjustment_sha256'])


class PhaseCache:
    def __init__(self, transport, allow, seen, output, plan):
        self.transport, self.allow, self.seen = transport, allow, seen
        self.output, self.plan = output, plan
        self.outgoing = Counter()
        self.reserved = Counter()
        self.sent = set()
        self.events = []
        self.stop = None

    def read(self, job, model, *, optional=False):
        from contracts.mapping_review import decode_mapping
        from mapping_research_remote import PRICE_DATE, SHARED_CACHE
        from mapping_solar_study_budget import OUT, append, bound, old_cache, request_sha

        source, (name, style), wire, fields, vocabulary = job
        require(source == self.source and name == wire['model'], 'request source or model mismatch')
        key = request_sha(ENDPOINT, wire)
        old_id = sha({'endpoint': ENDPOINT, 'payload': wire, 'priced_at': PRICE_DATE})
        event = {'source_sha256': source, 'model': name, 'style': style, 'request_sha256': key}

        def record(**details):
            entry = event | details
            append(self.output / 'request-trace.jsonl', entry)
            self.events.append(entry)

        if optional:
            # Historical archives have no source-attested Phase 9 records for these styles.
            record(state='OPTIONAL_CACHE_UNAVAILABLE')
            return {}
        if self.stop is not None:
            return {}
        approved = self.allow[source, name]
        _, _, reserve = bound(ENDPOINT, wire)
        require(style == 'direct' and key == approved['request_sha256'] and approved['reserve_usd'] == str(reserve),
                'request differs from SHA allowlist')
        require(len(self.sent) < 300 and key not in self.sent, 'call count or duplicate exceeded')
        require(self.outgoing[self.group] < MAX_CALLS[self.group] and
                self.reserved[self.group] + reserve <= SCOPE_CAPS[self.group] and
                sum(self.reserved.values()) + reserve <= PHASE_CAP, 'batch or phase ceiling exceeded')
        if (key in self.seen or old_id in self.seen or old_cache(ENDPOINT, wire) is not None or
                (OUT / f'{key}.json').is_file() or
                (ROOT / STUDY / f'{key}.json').is_file() or
                (ROOT / SHARED_CACHE.relative_to(SHARED_CACHE.parents[2]) / f'{old_id}.json').is_file()):
            raise ValueError('prior request has no exact source attestation; reconcile before reuse')
        cutoff = datetime.fromisoformat(self.plan['protocol']['preview_cutoff_kst'])
        require(datetime.now(cutoff.tzinfo).date().isoformat() == self.plan['billing']['last_public_pricing_read_kst'],
                'official pricing freshness changed')
        self.sent.add(key)
        self.outgoing[self.group] += 1
        self.reserved[self.group] += reserve
        record(state='ATTEMPT', reserve_usd=str(reserve))
        print(f'SOLAR {len(self.sent)}/300 {name} reserve_sum_usd={sum(self.reserved.values())}', flush=True)
        started = perf_counter()
        body = self.transport.call(ENDPOINT, wire, approved, stage='final')
        decoded = decode_mapping(body, ENDPOINT, fields, vocabulary, keyed=True)
        issues = dict(decoded.issues)
        record(state='RECEIVED', reply_model=body.get('model'), body_sha256=sha(body),
               decode_issues=issues, fatal=decoded.fatal, ms=(perf_counter()-started)*1000)
        return {} if issues or decoded.fatal else {int(field): claim for field, claim in decoded.concepts.items()}


def execute(plan, archive, output):
    from mapping_research_remote import SHARED_CACHE, RejectRedirect, load_local_key, lock_paid_cache
    from mapping_solar_study_budget import StudyTransport, ledger_state

    start, cpu = perf_counter(), process_time()
    shared_cache = ledger_paths()['shared'].parent
    with lock_paid_cache(shared_cache), lock_paid_cache(SHARED_CACHE):
        plan, _, _ = verify(archive)
        shared, study, seen, raw, allow, subjects, gates, adjustment = preflight(plan, output)
        work = output / 'solar'
        work.mkdir()
        ledger = work / 'billing.jsonl'
        ledger.touch(exist_ok=False)
        (work / 'request-trace.jsonl').touch(exist_ok=False)
        store(work / 'authorization.json', {'preregistration_sha256': PREREG, 'ceiling_usd': str(PHASE_CAP),
              'http_max': 300, 'scope_ceiling_usd': {k: str(v) for k, v in gates.items()},
              'basis': 'user approval 2026-11-28; Risk BOM/inventory 20, Holdout BOM/inventory 80',
              'allowlist_file_sha256': digest(output / 'direct-allowlist.json'), 'runner_sha256': digest(Path(__file__)),
              'pricing_checked_on_kst': plan['billing']['last_public_pricing_read_kst'],
              'settlement_sha256': adjustment, 'previous_accounted_usd': str(raw + study),
              'previous_adjusted_usd': str(shared + study)})
        print(f'SOLAR PREFLIGHT 300 wires frozen, exact total USD {sum(gates.values())}; prior guard USD {raw+study}', flush=True)
        require(load_local_key(ROOT), 'local Upstage key unavailable')
        transport = StudyTransport(ledger, raw + study, os.environ.pop('UPSTAGE_API_KEY'), build_opener(RejectRedirect()))
        cache = PhaseCache(transport, allow, seen, work, plan)
        elapsed = []
        order = sorted(range(len(subjects)), key=lambda i: (0 if i < 20 else 1, subjects[i]['entity'] if i >= 20 else '', i))
        for index in order:
            row = read(output / 'local' / f'{index:03}.json')
            source = row['source_sha256']
            cache.source, cache.group = source, 'risk' if index < 20 else 'holdout-' + subjects[index]['entity']
            begin = perf_counter()
            before = len(cache.sent)
            data = {'source_sha256': source, 'predictions': None, 'events': [], 'views': []}
            if cache.stop is None or not row['targets']:
                try:
                    result, events, views = service(row['rows'], row['exact'], row['local'], row['neural'], row['scores'],
                                                    row['targets'], cache)
                    check_picks(result, row['rows'], row['exact'])
                    data.update(predictions=result, events=events, views=views, state='DONE')
                except (OSError, ValueError) as exc:
                    cache.stop = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
                    data.update(predictions=row['local'], state='FAILED_LOCAL_FALLBACK')
            else:
                data.update(predictions=row['local'], state='NOT_RUN_LOCAL_FALLBACK')
            delta = (perf_counter()-begin)*1000
            elapsed.append(delta)
            store(work / f'{index:03}.json', data | {'sent': len(cache.sent)-before, 'solar_ms': delta})
            spent, _ = ledger_state(ledger)
            print(f'SOLAR DOC {len(elapsed)}/100 {data["state"]} sent={len(cache.sent)} accounted_usd={spent}', flush=True)
        verify(archive)
        spent, requested = ledger_state(ledger)
        store(work / 'summary.json', {'stop': cache.stop, 'http_attempts': len(cache.sent), 'reserved_events': len(requested),
              'maximum_gross_usd': str(sum(cache.reserved.values())), 'run_accounted_usd': str(spent),
              'cpu_seconds': process_time()-cpu, 'duration_seconds': perf_counter()-start})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    archive, output = args.archive.resolve(strict=True), args.output.resolve(strict=True)
    require(output.parent == REG, 'incorrect output directory')
    os.environ.pop('UPSTAGE_API_KEY', None)
    plan, _, _ = verify(archive)
    runtime(archive)
    execute(plan, archive, output)


if __name__ == '__main__':
    main()

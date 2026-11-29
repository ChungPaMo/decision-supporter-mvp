"""Cost and cache isolation for the explicitly scoped synthetic Solar study."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import os
from pathlib import Path
from threading import Lock
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from contracts.mapping_review import strict_json
from mapping_official_settlement import adjusted_usage, SETTLEMENT_NAME
from mapping_research_accounting import PHASE8_SHA, STUDY_DIRECTORY, ledger_balance
from mapping_research_data import canonical, sha
from mapping_research_remote import (APPROVED_CAP, ENDPOINT, MILLION, PRICE_DATE, SHARED_CACHE,
                                     VAT, RejectRedirect, load_local_key, lock_paid_cache)
from mapping_solar_phase8_sync import inspect_snapshot


OUT = Path('.artifacts/mapping-research') / STUDY_DIRECTORY
LATEST_RECONCILED_SHARED = PHASE8_SHA
TRANSFER_DIRECTORY = OUT / 'main-pc-phase8'
LIMIT = Decimal('3.00')
FINAL_RESERVE = Decimal('2.00')
VERIFIED_PRICING_DATE = '2026-11-27'
MINI, PRO, PREVIEW = 'solar-mini4-260922', 'solar-pro4-260806', 'solar-mini-4-5-preview'
EMBED = ('solar-embedding-2-query', 'solar-embedding-2-passage')
RATES = {
    MINI: (Decimal('.10'), Decimal('.01'), Decimal('.40')),
    PRO: (Decimal('.30'), Decimal('.06'), Decimal('1.20')),
    PREVIEW: (Decimal('.01'), Decimal('.001'), Decimal('.04')),
    **{model: (Decimal('.02'), Decimal('.02'), Decimal(0)) for model in EMBED},
}
PUBLISHED_RATES = RATES | {
    MINI: (Decimal('.05'), Decimal('.005'), Decimal('.20')),
    PRO: (Decimal('.15'), Decimal('.03'), Decimal('.60')),
}


def read_json(path):
    return strict_json(path.read_bytes())


def store_new(path, value):
    with path.open('xb') as stream:
        stream.write(canonical(value) + b'\n')
        stream.flush()
        os.fsync(stream.fileno())


def request_sha(endpoint, wire):
    return sha({'endpoint':endpoint, 'payload':wire})


def bound(endpoint, wire):
    model = wire['model']
    inputs = len(canonical(wire)) + 512
    if endpoint == '/chat/completions' and model in (MINI, PRO, PREVIEW):
        output = wire['max_tokens']
        if type(output) is not int or not 0 < output <= 1250 or inputs > 24512:
            raise ValueError('Chat request exceeds the frozen input or output envelope')
    elif endpoint == '/embeddings' and model in EMBED:
        output = 0
        values = wire['input']
        if (set(wire) != {'model', 'input'} or not isinstance(values, list) or
            not 0 < len(values) <= 100 or inputs > 24512 or any(
            not isinstance(value, str) or len(value.encode('utf-8')) > 7500 for value in values
        )):
            raise ValueError('Embedding request exceeds the frozen text envelope')
    else:
        raise ValueError('Endpoint or model is outside the synthetic Solar study')
    rate_input, _, rate_output = RATES[model]
    # Reserve the undiscounted Mini list price for Preview and assume zero cache hits.
    if model == PREVIEW:
        rate_input, _, rate_output = RATES[MINI]
    return inputs, output, VAT * (rate_input * inputs + rate_output * output) / MILLION


def usage_cost(body, endpoint, model, rates=RATES):
    usage = body.get('usage')
    if not isinstance(usage, dict):
        return None
    inputs = usage.get('prompt_tokens', usage.get('input_tokens'))
    outputs = usage.get('completion_tokens', usage.get('output_tokens', 0 if endpoint == '/embeddings' else None))
    detail = usage.get('prompt_tokens_details', usage.get('input_tokens_details')) or {}
    if not isinstance(detail, dict):
        return None
    cached = detail.get('cached_tokens', 0)
    if (any(type(n) is not int or n < 0 for n in (inputs, cached, outputs)) or
        cached > inputs or (endpoint == '/embeddings' and (cached or outputs)) or
        usage.get('total_tokens', inputs + outputs) != inputs + outputs):
        return None
    input_rate, cache_rate, output_rate = rates[model]
    measured = VAT * (input_rate * (inputs - cached) + cache_rate * cached + output_rate * outputs) / MILLION
    return inputs, cached, outputs, measured


def old_cache(endpoint, wire, synchronized=None):
    old_id = sha({'endpoint':endpoint, 'payload':wire, 'priced_at':PRICE_DATE})
    for directory in (SHARED_CACHE, synchronized):
        if directory is not None and (path := directory / (old_id + '.json')).is_file():
            return read_response(path, old_id)
    return None


def read_response(path, digest):
    item = read_json(path)
    if item['request_sha256'] != digest or item['body_sha256'] != sha(item['body']):
        raise ValueError('Response cache digest mismatch')
    return item['body']


def ledger_state(path):
    return ledger_balance(path.read_bytes() if path.exists() else b'')


def preflight(plan, shared_digest, shared_total, study_total):
    if shared_digest != LATEST_RECONCILED_SHARED or plan['shared_ledger_sha256'] != shared_digest:
        raise ValueError('MAIN_PC_LEDGER_VERSION_MISMATCH')
    stage_cap = LIMIT if plan['stage'] == 'final' else LIMIT - FINAL_RESERVE
    maximum = Decimal(plan['maximum_uncached_usd'])
    if not maximum.is_finite() or maximum < 0 or study_total + maximum > stage_cap:
        raise ValueError('STUDY_STAGE_CAP_EXCEEDED')
    if shared_total + study_total + maximum > APPROVED_CAP:
        raise ValueError('EXISTING_SHARED_CAP_EXCEEDED')


def shared_budget(snapshot, output=OUT):
    path = output / SETTLEMENT_NAME
    if not path.is_file():
        return snapshot.total, None
    record = read_json(path)
    return adjusted_usage(snapshot.raw,record)['guard_used'], record['adjustment_sha256']


def append(path, row):
    with path.open('ab') as stream:
        stream.write(canonical(row) + b'\n')
        stream.flush()
        os.fsync(stream.fileno())


class StudyTransport:
    def __init__(self, ledger, shared_total, key, opener, snapshot=None):
        self.ledger, self.shared_total, self.key, self.opener = ledger, shared_total, key, opener
        self.snapshot = snapshot
        self.accounting_lock = Lock()

    def call(self, endpoint, wire, approved, *, stage):
        digest = request_sha(endpoint, wire)
        model = wire['model']
        inputs_max, outputs_max, reserve = bound(endpoint, wire)
        if digest != approved['request_sha256'] or reserve != Decimal(approved['reserve_usd']):
            raise ValueError('Wire differs from frozen request')
        if (old := old_cache(endpoint, wire, self.snapshot.cache if self.snapshot else None)) is not None:
            return old
        cache = self.ledger.parent / (digest + '.json')
        if cache.is_file():
            return read_response(cache, digest)
        old_id = sha({'endpoint':endpoint, 'payload':wire, 'priced_at':PRICE_DATE})
        cap = LIMIT if stage == 'final' else LIMIT - FINAL_RESERVE
        now = datetime.now(timezone.utc)
        meta = {'request_sha256':digest, 'utc':now.isoformat(), 'endpoint':endpoint, 'model':model,
                'usd_per_million':list(map(str, RATES[model])), 'vat_multiplier':str(VAT),
                'published_usd_per_million':list(map(str, PUBLISHED_RATES[model])),
                'reserve_usd':str(reserve), 'input_tokens_max_proxy':inputs_max, 'output_tokens_max':outputs_max}
        with self.accounting_lock:
            spent, requested = ledger_state(self.ledger)
            shared_requests = (ledger_balance(self.snapshot.raw)[1] if self.snapshot else
                               ledger_state(SHARED_CACHE / 'billing.jsonl')[1])
            if digest in requested or old_id in shared_requests:
                raise ValueError('Existing unresolved reservation requires reconciliation before retry')
            if spent + reserve > cap or self.shared_total + spent + reserve > APPROVED_CAP:
                raise ValueError('Request exceeds active ceiling')
            append(self.ledger, meta | {'state':'RESERVED', 'cost_delta_usd':str(reserve)})
        started = perf_counter()
        try:
            request = Request(ENDPOINT + endpoint, data=canonical(wire), method='POST',
                              headers={'Content-Type':'application/json', 'Authorization':'Bearer ' + self.key})
            with self.opener.open(request, timeout=60) as response:
                received = response.read(4_000_001)
            if len(received) > 4_000_000:
                raise ValueError('Oversized provider response')
            body = strict_json(received)
            if not isinstance(body, dict):
                raise ValueError('Unexpected provider object')
            reply_model = body.get('model')
            aliases = {MINI:'solar-mini-4-260922', PRO:'solar-pro-4-260806'}
            if reply_model not in (model, aliases.get(model, model)):
                raise ValueError('Unverified response model')
        except (OSError, ValueError) as error:
            with self.accounting_lock:
                append(self.ledger, meta | {'state':'FAILED', 'error':type(error).__name__,
                                            'http_status':error.code if isinstance(error, HTTPError) else None,
                                            'ms':(perf_counter()-started)*1000})
            raise ValueError('Provider failed; reservation retained') from None
        measured = usage_cost(body, endpoint, model)
        verified = (measured is not None and measured[0] <= inputs_max and
                    measured[2] <= outputs_max and measured[3] <= reserve)
        published = usage_cost(body, endpoint, model, PUBLISHED_RATES)
        fields = {'input_tokens':None, 'cached_tokens':None, 'output_tokens':None, 'calculated_usd':None,
                  'published_rate_estimate_usd':None}
        if measured is not None:
            fields = dict(zip(fields, (*measured[:3], str(measured[3]), str(published[3])), strict=True))
        with self.accounting_lock:
            append(self.ledger, meta | fields | {'state':'RECEIVED', 'provider_id':body.get('id'),
                   'usage_verified':verified, 'ms':(perf_counter()-started)*1000,
                   'cost_delta_usd':str(measured[3]-reserve if verified else max(Decimal(0), measured[3]-reserve) if measured else 0)})
            if verified:
                store_new(cache, {'request_sha256':digest, 'body_sha256':sha(body), 'body':body})
        if not verified:
            raise ValueError('Usage is missing or exceeds its verified envelope; stop and reconcile')
        return body


@contextmanager
def paid_transport(plan, output=OUT, source=None):
    with lock_paid_cache(SHARED_CACHE):
        audit = output / 'study-billing.jsonl'
        snapshot = inspect_snapshot(SHARED_CACHE, snapshot_path(source))
        shared_used, basis = shared_budget(snapshot,output)
        if (plan.get('settlement_sha256') != basis or plan.get('guard_shared_used_usd') != str(shared_used) or
            (plan['stage'] == 'final' and basis is None)):
            raise ValueError('Official settlement differs from frozen plan')
        preflight(plan, sha256(snapshot.raw).hexdigest(), shared_used, ledger_state(audit)[0])
        kst = timezone(timedelta(hours=9))
        if plan['pricing_verified_on'] != VERIFIED_PRICING_DATE or datetime.now(kst).date().isoformat() != VERIFIED_PRICING_DATE:
            raise ValueError('PRICING_DATE_REQUIRES_REFRESH')
        if not load_local_key():
            raise ValueError('Approved local credential is unavailable')
        yield StudyTransport(audit, shared_used, os.environ['UPSTAGE_API_KEY'], build_opener(RejectRedirect()), snapshot)


def snapshot_path(source=None):
    if source is not None:
        return source.resolve()
    return TRANSFER_DIRECTORY.resolve() if TRANSFER_DIRECTORY.is_dir() else SHARED_CACHE

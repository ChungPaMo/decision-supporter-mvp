"""Validate original Phase 8 bytes and response files without writing either ledger."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import re

from contracts.mapping_review import strict_json
from mapping_research_accounting import PHASE8_SHA, PHASE8_EVENTS, PRE_PHASE8_SHA, ledger_balance
from mapping_research_data import sha


PRIOR_EVENTS = PHASE8_EVENTS - 60
EXPECTED_MODELS = Counter({'solar-mini4-260922':10, 'solar-pro4-260806':10, 'solar-mini-4-5-preview':10})
EXPECTED_DELTA = Decimal('0.01385329')


@dataclass(frozen=True)
class Phase8Snapshot:
    cache: Path
    raw: bytes
    delta: tuple
    total: Decimal


def inspect_snapshot(local, source, *, previous_sha=PRE_PHASE8_SHA, current_sha=PHASE8_SHA):
    """Check every restored Phase 8 response against both original ledgers."""
    old = (local / 'billing.jsonl').read_bytes()
    incoming = source / 'billing.jsonl'
    if not incoming.is_file():
        raise ValueError('MAIN_PC_PHASE8_LEDGER_MISSING')
    raw = incoming.read_bytes()
    if sha256(raw).hexdigest() != current_sha:
        raise ValueError('MAIN_PC_LEDGER_VERSION_MISMATCH')
    local_sha = sha256(old).hexdigest()
    if local_sha not in (previous_sha, current_sha):
        raise ValueError('LOCAL_LEDGER_REQUIRES_RECONCILIATION')
    lines = raw.splitlines(keepends=True)
    if len(lines) != PHASE8_EVENTS:
        raise ValueError('Unexpected Phase 8 event count')
    prefix = b''.join(lines[:PRIOR_EVENTS])
    if sha256(prefix).hexdigest() != previous_sha or (local_sha == previous_sha and prefix != old):
        raise ValueError('Phase 8 ledger is not a byte-for-byte append')
    before, seen = ledger_balance(prefix)
    total, _ = ledger_balance(raw)
    if total - before != EXPECTED_DELTA:
        raise ValueError('Unexpected Phase 8 cumulative amount')
    by_request = defaultdict(list)
    for line in lines[PRIOR_EVENTS:]:
        row = strict_json(line)
        by_request[row['request_sha256']].append(row)
    if len(by_request) != 30 or seen.intersection(by_request):
        raise ValueError('Duplicate or missing Phase 8 request')
    records, response_ids = [], set()
    for key in sorted(by_request):
        events = by_request[key]
        if not re.fullmatch(r'[0-9a-f]{64}',key) or [e['state'] for e in events] != ['RESERVED','RECEIVED']:
            raise ValueError('Invalid Phase 8 reservation and settlement')
        reserve, received = events
        model = reserve['model']
        actual = Decimal(received['calculated_cost_usd'])
        reserved = Decimal(reserve['cost_delta_usd'])
        if (received['model'] != model or reserve['endpoint'] != '/chat/completions' or
            received['endpoint'] != reserve['endpoint'] or not 0 <= actual <= reserved or
            reserved + Decimal(received['cost_delta_usd']) != actual):
            raise ValueError('Phase 8 reservation does not settle to its recorded usage')
        path = source / (key + '.json')
        if not path.is_file():
            raise ValueError('MAIN_PC_PHASE8_RESPONSE_CACHE_INCOMPLETE')
        item = strict_json(path.read_bytes())
        body = item['body']
        response_id = body.get('id')
        if (item['request_sha256'] != key or item['body_sha256'] != sha(body) or
            body.get('model') != model or body.get('usage') != received.get('usage') or
            not isinstance(response_id, str) or not response_id or response_id in response_ids):
            raise ValueError('Phase 8 response integrity or uniqueness failed')
        response_ids.add(response_id)
        records.append({'request_sha256':key,'model':model,'response_id':response_id,
                        'body_sha256':item['body_sha256'],'reserved_usd':str(reserved),'settled_usd':str(actual)})
    if Counter(row['model'] for row in records) != EXPECTED_MODELS:
        raise ValueError('Unexpected Phase 8 model distribution')
    for row in (strict_json(line) for line in prefix.splitlines()):
        if row['state'] != 'RECEIVED':
            continue
        path = local / (row['request_sha256'] + '.json')
        if not path.is_file():
            raise ValueError('Previous response cache is incomplete')
        old_body = strict_json(path.read_bytes())['body']
        if old_body.get('id') in response_ids:
            raise ValueError('Phase 8 response ID already occurs in the previous cache')
    return Phase8Snapshot(source,raw,tuple(records),total)

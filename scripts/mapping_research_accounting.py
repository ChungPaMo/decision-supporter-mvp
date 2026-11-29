"""Approved research ceilings and shared accounting for separate ledgers."""
from decimal import Decimal
from hashlib import sha256

from contracts.mapping_review import strict_json


SHARED_CAP = Decimal('20.00')
LEGACY_CAP = Decimal('10.00')
STUDY_DIRECTORY = 'solar-mapping-study-20261126'
PRE_PHASE8_SHA = '447e500d6e5eb90b12e72d90dbde28fed477f0960b16288010d621a3dd975ad9'
PHASE8_SHA = '868ab95fcb3f5f62d94110791b13a9641ec36d55db006d07451b751ed454e179'
PHASE8_EVENTS = 4238


def has_verified_phase8_prefix(raw):
    prefix = b''.join(raw.splitlines(keepends=True)[:PHASE8_EVENTS])
    return sha256(prefix).hexdigest() == PHASE8_SHA


def ledger_balance(raw):
    entries = {}
    closed = set()
    for line in raw.splitlines():
        event = strict_json(line)
        key, state = event['request_sha256'], event['state']
        delta = Decimal(event.get('cost_delta_usd', '0'))
        if not delta.is_finite():
            raise ValueError('Invalid ledger amount')
        if state == 'RESERVED' and key not in entries and delta > 0:
            entries[key] = delta
        elif (state in ('RECEIVED','FAILED') and key in entries and key not in closed and
              entries[key] + delta >= 0 and (state != 'FAILED' or delta == 0)):
            entries[key] += delta
            closed.add(key)
        else:
            raise ValueError('Invalid reservation or settlement')
    return sum(entries.values(), Decimal(0)), set(entries)


def study_ledger(cache):
    return cache.parent / STUDY_DIRECTORY / 'study-billing.jsonl'

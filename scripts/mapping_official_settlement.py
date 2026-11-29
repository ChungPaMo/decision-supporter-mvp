"""Verified official CSV watermark and accounting for later usage or open exposure."""
from csv import DictReader
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import json

from contracts.mapping_review import strict_json
from mapping_research_accounting import PHASE8_EVENTS, PHASE8_SHA, SHARED_CAP, STUDY_DIRECTORY, ledger_balance


CSV_SHA = '3a8c38c454fe2e3a475cb301caad05e97f4767eda9a76a03a463e29c69e283a3'
VAT = Decimal('1.10')
SETTLEMENT_NAME = 'official-usage-adjustment-20261126.json'
START, THROUGH = '2026-11-01','2026-11-26'
OFFICIAL = Decimal('1.66043516')


def settlement_path(cache):
    return cache.parent / STUDY_DIRECTORY / SETTLEMENT_NAME


def fingerprint(record):
    wire = json.dumps(record,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    return sha256(wire).hexdigest()


def frozen_prefix(raw):
    lines = raw.splitlines(keepends=True)
    prefix = b''.join(lines[:PHASE8_EVENTS])
    if sha256(prefix).hexdigest() != PHASE8_SHA:
        raise ValueError('Official settlement historical ledger watermark mismatch')
    return prefix, b''.join(lines[PHASE8_EVENTS:])


def adjustment_fields(raw):
    prefix, _ = frozen_prefix(raw)
    raw_total, seen = ledger_balance(prefix)
    usage = sum((Decimal(row['calculated_cost_usd'])
                 for row in map(strict_json,prefix.splitlines())
                 if row['state']=='RECEIVED' and row.get('calculated_cost_usd') is not None),Decimal(0))
    pending = raw_total-usage
    return {'supplier_csv_sha256':CSV_SHA,'usage_from':START,'usage_through':THROUGH,
            'official_item_cost_usd':str(OFFICIAL),'official_vat_equivalent_usd':str(OFFICIAL*VAT),
            'official_headroom_usd':str(SHARED_CAP-OFFICIAL*VAT),
            'historical_ledger_sha256':PHASE8_SHA,'historical_requests':len(seen),
            'historical_book_total_usd':str(raw_total),
            'historical_usage_estimate_replaced_usd':str(usage),
            'historical_unattributed_reserve_usd':str(pending),
            'reserve_attribution':'NO_REQUEST_LEVEL_KEY_OR_DATE',
            'scope':'OFFICIAL_EXPORT_ONE_KEY_AND_FIXED_LEGACY_LEDGER_CHECKPOINT'}


def create_adjustment(csv_bytes, raw):
    if sha256(csv_bytes).hexdigest() != CSV_SHA:
        raise ValueError('Official usage CSV digest mismatch')
    rows = list(DictReader(StringIO(csv_bytes.decode('utf-8-sig'))))
    if (len(rows)!=16 or len({row['api_key_id'] for row in rows if row['api_key_id']})!=1 or
        any(not row['api_key_id'] or not START<=row['date']<=THROUGH for row in rows) or
        sum((Decimal(row['item_cost']) for row in rows),Decimal(0))!=OFFICIAL):
        raise ValueError('Official usage CSV coverage mismatch')
    fields = adjustment_fields(raw)
    return fields | {'adjustment_sha256':fingerprint(fields)}


def adjusted_usage(raw, adjustment):
    fields = adjustment_fields(raw)
    if adjustment != fields | {'adjustment_sha256':fingerprint(fields)}:
        raise ValueError('Official usage adjustment was changed')
    _, later = frozen_prefix(raw)
    ledger_balance(raw)
    post_watermark = ledger_balance(later)[0]
    official = Decimal(fields['official_vat_equivalent_usd'])
    unverified = Decimal(fields['historical_unattributed_reserve_usd'])
    # The unresolved booking is safety exposure only. It is never added to actual usage
    # or to the current experiment's USD 3.00 budget.
    return {'official':official,'unattributed_legacy_hold':unverified,'post_watermark_shared':post_watermark,
            'guard_used':official+unverified+post_watermark}


def study_exposure(raw):
    ledger_balance(raw)
    verified, estimate = Decimal(0), Decimal(0)
    for row in map(strict_json,raw.splitlines()):
        if row['state']=='RECEIVED' and row.get('usage_verified') is True:
            verified += Decimal(row['calculated_usd'])
            estimate += Decimal(row.get('published_rate_estimate_usd') or row['calculated_usd'])
    total = ledger_balance(raw)[0]
    return {'measured_calculation_usd':verified,'published_rate_estimate_usd':estimate,
            'open_or_unverified_reservation_usd':total-verified,'study_guard_total_usd':total}

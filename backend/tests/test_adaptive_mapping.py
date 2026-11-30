from base64 import urlsafe_b64encode
from hashlib import sha256
from hmac import new as hmac_new
import json

import pytest

from app.errors import ApiError
from app.ingest.adaptive_identity import AUDIENCE, verify_assertion
from app.ingest.adaptive_mapping import HISTORY_METHOD, SIMILAR_METHOD, identity, reconcile, schema_profile
from app.ingest.mapping import UNMAP_FIELD
from app.ingest.parsing import parse_file
from contracts.interfaces.ingestion import ColumnSuggestion, MappingCandidate, MappingReply, MappingSheetReply


def test_assertion_requires_signed_active_organization_and_explicit_roles():
    key = b'a' * 32
    payload = {'aud': AUDIENCE, 'org': 'org-A', 'sub': 'planner01', 'roles': ['MEMBER', 'APPROVER'], 'iat': 10, 'exp': 30}
    encoded = urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip('=')
    signature = hmac_new(key, ('chungpamo-v1.' + encoded).encode(), sha256).hexdigest()
    actor = verify_assertion(encoded + '.' + signature, key, 20)
    assert actor.organization == 'org-A'
    actor.require('APPROVER')
    with pytest.raises(ApiError, match='authorized role'):
        actor.require('MANAGER')
    with pytest.raises(ApiError, match='verified organization'):
        verify_assertion(encoded + '.' + signature, key, 30)
    forged = urlsafe_b64encode(json.dumps({**payload, 'org': 'org-B'}).encode()).decode().rstrip('=')
    with pytest.raises(ApiError, match='verified organization'):
        verify_assertion(forged + '.' + signature, key, 20)


def sheet(text):
    return parse_file('synthetic.csv', text.encode()).sheets[0]


def reply(source, *, trusted=False):
    columns = [ColumnSuggestion(col=h.col, source_column=h.display, unresolved_reasons=[], suggestions=[])
               for h in source.header]
    columns[0].suggestions = [MappingCandidate(target_field='safety_stock_qty',
        method='STANDARD_EXACT' if trusted else 'FUZZY', evidence=[])]
    return MappingReply(dataset_id='TISSUE-LEGACY', entity='product', source_sha256='a' * 64,
        master_scope=None, master_digest=None, target_fields={'product_id':True,'product_name':True,'base_unit':True},
        sheets=[MappingSheetReply(sheet='CSV', status='HOLD', existing_mapping={'product_name':2,'base_unit':3},
                                 suggestions=columns, holds=[])])


def entry(source, *, marker='a', field='product_id'):
    profile = schema_profile('product', source)
    return {'fingerprint': identity(profile), 'source_sha256': marker * 64, 'evidence':
           {'profile': profile, 'final_columns': [[0, field]], 'rejected_candidates': [[0, 'safety_stock_qty']],
            'excluded_positions': [], 'confirmed_corrections': [[0, field]]}}


def test_rows_and_filename_are_not_part_of_schema_identity_and_exact_memory_is_still_a_suggestion():
    a = sheet('Internal SKU,Item title,Unit\nPR-001,One,EA\n')
    b = sheet('Internal SKU,Item title,Unit\nPR-002,Two,EA\nPR-003,Three,EA\n')
    assert schema_profile('product', a) == schema_profile('product', b)
    mapped, complete = reconcile(reply(b), b, [entry(a)], {})
    assert complete and mapped.sheets[0].suggestions[0].suggestions[0].method == HISTORY_METHOD
    assert mapped.sheets[0].suggestions[0].suggestions[0].target_field == 'product_id'
    assert mapped.sheets[0].existing_mapping == {'product_name':2,'base_unit':3}
    assert mapped.approval_required and not mapped.auto_approve and not mapped.persisted


def test_conflicting_or_manual_current_evidence_is_not_replaced():
    source = sheet('Internal SKU,Item title,Unit\nPR-001,One,EA\n')
    strong = reply(source, trusted=True)
    assert reconcile(strong, source, [entry(source)], {}) == (strong, False)
    excluded = entry(source)
    excluded['evidence'].update(final_columns=[], excluded_positions=[0])
    assert reconcile(strong, source, [excluded], {}) == (strong, False)
    baseline = reply(source)
    assert reconcile(baseline, source, [entry(source), entry(source, marker='b', field='product_type')], {}) == (baseline, False)
    masked, hit = reconcile(baseline, source, [entry(source)], {'product_id':UNMAP_FIELD})
    assert not hit and masked == baseline


def test_repeated_confirmed_aliases_remain_review_only_when_the_layout_changes():
    a = sheet('Internal SKU,Item title,Unit\nPR-001,One,EA\n')
    b = sheet('Internal SKU,New title,New unit,Description\nPR-002,Two,EA,Review\n')
    baseline = reply(b)
    assert reconcile(baseline, b, [entry(a), entry(a)], {}) == (baseline, False)
    mapped, complete = reconcile(baseline, b, [entry(a), entry(a, marker='b')], {})
    assert not complete
    assert mapped.sheets[0].suggestions[0].suggestions[0].method == SIMILAR_METHOD


def test_exact_memory_can_avoid_external_review_but_partial_memory_keeps_existing_fallback(monkeypatch):
    from types import SimpleNamespace
    from app.api import ingest_assistance

    source = sheet('Internal SKU,Item title,Unit\nPR-001,One,EA\n')
    parsed = SimpleNamespace(sheets=[source], table_selection=None)
    result = reply(source)
    calls = []

    def provider(settings, provider, parsed, entity, dataset, master, overrides, external):
        calls.append(external)
        return result

    monkeypatch.setattr(ingest_assistance, 'mapping_evidence', provider)
    for hit, expected in ((True, [False]), (False, [False, True])):
        calls.clear()
        memory = SimpleNamespace(recommend=lambda *_: (result, hit))
        assert ingest_assistance.recommend_for_request(None, None, parsed, 'product', 'TISSUE-LEGACY', None, {},
            True, memory=memory) == result
        assert calls == expected

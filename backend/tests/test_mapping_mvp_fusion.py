"""API contract and protective routing for optional evidence fusion."""
from hashlib import sha256
from io import BytesIO
import json

import httpx
from fastapi.testclient import TestClient
from openpyxl import Workbook
import pytest

from app.api.ingest_ai import get_upstage_client
from app.config import Settings, get_settings
from app.ingest import mapping_fusion_service as fusion
from app.ingest.mapping import ENTITY_FIELDS
from app.integrations.upstage import UpstageClient
from app.main import app


DATASET = 'CHUNGPAMO-2027'
MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def inventory_workbook(quantity_header='현재고', value=25):
    book = Workbook()
    sheet = book.active
    sheet.title = 'Stock'
    sheet.append(['item_type', 'item_id', 'Stock day', quantity_header, 'unit'])
    for i in range(4):
        sheet.append(['MATERIAL', f'RM-CHECK-{i}', '2027-01-31', value, 'kg'])
    output = BytesIO()
    book.save(output)
    book.close()
    raw = output.getvalue()
    selection = {'source_sha256': sha256(raw).hexdigest(), 'sheet': 'Stock', 'header_row': 1,
                 'first_col': 1, 'last_col': 5, 'data_start_row': 2, 'data_end_row': 5}
    return raw, selection


class NoOpinionModel:
    def predict(self, rows):
        # Keep semantic uncertainty. Structural rules and provider evidence must
        # stand on their own. Distinct low scores avoid synthetic ties.
        ranks = {f: .01 + i * .002 for i, f in enumerate(ENTITY_FIELDS['inventory'])}
        ranks |= {'NON_MATCH': .9, 'TRANSFORM': .08}
        return [ranks.copy() for _ in rows], [ranks.copy() for _ in rows]


@pytest.fixture
def setup(monkeypatch):
    settings = Settings(_env_file=None, ai_mapping_fusion_enabled=True, ai_mapping_fusion_datasets=[DATASET])
    monkeypatch.setattr(fusion, 'get_model', lambda _: NoOpinionModel())
    previous = app.dependency_overrides.copy()
    with TestClient(app) as client:
        app.dependency_overrides[get_settings] = lambda: settings
        try:
            yield client, settings
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous)


def upload(client, raw, selection, *, dataset=DATASET, endpoint='mapping-suggestions', **data):
    form = {'entity': 'inventory'}
    if selection is not None:
        form['table_selection'] = json.dumps(selection)
    form.update(data)
    return client.post(f'/ingest/{endpoint}', params={'dataset_id': dataset}, data=form,
                       files={'file': ('any-file.xlsx', raw, MIME)})


def candidate(body, field, method=fusion.METHOD):
    return [s for c in body['sheets'][0]['suggestions'] for s in c['suggestions']
            if s['target_field'] == field and s['method'] == method]


def test_opt_in_adds_review_candidate_and_preserves_read_only_contract(setup):
    client, settings = setup
    raw, selection = inventory_workbook()
    reply = upload(client, raw, selection)
    assert reply.status_code == 200
    enabled = reply.json()
    settings.ai_mapping_fusion_enabled = False
    disabled = upload(client, raw, selection).json()
    assert candidate(enabled, 'as_of_date') and not candidate(disabled, 'as_of_date')
    before, after = disabled['sheets'][0], enabled['sheets'][0]
    assert (before['existing_mapping'], before['status'], before['holds']) == (
        after['existing_mapping'], after['status'], after['holds'])
    assert 'as_of_date' not in after['existing_mapping']
    assert enabled['approval_required'] and not enabled['persisted'] and not enabled['auto_approve']
    assert candidate(enabled, 'as_of_date')[0]['requires_review']
    settings.ai_mapping_fusion_enabled = True
    chosen = upload(client, raw, selection, column_overrides='{"as_of_date":"C"}').json()
    assert chosen['sheets'][0]['existing_mapping']['as_of_date'] == 3
    assert candidate(chosen, 'as_of_date', 'USER_OVERRIDE')
    classified = upload(client, raw, selection, endpoint='classified-mapping').json()
    assert classified['selection_method'] == 'USER_SELECTION'
    assert candidate(classified['mapping'], 'as_of_date')


def test_unsupported_scope_and_unavailable_model_use_same_baseline(setup, monkeypatch):
    client, settings = setup
    raw, selection = inventory_workbook()
    settings.ai_mapping_fusion_enabled = False
    baseline = upload(client, raw, selection).json()
    other = upload(client, raw, selection, dataset='TISSUE-LEGACY').json()
    no_range = upload(client, raw, None).json()
    settings.ai_mapping_fusion_enabled = True
    called = []
    monkeypatch.setattr(fusion, 'get_model', lambda _: called.append(True))
    assert upload(client, raw, selection, dataset='TISSUE-LEGACY').json() == other
    assert upload(client, raw, None).json() == no_range
    assert not called
    assert upload(client, raw, selection).json() == baseline
    assert called == [True]


def test_role_conflict_and_locale_cannot_become_fusion_candidates(setup):
    client, _ = setup
    raw, selection = inventory_workbook('Inventory equivalent cost', '1,25')
    reply = upload(client, raw, selection).json()
    request_column = reply['sheets'][0]['suggestions'][3]
    assert not any(c['method'] == fusion.METHOD for c in request_column['suggestions'])
    assert candidate(reply, 'as_of_date')


class Budget:
    def __init__(self, allowed=True):
        self.allowed = allowed
        self.reservations = []
        self.outcomes = []

    def reserve(self, request):
        self.reservations.append(request)
        return self.allowed

    def complete(self, request, usage, outcome):
        self.outcomes.append((request, usage, outcome))


def solar_setup(settings, selection, handler, budget):
    settings.ai_mapping_fusion_solar_enabled = True
    settings.ai_mapping_enabled = True
    settings.upstage_api_enabled = True
    settings.ai_external_data_allowed = True
    settings.ai_external_synthetic_sources = {DATASET: frozenset({selection['source_sha256']})}
    settings.upstage_api_key = Settings(_env_file=None, upstage_api_key='synthetic-http-test').upstage_api_key
    app.dependency_overrides[get_upstage_client] = lambda: UpstageClient(
        settings, budget, transport=httpx.MockTransport(handler))


def test_external_requires_current_dataset_exact_hash_and_opt_in(setup):
    client, settings = setup
    raw, selection = inventory_workbook('Bucket 19')
    budget, sent = Budget(), []
    solar_setup(settings, selection, sent.append, budget)
    settings.ai_external_synthetic_sources = {'TISSUE-LEGACY': frozenset({selection['source_sha256']})}
    blocked = upload(client, raw, selection, endpoint='ai-mapping-review', external_review='true').json()
    assert (blocked['status'], blocked['issue']) == ('BLOCKED', 'SOURCE_NOT_APPROVED')
    settings.ai_external_synthetic_sources = {DATASET: frozenset({selection['source_sha256']})}
    no_consent = upload(client, raw, selection, endpoint='ai-mapping-review').json()
    assert no_consent['issue'] == 'EXTERNAL_TRANSFER_NOT_APPROVED'
    assert not sent and not budget.reservations
    assert candidate(no_consent['baseline'], 'as_of_date')


@pytest.mark.parametrize(('failure', 'expected'), [
    ('timeout', 'UPSTAGE_TIMEOUT'), ('http', 'UPSTAGE_HTTP_ERROR'), ('budget', 'COST_POLICY_REQUIRED'),
    ('malformed', 'UPSTAGE_RESPONSE_FORMAT'),
])
def test_solar_failure_preserves_local_candidates_without_retry(setup, failure, expected):
    client, settings = setup
    raw, selection = inventory_workbook('Bucket 19')
    budget, sent = Budget(allowed=failure != 'budget'), []

    def provider(request):
        sent.append(request)
        if failure == 'timeout':
            raise httpx.ReadTimeout('test timeout')
        if failure == 'malformed':
            return httpx.Response(200, json={'model': fusion.SOLAR_PREVIEW, 'status': 'completed',
                'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '{"999":"HOLD"}'}]}]})
        return httpx.Response(500)

    solar_setup(settings, selection, provider, budget)
    local = upload(client, raw, selection).json()
    review = upload(client, raw, selection, endpoint='ai-mapping-review', external_review='true').json()
    assert (review['status'], review['issue']) == ('UNAVAILABLE', expected)
    assert review['baseline'] == local
    assert not review['columns'] and len(budget.reservations) == 1
    assert len(sent) == (0 if failure == 'budget' else 1)
    if sent:
        assert b'RM-CHECK-' not in sent[0].content
        assert selection['source_sha256'].encode() not in sent[0].content
        assert b'CHUNGPAMO-2027' not in sent[0].content


@pytest.mark.parametrize('endpoint', ['ai-mapping-review', 'mapping-suggestions', 'classified-mapping'])
@pytest.mark.parametrize('dataset', [DATASET, 'UPLOAD-' + 'A' * 32])
def test_distinct_review_evidence_is_fused_and_remains_manual(setup, endpoint, dataset):
    client, settings = setup
    raw, selection = inventory_workbook('Bucket 19')
    budget, sent = Budget(), []
    token = f"concept_{list(ENTITY_FIELDS['inventory']).index('on_hand_qty') + 1:02d}"

    def provider(request):
        payload = json.loads(request.content)
        sent.append(payload)
        if request.url.path.endswith('/responses'):
            data = json.loads(payload['input'])
            body = {'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'output_text',
                'text': json.dumps({i: token if i == '4' else 'HOLD' for i in data['requested_column_ids']})}]}]}
            body['usage'] = {'input_tokens': 100, 'output_tokens': 12}
        else:
            data = json.loads(payload['messages'][1]['content'])
            body = {'choices': [{'finish_reason': 'stop', 'message': {'content':
                json.dumps({i: token if i == '4' else 'HOLD' for i in data['requested_column_ids']})}}]}
            body['usage'] = {'prompt_tokens': 100, 'completion_tokens': 12}
        return httpx.Response(200, json=body | {'model': payload['model']})

    solar_setup(settings, selection, provider, budget)
    if dataset != DATASET:
        settings.ai_upload_workspace_synthetic_hashes = frozenset({selection['source_sha256']})
    result = upload(client, raw, selection, dataset=dataset, endpoint=endpoint, external_review='true').json()
    assert len(sent) == len(budget.outcomes) == 3
    assert [x['model'] for x in sent] == [fusion.SOLAR_PREVIEW, fusion.MINI_MODEL, fusion.PRO_MODEL]
    if endpoint != 'ai-mapping-review':
        mapping = result['mapping'] if endpoint == 'classified-mapping' else result
        assert mapping['ai_review']['status'] == 'REVIEW'
        assert mapping['ai_review']['changed_columns'] == 1
        selected, = candidate(mapping, 'on_hand_qty')
        assert 'SOLAR_ROLE_SUPPORT:pro' in selected['evidence']
        assert selected['requires_review'] and 'on_hand_qty' not in mapping['sheets'][0]['existing_mapping']
        assert not mapping['persisted'] and not mapping['auto_approve']
        return
    assert result['status'] == 'REVIEW', result
    chosen, = result['columns']
    assert (chosen['col'], chosen['target_field'], chosen['source']) == (4, 'on_hand_qty', 'AI_SOLAR')
    assert chosen['requires_user_confirmation'] and not result['persisted'] and not result['auto_approve']
    assert 'on_hand_qty' not in result['baseline']['sheets'][0]['existing_mapping']


def test_regular_mapping_rolls_back_external_result_on_failure_and_keeps_consent_scoped(setup):
    client, settings = setup
    raw, selection = inventory_workbook('Bucket 19')
    budget, sent = Budget(), []

    def timeout(request):
        sent.append(request)
        raise httpx.ReadTimeout('test timeout')

    solar_setup(settings, selection, timeout, budget)
    local = upload(client, raw, selection).json()
    assert 'ai_review' not in local and not sent
    settings.ai_external_synthetic_sources = {'TISSUE-LEGACY': frozenset({selection['source_sha256']})}
    blocked = upload(client, raw, selection, external_review='true').json()
    assert blocked.pop('ai_review')['issue'] == 'SOURCE_NOT_APPROVED'
    assert blocked == local and not sent
    settings.ai_external_synthetic_sources = {DATASET: frozenset({selection['source_sha256']})}
    fallback = upload(client, raw, selection, external_review='true').json()
    assert fallback.pop('ai_review')['issue'] == 'UPSTAGE_TIMEOUT'
    assert fallback == local and len(sent) == len(budget.reservations) == 1


def test_conflicting_live_views_request_inverse_specialist_and_candidate_verdicts(setup):
    client, settings = setup
    raw, selection = inventory_workbook('Bucket 19')
    budget, views = Budget(), []
    tokens = {field: f'concept_{i:02d}' for i, field in enumerate(ENTITY_FIELDS['inventory'], 1)}

    def provider(request):
        payload = json.loads(request.content)
        preview = request.url.path.endswith('/responses')
        data = json.loads(payload['input'] if preview else payload['messages'][1]['content'])
        schema = payload['text']['format']['schema'] if preview else payload['response_format']['json_schema']['schema']
        style = data['review_view']
        views.append(style)
        choices = schema['properties']
        answers = {}
        for key, spec in choices.items():
            if style == 'inverse':
                answer = 'MISSING'
            elif style == 'candidate':
                answer = 'DERIVED'
            elif key == '4' and payload['model'] != fusion.MINI_MODEL:
                role = 'on_hand_qty' if preview else 'available_qty'
                answer = tokens[role] if tokens[role] in spec['enum'] else 'HOLD'
            else:
                answer = 'NEEDS_TRANSFORM' if key == '4' else 'HOLD'
            answers[key] = answer
        content = json.dumps(answers)
        body = ({'status': 'completed', 'output': [{'type': 'message', 'content': [
            {'type': 'output_text', 'text': content}]}]} if preview else
            {'choices': [{'finish_reason': 'stop', 'message': {'content': content}}]})
        assert b'RM-CHECK-' not in request.content
        return httpx.Response(200, json=body | {'model': payload['model']})

    solar_setup(settings, selection, provider, budget)
    response = upload(client, raw, selection, external_review='true')
    assert response.status_code == 200
    result = response.json()
    assert views == ['direct', 'direct', 'direct', 'inverse', 'inverse', 'specialist', 'specialist', 'candidate']
    assert len(budget.outcomes) == len(views)
    assert result['ai_review']['status'] == 'HOLD'
    assert 'AI_TRANSFORM_REQUIRED' in result['sheets'][0]['suggestions'][3]['unresolved_reasons']
    assert not candidate(result, 'on_hand_qty') and not candidate(result, 'available_qty')

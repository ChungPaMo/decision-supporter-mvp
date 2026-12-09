import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.help_assistant import HelpQuestion, answer, manual, sections
from app.config import Settings
from app.integrations.upstage import ProviderError
from app.main import app


def test_help_api_does_not_accept_arbitrary_text_or_execution_ids():
    client = TestClient(app)
    for extra in ({'question': 'private business question'}, {'execution_id': 'private-id'}):
        assert client.post('/help/answer', json={'section': 'plan', 'intent': 'meaning', **extra}).status_code == 422
    assert client.post('/help/answer', json={'section': 'nonexistent', 'intent': 'steps'}).status_code == 422


@pytest.mark.parametrize('indices,mode', [([1], 'solar'), ([0], 'manual'), ([100], 'manual'), ([], 'manual'), ([True], 'manual')])
def test_manual_generation_only_sends_selected_public_evidence(indices, mode):
    class Fake:
        settings = Settings(help_solar_enabled=True, ai_mapping_model='solar-pro4-260806')

        def with_settings(self, settings):
            assert settings.ai_mapping_model == 'solar-mini-4-5'
            assert self.settings.ai_mapping_model == 'solar-pro4-260806'
            return self

        def chat(self, source, **kwargs):
            assert source.dataset_id == 'HELP-MANUAL'
            entry = sections['plan']
            assert kwargs['data'] == {'intent': 'meaning', 'title': entry['title'],
                'instruction': entry['explanation']['meaning'], 'paragraphs': {'1': entry['steps'][1]}}
            message = {'content': json.dumps({'answer': '계획안의 제약을 확인하세요.', 'citations': indices})}
            return SimpleNamespace(run=SimpleNamespace(request_id='test', model='solar-mini-4-5-261203'),
                                   endpoint='/chat/completions',
                                   body={'choices': [{'finish_reason': 'stop', 'message': message}]})
    reply = answer(HelpQuestion(section='plan', intent='meaning', evidence=[1]), Fake())
    assert reply.version == manual['version'] and reply.mode == mode
    assert sections['plan']['steps'][1] in reply.answer
    assert ('계획안의 제약을 확인하세요.' in reply.answer) == (mode == 'solar')


@pytest.mark.parametrize('reason', ['COST_POLICY_REQUIRED', 'UPSTAGE_TIMEOUT'])
def test_help_falls_back_to_local_evidence(reason):
    class Denied:
        settings = Settings(help_solar_enabled=True)
        def with_settings(self, settings):
            return self
        def chat(self, *args, **kwargs):
            raise ProviderError(reason)
    reply = answer(HelpQuestion(section='plan', intent='steps', evidence=[0]), Denied())
    assert (reply.mode, reply.reason) == ('manual', reason)
    assert sections['plan']['steps'][0] in reply.answer

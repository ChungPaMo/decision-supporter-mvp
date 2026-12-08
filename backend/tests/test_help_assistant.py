import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.help_assistant import HelpQuestion, answer, manual, sections
from app.config import Settings
from app.main import app


def test_help_api_does_not_accept_arbitrary_text_or_execution_ids():
    client = TestClient(app)
    for extra in ({'question': 'private business question'}, {'execution_id': 'private-id'}):
        assert client.post('/help/answer', json={'section': 'plan', 'intent': 'meaning', **extra}).status_code == 422
    assert client.post('/help/answer', json={'section': 'nonexistent', 'intent': 'steps'}).status_code == 422


@pytest.mark.parametrize('indices,mode', [([1], 'solar'), ([100], 'manual'), ([], 'manual'), ([True], 'manual')])
def test_only_verbatim_evidence_can_be_returned(indices, mode):
    class Fake:
        settings = Settings(help_solar_enabled=True)
        def with_settings(self, settings):
            assert settings.ai_mapping_model == 'solar-pro4-260806'
            return self
        def chat(self, source, **kwargs):
            assert source.dataset_id == 'HELP-MANUAL'
            assert kwargs['data'] == {'intent': 'meaning', 'manual': sections['plan']}
            message = {'content': json.dumps({'steps': indices})}
            return SimpleNamespace(run=SimpleNamespace(request_id='test'), endpoint='/chat/completions',
                                   body={'choices': [{'finish_reason': 'stop', 'message': message}]})
    reply = answer(HelpQuestion(section='plan', intent='meaning'), Fake())
    assert reply.version == manual['version'] and reply.mode == mode
    assert set(reply.answer.splitlines()) <= set(sections['plan']['steps'])

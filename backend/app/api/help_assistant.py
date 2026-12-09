"""Public manual assistance. The transport accepts only catalog IDs and editorial intents."""
from hashlib import sha256
import json
import logging
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.api.upstage_dependency import Provider
from app.integrations.upstage import ApprovedSource, ProviderError
from contracts.mapping_review import finished_text, strict_json

router = APIRouter(prefix='/help', tags=['help'])
manual_file = Path(__file__).resolve().parents[3] / 'contracts' / 'help_manual.json'
manual = json.loads(manual_file.read_text(encoding='utf-8'))
source = ApprovedSource('HELP-MANUAL', sha256(manual_file.read_text(encoding='utf-8').encode()).hexdigest())
sections = {entry['sectionId']: entry for entry in manual['sections']}
logger = logging.getLogger(__name__)


class HelpQuestion(BaseModel):
    model_config = ConfigDict(extra='forbid')
    section: str = Field(max_length=32)
    intent: Literal['steps', 'meaning', 'trouble']
    evidence: list[int] = Field(default_factory=list, max_length=8)


class HelpAnswer(BaseModel):
    section: str
    version: str
    answer: str
    mode: Literal['manual', 'solar']
    reason: str | None = None


@router.post('/answer', response_model=HelpAnswer)
def answer(question: HelpQuestion, provider: Provider):
    entry = sections.get(question.section)
    if entry is None:
        raise HTTPException(422, 'Unknown help section')
    steps = entry['steps']
    if any(i < 0 or i >= len(steps) for i in question.evidence):
        raise HTTPException(422, 'Unknown manual paragraph')
    indices = list(dict.fromkeys(question.evidence)) or list(range(len(steps)))
    paragraphs = {str(i): steps[i] for i in indices}
    data = {'intent': question.intent, 'title': entry['title'],
            'instruction': entry['explanation'][question.intent], 'paragraphs': paragraphs}
    result = HelpAnswer(section=question.section, version=manual['version'],
                        answer=entry['explanation'][question.intent] + '\n' + '\n'.join(paragraphs.values()),
                        mode='manual')
    schema = {'type': 'object', 'properties': {
        'answer': {'type': 'string'},
        'citations': {'type': 'array', 'items': {'type': 'integer', 'enum': indices}}},
        'required': ['answer', 'citations'], 'additionalProperties': False}
    try:
        if not provider.settings.help_solar_enabled:
            return result.model_copy(update={'reason': 'AI_DISABLED'})
        # This client can send only this packaged public manual. Existing mapping clients keep their own allowlists.
        client = provider.with_settings(provider.settings.model_copy(update={
            'ai_mapping_model': provider.settings.help_solar_model,
            'ai_external_synthetic_sources': {source.dataset_id: frozenset({source.source_sha256})},
        }))
        reply = client.chat(
            source, requested=True, system=manual['assistant']['persona'] +
            ' 공개 매뉴얼의 문단과 질문 의도만 사용하여 쉬운 한국어로 결론부터 두세 문장으로 설명하세요. '
            '절차, 의미, 문제 해결 중 요청한 목적에 집중하세요. 실행 결과나 매뉴얼에 없는 기능을 추정하지 마세요. '
            'citations에는 실제로 답변의 근거로 사용한 문단 번호를 넣으세요.',
            data=data, schema=schema, max_tokens=400)
        logger.info('help_manual request=%s section=%s model=%s', reply.run.request_id, question.section, reply.run.model)
        raw, error = finished_text(reply.body, reply.endpoint)
        if error:
            raise ValueError('Incomplete manual answer')
        content = strict_json(raw)
        if not isinstance(content, dict):
            raise ValueError('Invalid manual answer')
        prose, cites = content['answer'], content['citations']
        if (not isinstance(prose, str) or not prose.strip() or len(prose) > 1000
                or not isinstance(cites, list) or not cites
                or any(type(i) is not int or i not in indices for i in cites)):
            raise ValueError('Invalid manual evidence')
        evidence = '\n'.join(steps[i] for i in dict.fromkeys(cites))
        return result.model_copy(update={'mode': 'solar', 'answer': prose.strip() + '\n근거 · ' + evidence})
    except ProviderError as exc:
        logger.info('help_manual request=%s reason=%s', exc.request_id, exc.code)
        result.reason = exc.code
    except (KeyError, TypeError, ValueError, IndexError):
        result.reason = 'INVALID_REPLY'
    return result

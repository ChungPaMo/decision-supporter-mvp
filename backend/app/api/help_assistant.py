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
    data = {'intent': question.intent, 'manual': entry}
    if question.evidence:
        data['matching_paragraphs'] = list(dict.fromkeys(question.evidence))
    result = HelpAnswer(section=question.section, version=manual['version'],
                        answer='\n'.join(steps[i] for i in dict.fromkeys(question.evidence)) if question.evidence else '\n'.join(steps), mode='manual')
    schema = {'type': 'object', 'properties': {'steps': {'type': 'array', 'items': {
        'type': 'integer', 'enum': list(range(len(steps)))}}}, 'required': ['steps'], 'additionalProperties': False}
    try:
        if not provider.settings.help_solar_enabled:
            return result.model_copy(update={'reason': 'AI_DISABLED'})
        # This client can send only this packaged public manual. Existing mapping clients keep their own allowlists.
        client = provider.with_settings(provider.settings.model_copy(update={
            'ai_mapping_model': 'solar-pro4-260806',
            'ai_external_synthetic_sources': {source.dataset_id: frozenset({source.source_sha256})},
        }))
        reply = client.chat(source, requested=True, system=manual['assistant']['persona'] +
                            ' Return the most useful step indices in reading order.',
                            data=data, schema=schema, max_tokens=160)
        logger.info('help_manual request=%s section=%s', reply.run.request_id, question.section)
        raw, error = finished_text(reply.body, reply.endpoint)
        indices = strict_json(raw)['steps'] if not error else []
        if (not isinstance(indices, list) or not indices or
                any(type(i) is not int or not 0 <= i < len(steps) for i in indices)):
            raise ValueError('Invalid evidence selection')
        return result.model_copy(update={'mode': 'solar', 'answer': '\n'.join(steps[i] for i in dict.fromkeys(indices))})
    except ProviderError as exc:
        logger.info('help_manual request=%s reason=%s', exc.request_id, exc.code)
        result.reason = exc.code
    except (KeyError, TypeError, ValueError, IndexError):
        result.reason = 'INVALID_REPLY'
    return result

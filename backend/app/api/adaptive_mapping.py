from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import StringConstraints

from app.api.datasets import dataset_context
from app.errors import ApiError, ErrorCode
from app.ingest.adaptive_identity import actor_for
from app.ingest.adaptive_mapping import MappingMemory
from contracts.interfaces.base import StrictModel


router = APIRouter(prefix='/ingest/mapping-memory', tags=['adaptive-mapping'])


def memory_for(request: Request):
    if actor := actor_for(request):
        from app.db import get_engine
        return MappingMemory(actor, get_engine())
    return None


def required_memory(request: Request, _dataset: str = Depends(dataset_context)) -> MappingMemory:
    if memory := memory_for(request):
        return memory
    raise ApiError(501, ErrorCode.PERSISTENCE_DISABLED, 'Adaptive mapping is disabled.')


Memory = Annotated[MappingMemory, Depends(required_memory)]


class DisableMapping(StrictModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)]


@router.get('', summary='List approval evidence from the authenticated organization')
def list_memory(memory: Memory, limit: int = Query(50, ge=1, le=200)):
    return {'items': memory.approvals(limit)}


@router.post('/{event_id}/disable', summary='Remove approval evidence from future recommendations')
def disable_memory(body: DisableMapping, memory: Memory, event_id: int = Path(ge=1)):
    memory.disable(event_id, body.reason)
    return {'event_id': event_id, 'active': False}

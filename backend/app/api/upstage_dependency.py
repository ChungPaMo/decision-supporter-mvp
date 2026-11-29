from typing import Annotated

from fastapi import Depends, HTTPException, Request

from app.config import Settings, get_settings
from app.integrations.upstage import UpstageClient
from app.integrations.upstage_budget import SolarChatBudget


def get_upstage_client(request: Request, settings: Annotated[Settings, Depends(get_settings)]) -> UpstageClient:
    tracker = getattr(request.app.state, 'upstage_cost_tracker', None)
    path = settings.upstage_cost_ledger
    if (tracker is None and path is not None and settings.upstage_cost_limit_usd is not None
            and path.is_absolute() and not str(path).startswith(('\\\\', '//'))):
        tracker = SolarChatBudget(path, settings.upstage_cost_limit_usd)
    return UpstageClient(settings, tracker)


Provider = Annotated[UpstageClient, Depends(get_upstage_client)]


async def require_unambiguous_opt_in(request):
    if len((await request.form()).getlist('external_review')) > 1:
        raise HTTPException(422, {'code': 'REQUEST_INVALID', 'message': 'Provide a single external_review value.'})

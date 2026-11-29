from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

from app.integrations.upstage import CostRequest
from app.integrations.upstage_budget import SolarChatBudget
from contracts.interfaces.ai_ingestion import ProviderUsage
from contracts.mapping_review import SOLAR_PREVIEW


def test_solar_budget_is_shared_by_workers_and_keeps_unmetered_reservations(tmp_path):
    path = tmp_path / 'cost.sqlite3'
    budget = Decimal('.000020')
    requests = [CostRequest(str(i), 'chat', SOLAR_PREVIEW, 100, 100, None, None) for i in range(5)]

    with ThreadPoolExecutor(max_workers=5) as pool:
        reservations = list(pool.map(SolarChatBudget(path, budget).reserve, requests))

    assert reservations.count(True) == 1
    reserved = requests[reservations.index(True)]
    tracker = SolarChatBudget(path, budget)
    tracker.complete(reserved, None, 'UPSTAGE_TIMEOUT')
    assert not tracker.reserve(CostRequest('retry', 'chat', SOLAR_PREVIEW, 100, 100, None, None))


def test_solar_budget_settles_verified_usage_and_blocks_after_overrun(tmp_path):
    tracker = SolarChatBudget(tmp_path / 'cost.sqlite3', Decimal('.0001'))
    first = CostRequest('first', 'chat', SOLAR_PREVIEW, 100, 100, None, None)
    assert tracker.reserve(first)
    tracker.complete(first, ProviderUsage(input_tokens=100, output_tokens=20), 'RECEIVED')
    second = CostRequest('second', 'chat', SOLAR_PREVIEW, 100, 100, None, None)
    assert tracker.reserve(second)
    tracker.complete(second, ProviderUsage(input_tokens=2000, output_tokens=100), 'RECEIVED')
    assert not tracker.reserve(CostRequest('third', 'chat', SOLAR_PREVIEW, 100, 100, None, None))

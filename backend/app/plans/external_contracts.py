"""Public wire contract. Amounts and observations are decimal strings."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.plans.external_cost import Comparison
from contracts.interfaces.planning import ProductionRow


class Observation(BaseModel):
    series: str
    title: str
    url: str
    frequency: str
    unit: str
    currency: str | None
    observed: str
    value: str
    previous_date: str
    previous: str
    change_pct: str
    released: str | None
    collected: str
    source_sha256: str
    version: str


class SourceStatus(BaseModel):
    series: str
    status: str
    stale: bool
    snapshot: Observation | None


class EngineFacts(BaseModel):
    execution_id: UUID
    digest: str
    feasibility: Literal['FEASIBLE','UNVERIFIED','INFEASIBLE']
    reasons: list[str]
    overrides: dict[str,str]
    production: list[ProductionRow]


class Amounts(BaseModel):
    material: str
    unit: str | None
    quantity_units: list[list[str]] | None = None
    quantities: tuple[str | None,str | None]
    amounts: tuple[str | None,str | None]
    delta: str | None
    reason: str | None


class ComparisonResult(BaseModel):
    dataset_id: str
    version: str
    conditions: Comparison
    indicators: list[Observation]
    plans: tuple[EngineFacts, EngineFacts]
    rows: list[Amounts]
    calculated: int
    totals: tuple[str | None,str | None]
    delta: str | None


class Entry(BaseModel):
    id: UUID
    created_at: datetime


class SavedComparison(ComparisonResult, Entry):
    pass

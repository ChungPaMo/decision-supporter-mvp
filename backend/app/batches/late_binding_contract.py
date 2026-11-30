"""User-attested facts, tied to exact stored workbook ranges."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from contracts.interfaces.xlsx import XlsxTableSelection


Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Digest = Annotated[str, StringConstraints(pattern=r'^[0-9a-f]{64}$')]
Unit = Literal['EA', 'kg', 'g', 't', 'h', 'min']
ScopeCode = Annotated[str, StringConstraints(pattern=r'^[A-Z0-9][A-Z0-9_-]{0,39}$')]


class BindingModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class BomEvidence(BindingModel):
    kind: Literal['bom']
    product_id: Short
    bom_id: Short
    bom_version: Short
    valid_from: date
    valid_to: date | None = None
    release_status: Literal['APPROVED']
    is_active: bool
    base_qty: Decimal = Field(gt=0, max_digits=14, decimal_places=6)
    base_unit: Unit

    @model_validator(mode='after')
    def checked_dates(self):
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise ValueError('BOM validity end must be on or after its start.')
        return self


class StockEvidence(BindingModel):
    kind: Literal['inventory']
    as_of_date: date
    warehouse_scope: Literal['COMPANY_TOTAL']
    allocation_column: Short
    unit: Unit | None = None


class NewBomPolicy(BindingModel):
    """Destination settings. These are never evidence of a legacy release."""

    organization: ScopeCode
    site: ScopeCode
    effective_from: date
    activation: Literal['INACTIVE', 'ACTIVE_IF_NO_OVERLAP'] = 'INACTIVE'
    unit_conversion: Literal['EXACT', 'SI_MASS'] = 'EXACT'


Evidence = Annotated[BomEvidence | StockEvidence, Field(discriminator='kind')]


class BomScope(BindingModel):
    product_id: Short
    bom_id: Short


class BindingTarget(BindingModel):
    source_batch_id: UUID
    expected_version: int = Field(ge=1)
    expected_source_sha256: Digest
    selection: XlsxTableSelection
    expected_draft_version: int | None = Field(default=None, ge=1)
    bom_scope: BomScope | None = None


class BindingRequest(BindingModel):
    entity: Literal['bom', 'inventory']
    targets: list[BindingTarget] = Field(min_length=1, max_length=100)
    reviewed_by: Short
    organization_scope: Short | None = None
    evidence_ref: Short | None = None
    evidence: Evidence | None = None
    new_bom_policy: NewBomPolicy | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def checked_targets_and_evidence(self):
        ids = {target.source_batch_id for target in self.targets}
        if len(ids) != len(self.targets):
            raise ValueError('A source batch may only appear once.')
        if self.new_bom_policy is not None:
            if self.entity != 'bom' or self.evidence or self.evidence_ref or self.organization_scope or any(
                target.bom_scope for target in self.targets
            ):
                raise ValueError('New BOM registration is separate from restoring external approval evidence.')
        elif len(self.targets) > 20:
            raise ValueError('Legacy evidence can cover at most 20 source tables.')
        if self.evidence and (self.evidence.kind != self.entity or not self.evidence_ref or not self.organization_scope):
            raise ValueError('Evidence requires its matching entity, organization and external reference.')
        if not self.evidence and (self.evidence_ref or self.organization_scope):
            raise ValueError('Evidence reference and organization accompany typed business facts.')
        scopes = [target.bom_scope for target in self.targets]
        if any(scopes) and not isinstance(self.evidence, BomEvidence):
            raise ValueError('BOM scope requires signed-off BOM facts.')
        if isinstance(self.evidence, BomEvidence) and len(scopes) > 1:
            if any(scope is None for scope in scopes):
                raise ValueError('Bulk BOM evidence requires explicit product and revision IDs for each table.')
            if len({scope.product_id for scope in scopes}) != len(scopes) or len({scope.bom_id for scope in scopes}) != len(scopes):
                raise ValueError('A repeated product or BOM ID requires individual review.')
        return self


class BindingApply(BindingRequest):
    preview_digest: Digest
    policy_confirmed: Literal[True] | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def require_policy_confirmation(self):
        if (self.new_bom_policy is not None) != (self.policy_confirmed is True):
            raise ValueError('Explicit confirmation is required for target-system defaults.')
        return self


class LateBinding(BindingModel):
    source_batch_id: UUID
    source_result_digest: Digest
    reviewed_by: Short
    organization_scope: Short | None = None
    evidence_ref: Short | None = None
    evidence: Evidence | None = None
    new_bom_policy: NewBomPolicy | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode='after')
    def separate_origin(self):
        if self.new_bom_policy is not None and (self.evidence or self.organization_scope or self.evidence_ref):
            raise ValueError('Generated settings cannot carry an external approval origin.')
        return self


class BindingItem(BindingModel):
    source_batch_id: UUID
    source_name: str
    source_status: Literal['SOURCE_STORED']
    selection: XlsxTableSelection
    formal_status: Literal['NEEDS_BUSINESS_EVIDENCE', 'READY_FOR_APPROVAL', 'PLANNING_APPROVED', 'APPROVED_INACTIVE']
    blockers: list[str]
    draft_id: UUID | None = None
    draft_version: int | None = None
    projected_records: int = 0
    product_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    planned_bom_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    planned_revision: str | None = Field(default=None, exclude_if=lambda value: value is None)


class BindingPreview(BindingModel):
    preview_digest: Digest
    targets: list[BindingItem]
    evidence_origin: Literal['USER_ATTESTED', 'TARGET_SYSTEM_POLICY'] | None = None


class ConfirmedBatch(BindingModel):
    batch_id: UUID
    expected_version: int = Field(ge=1)
    expected_source_sha256: Digest


class BulkRecheck(BindingModel):
    targets: list[ConfirmedBatch] = Field(min_length=1, max_length=20)

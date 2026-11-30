"""System-issued BOM identifiers and user-confirmed destination settings."""
from dataclasses import dataclass
from hashlib import sha256
import json

from app.batches.late_binding_contract import NewBomPolicy


@dataclass(frozen=True)
class BomCreation:
    dataset_id: str
    policy: NewBomPolicy
    simulation: bool = False

    def fields(self, product: str, selection) -> dict[str, str]:
        identity = [self.dataset_id, self.policy.organization, self.policy.site,
                    product, selection.model_dump(mode='json')]
        suffix = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:28].upper()
        prefix = 'SIM' if self.simulation else 'NEW'
        return {
            'bom_id': f'{prefix}-{suffix}',
            'bom_version': f'{prefix}-R1-{suffix}',
            'valid_from': self.policy.effective_from.isoformat(),
            'status': 'APPROVED',  # Target value after the batch gate, or in-memory engine input.
            'is_active': 'true' if not self.simulation and self.policy.activation == 'ACTIVE_IF_NO_OVERLAP' else 'false',
        }

    def provenance(self, fields):
        return {
            'mode': 'SIMULATION_ONLY' if self.simulation else 'NEW_MASTER',
            'policy_version': 'NEW_BOM_V1',
            'policy': self.policy.model_dump(mode='json'),
            'value_origins': {
                'bom_id': 'SYSTEM_GENERATED',
                'bom_version': 'SYSTEM_GENERATED',
                'valid_from': 'USER_DESTINATION_POLICY',
                'status': 'SIMULATION_ONLY' if self.simulation else 'EXPLICIT_LOCAL_APPROVAL_REQUIRED',
                'is_active': 'USER_DESTINATION_POLICY',
                'component_type': 'APPROVED_ITEM_MASTER',
                'product_id': 'EXCEL_CELL',
                'component_id': 'EXCEL_CELL',
                'qty_per': 'EXCEL_CELL_OR_EXACT_SI_MASS_CONVERSION',
                'unit': 'EXCEL_CELL_OR_EXACT_SI_MASS_CONVERSION',
                'base_qty': 'EXCEL_CELL',
                'scrap_rate': 'EXCEL_CELL_IF_PRESENT_ELSE_NO_ADJUSTMENT',
            },
            'generated_bom_id': fields.get('bom_id'),
            'generated_revision': fields.get('bom_version'),
        }

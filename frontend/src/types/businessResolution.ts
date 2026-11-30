import type { XlsxTableSelection } from './ingestion';

export type ResolutionEntity = 'bom' | 'inventory';
export interface StoredBatch {
  batch_id: string;
  expected_version: number;
  expected_source_sha256: string;
}
export interface ResolutionTarget extends Omit<StoredBatch, 'batch_id'> {
  source_batch_id: string;
  selection: XlsxTableSelection;
  bom_scope?: { product_id: string; bom_id: string };
}
export type BusinessEvidence =
  | { kind: 'bom'; product_id: string; bom_id: string; bom_version: string; valid_from: string; valid_to?: string;
      release_status: 'APPROVED'; is_active: boolean; base_qty: string; base_unit: string }
  | { kind: 'inventory'; as_of_date: string; warehouse_scope: 'COMPANY_TOTAL'; allocation_column: string; unit?: string };
export interface ResolutionCommand {
  entity: ResolutionEntity;
  targets: ResolutionTarget[];
  reviewed_by: string;
  organization_scope?: string;
  evidence_ref?: string;
  evidence?: BusinessEvidence;
}
export interface ResolutionPreview {
  preview_digest: string;
  targets: Array<{
    source_batch_id: string;
    source_name: string;
    source_status: 'SOURCE_STORED';
    selection: XlsxTableSelection;
    formal_status: 'NEEDS_BUSINESS_EVIDENCE' | 'READY_FOR_APPROVAL' | 'PLANNING_APPROVED' | 'APPROVED_INACTIVE';
    blockers: string[];
    projected_records: number;
    draft_id: string | null;
    draft_version: number | null;
  }>;
}

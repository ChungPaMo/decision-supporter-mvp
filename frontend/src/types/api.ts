import type { XlsxTableSelection } from './ingestion';

// 공통 타입
export interface ApiError {
  detail: {
    code: string;
    message: string;
    details?: Record<string, any>;
  };
}

// 배치 관련
export type BatchStatus = 'MAPPING_HOLD' | 'HAS_ERRORS' | 'READY_FOR_APPROVAL' | 'APPROVED' | 'REJECTED';
// 분류·매핑 후보·일반 미리보기가 지원하는 5종
export type CoreEntity = 'product' | 'material' | 'bom' | 'inventory' | 'monthly_demand';
// 배치 등록·승인은 CAPA·Routing 을 포함한 7종
export type Entity = CoreEntity | 'capacity' | 'routing' | 'scheduled_receipt' | 'workbook_reference';

export interface BatchSummary {
  workbook_scope?: { kind: string; selection: XlsxTableSelection };
  formal_source_batch_id?: string;
  batch_id: string;
  entity: Entity;
  status: BatchStatus;
  version: number;
  file: {
    name: string;
    sha256: string;
    size_bytes: number | null;
    format: string | null;
  };
  result_digest: string | null;
  settings: { column_overrides: Record<string, string>; default_unit: string | null; sheet: string | null };
  created_at: string;
  approval_blockers: Array<{ code: string; message: string }>;
  approved_by?: string | null;
  approved_at?: string | null;
  approved_record_count?: number | null;
  rejected_by?: string | null;
  rejected_at?: string | null;
  reject_reason?: string | null;
}

export interface BatchDetail extends BatchSummary {
  validation: ValidationResult | null;
}

export interface Page<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface ValidationResult {
  file?: { meta?: { reference_partial?: { accepted_rows: number; excluded_rows: number[] }; reference_columns?: { col: number; label: string }[];
    formal_resolution?: { source_batch_id: string; evidence_origin: 'USER_ATTESTED' | null; evidence?: { is_active?: boolean } | null };
    conversion?: { workflow: string; source_rows: number; selected_rows: number;
    groups: Record<string, number>; examples: Record<string, string | number | null>[] } } };
  entity: Entity;
  status: BatchStatus;
  approval_required: boolean;
  auto_approve: boolean;
  master_data_checked: boolean;
  blocking_error_count: number;
  warning_count: number;
  sheets: ValidationSheet[];
  table_selection?: XlsxTableSelection;
}

export interface ValidationSheet {
  name: string;
  status: 'HOLD' | 'MAPPED' | 'ERROR';
  holds: ValidationHold[];
  mapping?: { field: string; col: number; header: string; method: string; review_required: boolean }[];
  issues: ValidationIssue[];
  records: any[];
  valid_records: number;
  issues_total: number;
  records_total: number;
}

export interface ValidationHold {
  code: string;
  message: string;
  field: string;
  candidates: string[];
}

export interface ValidationIssue {
  severity: 'ERROR' | 'WARNING';
  code: string;
  message: string;
  field: string | null;
  location: {
    sheet: string;
    row: number | null;
    col: number | null;
    cell_ref: string | null;
  } | null;
  raw_value: string | null;
}

// 마스터 데이터
export interface Product {
  product_id: string;
  product_name: string;
  base_unit: string;
  product_type?: 'FINISHED' | 'SEMI_FINISHED';
  safety_stock_qty: string;
  batch_id: string;
}

export interface Material {
  material_id: string;
  material_name: string;
  base_unit: string;
  safety_stock_qty: string;
  batch_id: string;
}

export interface BOM {
  bom_id: string;
  product_id: string;
  bom_version: string;
  status: 'APPROVED' | 'DRAFT';
  is_active: boolean;
  valid_from: string;
  valid_to?: string;
  lines: BOMLine[];
}

export interface BOMLine {
  line_no: number;
  component_type: 'MATERIAL' | 'PRODUCT';
  component_id: string;
  qty_per: string;
  unit: string;
  scrap_rate: string;
}

export interface Inventory {
  item_type: 'PRODUCT' | 'MATERIAL';
  item_id: string;
  as_of_date: string;
  on_hand_qty: string;
  allocated_qty: string;
  available_qty: string;
  unit: string;
  batch_id: string;
}

export interface DemandRow {
  product_id: string;
  period: string;
  demand_qty: string;
  unit: string;
}

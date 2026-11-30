"""파싱 → 매핑 → 검증을 한 번에 실행하고 API 응답 계약(pydantic)으로 변환한다. DB 를 쓰지 않는다.

승인·저장은 이 모듈의 책임이 아니다. 응답의 approval_required 는 항상 True, auto_approve 는 항상 False.
"""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from typing import Literal

from pydantic import BaseModel, Field
from contracts.interfaces.receipts import ReceiptRevisionInput
from contracts.interfaces.xlsx import XlsxTableSelection

from app.ingest.reference_profiles import ReferenceKind
from app.ingest.mapping import FieldMapping, SUPPLEMENT_FIELDS, SUPPLEMENT_PREFIX, VALIDATED_ROWS, check_core_overrides, map_sheet
from app.ingest.parsing import Cell, FileError, HeaderCol, ParsedFile, RawRow, parse_file
from app.ingest.validation import MasterData, MaterialRecord, ProductRecord, Record, validate_materials, validate_products, validate_sheet
from app.ingest.validation_supply import BomLineRecord, InventoryRecord, validate_bom, validate_inventory

ENTITIES = ("monthly_demand", "product", "material", "bom", "inventory", "capacity", "routing")
VALIDATORS = {"monthly_demand": validate_sheet, "product": validate_products, "material": validate_materials,
              "bom": validate_bom, "inventory": validate_inventory}


class LocationOut(BaseModel):
    sheet: str
    row: int
    col: int | None = None
    cell_ref: str | None = None      # 예: C5


class IssueOut(BaseModel):
    severity: Literal["ERROR", "WARNING"]
    code: str
    message: str
    field: str | None = None
    location: LocationOut | None = None
    raw_value: str | None = None
    evidence: dict = {}


class FieldMappingOut(BaseModel):
    field: str
    col: int
    header: str
    method: Literal["ALIAS_STRONG", "ALIAS_WEAK", "USER_OVERRIDE", "SUPERVISED_MODEL"]
    review_required: bool


class MappingHoldOut(BaseModel):
    code: str
    message: str
    field: str | None = None
    candidates: list[str] = []


class RecordOut(BaseModel):
    product_id: str
    product_name: str | None
    period: str
    demand_qty: str                  # 10진 문자열 (float 금지)
    unit: str
    location: LocationOut
    review_required: bool


class ProductRecordOut(BaseModel):
    product_id: str
    product_name: str
    base_unit: str
    product_type: str | None
    safety_stock_qty: str            # 10진 문자열 (float 금지)
    location: LocationOut
    review_required: bool


class MaterialRecordOut(BaseModel):
    material_id: str
    material_name: str
    base_unit: str
    safety_stock_qty: str
    location: LocationOut
    review_required: bool


class BomLineRecordOut(BaseModel):
    """BOM 구성품 1줄. 헤더 값은 줄마다 반복된다."""
    bom_id: str
    product_id: str
    bom_version: str
    status: str
    is_active: bool
    valid_from: str                  # YYYY-MM-DD
    valid_to: str | None
    base_qty: str
    line_no: int
    component_type: str
    component_id: str
    qty_per: str
    unit: str
    scrap_rate: str
    location: LocationOut
    review_required: bool


class InventoryRecordOut(BaseModel):
    item_type: str
    item_id: str
    as_of_date: str                  # YYYY-MM-DD
    on_hand_qty: str
    allocated_qty: str
    available_qty: str               # 계산값: on_hand_qty - allocated_qty
    unit: str
    location: LocationOut
    review_required: bool


class CapacityRecordOut(BaseModel):
    section: str
    payload: dict
    location: LocationOut
    review_required: bool = False


class ReceiptRevisionRecordOut(ReceiptRevisionInput):
    location: LocationOut
    source_row_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class ReferencePeriodOut(BaseModel):
    period_label: str
    source_col: int
    value: str


class ReferenceRecordOut(BaseModel):
    reference_kind: ReferenceKind
    document_kind: Literal['BOM', 'MPS', 'MRP', 'RCCP', 'CRP', 'MES', 'ERP']
    values: dict[str, str]
    periods: list[ReferencePeriodOut]
    location: LocationOut
    source_row_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class SheetOut(BaseModel):
    name: str
    status: Literal["MAPPED", "HOLD", "IGNORED"]
    header_rows: list[int]
    data_rows: int
    mapping: list[FieldMappingOut]
    unmapped_headers: list[str]
    holds: list[MappingHoldOut]
    validated: bool
    error_rows: int
    valid_records: int
    issues: list[IssueOut]
    records: list[RecordOut | ProductRecordOut | MaterialRecordOut | BomLineRecordOut | InventoryRecordOut | CapacityRecordOut | ReceiptRevisionRecordOut | ReferenceRecordOut]
    issues_total: int | None = None      # 응답이 잘렸을 때 전체 건수 (issues/records 는 앞부분만 담길 수 있음)
    records_total: int | None = None


class FileOut(BaseModel):
    name: str
    format: str
    size_bytes: int
    sha256: str
    meta: dict


class PreviewOut(BaseModel):
    entity: str
    file: FileOut
    status: Literal["READY_FOR_APPROVAL", "HAS_ERRORS", "MAPPING_HOLD"]
    approval_required: Literal[True] = True
    auto_approve: Literal[False] = False
    master_data_checked: bool = False     # False: 기존 제품·자재·BOM 과 대조하지 않은 결과 (저장 없는 /ingest/preview)
    blocking_error_count: int
    warning_count: int
    sheets: list[SheetOut]
    table_selection: XlsxTableSelection | None = Field(default=None, exclude_if=lambda value: value is None)


def _loc(l) -> LocationOut | None:
    return None if l is None else LocationOut(sheet=l.sheet, row=l.row, col=l.col, cell_ref=l.cell_ref)


def _record_out(r):
    if isinstance(r, MaterialRecord):
        return MaterialRecordOut(material_id=r.material_id, material_name=r.material_name, base_unit=r.base_unit,
                                 safety_stock_qty=format(r.safety_stock_qty, "f"), location=_loc(r.location), review_required=r.review_required)
    if isinstance(r, BomLineRecord):
        return BomLineRecordOut(bom_id=r.bom_id, product_id=r.product_id, bom_version=r.bom_version, status=r.status, is_active=r.is_active,
                                valid_from=r.valid_from.isoformat(), valid_to=r.valid_to.isoformat() if r.valid_to else None,
                                base_qty=format(r.base_qty, "f"), line_no=r.line_no, component_type=r.component_type, component_id=r.component_id,
                                qty_per=format(r.qty_per, "f"), unit=r.unit, scrap_rate=format(r.scrap_rate, "f"),
                                location=_loc(r.location), review_required=r.review_required)
    if isinstance(r, InventoryRecord):
        return InventoryRecordOut(item_type=r.item_type, item_id=r.item_id, as_of_date=r.as_of_date.isoformat(), on_hand_qty=format(r.on_hand_qty, "f"),
                                  allocated_qty=format(r.allocated_qty, "f"), available_qty=format(r.available_qty, "f"), unit=r.unit,
                                  location=_loc(r.location), review_required=r.review_required)
    if isinstance(r, ProductRecord):
        return ProductRecordOut(product_id=r.product_id, product_name=r.product_name, base_unit=r.base_unit, product_type=r.product_type,
                                safety_stock_qty=format(r.safety_stock_qty, "f"), location=_loc(r.location), review_required=r.review_required)
    return RecordOut(product_id=r.product_id, product_name=r.product_name, period=r.period, demand_qty=format(r.demand_qty, "f"),
                     unit=r.unit, location=_loc(r.location), review_required=r.review_required)


def apply_supplements(sheet, mapping, overrides, entity):
    values = {field: (overrides or {}).get(SUPPLEMENT_PREFIX + field, '').strip()
              for field in sorted(SUPPLEMENT_FIELDS.get(entity, ())) if field not in mapping.fields}
    values = {field: value for field, value in values.items() if value and (overrides or {}).get(field) != '@unmapped'}
    if not values:
        return sheet
    headers = []
    for column, field in enumerate(values, sheet.header[-1].col + 1):
        mapping.fields[field] = FieldMapping(field, column, field, 'USER_OVERRIDE', False)
        headers.append(HeaderCol(column, field))
    mapping.holds[:] = [hold for hold in mapping.holds if hold.field not in values or hold.code != 'REQUIRED_FIELD_MISSING']
    if not mapping.holds and sheet.rows:
        mapping.status = 'MAPPED'
    cells = [Cell(value, 'text') for value in values.values()]
    return replace(sheet, width=sheet.width + len(cells), header=[*sheet.header, *headers],
                   rows=[replace(row, cells=[*row.cells, *cells]) for row in sheet.rows])


def approved_subset(preview, specification, source_rows=None):
    """Use only independently validated master rows; never choose between conflicting entries."""
    if (preview.file.meta.get('conversion', {}).get('workflow') != 'mixed'
            or preview.status != 'HAS_ERRORS' or len(preview.sheets) != 1):
        raise FileError('BAD_COLUMN_OVERRIDES', 'Partial row selection needs a mixed master with conflicting repeated codes.')
    sheet = preview.sheets[0]
    kind = preview.entity.upper()
    duplicate = f'DUPLICATE_{kind}_ID'
    row_errors = {duplicate, f'EXISTING_{kind}_CONFLICT', 'EXISTING_NAME_CONFLICT'}
    errors = [issue for issue in sheet.issues if issue.severity == 'ERROR']
    if any(issue.code not in row_errors or issue.location is None for issue in errors):
        raise FileError('BAD_COLUMN_OVERRIDES', 'Other validation errors require manual review.')
    try:
        rows = {int(row) for row in specification.split(',')} if len(specification) <= 200 else set()
    except ValueError:
        rows = set()
    available = {record.location.row: record for record in sheet.records}
    confirmed = {issue.location.row for issue in sheet.issues
                 if issue.code == f'{kind}_ALREADY_REGISTERED' and issue.location is not None}
    blocked = {issue.location.row for issue in errors}
    master_conflicts = {issue.location.row for issue in errors if issue.code != duplicate}
    deferred = rows & blocked
    if (not rows or not rows <= (available.keys() | confirmed | master_conflicts)
            or deferred and (source_rows is None or not rows <= source_rows or not deferred <= master_conflicts)):
        raise FileError('BAD_COLUMN_OVERRIDES', 'Selected master rows are not valid under the current source and approved references.')
    # Values already approved and proven identical do not create a second record.
    requested = rows - deferred
    rows &= available.keys()
    if deferred and not rows:
        raise FileError('BAD_COLUMN_OVERRIDES', '선택한 원본 행이 기존 승인 마스터와 충돌합니다. 기존 값을 유지합니다.')
    sheet.records = [available[row] for row in sorted(rows)]
    sheet.issues = [issue for issue in sheet.issues if issue.severity != 'ERROR' and
                    (issue.location is None or issue.location.row in requested)]
    sheet.issues.extend(IssueOut(severity='WARNING', code='MASTER_ROW_DEFERRED',
                                 message='기존 승인 마스터와 값이 달라 이 원본 행은 사용자 확인에 남깁니다.',
                                 field=issue.field, location=issue.location, raw_value=issue.raw_value)
                        for issue in errors if issue.location.row in deferred)
    sheet.data_rows = len(requested)
    sheet.valid_records = len(rows)
    sheet.error_rows = 0
    sheet.holds = []
    preview.file.meta['conversion']['selected_source_rows'] = sorted(rows)
    if already_approved := sorted(requested - rows):
        preview.file.meta['conversion']['already_approved_source_rows'] = already_approved
    if deferred:
        preview.file.meta['conversion']['deferred_master_conflict_rows'] = sorted(deferred)
    preview.status = 'READY_FOR_APPROVAL'
    preview.blocking_error_count = 0
    preview.warning_count = len(sheet.issues)
    return preview


def run_preview(filename: str, data: bytes, entity: str = "monthly_demand", default_unit: str | None = None,
                column_overrides: dict[str, str] | None = None, sheet: str | None = None, master: MasterData | None = None,
                *, table_selection: XlsxTableSelection | None = None, parsed: ParsedFile | None = None,
                layout=None, business_evidence=None) -> PreviewOut:
    """FileError 는 그대로 올라간다(API 가 변환). master 를 주면 승인된 제품 마스터와도 대조한다."""
    if entity not in ENTITIES:
        raise ValueError(f"지원하지 않는 entity: {entity}")
    check_core_overrides(column_overrides, entity)
    if column_overrides and VALIDATED_ROWS in column_overrides:
        picks = {key: value for key, value in column_overrides.items() if key != VALIDATED_ROWS}
        full = run_preview(filename, data, entity, default_unit, picks, sheet, master,
                           table_selection=table_selection, parsed=parsed, layout=layout, business_evidence=business_evidence)
        source_rows = None
        concurrent_conflicts = {f'EXISTING_{entity.upper()}_CONFLICT', 'EXISTING_NAME_CONFLICT'}
        if master is not None and any(issue.code in concurrent_conflicts for tab in full.sheets for issue in tab.issues):
            original = run_preview(filename, data, entity, default_unit, picks, sheet,
                                   table_selection=table_selection, parsed=parsed, layout=layout,
                                   business_evidence=business_evidence)
            source_rows = {record.location.row for tab in original.sheets for record in tab.records}
        return approved_subset(full, column_overrides[VALIDATED_ROWS], source_rows)
    if parsed is not None:
        parsed = replace(parsed, meta=dict(parsed.meta))
    elif table_selection is None:
        parsed = parse_file(filename, data)
    else:
        from app.ingest.xlsx_layout import parse_selected_xlsx

        parsed = parse_selected_xlsx(filename, data, table_selection)
    sheets_out: list[SheetOut] = []
    errors = warnings = 0
    for ps in parsed.sheets:
        if sheet is not None and ps.name != sheet:
            continue
        if table_selection:
            from app.ingest.business_conversion import prepare_table

            ps, m = prepare_table(parsed, data, ps, entity, column_overrides, master, layout=layout,
                                  business_evidence=business_evidence)
            ps = apply_supplements(ps, m, column_overrides, entity)
            # Validators use absolute source column numbers for issues and row lookup.
            offset = table_selection.first_col - 1
            if offset:
                ps = replace(ps, width=ps.width + offset,
                             rows=[RawRow(r.row, [Cell(None, 'empty')] * offset + r.cells) for r in ps.rows])
        else:
            m = map_sheet(ps, column_overrides, entity)
            ps = apply_supplements(ps, m, column_overrides, entity)
        v = VALIDATORS[entity](ps, m, default_unit, master) if m.status == "MAPPED" else None
        if v is not None and table_selection:
            for issue in v.issues:
                if issue.location and issue.location.col and issue.location.col > table_selection.last_col:
                    issue.location.col = None  # Derived from the block header, not a data-cell address.
        issues = [IssueOut(severity=i.severity, code=i.code, message=i.message, field=i.field, location=_loc(i.location),
                           raw_value=i.raw_value, evidence=i.evidence) for i in (v.issues if v else [])]
        errors += sum(i.severity == "ERROR" for i in issues)
        warnings += sum(i.severity == "WARNING" for i in issues)
        sheets_out.append(SheetOut(
            name=ps.name, status=m.status, header_rows=ps.header_rows, data_rows=len(ps.rows),
            mapping=[FieldMappingOut(field=f.field, col=f.col, header=f.header, method=f.method, review_required=f.review_required) for f in m.fields.values() if not table_selection or f.col <= table_selection.last_col],
            unmapped_headers=m.unmapped_headers,
            holds=[MappingHoldOut(code=h.code, message=h.message, field=h.field, candidates=h.candidates) for h in m.holds],
            validated=v is not None, error_rows=v.error_rows if v else 0, valid_records=len(v.records) if v else 0, issues=issues,
            records=[_record_out(r) for r in (v.records if v else [])],
        ))
    usable = [s for s in sheets_out if s.status == "MAPPED"]
    holds = [s for s in sheets_out if s.status == "HOLD"]
    if holds or not usable:
        status = "MAPPING_HOLD"          # 매핑이 불확실한 시트가 하나라도 있으면 승인 요청 불가 (조용히 건너뛰지 않는다)
    elif errors:
        status = "HAS_ERRORS"
    else:
        status = "READY_FOR_APPROVAL"
    return PreviewOut(entity=entity, file=FileOut(name=parsed.filename, format=parsed.format, size_bytes=parsed.size_bytes, sha256=parsed.sha256, meta=parsed.meta),
                      status=status, master_data_checked=master is not None, blocking_error_count=errors, warning_count=warnings,
                      sheets=sheets_out, table_selection=table_selection)


def result_digest(preview: PreviewOut, settings: dict | None = None) -> str:
    """검증 결과 전체(상태, 매핑, 이슈, 정규화된 레코드 전부)와 설정의 SHA-256.
    사용자가 화면에서 본 결과와 서버가 승인 시점에 다시 계산한 결과가 같은지 확인하는 데 쓴다. 파일 메타(이름·크기)는 제외."""
    body = preview.model_dump(mode="json", exclude={"file": {"name", "size_bytes", "meta"}})
    canon = json.dumps({"settings": settings or {}, "result": body}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def snapshot(preview: PreviewOut, max_records: int = 100, max_issues: int = 1000) -> dict:
    """화면 표시용 요약: 레코드와 이슈는 앞부분만 남기고 전체 건수를 함께 둔다. 승인 판단에는 쓰지 않는다."""
    d = preview.model_dump(mode="json")
    for s in d["sheets"]:
        s["records_total"] = len(s["records"])
        s["issues_total"] = len(s["issues"])
        s["records"] = s["records"][:max_records]
        s["issues"] = s["issues"][:max_issues]
    return d

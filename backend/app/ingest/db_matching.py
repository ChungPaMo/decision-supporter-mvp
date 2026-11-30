"""Classify, match, convert and validate a workbook without writing a batch."""
from collections import Counter, OrderedDict
from concurrent.futures import Future
import re
from threading import Lock
from typing import Literal

from pydantic import BaseModel

from app.errors import ApiError
from app.ingest import workbook_reference
from app.ingest.business_tables import business_table, purchase_order_report, unsupported_business
from app.ingest.mapping import ABSOLUTE_COLUMN, ENTITY_FIELDS
from app.ingest.parsing import FileError, col_letter, parse_file
from app.ingest.pipeline import PreviewOut, approved_subset, run_preview
from app.ingest.profiling import ScopedMaster
from app.ingest.xlsx_layout import detect_table_candidates, open_selected_workbook
from app.integrations import modules
from app.integrations.upstage import ApprovedSource, ProviderError, check_permission
from contracts.interfaces.ingestion import MappingReply
from contracts.interfaces.xlsx import XlsxTableSelection

REFERENCE_DOCUMENTS = {'MPS', 'MRP', 'RCCP', 'CRP', 'MES'}
SAFE_METHODS = {'STANDARD_EXACT', 'ALIAS_STRONG', 'TABLE_RELATION', 'EVIDENCE_FUSION_V1'}
RECOVERABLE_HOLDS = {'REQUIRED_FIELD_MISSING', 'AMBIGUOUS_COLUMNS', 'DUPLICATE_HEADER'}


class MatchRequests:
    def __init__(self):
        self._results = OrderedDict()
        self._lock = Lock()

    def run(self, key, compute):
        with self._lock:
            result = self._results.get(key)
            owner = result is None
            if owner:
                result = self._results[key] = Future()
            self._results.move_to_end(key)
            while len(self._results) > 512:
                finished = next((k for k, value in self._results.items() if value.done()), None)
                if finished is None:
                    break
                del self._results[finished]
        if owner:
            try:
                result.set_result(compute())
            except Exception as exc:
                # Share the failure with current waiters, but let the next retry recompute.
                with self._lock:
                    del self._results[key]
                result.set_exception(exc)
        return result.result()



class MatchTable(BaseModel):
    status: Literal['MATCHED', 'REVIEW', 'UNSUPPORTED']
    entity: str | None = None
    section: str | None = None
    table_selection: XlsxTableSelection | None = None
    mapping: MappingReply | None = None
    preview: PreviewOut | None = None
    overrides: dict[str, str] = {}
    reason: str = ''


class MatchReply(BaseModel):
    source_sha256: str
    tables_detected: int
    results: list[MatchTable]
    persisted: Literal[False] = False


def bounded_preview(preview):
    for sheet in preview.sheets:
        sheet.issues_total = len(sheet.issues)
        sheet.records_total = len(sheet.records)
        sheet.issues = sheet.issues[:20]
        sheet.records = sheet.records[:10]
    return preview


ARCHIVE_NAMES = {'backup', '이전', '수정전'}
NUMBERED_COPY = re.compile(r'(.+) \((?:[2-9]|[1-9][0-9]+)\)')
LOCAL_SUM = re.compile(r'=SUM\([A-Z]+[0-9]+:[A-Z]+[0-9]+\)', re.I)


def same_sheet_content(source, copy):
    if (source.max_row, source.max_column) != (copy.max_row, copy.max_column):
        return False
    if source.merged_cells != copy.merged_cells:
        return False
    if ({row for row, dim in source.row_dimensions.items() if dim.hidden} !=
            {row for row, dim in copy.row_dimensions.items() if dim.hidden}):
        return False
    if ({(col, dim.min, dim.max) for col, dim in source.column_dimensions.items() if dim.hidden} !=
            {(col, dim.min, dim.max) for col, dim in copy.column_dimensions.items() if dim.hidden}):
        return False
    for original_row, copied_row in zip(source.iter_rows(), copy.iter_rows(), strict=True):
        for original, copied in zip(original_row, copied_row, strict=True):
            if (original.value, original.data_type) != (copied.value, copied.data_type):
                return False
            if original.value is None:
                continue
            if original.number_format != copied.number_format:
                return False
            if original.data_type == 'f' and (not isinstance(original.value, str) or not LOCAL_SUM.fullmatch(original.value)):
                return False
    return True


def proven_archive_sheets(workbook):
    primary, archives = [], {}
    for sheet in workbook.worksheets:
        if sheet.sheet_state != 'visible':
            continue
        named_archive = sheet.title.strip().casefold() in ARCHIVE_NAMES
        numbered = NUMBERED_COPY.fullmatch(sheet.title)
        if named_archive or numbered:
            for original in primary:
                if (named_archive or original.title == numbered[1]) and same_sheet_content(original, sheet):
                    archives[sheet.title] = original.title
                    break
        if sheet.title not in archives and not named_archive:
            primary.append(sheet)
    return archives


def recover_columns(mapping, preview, overrides, existing):
    holds = [hold for sheet in preview.sheets for hold in sheet.holds]
    if not holds or any(hold.code not in RECOVERABLE_HOLDS for hold in holds):
        return {}
    missing = {hold.field for hold in holds if hold.field and hold.field not in overrides}
    if not missing or len(mapping.sheets) != 1:
        return {}
    sheet = mapping.sheets[0]
    reserved = set(sheet.existing_mapping.values()) | set(existing)
    offered = [(item.col, item.suggestions[0].target_field) for item in sheet.suggestions
               if item.col not in reserved and item.suggestions and not item.unresolved_reasons
               and item.suggestions[0].method in SAFE_METHODS and item.suggestions[0].target_field in missing]
    counts = Counter(field for _, field in offered)
    return {field: ABSOLUTE_COLUMN + col_letter(col) for col, field in offered if counts[field] == 1}


def process_core(name, data, parsed, entity, master, dataset_id, settings, provider, match_mapping, external,
                 overrides=None, default_unit=None, include_mapping=True, allow_partial=False, *, layout=None):
    overrides = overrides or {}
    area = parsed.table_selection
    db_master = master.data if master else None

    def validate(picks):
        return run_preview(name, data, entity, default_unit, picks, master=db_master,
                           table_selection=area, parsed=parsed, layout=layout)

    preview = validate(overrides)
    mapping = match_mapping(settings, provider, parsed, entity, dataset_id, master, overrides, False) if include_mapping else None
    if preview.status == 'MAPPING_HOLD' and area and mapping:
        holds = [h for sheet in preview.sheets for h in sheet.holds]
        # A provider cannot supply missing business facts; review only missing column assignments with candidates.
        possible = holds and all(h.code in RECOVERABLE_HOLDS for h in holds) and any(
            c.target_field in {h.field for h in holds}
            for sheet in mapping.sheets for item in sheet.suggestions for c in item.suggestions)
        if possible:
            used = [field.col for sheet in preview.sheets for field in sheet.mapping]
            proposal = recover_columns(mapping, preview, overrides, used)
            if proposal:
                candidate = validate({**overrides, **proposal})
                if candidate.status == 'READY_FOR_APPROVAL':
                    preview, overrides = candidate, {**overrides, **proposal}
            if preview.status == 'MAPPING_HOLD' and external:
                try:
                    check_permission(settings, 'chat', ApprovedSource(dataset_id, parsed.sha256), requested=True)
                except ProviderError:
                    pass
                else:
                    mapping = match_mapping(settings, provider, parsed, entity, dataset_id, master, overrides, True)
                    proposal = recover_columns(mapping, preview, overrides, used)
                    if proposal:
                        candidate = validate({**overrides, **proposal})
                        if candidate.status == 'READY_FOR_APPROVAL':
                            preview, overrides = candidate, {**overrides, **proposal}
    first_hold = next((h.message for sheet in preview.sheets for h in sheet.holds), '')
    first_error = next((i.message for sheet in preview.sheets for i in sheet.issues if i.severity == 'ERROR'), '')
    partial = []
    if allow_partial and preview.status == 'HAS_ERRORS' and preview.file.meta.get('conversion', {}).get('workflow') == 'mixed':
        spec = ','.join(str(record.location.row) for sheet in preview.sheets for record in sheet.records)
        try:
            valid = approved_subset(preview.model_copy(deep=True), spec)
        except FileError:
            pass
        else:
            # A subset can be locally valid while another workbook carries conflicting values for those items.
            # Present the source coordinates for review. The explicit row-selection path still runs all validators.
            partial.append(MatchTable(status='REVIEW', entity=entity, table_selection=area, mapping=mapping,
                preview=bounded_preview(valid.model_copy(update={'status': 'MAPPING_HOLD'})), overrides=overrides,
                reason='표의 중복 품목에 값 충돌이 있습니다. 후보 행의 유효 버전을 확인한 뒤 범위를 직접 지정하세요.'))
    return [*partial, MatchTable(entity=entity, table_selection=area, mapping=mapping, preview=bounded_preview(preview),
                      overrides=overrides, status='MATCHED' if preview.status == 'READY_FOR_APPROVAL' else 'REVIEW',
                      reason=first_hold or first_error)]


def match_document(name, data, category, service, dataset_id, settings, provider, match_mapping, external,
                   selection=None, entity=None, overrides=None, default_unit=None, include_mapping=True):
    args = (name, data, category, service, dataset_id, settings, provider, match_mapping, external,
            selection, entity, overrides, default_unit, include_mapping)
    if name.lower().endswith(('.xlsx', '.xlsm')):
        with open_selected_workbook(name, data) as workbook:
            return _match_document(*args, workbook=workbook)
    return _match_document(*args)


def _match_document(name, data, category, service, dataset_id, settings, provider, match_mapping, external,
                    selection, entity, overrides, default_unit, include_mapping, *, workbook=None):
    whole = None
    areas = []
    archives = {}
    if workbook:
        sha = workbook.sha
        if selection:
            areas = [selection]
        else:
            book = workbook.layout
            archives = proven_archive_sheets(book)
            for sheet in book.worksheets:
                if sheet.sheet_state == 'visible':
                    areas.extend(detect_table_candidates(sheet, sha))
    else:
        whole = parse_file(name, data)
        sha = whole.sha256

    master = None

    def core(parsed, target, scope=None):
        nonlocal master
        if master is None and service:
            with service._tx() as tx:
                master = ScopedMaster(dataset_id, service.approved_master(tx))
        try:
            external_for_table = external and (not scope or scope.sheet not in archives)
            return process_core(name, data, parsed, target, master, dataset_id, settings, provider, match_mapping,
                                external_for_table, overrides, default_unit, include_mapping, allow_partial=entity is None,
                                layout=workbook.layout if scope is not None and workbook else None)
        except FileError as exc:
            return [MatchTable(status='REVIEW', entity=target, table_selection=scope, reason=exc.message)]

    def whole_route():
        # Standard multi-sheet CAPA/Routing files are atomic under the existing registration contract.
        nonlocal whole
        if whole is None:
            whole = parse_file(name, data)
        return modules.registration_route(modules.descriptor(whole))[0]

    def reference(parsed, category=None):
        preview = workbook_reference.preview(parsed, category, overrides, data, layout=workbook.layout if workbook else None)
        if preview is None:
            return None
        failure = next((i.message for sheet in preview.sheets for i in sheet.issues if i.severity == 'ERROR'), '')
        reason = workbook_reference.REFERENCE_REASON
        if partial := preview.file.meta.get('reference_partial'):
            reason = (f"유효 {partial['accepted_rows']}행만 등록합니다. "
                      f"날짜가 역전된 {len(partial['excluded_rows'])}행은 제외했습니다. {reason}")
        return MatchTable(status='MATCHED' if preview.status == 'READY_FOR_APPROVAL' else 'REVIEW',
                          entity=workbook_reference.ENTITY, table_selection=parsed.table_selection,
                          preview=bounded_preview(preview), overrides=overrides or {},
                          reason=failure or reason)

    if entity == workbook_reference.ENTITY:
        if selection is None:
            raise FileError('XLSX_RANGE_INVALID', '원본 업무 자료는 표 범위가 필요합니다.')
        if workbook is None:
            raise FileError('UNSUPPORTED_TYPE', 'Table range selection requires XLSX.', 415)
        parsed = workbook.parse(selection)
        result = reference(parsed)
        if result is None:
            result = MatchTable(status='REVIEW', entity=entity, table_selection=selection,
                                reason='원천 업무 유형 또는 필수 열을 확인하세요.')
        return MatchReply(source_sha256=sha, tables_detected=1, results=[result])

    if entity and entity in ENTITY_FIELDS:
        if selection and workbook is None:
            raise FileError('UNSUPPORTED_TYPE', 'Table range selection requires XLSX.', 415)
        parsed = workbook.parse(selection) if selection else whole or parse_file(name, data)
        return MatchReply(source_sha256=sha, tables_detected=len(areas), results=core(parsed, entity, selection))
    if entity:
        hint_entity, section = entity, None
    else:
        try:
            hint = whole_route() if not selection else None
            if not hint and whole and len(whole.sheets) == 1 and not selection:
                from app.batches.receipts import FIELDS

                headers = {header.name for header in whole.sheets[0].header}
                if {field for field, spec in FIELDS.items() if spec.is_required()} <= headers:
                    entity = 'scheduled_receipt'
        except (FileError, ValueError):
            hint = None  # Valid selected tables remain reviewable.
        hint_entity, section = (hint.entity, hint.sections[0]) if hint else (entity, None)
    if hint_entity:
        if not service:
            result = MatchTable(status='REVIEW', entity=hint_entity, section=section, reason='DB 검증 연결이 필요합니다.')
        else:
            try:
                with service._tx() as tx:
                    preview = service._run(tx, name, data, hint_entity, default_unit, overrides, None)
                result = MatchTable(status='MATCHED' if preview.status == 'READY_FOR_APPROVAL' else 'REVIEW',
                                    entity=hint_entity, section=section, preview=bounded_preview(preview))
            except ApiError as exc:
                result = MatchTable(status='REVIEW', entity=hint_entity, section=section, reason=exc.message)
        return MatchReply(source_sha256=sha, tables_detected=len(areas), results=[result])

    matches = []
    for area in areas or ([None] if whole else []):
        try:
            parsed = workbook.parse(area) if area else whole
            classification = modules.selected_table_classification(modules.classify(modules.descriptor(parsed, 0)), parsed)
            headers = [header.name for header in parsed.sheets[0].header]
            route = business_table(headers) if area else None
            ref = reference(parsed, category) if area and category else None
            if ref is not None:
                if not route and (category in REFERENCE_DOCUMENTS or purchase_order_report(headers)):
                    matches.append(ref)
                    continue
                targets = [classification.recommended_entity] if classification.recommended_entity and not classification.hold else []
                if route == ('mixed', 'product'):
                    targets.append('material')
                candidates = [m for target in targets for m in core(parsed, target, area)]
                matches.extend(candidates)
                if not any(m.status == 'MATCHED' for m in candidates):
                    matches.append(ref)
                continue
            unsupported = unsupported_business(headers) if not route and classification.hold else None
            if unsupported:
                matches.append(MatchTable(status='UNSUPPORTED', table_selection=area,
                                          reason=f'{unsupported} 자료는 현재 등록 대상에 포함되지 않습니다.'))
            elif not route and purchase_order_report(headers):
                matches.append(MatchTable(status='REVIEW', table_selection=area,
                    reason='발주 보고서입니다. 발주 행 식별자, 개정·효력일과 누적 입고량을 확인해야 예정 입고로 등록할 수 있습니다.'))
            elif (category in REFERENCE_DOCUMENTS and not route) or classification.registration_hint:
                matches.append(MatchTable(status='UNSUPPORTED', table_selection=area,
                                          reason='현재 등록 대상 업무와 다른 표입니다.'))
            elif classification.recommended_entity and not classification.hold:
                target = classification.recommended_entity
                matches.extend(core(parsed, target, area))
                if route == ('mixed', 'product'):
                    sheet = parsed.sheets[0]
                    account = next(i for i, header in enumerate(sheet.header) if header.name == '계정구분')
                    if any(row.cells[account].value in ('원재료', '부재료') for row in sheet.rows):
                        matches.extend(core(parsed, 'material', area))
            else:
                matches.append(MatchTable(status='REVIEW', table_selection=area,
                                          reason=next(iter(classification.reasons), '등록 유형과 필수 정보를 확인하세요.')))
        except (FileError, ValueError) as exc:
            matches.append(MatchTable(status='REVIEW', table_selection=area,
                                      reason=exc.message if isinstance(exc, FileError) else '표 머리글과 범위를 확인하세요.'))
    if not matches:
        matches.append(MatchTable(status='REVIEW', reason='자동으로 읽을 수 있는 표를 찾지 못했습니다. 원본 범위를 확인하세요.'))
    for i, match in enumerate(matches):
        if match.table_selection and (original := archives.get(match.table_selection.sheet)):
            matches[i] = MatchTable(status='UNSUPPORTED', entity=match.entity, section=match.section,
                table_selection=match.table_selection, reason=f'내용과 구조가 {original} 시트와 같은 사본은 자동 등록에서 제외합니다.')
    return MatchReply(source_sha256=sha, tables_detected=len(areas), results=matches)

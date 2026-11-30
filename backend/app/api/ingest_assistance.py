"""Read-only ingestion assistance; approval remains exclusively in /batches."""
from functools import partial
from hashlib import sha256
import json
from typing import Annotated
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from app.api.datasets import dataset_context
from app.api.batches import get_service
from app.api.adaptive_mapping import memory_for
from app.api.upstage_dependency import Provider, require_unambiguous_opt_in
from app.config import Settings, get_settings
from app.ingest.db_matching import MatchReply, MatchRequests, match_document
from app.ingest.parsing import MAX_BYTES, FileError
from app.ingest.profiling import ScopedMaster, parse_analysis_file, profile
from app.ingest.recommendation import recommend
from app.ingest.table_mapping_policy import apply_table_policy
from app.ingest.transformation import MAX_FILES, MAX_TOTAL_BYTES, transform
from app.ingest.validation import MasterData
from app.ingest.xlsx_layout import inspect_xlsx
from app.integrations.upstage import ApprovedSource
from app.errors import ERROR_RESPONSES
from contracts.interfaces.ingestion import (ClassifiedMappingReply, Entity, MappingAIReviewStatus, MappingReply,
                                            ProfileReply, SalesTransformPolicy, TransformReply)
from contracts.interfaces.xlsx import XlsxLayoutReply, XlsxTableSelection, XlsxTableSelections

router = APIRouter(prefix='/ingest', tags=['ingest-assistance'], responses=ERROR_RESPONSES)
match_requests = MatchRequests()


def load_master(dataset_id: str = Depends(dataset_context), use_approved_master: bool = Form(False)) -> ScopedMaster | None:
    if not use_approved_master:
        return None
    service = get_service(dataset_id)
    with service._tx() as tx:
        return ScopedMaster(dataset_id, MasterData(
            {product.product_id: product for product in tx.list_known_products()},
            {material.material_id: material for material in tx.list_known_materials()}))


Master = Annotated[ScopedMaster | None, Depends(load_master)]
Dataset = Annotated[str, Depends(dataset_context)]
Config = Annotated[Settings, Depends(get_settings)]


def recommend_for_request(settings, provider, parsed, entity, dataset_id, master, overrides, external_review, *, memory=None):
    def suggest(external):
        reply = mapping_evidence(settings, provider, parsed, entity, dataset_id, master, overrides, external)
        return apply_table_policy(parsed, reply, overrides)

    if not memory:
        return suggest(external_review)
    local, complete = memory.recommend(parsed, suggest(False), overrides)
    if not external_review or complete:
        return local
    return suggest(True)


def mapping_evidence(settings, provider, parsed, entity, dataset_id, master, overrides, external_review):
    if not external_review:
        return recommend(parsed, entity, dataset_id, master, overrides, settings=settings)

    from app.ingest.mapping_fusion_service import review_fusion

    baseline = recommend(parsed, entity, dataset_id, master, overrides)
    source = ApprovedSource(dataset_id, parsed.sha256)
    review = review_fusion(settings, provider, source, True, parsed, baseline, final_mapping=True, overrides=overrides)
    if review is None:
        status = MappingAIReviewStatus(status='BLOCKED', issue='FUSION_SCOPE_UNAVAILABLE')
        return baseline.model_copy(update={'ai_review': status})
    if review.baseline.ai_review is not None:
        return review.baseline
    status = MappingAIReviewStatus(status=review.status, issue=review.issue,
                                   models=[review.run.model] if review.run else [])
    return review.baseline.model_copy(update={'ai_review': status})


def file_error(exc):
    return HTTPException(exc.http_status, {'code': exc.code, 'message': exc.message})


def parse_json_object(value, code):
    if len(value.encode('utf-8')) > 16_384:
        raise HTTPException(413, {'code': 'ANALYSIS_LIMIT', 'message': 'JSON settings exceed 16 KiB.'})
    try:
        def unique_keys(pairs):
            result = {}
            for key, item in pairs:
                if key in result:
                    raise ValueError('Duplicate JSON key')
                result[key] = item
            return result
        parsed = json.loads(value, object_pairs_hook=unique_keys)
        if not isinstance(parsed, dict):
            raise ValueError
        return parsed
    except (ValueError, TypeError, RecursionError):
        raise HTTPException(422, {'code': code, 'message': 'A JSON object is required.'}) from None


def validate_table_selection(body):
    try:
        return XlsxTableSelection.model_validate(body)
    except ValidationError:
        raise HTTPException(422, {'code': 'XLSX_RANGE_INVALID', 'message': 'Specify the workbook SHA, exact sheet name and ordered range.'}) from None


async def optional_range_form(request: Request, key: str, value: str | None) -> str | None:
    supplied = (await request.form()).getlist(key)
    if len(supplied) > 1 or (supplied and value is None):
        raise HTTPException(422, {'code': 'XLSX_RANGE_INVALID', 'message': 'Supply exactly one nonempty range form field.'})
    return value


async def parse_table_selection(request: Request, value: str | None):
    value = await optional_range_form(request, 'table_selection', value)
    return None if value is None else validate_table_selection(parse_json_object(value, 'XLSX_RANGE_INVALID'))


async def parse_transform_selections(request: Request, file_count: int, table_selection: str | None,
                                     table_selections: str | None) -> dict[int, XlsxTableSelection]:
    table_selection = await optional_range_form(request, 'table_selection', table_selection)
    table_selections = await optional_range_form(request, 'table_selections', table_selections)
    if table_selection is not None:
        if file_count != 1 or table_selections is not None:
            raise HTTPException(422, {'code': 'XLSX_RANGE_INVALID', 'message': 'Use one table_selection for one file, or table_selections by source index.'})
        return {0: validate_table_selection(parse_json_object(table_selection, 'XLSX_RANGE_INVALID'))}
    if table_selections is None:
        return {}
    raw = parse_json_object(table_selections, 'XLSX_RANGE_INVALID')
    try:
        indexed = XlsxTableSelections.model_validate(raw).root
    except ValidationError:
        raise HTTPException(422, {'code': 'XLSX_RANGE_INVALID', 'message': 'Each source index must have one valid XLSX range.'}) from None
    selections = {int(index): item for index, item in indexed.items()}
    if selections.keys() - range(file_count):
        raise HTTPException(422, {'code': 'XLSX_RANGE_INVALID', 'message': 'Each selection must name an uploaded source index.'})
    return selections


@router.post('/xlsx-layout', response_model=XlsxLayoutReply, summary='List worksheets and inspect a bounded source cell window')
async def xlsx_layout(file: UploadFile = File(...), sheet: str | None = Query(None, min_length=1, max_length=31),
                      row_start: int = Query(1, ge=1, le=100_000), row_limit: int = Query(20, ge=1, le=50),
                      col_start: int = Query(1, ge=1, le=64), col_limit: int = Query(16, ge=1, le=32),
                      detect_tables: bool = Query(False, description='Suggest bounded table ranges in the selected or all visible worksheets')):
    try:
        return await run_in_threadpool(inspect_xlsx, file.filename or '', await file.read(MAX_BYTES + 1), sheet,
                                       row_start, row_limit, col_start, col_limit, detect_tables=detect_tables)
    except FileError as exc:
        raise file_error(exc) from None


@router.post('/profile', response_model=ProfileReply, summary='Bounded column profile; no persistence or approval')
async def profile_file(request: Request, dataset_id: Dataset, master: Master, file: UploadFile = File(...), include_samples: bool = Form(False),
                       table_selection: str | None = Form(None, description='JSON XlsxTableSelection for an explicit XLSX range')):
    data = await file.read(MAX_BYTES + 1)
    try:
        return profile(parse_analysis_file(file.filename or '', data, await parse_table_selection(request, table_selection)),
                       dataset_id, master, include_samples=include_samples)
    except FileError as exc:
        raise file_error(exc) from None


@router.post('/mapping-suggestions', response_model=MappingReply, summary='Reviewable top-3 mapping candidates; never auto-applied')
async def mapping_suggestions(request: Request, dataset_id: Dataset, master: Master, settings: Config, provider: Provider,
                              file: UploadFile = File(...), external_review: bool = Form(False),
                              entity: Entity = Form('monthly_demand'), column_overrides: str = Form('{}'),
                              table_selection: str | None = Form(None, description='JSON XlsxTableSelection for an explicit XLSX range')):
    await require_unambiguous_opt_in(request)
    overrides = parse_json_object(column_overrides, 'BAD_COLUMN_OVERRIDES')
    if not all(isinstance(key, str) and isinstance(value, str) and len(value) <= 200 for key, value in overrides.items()):
        raise HTTPException(422, {'code': 'BAD_COLUMN_OVERRIDES', 'message': 'Mapping values must be bounded column names/letters.'})
    data = await file.read(MAX_BYTES + 1)
    try:
        selection = await parse_table_selection(request, table_selection)
        parsed = await run_in_threadpool(parse_analysis_file, file.filename or '', data, selection)
        return await run_in_threadpool(recommend_for_request, settings, provider, parsed, entity, dataset_id, master,
                                       overrides, external_review, memory=memory_for(request))
    except FileError as exc:
        raise file_error(exc) from None


@router.post('/transform-preview', response_model=TransformReply, summary='Synthetic sales policy preview; no batch creation or approval')
async def transform_preview(request: Request, dataset_id: Dataset, master: Master, policy: str = Form(...), files: list[UploadFile] = File(...),
                            table_selection: str | None = Form(None, description='JSON XlsxTableSelection when exactly one file is uploaded'),
                            table_selections: str | None = Form(None, description='JSON object from zero-based upload index to XlsxTableSelection'),
                            offset: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=500)):
    body = parse_json_object(policy, 'TRANSFORM_POLICY_INVALID')
    try:
        recipe = SalesTransformPolicy.model_validate(body)
    except ValidationError:
        raise HTTPException(422, {'code': 'TRANSFORM_POLICY_INVALID', 'message': 'Unsupported or invalid synthetic transformation policy.'}) from None
    if recipe.dataset_id != dataset_id:
        raise HTTPException(409, {'code': 'DATASET_MISMATCH', 'message': 'Policy and selected dataset must agree.'})
    if len(files) > MAX_FILES:
        raise HTTPException(413, {'code': 'ANALYSIS_LIMIT', 'message': 'At most 8 source files.'})
    selections = await parse_transform_selections(request, len(files), table_selection, table_selections)
    data, total = [], 0
    for file in files:
        content = await file.read(MAX_BYTES + 1)
        total += len(content)
        if len(content) > MAX_BYTES or total > MAX_TOTAL_BYTES:
            raise HTTPException(413, {'code': 'FILE_TOO_LARGE', 'message': '10 MiB per file / 50 MiB combined maximum.'})
        data.append((file.filename or '', content))
    try:
        return transform(data, recipe, master, offset=offset, limit=limit, selections=selections)
    except FileError as exc:
        raise file_error(exc) from None


@router.post('/classified-mapping', response_model=ClassifiedMappingReply,
             summary='Classify then suggest columns; HOLD requires explicit entity selection or sales transformation')
async def classified_mapping(request: Request, dataset_id: Dataset, master: Master, settings: Config, provider: Provider,
                             file: UploadFile = File(...), external_review: bool = Form(False),
                             entity: Entity | None = Form(None), column_overrides: str = Form('{}'),
                             sample_row_limit: int = Form(0, ge=0, le=20),
                             table_selection: str | None = Form(None, description='JSON XlsxTableSelection for an explicit XLSX range')):
    from app.integrations import modules
    await require_unambiguous_opt_in(request)
    overrides = parse_json_object(column_overrides, 'BAD_COLUMN_OVERRIDES')
    if not all(isinstance(value, str) and len(value) <= 200 for value in overrides.values()):
        raise HTTPException(422, {'code': 'BAD_COLUMN_OVERRIDES', 'message': 'Bounded column references required.'})
    try:
        selection = await parse_table_selection(request, table_selection)
        parsed = parse_analysis_file(file.filename or '', await file.read(MAX_BYTES + 1), selection)
        try:
            classification = modules.classify(modules.descriptor(parsed, sample_row_limit)).model_copy(
                update={'table_selection': parsed.table_selection})
        except ValidationError:
            raise HTTPException(422, {'code': 'REQUEST_INVALID', 'message': 'Classification descriptor exceeds bounded limits.'}) from None
        classification = modules.selected_table_classification(classification, parsed)
        selected = entity or (classification.recommended_entity if not classification.hold else None)
        if selected is None and overrides:
            raise HTTPException(422, {'code': 'BAD_COLUMN_OVERRIDES', 'message': 'Choose an entity before specifying columns.'})
        mapping = await run_in_threadpool(recommend_for_request, settings, provider, parsed, selected, dataset_id,
                                         master, overrides, external_review, memory=memory_for(request)) if selected else None
        return ClassifiedMappingReply(dataset_id=dataset_id, source_sha256=parsed.sha256, classification=classification,
            selected_entity=selected, selection_method='USER_SELECTION' if entity else 'CLASSIFIER_RECOMMENDATION' if selected else 'REQUIRED',
            mapping=mapping, next_action='REVIEW_MAPPING' if selected else 'SELECT_ENTITY_OR_TRANSFORM')
    except FileError as exc:
        raise file_error(exc) from None



@router.post('/db-match', response_model=MatchReply,
             summary='Detect, match and validate a document without creating or approving a batch')
async def db_match(request: Request, dataset_id: Dataset, settings: Config, provider: Provider,
                   file: UploadFile = File(...), category: str = Form('', max_length=30),
                   match_id: str | None = Form(None, pattern=r'^[a-zA-Z0-9-]{1,80}$'),
                   external_review: bool = Form(False), entity: str | None = Form(None),
                   column_overrides: str = Form('{}'), default_unit: str | None = Form(None, max_length=12),
                   include_mapping: bool = Form(True), table_selection: str | None = Form(None)):
    from app.batches.service import BATCH_ENTITIES, RANGE_ENTITIES

    await require_unambiguous_opt_in(request)
    overrides = parse_json_object(column_overrides, 'BAD_COLUMN_OVERRIDES')
    if not all(isinstance(value, str) and len(value) <= 200 for value in overrides.values()):
        raise HTTPException(422, {'code': 'BAD_COLUMN_OVERRIDES', 'message': 'Bounded column references required.'})
    selection = await parse_table_selection(request, table_selection)
    if (entity and entity not in BATCH_ENTITIES) or (selection and entity and entity not in RANGE_ENTITIES):
        raise HTTPException(422, {'code': 'UNSUPPORTED_ENTITY', 'message': 'This entity does not support the requested match scope.'})
    initial = not (entity or selection or overrides or default_unit or not include_mapping)
    external = external_review and match_id is not None and initial
    name = file.filename or ''
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, {'code': 'FILE_TOO_LARGE', 'message': 'At most 10 MiB per document.'})
    service = get_service(dataset_id) if settings.persistence != 'disabled' else None
    memory = memory_for(request)
    recommender = partial(recommend_for_request, memory=memory) if memory else recommend_for_request
    compute = partial(match_document, name, data, category, service, dataset_id, settings, provider,
                      recommender, external, selection, entity,
                      overrides, default_unit, include_mapping)
    try:
        if match_id and not memory:
            key = (dataset_id, match_id, name, sha256(data).hexdigest(), category, external, settings.persistence,
                   selection.model_dump_json() if selection else None, entity, tuple(sorted(overrides.items())),
                   default_unit, include_mapping)
            return await run_in_threadpool(match_requests.run, key, compute)
        return await run_in_threadpool(compute)
    except FileError as exc:
        raise file_error(exc) from None

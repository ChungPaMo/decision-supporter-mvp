"""Serve read-only mapping candidates without coupling uploads to model or provider state."""
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import logging
from threading import BoundedSemaphore

from app.ingest.parsing import Cell
from app.ingest.profiling import profile
from app.integrations.upstage import ProviderError, check_permission
from contracts.interfaces.ai_ingestion import AIColumnReview, AIMappingReply
from contracts.interfaces.ingestion import MappingCandidate
from contracts.mapping_review import SOLAR_PREVIEW, decode_mapping


LOG = logging.getLogger(__name__)
METHOD = 'EVIDENCE_FUSION_V1'
SCOPES = {'bom', 'inventory'}
MAX_COLUMNS = 32
MAX_ROWS = 2500
SAMPLE_ROWS = 14
MINI_MODEL = 'solar-mini4-260922'
PRO_MODEL = 'solar-pro4-260806'
MODEL_SLOT = BoundedSemaphore(1)


def eligible(settings, parsed, dataset_id, entity):
    return (settings.ai_mapping_fusion_enabled and dataset_id in settings.ai_mapping_fusion_datasets
            and parsed.format == 'xlsx' and parsed.table_selection is not None and entity in SCOPES
            and len(parsed.sheets) == 1 and 0 < len(parsed.sheets[0].header) <= MAX_COLUMNS
            and 0 < len(parsed.sheets[0].rows) <= MAX_ROWS)


@lru_cache(maxsize=1)
def get_model(directory):
    if directory is not None and directory.is_absolute() and not str(directory).startswith(('\\\\', '//')):
        try:
            from app.ingest.mapping_fusion_models import FrozenModels

            return FrozenModels(directory)
        except Exception as exc:
            LOG.warning('Mapping fusion model unavailable (%s)', type(exc).__name__)
    return None


@dataclass
class LocalEvidence:
    rows: list
    profiles: list
    exact: list
    local: list
    neural: list
    verifier: list
    observed: list
    free: list


def local_evidence(settings, parsed, baseline, stats=None):
    # No upload-derived input is cached. Only the verified, request-independent weights are shared.
    if not MODEL_SLOT.acquire(blocking=False):
        return None
    try:
        model = get_model(settings.ai_mapping_fusion_model_dir)
        if model is None:
            return None
        from app.ingest.mapping import ENTITY_FIELDS, norm_header
        from app.ingest.mapping_fusion import (
            assign, choose, direct_decisions, local_options, relation_recovery, structural_anchors,
        )
        from app.ingest.mapping_fusion_rules import enforce_observed_roles, observations, observe, verify

        sheet = parsed.sheets[0]
        stats = stats if stats is not None else profile(parsed, baseline.dataset_id).sheets[0].columns
        counts = Counter(norm_header(h.display) for h in sheet.header)
        locked = {col: f for f, col in baseline.sheets[0].existing_mapping.items()}
        rows, exact = [], []
        for i, (header, column) in enumerate(zip(sheet.header, stats, strict=True)):
            cells = [row.cells[i] if i < len(row.cells) else Cell(None, 'empty') for row in sheet.rows]
            observation = observe(cells)
            guard = {f: verify(f, header, column, observation, duplicate=counts[norm_header(header.display)] > 1)
                     for f in ENTITY_FIELDS[baseline.entity]}
            # Range selection supplies the actual table. The worksheet/file name is never a model input.
            rows.append({'scope': baseline.entity, 'header': header.display, 'title': header.group or '',
                         'sample': [c.value for c in cells[:SAMPLE_ROWS]], 'guard': guard})
            exact.append(locked.get(header.col))
        rows = enforce_observed_roles(rows)
        safe_exact = [f if row['guard'].get(f, 'BLOCKED') is None else None
                      for row, f in zip(rows, exact, strict=True)]
        neural, verifier = model.predict(rows)
        anchors = structural_anchors(rows, safe_exact, neural, verifier)
        local = direct_decisions(rows, local_options(rows, neural, verifier), 0., anchors)
        local = relation_recovery(rows, local, neural, verifier)
        observed = observations(rows, anchors, local, neural, verifier, scoped=True)
        free_challenge = assign(observed, [], mode='listwise', local_floor=.96, provider_floor=.42)[0]
        free, _ = choose(observed, local, free_challenge, [{} for _ in rows])
        return LocalEvidence(rows, stats, anchors, local, neural, verifier, observed, free)
    except Exception as exc:
        # The baseline has already succeeded. Avoid retry loops and never log upload values or provider bodies.
        LOG.warning('Mapping fusion inference unavailable (%s)', type(exc).__name__)
        return None
    finally:
        MODEL_SLOT.release()


def as_suggestions(baseline, picks, observed):
    local = baseline.sheets[0]
    reserved = set(local.existing_mapping)
    columns = set(local.existing_mapping.values())
    updated = []
    for column, field, evidence in zip(local.suggestions, picks, observed, strict=True):
        if (field not in evidence['roles'] or evidence['nonmap'] or evidence['transform']
                or field in reserved or column.col in columns
                or 'SOURCE_ROLE_CONTRADICTION_REQUIRES_REVIEW' in column.unresolved_reasons):
            updated.append(column)
            continue
        suggestion = MappingCandidate(target_field=field, method=METHOD, evidence=[
            'FROZEN_MODEL_AND_TABLE_EVIDENCE', 'LOCAL_REGISTRATION_GUARDS_PASSED', 'USER_CONFIRMATION_REQUIRED',
        ])
        updated.append(column.model_copy(update={'suggestions': [
            suggestion, *(c for c in column.suggestions if c.target_field != field),
        ][:3]}))
    return baseline.model_copy(update={'sheets': [local.model_copy(update={'suggestions': updated})]})


def recommend_fusion(settings, parsed, baseline, stats):
    local = local_evidence(settings, parsed, baseline, stats)
    return as_suggestions(baseline, local.free, local.observed) if local else baseline


def solar_view(settings, provider, source, requested, parsed, baseline, local, active):
    from app.ingest.ai_mapping import build_request, fingerprint
    from contracts.mapping_review import mapping_schema

    columns = [{'id': str(h.col), 'header': h.display[:200], 'types': p.type_candidates,
                'missing_ratio': p.empty_ratio, 'format_match_rates': p.format_match_rates}
               for h, p in zip(parsed.sheets[0].header, local.profiles, strict=True)]
    locked = {str(baseline.sheets[0].suggestions[i].col): field
              for i, field in enumerate(local.exact) if field}
    selected = {columns[i]['id']: i for i in active}
    # Only headers, bounded aggregate types/formats and same-table candidate roles leave the process.
    config = settings.model_copy(update={'ai_mapping_strategy': 'concept'})
    request = build_request(config, baseline.entity, columns, list(selected), locked, {})
    allowed = {key: set(local.observed[i]['roles']) - set(locked.values()) for key, i in selected.items()}
    schema = mapping_schema(allowed, request.vocabulary, keyed=True)
    response = provider.chat(source, requested=requested, system=request.system, data=request.data,
                             schema=schema, max_tokens=128 + 40 * len(selected))
    run = response.run.model_copy(update={'prompt_version': settings.ai_mapping_prompt_version,
        'knowledge_version': settings.ai_mapping_knowledge_version,
        'prompt_sha256': fingerprint({'system': request.system, 'output': 'keyed-column-enum-v1'}),
        'knowledge_sha256': request.knowledge_sha256})
    decoded = decode_mapping(response.body, response.endpoint, allowed, request.vocabulary, keyed=True)
    if decoded.fatal or decoded.issues:
        raise ProviderError('UPSTAGE_RESPONSE_FORMAT', request_id=run.request_id)
    claims = {}
    for key, potential in decoded.values.items():
        concept = decoded.concepts[key]
        if potential or concept in {'NON_MAPPING', 'NEEDS_TRANSFORM'}:
            claims[selected[key]] = potential or concept
    return claims, run


def external_decisions(settings, provider, source, requested, parsed, baseline, local, active):
    from app.ingest.mapping_fusion import assign, choose, decide, relation_recovery, unresolved

    views, staged = [], []
    run = None
    for family, model in (('preview', SOLAR_PREVIEW), ('mini', MINI_MODEL), ('pro', PRO_MODEL)):
        config = settings.model_copy(update={'ai_mapping_model': model})
        try:
            view, run = solar_view(config, provider.with_settings(config), source, requested, parsed, baseline, local, active)
        except ProviderError as exc:
            return None, run, exc
        views.append((family, view))
        if family != 'mini':
            staged.append(view)
        reference = decide(local.rows, local.local, local.exact, local.neural, local.verifier, views, active)[0]
        challenger = assign(local.observed, staged, mode='listwise', local_floor=.96, provider_floor=.42)[0]
        if not (unresolved(local.rows, reference, active, views)
                or unresolved(local.rows, challenger, active, views)):
            break
    reference = relation_recovery(local.rows, reference, local.neural, local.verifier,
                                  [[v.get(i) for i in range(len(local.rows))] for _, v in views])
    claims = [{} for _ in local.rows]
    for family, view in views:
        for i, field in view.items():
            claims[i].setdefault(family, set()).add(field)
    return choose(local.observed, reference, challenger, claims)[0], run, None


def review_fusion(settings, provider, source, requested, parsed, baseline):
    if not eligible(settings, parsed, baseline.dataset_id, baseline.entity):
        return None
    local = local_evidence(settings, parsed, baseline)
    if local is None:
        return AIMappingReply(baseline=baseline, status='UNAVAILABLE', issue='LOCAL_FUSION_UNAVAILABLE', strategy=METHOD)
    enhanced = as_suggestions(baseline, local.free, local.observed)
    reply = AIMappingReply(baseline=enhanced, status='DISABLED', issue='FUSION_SOLAR_DISABLED', strategy=METHOD)
    if not settings.ai_mapping_fusion_solar_enabled:
        return reply
    try:
        check_permission(settings, 'chat', source, requested=requested)
    except ProviderError as exc:
        status = 'DISABLED' if exc.code == 'AI_DISABLED' else 'BLOCKED'
        return reply.model_copy(update={'status': status, 'issue': exc.code})
    if len(local.rows) > settings.ai_mapping_max_columns:
        return reply.model_copy(update={'status': 'BLOCKED', 'issue': 'UPSTAGE_COLUMN_LIMIT'})

    from app.ingest.mapping_fusion import assign, needs_review, review

    _, _, local_offers = assign(local.observed, [], mode='listwise', local_floor=.96, provider_floor=.42)
    active = review(local.observed, local.free, local_offers)
    if not active or not needs_review(local.observed, local.free):
        return reply.model_copy(update={'status': 'NOT_NEEDED', 'issue': None})
    picks, run, failure = external_decisions(settings, provider, source, requested, parsed, baseline, local, active)
    if failure:
        return reply.model_copy(update={'status': 'UNAVAILABLE', 'issue': failure.code,
                                       'error_request_id': failure.request_id,
                                       'retry_after_seconds': failure.retry_after, 'run': run})

    shadow = as_suggestions(baseline, picks, local.observed)
    free = enhanced.sheets[0].suggestions
    candidates = []
    for col, local_col, pick in zip(shadow.sheets[0].suggestions, free, picks, strict=True):
        new = next((s for s in col.suggestions if s.method == METHOD and s.target_field == pick), None)
        baseline_role = next((s.target_field for s in local_col.suggestions if s.method == METHOD), None)
        if new and pick != baseline_role:
            candidates.append(AIColumnReview(source_id=str(col.col), col=col.col, source_column=col.source_column,
                              target_field=pick, source='AI_SOLAR', validation='REVIEWABLE',
                              reason='FUSION_EXTERNAL_AND_LOCAL_CHECKS_PASSED'))
    return reply.model_copy(update={'status': 'REVIEW' if candidates else 'HOLD', 'issue': None,
                                   'sheet': parsed.sheets[0].name, 'columns': candidates, 'run': run})

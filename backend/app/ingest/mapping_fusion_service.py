"""Serve read-only mapping candidates without coupling uploads to model or provider state."""
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import logging
import re
from threading import BoundedSemaphore

from app.ingest.mapping import UNMAP_FIELD
from app.ingest.parsing import Cell
from app.ingest.table_mapping_policy import apply_table_policy
from app.ingest.profiling import profile
from app.integrations.upstage import ProviderError, check_permission
from contracts.interfaces.ai_ingestion import AIColumnReview, AIMappingReply
from contracts.interfaces.ingestion import MappingAIReviewStatus, MappingCandidate
from contracts.mapping_review import SOLAR_PREVIEW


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
    return (settings.ai_mapping_fusion_enabled and (dataset_id in settings.ai_mapping_fusion_datasets
            or re.fullmatch(r'UPLOAD-[A-F0-9]{32}', dataset_id))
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


def as_suggestions(baseline, picks, observed, *, claims=None, verdicts=None, omitted_fields=()):
    local = baseline.sheets[0]
    reserved = set(local.existing_mapping) | set(omitted_fields)
    columns = set(local.existing_mapping.values())
    updated = []
    for i, (column, field, evidence) in enumerate(zip(local.suggestions, picks, observed, strict=True)):
        if column.col in columns or {'SOURCE_ROLE_CONTRADICTION_REQUIRES_REVIEW', 'COLUMN_EXCLUDED'}.intersection(column.unresolved_reasons):
            updated.append(column)
            continue
        reasons = list(column.unresolved_reasons)
        families = claims[i] if claims is not None else {}
        # Review alternatives stay separate from the final recommendation.
        if (field not in evidence['roles'] or evidence['nonmap'] or evidence['transform']
                or field in reserved):
            if claims is not None:
                votes = Counter(observation for seen in families.values() for observation in seen)
                derived = verdicts and any(index == i and result == 'DERIVED' for (index, _), result in verdicts.items())
                reason = ('AI_TRANSFORM_REQUIRED' if evidence['transform'] or derived or votes['NEEDS_TRANSFORM'] >= 2 else
                          'AI_NON_MAPPING' if evidence['nonmap'] or votes['NON_MAPPING'] >= 2 else 'AI_REVIEW_HOLD')
                reasons.append(reason)
            updated.append(column.model_copy(update={'unresolved_reasons': reasons}))
            continue
        signals = ['FROZEN_MODEL_AND_TABLE_EVIDENCE', 'LOCAL_REGISTRATION_GUARDS_PASSED', 'USER_CONFIRMATION_REQUIRED']
        for family, observations in sorted(families.items()):
            if field in observations:
                signals.append(f'SOLAR_ROLE_SUPPORT:{family}')
            if observations - {field}:
                signals.append(f'SOLAR_COMPETING_EVIDENCE:{family}')
        if verdicts and verdicts.get((i, field)) == 'DIRECT':
            signals.append('SOLAR_CANDIDATE_VERIFIED:pro')
        suggestion = MappingCandidate(target_field=field, method=METHOD, evidence=signals)
        updated.append(column.model_copy(update={'suggestions': [
            suggestion, *(c for c in column.suggestions if c.target_field != field),
        ][:3]}))
    return baseline.model_copy(update={'sheets': [local.model_copy(update={'suggestions': updated})]})


def recommend_fusion(settings, parsed, baseline, stats, omitted_fields=()):
    local = local_evidence(settings, parsed, baseline, stats)
    return as_suggestions(baseline, local.free, local.observed, omitted_fields=omitted_fields) if local else baseline


def external_decisions(settings, provider, source, requested, parsed, baseline, local, active):
    from app.ingest.mapping_fusion import (OTHER, apply_typed, assign, choose, decide, relation_recovery, review,
                                           unresolved, view_support)
    from app.ingest.mapping_fusion_solar import solar_view, table_context

    models = {'preview': SOLAR_PREVIEW, 'mini': MINI_MODEL, 'pro': PRO_MODEL}
    context = table_context(parsed, baseline, local)
    views, staged, runs = [], [], []
    verdicts = {}
    observed = local.observed
    rows = [col['row'] for col in observed]

    def call(family, targets, *, style='direct', pairs=None):
        model = models[family]
        config = settings.model_copy(update={'ai_mapping_model': model})
        view, run = solar_view(config, provider.with_settings(config), source, requested, baseline, local,
                               context, targets, style=style, pairs=pairs)
        if run:
            runs.append(run)
        if style != 'candidate':
            views.append((family, view))
        return view

    def reference_picks():
        return decide(rows, local.local, local.exact, local.neural, local.verifier, views, active)[0]

    def challenger_picks():
        return assign(observed, staged, mode='listwise', local_floor=.96, provider_floor=.42)

    def disputed(reference):
        return [i for i in active if unresolved(rows, reference, [i], views)]

    try:
        preview = call('preview', active)
        staged.append(preview)
        reference = reference_picks()
        challenger, _, offers = challenger_picks()
        staged_disputes = set(active) & set(review(observed, challenger, offers, preview))
        if disputed(reference):
            call('mini', active)
            reference = reference_picks()
        if disputed(reference) or staged_disputes:
            staged.append(call('pro', active))
            reference = reference_picks()
            challenger = challenger_picks()[0]
        targets = [i for i in disputed(reference)
                   if set(observed[i]['roles']) & view_support(views, i)[0].keys()
                   or any(observed[i]['stat'][role] >= .42 for role in observed[i]['roles'])]
        if targets:
            for style in ('inverse', 'specialist'):
                for family in ('preview', 'pro'):
                    call(family, targets, style=style)
            reference = reference_picks()
        pairs = {}
        for i in active:
            old = reference[i]
            families, _, _ = view_support(views, i)
            roles = [role for role in observed[i]['roles'] if role in families or role == old
                     or local.neural[i].get(role, 0.) >= .50]
            # The model must see a competing hypothesis or a supported, unfilled role.
            if (old and len(roles) < 2 and not (set(families) & OTHER)) or not roles:
                continue
            for role in roles:
                pairs[f'{context[0][i]}:{role}'] = (i, role)
        if pairs:
            verdicts = call('pro', active, style='candidate', pairs=pairs)
            reference = apply_typed(rows, reference, local.exact, local.neural, local.verifier, views, active, verdicts)
    except ProviderError as exc:
        return None, runs, exc, None, None

    claims = [{} for _ in rows]
    for family, view in views:
        for i, field in view.items():
            claims[i].setdefault(family, set()).add(field)
    independent = [[next(iter(roles)) if len(roles := column.get(family, ())) == 1 else None
                    for column in claims] for family in models]
    reference = relation_recovery(rows, reference, local.neural, local.verifier, independent)
    return choose(observed, reference, challenger, claims)[0], runs, None, claims, verdicts


def review_fusion(settings, provider, source, requested, parsed, baseline, *, final_mapping=False, overrides=None):
    if not eligible(settings, parsed, baseline.dataset_id, baseline.entity):
        return None
    local = local_evidence(settings, parsed, baseline)
    if local is None:
        fallback = baseline if final_mapping else apply_table_policy(parsed, baseline, overrides)
        return AIMappingReply(baseline=fallback, status='UNAVAILABLE', issue='LOCAL_FUSION_UNAVAILABLE', strategy=METHOD)
    omitted_fields = {field for field, ref in (overrides or {}).items() if ref == UNMAP_FIELD}
    enhanced = as_suggestions(baseline, local.free, local.observed, omitted_fields=omitted_fields)
    visible_local = apply_table_policy(parsed, enhanced, overrides)
    reply = AIMappingReply(baseline=enhanced if final_mapping else visible_local, status='DISABLED', issue='FUSION_SOLAR_DISABLED', strategy=METHOD)
    if not settings.ai_mapping_fusion_solar_enabled:
        return reply
    try:
        check_permission(settings, 'chat', source, requested=requested)
    except ProviderError as exc:
        status = 'DISABLED' if exc.code == 'AI_DISABLED' else 'BLOCKED'
        return reply.model_copy(update={'status': status, 'issue': exc.code})
    if len(local.rows) > settings.ai_mapping_max_columns:
        return reply.model_copy(update={'status': 'BLOCKED', 'issue': 'UPSTAGE_COLUMN_LIMIT'})

    from app.ingest.mapping_fusion import VULNERABLE, assign, needs_review, review, review_targets

    _, _, local_offers = assign(local.observed, [], mode='listwise', local_floor=.96, provider_floor=.42)
    primary = review_targets(local.rows, local.local, local.exact, local.neural, local.verifier)
    staged = review(local.observed, local.free, local_offers)
    targets = set(primary) | (set(staged) if needs_review(local.observed, local.free) else set())
    for i, (col, role) in enumerate(zip(local.observed, local.free, strict=True)):
        if role in VULNERABLE and any(field != role and word >= col['words'].get(role, 0.) + .44
                                      for field, word in col['words'].items()):
            targets.add(i)
    active = [i for i in sorted(targets) if local.observed[i]['roles'] and not (
        local.observed[i]['exact'] or local.observed[i]['transform'] or local.observed[i]['nonmap'])]
    if not active:
        return reply.model_copy(update={'status': 'NOT_NEEDED', 'issue': None})
    picks, runs, failure, claims, verdicts = external_decisions(settings, provider, source, requested, parsed, baseline, local, active)
    run = runs[-1] if runs else None
    if failure:
        LOG.warning('Mapping Solar review fell back to local (%s)', failure.code)
        return reply.model_copy(update={'status': 'UNAVAILABLE', 'issue': failure.code,
                                       'error_request_id': failure.request_id,
                                       'retry_after_seconds': failure.retry_after, 'run': run})

    shadow = as_suggestions(baseline, picks, local.observed, claims=claims, verdicts=verdicts,
                            omitted_fields=omitted_fields)
    visible = apply_table_policy(parsed, shadow, overrides)
    free = visible_local.sheets[0].suggestions
    candidates = []
    for col, local_col, pick in zip(visible.sheets[0].suggestions, free, picks, strict=True):
        new = next((s for s in col.suggestions if s.method == METHOD and s.target_field == pick), None)
        baseline_role = next((s.target_field for s in local_col.suggestions if s.method == METHOD), None)
        if new and pick != baseline_role:
            candidates.append(AIColumnReview(source_id=str(col.col), col=col.col, source_column=col.source_column,
                              target_field=pick, source='AI_SOLAR', validation='REVIEWABLE',
                              reason='FUSION_EXTERNAL_AND_LOCAL_CHECKS_PASSED'))
    def fused_role(column):
        return next((suggestion.target_field for suggestion in column.suggestions if suggestion.method == METHOD), None)

    final = visible.sheets[0].suggestions
    status = 'REVIEW' if any(fused_role(final[i]) for i in active) else 'HOLD'
    if final_mapping:
        audit = MappingAIReviewStatus(status=status, models=list(dict.fromkeys(run.model for run in runs)),
                                     changed_columns=sum(fused_role(a) != fused_role(b)
                                                         for a, b in zip(free, final, strict=True)))
        reply.baseline = shadow.model_copy(update={'ai_review': audit})
    else:
        reply.baseline = visible_local
    return reply.model_copy(update={'status': status if final_mapping else 'REVIEW' if candidates else 'HOLD',
                                   'issue': None, 'sheet': parsed.sheets[0].name, 'columns': candidates, 'run': run})

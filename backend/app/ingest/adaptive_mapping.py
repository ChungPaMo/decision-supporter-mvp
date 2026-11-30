"""Approved workbook evidence scoped to an authenticated organization."""
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from hashlib import sha256
import json
import re
import unicodedata

from sqlalchemy import text

from app.errors import ApiError, ErrorCode
from app.ingest.mapping import ENTITY_FIELDS, UNMAP_FIELD, excluded_columns
from app.ingest.parsing import FileError, col_letter, parse_file
from app.ingest.xlsx_layout import parse_selected_xlsx
from contracts.interfaces.ingestion import MappingCandidate
from contracts.interfaces.xlsx import XlsxTableSelection


POLICY_VERSION = 'selected-table-mapping-v1'
PROFILE_VERSION = 1
HISTORY_METHOD = 'APPROVED_HISTORY'
SIMILAR_METHOD = 'APPROVED_HISTORY_SIMILAR'
TRUSTED_METHODS = {'STANDARD_EXACT', 'ALIAS_STRONG', 'TABLE_RELATION', 'EVIDENCE_FUSION_V1'}
GUARDED_COLUMN = re.compile(r'TRANSFORM|CONTRADICTION|LOCALE|EMPTY_COLUMN|DUPLICATE|COLUMN_EXCLUDED', re.I)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def identity(value):
    return sha256(canonical(value).encode()).hexdigest()


def normalized(label):
    # Preserve symbols such as '%' and unit suffixes, which can change business meaning.
    return ' '.join(unicodedata.normalize('NFKC', label or '').casefold().split())


def schema_profile(entity, sheet):
    kinds = [set() for _ in sheet.header]
    for row in sheet.rows:
        for i, cell in enumerate(row.cells[:len(kinds)]):
            if cell.value not in (None, ''):
                kinds[i].add(cell.kind)
    return {'version': PROFILE_VERSION, 'entity': entity, 'header_depth': len(sheet.header_rows),
            'headers': [[normalized(header.name), normalized(header.group), sorted(kind)]
                        for header, kind in zip(sheet.header, kinds, strict=True)]}


def selection_key(selection, sheet=None):
    return identity(selection.model_dump(mode='json') if selection else {'sheet': sheet})


def comparable(profile):
    return (profile and profile['version'] == PROFILE_VERSION and len(profile['headers']) <= 64
            and all(name and kinds for name, _, kinds in profile['headers'])
            and len({(name, group) for name, group, _ in profile['headers']}) == len(profile['headers']))


def similarity(left, right):
    if left['header_depth'] != right['header_depth']:
        return 0
    return SequenceMatcher(None, [canonical(h) for h in left['headers']],
                           [canonical(h) for h in right['headers']], autojunk=False).ratio()


def reconcile(reply, sheet, prior, overrides):
    """Reuse verified field evidence while preserving manual choices and current structural checks."""
    profile = schema_profile(reply.entity, sheet)
    if not comparable(profile):
        return reply, False
    fingerprint = identity(profile)
    exact = [e for e in prior if e['fingerprint'] == fingerprint]
    evidence = exact or [e for e in prior if similarity(profile, e['evidence']['profile']) >= .8]
    offers, negatives, blocked = defaultdict(lambda: defaultdict(set)), defaultdict(set), defaultdict(set)
    for row in evidence:
        body = row['evidence']
        old = body['profile']['headers']
        current = profile['headers']
        correspondence = {i: current.index(header) for i, header in enumerate(old) if header in current}
        for index, field in body['final_columns']:
            if index in correspondence:
                offers[correspondence[index]][field].add(row['source_sha256'])
        for index, field in body['rejected_candidates']:
            if index in correspondence:
                negatives[correspondence[index]].add(field)
        for index in body['excluded_positions']:
            if index in correspondence:
                blocked[correspondence[index]].add(row['source_sha256'])
    if not exact:
        # A confirmed correction can also support the same heading in a different table layout.
        for row in prior:
            body = row['evidence']
            for index, field in body.get('confirmed_corrections', []):
                old_header = body['profile']['headers'][index]
                if old_header in profile['headers']:
                    offers[profile['headers'].index(old_header)][field].add(row['source_sha256'])

    original = reply.sheets[0]
    locked = original.existing_mapping
    excluded = excluded_columns(overrides)
    proposals, conflict = {}, False
    for i, column in enumerate(original.suggestions):
        candidates = offers[i]
        current_mapping = column.col in locked.values()
        strong_candidate = column.suggestions and column.suggestions[0].method in TRUSTED_METHODS
        if len(candidates) > 1 or (blocked[i] and (candidates or current_mapping or strong_candidate)):
            conflict = True
            continue
        if not candidates or current_mapping or col_letter(column.col) in excluded:
            continue
        field, support = next(iter(candidates.items()))
        if field in locked or field in overrides or (not exact and len(support) < 2):
            continue
        if field in negatives[i] or any(GUARDED_COLUMN.search(reason) for reason in column.unresolved_reasons):
            conflict = True
            continue
        if strong_candidate and column.suggestions[0].target_field != field:
            conflict = True
            continue
        proposals[i] = field
    contested = Counter(proposals.values())
    if conflict or any(count > 1 for count in contested.values()):
        return reply, False

    method = HISTORY_METHOD if exact else SIMILAR_METHOD
    updated = []
    for i, column in enumerate(original.suggestions):
        if field := proposals.get(i):
            item = MappingCandidate(target_field=field, method=method,
                                    evidence=['VERIFIED_ORGANIZATION_APPROVAL', 'USER_CONFIRMATION_REQUIRED'])
            column = column.model_copy(update={'suggestions': [item, *(c for c in column.suggestions if c.target_field != field)][:3],
                                               'unresolved_reasons': [] if exact else column.unresolved_reasons})
        elif (exact and blocked[i] and column.col not in locked.values()
              and not any(candidate.method in TRUSTED_METHODS for candidate in column.suggestions)):
            column = column.model_copy(update={'suggestions': [], 'unresolved_reasons':
                                       list(dict.fromkeys([*column.unresolved_reasons, 'APPROVED_HISTORY_EXCLUSION']))})
        updated.append(column)
    supported = set(locked) | set(proposals.values())
    covered_columns = all(i in proposals or column.col in locked.values() or blocked[i] or col_letter(column.col) in excluded
                          for i, column in enumerate(original.suggestions))
    complete = bool(exact and proposals and covered_columns
                    and all(not required or field in supported for field, required in reply.target_fields.items()))
    return reply.model_copy(update={'sheets': [original.model_copy(update={'suggestions': updated})]}), complete


class MappingMemory:
    def __init__(self, actor, database):
        self.actor = actor
        self.database = database

    def _params(self, dataset, entity, sha, key, profile):
        return {'organization': self.actor.organization, 'subject': self.actor.subject, 'dataset': dataset,
                'entity': entity, 'source_sha': sha, 'selection': key, 'policy': POLICY_VERSION,
                'fingerprint': identity(profile) if comparable(profile) else None}

    def _write(self, connection, params, kind, evidence, batch=None):
        connection.execute(text('''INSERT INTO public.adaptive_mapping_event
            (organization, subject, dataset_id, entity, source_sha256, selection_key, fingerprint,
             policy_version, kind, batch_id, batch_version, evidence)
            VALUES (:organization,:subject,:dataset,:entity,:source_sha,:selection,:fingerprint,
                    :policy,:kind,:batch,:version,CAST(:evidence AS jsonb)) ON CONFLICT DO NOTHING'''),
            {**params, 'kind': kind, 'batch': batch.batch_id if batch else None,
             'version': batch.version if batch else None, 'evidence': canonical(evidence)})

    def recommend(self, parsed, reply, overrides):
        if len(parsed.sheets) != 1 or len(reply.sheets) != 1 or not parsed.sheets[0].rows:
            return reply, False
        sheet = parsed.sheets[0]
        profile = schema_profile(reply.entity, sheet)
        key = selection_key(parsed.table_selection)
        params = self._params(reply.dataset_id, reply.entity, parsed.sha256, key, profile)
        recommendations = [[column.col, [candidate.target_field for candidate in column.suggestions]]
                           for column in reply.sheets[0].suggestions]
        with self.database.begin() as connection:
            rows = connection.execute(text('''SELECT a.fingerprint, a.source_sha256, a.evidence
                FROM public.adaptive_mapping_event a
                JOIN public.dataset d ON d.dataset_id=a.dataset_id AND d.status='ACTIVE'
                WHERE a.organization=:organization AND a.entity=:entity AND a.policy_version=:policy
                  AND a.kind='APPROVED' AND a.fingerprint IS NOT NULL
                  AND NOT EXISTS (SELECT 1 FROM public.adaptive_mapping_disabled x
                                  WHERE x.approval_event_id=a.event_id AND x.organization=a.organization)
                ORDER BY (a.fingerprint=:fingerprint) DESC, a.event_id DESC LIMIT 320'''), params).mappings().all()
            self._write(connection, params, 'RECOMMENDED', {'profile': profile, 'recommendations': recommendations,
                        'saved_mapping': reply.sheets[0].existing_mapping, 'original_headers': [h.display for h in sheet.header]})
        return reconcile(reply, sheet, rows, overrides or {})

    def record_batch(self, connection, batch, raw, kind, *, transformed=False):
        snapshot = batch.validation_result or {}
        selection = XlsxTableSelection.model_validate(snapshot['table_selection']) if snapshot.get('table_selection') else None
        key = selection_key(selection, batch.sheet_filter)
        fields, profile, headers = [], None, []
        positions = {}
        if batch.entity in ENTITY_FIELDS:
            try:
                parsed = parse_selected_xlsx(batch.source_name, raw, selection) if selection else parse_file(batch.source_name, raw)
            except FileError:
                parsed = None
            sheets = [sheet for sheet in parsed.sheets if not batch.sheet_filter or sheet.name == batch.sheet_filter] if parsed else []
            if len(sheets) == 1:
                sheet = sheets[0]
                positions = {header.col: i for i, header in enumerate(sheet.header)}
                headers = [header.display for header in sheet.header]
                profile = schema_profile(batch.entity, sheet)
                fields = [[positions[field['col']], field['field']] for value in snapshot.get('sheets', []) if value['name'] == sheet.name
                          for field in value.get('mapping', []) if field['col'] in positions and field['field'] in ENTITY_FIELDS[batch.entity]]
        params = self._params(batch.dataset_id, batch.entity, batch.source_sha256, key, profile)
        initial = connection.execute(text('''SELECT evidence FROM public.adaptive_mapping_event
            WHERE organization=:organization AND dataset_id=:dataset AND source_sha256=:source_sha
              AND selection_key=:selection AND entity=:entity AND policy_version=:policy AND kind='RECOMMENDED'
            LIMIT 1'''), params).scalar()
        approved = kind == 'APPROVED' and batch.status == 'APPROVED' and batch.blocking_error_count == 0 and bool(batch.result_digest)
        if not approved or not fields or transformed:
            params['fingerprint'] = None
        final = dict(fields)
        original = {positions[col]: candidates[0] for col, candidates in (initial or {}).get('recommendations', [])
                    if col in positions and candidates}
        rejected = [[index, field] for index, field in original.items()
                    if (index in final and final[index] != field) or batch.column_overrides.get(field) == UNMAP_FIELD]
        corrections = [[index, field] for index, field in fields
                       if initial and field in batch.column_overrides and original.get(index) != field
                       and positions.get(initial.get('saved_mapping', {}).get(field)) != index]
        excluded = excluded_columns(batch.column_overrides) if batch.entity in ENTITY_FIELDS else set()
        withheld = [positions[col] for field, col in (initial or {}).get('saved_mapping', {}).items()
                    if col in positions and batch.column_overrides.get(field) == UNMAP_FIELD and positions[col] not in final]
        metadata = snapshot.get('file', {}).get('meta', {})
        seen_headers = [field['header'] for sheet in snapshot.get('sheets', []) for field in sheet.get('mapping', [])]
        self._write(connection, params, kind, {'profile': profile, 'original_headers': headers,
                    'document_kind': metadata.get('reference_document', batch.entity),
                    'selected_range': selection.model_dump(mode='json') if selection else None,
                    'observed_mapped_headers': seen_headers,
                    'initial_recommendation': initial, 'user_overrides': batch.column_overrides,
                    'final_columns': fields, 'rejected_candidates': rejected,
                    'confirmed_corrections': corrections,
                    'excluded_positions': sorted(set(withheld + [i for col, i in positions.items() if col_letter(col) in excluded])),
                    'result_digest': batch.result_digest, 'status': batch.status,
                    'approved': approved, 'blocking_errors': batch.blocking_error_count, 'warnings': batch.warning_count,
                    'approved_record_count': batch.approved_record_count, 'transformed_input': transformed,
                    'transformation': metadata.get('conversion', {}).get('workflow')}, batch)

    def approvals(self, limit):
        with self.database.connect() as connection:
            rows = connection.execute(text('''SELECT e.event_id, e.dataset_id, e.entity, e.batch_id, e.fingerprint,
                e.policy_version, e.created_at, x.created_at AS disabled_at
                FROM public.adaptive_mapping_event e
                LEFT JOIN public.adaptive_mapping_disabled x ON x.approval_event_id=e.event_id AND x.organization=e.organization
                WHERE e.organization=:organization AND e.kind='APPROVED'
                ORDER BY e.event_id DESC LIMIT :limit'''), {'organization': self.actor.organization, 'limit': limit})
            return [dict(row) for row in rows.mappings()]

    def disable(self, event, reason):
        self.actor.require('MANAGER')
        with self.database.begin() as connection:
            enabled = connection.execute(text('''SELECT 1 FROM public.adaptive_mapping_event
                WHERE organization=:organization AND event_id=:event AND kind='APPROVED' '''),
                {'organization': self.actor.organization, 'event': event}).scalar()
            if not enabled:
                raise ApiError(404, ErrorCode.BATCH_NOT_FOUND, 'Mapping approval evidence not found.')
            connection.execute(text('''INSERT INTO public.adaptive_mapping_disabled(approval_event_id,organization,subject,reason)
                VALUES (:event,:organization,:subject,:reason) ON CONFLICT DO NOTHING'''),
                {'event': event, 'organization': self.actor.organization, 'subject': self.actor.subject, 'reason': reason})

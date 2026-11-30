"""Local evidence for a column/field pair, shared by training and inference."""
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from math import exp, isfinite
from pathlib import Path
import re

from rapidfuzz.fuzz import ratio, token_set_ratio

from app.ingest.mapping import norm_header
from app.ingest.reference_profiles import DATE_FIELDS, NUMBER_FIELDS


VERSION = 1
WITNESSED_FIELDS = frozenset({'unit', 'level', 'date', 'end_date', 'week_start'})
WEIGHTS = Path(__file__).with_name('reference_anchor_v1.json')
WEIGHTS_SHA256 = '310fc3ad64f6e468d3db2edfb44eb64d84a571718d6a7da5b29a1451d28e2f7c'
CATEGORIES = ('BOM', 'MPS', 'MRP', 'RCCP', 'CRP', 'MES', 'ERP')
BUCKET_HEADER = re.compile(r'(?:WK\s*|WEEK\s*|PERIOD\s*)?\d{1,3}|(?:0?[1-9]|1[0-2])월|\d{1,2}/\d{1,2}', re.I)
NUMERIC = re.compile(r'-?\d+(?:[,.]\d+)*(?:\s?%)?')
DATE_LIKE = re.compile(r'(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[T ].*)?|\d{1,2}-[A-Za-z]{3})')
CODE_LIKE = re.compile(r'[A-Za-z0-9]+(?:[-_/][A-Za-z0-9]+)+')
UNIT_CODES = frozenset({'ea', 'kg', 'g', 't', 'h', 'hr', 'min', 'm', 'box', 'roll', 'pcs', 'l', '개', '롤', '시간'})
WORDS = dict(row.split(':', 1) for row in '''
item:item material part 품목 자재 품번
parent_item:parent upper assembly 상위 모품목
component_item:component child lower 구성품 하위 자품번
qty:quantity units count 수량 생산량 소요량
unit:unit uom 단위
date:start date posting schedule 일자 시작일
end_date:end finish 종료일 완료일
required_date:required due need date 납기일
operation:operation activity sequence 공정 순서
resource:resource machine workcenter 설비 작업장
order:order transaction document 주문 오더 발주 수주
metric:measure metric indicator 구분 지표
period:week period month 기간
level:level depth hierarchy 레벨 계층
position:line position sequence 순번
'''.strip().splitlines())


@dataclass(frozen=True)
class ColumnEvidence:
    name: str
    normalized: str
    profile: tuple[float, ...]
    values: tuple[str, ...]


def column_evidence(sheet):
    results = []
    for index, heading in enumerate(sheet.header):
        cells = [row.cells[index] for row in sheet.rows[:48]]
        values = tuple(str(c.value or '').strip() for c in cells)
        present = [(c, v) for c, v in zip(cells, values, strict=True) if v and v not in ('-', '—')]
        size = max(1, len(present))
        numbers = [(c, v) for c, v in present if c.kind == 'number' or NUMERIC.fullmatch(v)]
        profile = (
            len(present) / max(1, len(cells)), len(numbers) / size,
            sum(c.kind == 'date' or DATE_LIKE.fullmatch(v) is not None for c, v in present) / size,
            sum(v.casefold() in UNIT_CODES for _, v in present) / size,
            sum(CODE_LIKE.fullmatch(v) is not None for _, v in present) / size,
            len({v for _, v in present}) / size,
            sum(v.strip('+-').isdigit() for _, v in present) / size,
            sum(v.endswith('%') or '%' in (c.number_format or '') for c, v in present) / size,
            sum(re.fullmatch(r'\.+[1-9]\d*', v) is not None for _, v in present) / size,
            sum(min(len(v), 40) for _, v in present) / (size * 40),
        )
        name = heading.name or ''
        results.append(ColumnEvidence(name, norm_header(name), profile, values))
    return results


@lru_cache(maxsize=128)
def description(field):
    text = WORDS.get(field, field.replace('_', ' '))
    return f'{field.replace("_", " ")} {text}'


def kind(field):
    return (field in NUMBER_FIELDS or field == 'period', field in DATE_FIELDS or field == 'week_start', field == 'unit',
            field in {'item', 'parent_item', 'component_item', 'resource', 'order', 'operation'}, field in {'level', 'position'})


def score_matrix(columns, fields, vocabulary, category, *, context=True):
    """Features include forward/reciprocal evidence and neighboring value relationships."""
    terms = {field: tuple(vocabulary.get(field, ())) for field in fields}
    similarities = [[max((ratio(c.normalized, alias) / 100 for alias in terms[f]), default=0.)
                     for f in fields] for c in columns]
    activity = [sum(c.profile[i] >= .7 for c in columns) / max(1, len(columns)) for i in (1, 2, 3, 4, 8)]
    buckets = sum(bool(BUCKET_HEADER.fullmatch(c.name)) for c in columns)
    matches = Counter(c.normalized for c in columns)
    result = []
    for i, col in enumerate(columns):
        others = [c for j, c in enumerate(columns) if j != i]
        present = {v for v in col.values if v}
        shared = max((sum(a == b and bool(a) for a, b in zip(col.values, c.values, strict=True)) /
                      max(1, len(col.values)) for c in others), default=0.)
        foreign = max((len(present & set(c.values)) / max(1, len(present)) for c in others), default=0.)
        for j, field in enumerate(fields):
            numeric, dated, unit, code, hierarchy = kind(field)
            lexical = similarities[i][j]
            identity = norm_header(field)
            field_text = description(field)
            best_other_col = max((r[j] for position, r in enumerate(similarities) if position != i), default=0.)
            best_other_field = max((v for k, v in enumerate(similarities[i]) if k != j), default=0.)
            row = [lexical, float(col.normalized in terms[field]), ratio(col.normalized, identity) / 100,
                   token_set_ratio(col.name.casefold(), field_text) / 100,
                   max((ratio(col.normalized, norm_header(t)) / 100 for t in field_text.split()), default=0.),
                   float(col.normalized == identity), float(bool(BUCKET_HEADER.fullmatch(col.name)) and field == 'period'),
                   lexical - best_other_field, lexical - best_other_col, *col.profile,
                   float(numeric), float(dated), float(unit), float(code), float(hierarchy),
                   col.profile[1] * numeric, col.profile[2] * dated, col.profile[3] * unit,
                   col.profile[4] * code, col.profile[8] * hierarchy,
                   *[float(category == name) for name in CATEGORIES]]
            if context:
                row.extend([i / max(1, len(columns) - 1), min(len(columns), 40) / 40,
                            min(buckets, 20) / 20, float(matches[col.normalized] > 1), *activity,
                            shared, foreign, others[0].profile[1] if others else 0.,
                            columns[i-1].profile[4] if i else 0.,
                            columns[i+1].profile[3] if i + 1 < len(columns) else 0.])
            result.append(row)
    return result


def rank_probabilities(scores, columns, fields):
    for i, column in enumerate(columns):
        if column.normalized:
            yield sorted(zip(fields, scores[i * len(fields):(i + 1) * len(fields)], strict=True),
                         key=lambda item: (-item[1], item[0]))
        else:
            yield []


def compatible(column, field):
    numeric, dated, unit, *_ = kind(field)
    if field == 'period':
        return bool(BUCKET_HEADER.fullmatch(column.name))
    if field == 'level' and column.profile[8] >= .9:
        return True
    if column.profile[0] <= 0:
        return False
    return ((not numeric or column.profile[1] >= .9) and (not dated or column.profile[2] >= .9) and
            (not unit or column.profile[3] >= .8))


def anchored_choices(columns, field, vocabulary, category, available, *, require_witness=False):
    """Only compare unclaimed source columns that can represent the missing field."""
    features = score_matrix(columns, (field,), vocabulary, category)
    indexes = [i for i in available if columns[i].normalized and compatible(columns[i], field)]
    if require_witness:
        dimension = {'unit': 3, 'level': 8, 'date': 2, 'end_date': 2, 'week_start': 2}.get(field)
        if dimension is None:
            return
        indexes = [i for i in indexes if columns[i].profile[dimension] >= .95]
        if len(indexes) != 1:
            return
    for i in indexes:
        difference = features[i][0] - max((features[j][0] for j in indexes if i != j), default=0.)
        yield i, [*features[i], min(len(indexes), 12) / 12, difference]


@lru_cache(maxsize=1)
def load_anchor_model():
    try:
        raw = WEIGHTS.read_bytes()
        if sha256(raw).hexdigest() != WEIGHTS_SHA256:
            return None
        model = json.loads(raw)
        if model['version'] != VERSION or model['classifier'] != 'logistic':
            return None
        model['sha256'] = WEIGHTS_SHA256
        return model
    except (OSError, ValueError, KeyError, TypeError):
        return None


def trained_anchor(sheet, field, category, occupied_columns):
    """Return a witnessed field proposal for a uniquely anchored reference schema."""
    if field not in WITNESSED_FIELDS or (model := load_anchor_model()) is None:
        return None
    available = [i for i, head in enumerate(sheet.header) if head.col not in occupied_columns]
    columns = column_evidence(sheet)
    possible = list(anchored_choices(columns, field, model['vocabulary'], category, available, require_witness=True))
    if len(possible) != 1:
        return None
    (index, features), = possible
    weights = model['coefficients']
    if len(features) != len(weights):
        return None
    score = model['bias'] + sum(value*weight for value, weight in zip(features, weights, strict=True))
    if not isfinite(score):
        return None
    confidence = 1 / (1 + exp(-max(-700, min(700, score))))
    if confidence < max(model['gate']):
        return None
    return sheet.header[index], model['sha256']

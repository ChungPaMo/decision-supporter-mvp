"""Request-local evidence and registration guards for BOM and inventory mapping."""
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
from itertools import combinations
import re
import unicodedata

from app.ingest.ai_mapping import FIELD_ENUMS, has_term, local_rejection
from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.parsing import Cell
from app.ingest.profiling import value_formats
from app.ingest.recommendation import QUANTITIES
from app.ingest.validation import normalize_unit, parse_period, parse_qty
from contracts.mapping_knowledge import BUSINESS_WORDS, CONFLICTS


def norm(value):
    return ''.join(c for c in unicodedata.normalize('NFKC', value).casefold() if c.isalnum())


AMOUNT_SIGNS = frozenset('₩$€¥£')
US_GROUP = re.compile(r'[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?')
EU_GROUP = re.compile(r'[+-]?\d{1,3}(?:[.\u00a0\u202f ]\d{3})+(?:,\d+)?')
LOCALE_DECIMAL = re.compile(r'[+-]?\d+,\d{1,2}')
DATES = re.compile(r'(\d{4})[.](\d{1,2})[.](\d{1,2})')
CODE_FIELDS = {'bom_id', 'product_id', 'component_id', 'item_id'}
DATE_FIELDS = {'valid_from', 'valid_to', 'as_of_date'}

# Concepts with no direct destination also enter the hierarchy for negative evidence.
NEGATIVE = {
    'PURCHASE_ORDER': ('procurement', ('발주', '구매처', '조달', 'procurement', 'supplier', 'purchase', 'replenishment'), 'TRANSFORM_REQUIRED'),
    'RETURNS': ('sales', ('반품', '반송', '회수', 'reverse logistics', 'return', 'refund', 'refunded'), 'TRANSFORM_REQUIRED'),
    'PRODUCTION_ACTUAL': ('production', ('생산실적', '제조완료', '완성실적', 'production actual', 'factory output',
                                        'manufacturing completion', 'build completion'), 'TRANSFORM_REQUIRED'),
    'MONEY': ('accounting', ('금액', '금전', '단가', '정산', 'amount', 'price', 'cost', 'invoiced', 'currency'), 'NON_MATCH'),
    'COUNTERPARTY': ('counterparty', ('거래처', '청구처', '납품처', '납품상대방', 'customer account', 'invoice party',
                                       'account ref', 'organization identifier', 'buyer organization'), 'NON_MATCH'),
    'ORDER_EVENT': ('sales', ('주문접수', '거래접수', '거래등록일', '건별', 'order date', 'order placed', 'order placement',
                              'sales ledger', 'transaction line', 'individual order'), 'TRANSFORM_REQUIRED'),
}


KEYS = {'bom_id', 'product_id', 'component_id'}
STOCK = {'on_hand_qty', 'allocated_qty', 'available_qty'}
TICKET = re.compile(r'\b(?:work[ -]?order|instruction ticket|tracking tag|fixture(?:\s+id)?|'
                    r'operator (?:id|code)|routing ticket)\b|작업\s*지시|치공구|담당자|사용\s*형틀', re.I)
EQUIVALENT = re.compile(r'\b(?:equivalents?|converted (?:stock|balance)|package equivalents?)\b|환산|포장\s*환산', re.I)
LOT_TOTAL = re.compile(r'\b(?:total (?:lot|shift|batch)|(?:lot|shift|batch) total|'
                       r'(?:total|entire) (?:material )?(?:charge|requirement|consumption))\b|'
                       r'(?:전체|누계)\s*[^\n]{0,10}(?:투입|소요)|(?:투입|소요)\s*누계', re.I)
DEPTH = re.compile(r'\b(?:depth|level of nesting|hierarchy|tree level)\b|계층|적층\s*참조|단계\s*참조', re.I)
PERSON = re.compile(r'\b(?:clerk|employee|operator|assignee)\b|담당자|작업자|검수원', re.I)
RELEASE_FREE = re.compile(r'\b(?:uncommitted|unallocated|unreserved|untied|available|unassigned)\b|'
                          r'\b(?:not|never)\s+(?:tied|tagged|assigned|committed|allocated|reserved)\b|'
                          r'\b(?:after|less|net of|minus)\s+(?:the\s+)?(?:allocation|reservation|commitment)|'
                          r'가용|미할당|미배정|미확약|(?:확약|예약|할당)\s*차감\s*후', re.I)
RELEASE_RESERVED = re.compile(r'\b(?:allocated|allocation|committed|commitment|reserved|reserved for|'
                              r'tagged to|tied to|earmarked|assigned)\b|할당|확약|예약|약정', re.I)
COUNTED = re.compile(r'\b(?:physical|on.hand|counted|stocktake|gross)\b|실사|현재고|계수|실물', re.I)
BILL_KEY = re.compile(r'\b(?:bill|recipe|formula|composition|debit sheet|material index|drawing index)\b.*'
                      r'\b(?:key|reference|identifier|index|no\.?|number)\b|'
                      r'(?:배합|조합|구성|소요|충진|구비)\s*(?:표|문서|근거|전표|서|관리)'
                      r'[^\n]{0,9}(?:키|관리번호|참조|원본|철|전표)|구성\s*전표', re.I)
OUTPUT_KEY = re.compile(r'\b(?:built|finished|finish item|formed|output|outcome|top item|parent item)\b|'
                        r'완성|완제품|완료품|산출품|출고재|상위\s*품목', re.I)
LOT_OUTPUT = re.compile(r'\b(?:rated|nominal|standard)\b.*\b(?:output|yield|(?:lot|batch) size)\b|'
                        r'(?:표준|기준)\s*[^\n]{0,14}(?:수량|(?:묶음|모듈)\s*수|산출량|생산량)', re.I)
ORDINAL = re.compile(r'\b(?:ordinal|sequence|entry number|line number|line no\.?|row order)\b|'
                     r'기재\s*순|순번|순서|행\s*번호', re.I)
DATE_END = re.compile(r'\b(?:end(?:ing)?|expires?|expiration|valid\s+to|until)\b|종료|만료|유효\s*종료', re.I)
DATE_START = re.compile(r'\b(?:start(?:ing)?|commences?|valid\s+from|effective\s+from)\b|시작|개시|유효\s*시작', re.I)
AS_OF = re.compile(r'\b(?:as[- ]of|snapshot|(?:closing|count|inventory|stock)\s+(?:day|date))\b|'
                   r'기준\s*일|(?:실사|계수|재고)\s*(?:효력|기준|마감)?\s*일', re.I)


NON = 'NON_MATCH'
TRANSFORM = 'TRANSFORM'
# Field cards distinguish business meaning from accepted units or value syntax.
ROLE = {
    'bom_id': ('BOM bill composition document recipe formula key docket 자재명세 식별자 문서번호',
               'item stock order operator code 품목코드 발주코드 승인자'),
    'product_id': ('finished parent assembly output produced item code 상위 모품목 완제품 산출 품번',
                   'component raw material input 구성품 자재 하위'),
    'component_id': ('child consumed part raw ingredient input material code 하위 구성품 소모 투입 부품 코드',
                     'finished parent customer warehouse employee 완제품 상위 고객 창고'),
    'bom_version': ('bill recipe BOM revision issue edition 판본 레시피 개정 자재명세 버전',
                    'item drawing document unrelated version 품목 도면 판번'),
    'status': ('BOM release approval lifecycle status 승인 상태 유효 상태',
               'operator or timestamp 승인자 등록일'),
    'is_active': ('enabled active use boolean 활성 사용 플래그',
                  'workflow state 상태 처리결과'),
    'valid_from': ('effectivity begins validity start effective from 적용 유효 시작 날짜',
                   'end transaction snapshot 종료일 거래일 재고일'),
    'valid_to': ('effectivity expires validity end effective until 적용 유효 종료 날짜',
                 'start transaction snapshot 시작일 거래일 재고일'),
    'base_qty': ('base production output lot batch yield quantity 기준 생산량 배치 산출 수량',
                 'material quantity per unit input 구성품 투입 단위당 소요'),
    'line_no': ('BOM line sequence ordinal position item entry number 항번 순번 번호',
                'consumption amount ratio 투입 수량 손실률'),
    'component_type': ('BOM ingredient component type material or product 구성품 유형 자재 제품 구분',
                       'inventory status unit 재고상태 단위'),
    'qty_per': ('input per output component quantity usage per unit 단위당 구성품 투입 소요량',
                'base batch total loss planned receipt 일괄 기준 총량 손실률 예정입고'),
    'unit': ('measurement UOM quantity unit physical units 단위 계량 수량단위',
             'text description item code 코드 설명'),
    'scrap_rate': ('loss waste scrap ratio proportion discarded fraction 손실률 폐기율 불량 비율',
                   'unit consumption absolute quantity 단위 소요 수량'),
    'item_type': ('inventory item type material or product 재고 품목 자재 제품 구분',
                  'location code stock status 창고 위치 상태'),
    'item_id': ('physical stocked counted material product item identifier 품목 상품 자재 재고 코드',
                'warehouse employee vendor transaction code 창고 담당자 업체 주문 코드'),
    'as_of_date': ('inventory snapshot count reference date 재고 기준일 실사일',
                   'expiry time forecast period 입고일 적용 종료 계획기간'),
    'on_hand_qty': ('physical actual counted stock quantity 현재고 실사 수량 보유 수량',
                    'available allocated expected receipt planned stock 가용 할당 입고예정 계획'),
    'allocated_qty': ('reserved committed assigned inventory quantity 할당 배정 예약 확정 재고',
                      'available physical planned receipt 가용 실사 예정 입고'),
    'available_qty': ('free usable uncommitted inventory quantity 가용 여유 자유 재고',
                      'physical gross committed expected receipt 총 실사 할당 입고예정'),
    NON: ('unrelated approval employee counterparty location note unrelated identifier 문서 비대상 관리자 위치 거래처',
          'direct business correspondence'),
    TRANSFORM: ('requires aggregate pivot conversion derived planned vs actual monthly or multi-block 변환 집계 계산 표준화 필요',
                'native direct column'),
}
NON_DIRECT = {'NON_MAPPING', 'NON_MATCH', 'NEEDS_TRANSFORM', 'TRANSFORM', 'TRANSFORM_REQUIRED'}
TYPED = frozenset(FIELD_ENUMS) | {'unit', 'line_no', 'valid_from', 'valid_to', 'as_of_date'}
CARD = re.compile(r'[a-z0-9]+|[가-힣]+')
HEADER_LEVEL = re.compile(r'\s+(?:/|\||›|>)\s+')
QUALITY_FAILURE = ('defect', 'defective', 'reject rate', 'quality failure', '불량', '부적합')
INPUT_MATERIAL = ('input material', 'component', 'ingredient', 'consumable', 'material input',
                  '구성품', '원자재', '원재료', '투입재', '자재 사용')
CONSUMPTION = ('usage', 'debit', 'consumption', 'used', 'used up', '사용량', '차감', '소모', '투입량', '소요량')
DIMENSION = ('length', 'area', 'mass', 'volume', '길이', '면적', '질량', '부피')
AGGREGATE = ('total', 'aggregate', 'cumulative', 'shift', 'grand total', '합계', '총', '누계', '교대')


def normalized_words(value):
    return re.sub(r'[_./-]+', ' ', unicodedata.normalize('NFKC', value.casefold())).strip()


def role_signal(header, terms):
    label = normalized_words(header)
    compact = norm(label)
    return any(has_term(label, (term,)) if term.isascii() else norm(term) in compact for term in terms)


def negative_roles(header):
    return frozenset(key for key, (_, terms, _) in NEGATIVE.items() if role_signal(header, terms))


@dataclass(frozen=True)
class Observation:
    flags: Counter
    numbers: tuple[Decimal | None, ...]
    nonempty: int
    units: tuple[str, ...]
    scalar_values: tuple[str, ...]

    def ratio(self, flag):
        return self.flags[flag] / max(1, self.nonempty)


def measure_cell(text, kind, fmt):
    cell = Cell(text, kind, fmt)
    flags = {f'cell:{kind}'}
    if not text:
        return None, ('empty',)
    decimal, code, shape, unit = value_formats(text) if len(text) <= 128 else (False, False, None, None)
    amount = any(sign in text for sign in AMOUNT_SIGNS) or bool(re.search(r'\b(?:USD|KRW|EUR|JPY)\b', text, re.I))
    number = parse_qty(cell, scale=6)[0] if decimal else None
    if amount:
        flags.add('currency')
    if number is not None:
        flags.add('native_number')
        flags.add('integer' if number == number.to_integral_value() else 'fraction')
    if US_GROUP.fullmatch(text):
        flags.add('thousands')
    elif EU_GROUP.fullmatch(text) or LOCALE_DECIMAL.fullmatch(text):
        flags.add('locale_number')
    if (decimal and text.startswith('-')) or re.fullmatch(r'\([\d., ]+\)', text):
        flags.add('negative')
    if text.endswith('%'):
        flags.add('percent')
    if code:
        flags.add('code')
    if text.isdigit():
        flags.add('digit_string')
        if len(text) > 1 and text.startswith('0'):
            flags.add('leading_zero')
    if kind == 'number' and fmt and re.fullmatch(r'0{2,}', fmt):
        flags.add('excel_zero_mask')
    if fmt:
        flags.add('excel_format')
    dotted = DATES.fullmatch(text)
    if dotted:
        try:
            date(*map(int, dotted.groups()))
        except ValueError:
            dotted = None
    if (shape and shape.endswith('_DATE')) or dotted:
        flags.add('calendar_date')
    if parse_period(cell)[0] is not None:
        flags.add('registration_period')
        if (shape and shape.endswith('_MONTH')) or '년' in text:
            flags.add('explicit_month')
    if normalize_unit(text):
        flags.add('recognized_unit')
    elif unit:
        flags.add('unit_conversion_required')
    for field, options in FIELD_ENUMS.items():
        if text.casefold() in options:
            flags.add('enum:' + field)
    if text.startswith(('=', '#REF!', '#VALUE!', '#DIV/0!')):
        flags.add('formula_or_error')
    return number, tuple(sorted(flags))


def observe(cells):
    flags, numbers, units, values = Counter(), [], set(), []
    for cell in cells:
        text = (cell.value or '').strip()
        number, found = measure_cell(text, cell.kind, cell.number_format)
        flags.update(found)
        numbers.append(number)
        if text:
            values.append(text)
            if unit := normalize_unit(text):
                units.add(unit)
    flags['distinct'] = len(set(values))
    return Observation(flags, tuple(numbers), len(values), tuple(sorted(units)), tuple(values))


def format_issue(field, observation, header):
    if not observation.nonempty:
        return 'EMPTY_COLUMN'
    found = observation.ratio
    flags = observation.flags
    if flags['formula_or_error']:
        return 'SOURCE_ERROR_OR_FORMULA'
    if field in QUANTITIES | {'line_no'}:
        if flags['currency']:
            return 'MONEY_AS_QUANTITY'
        if flags['percent']:
            return 'PERCENT_NEEDS_CONVERSION'
        if flags['negative']:
            return 'NEGATIVE_QUANTITY'
        if flags['locale_number']:
            return 'LOCALE_NEEDS_CONFIRMATION'
        if flags['leading_zero'] or flags['excel_zero_mask']:
            return 'NUMERIC_CODE_AMBIGUITY'
        scale = 6 if field in {'qty_per', 'scrap_rate'} else 4
        if found('native_number') != 1:
            return 'MIXED_OR_UNPARSEABLE_NUMBER'
        if any(parse_qty(Cell(value, 'text'), scale=scale)[0] is None for value in observation.scalar_values):
            return 'UNSUPPORTED_QUANTITY_PRECISION'
        if field == 'line_no' and any(not re.fullmatch(r'[0-9]{1,6}', value) or int(value) < 1
                                      for value in observation.scalar_values):
            return 'NON_POSITIVE_OR_FRACTIONAL_LINE_NUMBER'
        if field == 'scrap_rate' and any(number is not None and number > 1 for number in observation.numbers):
            return 'FRACTION_OUT_OF_RANGE'
    if field in {'unit', 'base_unit'} and found('recognized_unit') != 1:
        return 'UNREGISTERED_OR_MIXED_UNIT'
    if field in FIELD_ENUMS and found('enum:' + field) != 1:
        return 'UNSUPPORTED_ENUM_VALUE'
    if field == 'period':
        if found('registration_period') != 1:
            return 'DATE_MONTH_GRANULARITY' if flags['calendar_date'] else 'INVALID_MONTH_REPRESENTATION'
        if found('explicit_month') != 1 and not role_signal(header, ('월', '연월', 'month', 'monthly')):
            return 'MONTH_START_WITHOUT_MONTHLY_ROLE'
    if field in DATE_FIELDS and found('calendar_date') != 1:
        return 'INVALID_CALENDAR_DATE'
    if field in CODE_FIELDS and (found('code') != 1 or found('registration_period') == 1 or flags['currency']):
        return 'INVALID_OR_DATE_LIKE_IDENTIFIER'
    return None


def verify(field, header, old_profile, observation, *, duplicate=False, hierarchical=True, strict=False):
    legacy = local_rejection(field, header, old_profile, observation.scalar_values, role_conflict=duplicate)
    if strict:
        return legacy
    label = header.display
    detail = format_issue(field, observation, label)
    # A format improvement can recover a Phase 4 type block only where the existing input parser accepts it.
    if legacy not in (None, 'TYPE_INCOMPATIBLE', 'NON_DECIMAL_VALUES', 'NEEDS_TRANSFORM'):
        return legacy
    if legacy == 'NEEDS_TRANSFORM' and (field != 'period' or detail or negative_roles(label)):
        return legacy
    if detail:
        return detail
    if hierarchical:
        blocked = negative_roles(label)
        if 'COUNTERPARTY' in blocked and field in CODE_FIELDS | {'product_name', 'material_name'}:
            return 'COUNTERPARTY_ROLE'
        if 'MONEY' in blocked and field in QUANTITIES | CODE_FIELDS:
            return 'MONEY_ROLE'
        if blocked & {'PURCHASE_ORDER', 'RETURNS', 'PRODUCTION_ACTUAL', 'ORDER_EVENT'} and field in {'demand_qty', 'period'}:
            return 'TRANSFORM_REQUIRED'
    return None


def partitions(samples):
    values = [str(value).strip().casefold() for value in samples]
    if not values or any(not v or v=='none' for v in values):
        return ()
    codes = {}
    return tuple(codes.setdefault(v,len(codes)) for v in values)


def numbers(values):
    try:
        parsed = tuple(Decimal(str(x)) for x in values)
    except InvalidOperation:
        return ()
    # Restrict evidence to complete, nonconstant decimal samples with safe arithmetic.
    if (len(parsed)<4 or any(not x.is_finite() or x<0 or x.adjusted()>20 or
                             x.as_tuple().exponent < -12 for x in parsed) or len(set(parsed))<2):
        return ()
    return parsed


def stock_relation(rows):
    data = {i:n for i,r in enumerate(rows) if (n:=numbers(r['sample']))
            and any(allowed(r,f) for f in STOCK)}
    candidates = []
    with localcontext() as ctx:
        ctx.prec = 40
        for total,total_values in data.items():
            for a,b in combinations(sorted(data.keys()-{total}),2):
                if len(total_values)==len(data[a])==len(data[b]) and all(
                        t==x+y for t,x,y in zip(total_values,data[a],data[b],strict=True)):
                    candidates.append((total,a,b))
    return candidates[0] if len(candidates)==1 else None


def enforce_observed_roles(rows):
    """Retain every format restriction and add only explicit role contradictions."""
    out = []
    for row in rows:
        blocked = dict(row['guard'])
        header = row['header']
        fields = (set(KEYS) if row['scope'] == 'bom' and TICKET.search(header) else set())
        if row['scope'] == 'inventory' and EQUIVALENT.search(header):
            fields |= STOCK
        if row['scope'] == 'bom' and LOT_TOTAL.search(header):
            fields |= {'qty_per', 'base_qty', 'scrap_rate', 'line_no'}
        if row['scope'] == 'bom' and DEPTH.search(header):
            fields.add('line_no')
        if row['scope'] == 'inventory' and PERSON.search(header):
            fields.add('item_id')
        if row['scope'] == 'bom' and DATE_END.search(header) and not DATE_START.search(header):
            fields.add('valid_from')
        if row['scope'] == 'bom' and DATE_START.search(header) and not DATE_END.search(header):
            fields.add('valid_to')
        for field in fields & blocked.keys():
            blocked[field] = blocked[field] or 'OBSERVED_ROLE_CONTRADICTION'
        out.append(row | {'guard': blocked})
    return out


def allowed(row, field):
    return field in row['guard'] and row['guard'][field] is None


def lead(scores):
    return max(scores, key=lambda name: (scores[name], name))


def margin(scores, field):
    return scores.get(field, 0.) - max((value for name, value in scores.items() if name != field), default=0.)


def leaf_headers(rows):
    """Treat a repeated, delimited level as table context only when it is positively identified."""
    levels = [HEADER_LEVEL.split(row['header'], maxsplit=1) for row in rows]
    common = Counter(norm(parts[0]) for parts in levels if len(parts) == 2)
    return [parts[-1] if len(parts) == 2 and common[norm(parts[0])] >= max(3, .75*len(rows)) else parts[0]
            for parts in levels]


def word_alignment(scope, header, field):
    specs = ENTITY_FIELDS[scope][field]
    name = norm(header)
    aliases = (field, *specs['strong'], *specs['weak'])
    if name in {norm(alias) for alias in (field, *specs['strong'])}:
        return 1.0
    positive, negative = ROLE[field]
    positive += ' ' + BUSINESS_WORDS.get(field, '')
    negative += ' ' + CONFLICTS.get(field, '')
    def count(card):
        return sum(role_signal(header, (word,)) for word in set(CARD.findall(card.casefold())) if len(word) >= 2)
    return max(-1., min(1., .23*count(positive) - .22*count(negative) +
                       .18*any(name == norm(alias) for alias in aliases)))


def applicability(row, header, *, scoped=False):
    """Keep observed value constraints, and distinguish a field's label from its table caption."""
    semantic = negative_roles(header)
    safe = dict(row['guard'])
    out_of_scope = bool(semantic & {'MONEY', 'COUNTERPARTY', 'PURCHASE_ORDER', 'ORDER_EVENT', 'RETURNS'})
    if row['scope'] == 'bom':
        out_of_scope |= bool(TICKET.search(header) or DEPTH.search(header))
    else:
        out_of_scope |= bool(PERSON.search(header))
    for field, cause in safe.items():
        # MONEY_ROLE is added after the value-format check. Only the hierarchical lexical case can be reconsidered.
        if cause == 'MONEY_ROLE' and header != row['header'] and 'MONEY' not in semantic:
            safe[field] = None
    transform = bool(EQUIVALENT.search(header) or any(safe[f] == 'PERCENT_NEEDS_CONVERSION' for f in safe))
    if scoped and row['scope'] == 'bom':
        output_defect = OUTPUT_KEY.search(header) and role_signal(header, QUALITY_FAILURE) and not role_signal(header, INPUT_MATERIAL)
        transform |= ('%' in header or '％' in header or bool(LOT_TOTAL.search(header)) or
                      (role_signal(header, CONSUMPTION) and (role_signal(header, DIMENSION) or role_signal(header, AGGREGATE))))
        out_of_scope |= bool(output_defect)
    return safe, out_of_scope, transform


def rank_value(values, role):
    if role not in values:
        return 0.
    ranks = sum(value > values[role] for value in values.values())
    margin = values[role] - max((v for f,v in values.items() if f != role), default=0.)
    return max(0., 1./(ranks+1) + min(.55, max(0., margin)) - .25*(ranks > 1))


def observations(rows, exact, local, neural, verifier, *, scoped=False):
    headers = leaf_headers(rows)
    result = []
    stock = stock_relation(rows) if rows[0]['scope'] == 'inventory' else None
    for i, (row, header, locked, picked, n, v) in enumerate(zip(rows, headers, exact, local, neural, verifier, strict=True)):
        safe, nonmap, transform = applicability(row, header, scoped=scoped)
        roles = [f for f in ENTITY_FIELDS[row['scope']] if f in safe and safe[f] is None and not (row['scope'] == 'inventory' and
                 f in STOCK and (EQUIVALENT.search(header) or (stock and i not in stock)))]
        if stock:
            roles = [f for f in roles if f not in STOCK or (f == 'on_hand_qty') == (i == stock[0])]
        doc_role = {f: word_alignment(row['scope'], header, f) for f in roles}
        typed = {f for f in roles if f in TYPED and not any(role_kind(g) == role_kind(f) for g in roles if g != f)}
        ranked = {f: .34*rank_value(n, f)+.30*rank_value(v, f) for f in roles}
        result.append({'row': row | {'guard': safe}, 'header': header, 'roles': roles, 'words': doc_role,
                       'typed': typed, 'stat': ranked, 'exact': locked if locked in roles else None,
                       'local': picked if picked in roles else None, 'nonmap': nonmap, 'transform': transform})
    return result


def role_kind(field):
    if field in {'valid_from', 'valid_to', 'as_of_date'}:
        return 'date'
    if field in {'line_no', 'base_qty', 'qty_per', *STOCK}:
        return 'number'
    return field

"""Research-only role evidence and recovery scores for BOM and inventory mapping."""
from dataclasses import dataclass
import re

import numpy as np

from evaluate_mapping_hold_reset import BASE, Decision, option_features
from mapping_hold_resume_confirmation import OUTPUT_ROLE, MATERIAL_ROLE
from mapping_hold_resume_policy import (
    CURRENT, DATE_LABEL, FORECAST, arithmetic_stock, choose_evidence, date_shape, explicit_stock_anchor,
    grouped_measure, header, identity_shape, is_input, is_measure, is_parent, labelled_identity, missing_unit_semantics,
    nums, paired_code, repeated_parent, unit_shape,
)
from mapping_training_common import NONE


PEER_CODE = re.compile(r'\b(?:trading company|counterparty|vendor|supplier|customer|buyer|payee|consignee|receiving clerk)\w*\b|공급사|공급업체|구매처|납품처|거래처|고객|取引先|納入先|lieferant|fournisseur', re.I)
LOCATION = re.compile(r'\b(?:location|position|space|storage slot|warehouse slot|aisle|rack|bin code|bin number)\b|보관\s*위치|창고\s*구역|선반\s*번호|保管場所|emplacement', re.I)
TRANSACTION = re.compile(r'\b(?:order|shipment|receipt|invoice|transaction|purchase|dispatch|delivery|ticket)\b|주문|거래번호|전표|伝票|commande|facture', re.I)
ARTICLE = re.compile(r'item|stocked|article|material|part|\bsku\b|merchandise|품목|물품|재고품|品番|部品|bauteil|artikel', re.I)
IDENT = re.compile(r'\b(?:tag|token|key|number|no|code|id)\b|識別|識別番号|識別子|품번|식별|코드|kennung', re.I)
OUTPUT = re.compile(r'transformed|produit\s+fini|part to produce|完成|완제품|상위 조립', re.I)
COMPONENT = re.compile(r'\bblank\b|pulled from|kit piece|feed|\bsubpart\b|bekomponente|資材|部品|소요 자재', re.I)
BOM_DOCUMENT = re.compile(r'(?:reference list|parts list|composition|recipe|formulation|nomenclature|構成管理|배합표|자재 명세)', re.I)
REVISION = re.compile(r'\brevision\b|\bissue level\b|\bchange edition\b|개정|改訂|version', re.I)
USE = re.compile(r'consum|for one|require|usage|needed|withdraw|draw|fitment|net issue|투입|소요|사용|使用|投入|消費|matière|matiere', re.I)
RATIO = re.compile(r'\bper\b|for (?:one|each)|basis|standard|기준|개당|\bpar\b|当たり|あたり', re.I)
LOSS = re.compile(r'loss|discard|waste|scrap|폐기|손실|廃棄|perte', re.I)
FRACTION = re.compile(r'fraction|decimal|ratio|비율|소수|割合|taux', re.I)
AVAILABLE = re.compile(r'unallocat|releas|free|available|가능량|가용|利用可能|quantité libre', re.I)
RESERVED = re.compile(r'reserv|allocat|held against|commit|pending dispatch|booked for|locked for|출고 확보|예약|할당|引当|réservée', re.I)
STORAGE_MEASURE = re.compile(r'storage|warehouse|stores?|stock|inventory|count value|계량|보관|保管|dépôt|magasin', re.I)
MEASURE_NOUN = re.compile(r'basis|denomination|dimension', re.I)
MODELS = (BASE, 'latest-model', 'hist-gradient', 'lightgbm', 'learned-lambda', 'embedding')


@dataclass(frozen=True)
class Role:
    field: str
    strength: int
    why: str


def native_fields(column):
    return [field for field, permitted in zip(column.record['fields'], column.record['allowed'], strict=True)
            if permitted and field != NONE]


def external_identity(text):
    # An explicit field role takes precedence over the encoding of the identifier.
    return bool(PEER_CODE.search(text) or (not ARTICLE.search(text) and (LOCATION.search(text) or TRANSACTION.search(text))))


def parent_role(text):
    return bool(is_parent(text) or OUTPUT_ROLE.search(text) or OUTPUT.search(text))


def input_role(text):
    return bool(is_input(text) or MATERIAL_ROLE.search(text) or COMPONENT.search(text))


def identity_label(text):
    return bool(labelled_identity(text) or IDENT.search(text))


def positive_identity(column):
    text = header(column)
    return identity_shape(column) and not external_identity(text) and not is_measure(text)


def block_role(column, field, group):
    text = header(column)
    if field in {'item_id', 'component_id', 'product_id', 'bom_id'}:
        if external_identity(text):
            return 'external-identity-role'
        if column.scope == 'bom' and REVISION.search(text):
            return 'revision-identifier-role'
        if column.scope == 'inventory' and LOCATION.search(text) and not identity_label(text):
            return 'location-label'
    if field == 'unit' and column.scope == 'bom' and parent_role(text) and not input_role(text):
        if any(c is not column and unit_shape(c) and not parent_role(header(c)) for c in group):
            return 'finished-unit-with-component-unit-present'
    if column.scope == 'inventory' and field in {'on_hand_qty', 'allocated_qty', 'available_qty', 'as_of_date'}:
        if FORECAST.search(text):
            return 'movement-projection-or-accounting'
    return None


def roles(column, group):
    text = header(column)
    known = choose_evidence(column, group, 'context')
    hints = [Role(known.field, known.strength, known.reason)] if known else []
    parent, component = parent_role(text), input_role(text)
    others = [c for c in group if c is not column and positive_identity(c)]
    parents = [c for c in others if parent_role(header(c)) and not input_role(header(c)) and repeated_parent(c)]
    no_depth = not column.structure['depth']
    numeric = nums(column)
    if column.scope == 'bom':
        if positive_identity(column):
            if BOM_DOCUMENT.search(text) and identity_label(text) and len(parents) == 1 and paired_code(column, parents[0]):
                hints.append(Role('bom_id', 7, 'controlled-recipe-and-aligned-product'))
            if parent and not component and repeated_parent(column) and (identity_label(text) or others):
                hints.append(Role('product_id', 7, 'repeated-output-identity'))
            if component and not parent and (identity_label(text) or len(parents) == 1):
                hints.append(Role('component_id', 7, 'input-identity-with-local-context'))
            if (len(parents) == 1 and identity_label(text) and not parent and not BOM_DOCUMENT.search(text)
                    and ARTICLE.search(text) and not paired_code(column, parents[0])):
                hints.append(Role('component_id', 6, 'line-item-versus-repeated-parent'))
            if not no_depth and not parent and identity_label(text) and ARTICLE.search(text) and not others:
                hints.append(Role('component_id', 7, 'sole-part-identifier-in-depth-table'))
        if numeric and not FORECAST.search(text):
            if USE.search(text) and RATIO.search(text) and no_depth and not LOSS.search(text):
                relation = grouped_measure(column, parents[0]) if len(parents) == 1 else None
                if relation == 'per-line' or parent is False:
                    hints.append(Role('qty_per', 7 if relation == 'per-line' else 6, 'input-amount-per-basis'))
            if LOSS.search(text) and FRACTION.search(text) and all(n is not None and 0 <= n <= 1 for n in numeric):
                hints.append(Role('scrap_rate', 7, 'loss-role-and-scalar-ratio'))
    elif column.scope == 'inventory' and not FORECAST.search(text):
        if positive_identity(column) and ARTICLE.search(text) and (identity_label(text) or not others):
            hints.append(Role('item_id', 7, 'stock-article-identity'))
        if unit_shape(column) and STORAGE_MEASURE.search(text) and (is_measure(text) or MEASURE_NOUN.search(text)):
            hints.append(Role('unit', 7, 'stock-unit-and-observed-values'))
        if date_shape(column) and DATE_LABEL.search(text):
            if not TRANSACTION.search(text):
                hints.append(Role('as_of_date', 6, 'observed-stock-calendar-date'))
        if numeric:
            if AVAILABLE.search(text) and not RESERVED.search(text):
                hints.append(Role('available_qty', 7 if arithmetic_stock(column, 'available_qty', group) else 6,
                                  'available-quantity-in-stock'))
            if RESERVED.search(text) and not AVAILABLE.search(text):
                if arithmetic_stock(column, 'allocated_qty', group):
                    hints.append(Role('allocated_qty', 8, 'row-stock-reconciliation'))
                elif explicit_stock_anchor(column,group) and (CURRENT.search(text) or not re.search('order|planned',text,re.I)):
                    hints.append(Role('allocated_qty', 6, 'reserved-quantity-in-observed-stock'))
    role_map = {}
    for hint in sorted(hints, key=lambda hint: hint.strength):
        if not block_role(column, hint.field, group):
            role_map[hint.field] = hint
    return role_map


def scores_for(column, field, role, decision, veto):
    i = column.record['fields'].index(field)
    r = [float(field in decision.review[:k]) for k in (1,3,5)]
    r.extend([float(field in decision.raw[:3]),float(field in decision.raw[:5]),float(bool(veto)),
              float(role.strength/8) if role else 0.,float(external_identity(header(column)))])
    return [*option_features(column,field), *r]


def ranking_evidence(column, candidates):
    indexes = column.record['fields']
    held = indexes.index(NONE)
    for candidate in candidates:
        j = indexes.index(candidate['field'])
        spread = []
        wins = 0
        for method in MODELS:
            if method not in column.scores:
                continue
            preds = column.scores[method]
            width = np.ptp(preds)
            spread.append(float((preds[j] - preds[held]) / width) if width else 0.)
            wins += j == int(np.argmax(preds))
        candidate['support'] = wins
        candidate['relative'] = float(np.mean(spread)) if spread else 0.


def adjusted(old, field, source):
    review = old.review if not field or field in old.review else (*old.review,field)
    return Decision(field, review, old.raw, source)


def semantic_unit(column, group, interpretations):
    if 'unit' not in column.record['fields']:
        return None
    idx = column.record['fields'].index('unit')
    if (interpretations.get('unit') and unit_shape(column) and not block_role(column,'unit',group)
            and column.record['guard'][idx] == 'UNREGISTERED_OR_MIXED_UNIT'):
        return 'unit'
    return 'unit' if missing_unit_semantics(column, group) else None

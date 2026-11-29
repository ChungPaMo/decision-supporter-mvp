"""Column-level evidence, scoped abstention, and learned recovery experiments."""
from collections import Counter
import re

import numpy as np

from evaluate_mapping_hold_optimize import can_promote
from mapping_hold_optimize_policy import (
    ARTICLE, BOM_DOCUMENT, FORECAST, IDENT, REVISION, Role, adjusted, identity_label, input_role,
    parent_role, positive_identity, ranking_evidence,
)
from mapping_hold_resume_policy import (
    date_shape, grouped_measure, header, identity_shape, is_measure, line_sequence, nums,
    paired_code, repeated_parent, unit_shape,
)


PEOPLE = re.compile(r'\b(?:operator|worker|foreman|manager|supervisor|author|approver|issuer|inspector|reviewer|clerk|personnel|prepared by|signed by|employee|staff|user)\b|담당자|작업자|관리자|작성자|승인자|검토자|사번|作業者|承認者|担当者|mitarbeiter|opérateur|approbateur', re.I)
ID_FIELDS = {'item_id','bom_id','component_id','product_id','bom_version'}
DOC_NOUN = re.compile(r'recipe|formulation|composition|specification|document index|nomenclature|構成管理|구성표|배합표',re.I)
DOC_IDENT = re.compile(r'id|key|reference|index|ticket|code|number|référence|番号|관리번호|식별',re.I)
OUT = re.compile(r'\bbuilt\b|produit assembl|baugruppe|製品|완제품|산출량|산출 수량',re.I)
MATERIAL = re.compile(r'\bchild\b|komponent|composant|matière|小部品|投入|구성품|자재',re.I)
FINISHED = re.compile(r'\bfinished\b|output article|produit assembl|完成品|완제품',re.I)
SEQUENCE = re.compile(r'row (?:count|counter|number)|(?:line|entry|component) (?:sequence|ordinal)|항번|순번|明細番号',re.I)
END = re.compile(r'last usable|expires|expiration|valid to|effective end|폐기 일자|종료|満了|expiration',re.I)
BEGIN = re.compile(r'effective start|first effective|valid from|efficacy start|시작일|효력 개시|有効開始',re.I)
RELEASE = re.compile(r'release|effective|usable|valid|효력|적용|有効',re.I)
NEEDED = re.compile(r'needed|required|need|필요량|消費|使用量|usage',re.I)
PER = re.compile(r'\bper\b|each|단위당|개당|[개량]당|당 사용량|当たり|あたり|\bpar\b',re.I)
SCALE_BASE = re.compile(r'baseline|standard|normal output|reference|기준|정상',re.I)
OBSERVED = re.compile(r'observed|physical|counted|\breal\b|actual|present|compté|실사|실물|実棚|実在',re.I)
STOCK_VALUE = re.compile(r'qty|quantity|amount|count|balance|수량|재고량|보유량|数量|quantité',re.I)
ALLOCATION = re.compile(r'allocat|reserv|available|releas|free|balance after|after|가용|예약|할당|引当|利用可能',re.I)
ISSUE = re.compile(r'receipt|receiving|location id|vendor|posted|inbound|shipment|order|purchase|reorder|forecast|projection|valuation|cost|variance|previous|target|예정|발주|출하 지시|차이|이전',re.I)


def is_human(text):
    return bool(PEOPLE.search(text))


def output_label(text):
    return bool(parent_role(text) or OUT.search(text))


def root_roles(c, peers):
    text = header(c)
    human = is_human(text)
    codes = identity_shape(c)
    numeric = nums(c)
    others = [p for p in peers if p is not c]
    parents = [p for p in others if identity_shape(p) and repeated_parent(p) and output_label(header(p))
               and not is_human(header(p)) and (FINISHED.search(header(p)) or not input_role(header(p)))]
    relation = grouped_measure(c,parents[0]) if numeric and len(parents)==1 else 'unknown'
    document = (c.scope=='bom' and codes and not human and DOC_NOUN.search(text) and DOC_IDENT.search(text)
                and not REVISION.search(text) and len(parents)==1 and paired_code(c,parents[0]))
    result = {}
    if c.scope=='bom':
        if document:
            result['bom_id'] = Role('bom_id',8,'confirmed-document-key-aligned-with-parent')
        if codes and not human and not is_measure(text):
            if output_label(text) and (not input_role(text) or FINISHED.search(text)) and repeated_parent(c):
                if (identity_label(text) or c.structure['depth']) and not DOC_NOUN.search(text) and not REVISION.search(text):
                    result['product_id'] = Role('product_id',7,'observed-output-identity-with-repetition')
            is_child = MATERIAL.search(text) or input_role(text)
            if is_child and not FINISHED.search(text) and identity_label(text) and not DOC_NOUN.search(text) and not REVISION.search(text):
                if not output_label(text) or (c.structure['depth'] and re.search(r'\bchild\b|下位|하위',text,re.I)):
                    result['component_id'] = Role('component_id',7,'child-role-in-component-context')
        if numeric and not FORECAST.search(text) and not c.structure['depth']:
            if NEEDED.search(text) and PER.search(text) and not ISSUE.search(text) and relation!='per-parent':
                if all(v is not None and v>0 for v in numeric):
                    result['qty_per'] = Role('qty_per',7,'per-output-quantity-and-positive-native-values')
            if SCALE_BASE.search(text) and output_label(text) and relation=='per-parent':
                result['base_qty'] = Role('base_qty',7,'basis-value-constant-by-parent')
            if SEQUENCE.search(text) and line_sequence(numeric):
                result['line_no'] = Role('line_no',7,'labelled-sequence-and-repeated-line-pattern')
        if unit_shape(c) and MATERIAL.search(text) and is_measure(text) and not output_label(text):
            result['unit'] = Role('unit',7,'component-measure-role-and-observed-units')
        if date_shape(c) and RELEASE.search(text) and not ISSUE.search(text):
            if END.search(text):
                result['valid_to'] = Role('valid_to',7,'release-end-calendar-date')
            if BEGIN.search(text):
                result['valid_from'] = Role('valid_from',7,'release-start-calendar-date')
    elif c.scope=='inventory' and numeric and OBSERVED.search(text) and STOCK_VALUE.search(text):
        if not ALLOCATION.search(text) and not ISSUE.search(text) and not FORECAST.search(text):
            product_anchor = any(positive_identity(p) and not is_human(header(p)) and ARTICLE.search(header(p)) for p in others)
            unique_observed = sum(bool(OBSERVED.search(header(p)) and STOCK_VALUE.search(header(p))) for p in others)==0
            if product_anchor or unique_observed:
                result['on_hand_qty'] = Role('on_hand_qty',7,'observed-physical-stock-versus-movements')
    return result, bool(document), relation


def enrichment(c, item, peers):
    additional, document, relation = root_roles(c,peers)
    active = item['previous']
    target = []
    person = is_human(header(c))
    for recorded in item['candidates']:
        field = recorded['field']
        veto = recorded['veto']
        if field in ID_FIELDS and person:
            veto = 'personnel-identifier'
        if field=='bom_id' and document and veto=='external-identity-role':
            veto = None
        hint = additional.get(field)
        evidence = recorded['role']
        if hint and (evidence is None or hint.strength >= evidence.strength):
            evidence = hint
        profile_features = [float(person),float(bool(veto)),float(field=='bom_id' and document),
                            float(evidence.strength/8) if evidence else 0.,float(relation=='per-line'),
                            float(relation=='per-parent'),float(recorded['relative']),float(recorded['support']/6),
                            float(field in active.review[:2]),float(field in active.review[:5]),float(hint is not None)]
        target.append(recorded|{'veto':veto,'legacy_veto':recorded['veto'],'role':evidence,'new_role':hint,
                                 'row_relation':relation,'features':recorded['features']+profile_features})
    return target


def eligible(item):
    return [c for c in item['candidates'] if not c['veto'] and can_promote(c,item)]


def relative_winner(options,key,margin_key=None):
    if not options:
        return None,0.
    ranked = sorted(options,key=lambda c:(key(c),c['support']),reverse=True)
    weight = margin_key or key
    return ranked[0],float(weight(ranked[0])-weight(ranked[1])) if len(ranked)>1 else 1.


def policy(item,scope,configuration,cuts):
    old, semantic = item['previous'],item['previous_semantic']
    kind = configuration['kind']
    if kind=='baseline':
        return old,semantic
    if old.primary:
        person = any(o['field']==old.primary and o['veto']=='personnel-identifier' for o in item['candidates'])
        return (adjusted(old,None,'personnel-identifier') if person else old),semantic
    options = eligible(item)
    if kind in ('context','hybrid'):
        evidence = [o for o in options if o['new_role'] and o['role'].strength>=configuration['role']
                    and (o['field'] in old.review or o['role'].strength>=8)]
        lead,gap = relative_winner(evidence,lambda o:(o['role'].strength+.15*o['relative']),lambda o:o['role'].strength)
        if lead and (len(evidence)==1 or gap>0):
            return adjusted(old,lead['field'],lead['role'].why),semantic
    if kind.startswith('relative'):
        candidates = [o for o in options if o['role'] and o['field'] in old.review and o['role'].strength>=4]
        first,gap = relative_winner(candidates,lambda o:o['relative']+o['role'].strength/10)
        if first and gap>=configuration['gap']:
            suffix = scope+':'+first['field'] if kind.endswith('field') else scope
            if suffix in cuts and first['relative']>=cuts[suffix]+configuration['adjustment']:
                return adjusted(old,first['field'],kind),semantic
    if kind in ('learned','hybrid'):
        model = configuration['model']
        candidates = [o for o in options if (o['role'] or o['support']>=configuration['support']) and o['field'] in old.review]
        first,gap = relative_winner(candidates,lambda o:o[model])
        if first and first[model]>=configuration['score'] and gap>=configuration['gap']:
            return adjusted(old,first['field'],'learned-'+model),semantic
    return old,semantic

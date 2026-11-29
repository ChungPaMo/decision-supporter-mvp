"""Check a conservative role-evidence recovery on a second untouched workbook panel."""
import argparse
import re

from evaluate_mapping_hold_reset import BASE, CODE, DATE, OUT
from evaluate_mapping_hold_reset import (
    aggregate, baseline, deltas, independent_columns, learned_options, load_frozen_model,
    original_columns, promoted, read_frozen,
)
from evaluate_mapping_research import write
from mapping_generalization_data import freeze

ALPHA_CODE=re.compile(r'^[A-Z]{1,8}(?:[-_/][A-Z0-9]{1,18})+$')
IDENTITY=re.compile(r'\bid\b|identifier|\bsku\b|\bcode\b|identity|reference|\bkey\b|locator|품번|식별|코드|부호|符号|品番|編號|identifiant|réf',re.I)
PARENT=re.compile(r'finished|sellable|produced|\bmade\b|end assembly|parent|completed|goods produced|\boutput\b|완성|출하|仕上|完成|編成|sortie|fertig',re.I)
CHILD=re.compile(r'component|\binput\b|withdraw|consum|issu|debit|\braw\b|introduced|투입|지급|구성품|引落|材料|matière|soutir|entnahm',re.I)
MEASURE=re.compile(r'\buom\b|unit|measure|scale|dimension|단위|계량|計量|単位|unité|mesure|einheit',re.I)
RECIPE=re.compile(r'\b(bom|recipe|formula|docket|dossier|bill)\b|배합표|구성표|명세서|配合|構成台帳',re.I)
BASEWORD=re.compile(r'\b(base|basis|reference|nominal|standard)\b|기준|표준|nominal|base|référence|基準',re.I)
ORDER=re.compile(r'project|forecast|purchase|receiving|warehouse purchas|after-order|on order|re.order|valuation|currency|price|cost|account|\bvalue\b|발주|예정|회계|금액|단가|予測|発注|prévision',re.I)
DOSAGE=re.compile(r'consum|dosage|debit|draw|charge|withdraw|amount|quantity|qty|지급량|소모량|투입량|投料量|投入量|使用量|consomm|量|entnahme',re.I)
OBSOLETE=re.compile(r'start|first|begin|from|starts|개시|효력시작|適用初|生效起|début',re.I)
END=re.compile(r'last|ends?|until|no longer|through|효력종료|종료|適用最|fin|expires',re.I)
PHYSICAL=re.compile(r'physical|counted|on.hand|actual.*count|actual.*stores|actually counted|실물|실재고|현품|실사|実在庫|実棚|physiquement|comptage',re.I)
AVAILABLE=re.compile(r'unreserved|unallocated|unrestricted|\bfree\b|withdrawable|가용|인출 가능|지급 가능|libre|引出',re.I)
ALLOCATED=re.compile(r'\breserved\b|earmarked|allocation|restricted|지정 확보|예약|할당|引当|mise de côté',re.I)


def samples(column):
    return [str(x).strip() for x in (column.record or {}).get('aligned',[]) if x not in (None,'')]


def caps_code(v):
    return bool(ALPHA_CODE.fullmatch(v)) or (
        bool(CODE.fullmatch(v)) and not DATE.match(v) and not v.replace('.','',1).isdigit())


def typed_choice(column):
    if column.record is None:
        return None
    here=column.structure['cols'][column.physical]
    head=here['header']
    body=samples(column)
    if len(body)<4:
        return None
    nonstock=bool(ORDER.search(head))
    isdate=sum(bool(DATE.match(v)) for v in body)>=.9*len(body)
    code=sum(caps_code(v) for v in body)>=.72*len(body)
    numeric=here['number']>=.98
    units=column.structure['units']
    pos=column.physical
    options=set()
    if column.scope=='bom':
        if pos in units and not PARENT.search(head):
            # A constant one-letter code such as an ERP category can look like a
            # unit. Require corroborating header or independent lexical evidence.
            clear=bool(CHILD.search(head) and MEASURE.search(head)) or (MEASURE.search(head) and len(units)==1)
            lexical='unit' in column.rules['rapidfuzz'][:1] and (len(set(body))>1 or MEASURE.search(head))
            if clear or lexical:
                options.add('unit')
        if code and not nonstock:
            if IDENTITY.search(head):
                if RECIPE.search(head) and not CHILD.search(head) and not PARENT.search(head):
                    options.add('bom_id')
                if not RECIPE.search(head) and not MEASURE.search(head):
                    if PARENT.search(head) and not CHILD.search(head):
                        options.add('product_id')
                    if CHILD.search(head) and not PARENT.search(head):
                        options.add('component_id')
            if re.search(r'\brevision\b|\bedition\b|개정|Änderung|révision',head,re.I) and not RECIPE.search(head):
                options.add('bom_version')
        if numeric and not nonstock:
            if BASEWORD.search(head) and PARENT.search(head) and not CHILD.search(head):
                options.add('base_qty')
            if BASEWORD.search(head) and DOSAGE.search(head) and (
               CHILD.search(head) or re.search(r'charge|consumption|draw|debit|지급량|소모량|投入量',head,re.I)
            ) and not column.structure['depth']:
                options.add('qty_per')
            if re.search(r'(?:line|detail|명세|明細).*(?:ordina|sequence|order|slot|번호|순서)|항번',head,re.I) and not column.structure['depth']:
                options.add('line_no')
            if re.search(r'loss|wastage|폐기|손실|廃棄',head,re.I) and re.search(r'fraction|decimal|소수',head,re.I):
                if all(0<=float(x)<1 for x in body):
                    options.add('scrap_rate')
        if isdate and re.search(r'valid|applicab|effect|효력|적용|適用|有効|mise',head,re.I):
            if OBSOLETE.search(head) and not END.search(head):
                options.add('valid_from')
            if END.search(head) and not OBSOLETE.search(head):
                options.add('valid_to')
        # A compact BOM with two adjacent identifier roles can use parent-run
        # evidence, when there are no other numeric measures to confuse dosage.
        if len(column.structure['cols'])==3:
            others=column.structure['cols']
            ids=[k for k,v in others.items() if v['code']>=.42 and v['count']>=4]
            if len(ids)==2 and len(column.structure['number'])==1:
                parent,child=sorted(ids,key=lambda k:-others[k]['repeat'])
                if others[parent]['repeat']-others[child]['repeat']>=.37:
                    options.add({parent:'product_id',child:'component_id'}.get(pos,'qty_per'))
    elif column.scope=='inventory':
        if code and not nonstock and not MEASURE.search(head):
            if IDENTITY.search(head) and not re.search(r'supplier|customer|warehouse code|order|공급사|거래처',head,re.I):
                options.add('item_id')
            if len(column.structure['ids'])<=1 and baseline(column,'latest-model').review[:1]==('item_id',):
                if len(body)>=8 and here['code']>=.70:
                    options.add('item_id')
        if numeric and not nonstock:
            if AVAILABLE.search(head):
                options.add('available_qty')
            elif ALLOCATED.search(head):
                options.add('allocated_qty')
            elif PHYSICAL.search(head):
                options.add('on_hand_qty')
        if pos in units and len(units)==1 and not nonstock:
            if MEASURE.search(head) or 'unit' in column.rules['rapidfuzz'][:1]:
                options.add('unit')
        if isdate and not nonstock and re.search(r'date|day|snapshot|calendar|날짜|시점|실사|기준일|棚卸|日|date de',head,re.I):
            if not re.search(r'shipping|dispatch|receipt|order|posting|receipt|입고|출고',head,re.I):
                options.add('as_of_date')
    return next(iter(options)) if len(options)==1 else None


def stage_options(columns,model):
    original=[baseline(c,BASE) for c in columns]
    score=learned_options(columns,{'model':model})['model']
    result={'baseline':original}
    for k in (3,5):
        direct=[]
        agreed=[]
        for c,old,choices in zip(columns,original,score,strict=True):
            f=typed_choice(c)
            lead=max(choices,key=lambda t:t[1],default=(None,0.))
            safe=old if old.primary or f not in old.review[:k] else promoted(old,f,'value-and-role')
            direct.append(safe)
            agreed.append(safe if old.primary or (lead[0]==f and lead[1]>=.66) else old)
        result[f'typed-top{k}']=direct
        result[f'typed-agreement-top{k}']=agreed
    return result


def summaries(cases,trials):
    baseline_metrics=aggregate(cases,trials['baseline'])
    metrics={}
    for model,options in trials.items():
        m=aggregate(cases,options)
        change=deltas(cases,trials['baseline'],options)['counts']
        m['retained']=change['prior_correct_retained']
        m['lost']=change['prior_correct_lost']
        m['hold_delta']=m['excess_hold']-baseline_metrics['excess_hold']
        m['correct_delta']=m['correct']-baseline_metrics['correct']
        m['wrong_delta']=m['wrong_total']-baseline_metrics['wrong_total']
        metrics[model]=m
    return metrics


def before_validation():
    original,_=original_columns()
    observed=independent_columns()
    model_sha=read_frozen(OUT/'fixed-policy.json')['data']['models']['hgb-compact']
    model=load_frozen_model('hgb-compact',model_sha)
    folds={k:summaries(c,stage_options(c,model)) for k,c in (('original',original),('observed-a',observed))}
    names=list(folds['original'])
    valid=[name for name in names if all(x[name]['precision']>=x['baseline']['precision'] and x[name]['lost']==0
                                         for x in folds.values())]
    selected=max(valid,key=lambda n:(-folds['observed-a'][n]['excess_hold'],
                                   -folds['original'][n]['excess_hold']))
    panel=read_frozen(OUT/'validation-panel.json')
    policy={'selected':selected,'criteria':'zero previous correct losses and preserve precision on original and observed A',
            'phase_a_used_as_development':True,'phase_b_data_sha256':panel['sha256'],
            'model_sha256':model_sha,
            'metrics':folds}
    digest=freeze(policy,OUT/'transfer-policy.json')
    print('second policy lock',selected,digest,flush=True)


def verify():
    policy=read_frozen(OUT/'transfer-policy.json')
    panel=read_frozen(OUT/'validation-panel.json')
    if panel['sha256']!=policy['data']['phase_b_data_sha256']:
        raise ValueError('Validation panel changed after policy selection')
    cases=independent_columns('validation')
    model=load_frozen_model('hgb-compact',policy['data']['model_sha256'])
    trial=stage_options(cases,model)
    selected=policy['data']['selected']
    metrics=summaries(cases,trial)
    errors=[{'file':c.file,'col':c.physical,'header':c.record['header'],'state':c.state,
             'target':c.field,'recommended':decision.primary,'prior':prior.primary}
            for c,prior,decision in zip(cases,trial['baseline'],trial[selected],strict=True)
            if decision.primary is not None and (c.state!='DIRECT' or decision.primary!=c.field)]
    baseline_metric=metrics['baseline']
    selected_metric=metrics[selected]
    result={'policy_sha256':policy['sha256'],'selected':selected,'metrics':metrics,
            'precision_maintained':selected_metric['precision'] is not None and
                (baseline_metric['precision'] is None or selected_metric['precision']>=baseline_metric['precision']),
            'change':deltas(cases,trial['baseline'],trial[selected]),'remaining_errors':errors}
    write(OUT/'transfer-results.json',result)
    print('second validation',selected,selected_metric,result['change']['counts'],flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage',choices=('lock','verify'))
    {'lock':before_validation,'verify':verify}[cli.parse_args().stage]()


"""Research-only worksheet conversion using confirmed positions and auditable source values."""
from collections import Counter, defaultdict
import csv
import json
from decimal import Decimal
from io import StringIO
import re

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.pipeline import run_preview
from evaluate_mapping_classifier_corpus import catalog_inputs
from evaluate_mapping_research import write
from mapping_classifier_corpus import DIRECT, OUT, SEED


def view_text(view):
    cols=view['columns']
    return ' | '.join([' '.join(c['header'] for c in cols),*view['context'][-3:],
                       ' '.join(str(v)[:36] for c in cols for v in c['values'][:2] if v is not None)])


def semantic_structure(view):
    cols=view['columns']
    # Relative hierarchy is recognizable from observed values, without generator metadata.
    # A suggestion stays provisional and cannot supply version/approval/unit information.
    levels=[str(v).strip() for v in cols[0]['values'] if v is not None] if cols else []
    if levels and sum(bool(re.fullmatch(r'\.+\d+',v)) for v in levels)/len(levels)>.8:
        return 'BOM_HIERARCHY'
    if len(cols)>=5:
        heads=[c['header'] for c in cols[1:]]
        periods=sum(bool(re.fullmatch(r'(?:W(?:K)?\s*\d+(?:/\d+)?|Period\s*\d+|\d+월|\d{1,2}/\d{1,2}|\d{1,2})',str(n).strip(),re.I))
                    for n in heads)
        if periods>=4 and periods/len(heads)>.65:
            return 'PLANNING_WIDE'
    return None


def route_model(views,refs):
    train=[r for r in refs if r['partition']=='train' and 'reference' in r['view_keys']]
    model_x=[view_text(views[r['view_keys']['reference']]) for r in train]
    v=TfidfVectorizer(analyzer='char',ngram_range=(2,4),sublinear_tf=True,max_features=10000)
    x=v.fit_transform(model_x)
    lr=LogisticRegression(class_weight='balanced',C=1.6,max_iter=350).fit(x,[r['route'] for r in train])
    joblib.dump((v,lr),OUT/'route-model.joblib',compress=3)
    measurements=defaultdict(Counter)
    traces=[]
    for r in refs:
        if r['seed']==SEED:
            continue
        view=views.get(r['view_keys'].get('reference'))
        p=None
        score=0.
        structural=None
        if view:
            values=lr.predict_proba(v.transform([view_text(view)]))[0]
            j=int(values.argmax())
            score=float(values[j])
            p=str(lr.classes_[j]) if score>=.43 else None
            structural=semantic_structure(view)
        improved=structural or p
        for label,prediction in [('learned',p),('structural-assisted',improved)]:
            for group in (r['partition'],'all'):
                m=measurements[group,label]
                m['tables']+=1
                m['actionable']+=r['route']!='OUTSIDE_REGISTRATION'
                m['correct']+=prediction==r['route']
                m['actionable_correct']+=prediction==r['route'] and r['route']!='OUTSIDE_REGISTRATION'
                m['wrong_actionable']+=bool(prediction and prediction!='OUTSIDE_REGISTRATION' and prediction!=r['route'])
                m['hold']+=prediction is None
        traces.append({'case':r['case'],'expected':r['route'],'learned':p,'structural':structural,'score':score,
                       'registered':False})
    return {'|'.join(k):m for k,m in measurements.items()},traces


def exact_value(cell):
    if cell['type']=='f':
        return None
    if cell['numeric_lexeme'] is not None and isinstance(cell['value'],(int,float)) and not isinstance(cell['value'],bool):
        return cell['numeric_lexeme']
    return cell['value']


def source_column(cols,role):
    return next((c for c in cols if c['role']==role),None)


def row_values(columns):
    # Zip by the verified physical source rows, preserving each original coordinate.
    for row in zip(*(c['cells'] for c in columns),strict=True):
        yield {c['role']:{'cell':cell['cell'],'value':exact_value(cell),'original':cell['value']}
               for c,cell in zip(columns,row,strict=True)}


def table_preview(table,entity):
    cols=[c for c in table['columns'] if c['state']==DIRECT and c['target'].startswith(entity+'.')]
    writer=StringIO(newline='')
    out=csv.writer(writer)
    out.writerow([c['target'].partition('.')[2] for c in cols])
    for row in zip(*(c['cells'] for c in cols),strict=True):
        out.writerow([exact_value(c) for c in row])
    preview=run_preview('confirmed.csv',writer.getvalue().encode(),entity)
    return {'state':preview.status,'blocking':preview.blocking_error_count,
            'master_data_checked':preview.master_data_checked,'approved':False}


def level_paths(table):
    columns=table['columns']
    root=next((m for m in table['metadata'] if m['key']=='Material'),None)
    stack={}
    data=[]
    errors=[]
    for row in row_values(columns):
        token=str(row['hierarchy_depth']['value'])
        if not re.fullmatch(r'\.+\d+',token):
            errors.append({'cell':row['hierarchy_depth']['cell'],'error':'UNKNOWN_LEVEL'})
            continue
        depth=len(token)-len(token.lstrip('.'))
        # Remove stale nodes so a missing level cannot inherit an earlier branch.
        stack={k:v for k,v in stack.items() if k<depth}
        parent=root if depth==1 else stack.get(depth-1)
        if parent is None:
            errors.append({'cell':row['hierarchy_depth']['cell'],'error':'NO_CONFIRMED_PARENT'})
        child=row['child_item']
        if not child['value']:
            errors.append({'cell':child['cell'],'error':'MISSING_CHILD_ITEM'})
        else:
            stack[depth]=child
        data.append({'level':depth,'child':child,'parent':parent,'raw_qty':row['component_usage'],'unit':row['component_unit']})
    return data,errors


def transform(table,route):
    cols=table['columns']
    if route=='BOM_FLAT':
        return {'kind':'direct-column projection with missing required fields','preview':table_preview(table,'bom')}
    if route=='BOM_BLOCKS':
        parent=next((m for m in table['metadata'] if m['key']=='모품목'),None)
        rows=list(row_values(cols))
        if not parent:
            return {'kind':'HOLD','reason':'PARENT_METADATA_NOT_FOUND'}
        loss=[{'cell':r['loss_percent']['cell'],'original':r['loss_percent']['value'],
               'decimal_fraction':str(Decimal(str(r['loss_percent']['value']))/100)} for r in rows]
        return {'kind':'confirmed-block draft','parent':parent,'rows':rows,'loss_percent_preview':loss,
                'preview':table_preview(table,'bom'),'reason':'BOM id/version/validity/status/component type missing'}
    if route=='BOM_HIERARCHY':
        rows,errors=level_paths(table)
        return {'kind':'levels to parent-child draft','rows':rows,'errors':errors,
                'reason':'nested basis/component type/versions require verification'}
    if route=='SALES_ORDER_REVIEW':
        rows=list(row_values(cols))
        totals=defaultdict(Decimal)
        included=[]
        for r in rows:
            key=str(r['order_date']['value'])[:7],r['sales_item']['value']
            if key[1] and re.fullmatch(r'\d{4}-\d{2}',key[0]) and r['ordered_qty']['value'] is not None:
                totals[key]+=Decimal(str(r['ordered_qty']['value']))
                included.append(r)
        conserved=sum(totals.values())==sum(Decimal(str(r['ordered_qty']['value'])) for r in included)
        return {'kind':'booked-order monthly reference only','reason':'confirmed eligibility/returns/cancellations/unit missing',
                'rows':included,'monthly':[{'period':p,'item':k,'booked_qty':str(v)} for (p,k),v in sorted(totals.items())],
                'conserved':conserved}
    if route=='INVENTORY_REVIEW':
        if source_column(cols,'closing_stock') is None:
            return {'kind':'physical stock fields only','preview':table_preview(table,'inventory'),
                    'reason':'snapshot date/item type/quantity scope requires confirmation'}
        rows=list(row_values(cols))
        checks=0
        for r in rows:
            numeric=[Decimal(str(r[k]['value'])) for k in ('initial_stock','receipts','issues','closing_stock')]
            checks+=numeric[0]+numeric[1]-numeric[2]==numeric[3]
        return {'kind':'transaction balance audit','formula_checked':checks,'rows':rows,
                'reason':'as-of date and approved warehouse aggregation are missing'}
    if route=='MIXED_MASTER':
        items=defaultdict(list)
        for r in row_values(cols):
            kind=r['account_type']['value']
            bucket='product' if kind=='제품' else 'material' if kind in ('원재료','부재료') else 'review'
            items[bucket].append(r)
        validations={}
        for entity,rows in items.items():
            if entity=='review':
                continue
            data=StringIO(newline='')
            w=csv.writer(data)
            w.writerow([entity+'_id',entity+'_name','base_unit','safety_stock_qty'])
            for r in rows:
                w.writerow([r[k]['value'] for k in ('mixed_item','mixed_name','mixed_unit','safety_stock')])
            preview=run_preview('master.csv',data.getvalue().encode(),entity)
            validations[entity]={'status':preview.status,'blocking':preview.blocking_error_count}
        return {'kind':'account-type split','buckets':dict(items),'preview':validations,
                'reason':'conflicting master duplicates remain for review'}
    if route=='PLANNING_WIDE':
        periods=[c for c in cols if c['role'] in ('period_bucket','workday_bucket')]
        keys=[c for c in cols if c['role'] not in ('period_bucket','workday_bucket')][:2]
        record=[]
        for c in periods:
            for i,cell in enumerate(c['cells']):
                value=exact_value(cell)
                if value not in (None,''):
                    record.append({'period_header':c['header'],'period_cell':c['cell'],'value':value,
                                   'value_cell':cell['cell'],'row_context':[
                                       {'cell':k['cells'][i]['cell'],'value':exact_value(k['cells'][i])} for k in keys]})
        return {'kind':'report long-form draft','cells':record,'reason':'calendar/measure policy needed; preserve report role'}
    return None


def registration_audit(catalog):
    result=[]
    for f in catalog:
        for i,t in enumerate(f['tables']):
            direct=defaultdict(set)
            transformable=defaultdict(set)
            for col in t['columns']:
                if not col['target']:
                    continue
                entity,field=col['target'].split('.')
                (direct if col['state']==DIRECT else transformable)[entity].add(field)
            if f['route']=='MIXED_MASTER':
                transformable['material'].update({'material_id','material_name','base_unit','safety_stock_qty'})
            scopes={}
            for entity in sorted(direct.keys()|transformable.keys()):
                required={field for field,spec in ENTITY_FIELDS[entity].items() if spec['required']}
                scopes[entity]={'missing_direct_required':sorted(required-direct[entity]),
                                'unconfirmed_transform_fields':sorted(transformable[entity]),
                                'direct_fields':sorted(direct[entity])}
            result.append({'file':f['file'],'sha256':f['sha256'],'index':i,'range':t['range'],
                           'route':f['route'],'scopes':scopes,'confirmed_outside_table_metadata':t['metadata'],
                           'registration_readiness':'REVIEW_REQUIRED' if scopes else 'OUTSIDE_REGISTRATION'})
    return result


def run():
    views,refs=catalog_inputs()
    score,trace=route_model(views,refs)
    catalog=json.loads((OUT/'original-catalog.json').read_bytes())['data']
    output=[]
    counts=defaultdict(Counter)
    for f in catalog:
        for i,t in enumerate(f['tables']):
            r=transform(t,f['route'])
            if r is None:
                continue
            r.update(case=f['key']+':'+str(i),file=f['file'],sha256=f['sha256'],range=t['range'],
                     persisted=False,auto_approve=False)
            output.append(r)
            c=counts[f['route']]
            c['tables']+=1
            c['rows']+=len(r.get('rows',[]))
            c['cells']+=len(r.get('cells',[]))
            c['balanced']+=r.get('formula_checked',0)
            c['bad_hierarchy']+=len(r.get('errors',[]))
            if isinstance(r.get('preview'),dict) and 'state' in r['preview']:
                c[r['preview']['state']]+=1
            c['conserved_sums']+=bool(r.get('conserved'))
            for mode,rows in r.get('buckets',{}).items():
                c[mode+'_rows']+=len(rows)
                if p:=r['preview'].get(mode):
                    c[mode+'_'+p['status']]+=1
    write(OUT/'workflow-results.json',{'routing':score,'routing_cases':trace,
                                       'prototype_counts':counts,'prototypes':output})
    write(OUT/'registration-audit.json',registration_audit(catalog))
    print(score,dict(counts),flush=True)


if __name__=='__main__':
    run()

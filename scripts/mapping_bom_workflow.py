"""Prototype BOM template assistance and coordinate-preserving flattening in isolation."""
from collections import Counter, defaultdict
import csv
from decimal import Decimal
from io import StringIO

import joblib
from openpyxl import Workbook, load_workbook

from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.pipeline import run_preview
from evaluate_mapping_bom import get_data, role_scores
from evaluate_mapping_research import write
from mapping_bom_data import OUT
from mapping_training_data import OUT as PAST, read_panel
from mapping_training_common import hash_file
from mapping_transfer_templates import RouteModel, template_training

HEADER=('bom_id','product_id','bom_version','status','is_active','valid_from','valid_to','base_qty')
LINE=('line_no','component_type','component_id','qty_per','unit','scrap_rate')
REQUIRED={k for k,v in ENTITY_FIELDS['bom'].items() if v['required']}


def public_value(cell):
    if cell.data_type=='f':
        raise ValueError(f'FORMULA_REVIEW:{cell.parent.title}!{cell.coordinate}')
    return {'value':cell.value,'sheet':cell.parent.title,'cell':cell.coordinate}


def cycle_exists(rows):
    adjacency=defaultdict(set)
    for row in rows:
        if row['component_type']['value']=='PRODUCT':
            adjacency[row['product_id']['value']].add(row['component_id']['value'])
    visited=set()
    visiting=set()

    def visit(node):
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        if any(visit(child) for child in adjacency.get(node, ())):
            return True
        visiting.remove(node)
        visited.add(node)
        return False

    return any(visit(parent) for parent in adjacency)


def flatten(path, *, component_g_to_kg=False, loss_percent=False):
    """Confirmed identifiers join header and detail records. Reject ambiguous or incomplete hierarchy."""
    book=load_workbook(path,data_only=False)
    try:
        headers={}
        for cells in book['Recipe cards'].iter_rows(min_row=2,max_col=len(HEADER)):
            row=dict(zip(HEADER,map(public_value,cells),strict=True))
            key=row['bom_id']['value']
            if not key:
                raise ValueError('MISSING_PARENT_KEY')
            if key in headers:
                raise ValueError('DUPLICATE_PARENT_KEY')
            headers[key]=row
        rows=[]
        for cells in book['Issue lines'].iter_rows(min_row=2,max_col=len(LINE)+1):
            key=public_value(cells[0])
            if key['value'] not in headers:
                raise ValueError('UNRESOLVED_PARENT_KEY')
            line=dict(zip(LINE,map(public_value,cells[1:]),strict=True))
            row=headers[key['value']] | line
            if missing:=sorted(f for f in REQUIRED if row[f]['value'] in (None,'')):
                raise ValueError('MISSING_REQUIRED:'+','.join(missing))
            if component_g_to_kg and row['unit']['value']=='g':
                row['qty_per']=row['qty_per']|{'converted':str(Decimal(str(row['qty_per']['value']))/1000)}
                row['unit']=row['unit']|{'converted':'kg'}
            if loss_percent and row['scrap_rate']['value'] is not None:
                row['scrap_rate']=row['scrap_rate']|{'converted':str(Decimal(str(row['scrap_rate']['value']))/100)}
            rows.append(row|{'__link__':key})
        if cycle_exists(rows):
            raise ValueError('PRODUCT_HIERARCHY_CYCLE')
        return rows
    finally:
        book.close()


def preview_projection(folder,key,rows,fields):
    out=StringIO(newline='')
    writer=csv.writer(out)
    writer.writerow(fields)
    workbook=Workbook()
    sheet=workbook.active
    sheet.title='BOM'
    sheet.append(fields)
    for r,row in enumerate(rows,2):
        values=[row.get(f,{}).get('converted',row.get(f,{}).get('value')) for f in fields]
        writer.writerow(values)
        sheet.append(values)
        for i,v in enumerate(values,1):
            if isinstance(v,str):
                sheet.cell(r,i).data_type='s'
    filename=key+'.csv'
    payload=out.getvalue().encode('utf-8')
    (folder/filename).write_bytes(payload)
    excel=folder/(key+'.xlsx')
    workbook.save(excel)
    workbook.close()
    validation=run_preview(filename,payload,'bom')
    body=list(csv.DictReader(StringIO(payload.decode('utf-8'))))
    recovered=load_workbook(excel,data_only=False,read_only=True)
    try:
        matrix=list(recovered.active.values)[1:]
    finally:
        recovered.close()
    copied=0
    retained_csv=0
    retained_xlsx=0
    converted=0
    for i,row in enumerate(rows):
        for j,f in enumerate(fields):
            if f not in row or row[f]['value'] is None:
                continue
            v=row[f]['value']
            if 'converted' in row[f]:
                converted+=1
                assert body[i][f]==row[f]['converted'] and matrix[i][j]==row[f]['converted']
                continue
            copied+=1
            retained_csv+=body[i][f]==str(v)
            retained_xlsx+=matrix[i][j]==v or (matrix[i][j] is None and v=='')
    return {'status':validation.status,'blocking':validation.blocking_error_count,
            'checked_against_master':validation.master_data_checked,'approval_available':False,
            'copied':copied,'retained_csv':retained_csv,'retained_xlsx':retained_xlsx,'converted':converted,
            'source_cells':rows}


def flat_projection(d):
    coords=d['positions']
    rows=[]
    for i in range(len(coords[0]['raw'])):
        row={}
        for c,p in zip(d['columns'],coords,strict=True):
            if (field:=c['expected']) and p['raw'][i]['type']!='f':
                cell=p['raw'][i]
                row[field]={'value':cell['value'],'sheet':d['sheet'],'cell':cell['cell']}
        rows.append(row)
    return rows


def hierarchical_fixture(folder,key):
    path=folder/(key+'-source.xlsx')
    if path.is_file():
        return path
    book=Workbook()
    header=book.active
    header.title='Recipe cards'
    header.append(HEADER)
    header.append(['B195','FG015','V1','APPROVED',True,'2050-02-01',None,10])
    header.append(['B199','FG016','V2','APPROVED',True,'2050-02-01',None,20])
    if key=='duplicate':
        header.append(['B195','FG017','V1','APPROVED',True,'2050-02-01',None,10])
    lines=book.create_sheet('Issue lines')
    lines.append(('parent_recipe',*LINE))
    lines.append(['B195',10,'PRODUCT','FG016',2,'EA',0])
    lines.append(['UNKNOWN' if key=='unknown' else 'B199',10,
                  None if key=='missing' else 'PRODUCT' if key=='cycle' else 'MATERIAL',
                  'FG015' if key=='cycle' else 'MT018',
                  '=1600+900' if key=='formula' else 2500,'g',2.5 if key=='unit-percent' else .025])
    book.save(path)
    book.close()
    return path


def bom_strength(rows,scores):
    per=defaultdict(dict)
    for row,p in zip(rows,scores,strict=True):
        if row['entity']!='bom':
            continue
        j=int(p.argmax())
        f=row['fields'][j]
        if f not in ('bom_id','product_id','component_id','qty_per','base_qty'):
            continue
        # Each role's evidence is attached to one source column. Distinct roles
        # cannot be inferred just because a single column mentioned both words.
        per[row['id']][f]=max(per[row['id']].get(f,0.),float(p[j]))
    result={}
    for doc,s in per.items():
        result[doc]=min(s.get('bom_id',0.),s.get('product_id',0.),s.get('component_id',0.),
                        max(s.get('base_qty',0.),s.get('qty_per',0.)))
    return result


def route_compare(docs,router,strength,threshold):
    data=[]
    for d in docs:
        p,_=router.retrieve(d)
        s=strength.get(d['id'],0.)
        new=p or ('bom' if s>=threshold else None)
        data.append({'id':d['id'],'expected':d.get('template_expected',d['entity']),
                     'old':p,'new':new,'structural_bom_score':s})
    return data


def metrics(data):
    result={}
    for method in ('old','new'):
        result[method]={'available':sum(d['expected'] is not None for d in data),
                        'correct':sum(d[method] and d['expected']==d[method] for d in data if d[method]),
                        'wrong':sum(d[method] and d['expected']!=d[method] for d in data if d[method])}
    return result


def run():
    folder=OUT/'workflows'
    folder.mkdir(exist_ok=True)
    routes,_=template_training()
    router=RouteModel(routes)
    expert=joblib.load(OUT/'role-models.joblib')['document']
    old=read_panel(PAST,'independent')
    new=read_panel(OUT,'holdout')
    # Evaluate routes only from source columns. Upstream type is unavailable for
    # route decisions, so the specialist proposes BOM for every document here.
    old_rows=[r | {'entity':'bom','fields':list(ENTITY_FIELDS['bom'])+['__NO_DIRECT__']} for r in get_data('independent')[0]]
    new_rows=[r | {'entity':'bom','fields':list(ENTITY_FIELDS['bom'])+['__NO_DIRECT__']} for r in get_data('holdout')[0]]
    old_strength=bom_strength(old_rows,role_scores(old_rows,expert))
    new_strength=bom_strength(new_rows,role_scores(new_rows,expert))
    trials={t:metrics(route_compare(old,router,old_strength,t)) for t in (.18,.26,.34,.42)}
    threshold=max(trials,key=lambda t:(trials[t]['new']['correct']-3*trials[t]['new']['wrong'],t))
    evaluated=route_compare(new,router,new_strength,threshold)
    flat=[]
    for d in new:
        if d['entity']!='bom':
            continue
        rows=flat_projection(d)
        confirmed={f for row in rows for f in row}
        result=preview_projection(folder,d['id'],rows,sorted(confirmed))
        flat.append(result | {'id':d['id'],'missing_required':sorted(REQUIRED-confirmed),
                              'source_sha256':d['source_sha256']})
    hierarchy={}
    for key in ('complete','unit-percent','missing','unknown','duplicate','cycle','formula'):
        path=hierarchical_fixture(folder,key)
        try:
            rows=flatten(path,component_g_to_kg=key=='unit-percent',loss_percent=key=='unit-percent')
            hierarchy[key]=preview_projection(folder,key,rows,[*HEADER,*LINE])
        except ValueError as error:
            hierarchy[key]={'blocked':str(error),'approval_available':False}
        hierarchy[key]['source_sha256']=hash_file(path)
    summary={'routes':metrics(evaluated),'routing_tune':trials,'routing_threshold':threshold,
             'flat':{'documents':len(flat),'statuses':Counter(x['status'] for x in flat),
                     **{key:sum(x[key] for x in flat) for key in ('copied','retained_csv','retained_xlsx')}},
             'hierarchical':{key:r.get('blocked',r.get('status')) for key,r in hierarchy.items()}}
    write(folder/'results.json',{'summary':summary,'routes':evaluated,'flat':flat,'hierarchy':hierarchy})
    print(summary,flush=True)


if __name__=='__main__':
    run()

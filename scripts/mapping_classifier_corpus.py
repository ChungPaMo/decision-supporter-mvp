"""Freeze column and cell references from original classifier fixtures, outside the team module."""
from collections import Counter, defaultdict
import argparse
from dataclasses import asdict
from datetime import date, datetime, time
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import random
import runpy
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.parsing import FileError
from app.ingest.profiling import parse_analysis_file
from contracts.interfaces.xlsx import XlsxTableSelection
from evaluate_classifier_xlsx import find_tables
from evaluate_mapping_research import write
from file_classifier.tables import find_tables_in_xlsx
from mapping_generalization_data import freeze
from mapping_research_data import sha

OUT=Path('.artifacts/mapping-research/classifier-corpus')
SAMPLES=Path('modules/file_classifier/samples')
SEED=20261131
DIRECT='DIRECT'
NON='NON_MATCH'
TRANSFORM='TRANSFORM'
UNKNOWN='REVIEW'
MODES=('original','detected','reference')
GEOMETRY=('header_row','data_start_row','data_end_row','first_col','last_col')
# Cohorts split by document source. A new seed shares its template.
SPLIT={'kr-form':'train','generic':'train','oracle-capacity':'train',
       'kurbel':'development','cpim-mps':'development',
       'oee':'calibration','textbook':'calibration',
       'sap':'final','oracle-mps':'final','wikiversity-mps':'final'}
# Positions refer to the generator's semantic fields, independently of production aliases.
# * denotes remaining period columns. + is verbatim, > requires an extraction policy.
ROLES={
 'bom_structure_table':'parent_item+bom.product_id child_item+bom.component_id component_usage+bom.qty_per',
 'bom_sap_multilevel':'hierarchy_depth>bom.component_id bom_line>bom.line_no erp_item_category>bom.component_type child_item+bom.component_id child_name component_usage>bom.qty_per component_unit+bom.unit ?assembly_marker',
 'bom_kr_form':'bom_line+bom.line_no child_item+bom.component_id child_name specification component_unit+bom.unit component_usage+bom.qty_per loss_percent>bom.scrap_rate country price notes',
 'mps_wikiversity':'plan_measure period_bucket*',
 'mps_cpim':'plan_measure period_bucket*',
 'mps_oracle_entries':'planned_item schedule_start schedule_end planned_production daily_production',
 'mps_kr_weekly':'ordinal planned_item product_name production_unit workday_bucket workday_bucket workday_bucket workday_bucket workday_bucket workday_bucket production_sum notes',
 'mrp_textbook_records':'mrp_measure period_bucket*',
 'mrp_sap_md04':'planning_date mrp_element document_ref reschedule_date exception incoming_or_required projected_inventory',
 'mrp_kr_form':'ordinal material_code material_name material_unit gross_requirements on_hand_snapshot safety_stock allocated_stock open_purchase net_requirements lead_time planned_purchase',
 'rccp_oracle_load_ratio':'planning_week required_hours available_hours capacity_load',
 'rccp_oracle_bucketed':'planning_week department resource required_hours',
 'rccp_oracle_bill_of_resources':'planned_item operation_seq department resource offset_days required_hours basis_quantity load_basis total_hours source_item',
 'rccp_oracle_required_hours':'planned_item schedule_date planned_production required_hours required_date',
 'rccp_kr_form':'resource capacity_measure period_bucket*',
 'crp_sap_cm01':'planning_week required_hours available_hours capacity_load remaining_hours time_unit',
 'crp_sap_details':'order_category production_order planned_item operation_seq setup_hours processing_hours earliest_start latest_finish time_unit',
 'crp_kr_form':'ordinal work_center production_order planned_item operation_seq setup_hours processing_hours load_hours earliest_start latest_finish',
 'mes_kr_daily_log':'work_time product_name specification actual_units operation operator quality_check defect_action quality_result',
 'mes_kr_weekly_status':'ordinal weekday staff_count good_units defect_units defect_rate defect_reason supervisor',
 'mes_kr_defects':'report_month actual_units defect_units defect_rate product_name defect_reason remediation',
 'mes_oee':'resource_code resource_name load_minutes run_minutes stop_minutes availability performance quality_rate oee',
 'mes_sap_confirmations':'production_order operation_seq planned_item work_center good_units defect_units production_unit posting_date operator',
 'erp_stock_kurbel':'stock_item+inventory.item_id physical_stock+inventory.on_hand_qty shopfloor_stock reserved_stock>inventory.allocated_qty open_purchase reorder_level safety_stock',
 'erp_supplier_kurbel':'supplier_id supplier_name address contact payment_terms supplier_rating credit_limit',
 'erp_customer_kurbel':'customer_id customer_name address contact customer_rating credit_limit',
 'erp_kr_sales':'ordinal order_date>monthly_demand.period sales_order customer_name sales_item>monthly_demand.product_id product_name ordered_qty>monthly_demand.demand_qty price net_amount tax promised_date',
 'erp_kr_po':'ordinal purchase_date purchase_order supplier_name material_code material_name material_unit ordered_qty price net_amount promised_date po_state',
 'erp_kr_item':'ordinal mixed_item>product.product_id mixed_name>product.product_name specification account_type mixed_unit>product.base_unit replenishment safety_stock>product.safety_stock_qty enabled',
 'erp_kr_stock':'ordinal warehouse stock_item+inventory.item_id material_name stock_unit+inventory.unit initial_stock receipts issues closing_stock>inventory.on_hand_qty',
 'erp_kr_price':'ordinal product_code customer_name price currency price_start price_end',
 'etc_hr':'employee_id employee_name department title hired_date employed',
 'etc_attendance':'attendance_date employee_id employee_name clock_in clock_out overtime_hours',
 'etc_minutes':'ordinal agenda decision owner deadline',
 'etc_survey':'survey_id age_group gender satisfaction repurchase opinion',
 'etc_training':'course training_date instructor participants course_hours venue',
 'etc_vehicle':'drive_date plate driver destination mileage fuel',
 'etc_energy':'report_month energy_source usage energy_unit charges',
 'etc_contacts':'department employee_name phone extension emergency_role',
 'etc_safety':'inspection_date inspection_zone inspection_item inspection_result inspector action',
 'etc_supplies':'request_date requester supply_name requested_count purpose approver_flag',
}
ROUTES={
    'bom_structure_table':'BOM_FLAT','bom_sap_multilevel':'BOM_HIERARCHY','bom_kr_form':'BOM_BLOCKS',
    'erp_kr_sales':'SALES_ORDER_REVIEW','erp_kr_item':'MIXED_MASTER',
    'erp_stock_kurbel':'INVENTORY_REVIEW','erp_kr_stock':'INVENTORY_REVIEW',
    'mps_wikiversity':'PLANNING_WIDE','mps_cpim':'PLANNING_WIDE','mps_kr_weekly':'PLANNING_WIDE',
    'mrp_textbook_records':'PLANNING_WIDE','rccp_kr_form':'PLANNING_WIDE',
}
SCRIPT_PATH=SAMPLES/'make_samples.py'


def display(value):
    if isinstance(value,(date,datetime,time)):
        return value.isoformat()
    return value


def indicator(template,index,width):
    parts=ROLES[template].split()
    if parts[-1].endswith('*'):
        parts=parts[:-1]+[parts[-1][:-1]]*(width-len(parts)+1)
    if len(parts)!=width:
        raise ValueError((template,width,parts))
    token=parts[index]
    if '+' in token:
        role,field=token.split('+')
        return role,field,DIRECT
    if '>' in token:
        role,field=token.split('>')
        return role,field,TRANSFORM
    return (token[1:],None,UNKNOWN) if token.startswith('?') else (token,None,NON)


def precise_values(raw,sheet_index):
    # Keep the decimal spelling in the Excel XML beside the typed openpyxl value.
    ns='{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    with ZipFile(BytesIO(raw)) as package:
        sheet=ET.fromstring(package.read(f'xl/worksheets/sheet{sheet_index}.xml'))
    return {node.get('r'):node.find(ns+'v').text for node in sheet.iter(ns+'c')
            if node.get('t','n')=='n' and node.find(ns+'v') is not None}


def record_cell(cell,precise):
    return {'cell':cell.coordinate,'value':display(cell.value),'type':cell.data_type,
            'number_format':cell.number_format,'numeric_lexeme':precise.get(cell.coordinate)}


def probe_sheet(parsed,above=()):
    return {'sheet':parsed.name,'header_rows':parsed.header_rows,'context':list(above),
            'columns':[{'col':h.col,'header':h.display,'name':h.name,'group':h.group,
                        'values':[row.cells[i].value if i<len(row.cells) else None for row in parsed.rows[:24]],
                        'types':[row.cells[i].kind if i<len(row.cells) else 'empty' for row in parsed.rows[:24]]}
                       for i,h in enumerate(parsed.header)]}


def run_range(name,raw,fp,geometry,context):
    proposal={k:geometry[k] for k in GEOMETRY}
    try:
        sheet,=parse_analysis_file(name,raw,XlsxTableSelection(sheet=geometry['sheet'],source_sha256=fp,**proposal)).sheets
        return probe_sheet(sheet,context),None
    except FileError as err:
        return None,err.code


def previous_context(ws,header,first,last):
    result=[]
    for row in range(max(1,header-5),header):
        values=[c for c in (ws.cell(row,k).value for k in range(first,last+1))
                if isinstance(c,str) and c.strip()]
        if values:
            result.append(' '.join(values)[:200])
    return result


def build_side_metadata(ws,block,header,first,last):
    if not block or block['kind']!='kv':
        return []
    expected={str(k):v for k,v in block['pairs']}
    found=[]
    for row in ws.iter_rows(min_row=max(1,header-6),max_row=header-1,min_col=first,max_col=max(last,first+5)):
        for i,cell in enumerate(row):
            if not isinstance(cell.value,str):
                continue
            key,separator,value=cell.value.partition(':')
            if separator and key.strip() in expected:
                found.append({'key':key.strip(),'value':value.strip(),'cells':[cell.coordinate]})
            elif cell.value.strip() in expected and i+1<len(row):
                found.append({'key':cell.value.strip(),'value':display(row[i+1].value),
                              'cells':[cell.coordinate,row[i+1].coordinate]})
    return found


def match(range_,target):
    if range_['sheet']!=target['sheet']:
        return (0,0,0)
    rows=max(0,min(range_['data_end_row'],target['data_end_row'])-max(range_['data_start_row'],target['data_start_row'])+1)
    columns=max(0,min(range_['last_col'],target['last_col'])-max(range_['first_col'],target['first_col'])+1)
    return (int(range_['header_row']==target['header_row']),rows*columns,-abs(range_['header_row']-target['header_row']))


def assign_tables(ranges,targets):
    # Exact/header-aligned match first. Preserve a one-to-one audit record for misses.
    used=set()
    assignments=[]
    for profile in targets:
        options=[(match(box,profile),i) for i,box in enumerate(ranges)
                 if i not in used and box['sheet']==profile['sheet']]
        rank,i=max(options,default=((0,0,0),None))
        if rank[:2]==(0,0):
            i=None
        if i is not None:
            used.add(i)
        assignments.append(i)
    return assignments,sorted(set(range(len(ranges)))-used)


def inspect(path,label,blocks,seed):
    raw=path.read_bytes()
    digest=sha256(raw).hexdigest()
    book=load_workbook(BytesIO(raw),data_only=False)
    try:
        ws=book.active
        meta={s.title:{'visibility':s.sheet_state,'max_row':s.max_row,'max_col':s.max_column,
                       'merged':[str(v) for v in s.merged_cells.ranges],
                       'hidden':[letter for letter,col in s.column_dimensions.items() if col.hidden]}
              for s in book.worksheets}
        raw_numbers=precise_values(raw,book.worksheets.index(ws)+1)
        locations=find_tables(ws,blocks)
        table_blocks=[(i,b) for i,b in enumerate(blocks) if b['kind']=='table']
        gold=[]
        for location,(index,block) in zip(locations,table_blocks,strict=True):
            header,start,stop=location['row'],location['row']+1,location['row']+location['body_rows']
            first,last=location['first_col'],location['last_col']
            g={'sheet':ws.title,'header_row':header,'data_start_row':start,'data_end_row':stop,
               'first_col':first,'last_col':last,'total_row':stop+1 if block['total'] else None,
               'header_group_row':header-1 if block['groups'] else None}
            columns=[]
            fields=defaultdict(set)
            for i,j in enumerate(range(first,last+1)):
                role,target,state=indicator(label['template'],i,last-first+1)
                cells=[record_cell(ws.cell(r,j),raw_numbers) for r in range(start,stop+1)]
                physical=ws.cell(header,j)
                if state==DIRECT:
                    entity,field=target.split('.')
                    fields[entity].add(field)
                columns.append({'col':j,'cell':physical.coordinate,'header':display(physical.value),
                                'generator_header':display(block['headers'][i]),'role':role,'target':target,
                                'state':state,'hidden':bool(ws.column_dimensions[get_column_letter(j)].hidden),
                                'samples':[c['value'] for c in cells[:6]],
                                'basis':'generator table field at verified position; reviewed contract dictionary',
                                'cells':cells})
            missing={entity:sorted(k for k,v in ENTITY_FIELDS[entity].items() if v['required'] and k not in found)
                     for entity,found in fields.items()}
            side=build_side_metadata(ws,blocks[index-1] if index and label['category']=='BOM' else None,header,first,last)
            gold.append({'range':g,'columns':columns,'missing':missing,'metadata':side})
        ranges=[asdict(v) for v in find_tables_in_xlsx(raw)]
        assignments,unmatched=assign_tables(ranges,[t['range'] for t in gold])
        parsed=parse_analysis_file(path.name,raw)
        ordinary={p.name:p for p in parsed.sheets}
        # The default parser returns at most one logical table per sheet.
        default_used=set()
        for t,assigned in zip(gold,assignments,strict=True):
            geom=t['range']
            ctx=previous_context(ws,geom['header_row'],geom['first_col'],geom['last_col'])
            original_sheet=ordinary.get(ws.title)
            original=None
            if original_sheet is not None and ws.title not in default_used:
                orig_header=max(original_sheet.header_rows)
                on_another_table=any(v['range']['header_row']==orig_header and v is not t for v in gold)
                if not on_another_table:
                    original=probe_sheet(original_sheet,previous_context(ws,orig_header,1,original_sheet.width))
                    default_used.add(ws.title)
            if assigned is None:
                located,err=None,'TABLE_NOT_DETECTED'
                exact=False
            else:
                box=ranges[assigned]
                exact=all(box[k]==geom[k] for k in GEOMETRY)
                located,err=run_range(path.name,raw,digest,box,
                                      previous_context(ws,box['header_row'],box['first_col'],box['last_col']))
            reference,ref_err=run_range(path.name,raw,digest,geom,ctx)
            t['observed']={'original':original,'detected':located,'reference':reference}
            t['errors']={'original':None if original else 'NO_TABLE_VIEW','detected':err,'reference':ref_err}
            t['detected_exact_geometry']=exact
            t['detected_range']=ranges[assigned] if assigned is not None else None
        return {'key':f'{seed}:{digest}','file':path.name,'sha256':digest,'seed':seed,'category':label['category'],
                'template':label['template'],'source':label['source'],'partition':SPLIT[label['source']],
                'old_split':label['split'],'historical_use':
                ('flat mapping 27 columns panel' if label['template']=='bom_structure_table' else 'prior workbook/parser & detector study')
                if seed!=SEED else 'new seed, known templates',
                'route':ROUTES.get(label['template'],'OUTSIDE_REGISTRATION'),'sheets':meta,
                'canonical_sheet':ws.title,'tables':gold,'unmatched_detector':[ranges[i] for i in unmatched]}
    finally:
        book.close()


def build(seed=None):
    generator=runpy.run_path(str(SCRIPT_PATH))
    if seed:
        generator['build'].__globals__['SEED']=seed
    items=generator['build']()
    return generator,items


def create_seed():
    folder=OUT/f'seed-{SEED}'
    folder.mkdir(parents=True,exist_ok=True)
    generator,entries=build(SEED)
    rng=random.Random(SEED+1)
    for item in entries:
        blocks,offset,extra,sheet=item['_write']
        path=folder/item['file']
        if not path.exists():
            generator['write_workbook'](path,rng,random.Random(f"{SEED}-style-{item['file']}"),
                                        blocks,offset,extra,sheet,item['source'])
    return folder,entries


def prepare():
    OUT.mkdir(parents=True,exist_ok=True)
    labels=json.loads((SAMPLES/'labels.json').read_bytes())
    orig_seed=labels['seed']
    _,generated=build()
    assert [{k:v for k,v in item.items() if k!='_write'} for item in generated]==labels['files']
    if {v['template'] for v in generated}!=ROLES.keys():
        raise ValueError('Uncovered generator templates')
    manifests={}
    for name,seed,folder,entries in (
        ('original',orig_seed,SAMPLES/'inbox',generated),
        ('new-seed',SEED,*create_seed()),
    ):
        print('reading',name,len(entries),flush=True)
        catalog=[]
        for index,item in enumerate(entries):
            record=inspect(folder/item['file'],item,item['_write'][0],seed)
            catalog.append(record)
            if index%50==49:
                print(name,index+1,flush=True)
        # Document byte identifiers and source families are never overlap across partitions.
        fingerprints={f['sha256'] for f in catalog}
        if len(fingerprints)!=len(catalog):
            raise ValueError('Duplicate original workbook bytes')
        digest=freeze(catalog,OUT/(name+'-catalog.json'))
        if any(sha256((folder/f['file']).read_bytes()).hexdigest()!=f['sha256'] for f in catalog):
            raise ValueError('Workbook bytes changed during read')
        manifests[name]={'sha256':digest,'files':len(catalog),'partitions':Counter(d['partition'] for d in catalog),
                         'tables':sum(len(f['tables']) for f in catalog),
                         'columns':Counter(c['state'] for f in catalog for t in f['tables'] for c in t['columns']),
                         'detector_exact':sum(t['detected_exact_geometry'] for f in catalog for t in f['tables']),
                         'strict_errors':{mode:Counter(t['errors'][mode] for f in catalog for t in f['tables'] if t['errors'][mode])
                                          for mode in MODES}}
    manifests['source_label_sha256']=sha256((SAMPLES/'labels.json').read_bytes()).hexdigest()
    manifests['generator_sha256']=sha256(SCRIPT_PATH.read_bytes()).hexdigest()
    freeze(manifests,OUT/'manifest.json')
    print(manifests,flush=True)
    audit_catalogs()


def audit_catalogs():
    counts=defaultdict(Counter)
    sources=defaultdict(set)
    templates=defaultdict(set)
    headers=defaultdict(set)
    features=defaultdict(set)
    file_hashes=set()
    geometry=Counter()
    for cohort in ('original','new-seed'):
        package=json.loads((OUT/(cohort+'-catalog.json')).read_bytes())
        if sha(package['data'])!=package['sha256']:
            raise ValueError('Corpus fingerprint differs')
        for f in package['data']:
            if f['sha256'] in file_hashes:
                raise ValueError('Repeated source workbook bytes')
            file_hashes.add(f['sha256'])
            split=f['partition']
            sources[f['source']].add(split)
            templates[f['template']].add(split)
            c=counts['|'.join((cohort,split,f['source'],f['template']))]
            c['files']+=1
            if cohort=='original':
                for extra in f['unmatched_detector']:
                    geometry['extra_canonical' if extra['sheet']==f['canonical_sheet'] else 'extra_other_sheet']+=1
            for table in f['tables']:
                c['tables']+=1
                c.update(col['state'] for col in table['columns'])
                if v:=table['observed']['reference']:
                    tokens=[' '.join(col['header'].casefold().split()) for col in v['columns']]
                    headers[sha(tokens)].add(split)
                    features[sha([(key,col['values']) for key,col in zip(tokens,v['columns'],strict=True)])].add(split)
                if cohort=='original':
                    geom=table['range']
                    geometry['grouped_table']+=geom['header_group_row'] is not None
                    geometry['multi_file_tables']+=len(f['tables'])>1
                    geometry['hidden_columns']+=sum(col['hidden'] for col in table['columns'])
                    if raw:=table['observed']['original']:
                        geometry['original_true_header']+=geom['header_row'] in raw['header_rows']
    for grouping in (sources,templates,features):
        if any(len(v)>1 for v in grouping.values()):
            raise ValueError('Partition overlap in sources/templates or exact model input')
    report={'scopes':counts,'shared_bytes':0,'exact_features_cross_partition':0,'geometry':geometry,
            'shared_header_shapes':sum(len(v)>1 for v in headers.values()),
            'sources':{k:sorted(v) for k,v in sources.items()},'templates':{k:sorted(v) for k,v in templates.items()}}
    write(OUT/'isolation.json',report)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--audit-only',action='store_true')
    (audit_catalogs if cli.parse_args().audit_only else prepare)()


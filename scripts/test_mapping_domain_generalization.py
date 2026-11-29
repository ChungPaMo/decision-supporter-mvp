"""Focused tests for safety, deferral, and representation-neutral research decisions."""

from io import BytesIO

from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.profiling import parse_analysis_file
from evaluate_mapping_domain_generalization import claims_by_column
from mapping_candidate_selection import observations
from mapping_domain_generalization import choose, features, needs_review
from mapping_phase5_evidence import observe_sheet, verify
from openpyxl import Workbook


def observed_column():
    row = {'scope': 'bom', 'id': 'table:0', 'header': 'Assembly document identifier',
           'sample': ['DOC-101','DOC-102'], 'guard': {'bom_id': None, 'component_id': None}}
    return observations([row], [None], ['component_id'], [{'bom_id': .05, 'component_id': .95}],
                        [{'bom_id': .10, 'component_id': .88}], scoped=True)


def test_same_provider_response_does_not_gain_weight_and_external_counterevidence_can_reopen():
    table = observed_column()
    settings = {'reference':['component_id'], 'challenger':['bom_id'], 'confidence':[{'bom_id': .80}], 'mode':'calibrated'}
    once = claims_by_column(1, [('preview',{0:'bom_id'}), ('preview',{0:'bom_id'})])
    assert choose(table, claims=once, **settings)[0] == ['component_id']
    independently_supported = claims_by_column(1, [('preview',{0:'bom_id'}), ('pro',{0:'bom_id'})])
    assert choose(table, claims=independently_supported, **settings)[0] == ['bom_id']


def test_reference_is_retained_on_challenger_abstention_and_explicit_counterevidence_blocks_addition():
    table = observed_column()
    assert choose(table,['bom_id'],[None],[{}],[{}],mode='calibrated')[0] == ['bom_id']
    opposition = claims_by_column(1, [('pro',{0:'NEEDS_TRANSFORM'}), ('preview',{0:'bom_id'})])
    assert choose(table,[None],['bom_id'],opposition,[{'bom_id':.95}],mode='calibrated')[0] == [None]
    assert needs_review(table,[None])


def test_equivalent_observable_csv_and_xlsx_use_the_same_features_and_decisions():
    csv = b'Assembly key,input item\nAS-200,RM-400\nAS-200,RM-401\n'
    workbook = Workbook()
    for row in (('Assembly key','input item'),('AS-200','RM-400'),('AS-200','RM-401')):
        workbook.active.append(row)
    binary = BytesIO()
    workbook.save(binary)

    def read_table(filename, raw):
        parsed = parse_analysis_file(filename,raw,None)
        sheet, profiles, evidence = observe_sheet(parsed, 'SYNTHETIC-REPLAY')
        rows = [{'scope':'bom', 'id':f'{filename}:{i}', 'header':h.display,
                 'sample':[r.cells[i].value for r in sheet.rows],
                 'guard':{field:verify(field,h,p,e) for field in ENTITY_FIELDS['bom']}}
                for i,(h,p,e) in enumerate(zip(sheet.header,profiles,evidence,strict=True))]
        strengths = [{'bom_id':.9,'component_id':.1},{'bom_id':.1,'component_id':.9}]
        return observations(rows,[None,None],['bom_id','component_id'],strengths,strengths,scoped=True)

    csv_table, xlsx_table = read_table('a.csv',csv), read_table('b.xlsx',binary.getvalue())
    assert [c['row']['guard'] for c in csv_table] == [c['row']['guard'] for c in xlsx_table]
    assert features(csv_table)==features(xlsx_table)
    args = (['bom_id','component_id'], ['bom_id','component_id'],[{},{}],[{},{}])
    assert choose(csv_table,*args,mode='calibrated')[0]==choose(xlsx_table,*args,mode='calibrated')[0]

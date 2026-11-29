"""Offline type retrieval and template fit with independently confirmed projection."""
from collections import Counter
import json

import numpy as np
from scipy.optimize import linear_sum_assignment
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from app.ingest.mapping import ENTITY_FIELDS, map_sheet, norm_header
from app.ingest.parsing import FileError
from app.ingest.profiling import parse_analysis_file, value_formats
from contracts.interfaces.xlsx import XlsxTableSelection
from evaluate_mapping_generalization import historical, training_sections
from evaluate_mapping_research import write
from mapping_generalization_data import OUT as PARENT
from mapping_generalization_templates import make_projection, recommend as previous_retrieval, reference_signatures
from mapping_hold_recall_workflow import catalog
from mapping_research_data import csv_bytes
from mapping_transfer_data import OUT


def text_of(doc):
    # Source title occurs in the source file or describes the named public report.
    title = doc['title']
    return ' '.join([title, title, *[c['header'] for c in doc['columns']]])


def template_target(doc):
    return doc.get('template_expected',doc['entity'])


def template_training():
    from mapping_transfer_rank import select_sample
    sets = training_sections()
    docs = (select_sample(sets['Phase 1 generator train'],24) + sets['HOLD train']
            + sets['HOLD development'] + sets['Phase 6 development'])
    previous_workbook=json.loads((PARENT/'workbook-panel.json').read_bytes())['data']
    previous_public=json.loads((PARENT/'public_actual-panel.json').read_bytes())['data']
    # Additional known non-registration and ledger titles; no final panel examples.
    controls={'uci-retail':'sales_ledger','invoice-not-demand-0':'sales_ledger',
              'uci-garments':'OUTSIDE','two-sheets-0':'OUTSIDE'}
    docs += [d | {'template_expected':controls[d['id']]} for d in previous_workbook+previous_public if d['id'] in controls]
    return docs,controls


class RouteModel:
    def __init__(self, docs):
        self.vectorizer=TfidfVectorizer(analyzer='char',ngram_range=(2,5),min_df=2,sublinear_tf=True)
        self.matrix=self.vectorizer.fit_transform([text_of(d) for d in docs])
        self.targets=np.array([template_target(d) for d in docs])
        self.classifier=LogisticRegression(max_iter=350,C=3.,class_weight='balanced').fit(self.matrix,self.targets)

    @staticmethod
    def structure(doc, name):
        standard=ENTITY_FIELDS.get(name)
        if not standard:
            return 0.
        req=[field for field,opt in standard.items() if opt['required']]
        kinds={f:templates_kind(name,f) for f in req}
        vectors=[]
        for source in doc['columns']:
            samples=[value_formats(v) for v in source['values'] if v]
            n=max(1,len(samples))
            vec={'unit':sum(bool(unit) for _,_,_,unit in samples)/n,
                 'numeric':sum(bool(num and not fmt) for num,_,fmt,_ in samples)/n,
                 'ratio':sum(bool(num and not fmt) for num,_,fmt,_ in samples)/n,
                 'month':sum(bool(fmt and fmt.endswith('_MONTH')) for _,_,fmt,_ in samples)/n,
                 'date':sum(bool(fmt and fmt.endswith('_DATE')) for _,_,fmt,_ in samples)/n,
                 'code':sum(bool(code and not fmt and not unit) for _,code,fmt,unit in samples)/n,
                 'text':sum(bool(not (num or fmt or unit)) for num,_,fmt,unit in samples)/n}
            vectors.append([vec.get(kinds[field], .2 if samples else 0.) for field in req])
        scores=np.asarray(vectors)
        r,c=linear_sum_assignment(scores,maximize=True)
        return float(scores[r,c].sum()/len(req))

    def retrieve(self, doc):
        x=self.vectorizer.transform([text_of(doc)])
        probability=self.classifier.predict_proba(x)[0]
        similarities=(x @ self.matrix.T).toarray()[0]
        ranked=[]
        for label,p in zip(self.classifier.classes_,probability,strict=True):
            knn=float(np.max(similarities[self.targets==label],initial=0))
            profile=self.structure(doc,label)
            if label=='OUTSIDE':
                profile=0.
            score=.64*p+.21*knn+.15*profile
            ranked.append({'template':label,'score':float(score),'classifier':float(p),'example':knn,'required_type_fit':profile})
        ranked.sort(key=lambda r:-r['score'])
        lead,second=ranked[:2]
        fits=(lead['required_type_fit']>=.30 if lead['template'] in ENTITY_FIELDS else lead['example']>=.25)
        accepted=(lead['template']!='OUTSIDE' and lead['score']>=.37 and lead['score']-second['score']>=.08 and fits)
        return (lead['template'] if accepted else None),ranked


def templates_kind(entity,field):
    from mapping_research_features import CATALOG
    k=CATALOG[entity][field]['kind']
    return 'code' if k.endswith('code') else 'numeric' if k=='number' else 'text' if k=='name' else k


def source_for(d):
    s=d.get('selection')
    if s:
        name=d['source_file']
        return name,(PARENT/'workbooks'/name).read_bytes(),XlsxTableSelection.model_validate(s)
    return d['id']+'.csv',csv_bytes(d),None


def case(d, model, forms, references, control):
    wanted=control.get(d['id'],template_target(d))
    wanted=None if wanted=='OUTSIDE' else wanted
    filename,raw,sel=source_for(d)
    original=None
    blocked=None
    try:
        parsed=parse_analysis_file(filename,raw,sel)
        original=previous_retrieval(parsed,forms,references)
    except FileError as exc:
        blocked=exc.code
    suggested,ranks=model.retrieve(d) if not blocked else (None,[])
    # Keep a prior exact/structural lead when present; otherwise use the independent
    # document model to offer a non-binding form, then inspect unresolved requirements.
    route=(original or {}).get('template') or suggested
    missing=[]
    if route in ENTITY_FIELDS and not blocked:
        sheet,=parsed.sheets
        exact=map_sheet(sheet,entity=route)
        missing=sorted({f for f,m in ENTITY_FIELDS[route].items() if m['required']} - exact.fields.keys())
    if not original:
        old_reason='PARSER_BLOCKED'
    elif original.get('template'):
        old_reason=None
    elif original['candidates'][0]['required_hits']==0:
        old_reason='NO_EXACT_REQUIRED_ANCHORS'
    elif original['candidates'][0]['template']!=wanted:
        old_reason='INCOMPATIBLE_OR_COMPETING_TEMPLATE'
    else:
        old_reason='REQUIRED_COVERAGE_OR_CONFIDENCE_MARGIN'
    projection=None
    # Working with supplied coordinates demonstrates validation, regardless of the retrieval score.
    # Public observed rows are left in their original publication representation.
    if not blocked and wanted in ENTITY_FIELDS and 'template_expected' in d and d.get('source_file') not in ('cnc.csv','weekly.zip'):
        confirmed={c['expected']:i for i,c in enumerate(d['columns'],(sel.first_col if sel else 1)) if c['expected']}
        if confirmed:
            projection=make_projection(filename,raw,wanted,confirmed,sel)
    elif not blocked and wanted in ENTITY_FIELDS and sel:
        confirmed={c['expected']:i for i,c in enumerate(d['columns'],sel.first_col) if c['expected']}
        projection=make_projection(filename,raw,wanted,confirmed,sel)
    action=(f'Confirm the original columns or acquire missing required fields: {", ".join(missing)}.' if missing else
            'Confirm event date, sign and quantity, then aggregate eligible sales by confirmed product and month.' if route=='sales_ledger' else
            'Select the correct source table and confirm the business meaning before any conversion.' if not route else
            'Confirm each mapping and run the existing validator before requesting approval.')
    return {'document':d['id'],'expected':wanted,'prior':original,'prior_failure':old_reason,'suggested':route,
            'route_candidates':ranks,'required_without_verified_alias':missing,'projection':projection,
            'parse_blocked':blocked,'guidance':action,'approval_available':False}


def summarize(records):
    c=Counter(documents=len(records),eligible=0,prior_correct=0,recommended=0,new_correct=0,new_wrong=0,
              needs_required_check=0,projected=0,passed=0,preserved=0,modified=0)
    for r in records:
        c['eligible']+=r['expected'] is not None
        c['prior_correct']+=bool(r['expected'] and (r['prior'] or {}).get('template')==r['expected'])
        correct=bool(r['suggested'] and r['suggested']==r['expected'])
        c['recommended']+=bool(r['suggested'])
        c['new_correct']+=correct
        c['new_wrong']+=bool(r['suggested'] and not correct)
        c['needs_required_check']+=bool(r['required_without_verified_alias'])
        if p:=r['projection']:
            c['projected']+=bool(p['rows'])
            c['passed']+=p['status']=='READY_FOR_APPROVAL' and p['blocking_errors']==0
            c['preserved']+=p['copied']
            c['modified']+=p['changed']
    return dict(c)


def main():
    train,controls=template_training()
    model=RouteModel(train)
    forms,refs=catalog(),reference_signatures()
    packs={}
    for label,directory,name in [('retired_workbook',PARENT,'workbook'), *[(k,OUT,k) for k in
                                  ('company_synthetic','public_observed','public_derived')]]:
        docs=json.loads((directory/(name+'-panel.json')).read_bytes())['data']
        cases=[case(d,model,forms,refs,controls) for d in docs]
        packs[label]={'summary':summarize(cases),'by_type':{
            k or 'unsupported':summarize([r for r in cases if r['expected']==k])
            for k in sorted({r['expected'] for r in cases},key=str)},'cases':cases}
    write(OUT/'template-results.json',packs)
    print({name:r['summary'] for name,r in packs.items()})


if __name__=='__main__':
    main()

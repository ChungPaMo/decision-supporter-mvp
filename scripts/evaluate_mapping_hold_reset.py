"""Mapping-only precision and HOLD benchmark; the document and schema are given."""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
import re
import shutil

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from app.ingest.validation import normalize_unit
from evaluate_mapping_classifier_corpus import baseline_paths, exact, observed_doc, predict_ranks
from evaluate_mapping_research import write
from evaluate_mapping_training import normalized
from mapping_classifier_corpus import DIRECT, NON, OUT as CORPUS, SEED, TRANSFORM, UNKNOWN, ROLES, SAMPLES
from mapping_bom_data import OUT as BOM
from mapping_generalization_data import OUT as GENERAL, freeze
from mapping_hold_reset_data import OUT, make_panel
from mapping_research_data import sha
from mapping_training_classical import as_scores
from mapping_training_common import NONE, RunClock, assemble, hash_file
from mapping_training_data import OUT as PAST
from mapping_training_identity import apply_identity
from mapping_transfer_rank import SemanticTransfer, training_corpora
from evaluate_mapping_bom import contexts, predictor


BASE='new-ensemble'
METHODS=('exact','rapidfuzz','hold-recovery','latest-model','lightgbm','hist-gradient','embedding',
         'bom-specialist','prior-ranking','prior-combination','learned-lambda',
         'learned-catboost','learned-pairwise',BASE)
SCOPE_ROUTES={'BOM_FLAT':'bom','BOM_HIERARCHY':'bom','BOM_BLOCKS':'bom','INVENTORY_REVIEW':'inventory'}


@dataclass(frozen=True)
class Decision:
    primary: str | None = None
    review: tuple[str,...] = ()
    raw: tuple[str,...] = ()
    source: str = 'none'


@dataclass
class Column:
    identifier: str
    file: str
    partition: str
    scope: str | None
    state: str
    field: str | None
    physical: int
    record: dict | None
    matrix: np.ndarray | None
    scores: dict
    rules: dict
    structure: dict


def read_json(path):
    return json.loads(path.read_bytes())


def read_frozen(path):
    payload=read_json(path)
    if sha(payload['data'])!=payload['sha256']:
        raise ValueError(f'Frozen input changed: {path.name}')
    return payload


def load_frozen_model(name,digest):
    path=OUT/(name+'.joblib')
    if hash_file(path)!=digest:
        raise ValueError(f'Frozen model changed: {path.name}')
    return joblib.load(path)


def verify_inputs():
    manifests={}
    prior=read_frozen(CORPUS/'original-catalog.json')
    previous=read_frozen(CORPUS/'manifest.json')
    assert len(prior['data'])==200
    assert sha256((SAMPLES/'labels.json').read_bytes()).hexdigest()==previous['data']['source_label_sha256']
    assert sha256((SAMPLES/'make_samples.py').read_bytes()).hexdigest()==previous['data']['generator_sha256']
    for d in prior['data']:
        if sha256((SAMPLES/'inbox'/d['file']).read_bytes()).hexdigest()!=d['sha256']:
            raise ValueError('Original workbook no longer matches fixed gold')
    columns=Counter(c['state'] for d in prior['data'] for t in d['tables'] for c in t['columns'])
    assert columns=={DIRECT:283,NON:3040,TRANSFORM:239,UNKNOWN:43}
    assert len({v['template'] for v in prior['data']})==len(ROLES)==41
    assert sum(len(v['tables']) for v in prior['data'])==422
    manifests.update(original_catalog=prior['sha256'],scored_sha256=hash_file(CORPUS/'scored.joblib'))
    return manifests


def prep_independent(cohort='independent', *, panel=None, output=OUT, earlier=()):
    if panel is None:
        panel=make_panel(cohort)
    (output/'vectors').mkdir(exist_ok=True,parents=True)
    engine=SemanticTransfer()
    engine.cache=output/'vectors'
    # Copy cached vectors into the isolated study. Cache misses never mutate
    # archives or invoke a network model.
    for path in (CORPUS/'vectors').glob('*.npz'):
        dst=engine.cache/path.name
        if not dst.exists():
            shutil.copyfile(path,dst)
    memory,training=training_corpora(engine,GENERAL)
    engine.fit(memory,training)
    models,winner=baseline_paths()
    identity,_=joblib.load(PAST/'identity/expert.joblib')
    ranking=joblib.load(BOM/'list-curated.joblib')
    trained=joblib.load(CORPUS/'bom-lambda.joblib'),joblib.load(CORPUS/'inventory-lambda.joblib')
    other={
        scope:{kind:joblib.load(CORPUS/f'{scope}-{kind}.joblib') for kind in ('catboost','pairwise')}
        for scope in ('bom','inventory')
    }
    docs=[observed_doc(d['view'],sha(d['view']),d['scope']) for d in panel]
    archives=read_json(CORPUS/'original-catalog.json')['data']+read_json(CORPUS/'new-seed-catalog.json')['data']
    known_views=[t['observed']['reference'] for d in archives for t in d['tables'] if t['observed']['reference']]
    if cohort=='validation':
        known_views.extend(d['view'] for d in make_panel())
    known_views.extend(d['view'] for d in earlier)
    def signature(view):
        return sha([[c['header'].casefold(),'\0'.join(' '.join(str(v or '').casefold().split()) for v in c['values'])]
                    for c in view['columns']])
    def heads(view):
        return sha([' '.join(str(c['header']).casefold().split()) for c in view['columns']])
    known={signature(v) for v in known_views}
    layouts={heads(v) for v in known_views}
    if any(signature(d['view']) in known or heads(d['view']) in layouts for d in panel):
        raise ValueError('Independent form overlaps known corpus')
    known_sources={d['sha256'] for d in archives}|{d['source_sha256'] for d in earlier}
    if {d['source_sha256'] for d in panel}&known_sources:
        raise ValueError('Independent workbook duplicates existing bytes')
    blocks=engine.material(docs)
    engine.add_features(blocks)
    scenes={}
    for d,doc,bundle in zip(panel,docs,blocks,strict=True):
        scope=d['scope']
        view=d['view']
        rows,xx=assemble(doc,bundle)
        for r,c in zip(rows,view['columns'],strict=True):
            r.update(physical=c['col'],aligned=['' if v is None else str(v) for v in c['values']])
        matrix=contexts(rows,xx)
        orders,mats,_=engine.weigh(bundle)
        aux=[]
        for r,order,source in zip(rows,orders['staged_recovery'],mats['staged_recovery'],strict=True):
            aux.append(np.asarray([(1.18 if not order else .12) if f==NONE
                    else 1.-.145*order.index(f) if f in order else .17*source[r['fields'].index(f)] for f in r['fields']]))
        latest=apply_identity(rows,[.74*normalized(a)+.26*normalized(as_scores(models[winner],'sgd',x))
                                    for a,x in zip(aux,xx,strict=True)],identity)
        ranked=predictor(trained[scope=='inventory'],matrix)
        rf,strong=exact(view,scope)
        histories=[as_scores(models['HistGradientBoosting'],'point',x) for x in xx]
        previous=predictor(ranking,matrix) if scope=='bom' else latest
        metrics={'hold-recovery':aux,'latest-model':latest,'learned-lambda':ranked,
                 'hist-gradient':histories,'lightgbm':[as_scores(models['LightGBM'],'point',x) for x in xx],
                 'embedding':[np.append(.50*(h+c),0.) for h,c in zip(bundle.header,bundle.context,strict=True)],
                 'prior-ranking':previous,'prior-combination':[.55*normalized(a)+.45*normalized(p)
                                                              for a,p in zip(latest,previous,strict=True)],
                 BASE:[.60*normalized(a)+.40*normalized(p) for a,p in zip(ranked,latest,strict=True)]}
        if scope=='bom':
            from evaluate_mapping_classifier_corpus import archived_bom
            metrics['bom-specialist']=archived_bom(rows,aux)
        else:
            metrics['bom-specialist']=latest
        for k,v in other[scope].items():
            metrics['learned-'+k]=predictor(v,matrix)
        scenes[d['family']]={'rows':rows,'matrix':matrix,'scores':metrics,'exact':rf,'strong':strong}
    joblib.dump(scenes,output/(cohort+'-features.joblib'),compress=3)
    print('Independent inputs frozen and featurized',len(scenes),flush=True)


def make_columns(identifier,file,partition,scope,gold,view,scene):
    if not scope:
        return [Column(identifier+':'+str(c['col']),file,partition,None,c['state'],None,c['col'],None,None,{}, {},{})
                for c in gold]
    by_col={r['physical']:(i,r) for i,r in enumerate(scene['rows'])}
    observed=table_evidence(view)
    result=[]
    for c in gold:
        col=c['col']
        i,r=by_col.get(col,(None,None))
        target=c['target'].partition('.')[2] if c['state']==DIRECT and c['target'].startswith(scope+'.') else None
        if c['state']==DIRECT and not target:
            raise ValueError(f'Scoped schema does not cover direct target {identifier}')
        scores={k:a[i] for k,a in scene['scores'].items()} if r is not None else {}
        typed={'exact':scene['strong'].get(col,[]),'rapidfuzz':scene['exact'].get(col,[])}
        result.append(Column(identifier+':'+str(col),file,partition,scope,c['state'],target,col,r,
                             scene['matrix'][i] if r is not None else None,scores,typed,observed))
    return result


def original_columns():
    views,refs,blocks=joblib.load(CORPUS/'scored.joblib')
    original=[]
    seed=[]
    for case in refs:
        scope=SCOPE_ROUTES.get(case['route'])
        variant=case['seed']==SEED
        # Previous feature extraction reserved non-train extra-seed files.
        if variant and case['partition']!='train':
            continue
        key=case['view_keys'].get('reference')
        cooked=make_columns(case['case'],case['file'],case['partition'],scope,case['columns'],
                            views.get(key),blocks[scope].get(key,{'rows':[],'matrix':[],'scores':{},'exact':{},'strong':{}})
                            if scope else None)
        (seed if variant else original).extend(cooked)
    return original,seed


def independent_columns(cohort='independent'):
    cases=make_panel(cohort)
    scenes=joblib.load(OUT/(cohort+'-features.joblib'))
    return panel_columns(cases,scenes,cohort)


def panel_columns(cases,scenes,cohort):
    rows=[]
    for d in cases:
        rows+=make_columns(d['family'],d['file'],cohort,d['scope'],d['gold'],d['view'],scenes[d['family']])
    return rows


UNIT_FORMS=('kg','g','ea','mm','cm','m','m2','m3','l','ml','ton','set','box','roll','pc','pcs','개','롤','매')
CODE=re.compile(r'^(?=.*\d)[0-9A-Za-z][0-9A-Za-z._/ -]{1,35}$')
DATE=re.compile(r'^\d{4}[-./]\d{1,2}[-./]\d{1,2}')
DIMENSION=re.compile(r'개수|재고.*수량|on.?hand|physic|counted|棚卸|手元|実在|compt|quantit.{0,9}magasin|실사|현품|출고 지정|가용|引当|unreserved|unrestricted',re.I)
NON_STOCK=re.compile(r'forecast|project|projected|booked|receiv|purchase|order|future|account|price|value|cost|납품|예정|발주|장부|회계|단가|금액|予測|発注|future|prévision',re.I)
PARENT_UNIT=re.compile(r'finished|output|parent|assembly|완성|완제품|출하|仕上|sortie|fertig',re.I)
COMPONENT_UNIT=re.compile(r'component|input|withdraw|issu|debit|draw|material|구성|지급|소모|자재|投入|材料|引落|matière|prélev',re.I)


def table_evidence(view):
    elements={}
    if not view:
        return {'cols':elements,'ids':[],'number':[],'units':[],'depth':False}
    for c in view['columns']:
        vals=[str(x).strip() for x in c['values'] if x not in (None,'')]
        n=max(len(vals),1)
        digits=sum(bool(CODE.fullmatch(v)) and not DATE.match(v) and not v.replace('.','',1).isdigit()
                   for v in vals)/n
        unit=sum(v.casefold() in UNIT_FORMS or normalize_unit(v) is not None for v in vals)/n
        num_count=sum(bool(re.fullmatch(r'[+-]?\d+(?:\.\d+)?',v)) for v in vals)
        repeat=sum(a==b for a,b in zip(vals,vals[1:]))/max(len(vals)-1,1)
        depth=sum(bool(re.fullmatch(r'\.+\d+',v)) for v in vals)/n
        elements[c['col']]={'header':c['header'],'count':len(vals),'code':digits,'unit':unit,'number':num_count/n,
                             'repeat':repeat,'depth':depth}
    return {'cols':elements,'ids':[j for j,e in elements.items() if e['code']>=.80],
            'number':[j for j,e in elements.items() if e['number']>=.95],
            'units':[j for j,e in elements.items() if e['unit']>=.95 and e['count']>=4],
            'depth':any(e['depth']>=.85 and e['count']>=4 for e in elements.values())}


def order(column,scores):
    if column.record is None:
        return Decision()
    shown,review,raw=predict_ranks(column.record,scores)
    return Decision(shown[0] if shown else None,tuple(review),tuple(raw),'model')


def baseline(column,method):
    if method in column.rules:
        a=tuple(column.rules[method])
        return Decision(a[0] if a else None,a,a,method)
    if method not in column.scores:
        return Decision()
    return order(column,column.scores[method])


def preferred_role(column):
    """Contextual typed evidence. It never raises an ineligible native field."""
    structure=column.structure
    k=column.physical
    if column.record is None:
        return None
    cols=structure['cols']
    here=cols[k]
    ids=structure['ids']
    header=here['header']
    role=None
    if column.scope=='bom':
        if k in structure['units'] and ids:
            # A finished product UoM is not the component's stock unit.
            if (len(structure['units'])==1 and not PARENT_UNIT.search(header)) or (
                COMPONENT_UNIT.search(header) and not PARENT_UNIT.search(header)
            ):
                role='unit'
        if not role and len(cols)==3 and len(ids)==2 and len(structure['number'])==1:
            parent,child=sorted(ids,key=lambda j:-cols[j]['repeat'])
            if cols[parent]['repeat']-cols[child]['repeat']>=.27 and cols[parent]['repeat']>=.48:
                role=({parent:'product_id',child:'component_id'}).get(k,'qty_per')
    if column.scope=='inventory':
        if len(ids)==1 and k==ids[0] and structure['number']:
            role='item_id' if 'item_id' in baseline(column,'latest-model').review[:2] else None
        if k in structure['number'] and ids and DIMENSION.search(header) and not NON_STOCK.search(header):
            candidate=baseline(column,'rapidfuzz').primary
            if candidate in ('on_hand_qty','allocated_qty','available_qty'):
                role=candidate
    if role and role in column.record['fields'] and column.record['allowed'][column.record['fields'].index(role)]:
        return role
    return None


def promoted(d,field,source):
    if not field or field not in d.review:
        return d
    return Decision(field,d.review,d.raw,source)


def aggregate(columns,decisions):
    m=Counter()
    for c,d in zip(columns,decisions,strict=True):
        primary=d.primary
        m['columns']+=1
        m['recommendations']+=bool(primary)
        m['manual_primary']+=bool(primary)
        m['review_only']+=not primary and bool(d.review)
        m['needs_confirmation']+=bool(primary or d.review)
        if c.state==DIRECT:
            m['direct']+=1
            m['correct']+=primary==c.field
            m['wrong_direct']+=bool(primary) and primary!=c.field
            m['excess_hold']+=not primary
            m['excess_hold_with_gold_review']+=not primary and c.field in d.review
            for i in (1,3,5):
                m[f'raw_top{i}']+=c.field in d.raw[:i]
                m[f'review_top{i}']+=c.field in d.review[:i]
        elif c.state==NON:
            m['non_match']+=1
            m['normal_hold']+=not primary
            m['wrong_non_match']+=bool(primary)
        elif c.state==TRANSFORM:
            m['transform']+=1
            m['wrong_transform']+=bool(primary)
        elif c.state==UNKNOWN:
            m['unadjudicated']+=1
            m['unverified_recommendation']+=bool(primary)
    fields=('columns','direct','correct','wrong_direct','wrong_non_match','wrong_transform',
            'unverified_recommendation','excess_hold','normal_hold','non_match','transform','unadjudicated',
            'recommendations','needs_confirmation','manual_primary','review_only','excess_hold_with_gold_review',
            'raw_top1','raw_top3','raw_top5','review_top1','review_top3','review_top5')
    model={k:int(m[k]) for k in fields}
    model['wrong_total']=model['wrong_direct']+model['wrong_non_match']+model['wrong_transform']
    model['default_selected']=0
    model['confirmed']=0
    model['excess_hold_rate']=m['excess_hold']/m['direct'] if m['direct'] else None
    model['precision']=m['correct']/m['recommendations'] if m['recommendations'] else None
    model['recall']=m['correct']/m['direct'] if m['direct'] else None
    return model


def gate_variant(column,cost,margin,*,by_role=False):
    anchor=baseline(column,BASE)
    if anchor.primary or not anchor.review or column.record is None:
        return anchor
    fields=column.record['fields']
    scores=column.scores[BASE]
    lead=anchor.review[0]
    p=scores[fields.index(lead)]
    q=scores[fields.index(anchor.review[1])] if len(anchor.review)>1 else 0.
    setback=cost if not by_role else cost*(1.4 if lead in ('unit','item_id','component_id') else .75)
    if scores[fields.index(NONE)]-p<=setback and p-q>=margin:
        return promoted(anchor,lead,'score-margin')
    return anchor


def option_features(c,field):
    x=c.matrix[c.record['fields'].index(field)]
    local=c.structure['cols'][c.physical]
    base=baseline(c,BASE)
    features=list(x)
    for key in (BASE,'latest-model','hist-gradient','lightgbm','learned-lambda'):
        scores=c.scores[key]
        idx=c.record['fields'].index(field)
        features.extend((scores[idx],scores[idx]-scores[-1]))
    features.extend([float(field==preferred_role(c)),float(field in c.rules['rapidfuzz']),
                     float(field in c.rules['exact']),float(field in base.review[:1]),
                     local['code'],local['unit'],local['number'],local['repeat'],
                     len(c.structure['ids'])/8, len(c.structure['units'])/6,
                     float(c.structure['depth']),float(c.scope=='inventory')])
    return features


def fit_recovery(original,extra):
    training=[]
    for c in [*original,*extra]:
        if c.record is None or c.state==UNKNOWN:
            continue
        d=baseline(c,BASE)
        for candidate in d.review[:4]:
            training.append((option_features(c,candidate),candidate==c.field))
    x,y=zip(*training,strict=True)
    models={}
    telemetry={}
    for name,estimator in (
        ('logistic-balanced',make_pipeline(StandardScaler(),LogisticRegression(C=.55,class_weight='balanced',max_iter=350))),
        ('hgb-compact',HistGradientBoostingClassifier(max_iter=100,max_leaf_nodes=9,min_samples_leaf=18,
                                                     l2_regularization=2.5,class_weight='balanced',random_state=61125)),
        ('hgb-shallow',HistGradientBoostingClassifier(max_iter=65,max_leaf_nodes=5,min_samples_leaf=22,
                                                     l2_regularization=4.,class_weight='balanced',random_state=61125)),
    ):
        time=RunClock()
        estimator.fit(x,y)
        path=OUT/(name+'.joblib')
        joblib.dump(estimator,path,compress=3)
        telemetry[name]={'pairs':len(y),'correct_pairs':sum(y),'sha256':hash_file(path),**time.finish()}
        models[name]=estimator
    return models,telemetry


def learned_options(columns,models):
    choices=[]
    matrix=[]
    for c in columns:
        a=baseline(c,BASE)
        candidates=a.review[:4] if c.record is not None else ()
        choices.append(candidates)
        matrix.extend(option_features(c,f) for f in candidates)
    groups=np.cumsum([len(z) for z in choices])
    return {name:[tuple(zip(c,r,strict=True)) for c,r in zip(choices,np.split(model.predict_proba(matrix)[:,1],groups[:-1]),strict=True)]
            for name,model in models.items()}


def analyze_holds(columns):
    details=[]
    bins=Counter()
    for c in columns:
        if c.state!=DIRECT:
            continue
        d=baseline(c,BASE)
        if d.primary:
            continue
        if c.record is None:
            reason='NO_SCORE'
            scores={}
        else:
            fields=c.record['fields']
            scores=dict(zip(fields,map(float,c.scores[BASE]),strict=True))
            if c.field not in d.raw[:5]:
                reason='OUTSIDE_RETRIEVAL_TOP5'
            elif not c.record['allowed'][fields.index(c.field)]:
                reason='NATIVE_ELIGIBILITY'
            elif scores[NONE]>=max(scores[f] for f in d.review):
                reason='NO_DIRECT_WON'
            else:
                reason='OTHER_GATE'
        bins[reason]+=1
        details.append({'id':c.identifier,'file':c.file,'schema':c.scope,'col':c.physical,
                        'header':c.record['header'] if c.record else None,'gold':c.field,'reason':reason,
                        'review':d.review,'raw':d.raw,'scores':scores,
                        'candidate_margin':scores[d.review[0]]-scores[d.review[1]] if len(d.review)>1 else None,
                        'no_direct_advantage':scores[NONE]-scores[d.review[0]] if scores and d.review else None,
                        'prior_no_direct_advantage':float(c.scores['latest-model'][-1]-max(c.scores['latest-model'][:-1]))
                            if 'latest-model' in c.scores else None,
                        'ranker_no_direct_advantage':float(c.scores['learned-lambda'][-1]-max(c.scores['learned-lambda'][:-1]))
                            if 'learned-lambda' in c.scores else None,
                        'observed_match':bool(d.review and d.review[0]==c.field),
                        'contains_gold':c.field in d.review[:3]})
    return {'counts':bins,'steps':details}


def experiment(columns,models,neural=None):
    index=range(len(columns))
    anchors=[baseline(c,BASE) for c in columns]
    labels={x:[baseline(c,x) for c in columns] for x in METHODS}
    field=[preferred_role(c) for c in columns]
    labels['field-context']=[a if a.primary else promoted(a,f,'typed-context') for a,f in zip(anchors,field,strict=True)]
    labels['review-only-policy']=[Decision(None,a.review,a.raw,'review-only') for a in anchors]
    for penalty in (.10,.20,.35,.50,.75):
        for gap in (.0,.08):
            labels[f'global-{penalty}-{gap}']=[gate_variant(c,penalty,gap) for c in columns]
    for penalty in (.23,.45):
        labels[f'role-threshold-{penalty}']=[gate_variant(c,penalty,.04,by_role=True) for c in columns]
    for name,choices in learned_options(columns,models).items():
        for cut in (.66,.82,.92,.97):
            patched=[]
            for a,candidates in zip(anchors,choices,strict=True):
                best=max(candidates,key=lambda x:x[1],default=(None,0.))
                patched.append(promoted(a,best[0],'learned-recovery') if not a.primary and best[1]>=cut else a)
            labels[f'{name}-{cut}']=patched
    for penalty in (.15,.30):
        labels[f'context-plus-score-{penalty}']=[
            labels['field-context'][i] if labels['field-context'][i].primary else gate_variant(columns[i],penalty,.06,by_role=True)
            for i in index
        ]
    if neural:
        for name,table in neural.items():
            mixed=[]
            standalone=[]
            for c,a in zip(columns,anchors,strict=True):
                ranking=table.get(c.identifier,[])
                if ranking:
                    first,confidence=ranking[0]
                    suggested=promoted(a,first,'cross-encoder') if confidence>=.80 and not a.primary else a
                    mixed.append(suggested)
                    standalone.append(Decision(first if confidence>=.50 else None,
                                               tuple(f for f,_ in ranking),a.raw,'cross-encoder'))
                else:
                    mixed.append(a)
                    standalone.append(Decision())
            labels[name]=mixed
            if name.startswith('cross-archived'):
                labels[name+'-standalone']=standalone
    return labels


def deltas(columns,old,new):
    n=Counter()
    changed=[]
    for c,a,b in zip(columns,old,new,strict=True):
        if c.state==DIRECT:
            n['prior_correct_retained']+=a.primary==c.field and b.primary==c.field
            n['prior_correct_lost']+=a.primary==c.field and b.primary!=c.field
            n['hold_recovered_correct']+=a.primary is None and b.primary==c.field
            n['hold_recovered_wrong']+=a.primary is None and b.primary is not None and b.primary!=c.field
        elif not a.primary and b.primary:
            n['new_'+c.state.lower()+'_recommendations']+=1
        if a.primary!=b.primary:
            changed.append({'id':c.identifier,'file':c.file,'header':c.record['header'] if c.record else None,
                            'scope':c.scope,'state':c.state,'target':c.field,'prior':a.primary,'new':b.primary,
                            'candidate_review':b.review,'reason':b.source})
    return {'counts':n,'changed':changed}


def choose(metrics):
    base=metrics[BASE]
    chosen=[name for name,x in metrics.items() if name not in METHODS and x['precision'] is not None
            and x['precision']>=base['precision'] and x['correct']>=base['correct']
            and x['excess_hold']<=base['excess_hold'] and x.get('prior_correct_lost',0)==0]
    return max([BASE,*chosen],key=lambda name:(-metrics[name]['excess_hold'],metrics[name]['correct'],
                                               -metrics[name]['review_only']))


def search():
    integrity=verify_inputs()
    original,seed=original_columns()
    models,telemetry=fit_recovery(original,seed)
    art=OUT/'neural-original.json'
    neural=read_json(art)['scores'] if art.exists() else None
    outcomes=experiment(original,models,neural)
    old=outcomes[BASE]
    start=analyze_holds(original)
    assert start['counts']=={'NO_DIRECT_WON':78}
    write(OUT/'holds-audit.json',start)
    metrics={m:aggregate(original,o) for m,o in outcomes.items()}
    assert metrics[BASE]['correct']==205 and metrics[BASE]['excess_hold']==78
    assert metrics['latest-model']['correct']==241 and metrics['latest-model']['wrong_direct']==42
    for k,metric in metrics.items():
        metric['hold_delta']=metric['excess_hold']-metrics[BASE]['excess_hold']
        metric['correct_delta']=metric['correct']-metrics[BASE]['correct']
        metric['wrong_delta']=metric['wrong_total']-metrics[BASE]['wrong_total']
        metric['prior_correct_lost']=sum(c.state==DIRECT and a.primary==c.field and b.primary!=c.field
                                         for c,a,b in zip(original,old,outcomes[k],strict=True))
    selected=choose(metrics)
    policy={'selected':selected,'precision_floor':metrics[BASE]['precision'],'integrity':integrity,
            'models':{k:v['sha256'] for k,v in telemetry.items()},
            'scope':'user-supplied schema and gold table; neutral default on out-of-scope tables',
            'independent_input_sha256':read_json(OUT/'independent-panel.json')['sha256']}
    policy_sha=freeze(policy,OUT/'fixed-policy.json')
    by_scope={}
    for scope in ('bom','inventory'):
        ids=[i for i,c in enumerate(original) if c.scope==scope]
        by_scope[scope]={k:aggregate([original[i] for i in ids],[values[i] for i in ids])
                         for k,values in outcomes.items()}
    write(OUT/'development-results.json',{'policy_sha256':policy_sha,'policy':policy,'metrics':metrics,
          'by_scope':by_scope,'training':telemetry,'changes':deltas(original,old,outcomes[selected])})
    print('selected',selected,metrics[selected],flush=True)


def verification():
    policy=read_frozen(OUT/'fixed-policy.json')
    if read_frozen(OUT/'independent-panel.json')['sha256']!=policy['data']['independent_input_sha256']:
        raise ValueError('Independent panel changed after policy selection')
    models={k:load_frozen_model(k,digest) for k,digest in policy['data']['models'].items()}
    independent=independent_columns()
    art=OUT/'neural-independent.json'
    neural=read_json(art)['scores'] if art.exists() else None
    outcomes=experiment(independent,models,neural)
    metrics={m:aggregate(independent,o) for m,o in outcomes.items()}
    selected=policy['data']['selected']
    base=metrics[BASE]
    new=metrics[selected]
    for metric in metrics.values():
        metric['hold_delta']=metric['excess_hold']-base['excess_hold']
        metric['correct_delta']=metric['correct']-base['correct']
        metric['wrong_delta']=metric['wrong_total']-base['wrong_total']
    passed=(new['precision'] is not None and (base['precision'] is None or new['precision']>=base['precision'])
            and new['excess_hold']<base['excess_hold'] and new['correct']>=base['correct'])
    write(OUT/'independent-results.json',{'policy_sha256':policy['sha256'],'selected':selected,
          'metrics':metrics,'precision_maintained_and_hold_reduced':passed,
          'changes':deltas(independent,outcomes[BASE],outcomes[selected])})
    print('independent',selected,'pass',passed,base,new,flush=True)


def solar():
    views,refs,_=joblib.load(CORPUS/'scored.joblib')
    from mapping_research_phase3 import build_request, RECIPES, request_key
    from mapping_transfer_llm import cache_read
    rows=[]
    for c in refs:
        scope=SCOPE_ROUTES.get(c['route'])
        if c['seed']==SEED or not scope:
            continue
        v=views[c['view_keys']['reference']]
        doc=observed_doc(v,sha(v),scope)
        safe={k:doc[k] for k in ('entity','title')}
        safe['columns']=[{k:f[k] for k in ('header','values')} for f in doc['columns']]
        for recipe in ('concept','pro-business'):
            endpoint,req,*_=build_request(safe,list(range(len(safe['columns']))),RECIPES[recipe])
            digest=request_key(endpoint,req)
            rows.append({'case':c['case'],'format':recipe,'request_sha256':digest,'hit':cache_read(digest) is not None})
    write(OUT/'solar-audit.json',{'attempts':len(rows),'verified_hits':sum(x['hit'] for x in rows),'requests':rows})
    print('Solar cached replay',len(rows),sum(x['hit'] for x in rows),flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage',choices=('prepare','search','verify','solar'))
    cli.add_argument('--panel',choices=('independent','validation'),default='independent')
    arguments=cli.parse_args()
    with threadpool_limits(limits=2):
        {'prepare':lambda:prep_independent(arguments.panel),
         'search':search,'verify':verification,'solar':solar}[arguments.stage]()


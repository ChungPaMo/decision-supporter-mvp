"""Local, schema-aware candidate learning and document assignment for frozen H."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import groupby
import math
import re

import numpy as np
from catboost import CatBoostClassifier
from lightgbm import LGBMRanker
from rapidfuzz.fuzz import ratio
from scipy.optimize import linear_sum_assignment
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.ingest.mapping import norm_header
from mapping_classifier_corpus import DIRECT
from mapping_hybrid_local import allowed
from mapping_research_features import CATALOG, Lexicon


NONE = '__NO_DIRECT__'
FIELDS = (NONE,*sorted(set().union(*(set(CATALOG[scope]) for scope in ('bom','inventory')))))
FIELD_CODE = {name:np.eye(len(FIELDS),dtype=float)[i] for i,name in enumerate(FIELDS)}
NUMBER = re.compile(r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)')
ISO = re.compile(r'\d{4}[-./]\d{1,2}[-./]\d{1,2}')
ROLE_WORDS = {
    'bom_id': (' bill ', ' docket ', 'bill of material', 'composition document','문서','작업표','명세서'),
    'bom_version': ('rev', 'edition','issue suffix','개정','판본','리비전'),
    'product_id': ('parent','output','finished','result','assembly','완제품','생산품','상위'),
    'component_id': ('child','component','ingredient','consum','constituent','구성','하위','투입 자재'),
    'qty_per': ('per ','per-', 'each','per unit','당','단위 소요','개당','투입량'),
    'base_qty': ('base','lot','rated','run size','기준','묶음','배치'),
    'line_no': ('line ','entry','sequence','ordinal','순번','항목','순서'),
    'scrap_rate': ('scrap','loss','waste','discard','손실','로스','폐기'),
    'unit': ('unit','measure','denomination','uom','단위','호칭','계량'),
    'on_hand_qty': ('physical','counted','on hand','실보유','현재고','물리','실사 수량'),
    'available_qty': ('available','free','eligible','usable','가능','가용','잔여'),
    'allocated_qty': ('allocated','committed','reserved','confirmed','할당','확약','예약','배당'),
    'item_id': ('item ','counted material','stock entity','품목','자재 번호','자재코드'),
}
NON_ROLE = ('approver','reviewer','clerk','operator','badge','location','carrier','forecast','vendor',
            '담당자','배정자','작업자','위치','업체','비용','예상')


def doc_groups(rows):
    groups = defaultdict(list)
    for index,row in enumerate(rows):
        groups[row['id'].rsplit(':',1)[0]].append(index)
    return dict(groups)


def numeric(value):
    if NUMBER.fullmatch(value):
        return float(value)
    return None


def profile(row):
    cells = [str(v).strip().casefold() for v in row['sample']]
    present = [v for v in cells if v]
    n = max(1,len(present))
    numbers = [v for c in present if (v:=numeric(c)) is not None]
    code = sum(any(c.isdigit() for c in v) and any(c.isalpha() for c in v) and not ISO.fullmatch(v)
               for v in present)/n
    return cells, np.array([len(present)/max(1,len(cells)),len(set(present))/n,len(numbers)/n,
                            sum(v.is_integer() for v in numbers)/n,sum(0<=v<=1 for v in numbers)/n,
                            code,sum(bool(ISO.fullmatch(v)) for v in present)/n,
                            max((len(list(run)) for _,run in groupby(present)),default=0)/n,
                            math.log1p(max(map(abs,numbers),default=0))/15,
                            sum(len(x) for x in present)/(30*n)],dtype=float)


def relationships(cells, profiles):
    related=[]
    for peer in profiles:
        if peer is cells:
            continue
        pair=[(a,b) for a,b in zip(cells,peer) if a and b]
        if len(pair)<3:
            continue
        left,right=zip(*pair)
        pivot=defaultdict(set)
        reverse=defaultdict(set)
        for a,b in pair:
            pivot[a].add(b)
            reverse[b].add(a)
        left_var=sum(len(v)>1 for v in pivot.values())/len(pivot)
        right_var=sum(len(v)>1 for v in reverse.values())/len(reverse)
        align=sum(a==b for a,b in pair)/len(pair)
        shared=len(set(left)&set(right))/len(set(left)|set(right))
        related.append((left_var,right_var,align,shared))
    return np.max(related,axis=0) if related else np.zeros(4)


def inventory_relations(cells, peer_cells):
    matches = [0.,0.]
    own = list(map(numeric,cells))
    for i,a in enumerate(peer_cells):
        for b in peer_cells[i+1:]:
            triple=[(x,y,z) for x,y,z in zip(own,map(numeric,a),map(numeric,b))
                    if x is not None and y is not None and z is not None and max(x,y,z)>0]
            if len(triple)>=4:
                matches[0]=max(matches[0],sum(abs(x-y-z)<1e-6 for x,y,z in triple)/len(triple))
                matches[1]=max(matches[1],sum(abs(y-x-z)<1e-6 or abs(z-x-y)<1e-6
                                              for x,y,z in triple)/len(triple))
    return matches


@dataclass
class Candidates:
    indexes: list
    fields: list
    features: np.ndarray
    groups: list


def make_candidates(rows, context):
    document = doc_groups(rows)
    lexical = Lexicon(CATALOG)
    vectors = {}
    all_stats = [profile(r) for r in rows]
    for indexes in document.values():
        entries = [all_stats[i][0] for i in indexes]
        for pos,i in enumerate(indexes):
            cells, stat = all_stats[i]
            others = [v for v in entries if v is not cells]
            table = [*relationships(cells,entries),*inventory_relations(cells,others),
                     pos/max(1,len(indexes)-1),len(indexes)/15,
                     max((all_stats[j][1][5] for j in indexes if j!=i),default=0.)]
            vectors[i]=(stat,table)
    feats, size, index, fields = [],[],[],[]
    for i,row in enumerate(rows):
        scope = row['scope']
        names = [f for f in CATALOG[scope] if allowed(row,f)]+[NONE]
        header = ' '+row['header'].casefold()+' '
        cues = {f:float(any(s in header for s in terms)) for f,terms in ROLE_WORDS.items()}
        stat,table=vectors[i]
        for f in names:
            match = lexical.score(row['header'],scope,f) if f!=NONE else (0.,0.,0.,0.)
            view = max((ratio(norm_header(row['header']),norm_header(v))/100 for v in
                        lexical.text.get((scope,f), ())),default=0.)
            feature = [*FIELD_CODE[f],float(scope=='bom'),*stat,*match,view,cues.get(f,0.),
                       float(any(s in header for s in NON_ROLE)),sum(cues.values())]
            if context:
                feature += table
            feats.append(feature)
            index.append(i)
            fields.append(f)
        size.append(len(names))
    return Candidates(index,fields,np.asarray(feats,dtype=float),size)


def truth(rows, candidates):
    picks = ['' if r['state']==DIRECT else NONE for r in rows]
    seen = defaultdict(set)
    for i,f in zip(candidates.indexes,candidates.fields,strict=True):
        seen[i].add(f)
    for i,r in enumerate(rows):
        if r['state']==DIRECT:
            picks[i]=r['gold'] if r['gold'] in seen[i] else NONE
    return np.array([int(picks[i]==f) for i,f in zip(candidates.indexes,candidates.fields,strict=True)])


def learn(rows, candidates, method):
    expected=truth(rows,candidates)
    if method=='rank':
        model=LGBMRanker(n_estimators=85,num_leaves=23,learning_rate=.075,min_child_samples=17,
                        random_state=261126,n_jobs=2,verbosity=-1)
        return model.fit(candidates.features,expected,group=candidates.groups)
    model=CatBoostClassifier(iterations=125,depth=5,learning_rate=.09,thread_count=2,
                             random_seed=261126,verbose=False,allow_writing_files=False)
    return model.fit(candidates.features,expected, sample_weight=np.where(expected,2.,1.))


def estimates(model, candidates):
    if hasattr(model,'predict_proba'):
        values=model.predict_proba(candidates.features)[:,1]
    else:
        values=model.predict(candidates.features)
    result=defaultdict(dict)
    for i,f,v in zip(candidates.indexes,candidates.fields,values,strict=True):
        result[i][f]=float(v)
    return dict(result)


def ranked_choice(values, threshold):
    choice, confidence = max(values.items(), key=lambda x:(x[1],x[0]))
    return choice if choice!=NONE and confidence-values[NONE]>=threshold else None


def joint_choice(rows, values, threshold):
    assigned=[None]*len(rows)
    for group in doc_groups(rows).values():
        targets=sorted(set().union(*(set(values[i])-{NONE} for i in group)))
        cost=np.full((len(group),len(group)+len(targets)),1000.)
        for k,i in enumerate(group):
            cost[k,len(targets)+k]=0.
            for j,f in enumerate(targets):
                if f in values[i] and values[i][f]-values[i][NONE]>threshold:
                    cost[k,j]=-(values[i][f]-values[i][NONE]-threshold)
        x,y=linear_sum_assignment(cost)
        for k,j in zip(x,y,strict=True):
            if j<len(targets):
                assigned[group[k]]=targets[j]
    return assigned


def decision_gate_features(rows,picks,trial):
    options = []
    for i,r in enumerate(rows):
        vote = [choices[i] for choices in picks.values()]
        fset = sorted({f for f in vote if f and allowed(r,f)})
        confidence = trial.get(i,{})
        for field in fset:
            flags=[float(v==field) for v in vote]
            rowfeat = [float(r['scope']=='bom'),sum(flags),len(fset),
                       confidence.get(field,0.),confidence.get(NONE,0.),*FIELD_CODE[field],*flags]
            options.append((i,field,rowfeat))
    return options


def train_decision_gate(rows,pairs):
    x = [v for _,_,v in pairs]
    y = [int(rows[i]['state']==DIRECT and rows[i]['gold']==field) for i,field,_ in pairs]
    return make_pipeline(StandardScaler(),LogisticRegression(C=.7,max_iter=300)).fit(x,y)


def gate_scores(n, model, pairs):
    output={i:{NONE:0.} for i in range(n)}
    if pairs:
        for (i,f,_),v in zip(pairs,model.predict_proba([p[2] for p in pairs])[:,1],strict=True):
            output[i][f]=float(v)
    return output

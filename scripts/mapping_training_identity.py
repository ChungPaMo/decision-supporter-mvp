"""Product identity specialist and column-level score attribution."""
import argparse
from collections import Counter
import json

import joblib
import numpy as np
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression

from evaluate_mapping_research import write
from mapping_generalization_data import NON, TRANSFORM, UNKNOWN
from mapping_training_common import NONE, RunClock, center_by_column, details, hash_file, input_text, load_groups
from mapping_training_data import OUT


def normalized_id(s):
    return ''.join(c for c in s.casefold() if c.isalnum())


class ProductIdentity:
    def __init__(self, rows):
        use=[r for r in rows if r['gold'] in ('product_id','product_name') and
             {'product_id','product_name'} <= set(r['fields'])]
        self.trained=len(use)
        self.master={normalized_id(v) for r in use if r['gold']=='product_id' for v in r['samples'] if v}
        # Compare the text/shape classifier across datasets even when its training
        # master has no codes in common with the unknown company's master.
        self.vectorizer=TfidfVectorizer(analyzer='char',ngram_range=(2,4),min_df=2,sublinear_tf=True,max_features=8000)
        text=self.vectorizer.fit_transform([self.clause(r) for r in use])
        # Leave lookup aside while learning the discriminative shape. In-sample exact
        # master membership would identify most positive training labels trivially.
        x=hstack([text,csr_matrix([self.value_shape(r) for r in use])]).tocsr()
        self.model=LogisticRegression(max_iter=350,C=1.15,class_weight='balanced').fit(
            x,[r['gold']=='product_id' for r in use])

    @staticmethod
    def clause(r):
        return ' | '.join([r['header'],r['header'],*r['neighbors'],*[v[:48] for v in r['samples'][:3]]])

    @staticmethod
    def value_shape(r):
        raw=[v for v in r['samples'] if v]
        n=max(len(raw),1)
        return [len(set(raw))/n, sum(' ' in s for s in raw)/n, sum(s.isdigit() for s in raw)/n,
                sum(any(c.isdigit() for c in s) and any(c.isalpha() for c in s) for s in raw)/n,
                sum(any(c in '/-_' for c in s) for s in raw)/n,
                sum(len(s) for s in raw)/n/30.,sum(len(s.split()) for s in raw)/n/5.,
                sum(bool(s and s[0]=='0') for s in raw)/n]

    def scores(self, rows):
        x=hstack([self.vectorizer.transform([self.clause(r) for r in rows]),
                  csr_matrix([self.value_shape(r) for r in rows])]).tocsr()
        return self.model.predict_proba(x)[:,1]

    def master_fraction(self,row):
        raw=[v for v in row['samples'] if v]
        return sum(normalized_id(v) in self.master for v in raw)/max(len(raw),1)


def apply_identity(rows, scores, expert):
    result=[]
    for row,source,prob in zip(rows,scores,expert.scores(rows),strict=True):
        data=source.copy()
        ids={name:i for i,name in enumerate(row['fields'])}
        if {'product_id','product_name'}<=ids.keys():
            c,n=ids['product_id'],ids['product_name']
            if row['allowed'][c] and row['allowed'][n]:
                # Conditional pair ordering only. Preserve the NO_DIRECT score and
                # the set of available roles.
                hi,lo=max(data[c],data[n]),min(data[c],data[n])
                if prob>=.5:
                    data[c],data[n]=hi,lo
                else:
                    data[c],data[n]=lo,hi
        result.append(data)
    return result


def applicability():
    from sklearn.ensemble import HistGradientBoostingClassifier
    rows,x,_,sizes=load_groups('train')
    more,matrix,_,ls=load_groups('errors')
    pairs=list(zip(rows,center_by_column(x,sizes),strict=True))+list(zip(more,center_by_column(matrix,ls),strict=True))
    eligible=[(block[-1],r['kind']) for r,block in pairs if r['kind']!=UNKNOWN]
    labels=[kind for _,kind in eligible]
    counts=Counter(labels)
    # Cap inverse prevalence weights for the rare transform class.
    weights=[min(8., (len(labels)/len(counts)/counts[y])**.5) for y in labels]
    return HistGradientBoostingClassifier(max_iter=75,max_leaf_nodes=21,learning_rate=.07,l2_regularization=2.).fit(
        [x for x,_ in eligible],labels,sample_weight=weights)


def state(row, record, applicability_scores):
    if record['predictions']:
        return 'REVIEW_REQUIRED'
    if applicability_scores.get(TRANSFORM,0.)>=.80:
        return 'TRANSFORM_REQUIRED'
    if applicability_scores.get(NON,0.)>=.80:
        return 'NO_MATCH'
    return 'UNRESOLVED'


def attribution():
    from mapping_training_classical import as_scores
    work=OUT/'classical'
    config=json.loads((work/'results.json').read_bytes())['family_winners'][0]
    model=joblib.load(work/config['file'])
    lookup={}
    for split in ('errors','development'):
        rows,x,_,lengths=load_groups(split)
        lookup.update({(r['id'],r['col']+1):(r,z) for r,z in zip(rows,center_by_column(x,lengths),strict=True)})
    prior=json.loads((OUT/'previous-failure-audit.json').read_bytes())
    output=[]
    sections={'semantic_and_examples':slice(0,4),'historical_local':slice(4,6),
              'relationships_and_native':slice(6,9),'lexical_and_profile':slice(9,26),
              'field_identity':slice(26,-17),'value_pattern_and_role':slice(-17,-1)}
    for error in prior:
        r,x=lookup[error['document'],error['col']]
        g=r['fields'].index(error['gold'])
        rival=r['fields'].index(error['candidates'][0] if error['candidates'] else NONE)
        p=as_scores(model,config['mode'],x)
        original=float(p[g]-p[rival])
        delta={}
        for name,indices in sections.items():
            changed=x.copy()
            changed[[g,rival],indices]=x[[g,rival],indices].mean(axis=0)
            a=as_scores(model,config['mode'],changed)
            delta[name]=original-float(a[g]-a[rival])
        output.append(error|{'diagnostic_gold_margin':original,'margin_decrease_after_equalizing':delta,
                             'source_value_shape':ProductIdentity.value_shape(r)})
    write(OUT/'previous-failure-attribution.json',output)


def prepare():
    clock=RunClock()
    train=load_groups('train')[0]+load_groups('errors')[0]
    expert=ProductIdentity(train)
    app=applicability()
    work=OUT/'identity'
    work.mkdir(exist_ok=True)
    model=work/'expert.joblib'
    joblib.dump((expert,app),model,compress=3)
    result={'training_identity_columns':expert.trained,'artifact_bytes':model.stat().st_size,
            'artifact_sha256':hash_file(model),**clock.finish(),'splits':{}}
    for split in ('development','calibration','independent','public_regression'):
        rows,x,_,sizes=load_groups(split)
        probability=expert.scores(rows)
        metrics=Counter()
        for r,p in zip(rows,probability,strict=True):
            if r['gold'] in ('product_id','product_name') and {'product_id','product_name'}<=set(r['fields']):
                metrics['eligible']+=1
                metrics['correct']+=int((p>=.5)==(r['gold']=='product_id'))
                metrics['training_master_any']+=expert.master_fraction(r)>0.
        result['splits'][split]=metrics
    write(work/'results.json',result)
    attribution()
    print(result)


def bom_diagnostic():
    """Quantify a learned BOM role intervention on development data only."""
    roles={'bom_id','product_id','component_id'}
    def target(row):
        return row['gold'] if row['gold'] in roles else 'OTHER'

    training=[r for split in ('train','errors') for r in load_groups(split)[0]
              if r['entity']=='bom' and r['kind']!=UNKNOWN]
    development=load_groups('development')[0]
    vectorizer=TfidfVectorizer(analyzer='char',ngram_range=(2,4),min_df=2,max_features=8000)
    vectorizer.fit(input_text(r) for r in training)

    def matrix(rows):
        return hstack([vectorizer.transform(input_text(r) for r in rows),
                       csr_matrix([ProductIdentity.value_shape(r) for r in rows])]).tocsr()

    timer=RunClock()
    model=LogisticRegression(C=1.2,class_weight='balanced',max_iter=400)
    model.fit(matrix(training),[target(r) for r in training])
    path=OUT/'identity'/'bom-role.joblib'
    joblib.dump((vectorizer,model),path,compress=3)
    with np.load(OUT/'development-prior-scores.npz',allow_pickle=False) as stored:
        priors=center_by_column(stored['scores'],stored['sizes'])
    bom=[(r,p) for r,p in zip(development,priors,strict=True) if r['entity']=='bom']
    rows,prior=zip(*bom,strict=True)
    probs=model.predict_proba(matrix(rows))
    other_idx=list(model.classes_).index('OTHER')
    outcomes={'prior':details(rows,prior)[0]}
    for weight in (.15,.30,.50):
        amended=[]
        for row,previous,probabilities in zip(rows,prior,probs,strict=True):
            scores=previous.copy()
            for role,probability in zip(model.classes_,probabilities,strict=True):
                if role not in roles or role not in row['fields']:
                    continue
                index=row['fields'].index(role)
                if row['allowed'][index]:
                    scores[index]+=weight*(probability-probabilities[other_idx])
            amended.append(scores)
        outcomes[str(weight)]=details(rows,amended)[0]
    result={'scope':'development diagnostic only; independent panel not rescored',
            'training_columns':len(training),'training_classes':Counter(map(target,training)),
            'evaluation_columns':len(rows),'evaluation_classes':Counter(map(target,rows)),
            'classified_roles':int(sum(target(r)==p for r,p in zip(
                rows,model.classes_[probs.argmax(axis=1)],strict=True) if target(r) in roles)),
            'sha256':hash_file(path),'size_bytes':path.stat().st_size,'variants':outcomes,**timer.finish()}
    write(OUT/'identity'/'bom-role-development.json',result)
    print(result,flush=True)


if __name__=='__main__':
    # Ensure the pickled specialist remains importable by the mixture runner.
    from mapping_training_identity import prepare as entrypoint
    from threadpoolctl import threadpool_limits
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--bom',action='store_true',help='run the development-only BOM role diagnostic')
    with threadpool_limits(limits=2):
        (bom_diagnostic if cli.parse_args().bom else entrypoint)()

"""Shared local baselines and a learned routing gate for column-mapping research."""
from collections import Counter, defaultdict
from time import perf_counter

import joblib
import numpy as np
from rapidfuzz.fuzz import ratio
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.ingest.mapping import ENTITY_FIELDS, norm_header
from evaluate_mapping_generalization_model import LOCK, WEIGHTS, read_frozen
from evaluate_mapping_solar_study import score_decisions
from mapping_classifier_corpus import DIRECT
from mapping_generalization_model_rank import best, fit_gates, gate_vector, make_predictions, score
from mapping_research_features import CATALOG, Lexicon


LOCAL_NAMES = ('exact','alias','rapid','bm25','lightgbm','catboost','hgb','lambdarank','ensemble','e5','bge','cross')
METHODS = {'A':'alias','B':'lightgbm','C':'catboost','D':'hgb','E':'lambdarank','F':'ensemble','G':'ensemble'}


def allowed(row, field):
    return field in row['guard'] and not row['guard'][field]


def rules(row, lexicon):
    name = norm_header(row['header'])
    fields = {k:v for k,v in ENTITY_FIELDS[row['scope']].items() if allowed(row,k)}
    exact = [field for field in fields if norm_header(field)==name]
    aliases = [field for field,v in fields.items() if name in {norm_header(x) for x in v['strong']}]
    ranking = []
    bm25 = []
    for field, spec in fields.items():
        terms = [field,*spec['strong'],*spec['weak']]
        ranking.append((max(ratio(name,norm_header(x))/100 for x in terms),field))
        if (row['scope'],field) in lexicon.text:
            bm25.append((lexicon.score(row['header'],row['scope'],field)[3],field))
    ranking.sort(reverse=True)
    bm25.sort(reverse=True)
    one = exact[0] if len(exact)==1 else None
    alias = one or (aliases[0] if len(aliases)==1 else None)
    def lead(ranks,cut,margin):
        return ranks[0][1] if ranks and ranks[0][0]>=cut and (len(ranks)==1 or ranks[0][0]-ranks[1][0]>=margin) else None
    return {'exact':one,'alias':alias,'rapid':alias or lead(ranking,.85,.13),
            'bm25':alias or lead(bm25,.6,.12)}


def decisions(rows, scored, rules_data, name, artifacts):
    if name in ('exact','alias','rapid','bm25'):
        return [r[name] for r in rules_data]
    cfg, weights = artifacts
    setup = cfg['options'][cfg['defaults'][name]] if name in cfg['defaults'] else {'cut':.76,'mode':'separate-gate'}
    selected = make_predictions(rows,scored,name,weights['gates'][name],setup['cut'],setup['mode'])
    return [r.primary for r in selected]


def model_inputs(rows, neural=None, calibration=None):
    cfg = read_frozen(LOCK)['data']
    weights = joblib.load(WEIGHTS)
    scored, elapsed = score(weights['rankers'],rows)
    if neural is not None:
        combined = {}
        for name, (observations,seconds,training_scores) in neural.items():
            elapsed[name] = seconds
            for key, values in observations.items():
                scored[key][name]=values
            for key, values in training_scores.items():
                combined.setdefault(key,{})[name]=values
        gates, _ = fit_gates(calibration,combined,neural.keys())
        weights['gates'].update(gates)
    lexicon = Lexicon(CATALOG)
    start = perf_counter()
    initial = [rules(r,lexicon) for r in rows]
    elapsed['regex_and_lexical_total']=perf_counter()-start
    picks = {name:decisions(rows,scored,initial,name,(cfg,weights)) for name in LOCAL_NAMES
             if name in weights['gates'] or name in initial[0]}
    return picks, scored, elapsed


def make_gate_features(rows, picks, ranked):
    results = []
    for i,row in enumerate(rows):
        name = row['id']
        cat, light, hgb, rank = (picks[m][i] for m in ('catboost','lightgbm','hgb','lambdarank'))
        candidates = ranked[name]
        cat_scores = candidates.get('catboost',[])
        lead, value, gap = best(row,cat_scores)
        top = lead['field'] if lead else None
        visible = [cat,light,hgb,rank,picks['ensemble'][i]]
        evidence = gate_vector(row,lead,value,gap)[3:9] if lead else [0]*6
        features = [float(row['scope']=='inventory'),float(cat is not None),float(top is not None),
                    float(picks['alias'][i] is not None),float(picks['rapid'][i] is not None),
                    float(picks['alias'][i]==cat and cat is not None),float(picks['rapid'][i]==cat and cat is not None),
                    sum(x==cat and x is not None for x in visible)/5, len(set(visible))/5,
                    value,gap,len(row['candidates'])/15,*evidence]
        results.append(features)
    return np.asarray(results,dtype=float)


def fit_router(rows, picks, ranks):
    features = make_gate_features(rows,picks,ranks)
    local = [alias or model for alias,model in zip(picks['alias'],picks['ensemble'],strict=True)]
    groups = [r['group'] for r in rows]
    labels = np.array([(r['state']==DIRECT,r['state']==DIRECT and before==r['gold'])
                       for r,before in zip(rows,local,strict=True)],dtype=int)
    folds = GroupKFold(n_splits=5)
    cv = {}
    router = []
    for column, key in enumerate(('direct','correct')):
        target = labels[:,column]
        model = make_pipeline(StandardScaler(),LogisticRegression(C=.5,max_iter=250))
        output = np.zeros(len(rows))
        for train,test in folds.split(features,target,groups):
            assert not ({groups[i] for i in train}&{groups[i] for i in test})
            model.fit(features[train],target[train])
            output[test]=model.predict_proba(features[test])[:,1]
        cv[key]={'rows':len(rows),'positive':int(target.sum()),'brier':float(np.mean((output-target)**2))}
        router.append(model.fit(features,target))
    return router,cv


def probabilities(router,rows,picks,ranks):
    features=make_gate_features(rows,picks,ranks)
    return [tuple(pair) for pair in zip(*(m.predict_proba(features)[:,1] for m in router),strict=True)]


def priority(rows, picks, raw, model):
    for index,(row,(direct,correct)) in enumerate(zip(rows,raw,strict=True)):
        base = picks['alias'][index] or picks[model][index]
        votes = [picks[m][index] for m in ('catboost','lightgbm','hgb','lambdarank','ensemble')]
        agree = sum(x == base and x is not None for x in votes)
        conflict = len({x for x in votes if x is not None}) > 1
        cols = row.get('guard',{})
        blocked = not any(x!='__NO_DIRECT__' and why is None for x,why in cols.items())
        protected = base is not None and ((picks['alias'][index]==base and agree>=2) or
                    (correct>=.82 and agree>=4 and not conflict))
        estimated = direct if base is None else direct*(1-correct)*(1 if conflict else .7)
        yield base, protected, blocked, float(estimated)


def route_docs(rows, info, cap):
    limit = int(len(rows)*cap+.5)
    eligible = [i for i,(base,protected,blocked,risk) in enumerate(info)
                if cap==1 or (not protected and not blocked and risk>.14)]
    chosen = sorted(eligible,key=lambda i:(-info[i][3],rows[i]['id']))[:limit]
    groups = defaultdict(list)
    for i in sorted(chosen):
        groups[rows[i]['id'].rsplit(':',1)[0]].append(i)
    return dict(groups)


def summary(rows, choices, baseline, direct_review=()):
    paired = [(r['gold'],r['state'],prior,field) for r,prior,field in zip(rows,baseline,choices,strict=True)]
    score = score_decisions(paired)
    by_scope = defaultdict(list)
    for r,result in zip(rows,paired,strict=True):
        by_scope[r['scope']].append(result)
    score['user_confirmation'] = sum(v is not None for v in choices)+len(direct_review)
    return score | {'by_scope':{k:score_decisions(v) for k,v in by_scope.items()}}

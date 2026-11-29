"""Fit the literature ablations on development examples, without opening H."""
from pathlib import Path
from time import perf_counter
import sys

import numpy as np
import torch
from sklearn.model_selection import GroupKFold

from evaluate_mapping_solar_study import sha_file
from mapping_fixed_h_oof import development_rows
from mapping_literature_model import FIELD_INDEX, MODES, fit, infer, table_data
from mapping_research_data import sha
from mapping_solar_study_budget import OUT, store_new


ART = OUT/'literature-implementation-20261127'
EXPERIMENTS = {**{mode:(mode,True) for mode in MODES},'joint-no-triplet':('joint',False)}


def observable(row):
    return sha([row['scope'],row['header'],row['sample'],[n['header'] for n in row['neighbors']]])


def train():
    ART.mkdir(exist_ok=False)
    torch.set_num_threads(3)
    rows = development_rows()
    data = table_data(rows,targets=True)
    families = np.asarray([r['oof_group'] for r in rows])
    recorded = {'rows':len(rows),'documents':len(data.groups),'families':len(set(families)),
                'dtype':'float32','torch':torch.__version__,'numpy':np.__version__,'python':sys.version,
                'threads':torch.get_num_threads(),'cuda':torch.cuda.is_available(),'epochs':22,
                'source':sha_file(Path(__file__).with_name('mapping_literature_model.py')),
                'features_sha256':sha([observable(r) for r in rows]),'models':{}}
    for name,(mode,contrastive) in EXPERIMENTS.items():
        start = perf_counter()
        model,losses = fit(data,mode,contrastive=contrastive)
        elapsed = perf_counter()-start
        path = ART/(name+'.pt')
        with path.open('xb') as stream:
            torch.save(model.state_dict(),stream)
        recorded['models'][name] = {
            'seconds':elapsed,'losses':losses,'parameters':sum(p.numel() for p in model.parameters()),
            'bytes':path.stat().st_size,'sha256':sha_file(path)}
        print(name,round(elapsed,2),round(losses[0],4),round(losses[-1],4),flush=True)
    validation = []
    for train_idx,test_idx in GroupKFold(n_splits=3).split(rows,groups=families):
        if set(families[train_idx]) & set(families[test_idx]):
            raise ValueError('Overlapping development template families')
        cases = [rows[i] for i in test_idx]
        model,_ = fit(table_data([rows[i] for i in train_idx],targets=True),'joint')
        probs,_ = infer(model,table_data(cases))
        expected = np.array([FIELD_INDEX[r['gold'] or r['state']] for r in cases])
        validation.append({'train':len(train_idx),'held':len(test_idx),
                           'held_families':sorted(set(families[test_idx])),
                           'top1_correct':int((expected==probs.argmax(axis=1)).sum())})
    recorded['group_cross_validation'] = validation
    store_new(ART/'training.json',recorded)


if __name__=='__main__':
    train()

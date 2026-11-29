"""Complete the remaining whole-family neural folds without replacing frozen weights."""
import torch

from evaluate_mapping_hold_reset import read_json
from evaluate_mapping_research import write
from mapping_generalization_model_data import training_rows
from mapping_generalization_model_neural import MODES, assess, fit, load
from mapping_generalization_model_panel import OUT


def run():
    torch.set_num_threads(2)
    data=training_rows()
    all_rows=data['F']
    names=sorted({r['group'] for r in all_rows})
    core=sum((data[k] for k in ('Lee-training','Lee-extra-seed','B','D','E')),[])
    cal=data['A']+data['C']
    first=read_json(OUT/'neural-comparison.json')
    if sorted(names[::3])!=first['held_families']:
        raise ValueError('First neural fold does not match the remaining rotations')
    report={'folds':[{'held_families':first['held_families'],'models':first['models']}]}
    for rotation in (1,2):
        test_groups=names[rotation::3]
        work=core+[r for r in all_rows if r['group'] not in test_groups]
        held=[r for r in all_rows if r['group'] in test_groups]
        results={}
        for key in MODES:
            initial,tok,_,flag=load(key)
            before=assess(key,initial,tok,flag,cal,held)
            del initial
            model,tok,flag,training=fit(key,work,f'fold-{rotation+1}')
            after=assess(key,model,tok,flag,cal,held)
            del model
            results[key]={'before':before,'after':after,'training':training}
        report['folds'].append({'held_families':test_groups,'models':results})
        write(OUT/'neural-rotations.json',report)
        print('Neural fold',rotation+1,test_groups,len(held),flush=True)


if __name__=='__main__':
    run()

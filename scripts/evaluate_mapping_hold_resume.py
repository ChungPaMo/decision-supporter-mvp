"""Audit the retired validation panel, select a repair, and test on unopened forms."""
import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path

import joblib
from threadpoolctl import threadpool_limits

from evaluate_mapping_hold_reset import (
    OUT as PRIOR, aggregate, deltas, independent_columns, learned_options, load_frozen_model,
    original_columns, panel_columns, prep_independent, read_frozen, read_json, verify_inputs,
)
from evaluate_mapping_research import write
from mapping_classifier_corpus import DIRECT
from mapping_generalization_data import freeze
from mapping_hold_reset_data import make_panel
from mapping_hold_reset_transfer import stage_options, typed_choice
from mapping_hold_resume_data import OUT, frozen_panel
from mapping_hold_resume_policy import assign_evidence, table_groups


VARIANTS = {'guarded-typed': ('typed', False), 'guarded-typed-correction': ('typed', True),
            'context': ('context', False), 'context-correction': ('context', True)}
POLICY = OUT / 'frozen-policy-v2.json'


def prior_model():
    config = read_frozen(PRIOR / 'transfer-policy.json')['data']
    return config['selected'], load_frozen_model('hgb-compact', config['model_sha256'])


def prepare():
    saved = frozen_panel()
    if not (OUT / 'challenge-features.joblib').exists():
        prep_independent('challenge', panel=saved['data'], output=OUT,
                         earlier=make_panel() + make_panel('validation'))


def audit(cases, old, model):
    scored = learned_options(cases, {'hgb': model})['hgb']
    rows = []
    errors = []
    for c, decision, candidates in zip(cases, old, scored, strict=True):
        if c.state != DIRECT or c.field == decision.primary:
            continue
        typed = typed_choice(c)
        rec = c.record
        idx = rec['fields'].index(c.field)
        top = max(candidates, key=lambda option: option[1], default=(None, None))
        row = {'id': c.identifier, 'file': c.file, 'sheet': rec['sheet'], 'column': c.physical,
               'header': rec['header'], 'sample': rec['aligned'][:6], 'neighbor_headers': rec['neighbors'],
               'gold': c.field, 'primary': decision.primary, 'typed': typed, 'hgb_scores': dict(candidates),
               'raw_rank': 1 + decision.raw.index(c.field) if c.field in decision.raw else None,
               'review_rank': 1 + decision.review.index(c.field) if c.field in decision.review else None,
               'native_guard': rec['guard'][idx], 'native_eligible': rec['allowed'][idx]}
        if decision.primary:
            errors.append(row)
            continue
        if c.field not in decision.raw:
            reason = 'RAW_SEARCH_MISS'
        elif not rec['allowed'][idx]:
            reason = 'NATIVE_FORMAT_GUARD'
        elif c.field not in decision.review[:3]:
            reason = 'REVIEW_TOP3_CUTOFF'
        elif typed != c.field:
            reason = 'ROLE_EVIDENCE_MISS'
        elif top[0] != c.field:
            reason = 'HGB_RANK'
        elif top[1] < .66:
            reason = 'HGB_THRESHOLD'
        else:
            raise ValueError(f'Unexplained HOLD: {c.identifier}')
        rows.append(row | {'reason': reason})
    return {'causes': dict(Counter(r['reason'] for r in rows)), 'holds': rows, 'wrong': errors}


def variants(cases, selected, model):
    initial = stage_options(cases, model)
    old = initial[selected]
    result = {'prior': (old, [{} for _ in cases]), 'ungated-typed': (initial['typed-top5'], [{} for _ in cases])}
    groups = table_groups(cases)
    for name, (mode, correction) in VARIANTS.items():
        result[name] = assign_evidence(cases, old, groups, mode=mode, correction=correction)
    return result


def compare(cases, result):
    old = result['prior'][0]
    report = {}
    for name, (values, metadata) in result.items():
        metrics = aggregate(cases, values)
        new_errors = sum(d.primary is not None and d.primary != c.field and d.primary != a.primary
                         for c, a, d in zip(cases, old, values, strict=True))
        fixed_errors = sum(a.primary is not None and a.primary != c.field and d.primary == c.field
                           and c.state == DIRECT for c, a, d in zip(cases, old, values, strict=True))
        metrics.update(deltas(cases, old, values)['counts'], new_errors=new_errors, fixed_errors=fixed_errors)
        metrics['semantic_candidate_count'] = sum(bool(m.get('semantic_only')) for m in metadata)
        metrics['native_miss_semantic_recalled'] = sum(c.state == DIRECT and c.field not in d.review
                                                       and m.get('semantic_only') == c.field
                                                       for c, d, m in zip(cases, values, metadata, strict=True))
        report[name] = metrics
    return report


def outcome_rows(cases, pre, post, metadata):
    rows = []
    for c, before, after, meta in zip(cases, pre, post, metadata, strict=True):
        if before.primary != after.primary or meta.get('semantic_only') or (c.state == DIRECT and c.field != after.primary):
            if c.record is not None:
                rows.append({'id': c.identifier, 'scope': c.scope, 'header': c.record['header'], 'file': c.file,
                             'sheet': c.record['sheet'], 'column': c.physical, 'gold': c.field, 'gold_state': c.state,
                             'sample': c.record['aligned'][:6], 'before': before.primary, 'after': after.primary,
                             'review': after.review, 'raw': after.raw, 'evidence': meta, 'source': after.source})
    return rows


def code_sha():
    entries = ('mapping_hold_resume_policy.py', 'mapping_hold_resume_data.py',
               'evaluate_mapping_hold_resume.py', 'evaluate_mapping_hold_reset.py', 'mapping_hold_reset_transfer.py')
    return {file: sha256(Path(__file__).with_name(file).read_bytes().replace(b'\r\n', b'\n')).hexdigest() for file in entries}


def is_valid(report, name):
    for metrics in report.values():
        baseline, alternative = metrics['prior'], metrics[name]
        if (alternative['prior_correct_lost'] or alternative['new_errors'] or
                alternative['normal_hold'] < baseline['normal_hold'] or
                (baseline['precision'] is not None and (alternative['precision'] or 0) < baseline['precision'])):
            return False
    return True


def development():
    frozen = frozen_panel()
    original, _ = original_columns()
    folds = {'original': original, 'retired-a': independent_columns(), 'retired-b': independent_columns('validation')}
    prior, model = prior_model()
    verify_inputs()
    result = {name: variants(cases, prior, model) for name, cases in folds.items()}
    metric = {name: compare(cases, result[name]) for name, cases in folds.items()}
    for name, expected in {'original': (283, 0, 0), 'retired-b': (20, 1, 54)}.items():
        actual = metric[name]['prior']
        if tuple(actual[key] for key in ('correct', 'wrong_total', 'excess_hold')) != expected:
            raise ValueError(f'Previous benchmark did not reproduce: {name}')
    examined = audit(folds['retired-b'], result['retired-b']['prior'][0], model)
    write(OUT / 'all-54-holds.json', examined)
    candidates = [name for name in ('prior', *VARIANTS) if is_valid(metric, name)]
    selected = max(candidates, key=lambda name: (-metric['retired-b'][name]['excess_hold'],
                                                  metric['retired-b'][name]['correct'],
                                                  -metric['retired-a'][name]['excess_hold']))
    baseline, (post, metadata) = result['retired-b']['prior'][0], result['retired-b'][selected]
    write(OUT / 'development-results-v2.json', {'metrics': metric, 'eligible': candidates, 'selected': selected,
                                               'retired_b_rows': outcome_rows(folds['retired-b'], baseline, post, metadata)})
    policy = {'selected': selected, 'challenge_sha256': frozen['sha256'], 'source_sha256': code_sha(),
              'prior_policy_sha256': read_frozen(PRIOR / 'transfer-policy.json')['sha256'],
              'selection': 'original, retired-a and retired-b; zero new verified errors and no correct losses'}
    print('Audit', examined['causes'], 'Wrong', len(examined['wrong']), flush=True)
    print('eligible', candidates, 'selected', selected, flush=True)
    for fold, comparisons in metric.items():
        print(fold, {k: tuple(v[m] for m in ('correct', 'wrong_total', 'excess_hold', 'normal_hold'))
                     for k, v in comparisons.items()}, flush=True)
    print('Policy SHA', freeze(policy, POLICY), flush=True)


def verify():
    policy = read_frozen(POLICY)
    config = policy['data']
    frozen = frozen_panel()
    if (frozen['sha256'] != config['challenge_sha256'] or code_sha() != config['source_sha256']
            or read_frozen(PRIOR / 'transfer-policy.json')['sha256'] != config['prior_policy_sha256']):
        raise ValueError('Frozen policy, baseline or challenge input changed')
    cases = panel_columns(frozen['data'], joblib.load(OUT / 'challenge-features.joblib'), 'challenge')
    prior, model = prior_model()
    outcomes = variants(cases, prior, model)
    metrics = compare(cases, outcomes)
    selected = config['selected']
    changed, evidence = outcomes[selected]
    baseline = outcomes['prior'][0]
    per_scope = {}
    for scope in ('bom', 'inventory'):
        indexes = [i for i, c in enumerate(cases) if c.scope == scope]
        per_scope[scope] = {name: aggregate([cases[i] for i in indexes], [values[i] for i in indexes])
                            for name, values in (('prior', baseline), ('selected', changed))}
    write(OUT / 'challenge-results.json', {'policy_sha256': policy['sha256'], 'selected': selected,
                                             'metrics': metrics, 'per_scope': per_scope,
                                             'column_changes': outcome_rows(cases, baseline, changed, evidence)})
    for name, value in metrics.items():
        print(name, {k: value[k] for k in ('correct', 'wrong_total', 'new_errors', 'excess_hold', 'normal_hold', 'precision')}, flush=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage', choices=('prepare', 'development', 'verify'))
    with threadpool_limits(limits=2):
        {'prepare': prepare, 'development': development, 'verify': verify}[cli.parse_args().stage]()

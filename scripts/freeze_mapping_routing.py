"""Byte-level inventory of successful H research and already existing comparisons."""

from hashlib import sha256
from pathlib import Path

from evaluate_mapping_fixed_h_bottlenecks import load_frozen_h
from evaluate_mapping_hold_reset import read_frozen
from evaluate_mapping_hybrid_sealed import ART as I_POLICY, BOOKS as I_BOOKS, FINAL as I_DIR, MANIFEST as I
from mapping_research_data import sha
from mapping_solar_study_budget import OUT, SHARED_CACHE, read_json, snapshot_path, store_new
from mapping_solar_study_panel import MANIFEST
from run_mapping_literature_followup import RESULTS as ARCHIVE
from run_mapping_target_optimization import OUT_TARGET
from train_mapping_literature import ART as LITERATURE
from evaluate_mapping_literature_followup import OUTPUT as RELATIONAL


RESULT = OUT/'generalization-routing-20261127'
PRESERVED = RESULT/'frozen-inputs.json'
TARGET = OUT_TARGET/'final-comparison'
I_SHA = '05da867e7e7837982f37a3fdd4c04284620282172283720be567abb77a7e8065'


def file_sha(path):
    return sha256(path.read_bytes()).hexdigest()


def verified_i():
    panel = read_frozen(I)
    if panel['sha256']!=I_SHA or any(file_sha(I_BOOKS/d['file'])!=d['source_sha256'] for d in panel['data']):
        raise ValueError('Existing I files differ from the sealed manifest')
    return panel


def construct():
    h, _, _ = load_frozen_h()
    panel_i = verified_i()
    prior = read_json(TARGET/'metrics.json')
    registered = {
        'free':prior['measured']['free-refine/teacher-contrast/0.85'],
        'old':prior['measured']['prior-safe'],
        'pack':prior['measured']['batch-archived/4/0.75/False'],
        '76':prior['gated_routes']['refined-free/three-reviewed/76'],
        '79':prior['gated_routes']['refined-free/three-reviewed/79'],
    }
    if [(m['correct'],m['wrong'],m['hold']) for m in registered.values()]!=[
            (583,31,162),(695,14,70),(736,14,29),(730,13,35),(742,12,23)]:
        raise ValueError('Expected prior metrics were not frozen')
    source = Path('scripts')
    paths = {MANIFEST,I,I_DIR/'i-features.joblib',I_POLICY/'i-independent.json',
             I_POLICY/'selected-policy.json',OUT/'independent-h-request-plan.json',
             *TARGET.glob('*.json'),*(OUT_TARGET/'typed-local').glob('*'),
             *RELATIONAL.glob('*'),*LITERATURE.glob('*.pt'),
             LITERATURE/'training.json',LITERATURE/'g-sealed-policy.json',
             LITERATURE/'solar-and-routes/predictions.json',ARCHIVE/'fusion-ed25e7e5f2/decisions.json'}
    paths.update(source/name for name in (
        'evaluate_mapping_target_optimization.py','mapping_target_consensus.py',
        'train_mapping_target_optimization.py','run_mapping_target_optimization.py',
        'mapping_literature_evidence.py','evaluate_mapping_literature_fusion.py','mapping_solar_study_budget.py'))
    plans = list(ARCHIVE.glob('*/plan.json'))+list(OUT_TARGET.glob('*/plan.json'))
    for plan in plans:
        paths.update([plan,plan.with_name('payloads.json'),plan.with_name('predictions.json')])
    for plan in (*plans,OUT/'independent-h-request-plan.json'):
        for entry in read_json(plan)['requests']:
            path = OUT/(entry['request_sha256']+'.json')
            if path.is_file():
                paths.add(path)
    hashes = {path.as_posix():file_sha(path) for path in sorted(paths)}
    ledger = OUT/'study-billing.jsonl'
    if file_sha(ledger)!=prior['ledger_sha']:
        raise ValueError('Study ledger differs before this follow-up')
    paths_9 = [Path('.artifacts/mapping-research/phase9'),
               Path('../decision-supporter-mvp.artifacts/mapping-research/phase9')]
    h_families = {doc['source_family'] for doc in h['data']}
    i_families = {doc['source_family'] for doc in panel_i['data']}
    return {
        'h':h['sha256'],'i':panel_i['sha256'],'h_workbooks':120,'i_workbooks':len(panel_i['data']),
        'h_and_i_family_overlap':sorted(h_families & i_families),
        'h_and_i_source_overlap':sorted({d['source_sha256'] for d in h['data']} &
                                       {d['source_sha256'] for d in panel_i['data']}),
        'files':hashes,'study_ledger':{'bytes':ledger.stat().st_size,'sha':file_sha(ledger)},
        'phase9_paths':{path.as_posix():path.is_dir() for path in paths_9},
        'phase9_shared_sha':file_sha(SHARED_CACHE/'billing.jsonl'),
        'synchronized_shared_sha':file_sha(snapshot_path()/'billing.jsonl'),
        'prior_metrics':{name:{k:m[k] for k in ('correct','wrong','hold')} for name,m in registered.items()}}


def verify():
    frozen = read_json(PRESERVED)
    payload = {k:v for k,v in frozen.items() if k!='sha'}
    if sha(payload)!=frozen['sha']:
        raise ValueError('Freeze record differs')
    for file,digest in frozen['files'].items():
        if file_sha(Path(file))!=digest:
            raise ValueError(f'Frozen input differs: {file}')
    if (file_sha(SHARED_CACHE/'billing.jsonl')!=frozen['phase9_shared_sha'] or
            file_sha(snapshot_path()/'billing.jsonl')!=frozen['synchronized_shared_sha']):
        raise ValueError('Shared ledger must remain immutable')
    ledger = frozen['study_ledger']
    with (OUT/'study-billing.jsonl').open('rb') as source:
        if sha256(source.read(ledger['bytes'])).hexdigest()!=ledger['sha']:
            raise ValueError('Old research ledger bytes differ')
    return frozen


if __name__=='__main__':
    if not PRESERVED.exists():
        RESULT.mkdir()
        frozen = construct()
        store_new(PRESERVED,frozen|{'sha':sha(frozen)})
    record = verify()
    print('Freeze',record['sha'],'assets',len(record['files']),'Phase 9 paths',record['phase9_paths'],flush=True)

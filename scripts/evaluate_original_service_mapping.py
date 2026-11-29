"""Evaluate the selected-table service on the original inbox. No DB, training or generated fixtures."""
import argparse
import ast
from collections import Counter
from io import BytesIO
import json
from pathlib import Path

from openpyxl import load_workbook
from file_classifier.tables import find_tables_in_xlsx
from app.api.ingest_assistance import mapping_evidence
from app.ingest.table_mapping_policy import apply_table_policy
from app.config import Settings
from app.ingest.profiling import parse_analysis_file
from app.integrations.modules import classify, descriptor, selected_table_classification
from app.integrations.upstage import UpstageClient
from app.integrations.upstage_budget import SolarChatBudget
from contracts.interfaces.xlsx import XlsxTableSelection
from verify_midterm_corpus import ROOT, INBOX, verify_inbox


DATASET = 'CHUNGPAMO-2027'
# Simulate the operator selecting the business type, as in IngestAssistPanel.
# Other types follow actual classifier routing. No column labels go into the service.
SCOPES = {'erp_kr_stock': 'inventory', 'erp_stock_kurbel': 'inventory',
          'erp_kr_sales': 'monthly_demand', 'erp_kr_item': 'product'}


def reference_roles():
    # Extract the frozen research annotation without importing its generator/training dependencies.
    source = (ROOT / 'scripts/mapping_classifier_corpus.py').read_text(encoding='utf-8')
    return next(ast.literal_eval(node.value) for node in ast.parse(source).body
                if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == 'ROLES')


def score_table(parsed, reply, role_tokens):
    headers = parsed.sheets[0].header
    columns = reply.sheets[0].suggestions if reply else [None] * len(headers)
    tokens = role_tokens.split()
    if tokens[-1].endswith('*'):
        tokens = tokens[:-1] + [tokens[-1][:-1]] * (len(columns) - len(tokens) + 1)
    counts = Counter()
    details = []
    for token, column, header in zip(tokens, columns, headers, strict=True):
        top = f'{reply.entity}.{column.suggestions[0].target_field}' if column and column.suggestions else None
        if '+' in token:
            if top is None:
                result = 'direct_hold'
            else:
                result = 'direct_correct' if top == token.split('+', 1)[1] else 'direct_wrong'
        elif '>' in token:
            reasons = column.unresolved_reasons if column else []
            explicitly_flagged = any('TRANSFORM' in reason for reason in reasons)
            if top:
                result = 'transform_exposed'
            else:
                result = 'transform_identified' if explicitly_flagged else 'transform_hold'
        else:
            group = 'review' if token.startswith('?') else 'non'
            result = group + ('_exposed' if top else '_hold')
        counts[result] += 1
        details.append([header.name, token, top, result])
    return {'counts': counts, 'columns': details}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('string', 'local', 'solar'))
    parser.add_argument('output', type=Path)
    parser.add_argument('--shard', type=int, default=0)
    parser.add_argument('--shards', type=int, default=1)
    parser.add_argument('--automatic', action='store_true', help='Use service routing without an operator entity selection')
    args = parser.parse_args()
    if not 0 <= args.shard < args.shards:
        parser.error('shard must be within the requested number of shards')
    hashes = verify_inbox()
    roles = reference_roles()
    settings = Settings()
    if args.mode != 'string':
        from app.ingest.mapping_fusion_service import get_model
        assert settings.ai_mapping_fusion_enabled and DATASET in settings.ai_mapping_fusion_datasets
        if get_model(settings.ai_mapping_fusion_model_dir) is None:
            raise RuntimeError('Frozen checkpoints unavailable')
    if args.mode == 'string':
        settings = settings.model_copy(update={'ai_mapping_fusion_enabled': False})
    if args.mode == 'solar':
        settings = settings.model_copy(update={'ai_external_synthetic_sources': {DATASET: frozenset(hashes.values())}})
        provider = UpstageClient(settings, SolarChatBudget(settings.upstage_cost_ledger, settings.upstage_cost_limit_usd))
    else:
        provider = None
    labels = json.loads((ROOT / INBOX.parent / 'labels.json').read_text(encoding='utf-8'))['files']
    assert len(labels) == len({f['file'] for f in labels}) == 200 and {f['file'] for f in labels} == hashes.keys()
    totals = Counter()
    with args.output.open('x', encoding='utf-8') as output:
        for label in labels[args.shard::args.shards]:
            name, template = label['file'], label['template']
            raw = (ROOT / INBOX / name).read_bytes()
            book = load_workbook(BytesIO(raw), read_only=True)
            active = book.active.title
            book.close()
            for box in find_tables_in_xlsx(raw):
                if box.sheet != active:
                    continue
                selection = XlsxTableSelection(source_sha256=hashes[name], **{k: v for k, v in box.as_dict().items() if k != 'total_row'})
                parsed = parse_analysis_file(name, raw, selection)
                classification = selected_table_classification(classify(descriptor(parsed)), parsed)
                scope = 'bom' if label['category'] == 'BOM' else SCOPES.get(template)
                auto = classification.recommended_entity if not classification.hold else None
                entity = auto if args.automatic else scope or auto
                external = args.mode == 'solar' and entity in ('bom', 'inventory')
                before = mapping_evidence(settings, provider, parsed, entity, DATASET, None, {}, external) if entity else None
                after = apply_table_policy(parsed, before, {}) if before else None
                record = dict(file=name, template=template, row=box.header_row, entity=entity,
                              auto=classification.recommended_entity, selection=selection.model_dump(),
                              review=before.ai_review.model_dump() if before and before.ai_review else None,
                              before=score_table(parsed, before, roles[template]),
                              after=score_table(parsed, after, roles[template]))
                totals.update(record['after']['counts'])
                output.write(json.dumps(record, ensure_ascii=False)+'\n')
                output.flush()
    if args.shards == 1:
        assert sum(totals.values()) == 3605
    print(dict(totals))


if __name__ == '__main__':
    main()

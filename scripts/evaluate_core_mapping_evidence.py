"""Compare local evidence and final suggestions against the frozen 283 direct columns."""
import argparse
from pathlib import Path
from collections import Counter
import json

from app.config import Settings
from app.ingest.mapping import ENTITY_FIELDS
from app.ingest.mapping_fusion_service import local_evidence
from app.ingest.recommendation import recommend
from app.ingest.table_mapping_policy import apply_table_policy
from app.api.ingest_assistance import mapping_evidence
from app.ingest.xlsx_layout import parse_selected_xlsx
from contracts.interfaces.xlsx import XlsxTableSelection
from evaluate_workbook_reference_mapping import catalog
from verify_midterm_corpus import INBOX

def argmax(scores):
    return max(scores, key=scores.get) if scores else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    output = parser.parse_args().output
    docs, _ = catalog()
    settings = Settings()
    scope = 'CHUNGPAMO-2027'
    result = {name: Counter() for name in ('SketchMatcher', 'HGB (0.80)', 'local table evidence fusion', 'service with structural guards')}
    for doc in docs:
        entity = 'bom' if doc['category']=='BOM' else 'inventory' if doc['template'] in ('erp_kr_stock','erp_stock_kurbel') else None
        if entity is None:
            continue
        data = (INBOX / doc['file']).read_bytes()
        for table in doc['tables']:
            area = XlsxTableSelection(source_sha256=doc['sha256'], **{k:v for k,v in table['range'].items() if k in XlsxTableSelection.model_fields})
            parsed = parse_selected_xlsx(doc['file'], data, area)
            baseline = recommend(parsed, entity, scope, None, {})
            evidence = local_evidence(settings, parsed, baseline)
            assert evidence is not None
            full = apply_table_policy(parsed, mapping_evidence(settings, None, parsed, entity, scope, None, {}, False), {})
            for col, a, b, free, public in zip(table['columns'],evidence.neural,evidence.verifier,evidence.free,
                                              full.sheets[0].suggestions,strict=True):
                top_a, top_b = argmax(a), argmax(b)
                options = (top_a,top_b if top_b and b[top_b]>=.8 else None,free,
                           public.suggestions[0].target_field if public.suggestions else None)
                truth = col['target'].split('.', 1)[1] if col['state']=='DIRECT' else None
                for counts, candidate in zip(result.values(),options,strict=True):
                    valid = candidate in ENTITY_FIELDS[entity]
                    if truth:
                        counts['direct']+=1
                        counts['correct' if valid and candidate==truth else 'wrong_direct' if valid else 'hold']+=1
                    else:
                        counts['overmapped' if valid else 'protected']+=1
    assert all(v['direct']==283 for v in result.values())
    print(json.dumps(result,indent=2))
    with output.open("x", encoding="utf8") as stream:
        json.dump(result, stream, indent=2)


if __name__ == "__main__":
    main()

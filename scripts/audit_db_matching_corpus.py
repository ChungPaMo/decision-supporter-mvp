"""Audit matching and hold reasons of the frozen 200 original workbooks without DB writes."""
import argparse
from collections import Counter
from contextlib import nullcontext
import json
from pathlib import Path

from app.api.ingest_assistance import recommend_for_request
from app.config import Settings
from app.ingest.db_matching import match_document
from app.ingest.validation import MasterData
from file_classifier.doctype_io import classify_bytes
from verify_midterm_corpus import INBOX, ROOT, verify_inbox


class EmptyScope:
    def _tx(self):
        return nullcontext(None)

    def approved_master(self, _transaction):
        return MasterData({}, {}, [])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    hashes = verify_inbox()
    counts = Counter()
    settings = Settings()
    with args.report.open('x', encoding='utf-8') as output:
        for name in hashes:
            data = (ROOT / INBOX / name).read_bytes()
            category = classify_bytes(name, data)['category']
            reply = match_document(name, data, category, EmptyScope(), 'UPLOAD-' + 'A' * 32,
                                   settings, None, recommend_for_request, False)
            for item in reply.results:
                preview = item.preview
                conversion = preview.file.meta.get('conversion', {}) if preview else {}
                holds = {(hold.code, hold.field) for sheet in preview.sheets for hold in sheet.holds} if preview else set()
                issues = {issue.code for sheet in preview.sheets for issue in sheet.issues
                          if issue.severity == 'ERROR'} if preview else set()
                record = dict(file=name, category=category, entity=item.entity, status=item.status, reason=item.reason,
                              selection=item.table_selection.model_dump() if item.table_selection else None,
                              holds=sorted(holds, key=str), issues=sorted(issues), workflow=conversion.get('workflow'),
                              metadata_sources=conversion.get('metadata_sources', {}),
                              approved_type_matches=conversion.get('approved_type_matches', 0),
                              rows=sum(sheet.valid_records for sheet in preview.sheets) if preview else 0,
                              excluded_reference_rows=preview.file.meta.get('reference_partial', {}).get('excluded_rows', [])
                              if preview else [])
                counts[item.status] += 1
                output.write(json.dumps(record, ensure_ascii=False) + '\n')
            output.flush()
    print(dict(counts))


if __name__ == '__main__':
    main()

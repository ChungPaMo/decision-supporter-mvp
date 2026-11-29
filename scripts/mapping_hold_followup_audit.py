"""Export the detailed audit as a CSV for review alongside its full-fidelity JSON."""
import csv
from collections import Counter
import json
from pathlib import Path

from evaluate_mapping_research import write

DIRECTORY = Path('.artifacts/mapping-research/hold-recall-followup/confirmation')
KEYS = ('group', 'diagnosis', 'entity', 'document', 'source_sha256', 'source_column',
        'source_header', 'values', 'context_headers', 'correct_field', 'role', 'prior_state',
        'prior_visible', 'prior_top_minus_gold', 'raw_hgb_gold_rank', 'prior_raw_gold_rank',
        'original_block', 'raw_top5', 'raw_top10', 'raw_all', 'role_mask_override')


def export(directory=DIRECTORY):
    rows = json.loads((directory / 'column-error-audit.json').read_bytes())
    outcomes = {}
    with (directory / 'column-error-audit.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=[*KEYS, 'new_state', 'new_top3'])
        writer.writeheader()
        for row in rows:
            output = row['followup']
            choices = [c['field'] for c in output['candidates'][:3]]
            writer.writerow({key: json.dumps(row[key], ensure_ascii=False) if isinstance(row[key], list) else row[key]
                             for key in KEYS} | {'new_state': output['state'],
                                                 'new_top3': json.dumps(choices, ensure_ascii=False)})
            group = outcomes.setdefault(row['group'], Counter())
            gold = row['correct_field']
            group.update({'columns': 1, 'correct_top1': int(bool(gold and choices[:1] == [gold])),
                          'correct_top3': int(bool(gold and gold in choices)),
                          'raw_top5': int(bool(gold and gold in row['raw_top5'])),
                          'raw_top10': int(bool(gold and gold in row['raw_top10'])),
                          'raw_all': int(bool(gold and gold in row['raw_all'])),
                          'non_direct_suppressed': int(not gold and not choices)})
    write(directory / 'error-outcomes.json', outcomes)
    return outcomes


if __name__ == '__main__':
    print(export())

"""Read-only PostgreSQL cross-check of the live Edge scenario run."""
import json
import sys
from pathlib import Path
from uuid import UUID

from sqlalchemy import text

from app.datasets import get_dataset_engine


def verify(path):
    for scenario in json.loads(Path(path).read_text(encoding='utf8')):
        db = get_dataset_engine(scenario['dataset_id'])
        with db.connect() as connection:
            stored = connection.execute(text(
                "SELECT snapshot FROM public.external_scenario WHERE dataset_id=:workspace AND id=:id"
            ), dict(workspace=db.dataset_id, id=UUID(scenario['id']))).scalar_one()
            assert stored == {k: v for k, v in scenario.items() if k not in {'id','created_at'}}
            for source in stored['indicators']:
                official = connection.execute(text(
                    "SELECT snapshot FROM public.external_observation WHERE version=:v"
                ), {'v': source['version']}).scalar_one()
                assert official == source
            for plan in stored['plans']:
                digest = connection.execute(text(
                    "SELECT result_digest FROM plan_execution WHERE execution_id=:id AND dataset_id=:workspace"
                ), dict(id=UUID(plan['execution_id']),workspace=db.dataset_id)).scalar_one()
                assert digest == plan['digest']
        print(scenario['id'], stored['totals'], stored['delta'], 'KRW verified')


if __name__ == '__main__':
    verify(sys.argv[1])

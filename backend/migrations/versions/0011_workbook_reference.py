"""Store approved external workbook records, separate from plans."""
from importlib import import_module

from alembic import op
from sqlalchemy import text

from app.dataset_schema_v3 import receipt_count_definition
from app.dataset_schema_v4 import add_workbook_reference, count_definition, ddl, schema_for

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_context().as_sql:
        op.execute('-- 0011 offline output shows legacy table DDL only. Use online upgrade for the registry and indexes.')
        op.execute(ddl('TISSUE-LEGACY'))
        old_count = import_module('migrations.versions.0006_capacity_routing').COUNT
        op.execute(count_definition(receipt_count_definition(old_count)))
        return
    conn = op.get_bind()
    conn.execute(text('SELECT pg_advisory_xact_lock(880008)'))
    datasets = conn.execute(text('SELECT dataset_id, schema_name FROM public.dataset ORDER BY dataset_id')).all()
    if ('TISSUE-LEGACY', 'public') not in datasets or any(schema_for(dataset) != schema for dataset, schema in datasets):
        raise RuntimeError('Unexpected dataset registry; workbook reference migration refused')
    for dataset, _ in datasets:
        add_workbook_reference(conn, dataset)


def downgrade():
    raise RuntimeError('Approved workbook reference records are permanent.')

"""Scope late-binding drafts per original table while preserving existing batches."""
from alembic import op
from sqlalchemy import text

from app.dataset_late_binding import add_late_binding
from app.dataset_schema_v4 import schema_for

revision = "0012_workbook_late_binding"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_context().as_sql:
        op.execute('-- 0012_workbook_late_binding requires online dataset index provisioning.')
        return
    connection = op.get_bind()
    connection.execute(text('SELECT pg_advisory_xact_lock(880008)'))
    for dataset_id, schema in connection.execute(text('SELECT dataset_id, schema_name FROM public.dataset ORDER BY dataset_id')):
        if schema_for(dataset_id) != schema:
            raise RuntimeError('Dataset registry mismatch.')
        add_late_binding(connection, dataset_id)


def downgrade():
    raise RuntimeError('Removing the scoped uniqueness policy requires reviewing existing formal drafts.')

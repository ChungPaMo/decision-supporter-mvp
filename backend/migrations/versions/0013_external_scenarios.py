"""Immutable public observations and workspace-specific cost comparisons."""
from alembic import op

revision = "0013_external_scenarios"
down_revision = "0012_workbook_late_binding"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE public.external_observation (
        version text PRIMARY KEY, series text NOT NULL, collected_at timestamptz NOT NULL,
        snapshot jsonb NOT NULL)""")
    op.execute("CREATE INDEX ON public.external_observation(series, collected_at DESC)")
    op.execute("""CREATE TABLE public.external_scenario (
        id uuid PRIMARY KEY, dataset_id text NOT NULL REFERENCES public.dataset(dataset_id),
        base_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), snapshot jsonb NOT NULL)""")
    op.execute("CREATE INDEX ON public.external_scenario(dataset_id,base_id,created_at DESC)")


def downgrade():
    op.drop_table("external_scenario", schema="public")
    op.drop_table("external_observation", schema="public")

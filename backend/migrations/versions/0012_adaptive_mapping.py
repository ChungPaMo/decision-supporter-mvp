"""Persist organization ownership and versioned, approved-only mapping evidence."""
from alembic import op


revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
        CREATE TABLE public.adaptive_workspace (
            dataset_id varchar(40) PRIMARY KEY REFERENCES public.dataset(dataset_id),
            organization varchar(40) NOT NULL,
            UNIQUE (dataset_id, organization)
        );
        CREATE INDEX adaptive_workspace_org ON public.adaptive_workspace(organization, dataset_id);
        CREATE TABLE public.adaptive_mapping_event (
            event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            dataset_id varchar(40) NOT NULL,
            organization varchar(40) NOT NULL,
            subject varchar(40) NOT NULL,
            entity text NOT NULL,
            source_sha256 char(64) NOT NULL,
            selection_key char(64) NOT NULL,
            fingerprint char(64),
            policy_version text NOT NULL,
            kind text NOT NULL CHECK (kind IN ('RECOMMENDED','STAGED','REVALIDATED','APPROVED','REJECTED')),
            batch_id uuid,
            batch_version integer,
            evidence jsonb NOT NULL CHECK (jsonb_typeof(evidence)='object'),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            CHECK ((kind='RECOMMENDED') = (batch_id IS NULL AND batch_version IS NULL)),
            FOREIGN KEY (dataset_id, organization) REFERENCES public.adaptive_workspace(dataset_id, organization)
        );
        CREATE INDEX adaptive_mapping_retrieval ON public.adaptive_mapping_event
            (organization, entity, policy_version, fingerprint, event_id DESC) WHERE kind='APPROVED';
        CREATE UNIQUE INDEX adaptive_mapping_initial_observation ON public.adaptive_mapping_event
            (organization, dataset_id, entity, source_sha256, selection_key, policy_version) WHERE kind='RECOMMENDED';
        CREATE UNIQUE INDEX adaptive_mapping_batch_event ON public.adaptive_mapping_event
            (dataset_id, batch_id, batch_version, kind) WHERE batch_id IS NOT NULL;
        CREATE UNIQUE INDEX adaptive_mapping_event_owner ON public.adaptive_mapping_event(event_id, organization);
        CREATE TABLE public.adaptive_mapping_disabled (
            approval_event_id bigint PRIMARY KEY,
            organization varchar(40) NOT NULL,
            subject varchar(40) NOT NULL,
            reason text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            FOREIGN KEY (approval_event_id, organization) REFERENCES public.adaptive_mapping_event(event_id, organization)
        );
        CREATE TRIGGER trg_adaptive_workspace_immutable BEFORE UPDATE OR DELETE ON public.adaptive_workspace
            FOR EACH ROW EXECUTE FUNCTION public.forbid_change();
        CREATE TRIGGER trg_adaptive_mapping_event_immutable BEFORE UPDATE OR DELETE ON public.adaptive_mapping_event
            FOR EACH ROW EXECUTE FUNCTION public.forbid_change();
        CREATE TRIGGER trg_adaptive_mapping_disabled_immutable BEFORE UPDATE OR DELETE ON public.adaptive_mapping_disabled
            FOR EACH ROW EXECUTE FUNCTION public.forbid_change();
    ''')


def downgrade():
    raise RuntimeError('Adaptive mapping history is retained for auditing.')

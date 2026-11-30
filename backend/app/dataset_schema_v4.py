"""Dataset-local storage for external workbook facts."""
from sqlalchemy import text

from app.dataset_schema_v3 import ENTITIES as V3_ENTITIES, provision_schema as provision_v3, schema_for

ENTITY = 'workbook_reference'
ENTITIES = V3_ENTITIES + ",'workbook_reference'"
SCOPE_INDEX = 'uq_workbook_reference_scope'


def ddl(dataset_id):
    schema = f'"{schema_for(dataset_id)}"'
    return f"""
    ALTER TABLE {schema}.import_batch DROP CONSTRAINT ck_batch_entity;
    ALTER TABLE {schema}.import_batch ADD CONSTRAINT ck_batch_entity CHECK (entity IN ({ENTITIES}));
    ALTER TABLE {schema}.import_batch DROP CONSTRAINT IF EXISTS ck_reference_scope;
    ALTER TABLE {schema}.import_batch ADD CONSTRAINT ck_reference_scope CHECK (
        entity <> 'workbook_reference' OR
        COALESCE(jsonb_typeof(validation_result->'table_selection') = 'object'
          AND validation_result->'table_selection'->>'source_sha256' = source_sha256, false)
    );

    CREATE TABLE {schema}.workbook_reference_record (
        dataset_id varchar(40) NOT NULL CHECK(dataset_id = '{dataset_id}') REFERENCES public.dataset(dataset_id),
        batch_id uuid NOT NULL REFERENCES {schema}.import_batch(batch_id),
        document_kind text NOT NULL,
        reference_kind text NOT NULL,
        source_sheet varchar(31) NOT NULL CHECK(length(source_sheet) > 0),
        source_row integer NOT NULL CHECK(source_row BETWEEN 1 AND 100000),
        source_row_sha256 char(64) NOT NULL CHECK(source_row_sha256 ~ '^[0-9a-f]{{64}}$'),
        values_json jsonb NOT NULL CHECK(jsonb_typeof(values_json) = 'object' AND values_json <> '{{}}'::jsonb),
        periods jsonb NOT NULL CHECK(jsonb_typeof(periods) = 'array'),
        PRIMARY KEY(batch_id, source_sheet, source_row),
        CHECK ((document_kind, reference_kind) IN (
          ('BOM','BOM_COMPONENT'), ('MPS','PRODUCTION_SCHEDULE'), ('MRP','MATERIAL_PLAN'),
          ('MRP','MATERIAL_EVENT'), ('RCCP','CAPACITY_LOAD'), ('RCCP','RESOURCE_REQUIREMENT'),
          ('CRP','CAPACITY_LOAD'), ('CRP','CAPACITY_OPERATION'), ('MES','PRODUCTION_CONFIRMATION'),
          ('MES','PRODUCTION_SUMMARY'), ('MES','EQUIPMENT_EFFICIENCY'), ('ERP','SALES_ORDER'),
          ('ERP','PURCHASE_ORDER'), ('ERP','STOCK_BALANCE')
        ))
    );
    CREATE INDEX ix_workbook_reference_kind ON {schema}.workbook_reference_record(reference_kind, batch_id);
    CREATE OR REPLACE FUNCTION {schema}.guard_workbook_reference() RETURNS trigger
    LANGUAGE plpgsql SET search_path TO {schema}, pg_catalog AS $$
    BEGIN
      IF NOT EXISTS (
        SELECT 1 FROM import_batch WHERE batch_id = NEW.batch_id AND dataset_id = NEW.dataset_id
          AND entity = 'workbook_reference' AND status = 'APPROVED'
          AND approved_at = now() AND blocking_error_count = 0 AND result_digest IS NOT NULL
          AND validation_result->'file'->'meta'->>'reference_document' = NEW.document_kind
          AND validation_result->'file'->'meta'->>'reference_kind' = NEW.reference_kind
          AND validation_result->'table_selection'->>'sheet' = NEW.source_sheet
          AND NEW.source_row BETWEEN (validation_result->'table_selection'->>'data_start_row')::int
                                 AND (validation_result->'table_selection'->>'data_end_row')::int
      ) THEN
        RAISE EXCEPTION 'workbook reference requires its matching approved batch and range'
            USING ERRCODE='check_violation';
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER trg_workbook_reference_guard BEFORE INSERT ON {schema}.workbook_reference_record
      FOR EACH ROW EXECUTE FUNCTION {schema}.guard_workbook_reference();
    CREATE TRIGGER trg_workbook_reference_immutable BEFORE UPDATE OR DELETE ON {schema}.workbook_reference_record
      FOR EACH ROW EXECUTE FUNCTION {schema}.forbid_change();
    """


def count_definition(definition):
    marker = "\n  END IF;\n  IF n IS DISTINCT FROM NEW.approved_record_count::bigint THEN"
    branch = "\n  ELSIF NEW.entity = 'workbook_reference' THEN\n"
    if branch not in definition:
        if definition.count(marker) != 1:
            raise RuntimeError('Unexpected approval count trigger; workbook reference migration refused')
        definition = definition.replace(marker, branch +
            '    SELECT count(*) INTO n FROM workbook_reference_record WHERE batch_id = NEW.batch_id;' + marker)
    return definition


def add_workbook_reference(c, dataset_id, *, indexes_exist=False):
    schema_name = schema_for(dataset_id)
    schema = f'"{schema_name}"'
    function = f'{schema}.verify_approved_record_count()'
    definition = c.execute(text('SELECT pg_get_functiondef(to_regprocedure(:name))'), {'name': function}).scalar_one()
    c.exec_driver_sql(ddl(dataset_id))
    c.execute(text(count_definition(definition)))
    c.exec_driver_sql(f'ALTER FUNCTION {function} SET search_path TO {schema}, pg_catalog')
    index = 'uq_batch_live_entity_sha' if schema_name == 'public' else 'import_batch_entity_source_sha256_idx'
    if not indexes_exist:
        c.exec_driver_sql(f"DROP INDEX {schema}.{index}")
        c.exec_driver_sql(f"CREATE UNIQUE INDEX {index} ON {schema}.import_batch(entity, source_sha256)"
                          " WHERE status <> 'REJECTED' AND entity <> 'workbook_reference'")
        c.exec_driver_sql(f"CREATE UNIQUE INDEX {SCOPE_INDEX} ON {schema}.import_batch"
                          "(source_sha256, (validation_result->'table_selection'))"
                          " WHERE status <> 'REJECTED' AND entity = 'workbook_reference'")
    else:
        copied = c.execute(text("""SELECT indexname FROM pg_indexes WHERE schemaname=:schema
            AND tablename='import_batch' AND indexdef LIKE '%(validation_result -> %table_selection%'
            AND indexdef LIKE '%workbook_reference%'"""), {'schema': schema_name}).scalar_one()
        name = c.dialect.identifier_preparer.quote_identifier(copied)
        c.exec_driver_sql(f'ALTER INDEX {schema}.{name} RENAME TO {SCOPE_INDEX}')


def provision_schema(c, dataset_id):
    provision_v3(c, dataset_id)
    if schema_for(dataset_id) != 'public' and c.exec_driver_sql(
        "SELECT to_regclass('public.workbook_reference_record') IS NOT NULL"
    ).scalar_one():
        add_workbook_reference(c, dataset_id, indexes_exist=True)
        from app.dataset_late_binding import add_late_binding, check_available

        if check_available(c):
            add_late_binding(c, dataset_id, copied=True)

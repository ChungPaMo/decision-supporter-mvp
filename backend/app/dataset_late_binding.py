"""Range-scoped formal drafts alongside the legacy upload uniqueness policy."""
from sqlalchemy import text

from app.dataset_schema_v4 import schema_for


BINDING_INDEX = 'uq_workbook_late_binding_scope'


def check_available(connection):
    return connection.exec_driver_sql(
        "SELECT to_regclass('public.uq_workbook_late_binding_scope') IS NOT NULL"
    ).scalar_one()


def add_late_binding(connection, dataset_id, *, copied=False):
    schema_name = schema_for(dataset_id)
    schema = f'"{schema_name}"'
    if copied:
        index = connection.execute(text("""SELECT indexname FROM pg_indexes WHERE schemaname=:schema
            AND tablename='import_batch' AND indexdef LIKE '%(validation_result -> %table_selection%'
            AND indexdef LIKE '%late_binding%'"""), {'schema': schema_name}).scalar_one()
        quoted = connection.dialect.identifier_preparer.quote_identifier(index)
        connection.exec_driver_sql(f'ALTER INDEX {schema}.{quoted} RENAME TO {BINDING_INDEX}')
        return
    legacy = 'uq_batch_live_entity_sha' if schema_name == 'public' else 'import_batch_entity_source_sha256_idx'
    connection.exec_driver_sql(f'DROP INDEX {schema}.{legacy}')
    connection.exec_driver_sql(f"""CREATE UNIQUE INDEX {legacy} ON {schema}.import_batch(entity, source_sha256)
        WHERE status <> 'REJECTED' AND entity <> 'workbook_reference' AND NOT COALESCE(validation_result ? 'late_binding', false)""")
    connection.exec_driver_sql(f"""CREATE UNIQUE INDEX {BINDING_INDEX} ON {schema}.import_batch
        (entity, source_sha256, (validation_result->'table_selection'))
        WHERE status <> 'REJECTED' AND (validation_result ? 'late_binding')""")

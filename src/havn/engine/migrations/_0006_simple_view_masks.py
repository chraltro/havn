"""Migration 6: a column turned off in the simple view is masked everywhere else.

``masking_policies.origin`` says where a policy was made: ``simple_view``, or
NULL for one made on the Masking page, by the CLI or through the API. Columns
turned off before this get the policy that turning one off makes now, as
:func:`havn.engine.ai.gate.set_visibility` does it: unless a policy covers the
column already, or it is a ready source's bronze column (reason ``pack``),
which inherits the mask of the column it is read from. Administrators are
exempt, except in a warehouse without accounts, where everyone is one.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    have = existing_columns(conn)
    if "origin" not in have.get("masking_policies", set()):
        conn.execute("ALTER TABLE _havn.masking_policies ADD COLUMN origin VARCHAR")
    if "ai_column_visibility" not in have:
        return
    accounts = "users" in have and conn.execute("SELECT count(*) FROM _havn.users").fetchone()[0]
    conn.execute("""
        INSERT INTO _havn.masking_policies
            (id, schema_name, table_name, column_name, method, exempted_roles, created_at, origin)
        SELECT gen_random_uuid()::VARCHAR, v.schema_name, v.table_name, v.column_name,
               CASE WHEN c.data_type = 'VARCHAR' THEN 'redact' ELSE 'null' END, ?, current_timestamp, 'simple_view'
        FROM _havn.ai_column_visibility v
        JOIN duckdb_columns() c
          ON c.database_name = current_database() AND lower(c.schema_name) = v.schema_name
         AND lower(c.table_name) = v.table_name AND lower(c.column_name) = v.column_name
        WHERE NOT v.visible AND coalesce(v.reason, '') <> 'pack'
          AND NOT EXISTS (
              SELECT 1 FROM _havn.masking_policies p
              WHERE lower(p.schema_name) = v.schema_name AND lower(p.table_name) = v.table_name
                AND lower(p.column_name) = v.column_name AND p.condition_column IS NULL)
    """, ['["admin"]' if accounts else "[]"])

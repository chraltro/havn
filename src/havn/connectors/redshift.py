"""Amazon Redshift connector -- syncs tables via DuckDB's postgres extension.

Redshift is wire-compatible with PostgreSQL, so we reuse DuckDB's postgres
extension for zero-dependency access. The default port is 5439.
"""

from __future__ import annotations

from typing import Any

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    in_schemas,
    register_connector,
    validate_identifier,
)
from havn.engine.connector_script import comment, dsn, dsn_from_env, env_name, fstring, literal, sql_text, tables_code
from havn.engine.secrets import redact


@register_connector
class RedshiftConnector(BaseConnector):
    name = "redshift"
    display_name = "Amazon Redshift"
    description = "Import tables from an Amazon Redshift cluster."
    default_schedule = "0 6 * * *"
    can_leave_out = True

    keeps_table_names = True

    params = [
        ParamSpec(
            "host",
            "Cluster endpoint (e.g. my-cluster.abc123.us-east-1.redshift.amazonaws.com)",
            example="my-cluster.abc123.us-east-1.redshift.amazonaws.com",
        ),
        ParamSpec(
            "port", "Port", required=False, default=5439,
            param_type="integer", min_value=1, max_value=65535, example="5439",
        ),
        ParamSpec("database", "Database name", example="dev"),
        ParamSpec("user", "Username", example="admin"),
        ParamSpec("password", "Password", secret=True),
        ParamSpec("schema", "Schema to import from", required=False, default="public", example="public"),
        ParamSpec("cdc_column", "Column for incremental sync (e.g. updated_at)", required=False, example="updated_at"),
    ]

    def _conn_string(self, config: dict[str, Any]) -> str:
        host = config.get("host", "")
        port = config.get("port", 5439)
        database = config.get("database", "dev")
        user = config.get("user", "admin")
        password = config.get("password", "")
        return dsn("'", host=host, port=port, dbname=database, user=user, password=password)

    def test_connection(self, config: dict[str, Any]) -> dict:
        host = config.get("host", "")
        if not host:
            return {"success": False, "error": "host is required"}

        import duckdb

        conn = duckdb.connect(":memory:")
        try:
            conn.execute("INSTALL postgres; LOAD postgres;")
            conn_str = self._conn_string(config)
            conn.execute(f"ATTACH '{sql_text(conn_str)}' AS ext_db (TYPE POSTGRES, READ_ONLY)")
            conn.execute("SELECT 1")
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": redact(str(e), config.get("password"))}
        finally:
            conn.close()

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        schema = config.get("schema", "public")

        import duckdb

        conn = duckdb.connect(":memory:")
        try:
            conn.execute("INSTALL postgres; LOAD postgres;")
            conn_str = self._conn_string(config)
            conn.execute(f"ATTACH '{sql_text(conn_str)}' AS ext_db (TYPE POSTGRES, READ_ONLY)")
            rows = conn.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_catalog = 'ext_db' AND table_schema != 'information_schema' AND NOT starts_with(table_schema, 'pg_')"
            ).fetchall()
            return in_schemas(rows, schema)
        finally:
            conn.close()

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")

        host = config.get("host", "")
        port = config.get("port", 5439)
        database = config.get("database", "dev")
        src_schema = config.get("schema", "public")
        validate_identifier(src_schema, "source schema")

        cdc_column = config.get("cdc_column", "")
        if cdc_column:
            validate_identifier(cdc_column, "cdc_column")

        # Resolve env var references for secrets
        user = config.get("user", "")
        user_line = "user = " + (
            literal(user.replace("\\", "\\\\").replace("'", "\\'")) if env_name(user) is None else dsn_from_env(user, "", "'")
        )

        password_line = "password = " + dsn_from_env(config.get("password"), "REDSHIFT_PASSWORD", "'")

        conn_str = fstring(
            dsn("'", host=host, port=int(port), dbname=database) + " user='", "user", "' password='", "password", "'",
        )

        return f'''\
"""Auto-generated Redshift ingest script.

Loads tables from {comment(database)}.{src_schema} into {target_schema}.* via DuckDB's postgres extension.
Redshift is wire-compatible with PostgreSQL, so no additional driver is needed.
"""

import os

from havn.connectors.loading import attached, in_schema, sync_tables

{user_line}
{password_line}
conn_str = {conn_str}

# What each table is called here, and in the source
{tables_code(tables)}

with attached(db, "postgres", conn_str) as src:
    sync_tables(
        db, tables, "{target_schema}",
        lambda table, where: f'SELECT * FROM {{src}}.{{in_schema(table, "{src_schema}")}}{{where}}',
        connector="redshift_sync", cdc_column="{cdc_column}",
    )
'''

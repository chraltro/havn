"""MySQL connector — syncs tables via DuckDB's mysql extension."""

from __future__ import annotations

from typing import Any

from havn.connectors.loading import quoted
from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    register_connector,
    validate_identifier,
)
from havn.engine.connector_script import comment, dsn, dsn_from_env, fstring, sql_text, tables_code
from havn.engine.secrets import redact


@register_connector
class MySQLConnector(BaseConnector):
    name = "mysql"
    display_name = "MySQL"
    description = "Import tables from a MySQL database."
    default_schedule = "0 6 * * *"
    can_leave_out = True

    keeps_table_names = True

    params = [
        ParamSpec("host", "Database host", default="localhost", example="db.example.com"),
        ParamSpec("port", "Database port", required=False, default=3306, param_type="integer", min_value=1, max_value=65535, example="3306"),
        ParamSpec("database", "Database name", example="myapp"),
        ParamSpec("user", "Username", default="root", example="root"),
        ParamSpec("password", "Password", secret=True),
        ParamSpec("cdc_column", "Column for incremental sync (e.g. updated_at)", required=False, example="updated_at"),
    ]

    def _conn_string(self, config: dict[str, Any]) -> str:
        host = config.get("host", "localhost")
        port = config.get("port", 3306)
        database = config.get("database", "")
        user = config.get("user", "root")
        password = config.get("password", "")
        return dsn('"', host=host, port=port, database=database, user=user, password=password)

    def test_connection(self, config: dict[str, Any]) -> dict:
        import duckdb

        conn = duckdb.connect(":memory:")
        try:
            conn.execute("INSTALL mysql; LOAD mysql;")
            conn_str = self._conn_string(config)
            conn.execute(f"ATTACH '{sql_text(conn_str)}' AS ext_db (TYPE MYSQL, READ_ONLY)")
            conn.execute(
                "SELECT COUNT(*) FROM information_schema.tables "
                "WHERE table_catalog = 'ext_db'"
            )
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": redact(str(e), config.get("password"))}
        finally:
            conn.close()

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        import duckdb

        conn = duckdb.connect(":memory:")
        try:
            conn.execute("INSTALL mysql; LOAD mysql;")
            conn_str = self._conn_string(config)
            conn.execute(f"ATTACH '{sql_text(conn_str)}' AS ext_db (TYPE MYSQL, READ_ONLY)")
            rows = conn.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_catalog = 'ext_db' AND table_schema = ? ORDER BY table_name",
                [config.get("database", "")],
            ).fetchall()
            return [
                DiscoveredResource(name=r[1], schema=r[0]) for r in rows
            ]
        finally:
            conn.close()

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")

        host = config.get("host", "localhost")
        port = config.get("port", 3306)
        database = config.get("database", "")
        user = config.get("user", "root")

        cdc_column = config.get("cdc_column", "")
        if cdc_column:
            validate_identifier(cdc_column, "cdc_column")

        password_line = "password = " + dsn_from_env(config.get("password"), "MYSQL_PASSWORD", '"')
        conn_str = fstring(
            dsn('"', host=host, port=port, database=database, user=user) + ' password="', "password", '"',
        )

        source = fstring("SELECT * FROM ", "src", f".{quoted(database)}.", "quoted(table)", "", "where")
        return f'''\
"""Auto-generated MySQL ingest script.

Loads tables from {comment(database)} into {target_schema}.* via DuckDB's mysql extension.
"""

import os

from havn.connectors.loading import attached, quoted, sync_tables

{password_line}
conn_str = {conn_str}

# What each table is called here, and in the source
{tables_code(tables)}

with attached(db, "mysql", conn_str) as src:
    sync_tables(
        db, tables, "{target_schema}",
        lambda table, where: {source},
        connector="mysql_sync", cdc_column="{cdc_column}",
    )
'''

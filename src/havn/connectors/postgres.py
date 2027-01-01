"""PostgreSQL connector — syncs tables via DuckDB's postgres extension."""

from __future__ import annotations

import logging
from typing import Any

from havn.connectors.databases import sync_options, sync_params
from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    in_schemas,
    register_connector,
    validate_identifier,
)
from havn.engine.connector_script import comment, dsn, dsn_from_env, fstring, sql_text, tables_code
from havn.engine.secrets import redact
from havn.engine.utils import or_without, quote_identifier

logger = logging.getLogger("havn.connectors")

#: Rows are counted in as many tables as this, and in none with more pages (of 8 kB).
COUNTED, MOST_PAGES = 40, 5_000
_COMMENTS = r"""
select n.nspname, c.relname, coalesce(obj_description(c.oid, 'pg_class'), ''),
  c.relkind in ('r', 'p') and pg_relation_size(c.oid) / 8192 <= {pages}
from pg_class c join pg_namespace n on n.oid = c.relnamespace
where c.relkind in ('r', 'p', 'v', 'm', 'f') and n.nspname not like 'pg\_%' and n.nspname <> 'information_schema'
  and has_table_privilege(c.oid, 'select')
"""


def _said_of_them(conn: Any) -> dict[tuple[str, str], tuple[str, int | None]]:
    """``(schema, table)`` to what somebody has written of the table, and its rows where they are quickly counted."""
    def ask(sql: str) -> list[tuple]:
        return conn.execute("SELECT * FROM postgres_query('ext_db', ?)", [sql]).fetchall()

    found = ask(_COMMENTS.format(pages=MOST_PAGES))
    small = [(schema, table) for schema, table, _, quick in found if quick]
    rows: dict[tuple[str, str], int] = {}
    if 0 < len(small) <= COUNTED:
        counts = (f"select {i} as i, count(*) as n from {quote_identifier(s)}.{quote_identifier(t)}"
                  for i, (s, t) in enumerate(small))
        rows = {small[int(i)]: int(n) for i, n in ask(" union all ".join(counts))}
    return {(schema, table): (comment_, rows.get((schema, table))) for schema, table, comment_, _ in found}


@register_connector
class PostgresConnector(BaseConnector):
    name = "postgres"
    display_name = "PostgreSQL"
    description = "Import tables from a PostgreSQL database."
    default_schedule = "0 6 * * *"  # daily at 6 AM
    can_leave_out = True

    keeps_table_names = True

    params = [
        ParamSpec("host", "Database host", default="localhost", example="db.example.com"),
        ParamSpec("port", "Database port", required=False, default=5432, param_type="integer", min_value=1, max_value=65535, example="5432"),
        ParamSpec("database", "Database name", example="myapp"),
        ParamSpec("user", "Username", default="postgres", example="postgres"),
        ParamSpec("password", "Password", secret=True),
        ParamSpec("schema", "Schema to import from", required=False, default="public", example="public"),
        ParamSpec("sslmode", "SSL mode for connection", required=False, param_type="enum", enum_values=["disable", "require", "verify-ca", "verify-full", "prefer"], example="prefer"),
        *sync_params(),
    ]

    def _conn_string(self, config: dict[str, Any]) -> str:
        host = config.get("host", "localhost")
        port = config.get("port", 5432)
        database = config.get("database", "postgres")
        user = config.get("user", "postgres")
        password = config.get("password", "")
        extra = {"sslmode": config["sslmode"]} if config.get("sslmode") else {}
        return dsn("'", host=host, port=port, dbname=database, user=user, password=password, **extra)

    def test_connection(self, config: dict[str, Any]) -> dict:
        import duckdb

        conn = duckdb.connect(":memory:")
        try:
            conn.execute("INSTALL postgres; LOAD postgres;")
            conn_str = self._conn_string(config)
            conn.execute(f"ATTACH '{sql_text(conn_str)}' AS ext_db (TYPE POSTGRES, READ_ONLY)")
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

        schema = config.get("schema", "public")
        conn = duckdb.connect(":memory:")
        try:
            conn.execute("INSTALL postgres; LOAD postgres;")
            conn_str = self._conn_string(config)
            conn.execute(f"ATTACH '{sql_text(conn_str)}' AS ext_db (TYPE POSTGRES, READ_ONLY)")
            rows = conn.execute(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_catalog = 'ext_db' AND table_schema != 'information_schema' AND NOT starts_with(table_schema, 'pg_')"
            ).fetchall()
            found = in_schemas(rows, schema)
            said = or_without({}, lambda: _said_of_them(conn), logger, "The database did not say what its tables hold")
            for r in found:
                r.description, r.rows = said.get((r.schema or schema, r.name.removeprefix(f"{r.schema}.")), ("", None))
            return found
        finally:
            conn.close()

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        # Validate all identifiers that will be interpolated into SQL
        validate_identifier(target_schema, "target schema")

        host = config.get("host", "localhost")
        port = config.get("port", 5432)
        database = config.get("database", "postgres")
        user = config.get("user", "postgres")
        src_schema = config.get("schema", "public")
        validate_identifier(src_schema, "source schema")

        # Password comes from .env via the connector framework
        extra = {"sslmode": config["sslmode"]} if config.get("sslmode") else {}
        password_line = "password = " + dsn_from_env(config.get("password"), "POSTGRES_PASSWORD", "'")
        conn_str = fstring(
            dsn("'", host=host, port=port, dbname=database, user=user, **extra) + " password='", "password", "'",
        )

        return f'''\
"""Auto-generated PostgreSQL ingest script.

Loads tables from {comment(database)} into {target_schema}.* via DuckDB's postgres extension.
"""

import os

from havn.connectors.loading import attached, in_schema, sync_tables

{password_line}
conn_str = {conn_str}

# What each table is called here, and in the source
{tables_code(tables)}

with attached(db, "postgres", conn_str) as src:
    sync_tables(
        db, tables, "{target_schema}",
        lambda table, where: f'SELECT * FROM {{src}}.{{in_schema(table, "{src_schema}")}}{{where}}',
        connector="postgres_sync", {sync_options(config)},
    )
'''

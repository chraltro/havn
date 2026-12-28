"""Snowflake connector -- syncs tables via snowflake-connector-python with Arrow transfer."""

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
from havn.engine.connector_script import comment, env_name, from_env, fstring, literal, sql_name, tables_code


@register_connector
class SnowflakeConnector(BaseConnector):
    name = "snowflake"
    display_name = "Snowflake"
    description = "Import tables from a Snowflake data warehouse."
    default_schedule = "0 6 * * *"

    keeps_table_names = True

    params = [
        ParamSpec("account", "Snowflake account identifier (e.g. xy12345.eu-west-1)", example="xy12345.eu-west-1"),
        ParamSpec("user", "Username", example="ETL_USER"),
        ParamSpec("password", "Password", secret=True),
        ParamSpec("warehouse", "Compute warehouse name", example="COMPUTE_WH"),
        ParamSpec("database", "Database name", example="ANALYTICS"),
        ParamSpec("schema", "Schema name", required=False, default="PUBLIC", example="PUBLIC"),
        ParamSpec("role", "Role to use", required=False, example="ANALYST"),
        ParamSpec("cdc_column", "Column for incremental sync (e.g. UPDATED_AT)", required=False, example="UPDATED_AT"),
    ]

    def test_connection(self, config: dict[str, Any]) -> dict:
        account = config.get("account", "")
        user = config.get("user", "")
        password = config.get("password", "")
        warehouse = config.get("warehouse", "")
        database = config.get("database", "")

        if not account or not user or not password:
            return {"success": False, "error": "account, user, and password are required"}

        try:
            import snowflake.connector

            conn = snowflake.connector.connect(
                account=account,
                user=user,
                password=password,
                warehouse=warehouse or None,
                database=database or None,
                role=config.get("role") or None,
            )
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.close()
            conn.close()
            return {"success": True}
        except ImportError:
            return {
                "success": False,
                "error": "snowflake-connector-python is not installed. Run: pip install snowflake-connector-python",
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        account = config.get("account", "")
        user = config.get("user", "")
        password = config.get("password", "")
        warehouse = config.get("warehouse", "")
        database = config.get("database", "")
        schema = config.get("schema", "PUBLIC")

        try:
            import snowflake.connector

            conn = snowflake.connector.connect(
                account=account,
                user=user,
                password=password,
                warehouse=warehouse or None,
                database=database or None,
                schema=schema,
                role=config.get("role") or None,
            )
            cursor = conn.cursor()
            cursor.execute(
                "SELECT TABLE_NAME, TABLE_TYPE "
                "FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_SCHEMA = %s "
                "ORDER BY TABLE_NAME",
                (schema.upper(),),
            )
            rows = cursor.fetchall()
            resources = [
                DiscoveredResource(
                    name=r[0],
                    schema=schema,
                    description=f"{database}.{schema}.{r[0]} ({r[1]})",
                )
                for r in rows
            ]
            cursor.close()
            conn.close()
            return resources
        except ImportError:
            return []

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")

        account = config.get("account", "")
        warehouse = config.get("warehouse", "")
        database = config.get("database", "")
        src_schema = config.get("schema", "PUBLIC")
        validate_identifier(src_schema, "source schema")
        role = config.get("role", "")

        cdc_column = config.get("cdc_column", "")
        if cdc_column:
            validate_identifier(cdc_column, "cdc_column")

        # Resolve secret env vars
        user = config.get("user", "")
        user_line = "user = " + (literal(user) if env_name(user) is None else from_env(user, ""))

        password_line = "password = " + from_env(config.get("password"), "SNOWFLAKE_PASSWORD")

        role_line = f'\n        role={literal(role)},' if role else ""

        return f'''\
"""Auto-generated Snowflake ingest script.

Loads tables from {comment(database)}.{src_schema} into {target_schema}.* via snowflake-connector-python.
Data is fetched as Arrow batches for efficient columnar transfer to DuckDB.
"""

import os

from havn.connectors.loading import sync_tables, with_retries

try:
    import snowflake.connector
except ImportError:
    raise ImportError(
        "snowflake-connector-python is required for this connector. "
        "Install it with: pip install snowflake-connector-python"
    )

{user_line}
{password_line}

account = {literal(account)}
warehouse = {literal(warehouse)}
database = {literal(database)}
src_schema = "{src_schema}"


def _connect():
    return snowflake.connector.connect(
        account=account,
        user=user,
        password=password,
        warehouse=warehouse or None,
        database=database or None,
        schema=src_schema,{role_line}
    )


def _read(table, where):
    """The rows of a table as an Arrow table."""
    cursor = sf.cursor()
    try:
        cursor.execute({fstring(f"SELECT * FROM {sql_name(database)}.{src_schema}.", "table", "", "where")})
        return cursor.fetch_arrow_all()
    finally:
        cursor.close()


# What each table is called here, and in the source
{tables_code(tables, _in_source)}

sf = with_retries(_connect)
try:
    sync_tables(db, tables, "{target_schema}", _read, connector="snowflake_sync", cdc_column="{cdc_column}")
finally:
    sf.close()
'''


def _in_source(table: str) -> str:
    """Snowflake reads a bare name as capitals, so only one that is a mix needs quotes."""
    return table if table in (table.upper(), table.lower()) and sql_name(table) == table else quoted(table)

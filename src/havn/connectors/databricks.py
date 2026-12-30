"""Databricks connector — syncs tables from Databricks SQL Warehouse via databricks-sql-connector."""

from __future__ import annotations

import logging
from typing import Any

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    in_schemas,
    register_connector,
    validate_identifier,
)
from havn.engine.connector_script import comment, from_env, fstring, literal, sql_name, tables_code

logger = logging.getLogger("havn.connectors")


@register_connector
class DatabricksConnector(BaseConnector):
    name = "databricks"
    display_name = "Databricks"
    description = "Import tables from a Databricks SQL Warehouse or Unity Catalog."
    default_schedule = "0 6 * * *"  # daily at 6 AM
    can_leave_out = True

    keeps_table_names = True

    params = [
        ParamSpec("host", "Databricks workspace hostname (e.g. adb-123.4.azuredatabricks.net)", example="adb-123456789.4.azuredatabricks.net"),
        ParamSpec("http_path", "SQL warehouse HTTP path (e.g. /sql/1.0/warehouses/abc123)", example="/sql/1.0/warehouses/abc123"),
        ParamSpec("access_token", "Personal access token or service principal token", secret=True),
        ParamSpec("catalog", "Unity Catalog name", required=False, default="hive_metastore", example="main"),
        ParamSpec("schema", "Schema to import from", required=False, default="default", example="default"),
        ParamSpec("cdc_column", "Column for incremental sync (e.g. updated_at)", required=False, example="updated_at"),
    ]

    def test_connection(self, config: dict[str, Any]) -> dict:
        host = config.get("host", "")
        http_path = config.get("http_path", "")
        access_token = config.get("access_token", "")

        if not host or not http_path or not access_token:
            return {"success": False, "error": "host, http_path, and access_token are required"}

        try:
            from databricks import sql as databricks_sql

            conn = databricks_sql.connect(
                server_hostname=host,
                http_path=http_path,
                access_token=access_token,
                auth_type="access_token",
            )
            cursor = conn.cursor()
            cursor.execute("SELECT 1")
            cursor.close()
            conn.close()
            return {"success": True}
        except ImportError:
            return {"success": False, "error": "databricks-sql-connector is not installed. Run: pip install databricks-sql-connector"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def discover(self, config: dict[str, Any]) -> list[DiscoveredResource]:
        host = config.get("host", "")
        http_path = config.get("http_path", "")
        access_token = config.get("access_token", "")
        catalog = config.get("catalog", "hive_metastore")
        schema = config.get("schema", "default")

        try:
            from databricks import sql as databricks_sql

            conn = databricks_sql.connect(
                server_hostname=host,
                http_path=http_path,
                access_token=access_token,
                auth_type="access_token",
                catalog=catalog,
                schema=schema,
            )
            cursor = conn.cursor()
            cursor.execute(f"SHOW TABLES IN {sql_name(catalog, '`')}.{sql_name(schema, '`')}")
            found = [(schema, row[1]) for row in cursor.fetchall()]
            try:
                cursor.execute(f"SHOW SCHEMAS IN {sql_name(catalog, '`')}")
                for other in [row[0] for row in cursor.fetchall()]:
                    if other.lower() not in (schema.lower(), "information_schema"):
                        cursor.execute(f"SHOW TABLES IN {sql_name(catalog, '`')}.{sql_name(other, '`')}")
                        found += [(other, row[1]) for row in cursor.fetchall()]
            except Exception as e:  # noqa: BLE001 - the token may be for the one schema only
                logger.info("Could not list the other schemas: %s", e)
            cursor.close()
            conn.close()
            return in_schemas(found, schema)
        except ImportError:
            return []

    def generate_script(
        self,
        config: dict[str, Any],
        tables: list[str],
        target_schema: str = "landing",
    ) -> str:
        validate_identifier(target_schema, "target schema")

        host = config.get("host", "")
        http_path = config.get("http_path", "")
        catalog = config.get("catalog", "hive_metastore")
        src_schema = config.get("schema", "default")
        validate_identifier(src_schema, "source schema")

        cdc_column = config.get("cdc_column", "")
        if cdc_column:
            validate_identifier(cdc_column, "cdc_column")

        # Access token comes from .env via the connector framework.
        # setup_connector passes ${CONN_NAME_ACCESS_TOKEN} so we extract the env var name.
        token_line = "access_token = " + from_env(config.get("access_token"), "DATABRICKS_ACCESS_TOKEN")

        return f'''\
"""Auto-generated Databricks ingest script.

Loads tables from {comment(catalog)}.{src_schema} into {target_schema}.* via databricks-sql-connector.
Data is fetched as Arrow batches and loaded efficiently into DuckDB.
"""

import os

from havn.connectors.loading import in_schema, sync_tables, with_retries

try:
    from databricks import sql as databricks_sql
except ImportError:
    raise ImportError(
        "databricks-sql-connector is required for this connector. "
        "Install it with: pip install databricks-sql-connector"
    )

{token_line}

server_hostname = {literal(host)}
http_path = {literal(http_path)}
catalog = {literal(catalog)}
src_schema = "{src_schema}"


def _connect():
    return databricks_sql.connect(
        server_hostname=server_hostname,
        http_path=http_path,
        access_token=access_token,
        auth_type="access_token",
        catalog=catalog,
        schema=src_schema,
    )


def _read(table, where):
    """The rows of a table as an Arrow table."""
    cursor = dbx.cursor()
    try:
        cursor.execute({fstring(f"SELECT * FROM {sql_name(catalog, '`')}.", "in_schema(table, src_schema, '`')", "", "where")})
        return cursor.fetchall_arrow()
    finally:
        cursor.close()


# What each table is called here, and in the source
{tables_code(tables)}

dbx = with_retries(_connect)
try:
    sync_tables(db, tables, "{target_schema}", _read, connector="databricks_sync", cdc_column="{cdc_column}", quote="`")
finally:
    dbx.close()
'''

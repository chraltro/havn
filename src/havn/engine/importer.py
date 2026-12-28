"""Data import wizard engine.

Supports importing data from:
- CSV/Parquet/JSON files
- PostgreSQL, MySQL, SQLite connections
- HTTP/API endpoints

Workflow: test connection -> preview data -> land into table.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import duckdb

from havn.engine.csv_reader import csv_problem, csv_reader
from havn.engine.database import ensure_meta_table, log_run
from havn.engine.connector import _sanitize_name
from havn.engine.connector_script import dsn
from havn.engine.secrets import redact
from havn.engine.utils import serialize_value, validate_identifier

logger = logging.getLogger("havn.importer")


def _sql_literal(value: str) -> str:
    """Escape a string for safe single-quoted SQL embedding."""
    return value.replace("'", "''")


def told(e: Exception, params: dict | None = None) -> str:
    """DuckDB's error for the person importing: no password, and none of the SQL havn wrote."""
    message = redact(csv_problem(e), (params or {}).get("password"))
    return re.split(r"\n\s*\nLINE \d+:", message)[0].strip()


def _source(conn: duckdb.DuckDBPyConnection, path: Path) -> str:
    """The table function that reads ``path``. Raises ValueError for a file nothing here reads."""
    ext = path.suffix.lower()
    read = {
        ".csv": "csv",
        ".parquet": "read_parquet('{}')", ".pq": "read_parquet('{}')",
        **dict.fromkeys((".json", ".jsonl", ".ndjson"), "read_json('{}', auto_detect=true)"),
    }.get(ext)
    if read is None:
        if ext in (".xlsx", ".xls"):
            raise ValueError("An Excel file is read by the Spreadsheet connector: Recurring Connector, then Spreadsheet.")
        raise ValueError(f"Unsupported file type: {ext or path.name}")
    if path.stat().st_size == 0:
        raise ValueError(f"{path.name} is empty.")
    if ext == ".csv":
        return csv_reader(conn, str(path))
    return read.replace("{}", _sql_literal(str(path)))


def preview_file(file_path: str, limit: int = 100) -> dict:
    """Preview data from a local file (CSV, Parquet, JSON)."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    conn = duckdb.connect(":memory:")
    try:
        safe_limit = int(limit)
        query = f"SELECT * FROM {_source(conn, path)} LIMIT {safe_limit}"

        result = conn.execute(query)
        columns = [desc[0] for desc in result.description]
        rows = result.fetchall()

        col_types = []
        type_result = conn.execute(
            f"SELECT column_name, column_type FROM (DESCRIBE {query.replace(f' LIMIT {safe_limit}', ' LIMIT 1')})"
        )
        for row in type_result.fetchall():
            col_types.append({"name": row[0], "type": row[1]})

        return {
            "columns": columns,
            "column_types": col_types,
            "rows": [[serialize_value(v) for v in row] for row in rows],
            "total_preview": len(rows),
            "source": file_path,
            "source_type": path.suffix.lower().lstrip("."),
        }
    finally:
        conn.close()


def test_connection(connection_type: str, params: dict) -> dict:
    """Test a database connection and return available tables."""
    conn = duckdb.connect(":memory:")
    try:
        conn_string = _build_connection_string(connection_type, params)
        safe_cs = _sql_literal(conn_string)

        if connection_type == "postgres":
            conn.execute("INSTALL postgres; LOAD postgres;")
            conn.execute(f"ATTACH '{safe_cs}' AS ext_db (TYPE POSTGRES, READ_ONLY)")
        elif connection_type == "mysql":
            conn.execute("INSTALL mysql; LOAD mysql;")
            conn.execute(f"ATTACH '{safe_cs}' AS ext_db (TYPE MYSQL, READ_ONLY)")
        elif connection_type == "sqlite":
            conn.execute("INSTALL sqlite; LOAD sqlite;")
            conn.execute(f"ATTACH '{safe_cs}' AS ext_db (TYPE SQLITE, READ_ONLY)")
        else:
            return {"success": False, "error": f"Unsupported connection type: {connection_type}"}

        # List tables
        tables = conn.execute(
            "SELECT table_schema, table_name FROM information_schema.tables WHERE table_catalog = 'ext_db'"
        ).fetchall()

        return {
            "success": True,
            "tables": [{"schema": t[0], "name": t[1]} for t in tables],
        }
    except Exception as e:
        return {"success": False, "error": told(e, params)}
    finally:
        conn.close()


def import_file(
    db_conn: duckdb.DuckDBPyConnection,
    file_path: str,
    target_schema: str = "landing",
    target_table: str | None = None,
) -> dict:
    """Import a file into the warehouse as a landing table."""
    import time

    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    table_name = target_table or _sanitize_name(path.stem)
    validate_identifier(target_schema, "target_schema")
    validate_identifier(table_name, "target_table")
    full_name = f"{target_schema}.{table_name}"
    quoted_name = f'"{target_schema}"."{table_name}"'

    ensure_meta_table(db_conn)
    db_conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{target_schema}"')

    start = time.perf_counter()

    try:
        db_conn.execute(f"CREATE OR REPLACE TABLE {quoted_name} AS SELECT * FROM {_source(db_conn, path)}")

        row_count = db_conn.execute(f"SELECT COUNT(*) FROM {quoted_name}").fetchone()[0]
        duration_ms = int((time.perf_counter() - start) * 1000)

        log_run(db_conn, "import", full_name, "success", duration_ms, rows_affected=row_count, log_output=path.name)

        return {
            "status": "success",
            "table": full_name,
            "rows": row_count,
            "duration_ms": duration_ms,
        }
    except Exception as e:
        duration_ms = int((time.perf_counter() - start) * 1000)
        error = told(e)
        log_run(db_conn, "import", full_name, "error", duration_ms, error=error, log_output=path.name)
        return {"status": "error", "table": full_name, "error": error}


def import_from_connection(
    db_conn: duckdb.DuckDBPyConnection,
    connection_type: str,
    params: dict,
    source_table: str,
    target_schema: str = "landing",
    target_table: str | None = None,
) -> dict:
    """Import a table from an external database into the warehouse."""
    import time

    table_name = target_table or source_table.split(".")[-1]
    validate_identifier(target_schema, "target_schema")
    validate_identifier(table_name, "target_table")
    full_name = f"{target_schema}.{table_name}"
    quoted_name = f'"{target_schema}"."{table_name}"'
    src_parts = source_table.split(".")
    if not (1 <= len(src_parts) <= 2):
        raise ValueError(f"Invalid source_table: {source_table!r}")
    for part in src_parts:
        validate_identifier(part, "source_table identifier")
    if len(src_parts) == 1:
        safe_source = f'_import_src."{src_parts[0]}"'
    else:
        safe_source = f'_import_src."{src_parts[0]}"."{src_parts[1]}"'

    ensure_meta_table(db_conn)
    db_conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{target_schema}"')

    conn_string = _build_connection_string(connection_type, params)
    safe_cs = _sql_literal(conn_string)
    start = time.perf_counter()

    try:
        if connection_type == "postgres":
            db_conn.execute("INSTALL postgres; LOAD postgres;")
            db_conn.execute(f"ATTACH '{safe_cs}' AS _import_src (TYPE POSTGRES, READ_ONLY)")
        elif connection_type == "mysql":
            db_conn.execute("INSTALL mysql; LOAD mysql;")
            db_conn.execute(f"ATTACH '{safe_cs}' AS _import_src (TYPE MYSQL, READ_ONLY)")
        elif connection_type == "sqlite":
            db_conn.execute("INSTALL sqlite; LOAD sqlite;")
            db_conn.execute(f"ATTACH '{safe_cs}' AS _import_src (TYPE SQLITE, READ_ONLY)")

        db_conn.execute(
            f"CREATE OR REPLACE TABLE {quoted_name} AS "
            f"SELECT * FROM {safe_source}"
        )

        row_count = db_conn.execute(f"SELECT COUNT(*) FROM {quoted_name}").fetchone()[0]
        duration_ms = int((time.perf_counter() - start) * 1000)

        try:
            db_conn.execute("DETACH _import_src")
        except Exception as e:
            logger.debug("Failed to detach import source: %s", e)

        log_run(db_conn, "import", full_name, "success", duration_ms, rows_affected=row_count)

        return {
            "status": "success",
            "table": full_name,
            "rows": row_count,
            "duration_ms": duration_ms,
        }
    except Exception as e:
        duration_ms = int((time.perf_counter() - start) * 1000)
        try:
            db_conn.execute("DETACH _import_src")
        except Exception as e2:
            logger.debug("Failed to detach import source: %s", e2)
        error = told(e, params)
        log_run(db_conn, "import", full_name, "error", duration_ms, error=error)
        return {"status": "error", "table": full_name, "error": error}


def _build_connection_string(connection_type: str, params: dict) -> str:
    """Build a connection string from type and params."""
    if connection_type == "postgres":
        host = params.get("host", "localhost")
        port = params.get("port", 5432)
        database = params.get("database", "postgres")
        user = params.get("user", "postgres")
        password = params.get("password", "")
        return dsn("'", host=host, port=port, dbname=database, user=user, password=password)
    elif connection_type == "mysql":
        host = params.get("host", "localhost")
        port = params.get("port", 3306)
        database = params.get("database", "")
        user = params.get("user", "root")
        password = params.get("password", "")
        return dsn('"', host=host, port=port, database=database, user=user, password=password)
    elif connection_type == "sqlite":
        return params.get("path", params.get("database", ""))
    return ""

"""Removing one table or view by hand, and what somebody should know first."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from havn.engine.ingest_sources import script_tables
from havn.engine.utils import validate_identifier

#: havn's own, and what the database keeps about itself.
_NOT_THESE = frozenset({"_havn", "information_schema", "pg_catalog"})


def about(conn: Any, project_dir: Path, config: Any, schema: str, table: str) -> dict:
    """What goes if ``schema.table`` is dropped. Raises ``LookupError`` when it is not there, ``ValueError`` when it may not go."""
    from havn.engine.transform.discovery import discover_all_models

    validate_identifier(schema, "schema")
    validate_identifier(table, "table")
    if schema.lower() in _NOT_THESE or table.lower().startswith("ducklake_"):
        raise ValueError(f"{schema}.{table} belongs to havn or the database and cannot be dropped")
    row = conn.execute(
        "SELECT table_schema, table_name, table_type FROM information_schema.tables WHERE table_catalog = current_database() "
        "AND lower(table_schema) = lower(?) AND lower(table_name) = lower(?)", [schema, table],
    ).fetchone()
    if row is None:
        raise LookupError(f"There is no table {schema}.{table}")
    name = f"{row[0]}.{row[1]}"
    models = {m.full_name.lower(): m for m in discover_all_models(project_dir, config)}
    built = models.get(name.lower())
    return {
        "schema": row[0],
        "name": row[1],
        "is_view": row[2] == "VIEW",
        "built_by": str(built.path.relative_to(project_dir).as_posix()) if built else None,
        # What a new build cannot give back: rows from earlier runs.
        "keeps_history": bool(built) and built.materialized in ("incremental", "snapshot", "microbatch"),
        "loaded_by": sorted(s for s, tables in script_tables(project_dir).items() if name.lower() in tables),
        "read_by": sorted(m.full_name for m in models.values() if name.lower() in {d.lower() for d in m.depends_on}),
    }


def drop(conn: Any, found: dict) -> None:
    """Drop what :func:`.row_details` found."""
    conn.execute(f'DROP {"VIEW" if found["is_view"] else "TABLE"} "{found["schema"]}"."{found["name"]}"')

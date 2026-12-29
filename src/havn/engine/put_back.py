"""Go back to a backup beside a running server: the tables as they were, the people and their work as they are.

A backup is the whole warehouse, and the warehouse also holds who may sign in,
the masks, and what people made since. Putting the file back as it is would
let in somebody who was taken away, open a column that was closed, and lose
last night's dashboard. So what says something about the tables comes from the
backup, and everything else is carried over from the warehouse of today. A mask
of the backup on a column that is gone today comes back with the column.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

from havn.engine.backup import create_backup, restore_backup
from havn.engine.database import connect

#: The parts of ``_havn`` that describe the tables: what they were built from, how far they were
#: loaded, and what the checks found in them. A new table that is not here is carried over.
WITH_THE_TABLES = frozenset({
    "model_state", "model_columns", "model_lineage", "model_profiles", "model_blocked",
    "assertion_results", "contract_results", "source_freshness",
    "batch_state", "cdc_state", "live_sources", "live_state", "live_consumed", "live_advances",
    # The copies of a locked month are tables of their own.
    "locked_models", "locked_months",
    # Both sides are at the same version when they meet.
    "schema_migrations",
})
#: Answers that were kept to be quick. They are of other numbers.
EMPTIED = frozenset({"dashboard_cache"})


def put_back(project_dir: Path, db_path: Path, backup_path: Path, *, note: str = "") -> dict[str, Any]:
    """Put a backup in the place of the warehouse, which nothing may have open.

    The warehouse as it is now is backed up first, and named in ``kept``.
    Until the last step, a rename, nothing is changed.

    Raises:
        BackupError: the backup or the copy of today is no good. Nothing was changed.
    """
    kept = create_backup(project_dir, db_path, note=note) if db_path.exists() else None

    def with_the_people(tmp: Path) -> None:
        if kept is not None:
            _carry_over(db_path, tmp)

    return {**restore_backup(project_dir, db_path, backup_path, prepare=with_the_people), "kept": kept}


def _carry_over(today: Path, old: Path) -> None:
    """Fill ``old`` with everything in ``today``'s ``_havn`` that is not about the tables."""
    conn = connect(old)  # brings its metadata up to this version
    try:
        conn.execute("ATTACH '{}' AS today (READ_ONLY)".format(str(today).replace("'", "''")))
        here, there = _metadata(conn, None), _metadata(conn, "today")
        _keep_closed(conn)
        for table in sorted(there - WITH_THE_TABLES - EMPTIED):
            name = f'"_havn"."{table}"'
            if table in here:
                conn.execute(f"DELETE FROM {name}")
                conn.execute(f"INSERT INTO {name} BY NAME SELECT * FROM today.{name}")
            else:
                conn.execute(f"CREATE TABLE {name} AS SELECT * FROM today.{name}")
        for table in ("masking_policies", "row_policies"):
            conn.execute(f'INSERT INTO "_havn"."{table}" BY NAME SELECT * FROM kept_{table}')
        for table in EMPTIED & here:
            conn.execute(f'DELETE FROM "_havn"."{table}"')
        advance_audit_sequence(conn)
        conn.execute("DETACH today")
        conn.execute("CHECKPOINT")
    finally:
        conn.close()


def _keep_closed(conn: duckdb.DuckDBPyConnection) -> None:
    """Set aside the backup's masks and row policies on what is not there today, such as a column renamed since.

    Today's rules name the new column, and the one with the old name comes back with the table.
    """
    of_today = "SELECT 1 FROM duckdb_columns() c WHERE c.database_name = 'today' AND lower(c.schema_name) = lower(p.schema_name) AND lower(c.table_name) = lower(p.table_name)"
    for table, gone in (("masking_policies", f"{of_today} AND lower(c.column_name) = lower(p.column_name)"),
                        ("row_policies", of_today)):
        conn.execute(f"CREATE TEMP TABLE kept_{table} AS SELECT * REPLACE (gen_random_uuid()::VARCHAR AS id) "
                     f'FROM "_havn"."{table}" p WHERE NOT EXISTS ({gone})')


def _metadata(conn: duckdb.DuckDBPyConnection, database: str | None) -> set[str]:
    return {r[0] for r in conn.execute(
        "SELECT table_name FROM duckdb_tables() WHERE database_name = coalesce(?, current_database()) AND schema_name = '_havn'",
        [database]).fetchall()}


def advance_audit_sequence(conn: duckdb.DuckDBPyConnection) -> None:
    """Move ``_havn.audit_log_seq`` past the highest copied id.

    DuckDB 1.x has neither ``setval`` nor ``ALTER SEQUENCE ... RESTART``, and a
    sequence a column default uses cannot be replaced, so values are drawn
    until it is past the maximum (about 30 ms per million).
    """
    top = conn.execute('SELECT max(id) FROM "_havn"."audit_log"').fetchall()[0][0]
    if top is None:
        return
    current = conn.execute("SELECT nextval('_havn.audit_log_seq')").fetchall()[0][0]
    if current < top:
        conn.execute(
            f"SELECT max(nextval('_havn.audit_log_seq')) FROM range({int(top) - int(current)})"
        ).fetchall()

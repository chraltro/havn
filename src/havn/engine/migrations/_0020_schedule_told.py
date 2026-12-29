"""Migration 20: which runs that did not start somebody has been told about.

``_havn.schedule_history`` gets ``told_at`` (:mod:`havn.engine.late_runs`).
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    if "told_at" not in existing_columns(conn).get("schedule_history", {"told_at"}):
        conn.execute("ALTER TABLE _havn.schedule_history ADD COLUMN told_at TIMESTAMP")

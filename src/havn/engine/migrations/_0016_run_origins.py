"""Migration 16: what started a run.

``_havn.runs`` has one row for each run: the job or stream it was, whether a
person, a schedule or something else started it, and when it was planned
(:mod:`havn.engine.run_origin`). Runs from before have none. No key and no
defaults, so the same table works on DuckLake.
"""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS _havn.runs (id VARCHAR NOT NULL, kind VARCHAR NOT NULL, name VARCHAR, "
        "trigger VARCHAR NOT NULL, started_by VARCHAR, planned_for TIMESTAMP, started_at TIMESTAMP)"
    )

"""Migration 22: how long a run took, from its start to its end.

``_havn.runs`` gets ``duration_ms``, so that every page and the terminal say
the same (:func:`havn.engine.run_origin.with_origins`). The steps in
``_havn.run_log`` leave out what comes before and between them.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    if "duration_ms" not in existing_columns(conn).get("runs", {"duration_ms"}):
        conn.execute("ALTER TABLE _havn.runs ADD COLUMN duration_ms BIGINT")

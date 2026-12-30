"""Migration 25: when a table that is loaded by key was last compared with its source.

``_havn.cdc_state`` gets ``compared_at``. It is empty for a table that was
loaded another way before, so its next load fetches everything.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    if "compared_at" not in existing_columns(conn).get("cdc_state", {"compared_at"}):
        conn.execute("ALTER TABLE _havn.cdc_state ADD COLUMN compared_at TIMESTAMP")

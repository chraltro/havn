"""Migration 30: the row as it was when somebody judged it, to say what it was when it is gone from its list."""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute("ALTER TABLE _havn.judgements ADD COLUMN IF NOT EXISTS row_then VARCHAR")

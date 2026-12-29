"""Migration 13: which months are locked, and which models have their rows kept (:mod:`havn.engine.locked_months`)."""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS _havn.locked_months (until DATE, locked_by VARCHAR, "
        "locked_at TIMESTAMP DEFAULT current_timestamp)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS _havn.locked_models (relation VARCHAR, copy VARCHAR, time_column VARCHAR, "
        "until DATE, content_hash VARCHAR, unit VARCHAR)")

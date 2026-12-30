"""Migration 24: ``dashboard_steps``, what has been done to each dashboard and can be taken back (:mod:`havn.engine.dashboards.history`)."""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS _havn.dashboard_steps (dashboard_id VARCHAR, seq BIGINT, rev BIGINT, undone BOOLEAN, "
        "who VARCHAR, page VARCHAR, made_at TIMESTAMP DEFAULT current_timestamp, step VARCHAR)")

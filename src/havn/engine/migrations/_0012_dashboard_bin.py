"""Migration 12: ``dashboard_bin``, where a deleted dashboard lies for 30 days (:mod:`havn.engine.dashboards.bin`)."""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS _havn.dashboard_bin (id VARCHAR, name VARCHAR, content VARCHAR, deleted_by VARCHAR, "
        "deleted_at TIMESTAMP DEFAULT current_timestamp)")

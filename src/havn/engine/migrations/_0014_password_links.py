"""Migration 14: links that let somebody choose a new password, once (:mod:`havn.together.password_links`)."""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS _havn.password_links (key_hash VARCHAR, username VARCHAR, "
        "made_by VARCHAR, expires_at TIMESTAMP)")

"""Migration 17: the numbers of an answer as each person last saw them (:mod:`havn.engine.wizard.saved.moved_since`)."""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS _havn.numbers_seen (username VARCHAR NOT NULL, slug VARCHAR NOT NULL, numbers VARCHAR, "
        "seen_at TIMESTAMP, before VARCHAR, before_at TIMESTAMP, moved_at TIMESTAMP)"
    )

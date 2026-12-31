"""Migration 26: what people said about the rows a model lists for them (``engine/judgements.py``)."""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS _havn.judgements (
            model_path  VARCHAR NOT NULL,
            flag        VARCHAR NOT NULL,
            held        VARCHAR NOT NULL,
            answer      VARCHAR NOT NULL,
            reason      VARCHAR,
            decided_by  VARCHAR,
            decided_at  TIMESTAMP NOT NULL
        )
        """
    )

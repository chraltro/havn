"""Migration 27: what the language model says of rows that wait for a person (``engine/wizard/row_advice.py``)."""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS _havn.row_advice (
            model_path  VARCHAR NOT NULL,
            flag        VARCHAR NOT NULL,
            held        VARCHAR NOT NULL,
            answer      VARCHAR NOT NULL,
            said        VARCHAR NOT NULL,
            given_by    VARCHAR,
            given_at    TIMESTAMP NOT NULL
        )
        """
    )

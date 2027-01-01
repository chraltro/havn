"""Migration 32: what somebody has added to the cash flow that is not in the books (:mod:`havn.engine.cashflow.own`)."""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS _havn.cash_lines ("
        "id VARCHAR NOT NULL, day DATE NOT NULL, amount BIGINT NOT NULL, text VARCHAR NOT NULL, "
        "created_by VARCHAR, created_at TIMESTAMP)"
    )

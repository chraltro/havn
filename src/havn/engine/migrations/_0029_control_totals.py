"""Migration 29: what a source itself says its totals are (``engine/control_totals.py``).

What was loaded is held against them.
"""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS _havn.control_runs (
            table_name   VARCHAR NOT NULL,
            source       VARCHAR NOT NULL,
            first_day    DATE NOT NULL,
            end_day      DATE NOT NULL,
            columns      VARCHAR NOT NULL,
            fingerprint  VARCHAR NOT NULL,
            problem      VARCHAR,
            checked_at   TIMESTAMP NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS _havn.control_totals (
            table_name   VARCHAR NOT NULL,
            period       DATE NOT NULL,
            key          VARCHAR NOT NULL,
            name         VARCHAR,
            stated       DECIMAL(24, 2) NOT NULL,
            loaded       DECIMAL(24, 2) NOT NULL
        )
        """
    )

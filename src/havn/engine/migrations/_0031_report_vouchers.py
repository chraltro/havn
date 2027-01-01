"""Migration 31: the vouchers each figure in a prepared report was made of.

They are held against those of today when a figure is another than it was
(:mod:`havn.engine.wizard.meetings.behind_then`).
"""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS _havn.meeting_report_vouchers ("
        "report_id VARCHAR NOT NULL, version INTEGER NOT NULL, slug VARCHAR NOT NULL, made_of VARCHAR NOT NULL)"
    )

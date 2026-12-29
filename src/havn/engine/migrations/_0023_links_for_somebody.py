"""Migration 23: who a link is for, and a link whose numbers stay as they were.

``sent_to`` is what the sender calls the one who gets the link. ``frozen_page``
holds what a link to an answer or a dashboard showed when it was made, by
language, when the sender chose that the numbers should not change. Links from
before have neither.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    has = existing_columns(conn)
    for table, column, kind in (("dashboard_shares", "sent_to", "VARCHAR"), ("dashboard_shares", "frozen_page", "JSON"),
                                ("meeting_report_links", "sent_to", "VARCHAR")):
        if column not in has.get(table, {column}):
            conn.execute(f"ALTER TABLE _havn.{table} ADD COLUMN {column} {kind}")

"""Migration 11: a link to a saved answer, and whether a link shows the hidden names.

``dashboard_shares.answer`` is the slug of a saved answer, in a link that is not
to a dashboard. ``names`` says that the sender chose to show what the simple
view shows people (:mod:`havn.together.link_pages`). In ``meeting_report_links``
it is NULL for a link made before this, which goes on masking the names in the
words of the report as well.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    have = existing_columns(conn)
    for table, column, kind in (("dashboard_shares", "answer", "VARCHAR"), ("dashboard_shares", "names", "BOOLEAN"),
                                ("meeting_report_links", "names", "BOOLEAN")):
        if column not in have.get(table, set()):
            conn.execute(f"ALTER TABLE _havn.{table} ADD COLUMN {column} {kind}")

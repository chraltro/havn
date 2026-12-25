"""Migration 5: what a dashboard widget shows, besides SQL of its own.

``source`` is ``sql`` (the saved ``sql_query``, as every widget was before),
``answer`` (a saved answer of the simple view; ``source_ref`` is its slug) or
``metric`` (a semantic-layer metric; ``source_ref`` is its name). NULL in a
row written before this migration means ``sql``.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns

COLUMNS = ("source VARCHAR DEFAULT 'sql'", "source_ref VARCHAR")


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    have = existing_columns(conn).get("dashboard_widgets", set())
    for definition in COLUMNS:
        if definition.split()[0] not in have:
            conn.execute(f"ALTER TABLE _havn.dashboard_widgets ADD COLUMN {definition}")

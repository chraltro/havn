"""Migration 18: the sums and averages of a build.

``_havn.profile_history`` keeps ``number_totals`` for each build, so that the
watch on strange numbers can compare them (:mod:`havn.engine.anomaly`). Builds
from before have none.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    if "number_totals" not in existing_columns(conn).get("profile_history", {"number_totals"}):
        conn.execute("ALTER TABLE _havn.profile_history ADD COLUMN number_totals JSON")

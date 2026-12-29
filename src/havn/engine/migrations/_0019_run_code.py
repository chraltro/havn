"""Migration 19: which code a run was made from.

``_havn.runs`` keeps ``code`` when that is worth telling: the main branch
beside a folder that stands on another, or a folder with files that are not
committed (:mod:`havn.engine.main_code`). Runs from before have none.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    if "code" not in existing_columns(conn).get("runs", {"code"}):
        conn.execute("ALTER TABLE _havn.runs ADD COLUMN code VARCHAR")

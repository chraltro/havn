"""Migration 9: models that builds leave alone.

``held_models`` lists tables that were put back to an earlier state and must
not be written over until somebody releases them (:mod:`havn.engine.holds`).
"""

from __future__ import annotations

import duckdb


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    key = "" if ctx.is_lake else " PRIMARY KEY"
    conn.execute(
        f"CREATE TABLE IF NOT EXISTS _havn.held_models (model_path VARCHAR{key}, held_at TIMESTAMP, held_by VARCHAR, reason VARCHAR)"
    )

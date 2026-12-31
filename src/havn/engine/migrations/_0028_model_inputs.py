"""Migration 28: what each table was built from (``engine/transform/inputs.py``), and why a model was built."""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS _havn.model_inputs (
            model_path  VARCHAR NOT NULL,
            source      VARCHAR NOT NULL,
            version     VARCHAR NOT NULL
        )
        """
    )
    if "reason" not in existing_columns(conn).get("run_log", {"reason"}):
        conn.execute("ALTER TABLE _havn.run_log ADD COLUMN reason VARCHAR")

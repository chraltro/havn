"""Migration 21: a mask can leave out named people as well as roles, and says who made it.

``_havn.masking_policies`` gets ``exempted_users`` and ``created_by``, as ``_havn.row_policies`` has
(:mod:`havn.engine.masking`).
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    new = {"exempted_users": "JSON", "created_by": "VARCHAR"}
    have = existing_columns(conn).get("masking_policies", set(new))
    for name, kind in new.items():
        if name not in have:
            conn.execute(f"ALTER TABLE _havn.masking_policies ADD COLUMN {name} {kind}")

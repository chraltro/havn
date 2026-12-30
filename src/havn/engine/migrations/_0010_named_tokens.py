"""Migration 10: tokens that people make themselves.

A token somebody made for a program has a ``name``, and an ``id`` to withdraw
it by. A session from signing in has neither (:mod:`havn.together.auth`).
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    present = existing_columns(conn).get("tokens", set())
    for column in ("id", "name"):
        if column not in present:
            conn.execute(f"ALTER TABLE _havn.tokens ADD COLUMN {column} VARCHAR")

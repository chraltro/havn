"""Which of the models havn has written down still exist.

The metadata tables keep a row for every model ever built. After its file was
deleted a model was still counted, and called fresh.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import duckdb


def tables_in(conn: duckdb.DuckDBPyConnection) -> set[str]:
    """Every table and view of the warehouse, as ``schema.name`` in lower case."""
    return {
        f"{schema}.{name}".lower() for schema, name in conn.execute(
            "SELECT table_schema, table_name FROM information_schema.tables WHERE table_catalog = current_database()"
        ).fetchall()
    }


def presence(conn: duckdb.DuckDBPyConnection, project_dir: Path, names: Iterable[str]) -> dict[str, str]:
    """What each of ``names`` is now: ``model``, ``seed``, or ``gone``.

    ``gone`` has no file any more and its table is still there. A name with
    neither is left out.
    """
    from havn.engine.seeds import discover_seeds

    from .discovery import discover_all_models

    models = {m.full_name for m in discover_all_models(project_dir)}
    seeds = {s["full_name"] for s in discover_seeds(project_dir / "seeds")}
    tables = tables_in(conn)
    out = {}
    for name in names:
        if name in models:
            out[name] = "model"
        elif name in seeds:
            out[name] = "seed"
        elif name.lower() in tables:
            out[name] = "gone"
    return out

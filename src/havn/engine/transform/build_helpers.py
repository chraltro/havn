"""Helpers every materialization shares: transactions, catalog columns, the SQL to build from."""

from __future__ import annotations

import logging
from typing import Callable

import duckdb

from .models import SQLModel

logger = logging.getLogger("havn.transform")


def _begin_transaction(conn: duckdb.DuckDBPyConnection) -> bool:
    """Open a transaction on ``conn``, returning True when we opened it.

    DuckDB refuses a nested ``BEGIN TRANSACTION``. Connections are shared with
    the parallel runner (one connection per worker) and with the DuckLake
    ``_update_state`` path, which opens its own transaction, so an outer
    transaction may already be active. In that case we join it instead of
    starting a second one, and the caller must not commit or roll back work
    that it does not own.

    The check runs before any BEGIN is sent: DuckDB answers a nested BEGIN
    with an error that also aborts the outer transaction, so "try BEGIN and
    join on failure" left the outer one unusable.
    """
    from havn.engine.utils import begin_transaction

    owns = begin_transaction(conn)
    if not owns:
        logger.debug("Transaction already active, joining the outer one")
    return owns


def _table_columns(
    conn: duckdb.DuckDBPyConnection, schema: str, name: str
) -> list[tuple[str, str]]:
    """``(name, type)`` for a catalog table, in ordinal order."""
    return [
        (str(r[0]), str(r[1]))
        for r in conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_catalog = current_database() "
            "AND table_schema = ? AND table_name = ? ORDER BY ordinal_position",
            [schema, name],
        ).fetchall()
    ]


def _temp_columns(
    conn: duckdb.DuckDBPyConnection, name: str
) -> list[tuple[str, str]]:
    """``(name, type)`` for a TEMP table, isolated from same-named catalog tables."""
    return [
        (str(r[0]), str(r[1]))
        for r in conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_name = ? AND table_catalog = 'temp' "
            "ORDER BY ordinal_position",
            [name],
        ).fetchall()
    ]


def resolve_query(
    model: SQLModel,
    model_map: dict[str, SQLModel] | None,
    query_rewriter: Callable[[str], str] | None = None,
) -> str:
    """The SQL to build ``model`` from, with ephemeral upstreams inlined.

    Without a ``model_map`` there is nothing to resolve against, so the model's
    own query is returned and a project with no ephemeral models never pays for
    a sqlglot round trip.

    ``query_rewriter`` is the run's last word on the SQL, applied after
    inlining so that an inlined ephemeral upstream has already stopped being a
    table reference. A deferred run builds one (see :mod:`havn.engine.defer`)
    and hands it down from ``run_transform``. It is an argument and nothing
    else: there is no process-wide slot to fall back on, because two transform
    runs can be in flight at once and a run that did not ask to defer must
    never have another run's redirects applied to its models.
    """
    if not model_map:
        query = model.query
    else:
        from .inline import inline_ephemeral

        query = inline_ephemeral(model, model_map)

    return query_rewriter(query) if query_rewriter is not None else query


def _drop_conflicting(
    conn: duckdb.DuckDBPyConnection,
    schema: str,
    name: str,
    target_type: str,
) -> None:
    """Drop an existing object if it conflicts with the desired materialization type.

    Scoped to the current database: ``information_schema`` spans every
    attached one, and a deferred run has another warehouse attached. Without
    the filter this saw the defer target's copy of the model and tried to drop
    it locally, where it does not exist.
    """
    row = conn.execute(
        "SELECT table_type FROM information_schema.tables "
        "WHERE table_catalog = current_database() "
        "AND table_schema = ? AND table_name = ?",
        [schema, name],
    ).fetchone()
    if not row:
        return
    existing = row[0]  # 'BASE TABLE' or 'VIEW'
    full_name = f"{schema}.{name}"
    if target_type == "ephemeral":
        # The model used to be materialized and is now inlined into its
        # consumers. Whatever sits at schema.name is an orphan: nothing will
        # refresh it again, and leaving it would let a stale copy answer
        # queries that look like they hit the model.
        conn.execute(
            f"DROP VIEW {full_name}" if existing == "VIEW" else f"DROP TABLE {full_name}"
        )
    elif target_type == "view" and existing == "BASE TABLE":
        conn.execute(f"DROP TABLE {full_name}")
    elif target_type in ("table", "incremental", "snapshot") and existing == "VIEW":
        conn.execute(f"DROP VIEW {full_name}")

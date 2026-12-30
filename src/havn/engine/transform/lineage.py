"""Column lineage of a model, and what a change to a model or column reaches."""

from __future__ import annotations

import logging

import duckdb

from havn.engine.sql_analysis import (
    extract_column_lineage as _extract_column_lineage_impl,
)
from havn.engine.sql_analysis import (
    extract_column_references,
    fetch_column_catalog,
)

from .models import SQLModel

logger = logging.getLogger("havn.transform")


def extract_column_lineage(
    model: SQLModel,
    conn: duckdb.DuckDBPyConnection | None = None,
    column_catalog: dict[str, list[str]] | None = None,
) -> dict[str, list[dict[str, str]]]:
    """Extract column-level lineage from a SQL model using sqlglot AST parsing.

    Returns a mapping of output_column -> list of {source_table, source_column}.
    Delegates to the shared sql_analysis module for AST-based lineage tracing.

    Tracing several models in one pass? Call
    :func:`havn.engine.sql_analysis.fetch_column_catalog` once and pass the
    result as ``column_catalog`` so the catalog is not re-read per model.

    A Python model has no SQL to trace and returns ``{}``: which input column
    a function's output came from is not knowable without running it.
    """
    if model.is_python:
        return {}
    return _extract_column_lineage_impl(
        query=model.query,
        depends_on=model.depends_on,
        conn=conn,
        column_catalog=column_catalog,
        ast=model.ast,
    )


def impact_analysis(
    models: list[SQLModel],
    target: str,
    column: str | None = None,
    conn: duckdb.DuckDBPyConnection | None = None,
) -> dict:
    """Analyze downstream impact of changing a model or column.

    Args:
        models: All discovered models
        target: Model name (e.g. "silver.customers")
        column: Optional column name to trace
        conn: Optional connection for column-level lineage resolution

    Returns:
        Dict with downstream_models, affected_columns, impact_chain.

    Each entry in ``affected_columns`` carries ``model``, ``column`` and
    ``clause``. A projection hit comes from column lineage and names the
    downstream *output* column, with ``clause`` set to ``select``. A hit in
    any other clause comes from the reference index and names the upstream
    column as it is written, because a filter, a join predicate, a GROUP BY
    or an ORDER BY produces no output column of its own. Without the second
    kind, a downstream model that only filters on the column looked
    unaffected.
    """
    model_map = {m.full_name: m for m in models}

    # Build reverse dependency graph: model -> list of models that depend on it
    reverse_deps: dict[str, list[str]] = {}
    for m in models:
        for dep in m.depends_on:
            reverse_deps.setdefault(dep, []).append(m.full_name)

    # BFS to find all downstream models
    downstream: list[str] = []
    visited: set[str] = set()
    queue = [target]

    while queue:
        current = queue.pop(0)
        for child in reverse_deps.get(current, []):
            if child not in visited:
                visited.add(child)
                downstream.append(child)
                queue.append(child)

    # Build impact chain (model -> its direct dependents)
    impact_chain: dict[str, list[str]] = {}
    chain_visited: set[str] = set()
    chain_queue = [target]
    while chain_queue:
        current = chain_queue.pop(0)
        if current in chain_visited:
            continue
        chain_visited.add(current)
        children = reverse_deps.get(current, [])
        if children:
            impact_chain[current] = children
            chain_queue.extend(children)

    result: dict = {
        "target": target,
        "downstream_models": downstream,
        "impact_chain": impact_chain,
    }

    # Column-level impact if a column is specified
    if column and conn:
        affected_columns: list[dict[str, str]] = []
        # One catalog read for the whole downstream set, not one per model.
        catalog = fetch_column_catalog(conn)
        # The reference index attributes an unqualified column by name, so it
        # wants the column sets the catalog already gave us. Types play no
        # part in that decision, hence the empty type strings.
        reference_schema = {
            table: [(col, "") for col in cols] for table, cols in catalog.items()
        }
        target_key = target.lower()
        column_key = column.lower()
        for ds_name in downstream:
            ds_model = model_map.get(ds_name)
            if not ds_model:
                continue
            if ds_model.is_python:
                # Column use inside a function cannot be traced statically.
                # A Python consumer of the target is reported as possibly
                # affected rather than silently left out.
                if any(d.lower() == target_key for d in ds_model.depends_on):
                    affected_columns.append({
                        "model": ds_name, "column": column, "clause": "python",
                    })
                continue
            lineage = extract_column_lineage(ds_model, conn, column_catalog=catalog)
            for out_col, sources in lineage.items():
                for src in sources:
                    if src["source_table"] == target and src["source_column"] == column:
                        affected_columns.append({
                            "model": ds_name,
                            "column": out_col,
                            "clause": "select",
                        })
            affected_columns.extend(
                _non_projection_hits(ds_model, ds_name, target_key, column_key, reference_schema)
            )
        result["column"] = column
        result["affected_columns"] = affected_columns

    return result


def _non_projection_hits(
    model: SQLModel,
    model_name: str,
    target: str,
    column: str,
    reference_schema: dict[str, list[tuple[str, str]]],
) -> list[dict[str, str]]:
    """Mentions of ``target.column`` in ``model`` outside the SELECT list.

    The SELECT list is left to column lineage, which knows the output column
    name a projection lands in; repeating it here would report the same hit
    twice under two names. Everything else -- WHERE, JOIN ... ON, GROUP BY,
    HAVING, QUALIFY, ORDER BY, a window's own PARTITION BY -- has no output
    column, so the upstream column name is what the hit carries. One hit per
    clause per model: a predicate that names the column three times is still
    one reason the model is affected.
    """
    try:
        references = extract_column_references(
            model.query,
            model.depends_on,
            reference_schema,
            ast=getattr(model, "ast", None),
        )
    except Exception as e:  # pragma: no cover - defensive
        logger.debug("Could not index column references for %s: %s", model_name, e)
        return []

    hits: list[dict[str, str]] = []
    seen: set[str] = set()
    for ref in references:
        if ref.clause == "select":
            continue
        if ref.table != target or ref.column != column:
            continue
        if ref.clause in seen:
            continue
        seen.add(ref.clause)
        hits.append({"model": model_name, "column": column, "clause": ref.clause})
    return hits

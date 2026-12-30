"""Parsing SQL, and the tables a query reads."""

from __future__ import annotations

import logging
import re
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp

logger = logging.getLogger("havn.sql_analysis")


# Schemas that are never real upstream dependencies
SKIP_SCHEMAS = frozenset({"information_schema", "_havn", "pg_catalog", "sys"})


# --- AST-based table reference extraction ---


def parse_sql(sql: str) -> exp.Expression | None:
    """Parse ``sql`` with the DuckDB dialect, returning None when it will not parse.

    The single place that decides which sqlglot failures count as "this is not
    parseable SQL". Callers that need the message use
    :func:`parse_sql_with_error`.
    """
    return parse_sql_with_error(sql)[0]


def parse_sql_with_error(sql: str) -> tuple[exp.Expression | None, str]:
    """Like :func:`parse_sql`, but also returns the failure message (or "")."""
    try:
        return sqlglot.parse_one(sql, read="duckdb"), ""
    except sqlglot.errors.SqlglotError as e:
        return None, str(e)


def extract_table_refs(
    sql: str,
    *,
    exclude: str | None = None,
    ast: exp.Expression | None = None,
) -> list[str]:
    """Extract schema-qualified table references from SQL using sqlglot AST.

    Correctly handles CTEs, subqueries, UNION ALL, aliased subqueries,
    and complex expressions that regex-based parsing misses.

    Args:
        sql: The SQL query to analyze (config comments should be stripped first).
        exclude: A ``schema.table`` name to exclude (e.g. the model's own name).
        ast: Pre-parsed AST for ``sql``, when the caller already has one.
            Callers holding only SQL text can leave this out and the text is
            parsed here as before.

    Returns:
        Sorted list of unique ``schema.table`` references.
    """
    parsed = ast if ast is not None else parse_sql(sql)
    if parsed is None:
        return _fallback_extract_table_refs(sql, exclude=exclude)

    # Collect CTE names so we can skip them
    cte_names: set[str] = set()
    for cte in parsed.find_all(exp.CTE):
        if cte.alias:
            cte_names.add(cte.alias.lower())

    refs: set[str] = set()
    for table in parsed.find_all(exp.Table):
        schema = (table.db or "").lower()
        name = (table.name or "").lower()

        if not schema or not name:
            continue
        if schema in SKIP_SCHEMAS:
            continue
        # Skip CTE references. A CTE is always referenced *unqualified*, so only
        # an unqualified ref can be one -- and those are already dropped by the
        # `not schema` check above. Matching a qualified ref against cte_names
        # would silently drop a real dependency whenever a CTE happens to share
        # a name with a model or its schema: `WITH orders AS (...) SELECT ...
        # FROM orders o JOIN bronze.orders b` must still depend on
        # bronze.orders. See _is_cte_ref below, which gets this right.
        if not schema and name in cte_names:
            continue

        fqn = f"{schema}.{name}"
        if exclude and fqn == exclude:
            continue
        refs.add(fqn)

    return sorted(refs)


# Regex fallback for when sqlglot cannot parse (e.g. DuckDB-specific syntax)
_SQL_FROM_REF_PATTERN = re.compile(
    r"\b(?:FROM|JOIN)\s+([a-zA-Z_]\w*)\.([a-zA-Z_]\w*)\b",
    re.IGNORECASE,
)


def _fallback_extract_table_refs(
    sql: str,
    *,
    exclude: str | None = None,
) -> list[str]:
    """Regex fallback for extracting table refs when sqlglot fails."""
    clean = re.sub(r"--[^\n]*", "", sql)
    refs: set[str] = set()
    for match in _SQL_FROM_REF_PATTERN.finditer(clean):
        schema, table = match.group(1).lower(), match.group(2).lower()
        if schema in SKIP_SCHEMAS:
            continue
        fqn = f"{schema}.{table}"
        if exclude and fqn == exclude:
            continue
        refs.add(fqn)
    return sorted(refs)


# --- Column-level lineage ---


def fetch_column_catalog(conn: Any) -> dict[str, list[str]]:
    """Read every column in the catalog in one query.

    Returns ``{"schema.table": [column, ...]}`` with the columns in
    ordinal position, which is what ``SELECT *`` expansion needs.

    One scan of ``information_schema.columns`` costs about the same as a
    single filtered one, so callers that resolve more than one table (a
    full-project lineage pass, impact analysis, validation) should fetch
    once here and pass the result down rather than querying per table.
    """
    catalog: dict[str, list[str]] = {}
    try:
        rows = conn.execute(
            "SELECT table_schema || '.' || table_name, column_name "
            "FROM information_schema.columns "
            "WHERE table_catalog = current_database() "
            "ORDER BY table_schema, table_name, ordinal_position"
        ).fetchall()
    except duckdb.Error as e:
        logger.debug("Could not read the column catalog: %s", e)
        return catalog
    for table_fqn, col_name in rows:
        catalog.setdefault(table_fqn.lower(), []).append(col_name)
    return catalog

"""Column lineage: which source columns each output column of a query comes from."""

from __future__ import annotations

import functools
import logging
from typing import Any

import sqlglot
from sqlglot import exp

from .refs import SKIP_SCHEMAS, fetch_column_catalog, parse_sql

logger = logging.getLogger("havn.sql_analysis")


def extract_column_lineage(
    query: str,
    depends_on: list[str] | None = None,
    conn: Any | None = None,
    column_catalog: dict[str, list[str]] | None = None,
    ast: exp.Expression | None = None,
    schema: dict[str, list[tuple[str, str]]] | None = None,
) -> dict[str, list[dict[str, str]]]:
    """Extract column-level lineage from SQL.

    The tracing itself is ``sqlglot.lineage`` over a scope built from
    ``sqlglot.optimizer.qualify``, fed with whatever column schema we can get
    hold of. That is what resolves the constructs a hand-rolled walker keeps
    getting wrong: a subquery in ``FROM`` (the subquery's alias is not a
    source table), every branch of a ``UNION``, a ``LATERAL``, and stars with
    ``EXCLUDE`` or ``REPLACE``. A statement-level ``PIVOT`` / ``UNPIVOT`` is
    not a ``SELECT`` at all and is handled separately, from the pivoted
    columns.

    Args:
        query: The SQL query to analyze (config comments should be stripped).
        depends_on: List of upstream ``schema.table`` dependencies.
        conn: Optional DuckDB connection. Used to read the column catalog when
            one was not supplied, and to enumerate the output columns of a
            ``PIVOT`` or ``COLUMNS('regex')``, which only the database knows.
        column_catalog: Pre-fetched ``{"schema.table": [column, ...]}`` map,
            as returned by :func:`fetch_column_catalog`. Supply it when
            tracing many models so the catalog is read once for the whole
            pass instead of once per model.
        ast: Pre-parsed AST for ``query``, when the caller already has one.
            It is never mutated: qualification runs on a copy.
        schema: Inferred schemas, ``{"schema.table": [(column, type), ...]}``,
            for tables a bind pass knows about but the catalog does not (an
            upstream that has never been built). Takes precedence over
            ``column_catalog`` for any table present in both.

    Returns:
        Mapping of output_column -> list of {source_table, source_column}.
        A source that could not be resolved to a real column (an unexpandable
        star) carries ``"resolved": False`` and a ``source_column`` of ``*``.
    """
    depends_on = depends_on or []

    parsed = ast if ast is not None else parse_sql(query)
    if parsed is None:
        return {}

    catalog = column_catalog
    if catalog is None and conn is not None:
        catalog = fetch_column_catalog(conn)

    mapping = _mapping_schema(parsed, depends_on, catalog, schema)

    # `PIVOT tbl ON ...` as a whole statement parses to exp.Pivot, which has
    # no projections to trace. Never memoized: a pivot's output columns are
    # values in the data, so the answer can change without the SQL or the
    # schema changing.
    if isinstance(parsed, exp.Pivot):
        return _pivot_lineage(parsed, query, mapping, conn)

    memo_key = _memo_key(query, mapping)
    cached = _LINEAGE_MEMO.get(memo_key)
    if cached is not None:
        return _copy_lineage(cached)

    try:
        from sqlglot.optimizer import build_scope, qualify
    except ImportError as e:  # pragma: no cover - sqlglot always ships it
        logger.debug("sqlglot optimizer unavailable: %s", e)
        return {}

    try:
        qualified = qualify.qualify(
            parsed.copy(),
            dialect=_LINEAGE_DIALECT,
            schema=mapping,
            infer_schema=True,
            validate_qualify_columns=False,
            quote_identifiers=False,
            identify=False,
        )
        scope = build_scope(qualified)
    except Exception as e:
        logger.debug("Could not qualify for lineage: %s", e)
        return {}

    if scope is None or not isinstance(scope.expression, exp.Query):
        return {}

    selects = scope.expression.selects
    if not selects:
        return {}

    # `COLUMNS('regex')` picks its columns out of the catalog at bind time;
    # sqlglot leaves it as a single opaque projection. Ask the database.
    if conn is not None and any(sel.find(exp.Columns) for sel in selects):
        described = _describe_lineage(query, conn, qualified, mapping)
        if described is not None:
            return described

    lineage = _trace_selects(scope, selects, qualified)
    _memoize(memo_key, lineage)
    return lineage


@functools.lru_cache(maxsize=1)
def _to_node_memo_kwargs() -> frozenset[str]:
    """Which of ``to_node``'s memo parameters this sqlglot actually accepts.

    ``_cache`` and ``_scope_meta`` are private, optional memoization hooks:
    sqlglot carried them for a few releases and dropped them again in 29.
    They only make a repeated walk cheaper -- lineage is identical without
    them -- so they are passed when present and skipped when not, instead of
    pinning the dependency to the window where they happened to exist.
    """
    import inspect

    from sqlglot.lineage import to_node

    try:
        accepted = set(inspect.signature(to_node).parameters)
    except (TypeError, ValueError):  # pragma: no cover - builtins only
        return frozenset()
    return frozenset({"_cache", "_scope_meta"} & accepted)


def _trace_selects(scope: Any, selects: list[exp.Expression], qualified: exp.Expression):
    """Run sqlglot's lineage walk over every projection of the outer scope."""
    from sqlglot.lineage import to_node

    alias_map = _table_alias_map(qualified)
    cache: dict[tuple, Any] = {}
    scope_meta: dict[int, Any] = {}
    supported = _to_node_memo_kwargs()
    memo_kwargs: dict[str, Any] = {}
    if "_cache" in supported:
        memo_kwargs["_cache"] = cache
    if "_scope_meta" in supported:
        memo_kwargs["_scope_meta"] = scope_meta

    lineage: dict[str, list[dict[str, str]]] = {}
    failures: list[Exception] = []
    for index, select in enumerate(selects):
        name = (select.alias_or_name or "").lower() or f"_col_{index}"
        try:
            # By index, not by name: two projections can share a name
            # (`SELECT *` over a join with a shared key) and both of them
            # have lineage worth keeping.
            node = to_node(
                index,
                scope,
                _LINEAGE_DIALECT,
                # trim_selects exists to give a node a pretty label, and it
                # deep-copies the enclosing SELECT per column to build one.
                # Nothing here reads labels.
                trim_selects=False,
                **memo_kwargs,
            )
        except Exception as e:
            logger.debug("Lineage failed for column %s: %s", name, e)
            failures.append(e)
            sources: list[dict[str, str]] = []
        else:
            sources = _leaf_sources(node, alias_map)
        lineage[_disambiguate(name, lineage)] = sources
    # One column failing is usually an expression sqlglot cannot trace.
    # Every column failing is the tracer itself being broken -- a sqlglot
    # release changing an API this relies on did exactly that, and at debug
    # level it showed only as empty lineage everywhere. Say so once.
    if failures and len(failures) == len(selects):
        logger.warning(
            "Column lineage failed for all %d columns (sqlglot %s): %s",
            len(selects), sqlglot.__version__, failures[0],
        )
    return lineage


def _disambiguate(name: str, taken: dict[str, Any]) -> str:
    """The key DuckDB would give a duplicated output name.

    ``SELECT * FROM a JOIN b`` over a shared key materializes as
    ``customer_id`` and ``customer_id_1``, so those are the keys: they are
    the column names the built model actually has, which is what the UI
    matches against and what a downstream model has to select by.
    """
    if name not in taken:
        return name
    suffix = 1
    while f"{name}_{suffix}" in taken:
        suffix += 1
    return f"{name}_{suffix}"


def _leaf_sources(node: Any, alias_map: dict[str, str]) -> list[dict[str, str]]:
    """The real table columns at the leaves of one lineage graph."""
    sources: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for leaf in node.walk():
        if leaf.downstream:
            continue

        table = ""
        source = leaf.source
        if isinstance(source, exp.Table):
            table = _table_fqn(source)
        else:
            # sqlglot could not attach the column to a source (a LATERAL
            # subquery is its own scope). The qualified alias still names a
            # real table often enough to be worth resolving by hand.
            qualifier, _, _ = leaf.name.rpartition(".")
            table = alias_map.get(_unquote(qualifier), "") if qualifier else ""

        column = _unquote(leaf.name.rpartition(".")[2])
        if not table or not column:
            continue
        if table.split(".", 1)[0] in SKIP_SCHEMAS:
            continue

        key = (table, column)
        if key in seen:
            continue
        seen.add(key)

        entry = {"source_table": table, "source_column": column}
        if column == "*":
            # An unexpandable star: the upstream is right, the column is not
            # known. Consumers that only read source_table/source_column are
            # unaffected; the flag is there for the ones that care.
            entry["resolved"] = False  # type: ignore[assignment]
        sources.append(entry)

    return sources


# --- Memoization ---
#
# Tracing a model costs about a millisecond: qualification and scope
# resolution, where the walker this replaced did a couple of AST scans. The
# result is a pure function of the SQL text and the columns of the tables it
# reads, so a whole-project pass that runs again (every /api/lineage request,
# every impact analysis) pays for nothing it has already worked out. The key
# carries the upstream column lists, so a rebuilt or altered upstream misses.

_LINEAGE_MEMO: dict[tuple, dict[str, list[dict[str, str]]]] = {}
_LINEAGE_MEMO_MAX = 2048


def _memo_key(query: str, mapping: dict[str, dict[str, dict[str, str]]]) -> tuple:
    schema_signature = tuple(
        (f"{db}.{table}", tuple(columns))
        for db in sorted(mapping)
        for table, columns in sorted(mapping[db].items())
    )
    return (query, schema_signature)


def _copy_lineage(
    lineage: dict[str, list[dict[str, str]]],
) -> dict[str, list[dict[str, str]]]:
    """A caller-owned copy, so a consumer mutating its result cannot poison the memo."""
    return {col: [dict(source) for source in sources] for col, sources in lineage.items()}


def _memoize(key: tuple, lineage: dict[str, list[dict[str, str]]]) -> None:
    if len(_LINEAGE_MEMO) >= _LINEAGE_MEMO_MAX:
        for stale in list(_LINEAGE_MEMO)[: _LINEAGE_MEMO_MAX // 2]:
            del _LINEAGE_MEMO[stale]
    _LINEAGE_MEMO[key] = _copy_lineage(lineage)


def clear_lineage_cache() -> None:
    """Drop every memoized lineage result (tests, and after a schema change)."""
    _LINEAGE_MEMO.clear()


# --- Schema plumbing ---


_LINEAGE_DIALECT = "duckdb"


def _unquote(identifier: str) -> str:
    return identifier.strip().strip('"').strip("`").lower()


def _table_fqn(table: exp.Table) -> str:
    """``schema.table`` for a table node, or just the name when unqualified."""
    db = (table.db or "").lower()
    name = (table.name or "").lower()
    if not name:
        return ""
    return f"{db}.{name}" if db else name


def _table_alias_map(expression: exp.Expression) -> dict[str, str]:
    """``{alias or name: schema.table}`` for every qualified table in a query."""
    alias_map: dict[str, str] = {}
    for table in expression.find_all(exp.Table):
        if not table.db:
            continue
        fqn = _table_fqn(table)
        if not fqn:
            continue
        alias = (table.alias or "").lower()
        if alias:
            alias_map[alias] = fqn
        alias_map[(table.name or "").lower()] = fqn
        alias_map[fqn] = fqn
    return alias_map


def _safe_type(type_name: str) -> str:
    """A type string sqlglot can build, or ``UNKNOWN``.

    Inferred schemas come from DuckDB, whose type spellings sqlglot does not
    all parse. Lineage does not read types, so an unparseable one must not
    take the whole trace down with it.
    """
    if not type_name:
        return "UNKNOWN"
    try:
        exp.DataType.build(type_name, dialect=_LINEAGE_DIALECT)
    except Exception:
        return "UNKNOWN"
    return type_name


def _mapping_schema(
    parsed: exp.Expression,
    depends_on: list[str],
    catalog: dict[str, list[str]] | None,
    schema: dict[str, list[tuple[str, str]]] | None,
) -> dict[str, dict[str, dict[str, str]]]:
    """``{schema: {table: {column: type}}}`` for the tables this query reads.

    Only the tables in play, not the whole warehouse: sqlglot walks what it
    is given, and a project-wide catalog would be rebuilt per model.
    """
    inferred = {name.lower(): cols for name, cols in (schema or {}).items()}

    wanted: set[str] = {dep.lower() for dep in depends_on}
    for table in parsed.find_all(exp.Table):
        fqn = _table_fqn(table)
        if "." in fqn:
            wanted.add(fqn)

    mapping: dict[str, dict[str, dict[str, str]]] = {}
    for fqn in wanted:
        db, _, name = fqn.partition(".")
        if not db or not name or db in SKIP_SCHEMAS:
            continue
        columns: dict[str, str] = {}
        if fqn in inferred:
            # An inferred schema wins: it describes the model as it will be,
            # the catalog describes it as it was last built.
            columns = {col.lower(): _safe_type(type_name) for col, type_name in inferred[fqn]}
        elif catalog and fqn in catalog:
            columns = {col.lower(): "UNKNOWN" for col in catalog[fqn]}
        if columns:
            mapping.setdefault(db, {})[name] = columns
    return mapping


def _schema_columns(mapping: dict[str, dict[str, dict[str, str]]], fqn: str) -> list[str]:
    """The known columns of ``schema.table`` in a mapping schema, in order."""
    db, _, name = fqn.partition(".")
    return list(mapping.get(db, {}).get(name, {}))


# --- Constructs sqlglot cannot expand on its own ---


def _describe_outputs(query: str, conn: Any) -> list[str] | None:
    """The output column names DuckDB gives ``query``, or None."""
    try:
        rows = conn.execute(f"DESCRIBE {query}").fetchall()
    except Exception as e:
        logger.debug("DESCRIBE for lineage failed: %s", e)
        return None
    return [str(row[0]) for row in rows]


def _describe_lineage(
    query: str,
    conn: Any,
    qualified: exp.Expression,
    mapping: dict[str, dict[str, dict[str, str]]],
) -> dict[str, list[dict[str, str]]] | None:
    """Map DESCRIBE-derived outputs onto same-named source columns.

    The fallback for ``COLUMNS('regex')``: it is a star with a filter, so an
    output column keeps the name of the source column it came from.
    """
    outputs = _describe_outputs(query, conn)
    if outputs is None:
        return None

    tables = sorted({_table_fqn(t) for t in qualified.find_all(exp.Table) if t.db})
    lineage: dict[str, list[dict[str, str]]] = {}
    for out in outputs:
        name = out.lower()
        sources = [
            {"source_table": fqn, "source_column": name}
            for fqn in tables
            if name in _schema_columns(mapping, fqn)
        ]
        lineage[_disambiguate(name, lineage)] = sources
    return lineage


def _pivot_columns(pivot: exp.Pivot) -> list[str]:
    """Columns the pivot consumes: the ON list and the USING aggregates."""
    columns: list[str] = []
    for key in ("expressions", "using"):
        for expression in pivot.args.get(key) or []:
            for column in expression.find_all(exp.Column):
                name = (column.name or "").lower()
                if name and name not in columns:
                    columns.append(name)
    return columns


def _pivot_lineage(
    pivot: exp.Pivot,
    query: str,
    mapping: dict[str, dict[str, dict[str, str]]],
    conn: Any | None,
) -> dict[str, list[dict[str, str]]]:
    """Lineage for a statement-level PIVOT or UNPIVOT.

    A pivot's output columns are values in the data, not names in the SQL, so
    DuckDB is asked what they are. A column that passes through keeps its own
    source; every generated column maps to the pivoted columns as a group.
    Per-column precision through a pivot is not worth chasing.
    """
    source = next((t for t in pivot.find_all(exp.Table) if t.db), None)
    if source is None:
        return {}
    fqn = _table_fqn(source)
    known = _schema_columns(mapping, fqn)
    pivoted = _pivot_columns(pivot)

    outputs: list[str] | None = None
    if conn is not None:
        outputs = _describe_outputs(query, conn)
    if outputs is None and pivot.args.get("unpivot") and known:
        # UNPIVOT is enumerable without the data: everything not consumed,
        # plus the name and value columns.
        into = pivot.args.get("into")
        generated = []
        if into is not None:
            generated = [(c.name or "").lower() for c in into.find_all(exp.Column)]
        outputs = [c for c in known if c not in pivoted] + generated
    if outputs is None:
        return {}

    group = [
        (column.name or "").lower()
        for column in (pivot.args.get("group").expressions if pivot.args.get("group") else [])
    ]

    lineage: dict[str, list[dict[str, str]]] = {}
    for out in outputs:
        name = out.lower()
        if name in group or (name in known and name not in pivoted):
            sources = [{"source_table": fqn, "source_column": name}]
        else:
            sources = [{"source_table": fqn, "source_column": col} for col in pivoted]
        lineage[_disambiguate(name, lineage)] = sources
    return lineage

"""Data quality assertions and auto-profiling."""

from __future__ import annotations

import json
import logging
import math
import re
from pathlib import Path
from typing import Callable

import duckdb

from havn.clock import stamp
from havn.engine import judgements
from havn.engine.contracts import discover_contracts, run_contracts
from havn.engine.database import meta_column_exists
from havn.engine.diff import model_key
from havn.engine.holds import held_models
from havn.engine.utils import quote_identifier, quote_list

from .build_helpers import resolve_query
from .models import AssertionResult, ProfileResult, SQLModel

logger = logging.getLogger("havn.transform")


class CheckCannotRun(Exception):
    """A check broke off the transaction it ran in; ``result`` is what to say about it."""

    def __init__(self, result: AssertionResult) -> None:
        super().__init__(result.detail)
        self.result = result


def run_assertions(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    cannot_run: dict[str, AssertionResult] | None = None,
) -> list[AssertionResult]:
    """Run data quality assertions against a built model.

    Supported assertion forms:
        -- assert: row_count > 0
        -- assert: no_nulls(column_name)
        -- assert: unique(column_name)
        -- assert: accepted_values(column, ['a', 'b', 'c'])
        -- assert: judged(key, amount)
        -- assert: expression_that_returns_true

    ``cannot_run`` is for a caller whose transaction holds the build. DuckDB
    ends a transaction on the first error, so a check that raises one stops
    everything with :class:`CheckCannotRun`, and is not tried again once it is
    in ``cannot_run``.
    """
    results: list[AssertionResult] = []
    # Prefer parsed (expr, severity) tuples when present so per-assertion
    # severity flows through. Fall back to model.assertions for callers
    # that only populated the legacy list.
    specs: list[tuple[str, str]]
    if model.assertion_specs:
        specs = list(model.assertion_specs)
    elif model.assertions:
        specs = [(e, "error") for e in model.assertions]
    else:
        specs = []

    # Note: we do NOT early-return on ``not specs`` — a model with only
    # @grain (no @assert lines) still needs the synthesised grain check
    # to run, which happens below the spec loop.

    checks = [(expr, severity, "Assertion error", lambda expr=expr: evaluate_assertion(conn, model, expr))
              for expr, severity in specs]
    # Synthesised after the declared checks so it always shows up next to
    # them in the results.
    if model.grain:
        checks.append((
            f"grain({', '.join(model.grain)})", "error", "Grain check failed", lambda: _evaluate_grain(conn, model),
        ))

    for expr, severity, broke, evaluate in checks:
        if cannot_run and expr in cannot_run:
            results.append(cannot_run[expr])
            continue
        try:
            result = evaluate()
        except Exception as e:
            result = AssertionResult(expression=expr, passed=False, detail=f"{broke}: {e}")
            if cannot_run is not None:
                result.severity, result.owner = severity, model.owner
                raise CheckCannotRun(result) from e
        result.severity = severity
        result.owner = model.owner
        results.append(result)

    return results


def _evaluate_grain(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
) -> AssertionResult:
    """Synthesize and evaluate a uniqueness assertion for ``model.grain``."""
    table = model.full_name
    cols = quote_list(model.grain)
    expr_label = f"grain({', '.join(model.grain)})"
    row = conn.execute(
        f"SELECT COUNT(*), COUNT(DISTINCT ({cols})) FROM {table}"
    ).fetchone()
    total, distinct = row[0], row[1]
    passed = total == distinct
    if passed:
        detail = f"unique on ({', '.join(model.grain)}) — {total:,} rows"
    else:
        detail = (
            f"grain violated: {total:,} rows, {distinct:,} distinct on "
            f"({', '.join(model.grain)}); {total - distinct:,} duplicate(s)"
        )
    return AssertionResult(
        expression=expr_label,
        passed=passed,
        detail=detail,
        severity="error",
        owner=model.owner,
    )


def check_source_freshness(
    conn: duckdb.DuckDBPyConnection,
    specs: list[dict],
) -> list[dict]:
    """Evaluate each ``@source_freshness`` spec.

    Returns one result dict per spec::

        {"table": "landing.txns", "max_age_seconds": 86400,
         "age_seconds": 12345, "is_stale": False, "severity": "error",
         "error": None}

    A spec without an ``on`` column falls back to ``COUNT(*) == 0`` as the
    staleness signal.
    """
    out: list[dict] = []
    for spec in specs:
        table = spec["table"]
        on_col = spec.get("on")
        max_age = int(spec.get("max_age_seconds") or 0)
        result: dict = {
            "table": table,
            "max_age_seconds": max_age,
            "on": on_col,
            "severity": spec.get("severity", "error"),
            "age_seconds": None,
            "is_stale": False,
            "error": None,
        }
        try:
            if on_col:
                # EPOCH yields a DOUBLE, sidestepping pytz on TIMESTAMPTZ.
                row = conn.execute(
                    f"SELECT EXTRACT(EPOCH FROM (current_timestamp - MAX({on_col}))) FROM {table}"
                ).fetchone()
                age = row[0] if row else None
                result["age_seconds"] = float(age) if age is not None else None
                if age is None:
                    # Empty source counts as stale.
                    result["is_stale"] = True
                else:
                    result["is_stale"] = float(age) > max_age
            else:
                row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
                result["is_stale"] = (row[0] or 0) == 0
        except Exception as e:
            result["error"] = str(e)
            result["is_stale"] = True
        out.append(result)
    return out


def tested(
    conn: duckdb.DuckDBPyConnection, model: SQLModel, results: list[AssertionResult],
) -> list[AssertionResult]:
    """``results``, where a check that passed only because its column has lost its values is a warning.

    ``ABS(difference) < 0.005`` holds for every row of a column that is empty in
    every row. A join that stops finding its rows makes one, and the check that
    was there to see it says nothing.
    """
    said = [ar for ar in results if ar.passed and "null" not in ar.expression.lower() and "coalesce" not in ar.expression.lower()]
    if not said:
        return results
    before: dict[str, float] = {}
    try:
        for (nulls,) in conn.execute(
            "SELECT null_percentages FROM _havn.profile_history WHERE model_path = ? ORDER BY profiled_at DESC LIMIT 30",
            [model.full_name],
        ).fetchall():
            for column, share in (json.loads(nulls) if nulls else {}).items():
                before[column] = min(float(share), before.get(column, 100.0))
        named = [c for c, share in before.items() if share < 100.0
                 and any(re.search(rf"(?<!\w){re.escape(c)}(?!\w)", ar.expression, re.IGNORECASE) for ar in said)]
        there = set(_columns(conn, model))
        named = [c for c in named if c in there]
        if not named:
            return results
        each = ", ".join(f'count("{c}")' for c in named)
        rows, *filled = conn.execute(f"SELECT count(*), {each} FROM {model.full_name}").fetchone()
    except Exception as e:
        logger.debug("Could not see whether the checks of %s had anything to test: %s", model.full_name, e)
        return results
    empty = [c for c, n in zip(named, filled) if rows and not n]
    for ar in said:
        about = [c for c in empty if re.search(rf"(?<!\w){re.escape(c)}(?!\w)", ar.expression, re.IGNORECASE)]
        if about:
            ar.passed, ar.severity = False, "warn"
            ar.detail = f"nothing left to test: {', '.join(about)} is empty in every row, and had values before"
    return results


def _row_count_conjuncts(expr: str) -> str | None:
    """The top-level AND conjuncts of ``expr`` that mention ``row_count``,
    joined back with AND, or None when it does not parse."""
    import sqlglot
    from sqlglot import exp as _exp

    try:
        tree = sqlglot.parse_one(expr, dialect="duckdb")
    except Exception:
        return None
    parts = list(tree.flatten()) if isinstance(tree, _exp.And) else [tree]
    keep = [
        p for p in parts
        if any(c.name.lower() == "row_count" and not c.table for c in p.find_all(_exp.Column))
    ]
    if not keep:
        return None
    return " AND ".join(f"({p.sql(dialect='duckdb')})" for p in keep)


def evaluate_assertion(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    expr: str,
) -> AssertionResult:
    """Evaluate a single assertion expression."""
    table = model.full_name

    # Each builtin below is anchored with \s*$ so a compound expression such as
    # `row_count > 0 AND amount >= 0` is NOT swallowed by the builtin branch
    # (which would evaluate only the first conjunct and silently discard the
    # rest). Anything that isn't exactly one builtin falls through to the
    # generic SQL evaluator at the bottom.

    # row_count > N / row_count >= N / etc.
    # Order alternatives longest-first so `>=` doesn't get split into `>` + `=`.
    m = re.match(r"row_count\s*(>=|<=|==|!=|>|<|=)\s*(\d+)\s*$", expr)
    if m:
        op, val = m.group(1), int(m.group(2))
        if op == "==":
            op = "="
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        check = conn.execute(f"SELECT {count} {op} {val}").fetchone()[0]
        passed = bool(check)
        detail = f"got {count:,} rows, expected {op} {val:,}"
        return AssertionResult(expression=expr, passed=passed, detail=detail)

    # no_nulls(column)
    m = re.match(r"no_nulls\((\w+)\)\s*$", expr)
    if m:
        col = quote_identifier(m.group(1))
        row = conn.execute(
            f'SELECT COUNT(*) FILTER (WHERE {col} IS NULL), COUNT(*) FROM {table}'
        ).fetchone()
        null_count, total = row[0], row[1]
        passed = null_count == 0
        if passed:
            detail = f"0 nulls in {total:,} rows"
        else:
            pct = round((null_count / total) * 100, 1) if total > 0 else 0
            detail = f"{null_count:,} nulls out of {total:,} rows ({pct}%)"
        return AssertionResult(expression=expr, passed=passed, detail=detail)

    # unique(column)
    m = re.match(r"unique\((\w+)\)\s*$", expr)
    if m:
        col = quote_identifier(m.group(1))
        row = conn.execute(
            f'SELECT COUNT(*) - COUNT(DISTINCT {col}), COUNT(*), COUNT(DISTINCT {col}) FROM {table}'
        ).fetchone()
        dup_count, total, distinct = row[0], row[1], row[2]
        passed = dup_count == 0
        if passed:
            detail = f"all {total:,} values unique"
        else:
            detail = f"{dup_count:,} duplicate(s) — {distinct:,} distinct out of {total:,} rows"
        return AssertionResult(expression=expr, passed=passed, detail=detail)

    # unique(a, b) / no_nulls(a, b) -- a composite uniqueness check is spelled
    # `@grain a, b`, which has its own evaluator. Without this branch the
    # expression falls through to the generic-SQL path and surfaces as a
    # DuckDB parser error, which says nothing about what to write instead.
    m = re.match(r"(unique|no_nulls)\(\s*(\w+(?:\s*,\s*\w+)+)\s*\)\s*$", expr)
    if m:
        helper, cols = m.group(1), ", ".join(c.strip() for c in m.group(2).split(","))
        if helper == "unique":
            hint = f"declare the grain instead: `@grain {cols}`"
        else:
            singles = " / ".join(f"no_nulls({c.strip()})" for c in cols.split(","))
            hint = f"write one assertion per column: {singles}"
        return AssertionResult(
            expression=expr,
            passed=False,
            detail=f"{helper}() takes a single column; {hint}",
        )

    # accepted_values(column, ['val1', 'val2'])
    m = re.match(r"accepted_values\((\w+),\s*\[(.+)\]\)\s*$", expr)
    if m:
        col = quote_identifier(m.group(1))
        raw_values = m.group(2)
        values = [v.strip().strip("'\"") for v in raw_values.split(",")]
        # Escape embedded single quotes -- otherwise a value like O'Brien closes
        # the literal and the rest of it is parsed as SQL.
        placeholders = ", ".join("'" + v.replace("'", "''") + "'" for v in values)
        bad_count = conn.execute(
            f'SELECT COUNT(*) FROM {table} WHERE {col} IS NOT NULL AND {col}::VARCHAR NOT IN ({placeholders})'
        ).fetchone()[0]
        passed = bad_count == 0
        if passed:
            detail = f"all values in [{', '.join(values)}]"
        else:
            # Fetch sample unexpected values
            sample = conn.execute(
                f'SELECT DISTINCT {col}::VARCHAR FROM {table} '
                f'WHERE {col} IS NOT NULL AND {col}::VARCHAR NOT IN ({placeholders}) LIMIT 5'
            ).fetchall()
            sample_vals = [str(r[0]) for r in sample]
            detail = f"{bad_count:,} row(s) with unexpected values: {', '.join(sample_vals)}"
        return AssertionResult(expression=expr, passed=passed, detail=detail)

    # judged(key, what the judgement is made on)
    if columns := judgements.columns_of(expr):
        waiting, total = judgements.count(conn, model, columns)
        return AssertionResult(expression=expr, passed=not waiting, detail=judgements.said_of(waiting, total))

    # Generic SQL expression.
    #
    # A row-level predicate (`amount >= 0`) has to hold for EVERY row, so count
    # the rows that violate it. The previous implementation evaluated the
    # expression against a single arbitrary row (`... FROM t LIMIT 1`), which
    # reported "pass" for a table whose very next row violated the assertion.
    #
    # An aggregate predicate (`sum(amount) > 0`, `count(*) = count(DISTINCT id)`)
    # is not valid in a WHERE clause, so DuckDB rejects the counting form; fall
    # back to evaluating it as the single-row aggregate it is.
    #
    # Rows where the predicate is NULL are not counted as violations: an
    # unevaluable predicate is not a demonstrated failure, and treating NULL as a
    # violation would fail every assertion written over a nullable column.
    # `row_count` is a havn-provided pseudo-column, not real SQL. The dedicated
    # branch above handles it alone; here it can still appear inside a compound
    # expression (`row_count > 0 AND amount >= 0`), so substitute the literal
    # count -- unless the model actually has a column by that name, which wins.
    sql_expr = expr
    aggregate = _is_aggregate_expression(conn, expr)
    if re.search(r"\brow_count\b", expr):
        has_col = conn.execute(
            "SELECT COUNT(*) FROM information_schema.columns "
            "WHERE table_catalog = current_database() "
            "AND table_schema = ? AND table_name = ? "
            "AND lower(column_name) = 'row_count'",
            [model.schema, model.name],
        ).fetchone()[0]
        if not has_col:
            total_rows = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            sql_expr = re.sub(r"\brow_count\b", str(total_rows), expr)
            if total_rows == 0:
                # An empty table has no rows to violate the expression, so the
                # counting form below passed `row_count > 0 AND amount >= 0`.
                # Evaluate only the top-level conjuncts that mention row_count,
                # once, against a single all-NULL row: the rest are row-level
                # and hold vacuously on zero rows (`amount IS NOT NULL` would
                # be false on the NULL row). A NULL result is not a failure,
                # as in the counting form.
                probe = _row_count_conjuncts(expr)
                check = None
                # Aggregates are left to the paths below; deciding up front
                # keeps a failing probe from aborting a caller's transaction.
                if probe is not None and not _is_aggregate_expression(conn, probe):
                    probe_sql = re.sub(r"\brow_count\b", "0", probe)
                    try:
                        check = conn.execute(
                            f"SELECT ({probe_sql}) FROM (SELECT 1 AS __havn_one) AS __one "
                            f"LEFT JOIN (SELECT * FROM {table} LIMIT 0) AS __t ON true"
                        ).fetchone()
                    except duckdb.Error:
                        from havn.engine.utils import in_transaction

                        if in_transaction(conn):
                            raise
                        check = None  # the paths below report it
                if check is not None:
                    passed = check[0] is None or bool(check[0])
                    detail = (
                        "holds on an empty table" if passed
                        else "got 0 rows: the expression is false on an empty table"
                    )
                    return AssertionResult(expression=expr, passed=passed, detail=detail)

    if aggregate:
        result = _evaluate_aggregate(conn, table, sql_expr)
        result.expression = expr
        return result
    try:
        bad = conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE NOT ({sql_expr})"
        ).fetchone()
        bad_count = bad[0] if bad else 0
        if bad_count == 0:
            return AssertionResult(
                expression=expr, passed=True, detail="holds for all rows"
            )
        total = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        return AssertionResult(
            expression=expr,
            passed=False,
            detail=f"{bad_count:,} of {total:,} row(s) violate the expression",
        )
    except duckdb.Error as first_error:
        # An aggregate the classifier missed. Retrying is only possible
        # outside a transaction: inside one, the error has already aborted it.
        from havn.engine.utils import in_transaction

        if in_transaction(conn):
            raise
        try:
            result = _evaluate_aggregate(conn, table, sql_expr)
        except duckdb.Error:
            raise first_error from None
        result.expression = expr
        return result


_FUNC_NAME_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*\(")


def _aggregate_function_names(conn: duckdb.DuckDBPyConnection) -> set[str]:
    """Names DuckDB knows as aggregate functions on ``conn`` (extensions included)."""
    try:
        rows = conn.execute(
            "SELECT DISTINCT lower(function_name), macro_definition FROM duckdb_functions() "
            "WHERE function_type = 'aggregate' OR (function_type = 'macro' AND NOT internal)"
        ).fetchall()
    except duckdb.Error:
        return set()
    names = {name for name, macro in rows if macro is None}
    # The project's own macros, which aggregate when what they stand for does.
    return names | {name for name, macro in rows if macro and _aggregates(macro, lambda: names)}


def _is_aggregate_expression(conn: duckdb.DuckDBPyConnection, expr: str) -> bool:
    """Whether ``expr`` aggregates over the table (``sum(x) > 0``) or tests each row.

    Decided before anything runs. Trying the row-level form and falling back
    on the error is not safe: inside a caller's transaction (a live refresh, a
    deploy) DuckDB 2.0 aborts the transaction on that first error, and every
    statement after it fails. A call counts as an aggregate when it is not
    under a window (``OVER``) or inside a subquery of its own, and either
    sqlglot knows it as one or DuckDB lists it as an aggregate function.
    """
    return _aggregates(expr, lambda: _aggregate_function_names(conn))


def _aggregates(expr: str, known: Callable[[], set[str]]) -> bool:
    import sqlglot
    from sqlglot import exp

    try:
        tree = sqlglot.parse_one(f"SELECT {expr}", read="duckdb")
    except Exception:
        tree = None
    if tree is None:
        names = {n.lower() for n in _FUNC_NAME_RE.findall(expr)}
        return bool(names & known())

    agg_names: set[str] | None = None
    for node in tree.find_all(exp.Func):
        parent = node.parent
        nested = False
        while parent is not None and parent is not tree:
            if isinstance(parent, (exp.Window, exp.Select, exp.Subquery)):
                nested = True
                break
            parent = parent.parent
        if nested:
            continue
        if isinstance(node, exp.AggFunc):
            return True
        if isinstance(node, exp.Anonymous):
            if agg_names is None:
                agg_names = known()
            if str(node.name).lower() in agg_names:
                return True
    return False


def _evaluate_aggregate(conn: duckdb.DuckDBPyConnection, table: str, expr: str) -> AssertionResult:
    check = conn.execute(
        f"SELECT CASE WHEN ({expr}) THEN true ELSE false END FROM {table}"
    ).fetchone()
    passed = bool(check[0]) if check else False
    detail = "expression evaluated to true" if passed else "expression evaluated to false"
    return AssertionResult(expression=expr, passed=passed, detail=detail)


def waits_for_checks(model: SQLModel) -> bool:
    """Whether a build of ``model`` stays out of sight until its checks have passed."""
    microbatch = model.materialized == "incremental" and model.incremental_strategy == "microbatch"
    return bool(model.assertions or model.grain) and not microbatch


def failing_rows_sql(
    model: SQLModel, expr: str, *, rejected: bool = False, model_map: dict[str, SQLModel] | None = None,
) -> str | None:
    """SQL that returns the rows of ``model`` violating assertion ``expr``.

    Mirrors the branches of ``evaluate_assertion`` so "show failing rows" in
    the UI lists exactly the rows the assertion counted. Returns None for
    table-level checks (``row_count``) that have no offending rows to show,
    apart from ``row_count = 0``, where every row is one.
    A generic expression that turns out to be an aggregate is still returned;
    it fails when run, the same way the evaluator's counting form does.

    The table of a ``rejected`` build holds the version before it, where the
    rows are not to be found. They are read from the model's own query
    instead. None where that query alone does not give what was rejected: an
    incremental, a snapshot or a Python model.
    """
    if not (rejected and waits_for_checks(model)):
        return _failing_rows(model.full_name, expr)
    if model.is_python or model.materialized not in ("table", "view"):
        return None
    found = _failing_rows("rejected_build", expr)
    query = resolve_query(model, model_map).strip().rstrip(";")
    return found and f"WITH rejected_build AS (\n{query}\n)\n{found}"


def _failing_rows(table: str, expr: str) -> str | None:
    expr = expr.strip()

    # The table should be empty, so every row in it is one to look at.
    if re.fullmatch(r"row_count\s*(=|==|<=)\s*0", expr):
        return f"SELECT * FROM {table}"
    if re.search(r"\brow_count\b", expr):
        return None

    m = re.match(r"no_nulls\((\w+)\)\s*$", expr)
    if m:
        return f'SELECT * FROM {table} WHERE {quote_identifier(m.group(1))} IS NULL'

    m = re.match(r"unique\((\w+)\)\s*$", expr)
    if m:
        col = quote_identifier(m.group(1))
        return (
            f'SELECT * FROM {table} WHERE {col} IN ('
            f'SELECT {col} FROM {table} GROUP BY {col} HAVING COUNT(*) > 1'
            f') ORDER BY {col}'
        )

    m = re.match(r"accepted_values\((\w+),\s*\[(.+)\]\)\s*$", expr)
    if m:
        col = quote_identifier(m.group(1))
        values = [v.strip().strip("'\"") for v in m.group(2).split(",")]
        placeholders = ", ".join("'" + v.replace("'", "''") + "'" for v in values)
        return (
            f'SELECT * FROM {table} WHERE {col} IS NOT NULL '
            f'AND {col}::VARCHAR NOT IN ({placeholders})'
        )

    # Which of the rows wait is for the list they are judged in: it knows the judgements.
    if judgements.columns_of(expr):
        return None

    # Mirrors the evaluator's rejection of the multi-column spelling: the
    # assertion never ran, so there are no rows to show.
    if re.match(r"(unique|no_nulls)\(\s*\w+(?:\s*,\s*\w+)+\s*\)\s*$", expr):
        return None

    m = re.match(r"grain\((.+)\)\s*$", expr)
    if m:
        cols = ", ".join(f'"{c.strip()}"' for c in m.group(1).split(","))
        return (
            f"SELECT * FROM {table} WHERE ({cols}) IN ("
            f"SELECT ({cols}) FROM {table} GROUP BY {cols} HAVING COUNT(*) > 1"
            f") ORDER BY {cols}"
        )

    return f"SELECT * FROM {table} WHERE NOT ({expr})"


_NUMBER_TYPE = re.compile(r"(U?(TINY|SMALL|BIG|HUGE)?INT(EGER)?|FLOAT|DOUBLE|REAL|DECIMAL\(.*\))$", re.IGNORECASE)
#: Words that end the name of a number nobody adds up: a key, a code, a part of a date or a place.
_NOT_ADDED_UP = re.compile(
    r"(^|_)(id|ids|key|code|nr|no|num|number|zip|postcode|postal|phone|year|quarter|month|week|day|hour|rank|"
    r"position|version|lat|latitude|lon|lng|longitude|aar|ar|maned|uke|dag|nummer|kode|telefon|postnr)$",
    re.IGNORECASE,
)


def summed_columns(conn: duckdb.DuckDBPyConnection, model: SQLModel) -> tuple[list[str], list[str]]:
    """The number columns of a built model whose sum and average are watched, and those that are not.

    The columns that tell the rows apart are not summed, nor one named as a
    key, a code or a part of a date.
    """
    key = {c.lower() for c in model_key(model) or []}
    numbers = [name for name, kind in conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_catalog = current_database() "
        "AND table_schema = ? AND table_name = ? ORDER BY ordinal_position",
        [model.schema, model.name],
    ).fetchall() if _NUMBER_TYPE.match(kind)]
    left_out = [c for c in numbers if c.lower() in key or _NOT_ADDED_UP.search(re.sub(r"(?<=[a-z])(?=[A-Z])", "_", c))]
    return [c for c in numbers if c not in left_out], left_out


def _columns(conn: duckdb.DuckDBPyConnection, model: SQLModel) -> list[str]:
    return [c for (c,) in conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_catalog = current_database() "
        "AND table_schema = ? AND table_name = ? ORDER BY ordinal_position",
        [model.schema, model.name],
    ).fetchall()]


def profile_model(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
) -> ProfileResult:
    """Compute profile statistics for a model after execution."""
    table = model.full_name

    row_count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    # Scoped to the current database: information_schema spans every attached
    # one, and a deferred run has the defer target attached. Without the
    # filter a model the target also holds was profiled with both catalogs'
    # columns (twice the column_count), or with a column that exists only
    # there, which then failed the profile of a model that built fine.
    column_names = _columns(conn, model)

    null_pcts: dict[str, float] = {}
    distinct_counts: dict[str, int] = {}
    number_totals: dict[str, dict[str, float]] = {}

    if row_count > 0:
        for col_name in column_names:
            qcol = quote_identifier(col_name)
            stats = conn.execute(
                f"SELECT COUNT(*) - COUNT({qcol}), COUNT(DISTINCT {qcol}) FROM {table}"
            ).fetchone()
            null_count = stats[0]
            null_pcts[col_name] = round((null_count / row_count) * 100, 1) if row_count > 0 else 0.0
            distinct_counts[col_name] = stats[1]

        summed, _ = summed_columns(conn, model)
        if summed:
            each = ", ".join(f'sum("{c}"::DOUBLE), avg("{c}"::DOUBLE)' for c in summed)
            figures = conn.execute(f"SELECT {each} FROM {table}").fetchone()
            for i, col_name in enumerate(summed):
                total, average = figures[2 * i], figures[2 * i + 1]
                if total is not None and math.isfinite(total) and math.isfinite(average):
                    number_totals[col_name] = {"sum": total, "avg": average}

    return ProfileResult(
        row_count=row_count,
        column_count=len(column_names),
        null_percentages=null_pcts,
        distinct_counts=distinct_counts,
        number_totals=number_totals,
    )


def save_profile(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    profile: ProfileResult,
) -> None:
    """Save profile stats to the metadata table and append to history.

    Uses DELETE+INSERT for the primary profile row so it works on both
    DuckDB (PK-enforced) and DuckLake (no PK support).
    """
    null_json = json.dumps(profile.null_percentages)
    distinct_json = json.dumps(profile.distinct_counts)
    conn.execute(
        "DELETE FROM _havn.model_profiles WHERE model_path = ?",
        [model.full_name],
    )
    conn.execute(
        """
        INSERT INTO _havn.model_profiles
            (model_path, row_count, column_count, null_percentages, distinct_counts, profiled_at)
        VALUES (?, ?, ?, ?::JSON, ?::JSON, current_timestamp)
        """,
        [
            model.full_name,
            profile.row_count,
            profile.column_count,
            null_json,
            distinct_json,
        ],
    )
    # Append to profile_history for anomaly detection baselines. The row id is
    # chosen here and kept on the profile so anomaly detection can leave this
    # build's own row out of its baseline without relying on timestamps.
    import uuid

    # Checked rather than caught: the live runner builds inside a transaction,
    # and a failed INSERT would abort it.
    if not meta_column_exists(conn, "profile_history", "id"):
        return  # profile_history table may not exist in older databases
    history_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO _havn.profile_history
            (id, model_path, row_count, column_count, null_percentages, distinct_counts, profiled_at)
        VALUES (?, ?, ?, ?, ?::JSON, ?::JSON, current_timestamp)
        """,
        [
            history_id,
            model.full_name,
            profile.row_count,
            profile.column_count,
            null_json,
            distinct_json,
        ],
    )
    profile.history_id = history_id
    # A warehouse opened by an older havn may lack the column.
    if profile.number_totals and meta_column_exists(conn, "profile_history", "number_totals"):
        conn.execute("UPDATE _havn.profile_history SET number_totals = ?::JSON WHERE id = ?", [json.dumps(profile.number_totals), history_id])


def save_assertions(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    results: list[AssertionResult],
) -> None:
    """Save assertion results to the metadata table."""
    if not results:
        return
    # Older databases may not have severity/owner columns yet (ALTER TABLE
    # migration runs in ensure_meta_table). Checked up front: trying the new
    # insert and falling back on the error aborts a caller's transaction.
    full = meta_column_exists(conn, "assertion_results", "owner") and meta_column_exists(
        conn, "assertion_results", "severity"
    )
    for ar in results:
        if full:
            conn.execute(
                """
                INSERT INTO _havn.assertion_results
                    (model_path, expression, passed, detail, severity, owner, checked_at)
                VALUES (?, ?, ?, ?, ?, ?, current_timestamp)
                """,
                [model.full_name, ar.expression, ar.passed, ar.detail, ar.severity, ar.owner],
            )
        else:
            conn.execute(
                """
                INSERT INTO _havn.assertion_results
                    (model_path, expression, passed, detail, checked_at)
                VALUES (?, ?, ?, ?, current_timestamp)
                """,
                [model.full_name, ar.expression, ar.passed, ar.detail],
            )


def save_source_freshness(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    results: list[dict],
) -> None:
    """Persist source-freshness check results."""
    # Checked rather than caught, so a missing table cannot abort a caller's
    # transaction.
    if not results or not meta_column_exists(conn, "source_freshness", "error"):
        return
    for r in results:
        conn.execute(
            """
            INSERT INTO _havn.source_freshness
                (model_path, source_table, on_column, max_age_seconds,
                 age_seconds, is_stale, severity, error)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                model.full_name,
                r["table"],
                r.get("on"),
                int(r.get("max_age_seconds") or 0),
                r.get("age_seconds"),
                bool(r["is_stale"]),
                r.get("severity", "error"),
                r.get("error"),
            ],
        )


def declared_checks(model: SQLModel) -> set[str]:
    """The assertion expressions a model declares right now, as they are stored."""
    # ``assertions`` is what stands in the file, with the severity still in it.
    declared = {e for e, _ in model.assertion_specs} or set(model.assertions)
    if model.grain:
        declared.add(f"grain({', '.join(model.grain)})")
    return declared


def current_assertion_results(
    conn: duckdb.DuckDBPyConnection,
    models: list[SQLModel],
) -> list[tuple]:
    """Latest result of every check the models still declare.

    _havn.assertion_results is an append-only history: every run adds a row
    per check, and a check that was edited or deleted keeps its old rows. A
    pass rate over that history counts the same check many times, and keeps
    counting failures of checks that no longer exist. This is the one place
    "the current state of the checks" is defined, so every page that shows
    it agrees.

    Returns ``(model_path, expression, passed, detail, severity, checked_at)``
    rows, severity defaulting to ``"error"``.
    """
    by_name = {m.full_name: m for m in models}
    rows = conn.execute(
        """
        SELECT model_path, expression, passed, detail, COALESCE(severity, 'error'), checked_at
        FROM _havn.assertion_results
        QUALIFY row_number() OVER (
            PARTITION BY model_path, expression ORDER BY checked_at DESC
        ) = 1
        ORDER BY model_path, expression
        """
    ).fetchall()
    current = []
    for row in rows:
        model = by_name.get(row[0])
        if model is None or row[1] not in declared_checks(model):
            continue  # model, or this check on it, has since been removed or edited
        current.append(row)
    return current


def check_again(conn: duckdb.DuckDBPyConnection, project_dir: Path, tables: list[str]) -> dict[str, list[str]]:
    """Run the checks of tables that were put back, so that nothing stands about what they held before.

    The checks written in the model, and the contracts for it. Returns
    ``{table: the ones that fail}``, without the tables that have none.
    """

    from .discovery import clear_block, discover_all_models, invalidate_state

    models = {m.full_name: m for m in discover_all_models(project_dir)}
    contracts = {c.model for c in discover_contracts(project_dir / "contracts")}
    out: dict[str, list[str]] = {}
    for name in tables:
        model = models.get(name)
        if model is not None:
            results = run_assertions(conn, model) if model.assertions or model.grain else []
            save_assertions(conn, model, results)
            if any(not r.passed and (r.severity or "error") == "error" for r in results):
                invalidate_state(conn, model)
            else:
                clear_block(conn, model)
            if results:
                out[name] = [r.expression for r in results if not r.passed]
        if name in contracts:
            out.setdefault(name, []).extend(r.contract_name for r in run_contracts(conn, project_dir / "contracts", [name]) if not r.passed)
    return out


def checks_not_run(
    conn: duckdb.DuckDBPyConnection,
    models: list[SQLModel],
) -> dict[tuple[str, str], str]:
    """``{(model_path, expression): why}`` for the declared checks that say nothing about today's model.

    A check that never ran, and one that passed before a build that did not
    get as far as the checks: a build that failed, or one that waited for
    something upstream. A check that failed is still a failed check.
    """
    last = {(r[0], r[1]): (r[2], r[5]) for r in current_assertion_results(conn, models)}
    stopped = {
        target: (started_at, "The last build failed" if status in ("error", "failed") else "The last build did not run")
        for target, status, error, started_at in conn.execute(
            """
            SELECT target, status, error, started_at FROM _havn.run_log
            WHERE run_type = 'transform'
            QUALIFY row_number() OVER (PARTITION BY target ORDER BY started_at DESC) = 1
            """
        ).fetchall()
        # An unchanged model is skipped without an error, and what was found about it holds.
        if status in ("error", "failed", "cancelled") or (status == "skipped" and error)
        # A build that got to its checks and was stopped by them has their results.
        if not str(error or "").startswith("assertion failed:")
    }
    held = {name: h["held_at"] for name, h in held_models(conn).items()}
    out: dict[tuple[str, str], str] = {}
    for model in models:
        for expression in sorted(declared_checks(model)):
            key = (model.full_name, expression)
            found = last.get(key)
            if found is None:
                out[key] = "Has not run yet"
            elif not found[0]:
                continue
            elif model.full_name in held and (stamp(found[1]) or "") < held[model.full_name]:
                out[key] = "The model is kept on an earlier version"
            elif model.full_name in stopped and stopped[model.full_name][0] > found[1]:
                out[key] = stopped[model.full_name][1]
    return out

"""Semantic layer: declarative metric definitions compiled to SQL.

Metrics are defined once in YAML files under ``metrics/`` in the project
root and can then be queried consistently from the CLI (``havn metrics``),
the API (``/api/semantic/*``), and the MCP server — no copy-pasted SQL.

.. code-block:: yaml

    # metrics/revenue.yml
    metrics:
      - name: revenue
        description: Total order revenue
        model: gold.orders            # table or view to aggregate over
        measure: SUM(amount)          # SQL aggregate expression
        dimensions: [region, status]  # columns allowed in group-by
        time_dimension: order_date    # column used for time-grain bucketing
        filters:
          - status != 'cancelled'     # always-applied WHERE predicates

``compile_metric`` turns a definition plus query-time options (group-by
dimensions, time grain, time range, limit) into a single read-only SELECT.
All identifiers are validated and literal values are escaped, so the
caller-supplied parts cannot inject SQL; the compiled statement should
still be run through ``havn.engine.sql_safety.validate_read_only_query``
as defense in depth (the API and MCP surfaces do).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from havn.engine import differences
from havn.engine.utils import quote_identifier, validate_identifier
from havn.engine.wizard import house
from havn.textio import read_project_text

TIME_GRAINS = ("hour", "day", "week", "month", "quarter", "year")

#: Comparison operators a query-time dimension filter may use.
FILTER_OPS = ("=", "!=", ">", ">=", "<", "<=", "in", "not in")

_MAX_LITERAL_LEN = 64
_MAX_IN_VALUES = 100


class SemanticError(ValueError):
    """A metric definition or metric query is invalid."""


@dataclass
class MetricDef:
    """A single declared metric."""

    name: str
    model: str                      # schema-qualified table/view, e.g. "gold.orders"
    measure: str                    # SQL aggregate expression, e.g. "SUM(amount)"
    description: str = ""
    dimensions: list[str] = field(default_factory=list)
    time_dimension: str | None = None
    filters: list[str] = field(default_factory=list)
    label: str = ""                 # what it is called on screen
    unit: str = ""                  # "NOK", "%"
    source_path: str = ""           # file the metric was defined in (for error messages)
    from_sql: str = ""              # a query in place of ``model``, before there is one
    week_starts: int = 0            # the day its weeks begin on: 0 is Monday, 6 is Sunday
    year_starts: int = 1            # the month the financial year begins in
    #: ``(column, a, b)`` when it adds up how far ``a`` is from ``b``, which are metrics of their own. ``column`` is the
    #: one of the model that holds it, or None when the measure takes the one sum from the other.
    apart: tuple[str | None, str, str] | None = None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "model": self.model,
            "measure": self.measure,
            "description": self.description,
            "label": self.label,
            "unit": self.unit,
            "dimensions": list(self.dimensions),
            "time_dimension": self.time_dimension,
            "filters": list(self.filters),
            "source_path": self.source_path,
        }


def _period_of(column: str, grain: str, week_starts: int) -> str:
    """The first day of the period ``column`` is in."""
    if grain != "week" or not week_starts:
        return f"DATE_TRUNC('{grain}', {column})"
    ahead = 7 - week_starts
    return f"CAST(DATE_TRUNC('week', {column} + INTERVAL {ahead} DAY) - INTERVAL {ahead} DAY AS DATE)"


_WEEK = re.compile(r"date_trunc\s*\(\s*'week'", re.IGNORECASE)
_AHEAD = re.compile(r"interval\s*\(?\s*'?([1-6])'?\s*\)?\s*days?\b", re.IGNORECASE)


def week_in(sql: str) -> int | None:
    """The day a week begins on in ``sql``, or None when it counts no weeks. A day added first moves it from Monday."""
    if not _WEEK.search(sql):
        return None
    ahead = _AHEAD.search(sql[_WEEK.search(sql).start():])
    return 7 - int(ahead[1]) if ahead else 0


def _follow_the_week(project_dir: Path, metrics: dict[str, MetricDef]) -> None:
    """Give each metric the day the workspace's week begins on, or the one its model has rows for, and the month of its
    financial year."""
    decided = house.load(project_dir)
    for metric in metrics.values():
        metric.year_starts = decided["year_starts"]
    if not (starts := decided["week_starts"]):
        return
    for metric in metrics.values():
        path = Path(project_dir) / "transform" / f"{metric.model.replace('.', '/', 1)}.sql"
        own = week_in(read_project_text(path)) if path.is_file() else None
        metric.week_starts = starts if own is None else own


def _find_apart(project_dir: Path, metrics: dict[str, MetricDef]) -> None:
    """Tell each metric that is a difference of two others which two, so that it follows from them for all rows at once
    (:mod:`havn.engine.differences`)."""
    from sqlglot import exp

    from havn.engine.wizard.plans.parts import expression
    from havn.engine.wizard.plans.plan import sql_body

    held: dict[tuple, dict[str, list[MetricDef]]] = {}
    for m in metrics.values():
        if m.model and not m.from_sql and (tree := expression(m.measure)) is not None:
            held.setdefault((m.model.lower(), tuple(m.filters)), {})[m.name] = tree
    for (model, _), trees in held.items():
        sums = {tree.this.name for tree in trees.values() if isinstance(tree, exp.Sum) and isinstance(tree.this, exp.Column)}
        if len(sums) < 2:
            continue
        path, body = Path(project_dir) / "transform" / f"{model.replace('.', '/', 1)}.sql", None
        for name, tree in trees.items():
            added = [s.this.name for s in tree.find_all(exp.Sum) if isinstance(s.this, exp.Column)]
            if not differences.says(name, metrics[name].label, *added):
                continue
            taken = next(((None, *sides) for node in tree.find_all(exp.Sub) if (sides := differences.sums_apart(node)) and set(sides) <= sums), None)
            for column in added if taken is None and path.is_file() and differences.says(*added) else ():
                body = body if body is not None else sql_body(read_project_text(path))
                sides = tuple(map(str.lower, differences.of_model(body, column) or ()))
                if sides and set(sides) <= sums:
                    taken = (column, *sides)
                    break
            metrics[name].apart = taken


def _check_expression(expr: str, label: str) -> str:
    """Reject expressions that could break out of the compiled statement.

    Measures and filters are authored by the project owner (same trust level
    as transform SQL), but they are embedded into a generated statement, so
    statement separators and comment markers are still rejected — they can
    only ever be authoring mistakes.
    """
    if not expr or not expr.strip():
        raise SemanticError(f"{label} must not be empty")
    if any(tok in expr for tok in (";", "--", "/*")):
        raise SemanticError(f"{label} must not contain ';' or comment markers: {expr!r}")
    return expr.strip()


def _check_model(model: str) -> str:
    parts = model.split(".")
    if len(parts) not in (1, 2):
        raise SemanticError(f"model must be 'table' or 'schema.table', got {model!r}")
    for part in parts:
        try:
            validate_identifier(part, "model")
        except ValueError as e:
            raise SemanticError(str(e))
    return model


def parse_metric(raw: dict, source_path: str) -> MetricDef:
    if not isinstance(raw, dict):
        raise SemanticError(f"metric entry must be a mapping, got {type(raw).__name__}")
    name = str(raw.get("name", "")).strip()
    try:
        validate_identifier(name, "metric name")
    except ValueError as e:
        raise SemanticError(str(e))

    model = _check_model(str(raw.get("model", "")).strip())
    measure = _check_expression(str(raw.get("measure", "")), f"metric {name!r}: measure")

    dimensions = raw.get("dimensions") or []
    if not isinstance(dimensions, list):
        raise SemanticError(f"metric {name!r}: dimensions must be a list")
    dims: list[str] = []
    for d in dimensions:
        try:
            dims.append(validate_identifier(str(d), "dimension"))
        except ValueError as e:
            raise SemanticError(f"metric {name!r}: {e}")

    time_dimension = raw.get("time_dimension")
    if time_dimension is not None:
        try:
            time_dimension = validate_identifier(str(time_dimension), "time_dimension")
        except ValueError as e:
            raise SemanticError(f"metric {name!r}: {e}")

    filters_raw = raw.get("filters") or []
    if not isinstance(filters_raw, list):
        raise SemanticError(f"metric {name!r}: filters must be a list")
    filters = [
        _check_expression(str(f), f"metric {name!r}: filter") for f in filters_raw
    ]

    return MetricDef(
        name=name,
        model=model,
        measure=measure,
        description=str(raw.get("description", "")),
        label=str(raw.get("label") or "").strip(),
        unit=str(raw.get("unit") or "").strip(),
        dimensions=dims,
        time_dimension=time_dimension,
        filters=filters,
        source_path=source_path,
    )


def load_metrics(project_dir: Path) -> tuple[dict[str, MetricDef], list[str]]:
    """Load all metric definitions from ``<project>/metrics/*.yml``.

    Returns ``(metrics, errors)``. Invalid files or entries are skipped and
    reported as error strings rather than aborting the whole load, so one
    broken definition doesn't take down the listing for everyone.
    """
    metrics_dir = Path(project_dir) / "metrics"
    metrics: dict[str, MetricDef] = {}
    errors: list[str] = []
    if not metrics_dir.is_dir():
        return metrics, errors

    files = sorted(
        p for p in metrics_dir.iterdir()
        if p.suffix in (".yml", ".yaml") and p.is_file()
    )
    for path in files:
        rel = path.name
        try:
            raw = yaml.safe_load(read_project_text(path)) or {}
        except Exception as e:
            errors.append(f"{rel}: invalid YAML ({e})")
            continue
        if not isinstance(raw, dict):
            errors.append(f"{rel}: top level must be a mapping with a 'metrics' key")
            continue
        for entry in raw.get("metrics", []) or []:
            try:
                metric = parse_metric(entry, source_path=rel)
            except SemanticError as e:
                errors.append(f"{rel}: {e}")
                continue
            if metric.name in metrics:
                errors.append(
                    f"{rel}: duplicate metric {metric.name!r} "
                    f"(first defined in {metrics[metric.name].source_path})"
                )
                continue
            metrics[metric.name] = metric
    _follow_the_week(project_dir, metrics)
    _find_apart(project_dir, metrics)
    return metrics, errors


def get_metric(project_dir: Path, name: str) -> MetricDef:
    """Look up a single metric by name, raising SemanticError if unknown."""
    metrics, errors = load_metrics(project_dir)
    if name in metrics:
        return metrics[name]
    for err in errors:
        # Surface a load error for the requested metric instead of "unknown".
        if f"'{name}'" in err or f'"{name}"' in err:
            raise SemanticError(f"metric {name!r} failed to load: {err}")
    available = ", ".join(sorted(metrics)) or "none defined"
    raise SemanticError(f"unknown metric {name!r} (available: {available})")


def _sql_literal(value: str, label: str) -> str:
    """Quote a user-supplied value as a SQL string literal."""
    value = str(value)
    if len(value) > _MAX_LITERAL_LEN:
        raise SemanticError(f"{label} value too long (max {_MAX_LITERAL_LEN} chars)")
    if "\x00" in value:
        raise SemanticError(f"{label} value contains NUL")
    return "'" + value.replace("'", "''") + "'"


@dataclass
class DimensionFilter:
    """A query-time predicate on one declared dimension (or the time column).

    ``value`` is a scalar for the comparison operators and a list for ``in`` /
    ``not in``. ``None`` with ``=`` / ``!=`` compiles to ``IS [NOT] NULL``.
    Values are always emitted as escaped literals, never as SQL.
    """

    dimension: str
    op: str = "="
    value: object = None

    def to_dict(self) -> dict:
        return {"dimension": self.dimension, "op": self.op, "value": self.value}

    @classmethod
    def from_any(cls, raw: object) -> DimensionFilter:
        if isinstance(raw, DimensionFilter):
            return raw
        if not isinstance(raw, dict):
            raise SemanticError(f"filter must be a mapping, got {type(raw).__name__}")
        dim = str(raw.get("dimension") or "").strip()
        if not dim:
            raise SemanticError("filter is missing 'dimension'")
        op = str(raw.get("op") or "=").strip().lower()
        op = {"==": "=", "<>": "!=", "not_in": "not in"}.get(op, op)
        return cls(dimension=dim, op=op, value=raw.get("value"))


def _value_literal(value: object, label: str) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        if value != value or value in (float("inf"), float("-inf")):
            raise SemanticError(f"{label} value must be a finite number")
        return repr(value)
    if isinstance(value, (list, tuple, dict)):
        raise SemanticError(f"{label} value must be a scalar")
    return _sql_literal(str(value), label)


def _one_of(col: str, f: DimensionFilter, label: str) -> str:
    """``in`` and ``not in`` a list of values."""
    values = f.value if isinstance(f.value, (list, tuple)) else [f.value]
    # Without a value is one of the names there are, and IN never finds it.
    empty = f"{col} IS NULL" if f.op == "in" and None in values else None
    values = [v for v in values if v is not None]
    if empty and not values:
        return empty
    if not values:
        raise SemanticError(f"{label}: '{f.op}' needs at least one value")
    if len(values) > _MAX_IN_VALUES:
        raise SemanticError(f"{label}: at most {_MAX_IN_VALUES} values")
    items = ", ".join(_value_literal(v, label) for v in values)
    found = f"{col} {'NOT IN' if f.op == 'not in' else 'IN'} ({items})"
    return f"({found} OR {empty})" if empty else found


def _compile_filter(f: DimensionFilter, metric: MetricDef) -> str:
    allowed = list(metric.dimensions)
    if metric.time_dimension:
        allowed.append(metric.time_dimension)
    if f.dimension not in allowed:
        declared = ", ".join(allowed) or "none declared"
        raise SemanticError(
            f"cannot filter metric {metric.name!r} on {f.dimension!r} "
            f"(filterable: {declared})"
        )
    if f.op not in FILTER_OPS:
        raise SemanticError(
            f"invalid filter operator {f.op!r} (use one of: {', '.join(FILTER_OPS)})"
        )
    col = quote_identifier(f.dimension)
    label = f"filter on {f.dimension}"
    if f.op in ("in", "not in"):
        return _one_of(col, f, label)
    if f.value is None:
        if f.op == "=":
            return f"{col} IS NULL"
        if f.op == "!=":
            return f"{col} IS NOT NULL"
        raise SemanticError(f"{label}: '{f.op}' needs a value")
    return f"{col} {f.op} {_value_literal(f.value, label)}"


def compile_metric(
    metric: MetricDef,
    *,
    dimensions: list[str] | None = None,
    grain: str | None = None,
    start: str | None = None,
    end: str | None = None,
    limit: int | None = None,
    where: list[DimensionFilter | dict] | None = None,
    order_by: list[tuple[str, bool]] | None = None,
) -> str:
    """Compile a metric plus query-time options into a SELECT statement.

    Args:
        metric: The metric definition.
        dimensions: Group-by columns; must be a subset of the metric's
            declared dimensions.
        grain: Time bucket (one of :data:`TIME_GRAINS`); requires the metric
            to declare a ``time_dimension``.
        start, end: Inclusive lower / exclusive upper bound on the time
            dimension (any string DuckDB can cast to TIMESTAMP).
        limit: Optional row cap appended as LIMIT.
        where: Query-time dimension filters (see :class:`DimensionFilter`),
            ANDed with the metric's own ``filters``.
        order_by: ``[(field, descending)]`` replacing the default ordering by
            the group-by columns. A field is the metric name, the grain, or
            one of the selected dimensions.
    """
    dimensions = list(dimensions or [])
    for d in dimensions:
        if d not in metric.dimensions:
            declared = ", ".join(metric.dimensions) or "none declared"
            raise SemanticError(
                f"dimension {d!r} is not declared for metric {metric.name!r} "
                f"(declared: {declared})"
            )
    # De-duplicate while preserving order, so "--by region --by region"
    # doesn't produce an ambiguous duplicate column.
    dimensions = list(dict.fromkeys(dimensions))

    if grain is not None and grain not in TIME_GRAINS:
        raise SemanticError(f"invalid grain {grain!r} (use one of: {', '.join(TIME_GRAINS)})")
    if (grain or start or end) and not metric.time_dimension:
        raise SemanticError(
            f"metric {metric.name!r} has no time_dimension; "
            "grain/start/end are not supported"
        )

    # Identifiers are validated at load time but still quoted here: a column
    # called ``group`` or ``order`` is a valid identifier and a reserved word.
    q = quote_identifier
    time_col = q(metric.time_dimension) if metric.time_dimension else None
    select_parts: list[str] = []
    if grain:
        select_parts.append(f"{_period_of(time_col, grain, metric.week_starts)} AS {q(grain)}")
    select_parts.extend(q(d) for d in dimensions)
    select_parts.append(f"{metric.measure} AS {q(metric.name)}")
    n_group = len(select_parts) - 1

    where_parts = [f"({f})" for f in metric.filters]
    for raw in where or []:
        where_parts.append(_compile_filter(DimensionFilter.from_any(raw), metric))
    if start is not None:
        where_parts.append(
            f"{time_col} >= CAST({_sql_literal(start, 'start')} AS TIMESTAMP)"
        )
    if end is not None:
        where_parts.append(
            f"{time_col} < CAST({_sql_literal(end, 'end')} AS TIMESTAMP)"
        )

    table = f"({metric.from_sql}) AS x" if metric.from_sql else ".".join(q(part) for part in metric.model.split("."))
    where_sql = "WHERE " + "\n  AND ".join(where_parts) if where_parts else ""
    if metric.apart:
        select_parts[-1], table = differences.source(metric.measure, metric.apart, table, where_sql, metric.time_dimension, dimensions, q)
        select_parts[-1] += f" AS {q(metric.name)}"
        where_sql = ""
    lines = [
        "SELECT",
        "    " + ",\n    ".join(select_parts),
        "FROM " + table,
    ]
    if where_sql:
        lines.append(where_sql)
    if n_group:
        positions = ", ".join(str(i + 1) for i in range(n_group))
        lines.append(f"GROUP BY {positions}")
    if order_by:
        orderable = [metric.name, *dimensions] + ([grain] if grain else [])
        terms = []
        for field_name, descending in order_by:
            if field_name not in orderable:
                raise SemanticError(
                    f"cannot order by {field_name!r} (use one of: {', '.join(orderable)})"
                )
            terms.append(f"{q(field_name)} {'DESC' if descending else 'ASC'}")
        # Two groups with the same number come in the same order every time.
        ordered = {field_name for field_name, _ in order_by}
        terms += [str(i + 1) for i, key in enumerate([*([grain] if grain else []), *dimensions]) if key not in ordered]
        lines.append("ORDER BY " + ", ".join(terms))
    elif n_group:
        lines.append(f"ORDER BY {positions}")
    if limit is not None:
        if not isinstance(limit, int) or limit <= 0:
            raise SemanticError(f"limit must be a positive integer, got {limit!r}")
        lines.append(f"LIMIT {limit}")
    return "\n".join(lines)

"""What a mark in a chart is made of: the widget's own SQL for that mark, grouped by what its maker chose to come next.

``config.drill_down.by`` lists the steps: ``{"column": "customer_name"}``, ``{"column": "order_date", "grain": "day"}``,
or ``{"rows": true}`` for the rows behind the mark. A viewer sends the values that were pressed and nothing else, so
only columns the maker chose are read, and the query goes the same governed way as the chart itself.
"""

from __future__ import annotations

import re
from typing import Any

import duckdb

from havn.engine.dashboards import placed
from havn.engine.dashboards.queries import _IDENT_RE, _PARAM_RE, _quote_column, build_widget_sql
from havn.engine.governed_query import GovernedQueryError, QueryIdentity, describe_governed_query

GRAINS = ("year", "quarter", "month", "week", "day")
MAX_STEPS = 5
#: What ``${name}`` is while the query is taken apart. ``$`` alone is all the parser knows.
_HELD = "havn_held_"
_TEMPORAL = re.compile(r"^(DATE|TIMESTAMP)", re.IGNORECASE)


class NoDrill(ValueError):
    """The query cannot be shown another way, or the step is not one of the widget's."""


def steps_of(widget: dict) -> list[dict]:
    """The steps a widget's maker chose, without what is not one."""
    chosen = ((widget.get("config") or {}).get("drill_down") or {}).get("by")
    out = []
    for step in chosen if isinstance(chosen, list) else []:
        if not isinstance(step, dict):
            continue
        if step.get("rows") is True:
            out.append({"rows": True})
            break
        column = step.get("column")
        if isinstance(column, str) and _IDENT_RE.match(column):
            out.append({"column": column, **({"grain": step["grain"]} if step.get("grain") in GRAINS else {})})
    return out[:MAX_STEPS]


def _select(sql: str):
    """The query as one plain SELECT over something, or :class:`NoDrill`."""
    import sqlglot
    from sqlglot import exp

    held = _PARAM_RE.sub(lambda m: f"${_HELD}{m.group(1)}", placed.marked(sql).strip().rstrip(";"))
    try:
        tree = sqlglot.parse_one(held, read="duckdb")
    except sqlglot.errors.SqlglotError:
        tree = None
    group = tree.args.get("group") if isinstance(tree, exp.Select) else None
    if not isinstance(tree, exp.Select) or not tree.args.get("from_", tree.args.get("from")) or tree.args.get("distinct") \
            or any(isinstance(e.unalias(), exp.Star) or e.is_star for e in tree.expressions) \
            or (group is not None and any(group.args.get(k) for k in ("rollup", "cube", "grouping_sets"))):
        raise NoDrill("This query cannot be shown another way")
    return tree


def _text(tree) -> str:
    return re.sub(rf"\${_HELD}(\w+)", r"${\1}", tree.sql(dialect="duckdb"))


def _is_measure(expression) -> bool:
    from sqlglot import exp

    return expression.find(exp.AggFunc, exp.Window) is not None


def _step(step: dict) -> tuple[str, str]:
    """``(expression, name in the result)``. The widget editor names a date shown per month ``<column>_month``."""
    column, grain = _quote_column(step["column"]), step.get("grain")
    name = step["column"].rpartition(".")[2]
    return (f"DATE_TRUNC('{grain}', {column})", f"{name}_{grain}") if grain else (column, name)


def drilled(widget: dict, path: list[dict]) -> tuple[dict, dict, dict]:
    """``(widget, values, about)`` one step below the marks in ``path``, each ``{column, value}``.

    The widget has the SQL of that step with a ``${name}`` for each pressed value, and ``values`` fills them in.
    ``about`` says which column gave way to which.
    """
    from sqlglot import exp

    steps = steps_of(widget)
    if not path or len(path) > len(steps):
        raise NoDrill("Nothing comes after this")
    tree, step = _select(widget.get("sql_query") or ""), steps[len(path) - 1]
    names = [e.alias_or_name.lower() for e in tree.expressions]
    pressed = str(path[0].get("column") or "")
    at = names.index(pressed.lower()) if pressed.lower() in names else -1
    if at < 0 or _is_measure(tree.expressions[at]):
        raise NoDrill(f"{pressed} is not something the chart is divided by")

    values: dict[str, Any] = {}
    parted = [tree.expressions[at].unalias().sql(dialect="duckdb"), *(_step(s)[0] for s in steps[:len(path) - 1])]
    conditions = []
    for i, (part, mark) in enumerate(zip(parted, path)):
        if mark.get("value") is None:
            conditions.append(f"({part}) IS NULL")
        else:
            values[f"drill_{i}"] = mark["value"]
            conditions.append(f"({part}) = ${_HELD}drill_{i}")
    grouped = tree.args.get("group") is not None
    out = tree.copy()
    for part in ("having", "qualify", "order", "limit", "offset"):
        out.set(part, None)
    out = out.where(*conditions, dialect="duckdb")
    about = {"from": pressed, "left": len(steps) - len(path)}
    if step.get("rows"):
        out.set("group", None)
        out.set("expressions", [exp.Star()])
        return _with(widget, out), values, {**about, "rows": True, "left": 0}

    expression, name = _step(step)
    kept = [(i, e) for i, e in enumerate(out.expressions)
            if i != at and (_is_measure(e) or (e.unalias().sql(dialect="duckdb") not in (expression, step["column"])
                                               and e.alias_or_name.lower() != name.lower()))]
    before = [e for i, e in kept if i < at]
    after = [e for i, e in kept if i > at]
    out.set("expressions", [])
    out = out.select(*before, exp.alias_(exp.maybe_parse(expression, dialect="duckdb"), name, quoted=True), *after, dialect="duckdb")
    if grouped:
        out.set("group", None)
        out = out.group_by(*[str(i) for i, e in enumerate(out.expressions, 1) if not _is_measure(e)])
    first = next((i for i, e in enumerate(out.expressions, 1) if _is_measure(e)), None)
    place = len(before) + 1
    if step.get("grain"):
        out = out.order_by(str(place))
    elif first:
        out = out.order_by(f"{first} DESC NULLS LAST", dialect="duckdb")
    return _with(widget, out), values, {**about, "to": name, "timed": bool(step.get("grain"))}


def _with(widget: dict, tree) -> dict:
    return {**widget, "sql_query": _text(tree)}


def choices(conn: duckdb.DuckDBPyConnection, sql: str, identity: QueryIdentity, parameters: dict | None = None) -> list[dict]:
    """The columns a chart with this query can be opened by: ``[{column, type, timed}]``, as ``identity`` may read them."""
    from sqlglot import exp

    tree = _select(sql)
    if not any(not _is_measure(e) for e in tree.expressions):
        raise NoDrill("This query is not divided by anything")
    tables = [tree.args.get("from_") or tree.args.get("from"), *(tree.args.get("joins") or [])]
    found: list[tuple[str, str, str]] = []
    for table in tables:
        source = table.this
        name = source.alias_or_name
        if not name or not _IDENT_RE.match(name):
            continue
        one = tree.copy()
        for part in ("group", "having", "qualify", "order", "limit", "offset"):
            one.set(part, None)
        one.set("expressions", [exp.Column(this=exp.Star(), table=exp.to_identifier(name))])
        final, params = build_widget_sql(_text(one), None, parameters)
        try:
            columns, types, _ = describe_governed_query(conn, final, identity, params=params or None)
        except GovernedQueryError as e:
            if e.status_code == 403:
                raise
            continue
        found += [(name, c, t) for c, t in zip(columns, types)]
    once = {c.lower() for _, c, _ in found if [f[1].lower() for f in found].count(c.lower()) == 1}
    out = []
    for name, column, kind in found:
        full = column if column.lower() in once else f"{name}.{column}"
        if _IDENT_RE.match(full):
            out.append({"column": full, "type": kind, "timed": bool(_TEMPORAL.match(kind))})
    return out

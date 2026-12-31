"""The rows behind one mark of a chart: the bar "Oslo", the month of March.

A saved answer has a query of its own for the rows it was added up from, and they are read for everything the mark is
made of: all the months of one customer, all the customers of one month. A metric has the rows of its model, and a
widget with SQL of its own the rows its query reads. All of it with the period and the choices on the page, and read
as whoever looks, so what is hidden from them is hidden here too.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

import sqlglot
from sqlglot import exp

from havn.engine.ai.spec import QuerySpec, spec_of
from havn.engine.dashboards import numbered, store
from havn.engine.dashboards.drill import NoDrill, drilled
from havn.engine.dashboards.naming import word_for
from havn.engine.dashboards.queries import EMPTY
from havn.engine.dashboards.widget import config_of
from havn.engine.dashboards.windows import Range
from havn.engine.governed_query import GovernedQueryError
from havn.engine.semantic import DimensionFilter
from havn.engine.wizard.numbers import small_groups
from havn.engine.wizard.saved import answers

logger = logging.getLogger("havn.engine.dashboards.marks")

MOST_ROWS = 1000


class NoRows(ValueError):
    """There are no rows to show: ``why`` is a key in copy.py."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


def rows_behind(run, widget: dict, column: str, value: Any, also: list[tuple[str, Any]] = ()) -> dict:
    """``{columns, column_types, rows, row_count, truncated}`` of the mark ``column`` = ``value`` of ``widget``. ``also`` is
    what else names it, for a line of a table that is split by more than one thing."""
    if store.source_of(widget) == "sql":
        if also:
            raise NoRows("rows.none")
        return _of_query(run, widget, column, value)
    return _of_answer(run, widget, [(column, value), *also])


def _of_query(run, widget: dict, column: str, value: Any) -> dict:
    if run.user.get("on_page") and run.about_people(run.tables_behind(widget)):
        raise NoRows("rows.few")
    config = {**config_of(widget), "drill_down": {"enabled": True, "by": [{"rows": True}]}, "showSummary": False}
    try:
        below, values, _ = drilled({**widget, "config": config, "widget_type": "table"}, [{"column": column, "value": value}])
    except NoDrill as e:
        raise NoRows("rows.none") from e
    run.parameters = {**run.parameters, **values}
    got = run.result(below, row_cap=MOST_ROWS)
    if got.get("undated") and not run.result(widget, row_cap=1).get("undated"):
        # The date the chart follows is not in the rows, and these would be the rows of all time.
        raise NoRows("rows.none")
    return {k: got.get(k) for k in ("columns", "column_types", "rows", "row_count", "truncated", "unfiltered", "why")}


def _of_answer(run, widget: dict, named: list[tuple[str, Any]]) -> dict:
    answer = run.source(widget)
    if answer is None:
        raise NoRows("rows.none")
    if small_groups.RULE in answer:
        raise NoRows("rows.few")
    got = run.figures(widget)
    if got["problem"]:
        raise GovernedQueryError(403 if got["problem"] == "hidden" else 400, "The figure could not be read")
    spec = QuerySpec.from_dict(answer["spec"])
    reader = run.reader(answer, widget)
    metric = run.metrics.get(reader.metric)
    dates, picked = Range(got.get("from"), got.get("to")), []
    for column, value in named:
        dimension = next((d for d in (metric.dimensions if metric else []) if d.lower() == column.rsplit(".", 1)[-1].lower()), None)
        if dimension is not None:
            picked.append(DimensionFilter(dimension, "=", _as_stored(reader, dates, dimension, value, run.locale)))
        elif (step := got.get("grain") or spec.grain) and (month := run.bucket(str(step), value)):
            dates = month
        else:
            raise NoRows("rows.none")
    sql = reader.sql(dates, metrics=[reader.metric], order_by=[], filters=[*spec.filters, *picked])
    rows = _through_drill(answer, reader, sql) or _of_model(sql)
    if rows is None:
        raise NoRows("rows.none")
    out = answers.read_rows(run.conn, rows, run.user, limit=MOST_ROWS)
    return {**out, "masked": answers.masked_columns(run.conn, run.project_dir, rows, out["columns"], run.user, out["rows"])}


def _as_stored(reader, dates: Range, dimension: str, value: Any, locale: str) -> Any:
    """The name in the data that ``value`` is written for: "Wages" stands for "Lønn"."""
    if not isinstance(value, str):
        return value
    there = [row[0] for row in reader.rows(reader.sql(dates, metrics=[reader.metric], dimensions=[dimension], grain=None, order_by=[]))["rows"]]
    if None in there and value not in there and value == word_for(None, False, locale):
        return None
    said = numbered.names(there, dimension in (reader.answer.get("numbered") or []), locale, dimension)
    return value if value in there else next((raw for raw, name in said.items() if name == value), value)


def pressed(run, click: dict) -> Any:
    """What the mark in ``click`` asks of the charts that follow it, looked up once for each."""
    if (key := repr(sorted(click.items()))) not in run.pressed:
        run.pressed[key] = _asked(run, click)
    return run.pressed[key]


def _asked(run, click: dict) -> Any:
    """The value of a mark as the filter the page has on its column would say it."""
    column, value, kind = click["column"], _meant(run, click), run.filter_types.get(click["column"])
    if kind == "toggle" and value is False:
        return [False]
    if kind == "number_range" and value != EMPTY:
        return {"min": value, "max": value}
    dates = run.bucket(column, value, {column.rsplit(".", 1)[-1].lower()}) if kind == "date_range" else None
    return {"from": dates.start.isoformat(), "to": (dates.end - timedelta(days=1)).isoformat()} if dates else value


def _meant(run, click: dict) -> Any:
    """What a mark stands for in the data: True for "Ja", :data:`EMPTY` for the rows without a value."""
    column, value = click["column"].rsplit(".", 1)[-1].lower(), click["value"]
    if value is None:
        return EMPTY
    widget = next((w for w in run.dashboard.get("widgets") or [] if w["id"] == click["widget"]), None)
    if not isinstance(value, str) or widget is None or store.source_of(widget) == "sql":
        return value
    answer = run.source(widget) or {}
    metric = run.metrics.get(str(spec_of(answer).metric))
    dimension = next((d for d in (metric.dimensions if metric else []) if d.lower() == column), None)
    if dimension is None:
        return value
    try:
        found = _as_stored(run.unchosen(answer), Range(None, None), dimension, value, run.locale)
    except GovernedQueryError:
        return value
    return EMPTY if found is None else found.isoformat() if isinstance(found, date) else found


def _through_drill(answer: dict, reader, groups_sql: str) -> str | None:
    """The answer's own query for rows, for each of the groups the mark is made of."""
    drill = answer.get("drill") or {}
    params = [str(p) for p in drill.get("params") or []]
    grain = reader.spec.grain
    known = {*(str(d) for d in reader.spec.dimensions), *(["period"] if grain else [])}
    if not drill.get("sql") or not set(params) <= known:
        return None
    try:
        rows, groups = (sqlglot.parse_one(s, read="duckdb") for s in (str(drill["sql"]), groups_sql))
    except sqlglot.errors.SqlglotError:
        return None
    if not isinstance(rows, exp.Select) or rows.args.get("limit"):
        return None
    order = rows.args.get("order")
    rows.set("order", None)

    def filled(node):
        if not isinstance(node, (exp.Placeholder, exp.Parameter)):
            return node
        return exp.column(grain if node.name == "period" else node.name, "_group", quoted=True)

    keys = [exp.column(grain if p == "period" else p, quoted=True) for p in params]
    named = exp.select(*(keys or [exp.Literal.number(1).as_("one")])).distinct().from_(groups.subquery("_all")).subquery("_group")
    rows = rows.transform(filled)
    shown = {e.alias_or_name.lower() for e in rows.expressions}
    out = exp.select("_row.*").from_(named).join(
        exp.Lateral(this=rows.subquery(), alias=exp.TableAlias(this=exp.to_identifier("_row"))), join_type="cross")
    if order is not None and all(isinstance(o.this, exp.Column) and o.this.name.lower() in shown for o in order.expressions):
        out.set("order", exp.Order(expressions=[exp.Ordered(this=exp.column(o.this.name, "_row", quoted=True), desc=o.args.get("desc")) for o in order.expressions]))
    return out.sql(dialect="duckdb")


def _of_model(sql: str) -> str | None:
    """The rows of the metric's model that ``sql`` adds up."""
    tree = sqlglot.parse_one(sql, read="duckdb")
    if not isinstance(tree, exp.Select) or tree.ctes:
        return None
    for part in ("group", "having", "qualify", "order", "limit", "distinct"):
        tree.set(part, None)
    tree.set("expressions", [exp.Star()])
    return tree.sql(dialect="duckdb")

"""What every widget of a dashboard shows, whatever it takes its numbers from.

A widget with SQL of its own runs that SQL with the viewer's filters and
parameters bound (:mod:`.queries`). A widget that shows a saved answer or a
metric has no SQL: the answer's own spec is compiled again with the period's
dates, by the compiler the answer page uses, and read through the same
governed path. A total over twelve months is the metric over those rows,
never a sum of other figures, so a share or a closing balance is right too.

:class:`DashboardRun` is one opening of a dashboard: who looks, which period,
which filters. Its two outputs are the same numbers in two shapes: ``result``
gives a widget's columns and rows (the editor, published pages, reports) and
``view`` gives tiles in words and figures (the simple view).
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import logging
from collections.abc import Callable
from decimal import Decimal
from functools import cached_property
from pathlib import Path
from typing import Any

from havn.engine import account_names, differences, looks
from havn.engine.currency import project_currency, with_currency
from havn.engine.dashboards import filter_choices, layout, look, numbered, pictures, placed, relations, store, subtotals, themes, totals, upstream
from havn.engine.dashboards.forms import (
    SPLITS,
    STEPS,
    adds_up,
    along_of,
    asked_rows,
    chosen_rows,
    cut,
    default_form,
    drawn_as,
    ends,
    fit_form,
    fit_step,
    form_of,
    forms_for,
    metrics_of,
    names_of,
    order_of,
    ordered,
    orders_for,
    rest_of,
    rows_of,
    height_of,
    size_of,
    steps_for,
    stored_as,
    title_per,
    title_rows,
)
from havn.engine.dashboards.windows import (
    DAYS,
    DEFAULT_PERIOD,
    Range,
    Window,
    applies,
    on_buckets,
    resolve,
    shown_in,
    valid_period,
    widened,
    workspace_today,
    year_window,
)
from havn.engine.dashboards.queries import (
    _DATE_RE,
    _PARAM_RE,
    WIDGET_ROW_CAP,
    _infer_type,
    _quote_column,
    declared_filter_types,
    declared_parameters,
    months_with_rows,
    normalize_filter_value,
    period_column,
    where_filters_fit,
    run_widget_query,
    runs_query,
    dashboard_freshness,
    widget_table_refs,
)
from havn.engine.dashboards.measure import measure_first
from havn.engine.governed_query import GovernedQueryError, QueryIdentity, describe_governed_query, run_governed_query
from havn.engine.sharing import strip_sql
from havn.engine.wizard import answers, as_it_stood, coverage, house, missing, money, small_groups, whole, who_sees, within
from havn.engine.wizard.figures import percent_of
from havn.engine.wizard.fixed_dates import the_time, window_of
from havn.engine.wizard.periods import MONTHS_IN, add_months, aligned, stands_for

logger = logging.getLogger("havn.engine.dashboards")

#: Rows of a table and bars of a bar chart on a tile, unless the question or the tile names a number. A few more, or
#: a list in an order of its own, are shown whole: :func:`.forms.ends`.
TILE_ROWS = 8
#: More points than this are read in a longer step.
MAX_POINTS = 62
#: Points before the newest one on a tile the period does not reach.
FREE_POINTS = 24
#: Rows of a widget's own SQL in a table. A chart adds them up, so it is made from as many as in the engineer view.
SQL_TILE_ROWS = 1000

#: Periods that end today or where the data ends: what is owed is then what is owed now.
_ROLLING_ON = ("last12", "last12_now", "this_year", "all", "today", "this_week", "last7", "this_month")

_COARSER = {"day": ("week", "month"), "week": ("month",)}


#: The number over a chart and what stands with it, the same in both views.
_FIGURE = ("value", "of", "lead", "opening", "called", "among", "also", "share", "unfinished", "left_out", "mark", "fixed", "about", "as_of", "so_far", "over", "than_usual", "left", "held", "held_before", "apart")


class SourceGone(LookupError):
    """The answer or metric a widget shows is no longer there."""


# ---------------------------------------------------------------------------
# What a widget refers to
# ---------------------------------------------------------------------------


def _metric_spec(widget: dict, metric) -> dict:
    """The split of a metric widget: what its settings say, else per month, else per first dimension."""
    asked = (widget.get("config") or {}).get("spec")
    if isinstance(asked, dict):
        dims = [d for d in asked.get("dimensions") or [] if d in metric.dimensions]
        grain = asked.get("grain") if metric.time_dimension else None
        return {"metrics": [metric.name], "dimensions": dims, "grain": grain if grain in STEPS else None}
    if metric.time_dimension:
        return {"metrics": [metric.name], "dimensions": [], "grain": "month"}
    return {"metrics": [metric.name], "dimensions": metric.dimensions[:1], "grain": None}


def resolve_source(widget: dict, project_dir: Path, metrics: dict) -> dict:
    """The answer behind ``widget``, or a metric in the shape of one. Raises SourceGone."""
    ref = str(widget.get("source_ref") or "")
    if store.source_of(widget) == "answer":
        try:
            return answers.load_answer(project_dir, ref)
        except KeyError:
            raise SourceGone(ref) from None
    metric = metrics.get(ref)
    if metric is None:
        raise SourceGone(ref)
    return {"slug": None, "title": metric.label or ref.replace("_", " ").capitalize(), "spec": _metric_spec(widget, metric),
            "models": [metric.model], "unit": metric.unit or None,
            "labels": {"en": {metric.name: metric.label}} if metric.label else {}}


def models_behind(widgets: list[dict], project_dir: Path, metrics: dict) -> set[str]:
    """Every model the widgets read, lower case."""
    out: set[str] = set()
    for w in widgets:
        if not runs_query(w):
            continue
        if store.source_of(w) == "sql":
            out.update(widget_table_refs(w.get("sql_query") or ""))
            continue
        try:
            out.update(str(m).lower() for m in resolve_source(w, project_dir, metrics).get("models") or [])
        except SourceGone:
            continue
    return out


# ---------------------------------------------------------------------------
# Reading one answer
# ---------------------------------------------------------------------------


class Unreadable(Exception):
    """The number came back as something else: a mask replaced it."""


def _day(value: Any) -> _dt.date:
    return _dt.date.fromisoformat(str(value)[:10])


def _number(value: Any) -> Any:
    if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float, Decimal))):
        raise Unreadable()
    return value


class Reader:
    """One answer, read as ``user`` in any range of dates."""

    def __init__(self, conn, answer: dict, metrics: dict, user: dict, filters: list | None = None,
                 locale: str = "en", cover: coverage.Coverage | None = None) -> None:
        self.conn, self.answer, self.metrics, self.user = conn, answer, metrics, user
        self.filters, self.locale = filters or [], locale
        self.spec = answer.get("spec") or {}
        self.metric = str((self.spec.get("metrics") or [""])[0])
        self.grain: str | None = self.spec.get("grain")
        #: The day the weeks of its number begin on, 0 for Monday.
        self.week_starts: int = metrics[self.metric].week_starts if self.metric in metrics else 0
        self.units = pictures.units_of(answer, metrics, locale)
        #: The currency its amounts are written in, once somebody has said which.
        self.currency: str | None = None
        #: The project, for a page that can open what a chart has no room for.
        self.opens: Path | None = None
        #: The spec each query was made from, for the rule about small groups.
        self._specs: dict[str, Any] = {}
        #: Whether something was left out of what has been read because it is about too few persons.
        self.few = False
        #: Conditions on the rows of the tables it reads, by table: what a relation has carried there.
        self.rows_of: dict[str, relations.Rows] = {}
        #: How many of the names in :meth:`parts` that is.
        self.unshown = 0
        #: Which days the data behind the numbers has. Nothing is compared with a period outside them.
        self.cover = cover

    def sql(self, r: Range | None = None, **changes: Any) -> str:
        """The answer's spec with ``changes``, in the part of ``r`` its own dates allow."""
        from havn.engine.ai.spec import QuerySpec, compile_spec

        spec = QuerySpec.from_dict(self.spec)
        spec.limit = None
        for name, value in changes.items():
            setattr(spec, name, value)
        spec.filters = [*spec.filters, *self.filters]
        r = r or Range()
        if spec.grain is None and self.answer.get("balance") and self.grain:
            # What is owed at the end of each month is not added up: the last month in the range is the number.
            days = [d for d, _ in self.series(self.grain, r)]
            r = Range(max([d for d in (r.start, *days[-1:]) if d], default=None), r.end)
        spec.start = max((str(x) for x in (spec.start, r.start) if x), default=None)
        spec.end = min((str(x) for x in (spec.end, r.end) if x), default=None)
        if spec.start and spec.end and spec.start >= spec.end:
            # The answer's own dates and the range do not meet: nothing, rather than a wrong range.
            spec.start = spec.end
        sql = compile_spec(spec, self.metrics)
        sql = relations.narrowed(sql, self.rows_of) if self.rows_of else sql
        self._specs[sql] = spec
        return sql

    def rows(self, sql: str, limit: int = answers.RESULT_ROW_CAP) -> dict:
        got = answers.read_rows(self.conn, sql, self.user, limit=limit)
        if sql in self._specs:
            got = small_groups.hide(self.conn, self.answer, self.metrics, self._specs[sql], got, self.locale)
            self.few = self.few or bool(got.get("few"))
            got["rows"] = numbered.from_the_first_day(got, self._specs[sql].order_by, self.week_starts)
        return got

    def total(self, r: Range | None = None, metric: str | None = None) -> Any:
        """The answer's first number, or ``metric``, with every split taken away; None when there is nothing in ``r``."""
        rows = self.rows(self.sql(r, metrics=[metric or self.metric], dimensions=[], grain=None, order_by=[]))["rows"]
        return _number(rows[0][-1]) if rows else None

    def series(self, grain: str, r: Range | None = None) -> list[tuple[_dt.date, Any]]:
        """The first number per ``grain``, oldest first."""
        from havn.engine.ai.spec import OrderTerm

        sql = self.sql(r, metrics=[self.metric], dimensions=[], grain=grain, order_by=[OrderTerm(grain, "desc")])
        return [(_day(row[0]), _number(row[-1])) for row in reversed(self.rows(sql)["rows"]) if row[0] is not None]

    @property
    def dated(self) -> bool:
        """Whether a stretch of dates can be read from an answer that names no step of time.

        Every number in it has dates, and it is added up over them. What stands at the end of a month, such as
        what customers owe, is not: it is as it stands now.
        """
        named = [self.metrics.get(str(m)) for m in self.spec.get("metrics") or []]
        return bool(named) and all(m is not None and m.time_dimension for m in named) and not self.answer.get("balance")

    def covers(self, r: Range) -> bool:
        """Whether the data has all of ``r``, as far as is known."""
        return self.cover is None or r.start is None or r.end is None or self.cover.whole(r.start, r.end)

    def finest(self) -> str:
        """The longest stretch of time one row of the answer's model covers, at most the answer's own.

        An answer per quarter can be built from a model with one row per
        quarter, and then there is no number for a month in it.
        """
        candidates = {"year": ("year", "quarter"), "quarter": ("quarter",)}.get(str(self.grain), ())
        days = [d for d, _ in self.series("day")] if candidates else []
        return next((u for u in candidates if days and all(aligned(d, u) for d in days)), "month")

    def rows_per(self) -> str:
        """The longest stretch of time one row of the answer's model covers; ``day`` when it holds dates of every kind."""
        days = [d for d, _ in self.series("day")]
        return stands_for(days, getattr(self.metrics.get(self.metric), "time_dimension", None))

    def parts(self, r: Range | None = None) -> list[tuple[Any, Any]]:
        """The first number per value of the first dimension, in the answer's own order or largest first."""
        from havn.engine.ai.spec import OrderTerm

        dim = str(self.spec["dimensions"][0])
        got = self.rows(self.sql(r, metrics=[self.metric], dimensions=[dim], grain=None,
                                 order_by=self.ordering({dim, self.metric}) or [OrderTerm(self.metric)]))
        self.unshown = len(got.get("few") or [])
        return [(row[0], _number(row[-1])) for row in got["rows"] if row[-1] is not None]

    def table(self, r: Range | None, project_dir: Path, locale: str, step: str | None = None, rows: int | None = None, config: dict | None = None,
              summed: dict | None = None) -> dict:
        """The first rows: per period when time is the answer's only split or ``step`` says so, else added up over ``r``.
        ``summed`` is the settings of a table with a line of totals."""
        from havn.engine.ai.spec import OrderTerm
        from havn.engine.wizard import money, openings
        from havn.engine.wizard.flows.new_question import _json_value, summed_columns, table_payload
        from havn.engine.wizard.plan import column_labels

        dims = list(self.spec.get("dimensions") or [])
        grain = step or (None if dims else self.grain)
        named = {*dims, *(self.spec.get("metrics") or []), *([grain] if grain else [])}
        order = self.ordering(named) or [OrderTerm(grain or self.metric)]
        if grain and dims and order[0].field != grain:
            order = [OrderTerm(grain), *(o for o in order if o.field != grain)]
        sql = self.sql(r, grain=grain, order_by=order)
        got = self.rows(sql)
        got["masked"] = answers.masked_columns(self.conn, project_dir, sql, got["columns"], self.user, got["rows"])
        openings.asked_first(self.answer, got)
        own = "own" if order[0].field in (*dims, grain) else "desc"
        payload = table_payload(got, column_labels(self.answer, locale), self.answer.get("numbered"), locale, summed_columns(self.answer, self.metrics),
                                money.columns(self.answer, self.metrics, locale, project_dir))
        adds = [i for i, c in enumerate(payload["columns"]) if c.get("adds")]
        if len(adds) > 1 and len(payload["rows"]) > 1 and not got["truncated"]:
            # One number alone has its sum in the figure above. Of all rows, also those that are not shown.
            of_all = whole.shares(self.conn, self.answer, self.metrics, self.user, self._specs[sql], got)
            payload["sums"] = [_json_value(sum(row[i] for row in got["rows"] if row[i] is not None)) if i in adds else _json_value(of_all.get(payload["columns"][i]["name"]))
                               for i in range(len(payload["columns"]))]
        if summed is not None:
            payload["totals"], payload["total_by"] = self.totals(payload, r, summed)
        numbers = self._follow(payload, got["rows"], [c.lower() for c in got["columns"]])
        most, every = TILE_ROWS, payload["rows"]
        if not payload["truncated"] and not got.get("few"):
            names, shown = [c["name"] for c in payload["columns"]], [c for c in payload["columns"] if not c.get("hidden")]
            divides = subtotals.dividing(names, [str(c["type"]) for c in payload["columns"]], every, {c["name"] for c in payload["columns"]} - {c["name"] for c in shown})
            asked = totals.asked(config or {})
            how = [(asked.get(c["name"]) or {}).get("how") or ("sum" if c.get("adds") else "none") for c in payload["columns"]]
            every, per = subtotals.put_together(names, every, (config or {}).get(subtotals.BY), how, [c.get("label") for c in payload["columns"]])
            if divides:
                payload["divides"] = divides
            if per and per["by"] in divides:
                per, _ = subtotals.settled(names, [c.get("label") for c in payload["columns"]], payload["rows"], numbers, how, per, set(names) - {c["name"] for c in shown})
                if gone := payload["dropped"]:
                    per = {**per, "sums": [[v, [None if names[i] in gone else s for i, s in enumerate(sums)]] for v, sums in per["sums"]]}
                payload["per"], most, own = per, subtotals.ROWS, "own"
            else:
                every = payload["rows"]
        payload.pop("dropped")
        # Whether a name has a number for the sorting takes all of them to see.
        payload["rows"] = cut(every, ends(self.answer if not grain and not payload.get("per") else {}, len(every), own, most, rows))
        return payload

    def _follow(self, payload: dict, rows: list[list], names: list[str]) -> list:
        """Lets the sums of the table stand beside each other: that of a difference is of all of the one less all of the
        other, and ``without`` says which rows have only one of them. ``dropped`` are the columns that have none. Returns
        the numbers of each column, None for one that has no sum."""
        payload["dropped"] = []
        if payload["truncated"] or self.few:
            return []
        columns, metrics = payload["columns"], self.spec.get("metrics") or []
        numbers = [[differences.number(row[names.index(c["name"].lower())]) for row in rows] if c["name"] in metrics and not c.get("hidden") else None for c in columns]
        hidden = {c["name"] for c in columns if c.get("hidden")}
        adds = [sum(v for v in n if v is not None) if n and c.get("adds") else None for c, n in zip(columns, numbers)]
        for key in [k for k in ("sums", "totals") if payload.get(k)] or [None]:
            totals_now = adds if key is None else [differences.number(v) for v in payload[key]]
            settled, without, dropped = differences.of_table([c["name"] for c in columns], [c.get("label") for c in columns], payload["rows"], numbers, totals_now,
                                                             payload["total_by"] if key == "totals" else ["sum" if c.get("adds") else "none" for c in columns], hidden)
            if key:
                payload[key] = [v if was == now else now for v, was, now in zip(payload[key], totals_now, settled)]
            if without:
                payload["without"] = without
            if dropped:
                payload["dropped"] += [columns[i]["name"] for i in dropped if columns[i]["name"] not in payload["dropped"]]
        return numbers

    def totals(self, table: dict, r: Range | None, config: dict) -> tuple[list, list]:
        """What each column of ``table`` comes to in ``r``, and how: an average is of the rows, and the rest is read for all of them at once."""
        asked, out, by = totals.asked(config), [], []
        whole = len(table["rows"]) >= table["row_count"]
        for i, c in enumerate(table["columns"]):
            name = c["name"]
            how = (asked.get(name) or {}).get("how") or ("none" if name not in (self.spec.get("metrics") or []) else "sum" if c.get("adds") else "again")
            known = [n for row in table["rows"] if (n := _number(row[i])) is not None] if how in ("sum", "avg") and whole else []
            if name not in (self.spec.get("metrics") or []) or c.get("hidden") or how == "none":
                out.append(None)
            elif how == "again" or (how == "sum" and c.get("adds")):
                out.append(self.total(r, name))
            else:
                out.append(sum(known) / (len(known) if how == "avg" else 1) if known else None)
            by.append(how)
        return ([None] * len(out) if self.few else out), by

    def ordering(self, named: set[str]) -> list:
        """The answer's own order, as far as it is by one of ``named``."""
        from havn.engine.ai.spec import QuerySpec

        return [o for o in QuerySpec.from_dict(self.spec).order_by if o.field in named]


# ---------------------------------------------------------------------------
# Figures in a period
# ---------------------------------------------------------------------------


def _next(day: _dt.date, grain: str) -> _dt.date:
    if grain in ("day", "week"):
        return day + _dt.timedelta(days=1 if grain == "day" else 7)
    return add_months(day, MONTHS_IN[grain])


def _filled(points: list[tuple[_dt.date, Any]], grain: str) -> list[tuple[_dt.date, Any]]:
    """``points`` with None where the data has no row. Days are left as they are: a shop is closed on Sundays."""
    if grain == "day" or len(points) < 2:
        return points
    held, out, at = dict(points), [], points[0][0]
    while at <= points[-1][0]:
        out.append((at, held.get(at)))
        at = _next(at, grain)
    return out


def _inside(points: list[tuple[_dt.date, Any]], r: Range) -> list[tuple[_dt.date, Any]]:
    return [p for p in points if (r.start is None or p[0] >= r.start) and (r.end is None or p[0] < r.end)]


def _change(kind: str, now: Any, before: Any, r_now: Range, r_then: Range) -> dict | None:
    if now is None or before is None:
        return None
    return {"kind": kind, "difference": now - before, "previous": before,
            "percent": percent_of(now - before, before),
            "now": [r_now.start, r_now.end], "then": [r_then.start, r_then.end]}


def _newest(reader: Reader, history: list[tuple[_dt.date, Any]], grain: str, today: _dt.date) -> dict:
    """The newest number, as on the answer's own page.

    A year or a quarter that is still running is not held against a whole one: that would look like a fall.
    """
    at, value = history[-1]
    # The range goes with the figure, so that a split under it adds up to it.
    out: dict[str, Any] = {"in_period": False, "value": value, "grain": grain, "mark": at, "range": Range(at, _next(at, grain)),
                           "from": at, "to": _next(at, grain), "points": history[-FREE_POINTS:]}
    if len(history) > 1 and not (grain in ("quarter", "year") and out["to"] > today):
        was, before = history[-2]
        # Part of a month against a whole one would look like a fall.
        if grain == "day" or (reader.covers(Range(was, _next(was, grain))) and reader.covers(out["range"])):
            out["change"] = _change("before", value, before, Range(at), Range(was, at))
            if grain == "month" and (ago := dict(history).get(add_months(at, -12))) is not None and reader.covers(Range(add_months(at, -12), add_months(at, -11))):
                out["year_change"] = _change("before", value, ago, Range(at), Range(add_months(at, -12), add_months(at, -11)))
    return out


def _per_year(reader: Reader, history: list[tuple[_dt.date, Any]], period: Window, today: _dt.date) -> dict:
    """One year as the figure, and every year up to it beside each other.

    A year that is still running is held against the same months of the year
    before, which takes rows shorter than a year behind the answer.
    """
    grain = reader.finest() if reader.grain in ("quarter", "year") else str(reader.grain)
    years = history if reader.grain == "year" else reader.series("year")
    if grain == "year" and period.kind not in ("this_year", "last_year", "year"):
        return {**_newest(reader, years, "year", today), "in_period": period.kind == "all"}
    rows = history if grain == reader.grain else reader.series(grain)
    days = [d for d, _ in rows]
    last = _next(max([d for d in days if d <= today] or days), grain) - _dt.timedelta(days=1)
    year = (period.range.start.year if period.range.start and period.kind != "last12" else last.year)
    out = _in_range(reader, rows, year_window(year, today, last), grain)
    if out["points"]:
        out.update(points=[p for p in years if p[0].year <= year], mark=_dt.date(year, 1, 1), grain="year")
    return {**out, "in_period": period.kind != "last12"}


def _timed(reader: Reader, history: list[tuple[_dt.date, Any]], period: Window, step: str | None = None,
           today: _dt.date | None = None) -> dict:
    """Figure, change and points of an answer with a time in it, in ``period`` and per ``step``."""
    grain = str(reader.grain)
    step, today = step or grain, today or _dt.date.today()
    if period.kind == "custom":
        return _own_dates(reader, period, step)
    if step == "year" and period.kind not in ("month", "quarter"):
        return _per_year(reader, history, period, today)
    if step != grain and applies(period.kind, step):
        grain, history = step, reader.series(step)
    if not applies(period.kind, grain) and applies(period.kind, finer := reader.finest()):
        # Per year, from rows per month: a month of it can be read.
        grain, history = finer, reader.series(finer)
    return _in_range(reader, history, period, grain) if applies(period.kind, grain) else _newest(reader, history, grain, today)


def _in_range(reader: Reader, history: list[tuple[_dt.date, Any]], period: Window, grain: str) -> dict:
    """What ``history``, the numbers per ``grain``, says in ``period``."""
    r = shown_in(period.range, grain, reader.week_starts)
    inside = _inside(history, r)
    out: dict[str, Any] = {
        "in_period": True, "range": r, "value": reader.total(r) if inside else None, "grain": grain, "mark": None,
        "from": inside[0][0] if inside else r.start, "to": _next(inside[-1][0], grain) if inside else r.end}
    if inside and r.start and period.range.start and r.start > period.range.start:
        # The start of the period is in a quarter it only has a part of, which no column is drawn for.
        out["starts_late"] = Range(period.range.start, r.start)
    if period.now and period.then and inside:
        now, then, kind = period.now, period.then, period.kind
        if r.start != period.range.start:
            # Four quarters are held against the same months of the year before, as far as this one has come.
            now, kind = Range(r.start, now.end), "this_year"
            then = Range(add_months(now.start, -12), add_months(now.end, -12))
        unit, first = grain, history[0][0]
        if grain == "quarter" and (unit := reader.finest()) == "month":
            # A quarter the data begins or ends in the middle of still has whole months to hold against each other.
            first = reader.series("month")[0][0]
        now, then = on_buckets(now, unit, reader.week_starts), on_buckets(then, unit, reader.week_starts)
        # One row per year holds the whole of it, and cannot be held against a part of one.
        comparable = now.start < now.end and (unit != "year" or aligned(now.end, "year"))
        if then.start and first <= then.start and comparable and reader.covers(then):
            value = out["value"] if now == r else reader.total(now)
            out["change"] = _change(kind, value, reader.total(then), now, then)
        elif then.start and first > then.start and comparable:
            out["begins"] = first
        ago = Range(add_months(now.start, -12), add_months(now.end, -12)) if comparable and kind in ("month", "quarter") else None
        if ago and first <= ago.start and reader.covers(ago):
            out["year_change"] = _change("year", out["value"] if now == r else reader.total(now), reader.total(ago), now, ago)
    if period.kind == "month" and grain == "month" and inside:
        # One column alone shows nothing, so the year before it stands beside it.
        out["points"] = _inside(history, Range(add_months(period.range.start, -11), period.range.end))
        out["mark"] = inside[-1][0]
    else:
        out["points"] = inside
    return _readable(reader, out, r)


def _deviates(reader: Reader, r: Range | None, value: Any, locale: str) -> bool:
    """Whether the figure is the difference from a budget the answer has beside it."""
    from havn.engine.wizard import budgeted

    try:
        return bool((budgeted.against(reader.answer, reader.metrics, value, lambda name: reader.total(r, name), locale) or {}).get("deviates"))
    except Unreadable:
        return False


def unfinished(reader: Reader, at: _dt.date | None, grain: str | None, today: _dt.date) -> dict | None:
    """``{"at", "until", "day"}`` when the period that begins at ``at`` is still running: it holds the months before
    ``until``, or None there when nothing shorter is known. ``day`` is then the last one there is something in. A running period is no fall from a whole one."""
    if at is None or grain not in MONTHS_IN or grain == "week" or _next(at, grain) <= today:
        return None
    until = None
    if grain in ("quarter", "year") and (unit := reader.finest() if reader.grain in ("quarter", "year") else "month") != grain:
        months = [d for d, _ in reader.series(unit, Range(at, _next(at, grain)))]
        until = _next(months[-1], unit) if months else None
        until = None if until == _next(at, grain) else until
    return {"at": at, "until": until, "day": reader.cover.upto(at, _next(at, grain), today) if reader.cover and not until else None}


def _readable(reader: Reader, out: dict, r: Range) -> dict:
    """``out`` with its points in a longer step when there are more than can be read."""
    for longer in _COARSER.get(out["grain"], ()):
        if len(out["points"]) <= MAX_POINTS:
            break
        out["points"], out["grain"] = reader.series(longer, r), longer
    return out


def _own_dates(reader: Reader, period: Window, grain: str) -> dict:
    """What the answer says between two dates someone chose.

    Rows with a day each are read for exactly those dates. A row per month
    cannot be cut, so the dates are then moved out to whole months, and
    ``from`` and ``to`` say which.
    """
    unit = reader.rows_per()

    def whole(r: Range) -> Range:
        return r if unit == "day" else widened(r, unit)

    r = whole(period.range)
    points = reader.series(grain, r)
    out: dict[str, Any] = {
        "in_period": True, "range": r, "value": reader.total(r) if points else None, "grain": grain, "mark": None,
        "points": points, "whole_only": unit if r != period.range else None, "from": r.start or (points[0][0] if points else None),
        "to": r.end or (_next(points[-1][0], grain) if points else None)}
    if period.now and period.then and points:
        # A week that is not over is held against as many days of the one before. Days cut from months say nothing.
        now, then = whole(period.now), whole(period.then)
        first = reader.series(unit)
        if then.start and first and first[0][0] <= then.start and reader.covers(then) \
                and (period.id not in DAYS or unit == "day" and reader.covers(now)):
            out["change"] = _change("custom", out["value"] if now == r else reader.total(now), reader.total(then), now, then)
    return _readable(reader, out, r)


def _added_up(reader: Reader, period: Window) -> dict:
    """What an answer with no step of time in it says in ``period``: its numbers added up over those dates.

    As in :func:`_own_dates`, a row per month cannot be cut, so dates someone chose are moved out to whole
    months. The figure is held against the stretch before only where nothing had to be moved.
    """
    unit = reader.rows_per()
    step = "month" if unit == "day" else unit
    r = period.range if unit == "day" else widened(period.range, unit)
    everything = reader.series(step)
    held = _inside(everything, r)
    first, last = (held[0][0], _next(held[-1][0], step)) if held else (r.start, r.end)
    if period.kind == "custom":
        first, last = r.start or first, r.end or last
    out: dict[str, Any] = {"in_period": True, "whole_only": unit if period.kind == "custom" and r != period.range else None, "range": r, "value": reader.total(r) if held else None, "from": first, "to": last}
    now, then = period.now, period.then
    if held and now and then and then.start and now.start < now.end and everything[0][0] <= then.start:
        cut = unit != "day" and (widened(now, unit) != now or widened(then, unit) != then)
        if not cut and reader.covers(now) and reader.covers(then):
            value = out["value"] if now == r else reader.total(now)
            out["change"] = _change(period.kind, value, reader.total(then), now, then)
    elif held and now and then and then.start and now.start < now.end:
        out["begins"] = everything[0][0]
    return out


def _span(out: dict) -> Range | None:
    """The dates the points of a tile cover, which are more than the figure's when a year stands beside a month."""
    points = out["points"]
    return Range(points[0][0], _next(points[-1][0], str(out["grain"]))) if points else None


def _taken(reader: Reader, name: str) -> str | None:
    """What the number of all the names together is: their sum, the highest or lowest of them, or a share of them all as one."""
    from havn.engine.dashboards.forms import adds_up

    if not reader.spec.get("dimensions"):
        return None
    measure = str(getattr(reader.metrics.get(name), "measure", "") or "").strip().upper()
    if measure.startswith(("MAX(", "MIN(")) and measure.count("(") == measure.count(")") and measure.endswith(")"):
        return "highest" if measure.startswith("MAX") else "lowest"
    return "all" if adds_up(reader.answer, reader.metrics, name) else "one"


def _beside(reader: Reader, r: Range | None) -> list[dict]:
    """The answer's other numbers over the same dates as its figure."""
    out = []
    for name in (reader.spec.get("metrics") or [])[1:]:
        try:
            value = reader.total(r, name)
        except Unreadable:
            continue
        if value is not None:
            out.append({"metric": name, "unit": pictures.shown_unit(reader, name), "of": _taken(reader, name),
                        **missing.beside(reader, name, r, value)})
    return out


def _counted(reader: Reader, r: Range | None, out: dict, project_dir: Path, locale: str) -> str | None:
    """The names in a difference on the tile that have only one of its two numbers (:func:`budgeted.counted`)."""
    from havn.engine.wizard import budgeted

    shown = [reader.metrics.get(n) for n in (reader.metric, *(a["metric"] for a in out["also"]))]
    held = budgeted.sides(reader.answer, reader.metrics) if any(m is not None and m.apart for m in shown) else None
    if held is None or not reader.spec.get("dimensions"):
        return None
    sql = reader.sql(r, metrics=list(held), grain=None, order_by=[])
    got = reader.rows(sql)
    if got["truncated"] or got.get("few") or answers.masked_columns(reader.conn, project_dir, sql, got["columns"], reader.user):
        return None
    return budgeted.counted(reader.answer, reader.metrics, got["columns"], got["rows"], locale)


def _figures(reader: Reader, form: str, history: list | None, period: Window, project_dir: Path, locale: str,
             step: str | None = None, today: _dt.date | None = None, rows: int | None = None, together: bool = False,
             chosen: dict | None = None, which: Reader | None = None, page: Window | None = None, last: bool = False,
             summed: dict | None = None, config: dict | None = None) -> dict:
    """The figure of a tile and what is drawn. ``which`` reads the answer in its own order, when it asks which one it is.
    ``page`` is set when ``period`` is not the page's own but the one the tile's name says: only the figure is of it, and
    the rows and points are the page's. With ``last`` the figure is of the newest day, whatever ``period`` is. ``summed``
    is the settings of a table with a line of totals."""
    out: dict[str, Any] = {}
    r: Range | None = None
    around: Range | None = None
    today = today or _dt.date.today()
    if history is not None:
        if not history:
            return {"problem": "empty"}
        out = _newest(reader, history, str(reader.grain), today) if last else _timed(reader, history, period, step, today)
        newest = out["points"][-1][0] if out["points"] else None
        out["unfinished"] = unfinished(reader, newest, out["grain"], today)
        if (until := (out["unfinished"] or {}).get("until")) and out.get("to") == _next(newest, str(out["grain"])):
            # The figure is of the months there are, not of the ones to come.
            out["to"] = until
        r = out.pop("range", None)
        if page and r is not None and (around := _around(r, page, str(out["grain"]), reader.week_starts)) != r:
            points = _inside(reader.series(str(out["grain"]), around), around)
            if len(points) > len(out["points"]):
                out.update(points=points, mark=out["mark"] or max((d for d, _ in points if d < r.end), default=None))
        if late := out.pop("starts_late", None):
            out["left_out"] = _left_out(late, str(out["grain"]), locale)
        if r is not None and out["value"] is None and not out["points"]:
            return {**out, "problem": "few" if reader.few else "empty"}
    elif reader.dated:
        out = _added_up(reader, period)
        r = out.pop("range")
        if out["value"] is None:
            return {**out, "problem": "few" if reader.few else "empty"}
    else:
        out = {"in_period": False, "value": reader.total()}
    if _deviates(reader, r, out["value"], locale):
        # How far one month was from its budget says nothing of how far another is.
        out.update(change=None, year_change=None, begins=None, deviates=True)
    # Two dates somebody chose say themselves how far they go, until they are moved out to a whole month.
    if out.get("from") and out.get("to") and (period.kind != "custom" or out.get("whole_only")) and out.get("grain") != "day":
        out["so_far"] = coverage.so_far(reader.cover, out["from"], out["to"], today)
    # Points and bars come along whatever the form is, so that switching shows at once.
    out["points"] = _filled(out.pop("points", []), str(out.get("grain")))
    if reader.spec.get("dimensions"):
        parts, dim = reader.parts(r), str(reader.spec["dimensions"][0])
        order = pictures.order_of(reader, dim)[0]
        shown_as = numbered.names([k for k, _ in parts], dim in (reader.answer.get("numbered") or []), locale, dim)
        shown = ends(reader.answer, len(parts), order, TILE_ROWS, rows)
        adds = adds_up(reader.answer, reader.metrics, reader.metric) and all(v >= 0 for _, v in parts)
        out.update(adds=adds, whole=sum(v for _, v in parts) if adds and parts else None)
        out.update(bars=[(shown_as.get(k, k), v) for k, v in cut(parts, shown)], bar_count=len(parts), bar_order=order,
                   bar_ends=list(shown) if shown[1] else None)
    out["also"] = _beside(reader, r)
    out["share"] = pictures.all_or_none(out["value"], reader.answer)
    if form in ("pie", "combo", *SPLITS) or (len(metrics_of(reader.answer)) > 1 and form in ("line", "column", "bars")) or (
            form == "bars" and ((chosen or {}).get("rest") == "together" or pictures.sorted_by(reader, names_of(reader.answer)))):
        # Along time a chart covers what its points do; per name it is what the figure is of.
        timed = pictures.along_time(reader, form)
        out["picture"] = pictures.picture(reader, form, _span(out) if timed else r, str(out["grain"]) if timed else reader.grain, rows, together,
                                          **(chosen or {}))
    if form == "table":
        # Year by year is every year, not the rows of the one the figure is for.
        yearly = out.get("grain") == "year"
        split = bool(reader.spec.get("dimensions"))
        shown = str(out["grain"]) if yearly or (step and step != reader.grain and not split) else None
        out["table"] = reader.table(None if yearly else around or r, project_dir, locale, shown, rows, config, summed)
    if form != "table" and out["value"] is None:
        out["problem"] = "few" if reader.few else "empty"
    yearly = form == "table" and out.get("grain") == "year"
    if form in answers.LISTS and reader.spec.get("dimensions") and out["value"] is not None and not yearly:
        several = len(reader.spec["dimensions"]) > 1
        listed = out.get("picture") or {"form": form, "rows": out["bars"], "names": out["bar_count"], "shown": len(out["bars"]),
                                        "order": out["bar_order"], "ends": out["bar_ends"],
                                        "series": [{"metric": reader.metric}]}
        out["of"] = pictures.figure_of(reader.answer, reader.metrics, None if several else out["bar_count"] + reader.unshown, None if form == "table" else listed, rows)
    if out.get("bars") and out["value"] is not None and not yearly and which:
        # Another order of the rows is no other question.
        listed_so = parts if which is reader else which.parts(r)
        name, value = listed_so[0]
        label = shown_as.get(name, name)
        sql = reader.sql(r, metrics=[reader.metric], grain=None, order_by=[])
        if label is not None and not answers.masked_columns(reader.conn, project_dir, sql, list(reader.spec["dimensions"]), reader.user):
            out["lead"] = {"label": str(label), "value": value}
            if form == "figure":
                out["of"] = pictures.figure_of(reader.answer, reader.metrics, out["bar_count"] + reader.unshown)
    out["covers"] = _covers(reader, form, out, locale, today)
    if form != "table" and (said := _counted(reader, r, out, project_dir, locale)):
        out["covers"] = " ".join(filter(None, [out["covers"], said]))
    if reader.few and form != "table":
        out["covers"] = " ".join(filter(None, [out["covers"], small_groups.note(reader.answer, locale)]))
    return out


def _opening(reader: Reader, asked: dict, form: str, tile: dict, project_dir: Path, rows: int | None, amounts: str | None = None, title: str | None = None, chosen: bool = False) -> dict | None:
    """The names the tile opens with, worked out for its own dates (:mod:`havn.engine.wizard.openings`).

    ``asked`` is the answer in its own order: another order of the rows is no other question. ``rows`` is how many
    somebody has chosen here, and ``amounts`` what the tile writes its amounts in.
    ``chosen``: its dates are a period, and not everything there is.
    """
    from havn.engine.wizard import money, openings

    if tile.get("value") is None or not openings.is_list(asked, default_form(asked, reader.metrics) if form == "figure" else form):
        return None
    dim, locale = str(reader.spec["dimensions"][0]), reader.locale
    r = Range(tile["from"], tile["to"]) if tile.get("from") and tile.get("to") else None
    sql = reader.sql(r, grain=None, order_by=[])
    if answers.masked_columns(reader.conn, project_dir, sql, [dim], reader.user):
        return None
    got = reader.rows(sql)
    if got["truncated"]:
        return None
    names, few = [c.lower() for c in got["columns"]], set(got.get("few") or [])
    shown = [row for i, row in enumerate(got["rows"]) if i not in few]
    first, by = str(reader.spec["metrics"][0]), openings.asked_metric(asked)

    return openings.opening(
        asked, got["columns"], shown, locale, count=rows, form="table" if form == "figure" else form, at=None if within.beside(asked) else openings.when({"held": [r.start, r.end - _dt.timedelta(days=1) if chosen else r.end], "chosen": chosen} if r else tile, locale), by=by,
        unit=money.units(asked, reader.metrics, locale, reader.currency).get(by),
        about=None if by == first and not pictures.nature(reader.metrics.get(by), asked, locale) else pictures.group_label(by, asked, reader.metrics, locale),
        adds=adds_up(asked, reader.metrics, by), whole=tile["value"] if by == first else None, more=len(few), amounts=amounts, title=title,
        names=numbered.names([row[names.index(dim.lower())] for row in shown], dim in (asked.get("numbered") or []), locale, dim))


def _around(r: Range, page: Window, grain: str, week_starts: int) -> Range:
    """The page's period where it holds ``r``, else the year up to the end of ``r``."""
    whole = shown_in(page.range, grain, week_starts)
    if (whole.start is None or (r.start and whole.start <= r.start)) and (whole.end is None or (r.end and r.end <= whole.end)):
        return whole
    return Range(min(r.start, add_months(r.end, -12)), r.end) if r.start and r.end else r


def _left_out(late: Range, grain: str, locale: str) -> str:
    """Which months of the period the figure is without, and why: "Desember 2025 er ikke med, fordi ..."."""
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.coverage import named

    first, last = named(late.start, "month", locale), named(add_months(late.end, -1), "month", locale)
    months = first if first == last else t("covers.span", locale, first=first, last=last)
    said = t("covers.before", locale, months=months, period=named(late.start, grain, locale))
    return said[:1].upper() + said[1:]


def _covers(reader: Reader, form: str, out: dict, locale: str, today: _dt.date) -> str | None:
    """Which of the periods on the tile the data only has a part of. Takes what is compared with such a one off it."""
    grain = out.get("grain")
    if reader.cover is None or not grain or not reader.grain:
        return None
    shown = [d for d, _ in out["points"]]
    if not (form in ("line", "column", "table") or pictures.along_time(reader, form)):
        # Of one figure, or names beside each other, the dates are the figure's own.
        shown = [d for d in shown if out["from"] <= d < out["to"]] if out.get("from") and out.get("to") else []
        shown = shown[:1] + shown[-1:]
    held = coverage.held_back(reader, reader.cover, str(grain), reader.spec.get("metrics") or [])
    left_out: set[_dt.date] = set()
    drawn, table = out.get("picture"), out.get("table")
    if drawn and drawn["grain"] and not drawn.get("split"):
        left_out |= coverage.blank(drawn["rows"], [drawn["x"], *(s["metric"] for s in drawn["series"])], 0, held)
    if table:
        names = [c["name"] for c in table["columns"]]
        at = next((i for i, n in enumerate(names) if n.lower() == str(grain)), None)
        if at is not None:
            left_out |= coverage.blank(table["rows"], names, at, held)
    # The figure is of one period when the numbers beside it are too.
    if held and out.get("from") and out.get("to") == _next(out["from"], str(grain)):
        gone = {n for n, days in held.items() if out["from"] in days}
        left_out |= {out["from"]} if any(a["metric"] in gone for a in out["also"]) else set()
        out["also"] = [a for a in out["also"] if a["metric"] not in gone]
    return coverage.note(reader.cover, shown, str(grain), locale, left_out, today)


def _plain(value: Any) -> Any:
    from havn.engine.wizard.flows.new_question import _plain as plain

    return plain(value)


def _locale(config) -> str:
    from havn.engine.wizard.config import WizardConfigError, load_wizard_config

    try:
        return load_wizard_config(config).locale
    except WizardConfigError:
        return "en"


def _guarded(name: str, read, day: _dt.date | None = None, project_dir: Path | None = None) -> tuple[Any, str | None]:
    """What ``read()`` returns, or why this tile has no numbers. The other tiles still show. With ``day`` it is as it stood then."""
    from havn.engine.masking_rewriter import MaskedColumnAccessError

    try:
        with as_it_stood.on(project_dir, day):
            return read(), None
    except (MaskedColumnAccessError, Unreadable):
        return None, "hidden"
    except GovernedQueryError as e:
        logger.info("%s does not run on a dashboard: %s", name, e)
        return None, "hidden" if e.status_code == 403 and not e.does_not_fit else "failed"
    except Exception:  # noqa: BLE001 - shown on the tile, logged for the engineer
        logger.warning("%s does not run on a dashboard", name, exc_info=True)
        return None, "failed"


# ---------------------------------------------------------------------------
# Trust
# ---------------------------------------------------------------------------


def trust(conn, project_dir: Path, answer: dict, user: dict, locale: str) -> dict:
    """The answer's checks as ``user`` may see them, whether they still hold, and how old the data is."""
    from havn.engine.wizard import warehouse, yesterday

    models = list(answer.get("models") or [])
    built = [b for b in (warehouse.last_built(conn, m) for m in models) if b is not None]
    # Old rows that are worked out again are no newer.
    out = {"checks": [], "checked_at": None, "stale": True, "built_at": min(built) if built else None,
           "updated_at": yesterday.loaded_at(conn, project_dir, answer.get("sources") or []) or (min(built) if built else None)}
    if answer.get("slug"):
        stored = answers.load_checks(project_dir, answer["slug"])
        out.update(checks=answers.shown_checks(conn, project_dir, stored.get("checks") or [], answer, user, locale),
                   checked_at=stored.get("checked_at"),
                   stale=not stored.get("checked_at") or answers.built_at(conn, models) != stored.get("built_at"))
    return out


def checked(t: dict | None) -> str:
    """One word for :func:`trust`: ``failed``, ``warning``, ``none``, ``stale``, ``source`` (the figure
    agrees with the source system) or ``rows`` (it agrees with the rows behind it)."""
    checks = (t or {}).get("checks") or []
    states = {c.get("status") for c in checks}
    if "fail" in states:
        # The number has been built again since, and what failed was about the one before it.
        return "stale" if (t or {}).get("stale") else "failed"
    if "warn" in states:
        return "warning"
    if not checks:
        return "none"
    if (t or {}).get("stale"):
        return "stale"
    return "source" if any(str(c.get("id") or "").startswith("control_") for c in checks) else "rows"


# ---------------------------------------------------------------------------
# One opening of a dashboard
# ---------------------------------------------------------------------------


def _asked_day(answer: dict) -> Range | None:
    """The one day, week, month or year an answer was asked about by its date."""
    grain, day = str((answer.get("spec") or {}).get("grain")), _as_day(answer.get("period"))
    return Range(day, _next(day, grain)) if day and grain in ("day", "week", *MONTHS_IN) else None


def _as_day(value: Any) -> _dt.date | None:
    try:
        return _dt.date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _day_of(got: dict) -> _dt.date | None:
    """The one day a figure is of. None for one of several."""
    if got.get("value") is None or got.get("opening") or not got.get("from") or not got.get("to") or got["to"] - got["from"] != _dt.timedelta(days=1):
        return None
    return got["from"]


class DashboardRun:
    """A dashboard read by ``identity``. ``filters`` and ``parameters`` are what the viewer picked.

    ``opens_rest`` sends along what the piece called Other is made of. A page that is handed to somebody else shows
    the names it was made to show, and no more. ``clicks`` are what somebody pressed in the charts: ``[{widget, column, value}]``.
    """

    def __init__(self, conn, dashboard: dict, identity: QueryIdentity, config, *, filters: dict | None = None,
                 parameters: dict | None = None, period: str | None = None, locale: str | None = None,
                 opens_rest: bool = False, clicks: list[dict] | None = None) -> None:
        self.conn, self.dashboard, self.identity, self.config = conn, dashboard, identity, config
        self.opens_rest = opens_rest
        self.project_dir = Path(config.project_dir)
        self.currency = project_currency(self.project_dir, config)
        self.user = {"username": identity.username, "role": identity.role, "attributes": identity.attributes,
                     "simple_view": identity.simple_view, "on_page": identity.on_page, "agent": identity.agent}
        given = {name: p.get("default") for name, p in declared_parameters(dashboard.get("settings")).items()}
        self.parameters, self.clicks = {**given, **(parameters or {})}, clicks or []
        #: The widgets somebody can see. One that stands on no page has no say in how far the numbers go.
        self.on_pages = layout.on_pages(dashboard)
        self.filter_types = declared_filter_types(dashboard.get("filters"))
        saved = (dashboard.get("settings") or {}).get("period")
        picked = next((p for p in (period, saved) if p and valid_period(p)), None)
        #: Whether the viewer or the dashboard says which period it is of. Else it is the usual one.
        self.picked_period = picked is not None
        self.period_id = picked or DEFAULT_PERIOD
        self.locale = locale or _locale(config)
        self.today = workspace_today(config)
        #: What the reader has chosen, or what the dashboard opens with when nobody has said.
        self.filters = filter_choices.starting(dashboard.get("filters"), self.today) if filters is None else filters
        self.week_starts = house.load(self.project_dir)["week_starts"] or 0
        self._metrics: dict | None = None
        self._found: dict[str, dict | None] = {}
        self._history: dict[str, tuple[list | None, str | None]] = {}
        self._trust: dict[str, dict] = {}
        self._period: Window | None = None
        self._days: list[_dt.date] | None = None
        self._months: dict[str, list[_dt.date]] = {}
        self._covers: dict[tuple[str, str], coverage.Coverage | None] = {}
        #: By widget: the conditions on the rows of its tables that a relation has carried there, and why a choice does not reach it.
        self._rows_of: dict[str, dict[str, relations.Rows]] = {}
        self.why: dict[str, dict[str, str]] = {}

    # -- what the widgets refer to ---------------------------------------

    @property
    def metrics(self) -> dict:
        if self._metrics is None:
            from havn.engine.semantic import load_metrics

            self._metrics, _ = load_metrics(self.project_dir)
        return self._metrics

    def referring(self) -> list[dict]:
        """The widgets that show an answer or a metric."""
        return [w for w in self.on_pages if runs_query(w) and store.source_of(w) != "sql"]

    @property
    def picking_counts(self) -> bool:
        """Whether a number here is another one because somebody picked the period, also when it is the usual one they
        picked: an answer without a step of time is else over a time of its own, and one per day of the day that was last."""
        if not self.picked_period:
            return False
        said = [a for a in map(self.source, self.referring()) if a and not a.get("balance")]
        return any((a.get("spec") or {}).get("grain") in (None, "", "day") or a.get("window") or a.get("period") for a in said)

    def source(self, widget: dict) -> dict | None:
        key = self._key(widget)
        if key not in self._found:
            try:
                self._found[key] = small_groups.guard(self.conn, self.project_dir, resolve_source(widget, self.project_dir, self.metrics),
                                                      self.user)
            except SourceGone:
                self._found[key] = None
        return self._found[key]

    @staticmethod
    def _key(widget: dict) -> str:
        spec = (widget.get("config") or {}).get("spec") if store.source_of(widget) == "metric" else None
        return json.dumps([store.source_of(widget), widget.get("source_ref"), spec], sort_keys=True, default=str)

    def picked(self, widget: dict) -> tuple[dict, list[str]]:
        """What the viewer has picked that reaches ``widget``, and the columns its maker has said it does not follow.

        A chart that is pressed keeps all it shows, and the others follow it. What is pressed in several charts adds up.
        """
        ignores = (widget.get("config") or {}).get("ignores")
        ignores = ignores if isinstance(ignores, dict) else {}
        chosen = {c: v for c, v in self.filters.items() if v not in (None, "", [], {})}
        kept = {c: v for c, v in chosen.items() if c not in (ignores.get("filters") or ())}
        left = [c for c in chosen if c not in kept]
        for click in self.clicks:
            if click["widget"] == widget.get("id"):
                continue
            if click["widget"] in (ignores.get("clicks") or ()):
                left.append(click["column"])
            else:
                kept[click["column"]] = self._pressed(click["column"], click["value"])
        return kept, left

    def _pressed(self, column: str, value: Any) -> Any:
        """The value of a mark, as the dates it stands for where the dashboard filters its column by dates."""
        r = self._bucket(column, value, {column.rsplit(".", 1)[-1].lower()}) if self.filter_types.get(column) == "date_range" else None
        return {"from": r.start.isoformat(), "to": (r.end - _dt.timedelta(days=1)).isoformat()} if r else value

    @staticmethod
    def _bucket(column: str, value: Any, dated: set[str]) -> Range | None:
        """The dates of one month, quarter and so on that was pressed, or of one day of a column in ``dated``.

        The widget editor names a date shown per month ``<column>_month``.
        """
        name = column.rsplit(".", 1)[-1].lower()
        grain = next((g for g in ("day", "week", *MONTHS_IN) if name == g or name.endswith(f"_{g}")),
                     "day" if name in dated else None)
        if grain is None or not isinstance(value, str) or not _DATE_RE.match(value.strip()):
            return None
        try:
            start = _day(value.strip())
        except ValueError:
            return None
        return Range(start, _next(start, grain))

    # -- relations between tables -----------------------------------------

    @cached_property
    def relations(self) -> relations.Relations:
        return relations.load(self.project_dir)[0]

    @cached_property
    def _catalog(self) -> dict[str, list[str]]:
        from havn.engine.sql_analysis.refs import fetch_column_catalog

        return {t.lower(): [c.lower() for c in columns] for t, columns in fetch_column_catalog(self.conn).items()}

    def _sources_of(self, widget: dict) -> list[str]:
        """The tables ``widget`` reads."""
        if store.source_of(widget) == "sql":
            return [t.lower() for t in widget_table_refs(widget.get("sql_query") or "")]
        answer = self.source(widget) or {}
        return sorted({self.metrics[m].model.lower() for m in (answer.get("spec") or {}).get("metrics") or [] if m in self.metrics})

    def _place(self, column: str) -> relations.Place | None:
        """What the choice called ``column`` is of: the column of the chart that was pressed or of the filter's own query,
        else the only thing on the page that is called that."""
        name = column.rsplit(".", 1)[-1].lower()
        click = next((c for c in self.clicks if c["column"] == column), None)
        source = next((w for w in self.dashboard.get("widgets") or [] if click and w["id"] == click["widget"]), None)
        if source is not None and store.source_of(source) != "sql":
            tables = self._sources_of(source)
            return self.relations.place(tables[0], name) if tables else None
        asked = next((f.get("options_sql") for f in self.dashboard.get("filters") or [] if isinstance(f, dict) and f.get("column") == column), None)
        sql = (source or {}).get("sql_query") or (asked if source is None else None)
        if sql:
            found = relations.origin(_PARAM_RE.sub("NULL", placed.filled(sql)), name, self._catalog)
            if found or source is not None:
                return self.relations.place(*found) if found else None
        tables = {t for w in self.on_pages if runs_query(w) for t in self._sources_of(w) if name in self._catalog.get(t, [])}
        there = self.relations.places_named(name, tables)
        return there[0] if len(there) == 1 else None

    def _related(self, widget: dict, missed: list[str]) -> tuple[dict[str, relations.Rows], list[str]]:
        """``(the rows that are left by table, the choices that still do not reach the widget)`` for the ones it has no column for."""
        why = self.why.setdefault(str(widget.get("id")), {})
        tables, rows, left = self._sources_of(widget), {}, []
        opened: dict[str, list[relations.Pick]] = {}
        for column in missed:
            try:
                conditions, through, pick = self._carried(widget, column, tables)
            except upstream.CannotOpen as e:
                left.append(column)
                why[column] = e.why
                continue
            why.pop(column, None)
            for table, condition in conditions.items():
                rows.setdefault(table, relations.Rows()).conditions.append(condition)
            for table in through:
                opened.setdefault(table, []).append(pick)
        for table, picks in opened.items():
            rows.setdefault(table, relations.Rows()).instead = self._opened(table, picks)
        return rows, left

    def _carried(self, widget: dict, column: str, tables: list[str]) -> tuple[dict[str, str], list[str], relations.Pick]:
        """``(the conditions on the tables, the tables that are opened, what was chosen)``; CannotOpen says why not."""
        raw = self.picked(widget)[0].get(column)
        kind = self.filter_types.get(column) or _infer_type(raw)
        value = normalize_filter_value(kind, raw, column)
        if value is None or not tables or not self.relations:
            raise upstream.CannotOpen("none")
        if kind == "date_range" or self._bucket(column, raw, set()):
            raise upstream.CannotOpen("date")
        place = self._place(column)
        if place is None:
            raise upstream.CannotOpen("none")
        pick = relations.Pick(column, place, kind, value)
        found = {t: c for t in tables if (c := relations.rows_of(self.relations, t, pick))}
        rest = self._with_numbers(widget, [t for t in tables if t not in found])
        through = [t for t in rest if self._above(t, place)]
        if len(through) < len(rest) or not (found or through):
            two = any(self.relations.two_ways(t, place) for t in tables)
            raise upstream.CannotOpen("two" if two else "part" if found or through else "none")
        behind = {t for table in [*found, *through] for t in (table, *self._models.above(table))}
        if self.about_people(behind):
            raise upstream.CannotOpen("few")
        for table, condition in found.items():
            try:
                describe_governed_query(self.conn, f"SELECT 1 FROM {'.'.join(map(_quote_column, table.split('.')))} WHERE {condition}", self.identity)
            except GovernedQueryError as e:
                logger.debug("A relation could not be followed", exc_info=True)
                raise upstream.CannotOpen("hidden" if e.status_code == 403 and not e.does_not_fit else "none") from e
        for table in through:
            self._prove(widget, table, pick)
        return found, through, pick

    def _with_numbers(self, widget: dict, tables: list[str]) -> list[str]:
        """The ones of ``tables`` that ``widget`` reads numbers from. The names of customers do not have to follow a
        product: the rows they are joined to do."""
        others = [t for t in self._sources_of(widget) if t not in tables]
        elsewhere = {c for t in others for c in self._types_of(t)}
        sql = self._read_by(widget) if tables else ""
        return [t for t in tables if not others or upstream.numbers_of(columns := self._types_of(t), upstream.read_from(sql, t, columns) - elsewhere)]

    def _above(self, table: str, place: relations.Place) -> bool:
        """Whether the choice is known in what ``table`` is made from."""
        return any(self.relations.way(up, place) is not None for up in self._models.above(table))

    def _opened(self, table: str, picks: list[relations.Pick], ask: Callable[[str], str] = str) -> str | None:
        def asked(source: str) -> str | None:
            conditions = [c for pick in picks if (c := relations.rows_of(self.relations, source, pick))]
            return ask(" AND ".join(f"({c})" for c in conditions)) if conditions else None

        return upstream.opened(table, self._models, asked)

    def _prove(self, widget: dict, table: str, pick: relations.Pick) -> None:
        """CannotOpen unless ``table`` is the sum of what it is for ``pick`` and for all the others, as this reader sees it."""
        from havn.engine.dashboards import remembered

        sql = self._read_by(widget)
        columns = self._types_of(table)
        used = upstream.read_from(sql, table, columns)
        if upstream.counts_rows(sql):
            raise upstream.CannotOpen("summed")
        known = relations.Pick(pick.name, pick.place, "known", None)
        key = remembered.key_for(self.conn, self.project_dir, self.identity, "opened", table, sorted(used), sorted(pick.place.columns), pick.kind, repr(pick.value))

        def tried() -> str:
            try:
                parts = {"whole": self._opened(table, [pick], lambda c: "TRUE"), "chosen": self._opened(table, [pick]),
                         "others": self._opened(table, [pick], lambda c: f"({c}) IS NOT TRUE"), "known": self._opened(table, [known])}
                got = run_governed_query(self.conn, upstream.proof(table, columns, used, **parts), self.identity, timeout_s=10, row_cap=1, task_label="relations")
            except upstream.CannotOpen as e:
                return e.why
            except GovernedQueryError as e:
                logger.debug("%s could not be opened", table, exc_info=True)
                return "hidden" if e.status_code == 403 and not e.does_not_fit else "summed"
            wrong, lost = got["rows"][0]
            return "hidden" if got.get("masked") else "summed" if wrong else "partly" if lost else ""

        if why := remembered.remembered(key, tried):
            raise upstream.CannotOpen(why)

    def _read_by(self, widget: dict) -> str:
        if store.source_of(widget) == "sql":
            return _PARAM_RE.sub("NULL", placed.filled(widget.get("sql_query") or ""))
        from havn.engine.ai.spec import QuerySpec, compile_spec

        answer = self.source(widget) or {}
        return compile_spec(QuerySpec.from_dict(answer["spec"]), self.metrics)

    def _types_of(self, table: str) -> dict[str, str]:
        schema, name = table.split(".", 1)
        return {str(c).lower(): str(kind) for c, kind in self.conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns WHERE lower(table_schema) = ? AND lower(table_name) = ? "
            "AND table_catalog = current_database() ORDER BY ordinal_position", [schema, name]).fetchall()}

    def bucket(self, step: str, value: Any) -> Range | None:
        """The dates of the month, quarter and so on that starts at ``value``."""
        return self._bucket(step, value, set())

    def tables_behind(self, widget: dict) -> set[str]:
        """What ``widget`` reads, and everything that is made from."""
        return {t for table in self._sources_of(widget) for t in (table, *self._models.above(table))}

    def about_people(self, tables: set[str]) -> bool:
        """Whether any of ``tables`` is about persons."""
        return bool(self._about_people & tables)

    @cached_property
    def _about_people(self) -> set[str]:
        from havn.engine.wizard.hidden import page_snapshot

        return {f"{schema}.{name}".lower() for schema, name in page_snapshot(self.conn, self.project_dir).about_people}

    @cached_property
    def _models(self) -> upstream.Models:
        from havn.config import load_project
        from havn.engine.transform import discover_all_models

        try:
            models = discover_all_models(self.project_dir, load_project(self.project_dir))
        except Exception:  # noqa: BLE001 - a project that cannot be read has no models to open, and the page is there without them
            logger.debug("The models could not be read", exc_info=True)
            models = []
        return upstream.Models({m.full_name.lower(): m.query for m in models if m.query and m.materialized in ("view", "table", "ephemeral")},
                               {m.full_name.lower(): [d.lower() for d in m.depends_on] for m in models})

    def why_not(self, widget: dict, missed: list[str]) -> dict[str, str]:
        """Why each of ``missed`` does not reach ``widget``, in the reader's language."""
        from havn.engine.wizard.copy import t

        why = self.why.get(str(widget.get("id")), {})
        left = self.picked(widget)[1]
        return {c: t(f"why.{'own' if c in left else why.get(c, 'none')}", self.locale) for c in missed}

    def _filters_for(self, answer: dict, widget: dict) -> tuple[list, Range | None, list[str]]:
        """The viewer's filters in the answer's terms: ``(filters, dates, columns that do not reach it)``."""
        from havn.engine.semantic import DimensionFilter

        named = [self.metrics[m] for m in (answer.get("spec") or {}).get("metrics") or [] if m in self.metrics]
        dims = set.intersection(*(set(m.dimensions) for m in named)) if named else set()
        times = {m.time_dimension for m in named if m.time_dimension}
        grain = (answer.get("spec") or {}).get("grain")
        picked, missed = self.picked(widget)
        out, dates, unknown = [], None, []
        for column, raw in picked.items():
            kind = self.filter_types.get(column) or _infer_type(raw)
            value = normalize_filter_value(kind, raw, column)
            if value is None:
                continue
            name = column.rsplit(".", 1)[-1]
            if kind == "date_range" and times and name in {*times, *([grain] if grain else [])}:
                last = _day(value["to"]) + _dt.timedelta(days=1) if value.get("to") else None
                dates = Range(_day(value["from"]) if value.get("from") else None, last)
            elif name in dims and kind in ("dropdown", "multi_select", "toggle"):
                out.append(DimensionFilter(name, "in" if kind == "multi_select" else "=", value))
            elif name in dims and kind == "number_range":
                out += [DimensionFilter(name, op, value[k]) for k, op in (("min", ">="), ("max", "<="))
                        if value.get(k) is not None]
            elif times and kind == "dropdown" and (bucket := self._bucket(column, value, times)):
                dates = bucket
            else:
                unknown.append(column)
        self._rows_of[str(widget.get("id"))], unknown = self._related(widget, unknown) if unknown else ({}, [])
        return out, dates, [*missed, *unknown]

    def reader(self, answer: dict, widget: dict) -> Reader:
        metric = self.metrics.get(str(((answer.get("spec") or {}).get("metrics") or [""])[0]))
        key = (str(metric.model), str(metric.time_dimension)) if metric else ("", "")
        if key not in self._covers:
            self._covers[key] = coverage.of(self.conn, metric, self.user, self.project_dir)
        reader = Reader(self.conn, answer, self.metrics, self.user, self._filters_for(answer, widget)[0], self.locale, self._covers[key])
        reader.currency = self.currency
        reader.rows_of = self._rows_of.get(str(widget.get("id"))) or {}
        return reader

    def history(self, widget: dict) -> tuple[list | None, str | None]:
        """The answer's first number per period of its own, all of them; None when it has no time in it."""
        key, answer = f"{self._key(widget)}|{self.picked(widget)}", self.source(widget)
        if answer is None:
            return None, "deleted"
        if key not in self._history:
            reader = self.reader(answer, widget)
            self._history[key] = (_guarded(self._name(widget), lambda: reader.series(str(reader.grain)))
                                  if reader.grain else (None, None))
        return self._history[key]

    @staticmethod
    def _name(widget: dict) -> str:
        return f"{store.source_of(widget)} {widget.get('source_ref') or widget.get('id')}"

    @property
    def days(self) -> list[_dt.date]:
        if self._days is None:
            self._days = [d for w in self.referring() for d in self._days_of(w)]
            self._days += [d for w in self.on_pages for d in self._months_of(w)]
        return self._days

    def _months_of(self, widget: dict) -> list[_dt.date]:
        """The months a widget with SQL of its own has rows in, by the date column it names for the period."""
        column = period_column(widget)
        if not column or store.source_of(widget) != "sql" or not runs_query(widget):
            return []
        if widget["id"] not in self._months:
            got, _ = _guarded(self._name(widget), lambda: months_with_rows(
                self.conn, widget.get("sql_query") or "", column, self.identity, self.parameters))
            self._months[widget["id"]] = got or []
        return self._months[widget["id"]]

    def dated(self, widget: dict) -> tuple[dict, dict, Range | None]:
        """``(filters, their types, the dates)`` that put the period on a widget with SQL of its own.

        Nothing where the widget names no date column, or the viewer has a filter of their own on it.
        """
        column = period_column(widget)
        if not column or column in self.picked(widget)[0]:
            return {}, {}, None
        r = self.period.range
        value = {"from": r.start.isoformat() if r.start else None,
                 "to": (r.end - _dt.timedelta(days=1)).isoformat() if r.end else None}
        if not any(value.values()):
            return {}, {}, r
        return {column: value}, {column: "date_range"}, r

    def _days_of(self, widget: dict) -> list[_dt.date]:
        """When the answer has numbers. A row per year or quarter says only that it began, so the rows
        behind it are asked for the last day there is something in."""
        history, answer = self.history(widget)[0] or [], self.source(widget) or {}
        if answer and not (answer.get("spec") or {}).get("grain"):
            # Numbers with dates but no step of time are in the period too, and say how far the data goes.
            reader = self.reader(answer, widget)
            months, _ = _guarded(self._name(widget), lambda: reader.series("month") if reader.dated else [])
            return [d for d, _ in months or []]
        if not history or (answer.get("spec") or {}).get("grain") not in ("quarter", "year"):
            return [d for d, _ in history]
        days, _ = _guarded(self._name(widget), lambda: self.reader(answer, widget).series("day"))
        return [d for d, _ in days or history]

    @property
    def period(self) -> Window:
        """The same dates for every tile: they end where the newest of the dashboard's numbers is."""
        if self._period is None:
            self._period = self._window(self.period_id)
        return self._period

    def _window(self, period_id: str) -> Window:
        return resolve(period_id, self.today, None if period_id == "all" else self._newest([(d, None) for d in self.days]),
                       self.week_starts)

    def _newest(self, rows: list) -> _dt.date | None:
        """The newest day of ``rows``. A number can be dated ahead, such as an invoice for next month."""
        days = [d for d, _ in rows]
        return max([d for d in days if d <= self.today] or days, default=None)

    def trust(self, widget: dict) -> dict:
        key, answer = self._key(widget), self.source(widget)
        if key not in self._trust:
            self._trust[key] = trust(self.conn, self.project_dir, answer or {}, self.user, self.locale)
        return self._trust[key]

    def freshness(self, widgets: list[dict] | None = None) -> dict:
        """See :func:`.queries.dashboard_freshness`; answers and metrics count with the models they read."""
        widgets = self.dashboard["widgets"] if widgets is None else widgets
        return dashboard_freshness(self.conn, widgets, models_behind(widgets, self.project_dir, self.metrics)
                                   if any(store.source_of(w) != "sql" for w in widgets) else None)

    # -- an answer or a metric, as figures --------------------------------

    def figures(self, widget: dict) -> dict:
        """Everything a tile on an answer or metric says, with ``problem`` when it has no numbers."""
        from havn.engine.wizard.copy import pick
        from havn.engine.wizard import money, yesterday
        from havn.engine.wizard.plan import column_labels

        answer = self.source(widget)
        if answer is None:
            return {"title": widget.get("title") or str(widget.get("source_ref") or ""), "form": None, "forms": [],
                    "step": None, "steps": [], "problem": "deleted", "timed": False, "in_period": False, "value": None,
                    "change": None}
        spec = answer.get("spec") or {}
        form = fit_form(answer, form_of(widget, timed=bool(spec.get("grain"))), self.metrics)
        # An order chosen on the tile is the answer read in that order: its own file is left as it is.
        orders = orders_for(answer, form)
        order = order_of(widget) if orders else None
        asked = answer
        answer = ordered(answer, order)
        shown_rows = rows_of(widget, answer)
        step = fit_step(answer, (widget.get("config") or {}).get("step"))
        title = widget.get("title") or pick(answer.get("title"), self.locale) or ""
        _, dates, missed = self._filters_for(answer, widget)
        # A question about one day, month or year is about that one, as on its own page, until somebody picks another time here.
        dates = dates or (None if self.picked_period or answer.get("balance") else _asked_day(answer))
        rows, problem = self.history(widget)
        named = None if dates else window_of(title, self.today, self._newest(rows or []))
        # The answer knows the time its name says better than the name does.
        kept = bool(named) and within.named(answer) and within.possible(answer) and not spec.get("grain")
        named = None if kept else named
        if named and not spec.get("grain") and the_time(title) and the_time(title)[0] == "day":
            # What stands on a day is everything up to it, and not the rows of that day.
            named = "all"
        # "Per month this year" is of this year wherever it stands, until somebody picks another time here.
        steps = None if named or dates or self.picked_period else within.of_steps(answer, self.today, self._newest(rows or []))
        named = named or steps
        # An answer without a step of time is of the time it was asked about until somebody picks another here. One that
        # was asked about no time is of the page's.
        its_own = kept or answer.get("window") not in (None, "all") and not (self.picked_period or named or dates or spec.get("grain") or answer.get("balance"))
        if its_own:
            answer = asked = within.put_on(self.conn, asked, self.metrics, self.user, self.locale, today=self.today)
            answer = ordered(asked, order)
        # One per day is read for the day that was last, here as on its own page.
        last = not (self.picked_period or named or dates) and spec.get("grain") == step == "day" and form != "table"
        period = Window("custom", dates) if dates else self._window("all" if its_own else named) if named or its_own else self.period
        got: dict = {}
        metric = str((spec.get("metrics") or [""])[0])
        counts = money.units(answer, self.metrics, self.locale, self.currency).get(metric)
        if problem is None:
            reader = self.reader(answer, widget)
            which = (reader if asked is answer else self.reader(asked, widget)) if pictures.asks_which(asked) else None
            # What is owed at the end of October, on a page that is set to October.
            chosen = self.period.id not in _ROLLING_ON and self.period.range.end and self.period.range.end <= self.today and not dates and not named
            day = (self.period.range.end - _dt.timedelta(days=1)
                   if chosen and not spec.get("grain") and not reader.dated and as_it_stood.follows(self.conn, self.project_dir, answer) else None)
            read, problem = _guarded(self._name(widget), lambda: _figures(
                reader, form, rows, period, self.project_dir, self.locale, step, self.today, shown_rows,
                bool((widget.get("config") or {}).get("oneChart")),
                {"series": chosen_rows(widget), "along": along_of(widget), "rest": rest_of(widget)},
                which=which, page=self.period if named and named != "all" and not steps and spec.get("grain") else None, last=last,
                summed=widget["config"] if (widget.get("config") or {}).get("showSummary") else None, config=widget.get("config")), day, self.project_dir)
            got = read or {}
            if last and got:
                got["fixed"] = True
            if its_own and got and (answer.get("over") or {}).get("id") in DAYS:
                # The rows are held in months, and the number is of a day or a week.
                got.update({k: _dt.date.fromisoformat(answer["spec"][at]) for k, at in (("from", "start"), ("to", "end"))}, so_far=None)
            if (named or its_own) and got.get("in_period") and period.range != self.period.range:
                # Its name says which time it is of, and that is not the one chosen for the page.
                got.update(in_period=False, fixed=True)
            if got.get("from") and got.get("to") and _next(got["from"], str(got.get("grain") or spec.get("grain") or "month")) < got["to"]:
                got["over"] = pictures.over_all(title, answer, self.metrics, metric)
            if got and not spec.get("grain") and (named == "all" or not got.get("from")):
                with as_it_stood.on(self.project_dir, day):
                    got.update(answers.standing(self.conn, self.project_dir, answer, self.user, title, self.metrics))
                got.update({"as_of": day, "followed": True} if day else {"apart": True} if chosen and not got.get("about") else {})
            if got and problem is None:
                with as_it_stood.on(self.project_dir, day):
                    got["opening"], _ = _guarded(self._name(widget), lambda: _opening(reader, asked, form, got, self.project_dir, chosen_rows(widget), (widget.get("config") or {}).get("amounts") or self._usual_amounts(widget, got, counts), title, chosen=period.kind != "all"))
                if got["opening"]:
                    got["lead"] = None
            if got and got.get("value") is None and (by := self._shut(answer)):
                problem, got = "hidden", {"hidden_by": by["by"], "problem": "hidden"}
            if step == "day" and counts != "%" and (read_day := _day_of(got)):
                got["than_usual"] = yesterday.usual(rows or [], read_day, counts, self.locale)
                got["left"] = yesterday.left(self.conn, self.user, read_day, got.get("value"), counts, self.locale) if counts else None
            if got.get("picture") and not self.opens_rest:
                got["picture"].pop("left", None)
            pictures.label(got.get("picture"), answer, self.locale)
            for other in got.get("also") or []:
                other["label"] = money.named(pictures.group_label(other["metric"], answer, self.metrics, self.locale), other["unit"])
                if "own" in other:
                    other["when"] = missing.when_text(other["when"], str(spec.get("grain")), self.locale)
                    other["first"] = money.named(pictures.group_label(metric, answer, self.metrics, self.locale), counts)
            if not spec.get("dimensions") and form != "table":
                got.update(measure_first(got, pictures.group_label(metric, answer, self.metrics, self.locale), counts))
        settings = look.of_config(widget.get("config"))
        if settings.get("seriesColors"):
            settings["seriesColors"] = account_names.colours_for(settings["seriesColors"], self._shown_names(got))
        usual_amounts = self._usual_amounts(widget, got, counts)
        own_amounts = settings.get("amounts")
        if usual_amounts and not own_amounts:
            settings["amounts"] = usual_amounts
        title = title_per(pick(answer.get("title"), self.locale) or "", spec.get("grain"), step, self.locale)
        # Beside a split the number a question names is of the names along the axis.
        crossed = form in SPLITS and bool(spec.get("dimensions")) and not (got.get("picture") or {}).get("grain")
        title = title_rows(title, asked_rows(answer), along_of(widget) if crossed else shown_rows)
        return {"title": widget.get("title") or title, "form": form, "forms": forms_for(answer, self.metrics), "rows": shown_rows,
                "chosen": {"rows": chosen_rows(widget), "along": along_of(widget), "rest": rest_of(widget),
                           **({"amounts": own_amounts} if own_amounts else {})},
                "usual_amounts": usual_amounts,
                "step": step, "steps": steps_for(answer), "order": order, "orders": orders, "metric": metric,
                "label": column_labels(answer, self.locale).get(metric.lower()), "unit": counts,
                "called": pictures.called(answer, self.locale, self.metrics, counts=counts, title=widget.get("title") or title),
                "among": answers.among(self.project_dir, {**answer, "title": widget.get("title") or title}, self.locale), "timed": bool(spec.get("grain")), "time": (answer.get("over") or {}).get("label"), "in_period": False, "value": None, "change": None,
                "unfiltered": missed, "why": self.why_not(widget, missed), "problem": problem,
                "yours": _guarded(self._name(widget), lambda: who_sees.said(self.conn, self.project_dir, answer, self.user, self.locale, (got.get("problem") or problem) == "empty"))[0], "look": money.look(settings, answer, self.metrics, self.locale), **got}

    def _shut(self, answer: dict) -> dict | None:
        """Who has hidden every number of ``answer``, when somebody has."""
        from havn.engine.wizard import hidden

        return _guarded(str(answer.get("slug") or ""), lambda: hidden.shut(self.conn, self.project_dir, answer, self.metrics))[0]

    # -- columns and rows, for the editor, published pages and reports ----

    def result(self, widget: dict, *, timeout_s: float | None = None, row_cap: int = WIDGET_ROW_CAP, why: bool = False) -> dict:
        """``{columns, column_types, rows, row_count, truncated}`` of one widget, and for an answer or a metric
        ``tile``: what the figure is, its period and its checks. ``why`` is for whoever writes the query: what went wrong in its totals.
        Raises GovernedQueryError or FilterValueError."""
        if store.source_of(widget) == "sql":
            got, r = self._own_sql(widget, timeout_s, row_cap)
            if not why:
                got.pop("total_problems", None)
            # The dates stand beside the title, as for a figure of an answer with no time axis.
            got["currency"] = self.currency
            got["written"] = self._written(widget, got)
            got["why"] = self.why_not(widget, got["unfiltered"])
            return got if r is None else _plain({**got, "tile": {
                "in_period": True, "period": self.period.id, "grain": None, "from": r.start, "to": r.end,
                "covers": self._only(widget, r)}})
        got = self.figures(widget)
        if got["problem"] == "deleted":
            raise GovernedQueryError(404, f"The {store.source_of(widget)} this widget shows was deleted")
        if got["problem"] == "hidden":
            raise GovernedQueryError(403, "You do not have access to this figure")
        if got["problem"] == "failed":
            raise GovernedQueryError(400, "The figure could not be read")
        columns, types, rows = self._columns(widget, got)
        return _plain({
            "columns": columns, "column_types": types, "rows": rows[:row_cap], "row_count": len(rows[:row_cap]),
            "truncated": bool(got.get("bar_count") and got["form"] == "bars" and got["bar_count"] > len(rows)),
            "currency": self.currency, "written": self._written_answer(widget, got, columns, types),
            **({k: got["table"][k] for k in ("totals", "total_by", "per", "divides", "without") if got["table"].get(k)} if got["form"] == "table" and got.get("table") else {}),
            "tile": self._about(widget, got),
        })

    @cached_property
    def look(self) -> dict | None:
        """What the dashboard stands on: the company's look, or the one it has chosen."""
        return looks.of_theme(themes.of(self.dashboard.get("settings")), self.project_dir)

    def _usual_amounts(self, widget: dict, got: dict, unit: str | None) -> str | None:
        """How the look writes the amounts of the tile, where all its numbers are amounts and nobody has chosen."""
        how, kr = (self.look or {}).get("amounts"), money.symbol(self.currency)
        if not how or how == "whole" or not kr or looks.chosen({**widget, "config": {**(widget.get("config") or {}), "amounts": None}}):
            return None
        beside = [*((got.get("picture") or {}).get("series") or []), *(got.get("also") or [])]
        return how if all(u == kr for u in [unit, *(s.get("unit") for s in beside)]) else None

    def _written(self, widget: dict, got: dict) -> dict:
        """The settings that write the amounts of a widget with SQL of its own the way of :attr:`look`."""
        if not (self.look or {}).get("amounts"):
            return {}
        return looks.written(widget, got["columns"], got["column_types"], self.look, lambda c: money.amount_column(c, self.currency, got["columns"]), money.no_amount)

    def _written_answer(self, widget: dict, got: dict, columns: list[str], types: list[str]) -> dict:
        """The settings that make a chart, a card or a table of the engineer view write its amounts as the tile does."""
        own = (widget.get("config") or {}).get("amounts")
        how = own or got.get("usual_amounts")
        if not how or how == "whole":
            return {}
        if widget.get("widget_type") == "chart":
            return {} if own else {"amounts": how}
        if widget.get("widget_type") == "table":
            units = money.units(self.source(widget) or {}, self.metrics, self.locale, self.currency)
            of_money = {got["metric"]} if own else {c for c, unit in units.items() if unit and unit == money.symbol(self.currency)}
            return looks.written(widget, columns, types, {"amounts": how}, of_money.__contains__)
        plain = {**widget, "config": {**(widget.get("config") or {}), "amounts": None}}
        return looks.written(plain, [got["metric"]], ["DOUBLE"], {"amounts": how}, lambda _: got.get("unit") not in (None, "%"))

    def _own_sql(self, widget: dict, timeout_s: float | None, row_cap: int) -> tuple[dict, Range | None]:
        """What the widget's own SQL gives in the period and with what the viewer picked, and the dates it is of.

        The period goes where ``{{period}}`` stands in the query, else on its outermost SELECT, else round the whole.
        A date column the query does not have leaves the period off: ``undated`` says so, and there are no dates.
        """
        sql = widget.get("sql_query") or ""
        if (columns := placed.columns_in(sql)) is not None:
            on = {c.rsplit(".", 1)[-1].lower() for c in (period_column(widget), *columns) if c}
            # A month that was pressed goes where the period would.
            picked = self._dates_picked(self.picked(widget)[0], on)
            r = min(picked.values(), key=lambda p: ((p.end or _dt.date.max) - (p.start or _dt.date.min)), default=None) or self.period.range
            try:
                filled = placed.filled(sql, period_column(widget), r.start, r.end)
            except placed.NoColumn as e:
                raise GovernedQueryError(400, str(e)) from None
            got = self._run_sql({**widget, "sql_query": filled}, {}, {}, timeout_s, row_cap, placed_by=frozenset(picked))
            pressed = got.pop("on_dates", None)
            return self._divided(widget, got), pressed or r
        dates, types, r = self.dated(widget)
        try:
            got = self._run_sql(widget, dates, types, timeout_s, row_cap)
        except GovernedQueryError as e:
            if not dates or not e.does_not_fit:
                raise
            try:
                got = self._run_sql(widget, dates, types, timeout_s, row_cap, outside=frozenset(dates))
            except GovernedQueryError as outside:
                if not outside.does_not_fit:
                    raise
                got, r = {**self._run_sql(widget, {}, {}, timeout_s, row_cap), "undated": True}, None
        # A month that was pressed under another name than the date has here.
        pressed = got.pop("on_dates", None)
        return self._divided(widget, got), pressed or self._picked_dates(widget, got["unfiltered"]) or r

    def _divided(self, widget: dict, got: dict) -> dict:
        """``got`` with the columns a table can have sums for, and its rows with those sums where they are asked for."""
        if widget.get("widget_type") != "table" or got.get("truncated") or not got.get("rows"):
            return got
        from havn.engine.report_render import _is_code, _numbers

        config, columns, hidden = widget.get("config") or {}, [str(c) for c in got["columns"]], got.get("masked") or {}
        divides = subtotals.dividing(columns, got["column_types"], got["rows"], hidden)
        out = {**got, **({"divides": divides} if divides else {})}
        if not config.get(subtotals.BY):
            return out
        numbers = [None if c in hidden else _numbers(got, i, [r[i] for r in got["rows"]]) for i, c in enumerate(columns)]
        how, labels = subtotals.ways(columns, numbers, totals.asked(config)), [look.given_names(config).get(c) for c in columns]
        rows, per = subtotals.put_together(columns, got["rows"], config[subtotals.BY], how, labels)
        if not per or per["by"] not in divides:
            return out
        amounts = [None if n is None or _is_code(columns[i], [v for v in n if v is not None]) else n for i, n in enumerate(numbers)]
        per, without = subtotals.settled(columns, labels, got["rows"], amounts, how, per, hidden)
        return {**out, "rows": rows, "per": per, **({"without": without} if without and "totals" not in got else {})}

    def _picked_dates(self, widget: dict, missed: list[str]) -> Range | None:
        """The dates the viewer has picked for ``widget``, by pressing a month or in a filter on the column its period follows."""
        own = period_column(widget)
        if own is None:
            return None
        picked = {c: v for c, v in self.picked(widget)[0].items() if c not in missed}
        found: Range | None = None
        for got in self._dates_picked(picked, {own.rsplit(".", 1)[-1].lower()}).values():
            if found is None or (got.start and (found.start is None or got.start >= found.start)):
                found = got
        return found

    def _dates_picked(self, picked: dict, on: set[str]) -> dict[str, Range]:
        """The dates each of ``picked`` stands for, where it is one of the date columns ``on`` or a part of one."""
        out: dict[str, Range] = {}
        for column, raw in picked.items():
            name = column.rsplit(".", 1)[-1].lower()
            if not (name in on or name in ("day", "week", *MONTHS_IN) or name.rpartition("_")[0] in on):
                continue
            if isinstance(raw, dict):
                value = normalize_filter_value("date_range", raw, column) if {"from", "to"} & set(raw) else None
                got = value and Range(_day(value["from"]) if value["from"] else None,
                                      _day(value["to"]) + _dt.timedelta(days=1) if value["to"] else None)
            else:
                got = self._bucket(column, raw, on)
            if got:
                out[column] = got
        return out

    def _only(self, widget: dict, r: Range) -> str | None:
        """Which months there are rows in, where whole months of ``r`` have none at its start or its end."""
        from havn.engine.wizard.copy import t

        there = [m for m in self._months_of(widget) if (r.start is None or m >= r.start.replace(day=1)) and (r.end is None or m < r.end)]
        if not there:
            return None
        first, last = min(there), max(there)
        early = r.start is not None and first > r.start.replace(day=1)
        # A month that is not over may still be on its way.
        late = r.end is not None and add_months(last, 1) < min(r.end, self.today.replace(day=1))
        if not early and not late:
            return None
        named = [coverage.named(m, "month", self.locale) for m in (first, last)]
        return t("covers.only", self.locale, months=named[0] if first == last else t("covers.span", self.locale, first=named[0], last=named[1]))

    def _run_sql(self, widget: dict, dates: dict, types: dict, timeout_s: float | None, row_cap: int,
                 outside: frozenset[str] = frozenset(), placed_by: frozenset[str] = frozenset()) -> dict:
        """The widget's own SQL with what the viewer picked. ``unfiltered`` names what does not fit it.

        ``outside`` goes round the whole query, and ``placed_by`` is in it already.
        """
        sql, types = widget.get("sql_query") or "", {**self.filter_types, **types}
        table = widget.get("config") if widget.get("widget_type") == "table" and (widget.get("config") or {}).get("showSummary") else None
        picked, left = self.picked(widget)
        picked = {c: v for c, v in picked.items() if c not in placed_by}

        def run(filters: dict, around: frozenset[str] = frozenset(), rows: dict | None = None) -> dict:
            return run_widget_query(self.conn, sql, self.identity, filters={**dates, **filters}, parameters=self.parameters,
                                    filter_types=types, timeout_s=timeout_s, row_cap=row_cap, around=around | outside, table=table,
                                    narrow=(lambda text: relations.narrowed(text, rows)) if rows else None)

        try:
            return {**run(picked), "unfiltered": left}
        except GovernedQueryError as e:
            if not picked or not e.does_not_fit:
                raise
        around, missed = where_filters_fit(self.conn, sql, self.identity, picked, self.parameters, types)
        on_dates: dict[str, Range] = {}
        fits = {c: v for c, v in picked.items() if c not in missed}
        for c in list(missed):
            if not (bucket := self._bucket(c, picked[c], set())):
                continue
            # The same month under the name it has here: the date the widget follows the period by, or a column like it.
            value = {"from": bucket.start.isoformat(), "to": (bucket.end - _dt.timedelta(days=1)).isoformat()}
            of, _, grain = c.rpartition("_")
            for column in (period_column(widget), of, grain):
                if not column or column in fits:
                    continue
                placed, unfit = where_filters_fit(self.conn, sql, self.identity, {column: value}, self.parameters, {column: "date_range"})
                if not unfit:
                    fits[column], types[column], around = value, "date_range", around | placed
                    missed.remove(c)
                    if column == period_column(widget):
                        on_dates = {"on_dates": bucket}
                    break
        rows, missed = self._related(widget, missed)
        if fits or rows:
            try:
                return {**run(fits, around, rows), "unfiltered": [*left, *missed], **on_dates}
            except GovernedQueryError as e:
                if not e.does_not_fit:
                    raise
        return {**run({}), "unfiltered": [*left, *picked]}

    def _columns(self, widget: dict, got: dict) -> tuple[list[str], list[str], list]:
        metric, drawn = got["metric"], got.get("picture")
        if drawn and got["form"] != "table":
            names = pictures.column_names(drawn, self.locale)
            return names, ["DATE" if drawn["grain"] else "VARCHAR", *["DOUBLE"] * (len(names) - 1)], pictures.named_rows(drawn, self.locale)
        if got["form"] == "table":
            table = got.get("table") or {"columns": [], "rows": []}
            columns = table["columns"]
            rows = table["rows"]
            # A table has the newest first. Along an axis time runs the other way.
            if got.get("grain") and self._drawn_as(widget, got)[0] == "chart" and columns and columns[0]["type"].startswith(("DATE", "TIMESTAMP")):
                rows = sorted(rows, key=lambda row: str(row[0]))
            types = [c["type"] for c in columns]
            for i, kind in enumerate(types):
                # The first of a month is a date, and nobody asked what time it was.
                if kind.startswith("TIMESTAMP") and all(row[i] is None or str(row[i])[10:].strip(" T0:.+") == "" for row in rows):
                    types[i] = "DATE"
                    rows = [[*row[:i], None if row[i] is None else str(row[i])[:10], *row[i + 1:]] for row in rows]
            return [c["name"] for c in columns], types, [
                [numbered.plain(v) if c.get("numbered") else (c.get("names") or {}).get(v, v) if isinstance(v, str) else v for v, c in zip(row, columns)] for row in rows]
        if got["form"] == "bars":
            dim = str((self.source(widget) or {})["spec"]["dimensions"][0])
            return [dim, metric], ["VARCHAR", "DOUBLE"], list(got.get("bars") or [])
        if got["form"] in ("line", "column"):
            return [str(got.get("grain")), metric], ["DATE", "DOUBLE"], list(got.get("points") or [])
        if got["value"] is None:
            return [metric], ["DOUBLE"], []
        if first := self._first(got):
            return [metric], ["DOUBLE"], [[first["value"]]]
        change = got.get("change")
        if change:
            return [metric, "previous_period"], ["DOUBLE", "DOUBLE"], [[got["value"], change["previous"]]]
        return [metric], ["DOUBLE"], [[got["value"]]]

    @staticmethod
    def _first(got: dict) -> dict | None:
        """The name that stands first, where the question is who or which: one number has room for no more."""
        return ((got.get("opening") or {}).get("rows") or [got.get("lead")])[0]

    def _rest(self, got: dict) -> str | None:
        """What the names there is no colour for are called together, where the chart has a piece for them."""
        drawn = got.get("picture") if got["form"] != "table" else None
        return pictures.rest_word(self.locale) if drawn and (drawn.get("rest") or any(s["rest"] for s in drawn["series"])) else None

    @staticmethod
    def _adds(got: dict) -> bool:
        """Whether a number at one place is a part of a whole, so that it can be said how much of it."""
        return bool((got.get("picture") or got).get("adds"))

    @staticmethod
    def _whole(got: dict) -> Any:
        return (got.get("picture") or got).get("whole")

    @staticmethod
    def _counts(got: dict) -> dict | None:
        """How many names there are to choose a number of: ``names`` with a mark or a colour each, ``along`` the axis."""
        drawn = got.get("picture") if got["form"] != "table" else None
        if drawn:
            names, along = drawn.get("names"), drawn.get("along")
        else:
            names, along = (got.get("table") or {}).get("row_count") if got["form"] == "table" else got.get("bar_count") if got["form"] == "bars" else None, None
        return {"names": names, "along": along, "split": bool(drawn and drawn.get("split"))} if names else None

    def _named(self, got: dict) -> tuple[dict, list | None]:
        """``(labels, series)``: a readable word for each column, and which columns can be read against one axis."""
        labels = {got["metric"]: got["label"]} if got.get("label") else {}
        if got["form"] == "figure" and (first := self._first(got)):
            labels = {got["metric"]: first["label"]}
        labels.update({s["name"]: s["label"] for s in (got.get("picture") or {}).get("series") or [] if s.get("label")})
        for c in (got.get("table") or {}).get("columns") or []:
            if c.get("label"):
                labels[c["name"]] = c["label"]
        drawn = got.get("picture") if got["form"] != "table" else None
        series = [{"name": n, "unit": s["unit"], "panel": s["panel"], "mark": s["mark"], "rest": s["rest"],
                   **({"axis": s["axis"]} if s.get("axis") else {})}
                  for n, s in zip(pictures.column_names(drawn, self.locale)[1:], drawn["series"])] if drawn else None
        return labels, series

    def _about(self, widget: dict, got: dict) -> dict:
        from havn.engine.wizard.plan import caveat

        t = self.trust(widget)
        labels, series = self._named(got)
        kind, chart = self._drawn_as(widget, got)
        details, usual = self._set_by_hand(widget, got)
        answer = self.source(widget) or {}
        labels = {**{m: pictures.metric_label(m, answer, self.locale) for m in [got["metric"], *metrics_of(answer)] if m}, **labels}
        return {"form": got["form"], "forms": got["forms"], "widget_type": kind, "chart_type": chart, "usual": usual and not details, "series": series, "title": got["title"], "label": labels.get(got["metric"]), "unit": got["unit"], "amounts": (got.get("look") or {}).get("amounts"),
                "rest": self._rest(got), "left": (got.get("picture") or {}).get("left") if got["form"] != "table" else None,
                "split": self._split_by(got),
                "adds": bool(self._adds(got)), "whole": self._whole(got), "counts": self._counts(got),
                "labels": labels, "grain": got.get("grain"), "from": got.get("from"), "to": got.get("to"),
                "in_period": got["in_period"], "period": self.period.id, "change": got.get("change"),
                "year_change": got.get("year_change"), "begins": got.get("begins"), "deviates": bool(got.get("deviates")),
                "unfiltered": got["unfiltered"], "why": self.why_not(widget, got["unfiltered"]), "covers": got.get("covers"), "caveat": caveat(answer, self.locale), "checked": checked(t), "checked_at": t["checked_at"],
                "updated_at": t["updated_at"],
                # A link shows what it showed when it was made: the chart, and no sum of names that are not on it.
                "figure": {k: got[k] for k in _FIGURE if got.get(k) is not None} if self.opens_rest else None}

    def fingerprint(self, widget: dict) -> str:
        """What decides a widget's result besides the viewer and the filters: the text a cache keys on."""
        ignores = json.dumps((widget.get("config") or {}).get("ignores"), sort_keys=True, default=str)
        if self.filters or self.clicks:
            ignores += relations.stamp(self.project_dir)
        if store.source_of(widget) == "sql":
            sql = f"{widget.get('sql_query') or ''}\n-- {ignores}"
            column = period_column(widget)
            sql = f"{sql}\n-- {self.currency}" if self.currency else sql
            return f"{sql}\n-- {column} in {self.period_id} on {self.today}" if column else sql
        answer = self.source(widget)
        used = {m: self.metrics[m].to_dict() for m in ((answer or {}).get("spec") or {}).get("metrics") or []
                if m in self.metrics}
        text = json.dumps([answer, used, ignores, widget.get("widget_type"), widget.get("chart_type"),
                           form_of(widget, timed=True), form_of(widget, timed=False),
                           (widget.get("config") or {}).get("step"), order_of(widget), rows_of(widget, answer or {}), along_of(widget), rest_of(widget), self.opens_rest,
                           bool((widget.get("config") or {}).get("oneChart")), self.period_id,
                           self.today, self.locale, widget.get("title"), self.currency], sort_keys=True, default=str)
        return hashlib.sha256(text.encode()).hexdigest()

    # -- tiles, for the simple view ----------------------------------------

    def view(self) -> dict:
        """The dashboard's period and its tiles in reading order."""
        days = self.days
        first, newest = min(days, default=None), max(days, default=None)
        months = []
        at = newest
        while at and first and add_months(at, 0) >= first.replace(day=1):
            months.append(at.strftime("%Y-%m"))
            at = add_months(at, -1)
        shown = self.period
        years = list(dict.fromkeys(m[:4] for m in months))
        quarters = list(dict.fromkeys(f"{m[:4]}-Q{(int(m[5:]) + 2) // 3}" for m in months))
        tiles = [t for w in store.in_reading_order(self.dashboard) if (t := self.tile(w)) is not None]
        return {"period": _plain({"id": shown.id, "kind": shown.kind, "start": shown.range.start, "end": shown.range.end,
                                  "first": first, "last": newest, "months": months, "quarters": quarters,
                                  "years": years}), "tiles": tiles}

    def tile(self, widget: dict) -> dict | None:
        source = store.source_of(widget)
        base = {"id": widget["id"], "source": source, "size": size_of(widget.get("position")),
                "locked": bool((widget.get("config") or {}).get("locked")),
                "height": None, "answer": widget.get("source_ref") if source == "answer" else None, "named": bool(widget.get("title")),
                "page": layout.page_of(widget, layout.pages_of(self.dashboard))}
        if widget.get("widget_type") in ("text", "image", "filter"):
            base["background"] = (widget.get("config") or {}).get("bgColor") or None
        if (drawn := filter_choices.on_page(self.dashboard, widget)) is not None:
            return {**base, "form": "text", "forms": [], "title": widget.get("title") or drawn.get("label") or "", "text": "", "image": None,
                    "note": {"plain": True} if (widget.get("config") or {}).get("plain") else None,
                    "filter": {**{k: drawn[k] for k in ("id", "label", "type", "column", "placeholder", "shown") if drawn.get(k)},
                               "value": None if drawn["column"] in self.unseen else self.filters.get(drawn["column"]), "unseen": drawn["column"] in self.unseen},
                    "problem": None, "timed": False, "in_period": False, "trust": None}
        if widget.get("widget_type") in ("text", "image"):
            config = widget.get("config") or {}
            pictured = widget["widget_type"] == "image"
            shown = str(config.get("image_url") or "") if pictured else str(config.get("content") or widget.get("sql_query") or "")
            return {**base, "form": "text", "forms": [], "title": widget.get("title") or "", "text": "" if pictured else shown.strip(),
                    "image": {"src": shown, "fit": config.get("fit") or "contain"} if pictured else None,
                    "note": {k: config[k] for k in ("plain", "noteSize", "noteAlign", "noteColor") if config.get(k)} or None,
                    "problem": None, "timed": False, "in_period": False, "trust": None} if shown.strip() else None
        if not runs_query(widget) or widget.get("widget_type") == "filter":
            return None
        if source != "sql":
            got = self.figures(widget)
            base["height"] = height_of(widget, got["form"])
            return _plain({**base, **got, "mark_column": self._marked_by(widget, got), **self._made(widget, got), "trust": None if got["problem"] == "deleted" else self.trust(widget)})
        return self._sql_tile(widget, base)

    def choosing(self, given: dict | None) -> "DashboardRun":
        """The same with what the reader has chosen in ``given``. The rest is as the dashboard starts."""
        self.filters = {k: v for k, v in {**self.filters, **(given or {})}.items() if v not in (None, "", [])}
        return self

    @cached_property
    def unseen(self) -> set[str]:
        """The filters that start with a name this reader may not see."""
        starts = filter_choices.starting(self.dashboard.get("filters"), self.today)
        return filter_choices.unseen(self.conn, self.dashboard.get("filters"), {c: v for c, v in starts.items() if self.filters.get(c) == v}, self.identity)

    def said(self, filters: list | None = None) -> list[str]:
        """What is chosen in ``filters``, or in all of them, as a person reads it."""
        out: dict[str, str] = {}
        for f in self.dashboard.get("filters") or [] if filters is None else filters:
            if isinstance(f, dict) and (value := self.filters.get(f.get("column"))) not in (None, "", []):
                out.setdefault(f["column"], filter_choices.in_words(f, None if f["column"] in self.unseen else value, self.locale))
        return list(out.values())

    def _drawn_as(self, widget: dict, got: dict) -> tuple[str, str | None]:
        picture = got.get("picture") if got["form"] != "table" else None
        return drawn_as(widget, got["form"], timed=bool(got["timed"]), drawn=picture["form"] if picture else None)

    @staticmethod
    def _shown_names(got: dict) -> list:
        """The names in the picture that can have a colour of their own."""
        drawn = got.get("picture") or {}
        return [*(s["name"] for s in drawn.get("series") or []), *(row[0] for row in [*(drawn.get("rows") or []), *(got.get("bars") or [])])]

    def _set_by_hand(self, widget: dict, got: dict) -> tuple[dict, bool]:
        """``(details, usual)``: the settings the simple view's own drawing of the form does not follow, and whether
        the chart is the usual one for the form."""
        kind, chart = self._drawn_as(widget, got)
        details = look.details_of(widget.get("config") or {}, kind, got["form"], chart)
        return details, (kind, chart) == stored_as(got["picture"]["form"] if got.get("picture") and got["form"] != "table" else got["form"])

    def _made(self, widget: dict, got: dict) -> dict:
        """How the engineer view draws this widget, where that is more than the simple view's own drawing of its form.

        Then the simple view draws it with the same chart, from the same columns, by the same settings.
        """
        config = widget.get("config") or {}
        if got.get("table") and got["form"] == "table":
            table = got["table"]["columns"]
            config = {**config, **self._written_answer({**widget, "widget_type": "table"}, got, [c["name"] for c in table], [str(c.get("type")) for c in table])}
            widget = {**widget, "config": config}
        out: dict[str, Any] = {"background": config.get("bgColor") or None, "empty_text": config.get("emptyStateMessage") or None}
        if got["problem"] or got["form"] is None:
            return out
        kind, chart = self._drawn_as(widget, got)
        details, usual = self._set_by_hand(widget, got)
        out["chart_type"] = chart
        if usual and not details:
            return out
        columns, types, rows = self._columns(widget, got)
        labels, series = self._named(got)
        names = {**labels, **look.given_names(details)}
        unit = {"suffix": f" {got['unit']}"} if got.get("unit") else {}
        return {**out, "made": {"widget_type": kind, "chart_type": chart, "usual": usual, "columns": columns, "column_types": types,
                                "rows": rows, "labels": names, "series": series, "grain": got.get("grain"), "rest": self._rest(got),
                                "left": (got.get("picture") or {}).get("left"), "adds": self._adds(got), "whole": self._whole(got),
                                "config": {**unit, **with_currency({**(got.get("look") or {}), **details}, self.currency), "_visual": {"columnDisplayNames": names}}}}

    @staticmethod
    def _split_by(got: dict) -> str | None:
        """The column whose names are the series of the chart."""
        drawn = got.get("picture") if got["form"] != "table" else None
        return str(drawn["split"]) if drawn and drawn.get("split") and not drawn.get("split_grain") else None

    def _marked_by(self, widget: dict, got: dict) -> str | None:
        """The column the marks of the tile are values of."""
        if got["form"] in ("table", "figure") or got["problem"]:
            return None
        if got.get("picture"):
            return str(got["picture"]["x"])
        dims = ((self.source(widget) or {}).get("spec") or {}).get("dimensions") or []
        return str(dims[0]) if got["form"] == "bars" and dims else got.get("grain")

    def _sql_tile(self, widget: dict, base: dict) -> dict:
        """A widget made in the engineer view: shown as it is there, with its declared parameters."""
        most = SQL_TILE_ROWS if widget.get("widget_type") == "table" else WIDGET_ROW_CAP
        read, problem = _guarded(self._name(widget), lambda: self._own_sql(widget, None, most))
        got, r = read or (None, None)
        kind = widget.get("widget_type")
        saved = widget.get("config") or {}
        config = with_currency(strip_sql(
            {k: v for k, v in {**saved, **(self._written(widget, got) if got else {})}.items() if k not in ("_visual", "periodColumn", "bgColor", "emptyStateMessage")}), self.currency)
        visual = saved.get("_visual") if isinstance(saved.get("_visual"), dict) else {}
        if visual.get("columnDisplayNames") or visual.get("table") or visual.get("readAs"):
            # ``table`` says the builder named the columns, never which table it was.
            config["_visual"] = {"columnDisplayNames": visual.get("columnDisplayNames") or {},
                                 **({"table": True} if visual.get("table") else {}),
                                 **({"readAs": visual["readAs"]} if visual.get("readAs") else {})}
        return _plain({**base, "form": {"kpi": "figure", "table": "table"}.get(str(kind), "chart"), "forms": [],
                       "title": widget.get("title") or "", "chart_type": widget.get("chart_type"), "config": config,
                       "background": saved.get("bgColor") or None, "empty_text": saved.get("emptyStateMessage") or None,
                       "result": {k: got[k] for k in ("columns", "column_types", "rows", "truncated", "adds", "totals", "total_by", "per", "divides", "without") if k in got} if got else None,
                       "covers": self._only(widget, r) if r and got and got["rows"] else None,
                       "unfiltered": got["unfiltered"] if got else [], "why": self.why_not(widget, got["unfiltered"]) if got else {}, "undated": bool(got and got.get("undated")),
                       "timed": False, "in_period": r is not None, "from": r.start if r else None,
                       "to": r.end if r else None, "problem": problem or (None if got and got["rows"] else "empty"),
                       "trust": None})


def new_widget_for(run: DashboardRun, source: str, ref: str, form: str | None = None) -> dict:
    """A widget on ``ref`` in the form asked for, or the one its data suggests. Raises DashboardError."""
    source, ref_ = store.check_source(source, ref)
    probe = {"source": source, "source_ref": ref_, "config": {}}
    answer = run.source(probe)
    if source == "sql" or answer is None:
        raise store.DashboardError(f"there is no {source} called {ref}")
    widget = store.answer_widget({**answer, "slug": ref_}, form or default_form(answer, run.metrics))
    return {**widget, "source": source}

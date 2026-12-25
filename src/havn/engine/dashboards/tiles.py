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
from decimal import Decimal
from pathlib import Path
from typing import Any

from havn.engine.dashboards import store
from havn.engine.dashboards.forms import default_form, fit_form, form_of, forms_for, size_of
from havn.engine.dashboards.windows import (
    DEFAULT_PERIOD,
    Range,
    Window,
    applies,
    on_buckets,
    resolve,
    valid_period,
    workspace_today,
)
from havn.engine.dashboards.queries import (
    WIDGET_ROW_CAP,
    _infer_type,
    declared_filter_types,
    declared_parameters,
    normalize_filter_value,
    run_widget_query,
    runs_query,
    dashboard_freshness,
    widget_table_refs,
)
from havn.engine.governed_query import GovernedQueryError, QueryIdentity
from havn.engine.sharing import strip_sql
from havn.engine.wizard import answers
from havn.engine.wizard.periods import MONTHS_IN, add_months, aligned

logger = logging.getLogger("havn.engine.dashboards")

#: Rows of a table and bars of a bar chart on a tile; the answer page has the rest.
TILE_ROWS = 8
#: More points than this are read in a longer step.
MAX_POINTS = 62
#: Points before the newest one on a tile the period does not reach.
FREE_POINTS = 24
#: Rows of a widget's own SQL that the simple view draws.
SQL_TILE_ROWS = 1000

_COARSER = {"day": ("week", "month"), "week": ("month",)}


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
        return {"metrics": [metric.name], "dimensions": dims, "grain": grain if grain in _STEPS else None}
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
    return {"slug": None, "title": ref.replace("_", " ").capitalize(), "spec": _metric_spec(widget, metric),
            "models": [metric.model]}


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

    def __init__(self, conn, answer: dict, metrics: dict, user: dict, filters: list | None = None) -> None:
        self.conn, self.answer, self.metrics, self.user = conn, answer, metrics, user
        self.filters = filters or []
        self.spec = answer.get("spec") or {}
        self.metric = str((self.spec.get("metrics") or [""])[0])
        self.grain: str | None = self.spec.get("grain")

    def sql(self, r: Range | None = None, **changes: Any) -> str:
        """The answer's spec with ``changes``, in the part of ``r`` its own dates allow."""
        from havn.engine.ai.spec import QuerySpec, compile_spec

        spec = QuerySpec.from_dict(self.spec)
        spec.limit = None
        for name, value in changes.items():
            setattr(spec, name, value)
        spec.filters = [*spec.filters, *self.filters]
        r = r or Range()
        spec.start = max((str(x) for x in (spec.start, r.start) if x), default=None)
        spec.end = min((str(x) for x in (spec.end, r.end) if x), default=None)
        if spec.start and spec.end and spec.start >= spec.end:
            # The answer's own dates and the range do not meet: nothing, rather than a wrong range.
            spec.start = spec.end
        return compile_spec(spec, self.metrics)

    def rows(self, sql: str) -> dict:
        return answers.read_rows(self.conn, sql, self.user)

    def total(self, r: Range | None = None) -> Any:
        """The answer's first number with every split taken away; None when there is nothing in ``r``."""
        rows = self.rows(self.sql(r, metrics=[self.metric], dimensions=[], grain=None, order_by=[]))["rows"]
        return _number(rows[0][-1]) if rows else None

    def series(self, grain: str, r: Range | None = None) -> list[tuple[_dt.date, Any]]:
        """The first number per ``grain``, oldest first."""
        from havn.engine.ai.spec import OrderTerm

        sql = self.sql(r, metrics=[self.metric], dimensions=[], grain=grain, order_by=[OrderTerm(grain, "desc")])
        return [(_day(row[0]), _number(row[-1])) for row in reversed(self.rows(sql)["rows"]) if row[0] is not None]

    def finest(self) -> str:
        """The longest stretch of time one row of the answer's model covers, at most the answer's own.

        An answer per quarter can be built from a model with one row per
        quarter, and then there is no number for a month in it.
        """
        candidates = {"year": ("year", "quarter"), "quarter": ("quarter",)}.get(str(self.grain), ())
        days = [d for d, _ in self.series("day")] if candidates else []
        return next((u for u in candidates if days and all(aligned(d, u) for d in days)), "month")

    def parts(self, r: Range | None = None) -> list[tuple[Any, Any]]:
        """The first number per value of the first dimension, in the answer's own order or largest first."""
        from havn.engine.ai.spec import OrderTerm

        dim = str(self.spec["dimensions"][0])
        got = self.rows(self.sql(r, metrics=[self.metric], dimensions=[dim], grain=None,
                                 order_by=self._order({dim, self.metric}) or [OrderTerm(self.metric)]))
        return [(row[0], _number(row[-1])) for row in got["rows"] if row[-1] is not None]

    def table(self, r: Range | None, project_dir: Path, locale: str) -> dict:
        """The first rows: per period when time is the answer's only split, else added up over ``r``."""
        from havn.engine.ai.spec import OrderTerm
        from havn.engine.wizard.flows.new_question import table_payload
        from havn.engine.wizard.plan import column_labels

        dims = list(self.spec.get("dimensions") or [])
        grain = None if dims else self.grain
        named = {*dims, *(self.spec.get("metrics") or []), *([grain] if grain else [])}
        order = self._order(named) or [OrderTerm(grain or self.metric)]
        sql = self.sql(r, grain=grain, order_by=order)
        got = self.rows(sql)
        got["masked"] = answers.masked_columns(self.conn, project_dir, sql, got["columns"], self.user)
        got["rows"] = got["rows"][:TILE_ROWS]
        return table_payload(got, column_labels(self.answer, locale))

    def _order(self, named: set[str]) -> list:
        from havn.engine.ai.spec import QuerySpec

        return [o for o in QuerySpec.from_dict(self.spec).order_by if o.field in named]


# ---------------------------------------------------------------------------
# Figures in a period
# ---------------------------------------------------------------------------


_STEPS = ("day", "week", "month", "quarter", "year")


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
            # A share of zero or of a loss says nothing.
            "percent": float(now - before) / float(before) * 100 if before > 0 else None,
            "now": [r_now.start, r_now.end], "then": [r_then.start, r_then.end]}


def _timed(reader: Reader, history: list[tuple[_dt.date, Any]], period: Window) -> dict:
    """Figure, change and points of an answer with a time in it, in ``period``."""
    grain = str(reader.grain)
    if not applies(period.kind, grain) and applies(period.kind, finer := reader.finest()):
        # Per year, from rows per month: a month of it can be read.
        grain, history = finer, reader.series(finer)
    if not applies(period.kind, grain):
        # The newest number, as on the answer's own page.
        at, value = history[-1]
        out: dict[str, Any] = {"in_period": False, "value": value, "grain": grain, "mark": at,
                               "from": at, "to": _next(at, grain), "points": history[-FREE_POINTS:]}
        if len(history) > 1:
            was, before = history[-2]
            out["change"] = _change("before", value, before, Range(at), Range(was, at))
        return out
    r = on_buckets(period.range, grain)
    inside = _inside(history, r)
    out = {"in_period": True, "range": r, "value": reader.total(r) if inside else None, "grain": grain, "mark": None,
           "from": inside[0][0] if inside else r.start, "to": _next(inside[-1][0], grain) if inside else r.end}
    if period.now and period.then and inside:
        now, then = on_buckets(period.now, grain), on_buckets(period.then, grain)
        if then.start and history[0][0] <= then.start:
            value = out["value"] if now == r else reader.total(now)
            out["change"] = _change(period.kind, value, reader.total(then), now, then)
    if period.kind == "month" and grain == "month" and inside:
        # One column alone shows nothing, so the year before it stands beside it.
        out["points"] = _inside(history, Range(add_months(period.range.start, -11), period.range.end))
        out["mark"] = inside[-1][0]
    else:
        out["points"] = inside
    for longer in _COARSER.get(grain, ()):
        if len(out["points"]) <= MAX_POINTS:
            break
        out["points"], out["grain"] = reader.series(longer, r), longer
    return out


def _figures(reader: Reader, form: str, history: list | None, period: Window, project_dir: Path, locale: str) -> dict:
    out: dict[str, Any] = {}
    r: Range | None = None
    if history is not None:
        if not history:
            return {"problem": "empty"}
        out = _timed(reader, history, period)
        r = out.pop("range", None)
        if r is not None and out["value"] is None and not out["points"]:
            return {**out, "problem": "empty"}
    else:
        out = {"in_period": False, "value": reader.total()}
    # Points and bars come along whatever the form is, so that switching shows at once.
    out["points"] = _filled(out.pop("points", []), str(out.get("grain")))
    if reader.spec.get("dimensions"):
        parts = reader.parts(r)
        out.update(bars=parts[:TILE_ROWS], bar_count=len(parts))
    if form == "table":
        out["table"] = reader.table(r, project_dir, locale)
    if form != "table" and out["value"] is None:
        out["problem"] = "empty"
    return out


def _plain(value: Any) -> Any:
    from havn.engine.wizard.flows.new_question import _json_value

    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return _json_value(value)


def _locale(config) -> str:
    from havn.engine.wizard.config import WizardConfigError, load_wizard_config

    try:
        return load_wizard_config(config).locale
    except WizardConfigError:
        return "en"


def _guarded(name: str, read) -> tuple[Any, str | None]:
    """What ``read()`` returns, or why this tile has no numbers. The other tiles still show."""
    from havn.engine.masking_rewriter import MaskedColumnAccessError

    try:
        return read(), None
    except (MaskedColumnAccessError, Unreadable):
        return None, "hidden"
    except GovernedQueryError as e:
        logger.info("%s does not run on a dashboard: %s", name, e)
        return None, "hidden" if e.status_code == 403 else "failed"
    except Exception:  # noqa: BLE001 - shown on the tile, logged for the engineer
        logger.warning("%s does not run on a dashboard", name, exc_info=True)
        return None, "failed"


# ---------------------------------------------------------------------------
# Trust
# ---------------------------------------------------------------------------


def trust(conn, project_dir: Path, answer: dict, user: dict, locale: str) -> dict:
    """The answer's checks as ``user`` may see them, whether they still hold, and how old the data is."""
    from havn.engine.wizard import warehouse

    models = list(answer.get("models") or [])
    built = [b for b in (warehouse.last_built(conn, m) for m in models) if b is not None]
    out = {"checks": [], "checked_at": None, "stale": True, "updated_at": min(built) if built else None}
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
        return "failed"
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


class DashboardRun:
    """A dashboard read by ``identity``. ``filters`` and ``parameters`` are what the viewer picked."""

    def __init__(self, conn, dashboard: dict, identity: QueryIdentity, config, *, filters: dict | None = None,
                 parameters: dict | None = None, period: str | None = None, locale: str | None = None) -> None:
        self.conn, self.dashboard, self.identity, self.config = conn, dashboard, identity, config
        self.project_dir = Path(config.project_dir)
        self.user = {"username": identity.username, "role": identity.role, "attributes": identity.attributes}
        self.filters, self.parameters = filters or {}, parameters or {}
        self.filter_types = declared_filter_types(dashboard.get("filters"))
        saved = (dashboard.get("settings") or {}).get("period")
        self.period_id = next((p for p in (period, saved) if p and valid_period(p)), DEFAULT_PERIOD)
        self.locale = locale or _locale(config)
        self.today = workspace_today(config)
        self._metrics: dict | None = None
        self._found: dict[str, dict | None] = {}
        self._history: dict[str, tuple[list | None, str | None]] = {}
        self._trust: dict[str, dict] = {}
        self._period: Window | None = None

    # -- what the widgets refer to ---------------------------------------

    @property
    def metrics(self) -> dict:
        if self._metrics is None:
            from havn.engine.semantic import load_metrics

            self._metrics, _ = load_metrics(self.project_dir)
        return self._metrics

    def referring(self) -> list[dict]:
        """The widgets that show an answer or a metric."""
        return [w for w in self.dashboard["widgets"] if runs_query(w) and store.source_of(w) != "sql"]

    def source(self, widget: dict) -> dict | None:
        key = self._key(widget)
        if key not in self._found:
            try:
                self._found[key] = resolve_source(widget, self.project_dir, self.metrics)
            except SourceGone:
                self._found[key] = None
        return self._found[key]

    @staticmethod
    def _key(widget: dict) -> str:
        spec = (widget.get("config") or {}).get("spec") if store.source_of(widget) == "metric" else None
        return json.dumps([store.source_of(widget), widget.get("source_ref"), spec], sort_keys=True, default=str)

    def _filters_for(self, answer: dict) -> tuple[list, Range | None, list[str]]:
        """The viewer's filters in the answer's terms: ``(filters, dates, columns that do not reach it)``."""
        from havn.engine.semantic import DimensionFilter

        named = [self.metrics[m] for m in (answer.get("spec") or {}).get("metrics") or [] if m in self.metrics]
        dims = set.intersection(*(set(m.dimensions) for m in named)) if named else set()
        times = {m.time_dimension for m in named if m.time_dimension}
        grain = (answer.get("spec") or {}).get("grain")
        out, dates, missed = [], None, []
        for column, raw in self.filters.items():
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
            else:
                missed.append(column)
        return out, dates, missed

    def _reader(self, answer: dict) -> Reader:
        return Reader(self.conn, answer, self.metrics, self.user, self._filters_for(answer)[0])

    def history(self, widget: dict) -> tuple[list | None, str | None]:
        """The answer's first number per period of its own, all of them; None when it has no time in it."""
        key, answer = self._key(widget), self.source(widget)
        if answer is None:
            return None, "deleted"
        if key not in self._history:
            reader = self._reader(answer)
            self._history[key] = (_guarded(self._name(widget), lambda: reader.series(str(reader.grain)))
                                  if reader.grain else (None, None))
        return self._history[key]

    @staticmethod
    def _name(widget: dict) -> str:
        return f"{store.source_of(widget)} {widget.get('source_ref') or widget.get('id')}"

    @property
    def days(self) -> list[_dt.date]:
        return [d for w in self.referring() for d, _ in self.history(w)[0] or []]

    @property
    def period(self) -> Window:
        """The same dates for every tile: they end where the newest of the dashboard's numbers is."""
        if self._period is None:
            # The newest number can be dated ahead, such as an invoice for next month.
            days = self.days if self.period_id != "all" else []
            past = [d for d in days if d <= self.today]
            self._period = resolve(self.period_id, self.today, max(past or days, default=None))
        return self._period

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
        from havn.engine.wizard.plan import column_labels, unit

        answer = self.source(widget)
        if answer is None:
            return {"title": widget.get("title") or str(widget.get("source_ref") or ""), "form": None, "forms": [],
                    "problem": "deleted", "timed": False, "in_period": False, "value": None, "change": None}
        spec = answer.get("spec") or {}
        form = fit_form(answer, form_of(widget, timed=bool(spec.get("grain"))))
        _, dates, missed = self._filters_for(answer)
        period = Window("custom", dates) if dates else self.period
        rows, problem = self.history(widget)
        got: dict = {}
        if problem is None:
            read, problem = _guarded(self._name(widget), lambda: _figures(
                self._reader(answer), form, rows, period, self.project_dir, self.locale))
            got = read or {}
        metric = str((spec.get("metrics") or [""])[0])
        return {"title": widget.get("title") or pick(answer.get("title"), self.locale) or "", "form": form,
                "forms": forms_for(answer), "metric": metric,
                "label": column_labels(answer, self.locale).get(metric.lower()), "unit": unit(answer, self.locale),
                "timed": bool(spec.get("grain")), "in_period": False, "value": None, "change": None,
                "unfiltered": missed, "problem": problem, **got}

    # -- columns and rows, for the editor, published pages and reports ----

    def result(self, widget: dict, *, timeout_s: float | None = None, row_cap: int = WIDGET_ROW_CAP) -> dict:
        """``{columns, column_types, rows, row_count, truncated}`` of one widget, and for an answer or a metric
        ``tile``: what the figure is, its period and its checks. Raises GovernedQueryError or FilterValueError."""
        if store.source_of(widget) == "sql":
            return run_widget_query(self.conn, widget.get("sql_query") or "", self.identity, filters=self.filters,
                                    parameters=self.parameters, filter_types=self.filter_types, timeout_s=timeout_s,
                                    row_cap=row_cap)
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
            "tile": self._about(widget, got),
        })

    def _columns(self, widget: dict, got: dict) -> tuple[list[str], list[str], list]:
        metric = got["metric"]
        if got["form"] == "table":
            table = got.get("table") or {"columns": [], "rows": []}
            return [c["name"] for c in table["columns"]], [c["type"] for c in table["columns"]], table["rows"]
        if got["form"] == "bars":
            dim = str((self.source(widget) or {})["spec"]["dimensions"][0])
            return [dim, metric], ["VARCHAR", "DOUBLE"], list(got.get("bars") or [])
        if got["form"] in ("line", "column"):
            return [str(got.get("grain")), metric], ["DATE", "DOUBLE"], list(got.get("points") or [])
        if got["value"] is None:
            return [metric], ["DOUBLE"], []
        change = got.get("change")
        if change:
            return [metric, "previous_period"], ["DOUBLE", "DOUBLE"], [[got["value"], change["previous"]]]
        return [metric], ["DOUBLE"], [[got["value"]]]

    def _about(self, widget: dict, got: dict) -> dict:
        t = self.trust(widget)
        labels = {got["metric"]: got["label"]} if got.get("label") else {}
        for c in (got.get("table") or {}).get("columns") or []:
            if c.get("label"):
                labels[c["name"]] = c["label"]
        return {"form": got["form"], "forms": got["forms"], "title": got["title"], "unit": got["unit"],
                "labels": labels, "grain": got.get("grain"), "from": got.get("from"), "to": got.get("to"),
                "in_period": got["in_period"], "period": self.period.id, "change": got.get("change"),
                "unfiltered": got["unfiltered"], "checked": checked(t), "checked_at": t["checked_at"],
                "updated_at": t["updated_at"]}

    def fingerprint(self, widget: dict) -> str:
        """What decides a widget's result besides the viewer and the filters: the text a cache keys on."""
        if store.source_of(widget) == "sql":
            return widget.get("sql_query") or ""
        answer = self.source(widget)
        used = {m: self.metrics[m].to_dict() for m in ((answer or {}).get("spec") or {}).get("metrics") or []
                if m in self.metrics}
        text = json.dumps([answer, used, form_of(widget, timed=True), form_of(widget, timed=False), self.period_id,
                           self.today, self.locale, widget.get("title")], sort_keys=True, default=str)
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
        tiles = [t for w in store.in_reading_order(self.dashboard) if (t := self.tile(w)) is not None]
        return {"period": _plain({"id": shown.id, "kind": shown.kind, "start": shown.range.start, "end": shown.range.end,
                                  "first": first, "last": newest, "months": months}), "tiles": tiles}

    def tile(self, widget: dict) -> dict | None:
        source = store.source_of(widget)
        base = {"id": widget["id"], "source": source, "size": size_of(widget.get("position")),
                "answer": widget.get("source_ref") if source == "answer" else None, "named": bool(widget.get("title"))}
        if widget.get("widget_type") == "text":
            text = str((widget.get("config") or {}).get("content") or widget.get("sql_query") or "").strip()
            return {**base, "form": "text", "forms": [], "title": widget.get("title") or "", "text": text,
                    "problem": None, "timed": False, "in_period": False, "trust": None} if text else None
        if not runs_query(widget) or widget.get("widget_type") == "filter":
            return None
        if source != "sql":
            got = self.figures(widget)
            return _plain({**base, **got, "trust": None if got["problem"] == "deleted" else self.trust(widget)})
        return self._sql_tile(widget, base)

    def _sql_tile(self, widget: dict, base: dict) -> dict:
        """A widget made in the engineer view: shown as it is there, with its declared parameters."""
        defaults = {name: p.get("default") for name, p in declared_parameters(self.dashboard.get("settings")).items()}
        got, problem = _guarded(self._name(widget), lambda: run_widget_query(
            self.conn, widget["sql_query"], self.identity, parameters={**defaults, **self.parameters},
            row_cap=SQL_TILE_ROWS))
        kind = widget.get("widget_type")
        saved = widget.get("config") or {}
        config = strip_sql({k: v for k, v in saved.items() if k != "_visual"})
        if names := (saved.get("_visual") or {}).get("columnDisplayNames"):
            config["_visual"] = {"columnDisplayNames": names}
        return _plain({**base, "form": {"kpi": "figure", "table": "table"}.get(str(kind), "chart"), "forms": [],
                       "title": widget.get("title") or "", "chart_type": widget.get("chart_type"), "config": config,
                       "result": {k: got[k] for k in ("columns", "column_types", "rows", "truncated")} if got else None,
                       "timed": False, "in_period": False, "problem": problem or (None if got and got["rows"] else "empty"),
                       "trust": None})


def new_widget_for(run: DashboardRun, source: str, ref: str, form: str | None = None) -> dict:
    """A widget on ``ref`` in the form asked for, or the one its data suggests. Raises DashboardError."""
    source, ref_ = store.check_source(source, ref)
    probe = {"source": source, "source_ref": ref_, "config": {}}
    answer = run.source(probe)
    if source == "sql" or answer is None:
        raise store.DashboardError(f"there is no {source} called {ref}")
    widget = store.answer_widget({**answer, "slug": ref_}, form or default_form(answer))
    return {**widget, "source": source}

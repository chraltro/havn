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
from functools import cached_property
from pathlib import Path
from typing import Any

from havn.config import load_project
from havn.engine import looks
from havn.engine.ai.spec import spec_of
from havn.engine.currency import project_currency, with_currency
from havn.engine.dashboards import (
    filter_choices,
    layout,
    look,
    marks,
    naming,
    numbered,
    placed,
    relations,
    remembered,
    store,
    subtotals,
    themes,
    totals,
    upstream,
)
from havn.engine.dashboards.answer_tile import AnswerTile, gone
from havn.engine.dashboards.forms import (
    STEPS,
    along_of,
    drawn_as,
    form_of,
    height_of,
    metrics_of,
    order_of,
    own_way,
    rest_of,
    rows_of,
    size_of,
    stored_as,
    way_of,
)
from havn.engine.dashboards.public import strip_sql
from havn.engine.dashboards.queries import (
    EMPTY,
    ISO_DATE_RE,
    PARAM_RE,
    WIDGET_ROW_CAP,
    dashboard_freshness,
    declared_filter_types,
    declared_parameters,
    kind_of,
    months_with_rows,
    normalize_filter_value,
    period_column,
    quote_column,
    run_widget_query,
    runs_query,
    where_filters_fit,
    widget_table_refs,
)
from havn.engine.dashboards.reader import Reader, day_after, guarded, to_day
from havn.engine.dashboards.trust import checked, trust
from havn.engine.dashboards.widget import config_of
from havn.engine.dashboards.windows import (
    BOOK_YEARS,
    DEFAULT_PERIOD,
    Range,
    Window,
    resolve,
    valid_period,
    workspace_today,
)
from havn.engine.governed_query import GovernedQueryError, QueryIdentity, describe_governed_query, run_governed_query
from havn.engine.report_render import column_numbers, is_code
from havn.engine.semantic import DimensionFilter, load_metrics
from havn.engine.sql_analysis.refs import fetch_column_catalog
from havn.engine.wizard import house
from havn.engine.wizard.config import WizardConfigError, load_wizard_config
from havn.engine.wizard.numbers import coverage, hidden, money, past_balances, small_groups
from havn.engine.wizard.numbers.hidden import page_snapshot
from havn.engine.wizard.numbers.periods import MONTHS_IN, add_months
from havn.engine.wizard.plans.plan import caveat
from havn.engine.wizard.saved import answers

logger = logging.getLogger("havn.engine.dashboards")

#: Rows of a widget's own SQL in a table. A chart adds them up, so it is made from as many as in the engineer view.
SQL_TILE_ROWS = 1000


#: The number over a chart and what stands with it, the same in both views.
_FIGURE = ("value", "of", "lead", "opening", "called", "among", "also", "share", "unfinished", "left_out", "mark", "fixed", "about", "as_of", "so_far", "over", "than_usual", "left", "told", "held", "held_before", "apart")


class SourceGone(LookupError):
    """The answer or metric a widget shows is no longer there."""


# ---------------------------------------------------------------------------
# What a widget refers to
# ---------------------------------------------------------------------------


def _metric_spec(widget: dict, metric) -> dict:
    """The split of a metric widget: what its settings say, else per month, else per first dimension."""
    asked = config_of(widget).get("spec")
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
# Figures in a period
# ---------------------------------------------------------------------------


def _plain(value: Any) -> Any:
    from havn.engine.wizard.flows.question.result import plain_values as plain

    return plain(value)


def _locale(config) -> str:
    try:
        return load_wizard_config(config).locale
    except WizardConfigError:
        return "en"


# ---------------------------------------------------------------------------
# One opening of a dashboard
# ---------------------------------------------------------------------------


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
        self.pressed: dict[str, Any] = {}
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
        decided = house.load(self.project_dir)
        self.week_starts, self.year_starts = decided["week_starts"], decided["year_starts"]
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
        return any(spec_of(a).grain in (None, "", "day") or a.get("window") or a.get("period") for a in said)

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
        spec = config_of(widget).get("spec") if store.source_of(widget) == "metric" else None
        return json.dumps([store.source_of(widget), widget.get("source_ref"), spec], sort_keys=True, default=str)

    def picked(self, widget: dict) -> tuple[dict, list[str]]:
        """What the viewer has picked that reaches ``widget``, and the columns its maker has said it does not follow.

        A chart that is pressed keeps all it shows, and the others follow it. What is pressed in several charts adds up.
        """
        ignores = config_of(widget).get("ignores")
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
                kept[click["column"]] = marks.pressed(self, click)
        return kept, left

    @staticmethod
    def bucket(column: str, value: Any, dated: set[str] | frozenset[str] = frozenset()) -> Range | None:
        """The dates of one month, quarter and so on that was pressed, or of one day of a column in ``dated``.

        The widget editor names a date shown per month ``<column>_month``.
        """
        name = column.rsplit(".", 1)[-1].lower()
        grain = next((g for g in ("day", "week", *MONTHS_IN) if name == g or name.endswith(f"_{g}")),
                     "day" if name in dated else None)
        if grain is None or not isinstance(value, str) or not ISO_DATE_RE.match(value.strip()):
            return None
        try:
            start = to_day(value.strip())
        except ValueError:
            return None
        return Range(start, day_after(start, grain))

    # -- relations between tables -----------------------------------------

    @cached_property
    def relations(self) -> relations.Relations:
        return relations.load(self.project_dir)[0]

    @cached_property
    def _catalog(self) -> dict[str, list[str]]:
        return {t.lower(): [c.lower() for c in columns] for t, columns in fetch_column_catalog(self.conn).items()}

    def _sources_of(self, widget: dict) -> list[str]:
        """The tables ``widget`` reads."""
        if store.source_of(widget) == "sql":
            return [t.lower() for t in widget_table_refs(widget.get("sql_query") or "")]
        answer = self.source(widget) or {}
        return sorted({self.metrics[m].model.lower() for m in spec_of(answer).metrics if m in self.metrics})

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
            found = relations.origin(PARAM_RE.sub("NULL", placed.filled(sql)), name, self._catalog)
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
        kind = kind_of(self.filter_types, column, raw)
        value = normalize_filter_value(kind, raw, column)
        if value is None or not tables or not self.relations:
            raise upstream.CannotOpen("none")
        if kind == "date_range" or self.bucket(column, raw):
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
                describe_governed_query(self.conn, f"SELECT 1 FROM {'.'.join(map(quote_column, table.split('.')))} WHERE {condition}", self.identity)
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
            return PARAM_RE.sub("NULL", placed.filled(widget.get("sql_query") or ""))
        from havn.engine.ai.spec import QuerySpec, compile_spec

        answer = self.source(widget) or {}
        return compile_spec(QuerySpec.from_dict(answer["spec"]), self.metrics)

    def _types_of(self, table: str) -> dict[str, str]:
        schema, name = table.split(".", 1)
        return {str(c).lower(): str(kind) for c, kind in self.conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns WHERE lower(table_schema) = ? AND lower(table_name) = ? "
            "AND table_catalog = current_database() ORDER BY ordinal_position", [schema, name]).fetchall()}

    def tables_behind(self, widget: dict) -> set[str]:
        """What ``widget`` reads, and everything that is made from."""
        return {t for table in self._sources_of(widget) for t in (table, *self._models.above(table))}

    def about_people(self, tables: set[str]) -> bool:
        """Whether any of ``tables`` is about persons."""
        return bool(self._about_people & tables)

    @cached_property
    def _about_people(self) -> set[str]:
        return {f"{schema}.{name}".lower() for schema, name in page_snapshot(self.conn, self.project_dir).about_people}

    @cached_property
    def _models(self) -> upstream.Models:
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

    def filters_for(self, answer: dict, widget: dict) -> tuple[list, Range | None, list[str]]:
        """The viewer's filters in the answer's terms: ``(filters, dates, columns that do not reach it)``."""
        named = [self.metrics[m] for m in spec_of(answer).metrics if m in self.metrics]
        dims = set.intersection(*(set(m.dimensions) for m in named)) if named else set()
        times = {m.time_dimension for m in named if m.time_dimension}
        grain = spec_of(answer).grain
        picked, missed = self.picked(widget)
        out, dates, unknown = [], None, []
        for column, raw in picked.items():
            kind = kind_of(self.filter_types, column, raw)
            value = normalize_filter_value(kind, raw, column)
            if value is None:
                continue
            name = column.rsplit(".", 1)[-1]
            if value != EMPTY and kind == "date_range" and times and name in {*times, *([grain] if grain else [])}:
                last = to_day(value["to"]) + _dt.timedelta(days=1) if value.get("to") else None
                dates = Range(to_day(value["from"]) if value.get("from") else None, last)
            elif name in dims and (value == EMPTY or kind in ("dropdown", "multi_select", "toggle")):
                asked = [None if v == EMPTY else v for v in (value if kind == "multi_select" else [value])]
                out.append(DimensionFilter(name, *(("in", asked) if kind == "multi_select" else ("=", asked[0]))))
            elif name in dims and kind == "number_range":
                out += [DimensionFilter(name, op, value[k]) for k, op in (("min", ">="), ("max", "<="))
                        if value.get(k) is not None]
            elif times and kind == "dropdown" and (bucket := self.bucket(column, value, times)):
                dates = bucket
            else:
                unknown.append(column)
        self._rows_of[str(widget.get("id"))], unknown = self._related(widget, unknown) if unknown else ({}, [])
        return out, dates, [*missed, *unknown]

    def reader(self, answer: dict, widget: dict) -> Reader:
        reader = self.unchosen(answer, self.filters_for(answer, widget)[0])
        reader.rows_of = self._rows_of.get(str(widget.get("id"))) or {}
        return reader

    def unchosen(self, answer: dict, filters: list | None = None) -> Reader:
        """What reads ``answer`` with nothing of what is chosen on the page but ``filters``."""
        metric = self.metrics.get(spec_of(answer).metric)
        key = (str(metric.model), str(metric.time_dimension)) if metric else ("", "")
        if key not in self._covers:
            self._covers[key] = coverage.of(self.conn, metric, self.user, self.project_dir)
        reader = Reader(self.conn, answer, self.metrics, self.user, filters or [], self.locale, self._covers[key])
        reader.currency = self.currency
        return reader

    def history(self, widget: dict) -> tuple[list | None, str | None]:
        """The answer's first number per period of its own, all of them; None when it has no time in it."""
        key, answer = f"{self._key(widget)}|{self.picked(widget)}", self.source(widget)
        if answer is None:
            return None, "deleted"
        if key not in self._history:
            reader = self.reader(answer, widget)
            self._history[key] = (guarded(self.name_of(widget), lambda: reader.series(str(reader.grain)))
                                  if reader.grain else (None, None))
        return self._history[key]

    @staticmethod
    def name_of(widget: dict) -> str:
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
            got, _ = guarded(self.name_of(widget), lambda: months_with_rows(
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
        if answer and not spec_of(answer).grain:
            # Numbers with dates but no step of time are in the period too, and say how far the data goes.
            reader = self.reader(answer, widget)
            months, _ = guarded(self.name_of(widget), lambda: reader.series("month") if reader.dated else [])
            return [d for d, _ in months or []]
        if not history or spec_of(answer).grain not in ("quarter", "year"):
            return [d for d, _ in history]
        days, _ = guarded(self.name_of(widget), lambda: self.reader(answer, widget).series("day"))
        return [d for d, _ in days or history]

    @property
    def period(self) -> Window:
        """The same dates for every tile: they end where the newest of the dashboard's numbers is."""
        if self._period is None:
            self._period = self.window(self.period_id)
        return self._period

    def window(self, period_id: str) -> Window:
        return resolve(period_id, self.today, None if period_id == "all" else self.newest([(d, None) for d in self.days]),
                       self.week_starts, self.year_starts)

    def newest(self, rows: list) -> _dt.date | None:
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
        answer = self.source(widget)
        return gone(widget) if answer is None else AnswerTile(self, widget, answer).said()

    def shut(self, answer: dict) -> dict | None:
        """Who has hidden every number of ``answer``, when somebody has."""
        return guarded(str(answer.get("slug") or ""), lambda: hidden.shut(self.conn, self.project_dir, answer, self.metrics))[0]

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

    def usual_amounts(self, widget: dict, got: dict, unit: str | None) -> str | None:
        """How the look writes the amounts of the tile, where all its numbers are amounts and nobody has chosen."""
        how, kr = (self.look or {}).get("amounts"), money.symbol(self.currency)
        if not how or how == "whole" or not kr or looks.chosen({**widget, "config": {**config_of(widget), "amounts": None}}):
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
        own = config_of(widget).get("amounts")
        how = own or got.get("usual_amounts")
        if not how or how == "whole":
            return {}
        if widget.get("widget_type") == "chart":
            return {} if own else {"amounts": how}
        if widget.get("widget_type") == "table":
            units = money.units(self.source(widget) or {}, self.metrics, self.locale, self.currency)
            of_money = {got["metric"]} if own else {c for c, unit in units.items() if unit and unit == money.symbol(self.currency)}
            return looks.written(widget, columns, types, {"amounts": how}, of_money.__contains__)
        plain = {**widget, "config": {**config_of(widget), "amounts": None}}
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

        config, columns, hidden = config_of(widget), [str(c) for c in got["columns"]], got.get("masked") or {}
        divides = subtotals.dividing(columns, got["column_types"], got["rows"], hidden)
        out = {**got, **({"divides": divides} if divides else {})}
        if not config.get(subtotals.BY):
            return out
        numbers = [None if c in hidden else column_numbers(got, i, [r[i] for r in got["rows"]]) for i,
                   c in enumerate(columns)]
        how, labels = subtotals.ways(columns, numbers, totals.asked(config)), [look.given_names(config).get(c) for c in columns]
        rows, per = subtotals.put_together(columns, got["rows"], config[subtotals.BY], how, labels)
        if not per or per["by"] not in divides:
            return out
        amounts = [None if n is None or is_code(columns[i], [v for v in n if v is not None]) else n for i,
                   n in enumerate(numbers)]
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
                got = value and Range(to_day(value["from"]) if value["from"] else None,
                                      to_day(value["to"]) + _dt.timedelta(days=1) if value["to"] else None)
            else:
                got = self.bucket(column, raw, on)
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
        table = widget.get("config") if widget.get("widget_type") == "table" and config_of(widget).get("showSummary") else None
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
            if not (bucket := self.bucket(c, picked[c])):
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
            names = naming.column_names(drawn, self.locale)
            return names, ["DATE" if drawn["grain"] else "VARCHAR", *["DOUBLE"] * (len(names) - 1)], naming.named_rows(drawn, self.locale)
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
        return naming.rest_word(self.locale) if drawn and (drawn.get("rest") or any(s["rest"] for s in drawn["series"])) else None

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
                  for n, s in zip(naming.column_names(drawn, self.locale)[1:], drawn["series"])] if drawn else None
        return labels, series

    def _about(self, widget: dict, got: dict) -> dict:
        t = self.trust(widget)
        labels, series = self._named(got)
        kind, chart = self._drawn_as(widget, got)
        details, usual = self._set_by_hand(widget, got)
        answer = self.source(widget) or {}
        labels = {**{m: naming.metric_label(m, answer, self.locale) for m in [got["metric"], *metrics_of(answer)] if m}, **labels}
        return {"form": got["form"], "forms": got["forms"], "widget_type": kind, "chart_type": chart, "usual": usual and not details, "series": series, "title": got["title"], "label": labels.get(got["metric"]), "unit": got["unit"], "amounts": (got.get("look") or {}).get("amounts"),
                "rest": self._rest(got), "left": (got.get("picture") or {}).get("left") if got["form"] != "table" else None,
                "split": self._split_by(got), "top": naming.left_out(got, self.locale),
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
        ignores = json.dumps(config_of(widget).get("ignores"), sort_keys=True, default=str)
        if self.filters or self.clicks:
            ignores += relations.stamp(self.project_dir)
        if store.source_of(widget) == "sql":
            sql = f"{widget.get('sql_query') or ''}\n-- {ignores}"
            column = period_column(widget)
            sql = f"{sql}\n-- {self.currency}" if self.currency else sql
            return f"{sql}\n-- {column} in {self.period_id} on {self.today}" if column else sql
        answer = self.source(widget)
        used = {m: self.metrics[m].to_dict() for m in spec_of(answer).metrics
                if m in self.metrics}
        text = json.dumps([answer, used, ignores, widget.get("widget_type"), widget.get("chart_type"),
                           form_of(widget, timed=True), form_of(widget, timed=False),
                           config_of(widget).get("step"), order_of(widget), rows_of(widget, answer or {}), along_of(widget), rest_of(widget), self.opens_rest,
                           bool(config_of(widget).get("oneChart")), self.period_id,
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
        with past_balances.one_page():
            tiles = [t for w in store.in_reading_order(self.dashboard) if (t := self.tile(w)) is not None]
        return {"period": _plain({"id": shown.id, "kind": shown.kind, "start": shown.range.start, "end": shown.range.end,
                                  "first": first, "last": newest, "months": months, "quarters": quarters,
                                  "years": years, "book_years": [*BOOK_YEARS] * (self.year_starts != 1)}), "tiles": tiles}

    def tile(self, widget: dict) -> dict | None:
        source = store.source_of(widget)
        base = {"id": widget["id"], "source": source, "size": size_of(widget.get("position")),
                "locked": bool(config_of(widget).get("locked")),
                "height": None, "answer": widget.get("source_ref") if source == "answer" else None, "named": bool(widget.get("title")),
                "page": layout.page_of(widget, layout.pages_of(self.dashboard))}
        if widget.get("widget_type") in ("text", "image", "filter"):
            base["background"] = config_of(widget).get("bgColor") or None
        if (drawn := filter_choices.on_page(self.dashboard, widget)) is not None:
            return {**base, "form": "text", "forms": [], "title": widget.get("title") or drawn.get("label") or "", "text": "", "image": None,
                    "note": {"plain": True} if config_of(widget).get("plain") else None,
                    "filter": {**{k: drawn[k] for k in ("id", "label", "type", "column", "placeholder", "shown") if drawn.get(k)},
                               "value": None if drawn["column"] in self.unseen else self.filters.get(drawn["column"]), "unseen": drawn["column"] in self.unseen},
                    "problem": None, "timed": False, "in_period": False, "trust": None}
        if widget.get("widget_type") in ("text", "image"):
            config = config_of(widget)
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

    def choosing(self, given: dict | None) -> DashboardRun:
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
        if picture and picture.get("not_as"):
            return stored_as(picture["form"])
        return drawn_as(widget, got["form"], timed=bool(got["timed"]), drawn=picture["form"] if picture else None)

    @staticmethod
    def shown_names(got: dict) -> list:
        """The names in the picture that can have a colour of their own."""
        drawn = got.get("picture") or {}
        return [*(s["name"] for s in drawn.get("series") or []), *(row[0] for row in [*(drawn.get("rows") or []), *(got.get("bars") or [])])]

    def _set_by_hand(self, widget: dict, got: dict) -> tuple[dict, bool]:
        """``(details, usual)``: the settings the simple view's own drawing of the form does not follow, and whether
        the chart is the usual one for the form."""
        kind, chart = self._drawn_as(widget, got)
        details = look.details_of(config_of(widget), kind, got["form"], chart)
        return details, (kind, chart) == stored_as(got["picture"]["form"] if got.get("picture") and got["form"] != "table" else got["form"])

    def _made(self, widget: dict, got: dict) -> dict:
        """How the engineer view draws this widget, where that is more than the simple view's own drawing of its form.

        Then the simple view draws it with the same chart, from the same columns, by the same settings.
        """
        config = config_of(widget)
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
        out["way"] = way_of(got["form"], chart)
        if usual and not details:
            return out
        columns, types, rows = self._columns(widget, got)
        labels, series = self._named(got)
        names = {**labels, **look.given_names(details)}
        unit = {"suffix": f" {got['unit']}"} if got.get("unit") else {}
        return {**out, "made": {"widget_type": kind, "chart_type": chart, "usual": usual, "columns": columns, "column_types": types,
                                "split": self._split_by(got), "rows": rows, "labels": names, "series": series, "grain": got.get("grain"), "rest": self._rest(got),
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
        dims = spec_of(self.source(widget)).dimensions
        return str(dims[0]) if got["form"] == "bars" and dims else got.get("grain")

    def _sql_tile(self, widget: dict, base: dict) -> dict:
        """A widget made in the engineer view: shown as it is there, with its declared parameters."""
        most = SQL_TILE_ROWS if widget.get("widget_type") == "table" else WIDGET_ROW_CAP
        read, problem = guarded(self.name_of(widget), lambda: self._own_sql(widget, None, most))
        got, r = read or (None, None)
        kind = widget.get("widget_type")
        saved = config_of(widget)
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
    widget = store.answer_widget({**answer, "slug": ref_}, form or own_way(answer, run.metrics))
    return {**widget, "source": source}

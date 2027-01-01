"""An answer or a metric, read for a tile: as one person, in any range of dates, within the rules that hold for them.

A total over twelve months is the metric over those rows, never a sum of other figures.
"""

from __future__ import annotations

import datetime as _dt
import logging
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path
from typing import Any

from havn.engine import differences
from havn.engine.ai.spec import OrderTerm, QuerySpec, spec_of
from havn.engine.client_gone import gone
from havn.engine.dashboards import naming, numbered, relations, subtotals, totals
from havn.engine.dashboards.forms import cut, ends
from havn.engine.dashboards.windows import Range
from havn.engine.governed_query import GovernedQueryError
from havn.engine.masking_rewriter import MaskedColumnAccessError
from havn.engine.utils import number_in
from havn.engine.wizard.flows.question.result import summed_columns, table_payload
from havn.engine.wizard.flows.question.shared import json_value
from havn.engine.wizard.numbers import coverage, money, openings, past_balances, share_of_table, small_groups, statement
from havn.engine.wizard.numbers.periods import MONTHS_IN, add_months, aligned, stands_for
from havn.engine.wizard.plans.plan import column_labels
from havn.engine.wizard.saved import answers

logger = logging.getLogger("havn.engine.dashboards")

#: Rows of a table and bars of a bar chart on a tile, unless the question or the tile names a number. A few more, or
#: a list in an order of its own, are shown whole: :func:`.forms.ends`.
TILE_ROWS = 8


class Unreadable(Exception):
    """The number came back as something else: a mask replaced it."""


def to_day(value: Any) -> _dt.date:
    return _dt.date.fromisoformat(str(value)[:10])


def plain_number(value: Any) -> Any:
    if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float, Decimal))):
        raise Unreadable()
    return value


def number_type(values: Iterable[Any]) -> str:
    """The type of ``values``. A count is whole numbers, and an amount is not, whatever it happens to come to."""
    return "BIGINT" if all(isinstance(v, int) for v in values if v is not None) else "DOUBLE"


def guarded(name: str, read, day: _dt.date | None = None, project_dir: Path | None = None) -> tuple[Any, str | None]:
    """What ``read()`` returns, or why this tile has no numbers. The other tiles still show. With ``day`` it is as it stood then."""
    try:
        with past_balances.on(project_dir, day):
            return read(), None
    except (MaskedColumnAccessError, Unreadable):
        return None, "hidden"
    except GovernedQueryError as e:
        if gone():
            raise
        logger.info("%s does not run on a dashboard: %s", name, e)
        return None, "hidden" if e.status_code == 403 and not e.does_not_fit else "failed"
    except Exception:  # noqa: BLE001 - shown on the tile, logged for the engineer
        if gone():
            raise  # nobody waits for the rest of the tiles either
        logger.warning("%s does not run on a dashboard", name, exc_info=True)
        return None, "failed"


class Reader:
    """One answer, read as ``user`` in any range of dates."""

    def __init__(self, conn, answer: dict, metrics: dict, user: dict, filters: list | None = None,
                 locale: str = "en", cover: coverage.Coverage | None = None) -> None:
        self.conn, self.answer, self.metrics, self.user = conn, answer, metrics, user
        self.filters, self.locale = filters or [], locale
        self.spec = spec_of(answer)
        self.metric = self.spec.metric
        self.grain: str | None = self.spec.grain
        #: The day the weeks of its number begin on, 0 for Monday.
        self.week_starts: int = metrics[self.metric].week_starts if self.metric in metrics else 0
        self.units = naming.units_of(answer, metrics, locale)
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
        #: How many of the names in :meth:`.parts` that is.
        self.unshown = 0
        #: The type of every column that has been read, by its name.
        self.types: dict[str, str] = {}
        #: Which days the data behind the numbers has. Nothing is compared with a period outside them.
        self.cover = cover

    def sql(self, r: Range | None = None, **changes: Any) -> str:
        """The answer's spec with ``changes``, in the part of ``r`` its own dates allow."""
        from havn.engine.ai.spec import QuerySpec, compile_spec

        spec = QuerySpec.from_dict(self.answer.get("spec") or {})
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
        self.types.update(zip((c.lower() for c in got["columns"]), map(str, got["column_types"])))
        if sql in self._specs:
            got = small_groups.hide(self.conn, self.answer, self.metrics, self._specs[sql], got, self.locale)
            self.few = self.few or bool(got.get("few"))
            got["rows"] = numbered.from_the_first_day(got, self._specs[sql].order_by, self.week_starts)
        return got

    def total(self, r: Range | None = None, metric: str | None = None) -> Any:
        """The answer's first number, or ``metric``, with every split taken away; None when there is nothing in ``r``."""
        rows = self.rows(self.sql(r, metrics=[metric or self.metric], dimensions=[], grain=None, order_by=[]))["rows"]
        return plain_number(rows[0][-1]) if rows else None

    def series(self, grain: str, r: Range | None = None) -> list[tuple[_dt.date, Any]]:
        """The first number per ``grain``, oldest first."""
        sql = self.sql(r, metrics=[self.metric], dimensions=[], grain=grain, order_by=[OrderTerm(grain, "desc")])
        return [(to_day(row[0]), plain_number(row[-1])) for row in reversed(self.rows(sql)["rows"]) if row[0] is not None]

    @property
    def dated(self) -> bool:
        """Whether a stretch of dates can be read from an answer that names no step of time.

        Every number in it has dates, and it is added up over them. What stands at the end of a month, such as
        what customers owe, is not: it is as it stands now.
        """
        named = [self.metrics.get(str(m)) for m in self.spec.metrics]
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
        dim = self.spec.dimensions[0]
        got = self.rows(self.sql(r, metrics=[self.metric], dimensions=[dim], grain=None,
                                 order_by=self.ordering({dim, self.metric}) or [OrderTerm(self.metric)]))
        self.unshown = len(got.get("few") or [])
        return [(row[0], plain_number(row[-1])) for row in got["rows"] if row[-1] is not None]

    def table(self, r: Range | None, project_dir: Path, locale: str, step: str | None = None, rows: int | None = None, config: dict | None = None,
              summed: dict | None = None) -> dict:
        """The first rows: per period when time is the answer's only split or ``step`` says so, else added up over ``r``.
        ``summed`` is the settings of a table with a line of totals."""
        dims = list(self.spec.dimensions)
        grain = step or (None if dims else self.grain)
        named = {*dims, *self.spec.metrics, *([grain] if grain else [])}
        order = self.ordering(named) or [OrderTerm(grain or self.metric)]
        if grain and dims and order[0].field != grain:
            order = [OrderTerm(grain), *(o for o in order if o.field != grain)]
        sql = self.sql(r, grain=grain, order_by=order)
        got = self.rows(sql)
        got["masked"] = answers.masked_columns(self.conn, project_dir, sql, got["columns"], self.user, got["rows"])
        openings.asked_first(self.answer, got)
        own = "own" if order[0].field in (*dims, grain) else "desc"
        got["stops"] = statement.stops(self.answer, got, locale) if not grain else []
        payload = table_payload(got, column_labels(self.answer, locale), self.answer.get("numbered"), locale, summed_columns(self.answer, self.metrics),
                                money.columns(self.answer, self.metrics, locale, project_dir))
        adds = [i for i, c in enumerate(payload["columns"]) if c.get("adds")]
        if len(adds) > 1 and len(payload["rows"]) > 1 and not got["truncated"]:
            # One number alone has its sum in the figure above. Of all rows, also those that are not shown.
            of_all = share_of_table.shares(self.conn, self.answer, self.metrics, self.user, self._specs[sql], got)
            payload["sums"] = [json_value(sum(row[i] for row in got["rows"] if row[i] is not None)) if i in adds else json_value(of_all.get(payload["columns"][i]["name"]))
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
        if payload["dropped"] or payload.get("per") or payload.get("totals"):
            payload.pop("stops", None)
        payload.pop("dropped")
        if payload.get("stops"):
            most, rows = len(every), None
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
        columns, metrics = payload["columns"], self.spec.metrics
        numbers = [[number_in(row[names.index(c["name"].lower())]) for row in rows] if c["name"] in metrics and not c.get("hidden") else None for c in columns]
        hidden = {c["name"] for c in columns if c.get("hidden")}
        adds = [sum(v for v in n if v is not None) if n and c.get("adds") else None for c, n in zip(columns, numbers)]
        for key in [k for k in ("sums", "totals") if payload.get(k)] or [None]:
            totals_now = adds if key is None else [number_in(v) for v in payload[key]]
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
            how = (asked.get(name) or {}).get("how") or ("none" if name not in self.spec.metrics else "sum" if c.get("adds") else "again")
            known = [n for row in table["rows"] if (n := plain_number(row[i])) is not None] if how in ("sum", "avg") and whole else []
            if name not in self.spec.metrics or c.get("hidden") or how == "none":
                out.append(None)
            elif how == "again" or (how == "sum" and c.get("adds")):
                out.append(self.total(r, name))
            else:
                out.append(sum(known) / (len(known) if how == "avg" else 1) if known else None)
            by.append(how)
        return ([None] * len(out) if self.few else out), by

    def ordering(self, named: set[str]) -> list:
        """The answer's own order, as far as it is by one of ``named``."""
        return [o for o in QuerySpec.from_dict(self.answer.get("spec") or {}).order_by if o.field in named]


def day_after(day: _dt.date, grain: str) -> _dt.date:
    if grain in ("day", "week"):
        return day + _dt.timedelta(days=1 if grain == "day" else 7)
    return add_months(day, MONTHS_IN[grain])


def filled_in(points: list[tuple[_dt.date, Any]], grain: str) -> list[tuple[_dt.date, Any]]:
    """``points`` with None where the data has no row. Days are left as they are: a shop is closed on Sundays."""
    if grain == "day" or len(points) < 2:
        return points
    held, out, at = dict(points), [], points[0][0]
    while at <= points[-1][0]:
        out.append((at, held.get(at)))
        at = day_after(at, grain)
    return out


def those_inside(points: list[tuple[_dt.date, Any]], r: Range) -> list[tuple[_dt.date, Any]]:
    return [p for p in points if (r.start is None or p[0] >= r.start) and (r.end is None or p[0] < r.end)]

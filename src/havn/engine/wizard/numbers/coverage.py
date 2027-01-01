"""Which days the data behind a number covers, and the periods it covers only in part.

A model with a row per quarter holds a quarter whether the source has all of
it or its last month. The dates it is made from say which: they are found
through the column lineage of the metric's time column, and read as the
person asking. A period the data does not wholly cover is named wherever it
is shown, and nothing is compared with one.
"""

from __future__ import annotations

import datetime as _dt
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from havn.engine.ai.spec import OrderTerm
from havn.engine.client_gone import gone
from havn.engine.utils import quote_identifier
from havn.engine.wizard.numbers.compare import day_or_none
from havn.engine.wizard.numbers.periods import MONTHS_IN, add_months
from havn.engine.wizard.plans.parts import is_planned
from havn.engine.wizard.warehouse import columns_of

logger = logging.getLogger("havn.wizard")

#: Days without anything in the data that are nothing out of the ordinary: closed over a holiday, or a quiet week.
QUIET, MOST_QUIET = 3, 14
_DATED = ("DATE", "TIMESTAMP")
#: Names of a number for the year before, for when there is too little data to recognise it by.
_YEAR_BEFORE = re.compile(r"i[ _]fj[oø]r|\bfj[oø]r|_fj[oø]r|[åa]ret[ _]f[oø]r|last[ _]year|year[ _]before|(prior|previous)[ _]year", re.IGNORECASE)


def next_period(day: _dt.date, grain: str) -> _dt.date:
    from havn.engine.dashboards.reader import day_after as after

    return after(day, grain)


def _as_day(value: Any) -> _dt.date | None:
    return day_or_none(value)


@dataclass(frozen=True)
class Coverage:
    """The first and the last day there is something in, and how many days can pass from one such day to the next."""

    first: _dt.date
    last: _dt.date
    quiet: int
    #: The data has one date a month, the first: it says which month, not which day.
    monthly: bool = False

    def from_start(self, start: _dt.date) -> bool:
        """Whether the data goes back to ``start``: the day before its first one would be due before that."""
        return self.first - _dt.timedelta(days=self.quiet) < start

    def to_end(self, end: _dt.date) -> bool:
        """Whether the data reaches ``end``, the first day after a period."""
        return self.last + _dt.timedelta(days=self.quiet) >= end

    def upto(self, start: _dt.date, end: _dt.date, today: _dt.date) -> _dt.date | None:
        """The last day there is something in, of a period that is still running; None for one that is over."""
        last = min(self.last, today)
        return last if end > today and not self.monthly and start <= last else None

    def whole(self, start: _dt.date, end: _dt.date) -> bool:
        return self.from_start(start) and self.to_end(end)


def so_far(cover: Coverage | None, start: _dt.date, end: _dt.date, today: _dt.date) -> dict | None:
    """``{"day"}`` for a figure of a period that is not over: the last day it holds, None when no day is known."""
    return {"day": cover.upto(start, end, today) if cover else None} if end > today else None


# ---------------------------------------------------------------------------
# Reading it
# ---------------------------------------------------------------------------


def of(conn, metric: Any, user: dict, project_dir: Path | None) -> Coverage | None:
    """The days behind ``metric`` as ``user`` reads them; None when it has no time in it or they cannot be told."""
    if metric is None or not metric.time_dimension:
        return None
    try:
        found = [c for c in (_read(conn, *o, user) for o in dated_columns(conn, metric, user, project_dir)) if c]
    except Exception:  # noqa: BLE001 - the numbers still show; the reason is logged for the engineer
        if gone():
            raise
        logger.warning("What the data behind %s covers could not be read", metric.name, exc_info=True)
        return None
    if not found:
        return None
    return Coverage(min(c.first for c in found), max(c.last for c in found), max(c.quiet for c in found),
                    all(c.monthly for c in found))


def dated_columns(conn, metric: Any, user: dict, project_dir: Path | None) -> list[tuple[str, str]]:
    """The ``(relation, column)`` furthest back that hold the dates the metric's time column is made from."""
    from havn.engine.wizard.saved.answers import policies_for

    lineage = policies_for(conn, project_dir, user).snapshot.lineage

    def back(relation: str, column: str, seen: frozenset) -> set[tuple[str, str]]:
        schema, _, table = relation.partition(".")
        entry = ((lineage.get((schema, table)) or {}).get("columns") or {}).get(column) or {}
        below = [back(str(r).lower(), str(c).lower(), seen | {(relation, column)})
                 for r, c in entry.get("sources") or [] if (str(r).lower(), str(c).lower()) not in seen | {(relation, column)}]
        # One that cannot be followed, such as a date kept as text, leaves the column it was turned into.
        if below and all(below):
            return set().union(*below)
        dated = any(name.lower() == column and kind.upper().startswith(_DATED) for name, kind in columns_of(conn, schema, table))
        return {(relation, column)} if dated else set()

    found = back(str(metric.model).lower(), str(metric.time_dimension).lower(), frozenset())
    # A budget has rows for months that have not been.
    happened = {(r, c) for r, c in found if not is_planned(project_dir, r)}
    return sorted(happened or found)


def _read(conn, relation: str, column: str, user: dict) -> Coverage | None:
    from havn.engine.wizard.saved.answers import read_rows

    schema, _, table = relation.partition(".")
    name, source = map(quote_identifier, (column, table))
    rows = read_rows(conn, (
        f'WITH d AS (SELECT DISTINCT CAST({name} AS DATE) AS d FROM {quote_identifier(schema)}.{source} WHERE {name} IS NOT NULL), '
        "g AS (SELECT d, d - lag(d) OVER (ORDER BY d) AS gap FROM d) "
        "SELECT min(d), max(d), median(gap), max(gap), bool_and(day(d) = 1) FROM g"), user)["rows"]
    first, last = (_as_day(v) for v in rows[0][:2]) if rows else (None, None)
    if first is None or last is None:
        return None
    usual, longest = (int(float(v or 0)) for v in rows[0][2:4])
    # Rows of a month each have a month between them. In daily data a long silence is a hole, not a habit.
    quiet = min(longest, MOST_QUIET) if usual <= 7 else min(longest, usual + QUIET)
    return Coverage(first, last, max(quiet, QUIET), bool(rows[0][4]))


# ---------------------------------------------------------------------------
# A number that is the one before, set beside it
# ---------------------------------------------------------------------------


def held_back(reader, cover: Coverage | None, grain: str, names: Iterable[str]) -> dict[str, set[_dt.date]]:
    """Per metric the periods it compares with one the data does not wholly cover.

    A plan can have a number for the year before next to this year's. The
    data tells which it is: it repeats, or is worked out from, the other
    number a year or a period earlier. Its name decides only when there is
    too little data to tell.
    """
    names = [n for n in names if n in reader.metrics]
    if cover is None or grain == "day" or len(names) < 2:
        return {}
    got = reader.rows(reader.sql(metrics=names, dimensions=[], grain=grain, order_by=[OrderTerm(grain)]))
    at = {c.lower(): i for i, c in enumerate(got["columns"])}
    rows = {day: row for row in got["rows"] if (day := _as_day(row[at[grain]])) is not None}
    if not rows:
        return {}
    series = {n: {d: _plain(row[at[n.lower()]]) for d, row in rows.items()} for n in names if n.lower() in at}
    out: dict[str, set[_dt.date]] = {}
    for name, own in series.items():
        lag = _lag(own, [v for n, v in series.items() if n != name], cover, grain)
        if lag is None and _YEAR_BEFORE.search(f"{name} {reader.metrics[name].description or ''}"):
            lag = "year"
        if lag is None:
            continue
        late = {d for d in rows if (before := _before(d, grain, lag)) and not cover.from_start(before)}
        if late:
            out[name] = late
    return out


def _plain(value: Any) -> float | None:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def _before(day: _dt.date, grain: str, lag: str) -> _dt.date | None:
    if grain == "week":
        return day - _dt.timedelta(days=364 if lag == "year" else 7)
    return add_months(day, -12 if lag == "year" else -MONTHS_IN[grain])


def _lag(own: dict, others: list[dict], cover: Coverage, grain: str) -> str | None:
    """``year`` or ``step`` when ``own`` is made of another number that much earlier, else None."""
    for lag in ("year", "step"):
        for other in others:
            # A period still running can be held against as much of the one before, and proves nothing.
            pairs = [(own[d], other[d], other[b]) for d in own
                     if cover.whole(d, next_period(d, grain)) and (b := _before(d, grain, lag)) in other and cover.from_start(b)
                     and None not in (own[d], other[d], other[b]) and own[d] and other[b]]
            for made in (lambda now, then: then, lambda now, then: now - then, lambda now, then: 100 * (now / then - 1),
                         lambda now, then: now / then - 1, lambda now, then: 100 * now / then):
                if pairs and all(abs(own_ - made(now, then)) <= max(abs(own_) * 1e-3, 0.0051) for own_, now, then in pairs):
                    return lag
    return None


def blank(rows: list[list], columns: list[str], along: int, held: dict[str, set[_dt.date]]) -> set[_dt.date]:
    """Take the numbers of ``held`` out of ``rows``, whose period stands in column ``along``; returns the periods it was done for."""
    done: set[_dt.date] = set()
    at = {c.lower(): i for i, c in enumerate(columns)}
    for name, days in held.items():
        i = at.get(name.lower())
        for row in rows if i is not None else ():
            if (day := _as_day(row[along])) in days and row[i] is not None:
                row[i] = None
                done.add(day)
    return done


# ---------------------------------------------------------------------------
# Saying it
# ---------------------------------------------------------------------------


def named(day: _dt.date, grain: str, locale: str) -> str:
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.dashboards.dashboard_change import month_name

    if grain == "year":
        return str(day.year)
    if grain == "quarter":
        return t("period.quarter", locale, quarter=(day.month + 2) // 3, year=day.year)
    if grain == "month":
        return f"{month_name(day, locale)} {day.year}"
    return t("covers.week", locale, day=_date(day, locale)) if grain == "week" else _date(day, locale)


def _date(day: _dt.date, locale: str) -> str:
    from havn.engine.wizard.dashboards.dashboard_change import month_name

    return f"{day.day}{'.' if locale == 'nb' else ''} {month_name(day, locale)} {day.year}"


def _list(names: list[str], locale: str) -> str:
    from havn.engine.wizard.copy import t

    return f" {t('covers.and', locale)} ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


#: So many periods without a number are named one by one.
_NAMED_GAPS = 3


def gaps(periods: Iterable[tuple[Any, Any]], grain: str | None, locale: str) -> str | None:
    """The sentence about the months or quarters between the first and the last of ``periods`` that have no number."""
    from havn.engine.wizard.copy import t

    if grain not in ("month", "quarter"):
        return None
    have = {d for p, value in periods if value is not None and (d := _as_day(p))}
    if len(have) < 2:
        return None
    day, empty = min(have), []
    while day < max(have):
        if day not in have:
            empty.append(day)
        day = next_period(day, grain)
    if not empty:
        return None
    if len(empty) > _NAMED_GAPS:
        return t(f"covers.gaps_{grain}", locale, count=len(empty))
    return t("covers.gap", locale, periods=_list([named(d, grain, locale) for d in empty], locale))


def note(cover: Coverage | None, shown: Iterable[_dt.date], grain: str | None, locale: str, held: Iterable[_dt.date] = (),
         today: _dt.date | None = None) -> str | None:
    """What to say next to the periods ``shown`` (their first days, a period of ``grain`` each) that are not whole.

    ``held`` are those whose number for an earlier period was left out. The period that is still running on
    ``today`` is not mentioned: how far it has come stands beside its figure.
    """
    from havn.engine.wizard.copy import t

    if cover is None or grain in (None, "day"):
        return None
    days = sorted(set(shown))
    early = [d for d in days if not cover.from_start(d)]
    late = [d for d in days if not cover.to_end(next_period(d, str(grain))) and d <= cover.last
            and (today is None or next_period(d, str(grain)) <= today)]
    out = []
    if early or late:
        def when(day: _dt.date) -> str:
            return named(day, "month", locale) if cover.monthly else _date(day, locale)

        parts = [named(d, str(grain), locale) for d in dict.fromkeys([*early[-1:], *late[:1]])]
        key = "both" if early and late else "from" if early else "to"
        out.append(t(f"covers.{key}", locale, first=when(cover.first), last=when(cover.last))
                   + " " + t("covers.part", locale, periods=_list(parts, locale)))
    if held := sorted(held):
        out.append(t("covers.held", locale, last=named(held[-1], str(grain), locale)))
    return " ".join(out) or None

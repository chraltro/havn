"""The stretches of time a dashboard can be seen in, and what each is held against.

``last12``, ``last12_now``, a stretch that follows the calendar (:data:`ROLLING`), ``this_year``, ``last_year``, ``all``, a year (``2024``), a quarter
(``2026-Q3``), a month (``2026-11``) or two dates (``2026-01-15_2026-03-31``,
both included). Month arithmetic is :mod:`havn.engine.wizard.numbers.periods`'.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass
from typing import Any

from havn.engine.schedule_time import ScheduleTimezoneError, load_zone
from havn.engine.wizard.numbers.periods import MONTHS_IN, add_months, aligned

PERIODS = ("last12", "this_year", "last_year", "all")
DEFAULT_PERIOD = "last12"
#: The last twelve months and the one that is running, which :data:`DEFAULT_PERIOD` leaves out.
WITH_THIS_MONTH = "last12_now"

#: Named by where today is, so that a page set to one of them shows another day tomorrow.
DAYS = ("today", "yesterday", "this_week", "last_week", "last7")
ROLLING = (*DAYS, "this_month", "last_month")
#: The company's financial year, which begins in the month it says (:mod:`havn.engine.wizard.house`).
BOOK_YEARS = ("book_year", "last_book_year")

_YEAR_RE = re.compile(r"^(\d{4})$")
_QUARTER_RE = re.compile(r"^(\d{4})-Q([1-4])$")
_MONTH_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
_DATES_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})$")


def workspace_today(config) -> _dt.date:
    """Today in the zone the workspace's schedules follow."""
    from havn.engine.wizard.flows.question.schedule import DEFAULT_TIMEZONE, workspace_timezone

    try:
        zone = load_zone(workspace_timezone(config) or DEFAULT_TIMEZONE)
    except ScheduleTimezoneError:
        zone = None
    return _dt.datetime.now(_dt.timezone.utc).astimezone(zone).date()


@dataclass(frozen=True)
class Range:
    """From ``start`` up to, not including, ``end``. None is open."""

    start: _dt.date | None = None
    end: _dt.date | None = None


def named_dates(text: Any) -> tuple[str, Range] | None:
    """``(kind, dates)`` of a year, quarter, month or pair of dates; None when ``text`` is none of them."""
    text = str(text or "")
    try:
        if m := _YEAR_RE.match(text):
            kind, start = "year", _dt.date(int(m[1]), 1, 1)
        elif m := _QUARTER_RE.match(text):
            kind, start = "quarter", _dt.date(int(m[1]), 3 * int(m[2]) - 2, 1)
        elif m := _MONTH_RE.match(text):
            kind, start = "month", _dt.date(int(m[1]), int(m[2]), 1)
        elif m := _DATES_RE.match(text):
            r = Range(_dt.date.fromisoformat(m[1]), _dt.date.fromisoformat(m[2]) + _dt.timedelta(days=1))
            return ("custom", r) if r.start.year >= 1900 and r.start < r.end and r.end.year <= 2200 else None
        else:
            return None
    except (ValueError, OverflowError):
        return None
    return (kind, Range(start, add_months(start, MONTHS_IN[kind]))) if 1900 <= start.year <= 2200 else None


def valid_period(text: Any) -> bool:
    return text in (*PERIODS, *ROLLING, *BOOK_YEARS, WITH_THIS_MONTH) or named_dates(text) is not None


@dataclass(frozen=True)
class Window:
    id: str
    range: Range
    #: ``then`` is what ``now`` is held against. ``now`` is shorter than ``range``
    #: while the newest month is still running, so that both hold whole months.
    now: Range | None = None
    then: Range | None = None

    @property
    def kind(self) -> str:
        if self.id == WITH_THIS_MONTH:
            return "last12"
        if self.id in BOOK_YEARS:
            return "custom"
        if self.id in ROLLING:
            return "custom" if self.id in DAYS else "month"
        if self.id in PERIODS or self.id == "custom":
            return self.id
        named = named_dates(self.id)
        return named[0] if named else "month"


def _days(period_id: str, today: _dt.date, week_starts: int) -> Window:
    """Days and weeks, held against the same weekdays a week before: a shop's Monday is no Saturday.

    A week that is not over goes to today, and is held against as many whole days as it has.
    """
    day, week = _dt.timedelta(days=1), _dt.timedelta(days=7)
    monday = today - day * ((today.weekday() - week_starts) % 7)
    r = {"today": Range(today, today + day), "yesterday": Range(today - day, today), "this_week": Range(monday, today + day),
         "last_week": Range(monday - week, monday), "last7": Range(today - week, today)}[period_id]
    now = Range(r.start, min(r.end, today))
    if now.end <= now.start:
        return Window(period_id, r)
    return Window(period_id, r, now, Range(now.start - week, now.end - week))


def book_year(day: _dt.date, year_starts: int) -> int:
    """The year the financial year ``day`` is in began."""
    return day.year - (day.month < year_starts)


def book_year_name(year: int, year_starts: int) -> str:
    """"2026/27", or "2026" where it is the calendar year."""
    return str(year) if year_starts == 1 else f"{year}/{(year + 1) % 100:02d}"


def resolve(period_id: str, today: _dt.date, last: _dt.date | None, week_starts: int = 0,
            year_starts: int = 1) -> Window:
    """The dates of ``period_id``. ``last`` is the newest day with data on the dashboard.

    The last twelve months are whole ones, and end where the data ends: a load
    that is a month behind still shows twelve.
    """
    if period_id in DAYS:
        return _days(period_id, today, week_starts)
    running = today.replace(day=1)
    last = (last or add_months(running, -1)).replace(day=1)
    whole_to = min(add_months(last, 1), running)
    if period_id == "all":
        return Window("all", Range())
    if period_id == "last12":
        now = Range(add_months(whole_to, -12), whole_to)
        return Window("last12", now, now, Range(add_months(whole_to, -24), now.start))
    if period_id == WITH_THIS_MONTH:
        whole = resolve(DEFAULT_PERIOD, today, last)
        return Window(period_id, Range(whole.range.start, add_months(running, 1)), whole.now, whole.then)
    if period_id in ("this_year", "last_year"):
        return year_window(running.year - (period_id == "last_year"), today, last)
    if period_id in BOOK_YEARS:
        start = _dt.date(book_year(today, year_starts) - (period_id == "last_book_year"), year_starts, 1)
        return _so_far(period_id, Range(start, add_months(start, 12)), 12, whole_to)
    if period_id in ROLLING:
        month = add_months(running, -(period_id == "last_month"))
        return _so_far(period_id, Range(month, add_months(month, 1)), 1, whole_to)
    named = named_dates(period_id)
    if named is None:
        raise ValueError(f"not a period: {period_id!r}")
    kind, r = named
    if kind == "custom":
        # Dates that are not over yet, or that the data does not reach, have nothing whole to be held against.
        if r.end > whole_to:
            return Window(period_id, r)
        return Window(period_id, r, r, Range(_year_before(r.start), _year_before(r.end)))
    return _so_far(period_id, r, MONTHS_IN[kind], whole_to)


def _year_before(day: _dt.date) -> _dt.date:
    if (day.month, day.day) == (2, 29):
        return _dt.date(day.year - 1, 3, 1)
    return day.replace(year=day.year - 1)


def _so_far(period_id: str, whole: Range, months: int, whole_to: _dt.date) -> Window:
    """``whole``, and its whole months so far against the same months of the one ``months`` earlier."""
    end = min(whole.end, whole_to)
    if end <= whole.start:
        return Window(period_id, whole)
    return Window(period_id, whole, Range(whole.start, end),
                  Range(add_months(whole.start, -months), add_months(end, -months)))


def year_window(year: int, today: _dt.date, last: _dt.date) -> Window:
    """``year``, and its whole months so far against the same months of the year before."""
    running = today.replace(day=1)
    period_id = {running.year: "this_year", running.year - 1: "last_year"}.get(year, f"{year:04d}")
    return _so_far(period_id, Range(_dt.date(year, 1, 1), _dt.date(year + 1, 1, 1)), 12,
                   min(add_months(last.replace(day=1), 1), running))


def applies(kind: str, grain: str) -> bool:
    """Whether a period of ``kind`` can be read from numbers per ``grain``. Two dates are read on their own."""
    return not (grain == "year" and kind in ("last12", "quarter", "month") or grain == "quarter" and kind == "month")


def _to_bucket(day: _dt.date | None, grain: str, week_starts: int) -> _dt.date | None:
    """``day`` moved to where a week or quarter starts, so that no bucket is cut in two."""
    if day is None:
        return None
    if grain == "week":
        return day + _dt.timedelta(days=(week_starts - day.weekday()) % 7)
    if grain == "quarter":
        return add_months(day, -((day.month - 1) % 3))
    return day


def on_buckets(r: Range, grain: str, week_starts: int = 0) -> Range:
    return Range(_to_bucket(r.start, grain, week_starts), _to_bucket(r.end, grain, week_starts))


def shown_in(r: Range, grain: str, week_starts: int = 0) -> Range:
    """``r`` as a chart per ``grain`` shows it.

    The last twelve months end in the middle of a quarter two times out of three. The quarter that is running is then
    the last of the four: without it the newest months would be missing from a page that says it shows them.
    """
    if grain != "quarter" or r.end is None or aligned(r.end, grain):
        return on_buckets(r, grain, week_starts)
    whole = widened(r, grain)
    return Range(whole.start and (whole.start if aligned(r.start, grain) else add_months(whole.start, 3)), whole.end)


def widened(r: Range, grain: str) -> Range:
    """``r`` made longer until it holds whole months, quarters or years."""
    if grain in ("day", "week"):
        return on_buckets(r, grain)
    step = MONTHS_IN[grain]

    def down(day: _dt.date) -> _dt.date:
        return add_months(day, -((day.month - 1) % step))

    start = r.start and down(r.start)
    end = r.end and (r.end if aligned(r.end, grain) else add_months(down(r.end), step))
    return Range(start, end)

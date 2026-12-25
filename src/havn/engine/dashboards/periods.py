"""Periods a dashboard can be seen in, as dates.

``last12``, ``this_year``, ``last_year``, ``all`` or a month (``2026-11``).
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass
from typing import Any

PERIODS = ("last12", "this_year", "last_year", "all")
DEFAULT_PERIOD = "last12"

_MONTH_RE = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def workspace_today(config) -> _dt.date:
    """Today in the zone the workspace's schedules follow."""
    from havn.engine.schedule_time import ScheduleTimezoneError, load_zone
    from havn.engine.wizard.flows.new_question import (
        DEFAULT_TIMEZONE,
        workspace_timezone,
    )

    try:
        zone = load_zone(workspace_timezone(config) or DEFAULT_TIMEZONE)
    except ScheduleTimezoneError:
        zone = None
    return _dt.datetime.now(_dt.timezone.utc).astimezone(zone).date()


def add_months(day: _dt.date, months: int) -> _dt.date:
    """The first of the month ``months`` away from ``day``'s."""
    at = day.year * 12 + day.month - 1 + months
    return _dt.date(at // 12, at % 12 + 1, 1)


def valid_period(text: Any) -> bool:
    if text in PERIODS:
        return True
    m = _MONTH_RE.match(str(text or ""))
    return bool(m) and 1900 <= int(m[1]) <= 2200


@dataclass(frozen=True)
class Range:
    """From ``start`` up to, not including, ``end``. None is open."""

    start: _dt.date | None = None
    end: _dt.date | None = None


@dataclass(frozen=True)
class Period:
    id: str
    range: Range
    #: ``then`` is what ``now`` is held against. ``now`` is shorter than ``range``
    #: while the newest month is still running, so that both hold whole months.
    now: Range | None = None
    then: Range | None = None

    @property
    def kind(self) -> str:
        return self.id if self.id in PERIODS or self.id == "custom" else "month"


def resolve(period_id: str, today: _dt.date, last: _dt.date | None) -> Period:
    """The dates of ``period_id``. ``last`` is the newest month with data on the dashboard.

    The last twelve months are whole ones, and end where the data ends: a load
    that is a month behind still shows twelve.
    """
    running = today.replace(day=1)
    last = (last or add_months(running, -1)).replace(day=1)
    whole_to = min(add_months(last, 1), running)
    if period_id == "all":
        return Period("all", Range())
    if period_id == "last12":
        now = Range(add_months(whole_to, -12), whole_to)
        return Period("last12", now, now, Range(add_months(whole_to, -24), now.start))
    if period_id in ("this_year", "last_year"):
        year = running.year - (period_id == "last_year")
        whole = Range(_dt.date(year, 1, 1), _dt.date(year + 1, 1, 1))
        end = min(whole.end, whole_to)
        if end <= whole.start:
            return Period(period_id, whole)
        return Period(period_id, whole, Range(whole.start, end),
                      Range(_dt.date(year - 1, 1, 1), add_months(end, -12)))
    m = _MONTH_RE.match(period_id)
    if not m:
        raise ValueError(f"not a period: {period_id!r}")
    now = Range(_dt.date(int(m[1]), int(m[2]), 1), add_months(_dt.date(int(m[1]), int(m[2]), 1), 1))
    if now.start >= running:
        return Period(period_id, now)
    return Period(period_id, now, now, Range(add_months(now.start, -1), now.start))


def applies(kind: str, grain: str) -> bool:
    """Whether a period of ``kind`` can be read from numbers per ``grain``."""
    return kind == "all" or not (grain == "year" and kind in ("last12", "month") or grain == "quarter" and kind == "month")


def _to_bucket(day: _dt.date | None, grain: str) -> _dt.date | None:
    """``day`` moved to where a week or quarter starts, so that no bucket is cut in two."""
    if day is None:
        return None
    if grain == "week":
        return day + _dt.timedelta(days=-day.weekday() % 7)
    if grain == "quarter":
        return add_months(day, -((day.month - 1) % 3))
    return day


def on_buckets(r: Range, grain: str) -> Range:
    return Range(_to_bucket(r.start, grain), _to_bucket(r.end, grain))

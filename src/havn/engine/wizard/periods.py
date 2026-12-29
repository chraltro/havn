"""Closed months, quarters and years so far, as plain dates.

A period is written ``month:2026-11``, ``quarter:2026-10`` or ``ytd:2026-11``
(January up to and including that month), and its ``end`` is the first day
after it. Nothing here reads a clock, a time zone or a warehouse: ``today`` is
always given.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass

#: How many months one step of a grain covers; a week is counted within its month.
MONTHS_IN = {"month": 1, "week": 1, "quarter": 3, "year": 12}
MONTHS_OFFERED, QUARTERS_OFFERED = 15, 6

_PERIOD_RE = re.compile(r"^(month|quarter|ytd):(\d{4})-(\d{2})$")


def add_months(day: _dt.date, months: int) -> _dt.date:
    """The first of the month ``months`` away from ``day``'s."""
    at = day.year * 12 + day.month - 1 + months
    return _dt.date(at // 12, at % 12 + 1, 1)


@dataclass(frozen=True)
class Period:
    kind: str
    start: _dt.date
    end: _dt.date

    @property
    def id(self) -> str:
        named = add_months(self.end, -1) if self.kind == "ytd" else self.start
        return f"{self.kind}:{named:%Y-%m}"

    def shifted(self, months: int) -> "Period":
        return Period(self.kind, add_months(self.start, months), add_months(self.end, months))

    def to_dict(self) -> dict:
        return {"id": self.id, "kind": self.kind, "start": self.start.isoformat(), "end": self.end.isoformat()}


def parse_period(text: str) -> Period:
    """Raises ValueError for anything that is not a whole month, quarter or run of months from January."""
    m = _PERIOD_RE.match(str(text))
    if not m or not 1 <= int(m[3]) <= 12 or not 1900 <= int(m[2]) <= 2200:
        raise ValueError(f"not a period: {text!r}")
    kind, first = m[1], _dt.date(int(m[2]), int(m[3]), 1)
    if kind == "month":
        return Period(kind, first, add_months(first, 1))
    if kind == "quarter":
        if first.month % 3 != 1:
            raise ValueError(f"a quarter starts in January, April, July or October: {text!r}")
        return Period(kind, first, add_months(first, 3))
    return Period(kind, _dt.date(first.year, 1, 1), add_months(first, 1))


def last_closed(kind: str, today: _dt.date) -> Period:
    """The newest period of ``kind`` that had ended when ``today`` began."""
    this_month = today.replace(day=1)
    if kind == "quarter":
        quarter = add_months(this_month, -((this_month.month - 1) % 3))
        return Period(kind, add_months(quarter, -3), quarter)
    last = add_months(this_month, -1)
    return Period(kind, last if kind == "month" else last.replace(month=1), this_month)


def period_choices(today: _dt.date) -> list[Period]:
    """What a new report can be about, newest first within each kind."""
    month, quarter, ytd = (last_closed(k, today) for k in ("month", "quarter", "ytd"))
    year_before = Period("ytd", add_months(ytd.start, -12), ytd.start)
    return ([month.shifted(-n) for n in range(MONTHS_OFFERED)]
            + [quarter.shifted(-3 * n) for n in range(QUARTERS_OFFERED)] + [ytd, year_before])


def compared_with(p: Period) -> dict[str, Period]:
    """The period before and the same one a year earlier. For a year so far they are the same."""
    before = {"month": -1, "quarter": -3}.get(p.kind)
    return {**({"previous": p.shifted(before)} if before else {}), "year_ago": p.shifted(-12)}


def aligned(day: _dt.date, unit: str) -> bool:
    """Whether a week, month, quarter or year starts on ``day``."""
    if unit == "week":
        return day.weekday() == 0
    return day.day == 1 and (day.month - 1) % MONTHS_IN[unit] == 0


#: What a column of dates says it holds, for the one date that could be the first day of a month, a quarter and a year.
_NAMED = (("year", re.compile(r"(^|_)(year|aar|[åa]r)(_|$)", re.IGNORECASE)), ("quarter", re.compile(r"(^|_)(quarter|kvartal)(_|$)", re.IGNORECASE)))


def stands_for(days: list[_dt.date], column: str | None = None) -> str:
    """The longest stretch each of ``days`` can be the first day of, or ``day`` when they are dates of every kind.

    1 October alone is the first day of a quarter too. It is taken for a month then, unless ``column`` is named after
    something longer.
    """
    longest = next((u for u in ("year", "quarter", "month") if days and all(aligned(d, u) for d in days)), "day")
    if longest in ("year", "quarter") and len(set(days)) == 1:
        named = next((u for u, name in _NAMED if name.search(str(column or ""))), "month")
        return named if aligned(days[0], named) else "month"
    return longest

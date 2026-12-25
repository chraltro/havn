"""Schedules of a job: cron expressions and the "every N minutes" form."""

from __future__ import annotations

import datetime
import re


# ---------------------------------------------------------------------------
# Interval schedules (alongside standard cron)
# ---------------------------------------------------------------------------
#
# 5-field cron cannot express "every 2 weeks" or "every 3 days from now" —
# these require state (when was the last run). We accept a second schedule
# format: human strings like ``every 2 weeks`` or ``every 3 days`` that the
# scheduler evaluates as "elapsed since last fire >= interval". The two
# formats coexist in the same ``schedules`` list.
#
# Supported units: minute(s), hour(s), day(s), week(s), month(s), year(s).
# Month = 30 days, year = 365 days (approximations; exact calendar
# arithmetic isn't needed for scheduling pipelines).

_INTERVAL_RE = re.compile(
    r"^\s*every\s+(\d+)\s+(minute|hour|day|week|month|year)s?\s*$",
    re.IGNORECASE,
)

_UNIT_SECONDS = {
    "minute": 60,
    "hour": 3600,
    "day": 86400,
    "week": 86400 * 7,
    "month": 86400 * 30,
    "year": 86400 * 365,
}


def is_interval_schedule(expr: str) -> bool:
    return bool(_INTERVAL_RE.match(expr or ""))


def parse_interval(expr: str) -> datetime.timedelta | None:
    """Parse an ``every N unit`` interval string into a ``timedelta``."""
    m = _INTERVAL_RE.match(expr or "")
    if not m:
        return None
    n = int(m.group(1))
    if n <= 0:
        return None
    unit = m.group(2).lower()
    return datetime.timedelta(seconds=n * _UNIT_SECONDS[unit])


def is_valid_schedule(expr: str) -> bool:
    """Accepts either 5-field cron or an ``every N unit`` interval string."""
    if not expr or not expr.strip():
        return False
    if is_interval_schedule(expr):
        return parse_interval(expr) is not None
    from havn.engine.cron import is_valid_cron

    # Parse every field: "99 * * * *" or "a b c d e" used to pass because
    # only the token count was checked, then never fired.
    return is_valid_cron(expr)


def get_next_run(cron_expr: str, last_fire_iso: str | None = None) -> str | None:
    """Calculate the next run time for a cron or interval expression.

    For cron: the next matching minute, searched up to five years ahead.
    For interval: returns ``last_fire + interval``, or ``now`` if there is
    no prior fire.

    Returns an ISO 8601 string or ``None`` for invalid expressions.
    """
    if not cron_expr or not cron_expr.strip():
        return None
    # Interval path
    if is_interval_schedule(cron_expr):
        delta = parse_interval(cron_expr)
        if delta is None:
            return None
        if last_fire_iso:
            try:
                base = datetime.datetime.fromisoformat(last_fire_iso.replace("Z", "+00:00"))
                if base.tzinfo is not None:
                    base = base.replace(tzinfo=None)
            except Exception:
                base = datetime.datetime.now()
        else:
            base = datetime.datetime.now()
        return (base + delta).isoformat()
    # Cron path: the shared parser walks days, so a weekly or monthly
    # schedule gets its next run (a 48-hour minute scan returned None).
    from havn.engine.cron import next_cron_fire

    nxt = next_cron_fire(cron_expr)
    return nxt.isoformat() if nxt is not None else None


def get_earliest_next_run(
    schedules: list[str],
    last_fire_iso: str | None = None,
) -> str | None:
    """Return the earliest upcoming run across a list of schedules.

    For interval schedules, ``last_fire_iso`` is used as the base timestamp
    (the last successful fire of the job). If omitted, intervals are
    computed from "now" (i.e. the job would fire one interval from now).
    """
    if not schedules:
        return None
    candidates: list[str] = []
    for sched in schedules:
        result = get_next_run(sched, last_fire_iso=last_fire_iso)
        if result:
            candidates.append(result)
    if not candidates:
        return None
    return min(candidates)

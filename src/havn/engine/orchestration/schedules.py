"""Schedules of a job: cron expressions, "every N minutes" and "after <job>"."""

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


_AFTER_RE = re.compile(r"^\s*after\s+(?:job\s+)?(\S.*?)\s*$", re.IGNORECASE)


def after_which(expr: str) -> str | None:
    """The job an ``after <job>`` schedule waits for, or None for a schedule by the clock."""
    m = _AFTER_RE.match(expr or "")
    return m.group(1) if m else None


def after_problem(name: str, schedules: list[str], jobs: list) -> str | None:
    """Why job ``name`` cannot start after the ones its ``schedules`` name, or None.

    ``jobs`` are the project's jobs. A job that is gone is never waited for,
    and jobs that start each other would never stop.
    """
    from .jobs import match_job

    waits: dict[str, list[str]] = {}
    for job in jobs:
        named = [w for w in map(after_which, job.schedules or [job.cron]) if w]
        waits[job.name] = [found.name for w in named if (found := match_job(jobs, w))]
    own = [w for w in map(after_which, schedules) if w]
    for w in own:
        if match_job(jobs, w) is None and w != name:
            return f"there is no job {w!r} to start after"
    waits[name] = [(match_job(jobs, w).name if match_job(jobs, w) else w) for w in own]
    seen: set[str] = set()
    ahead = list(waits[name])
    while ahead:
        at = ahead.pop()
        if at == name:
            return "it would start itself" if name in waits[name] else f"it and {waits[name][0]!r} would start each other"
        if at not in seen:
            seen.add(at)
            ahead += waits.get(at, [])
    return None


def is_valid_schedule(expr: str) -> bool:
    """Accepts 5-field cron, an ``every N unit`` interval or ``after <job>``."""
    if not expr or not expr.strip():
        return False
    if after_which(expr):
        return True
    if is_interval_schedule(expr):
        return parse_interval(expr) is not None
    from havn.engine.cron import is_valid_cron

    # Parse every field: "99 * * * *" or "a b c d e" used to pass because
    # only the token count was checked, then never fired.
    return is_valid_cron(expr)


def schedule_problem(expr: str) -> str | None:
    """What is wrong with ``expr``, naming the field, or None when it is a schedule."""
    from havn.engine.cron import CronError, parse_cron

    if is_valid_schedule(expr):
        return None
    if re.match(r"\s*every\b", expr or "", re.IGNORECASE):
        return "write it as 'every 30 minutes', with a whole number and minutes, hours, days, weeks, months or years"
    try:
        parse_cron(expr or "")
    except CronError as e:
        return str(e)
    return "not a schedule"


def get_next_run(cron_expr: str, last_fire_iso: str | None = None) -> str | None:
    """Calculate the next run time for a cron or interval expression.

    For cron: the next matching minute, searched up to five years ahead.
    For interval: returns ``last_fire + interval``, or ``now`` if there is
    no prior fire. One that starts after another job has no time.

    Returns an ISO 8601 string or ``None`` for invalid expressions.
    """
    if not cron_expr or not cron_expr.strip() or after_which(cron_expr):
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
                    base = base.astimezone().replace(tzinfo=None)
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

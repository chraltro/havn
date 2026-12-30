"""Times as they leave the server.

The warehouse keeps the time of a run, a build or a login in the server's
local time, and without saying so. A browser in another time zone read that
as its own, and a build of two seconds ago was "1h ago".
"""

from __future__ import annotations

import datetime as _dt
from typing import Any


def now_utc(timespec: str = "seconds") -> str:
    """This moment as text, for a file that keeps when something happened."""
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec=timespec)


def took(ms: float | None) -> str:
    """How long something took, as everywhere in havn: ``850ms``, ``12.4s``, ``3m 20s``, ``1h 5m``."""
    if ms is None:
        return "-"
    if ms < 1000:
        return f"{round(ms)}ms"
    if ms < 59_950:
        return f"{ms / 1000:.1f}s"
    seconds = round(ms / 1000)
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60}s"
    return f"{seconds // 3600}h {seconds % 3600 // 60}m"


def stamp(value: Any) -> str | None:
    """``value`` as text with its offset from UTC. A time without one is in the server's local time."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            value = _dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return value
    if isinstance(value, _dt.datetime):
        return (value.astimezone() if value.tzinfo is None else value).isoformat(timespec="milliseconds")
    return str(value)


def as_date(value: Any) -> _dt.date | None:
    """The day of a date, a time or a text that starts with one."""
    if isinstance(value, _dt.datetime):
        return value.date()
    return value if isinstance(value, _dt.date) else _dt.date.fromisoformat(str(value)[:10]) if value else None


def to_store(value: Any) -> _dt.datetime | None:
    """``value`` as a TIMESTAMP column keeps it: local time, without an offset.

    DuckDB turns a text with an offset into UTC and drops the offset, so the
    same column would hold two clocks.
    """
    if not value:
        return None
    if isinstance(value, str):
        value = _dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return value.astimezone().replace(tzinfo=None) if value.tzinfo else value


def said(value: Any, *, seconds: bool = True) -> str:
    """The same time to read in a terminal or a log: ``2026-12-28 16:12:42``, on this machine's clock."""
    if not isinstance(value, _dt.datetime):
        try:
            value = _dt.datetime.fromisoformat(str(value or "").strip().replace("Z", "+00:00"))
        except ValueError:
            return str(value or "")
    if value.tzinfo is not None:
        value = value.astimezone().replace(tzinfo=None)
    return value.isoformat(sep=" ", timespec="seconds" if seconds else "minutes")

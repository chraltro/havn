"""``{{period}}`` in hand-written SQL: the place where the dashboard's period goes.

``WHERE {{period}}`` reads the dates of the column the widget follows the period by, and ``{{period order_date}}`` names
the column itself, so that a query with several steps can have one in each. In all of time it is ``TRUE``.
"""

from __future__ import annotations

import datetime as _dt
import re

_COLUMN = r"[^\W\d]\w*(?:\.[^\W\d]\w*)*"
_MARK = re.compile(rf"\{{\{{\s*period(?:\s+({_COLUMN}))?\s*\}}\}}", re.IGNORECASE)
#: The same mark as SQL a parser reads. What rewrites a query keeps it.
_CALL = re.compile(r'\bHAVN_PERIOD\(\s*((?:[\w.]|"[^"]*")*)\s*\)', re.IGNORECASE)


class NoColumn(ValueError):
    """``{{period}}`` with nothing to say which date it is about."""

    def __init__(self) -> None:
        super().__init__("{{period}} has to know which date it is about. Name it, such as {{period order_date}}, "
                         "or choose the column under Dashboard period.")


def columns_in(sql: str | None, own: str | None = None) -> list[str] | None:
    """The date columns ``sql`` places the period on, with ``own`` where none is named; None where it places none."""
    named = [m.group(1) or "" for pattern in (_MARK, _CALL) for m in pattern.finditer(sql or "")]
    return list(dict.fromkeys(c for n in named if (c := n.replace('"', "") or own))) if named else None


def marked(sql: str | None) -> str:
    """``sql`` with its marks as a function, for a parser."""
    return _MARK.sub(lambda m: f"HAVN_PERIOD({m.group(1) or ''})", sql or "")


def filled(sql: str, column: str | None = None, start: _dt.date | None = None, end: _dt.date | None = None) -> str:
    """``sql`` with the days from ``start`` up to ``end`` where its marks are."""

    def put(m: re.Match) -> str:
        if start is None and end is None:
            # As wide as the mark, so that an error points at the same place in both.
            return "TRUE".ljust(len(m.group()))
        at = m.group(1) or column
        if not at:
            raise NoColumn
        return "(" + " AND ".join([*([f"{at} >= '{start.isoformat()}'"] if start else []), *([f"{at} < '{end.isoformat()}'"] if end else [])]) + ")"

    return _CALL.sub(put, _MARK.sub(put, sql))

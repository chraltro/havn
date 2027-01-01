"""What somebody has added to the cash flow that the books do not know of: a van to be bought, a promised grant."""

from __future__ import annotations

import datetime as _dt
from typing import Any

from havn.engine.meeting_store import insert, new_id, now, select, write

_LINE = ("id", "day", "amount", "text", "created_by")


def added(conn: Any, after: _dt.date) -> list[dict]:
    """The lines after a day. What is before it has happened, or not, and the books say so. ``amount`` is in øre."""
    return select(conn, "cash_lines", _LINE, "WHERE day > ? ORDER BY day, created_at, id", [after])


def add(conn: Any, day: _dt.date, amount: int, text: str, who: str) -> None:
    from havn.engine.database import ensure_meta_table

    ensure_meta_table(conn)
    insert(conn, "cash_lines", {"id": new_id("c"), "day": day, "amount": amount, "text": text, "created_by": who,
                                "created_at": now()})


def remove(conn: Any, line: str) -> bool:
    return bool(write(conn, "DELETE FROM _havn.cash_lines WHERE id = ? RETURNING id", [line]))

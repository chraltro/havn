"""Which numbers of an answer have moved since somebody last looked at it, and by how much.

After an update, at night or by hand, and after an answer has been corrected,
"the numbers are updated" does not say whether one of them moved. So the
numbers are kept as each person saw them, read with that person's own rights,
and compared the next time. What moved is told for a day.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import duckdb

from havn.engine.wizard import warehouse

#: Rows of an answer that are kept. In a longer one the total is compared and not each row.
MOST_ROWS = 1000
#: The measure of an answer that opens with names.
OPENING = "opening"
#: Lines that are told.
MOST_TOLD = 50
TOLD_FOR = timedelta(hours=24)
#: Less than this is rounding, and less than a whole one of the currency is nothing to tell.
LEAST, LEAST_MONEY = 0.005, 1.0


def numbers(answer: dict, table: dict, head: dict | None) -> dict | None:
    """What is kept of an answer: its first measure, by what it is split on, and its headline figure.

    Of an answer that opens with names it is those names and their numbers, which are the ones the reader has seen.
    """
    if opening := (head or {}).get("opening"):
        dims = (answer.get("spec") or {}).get("dimensions") or []
        return {"measure": OPENING, "split": dims[:1], "rows": [[r["label"], _number(r["value"])] for r in opening["rows"]],
                "total": None, "period": (head or {}).get("period")}
    names = [str(c["name"]) for c in table["columns"]]
    measures = [str(m) for m in (answer.get("spec") or {}).get("metrics") or [] if str(m) in names]
    if not measures or any(c.get("hidden") for c in table["columns"] if c["name"] == measures[0]):
        return None
    at = names.index(measures[0])
    split = [i for i, name in enumerate(names) if name not in measures]
    rows = [[*(row[i] for i in split), _number(row[at])] for row in table["rows"]]
    # Rows that cannot be told apart, because their name is hidden for this reader, cannot be compared one by one.
    whole = (len(rows) <= MOST_ROWS and table.get("row_count", len(rows)) <= len(rows)
             and len({tuple(map(str, r[:-1])) for r in rows}) == len(rows))
    return {
        "measure": measures[0], "split": [names[i] for i in split], "rows": rows if whole else None,
        "total": _number((head or {}).get("value")), "period": (head or {}).get("period"),
    }


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(value if isinstance(value, (int, float, Decimal)) else Decimal(str(value)))
    except ArithmeticError:
        return None


def _differs(before: float | None, after: float | None, least: float = LEAST) -> bool:
    if before is None or after is None:
        return before is not after
    return abs(after - before) >= least


def compared(before: dict, after: dict, least: float = LEAST) -> dict | None:
    """``{"total": [before, after] or None, "rows": [[name, ..., before, after], ...], "more": n}``, or None when nothing moved."""
    same_figure = before.get("measure") == after["measure"] and before.get("period") == after["period"]
    total = [before["total"], after["total"]] if same_figure and _differs(before["total"], after["total"], least) else None
    rows: list[list] = []
    if before.get("measure") == after["measure"] and before.get("split") == after["split"] and after["split"] \
            and before.get("rows") is not None and after["rows"] is not None:
        was = {tuple(map(str, r[:-1])): r for r in before["rows"]}
        now = {tuple(map(str, r[:-1])): r for r in after["rows"]}
        for key in [*now, *(k for k in was if k not in now)]:
            old, new = (was[key][-1] if key in was else None), (now[key][-1] if key in now else None)
            if _differs(old, new, least):
                rows.append([*(now.get(key) or was[key])[:-1], old, new])
        rows.sort(key=lambda r: -abs((r[-1] or 0) - (r[-2] or 0)))
    if total is None and not rows:
        return None
    return {"total": total, "rows": rows[:MOST_TOLD], "more": max(0, len(rows) - MOST_TOLD)}


def _utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def look(conn: duckdb.DuckDBPyConnection, username: str, slug: str, now: dict, *, only_new: bool = False, least: float = LEAST) -> dict | None:
    """Keep ``now`` as what ``username`` has seen of ``slug``, and say what moved since the time before.

    A move is told for :data:`TOLD_FOR`, so it is still there when the page is
    opened again. ``only_new``: only what moved since the last call.
    ``{"since": time in UTC, "total", "rows", "more"}``, or None.
    """
    found = warehouse.seen_numbers(conn, username, slug)
    at = _utc()
    if found is None:
        warehouse.keep_seen_numbers(conn, username, slug, (json.dumps(now), at, None, None, None))
        return None
    last, seen_at, before, before_at, moved_at = found
    if json.loads(last).get("rights") != now.get("rights"):
        # Another part of the rows is theirs to see: the numbers have not moved, and there is nothing to compare with.
        warehouse.keep_seen_numbers(conn, username, slug, (json.dumps(now), at, None, None, None))
        return None
    news = compared(json.loads(last), now, least)
    if news is not None:
        before, before_at, moved_at = last, seen_at, at
    warehouse.keep_seen_numbers(conn, username, slug, (json.dumps(now), at, before, before_at, moved_at))
    if news is None and not only_new and before is not None and moved_at is not None and at - moved_at < TOLD_FOR:
        news = compared(json.loads(before), now, least)
    return None if news is None else {"since": before_at, **news}

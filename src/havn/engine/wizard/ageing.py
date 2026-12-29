"""How old the unpaid bills behind a number are, as in the aged balance of every accounting system."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from havn.engine.wizard.due_dates import DUE

#: The last day of each age, counted from the due date. None is everything older.
AGES = (30, 60, 90, None)

#: Rows of bills that may be paid say nothing of what is owed, so the amount has to be called what is left of it.
_UNPAID = re.compile(r"outstanding|unpaid|open|remaining|owed|owing|overdue|over_?due|utest|ubetalt|skyldig|forfalt|rest", re.IGNORECASE)


def due_column(columns: list[str], types: list[str], drill: dict) -> str | None:
    """The column with the due date, when the rows are unpaid bills that are added up."""
    if drill.get("aggregate") != "sum" or not _UNPAID.search(str(drill.get("measure_column") or "")):
        return None
    dates = [c for c, kind in zip(columns, types) if str(kind).upper().startswith(("DATE", "TIMESTAMP")) and DUE.search(c)]
    return dates[0] if len(dates) == 1 else None


def _date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10]) if value else None


def ages(rows: list[tuple[Any, Any]], day: date) -> tuple[Decimal, list[tuple[int | None, Decimal]]]:
    """``(due date, amount)`` rows as ``(overdue in all, [(last day of the age, amount)])``. Overdue is from the day after the due date."""
    sums = {last: Decimal(0) for last in AGES}
    for due, amount in rows:
        late = (day - at).days if (at := _date(due)) else 0
        if late > 0 and amount is not None:
            sums[next(last for last in AGES if last is None or late <= last)] += Decimal(str(amount))
    return sum(sums.values(), Decimal(0)), [(last, s) for last, s in sums.items() if s]


def text(rows: list[tuple[Any, Any]], day: date, locale: str) -> str | None:
    """The sentence about them, or None when no row has a due date."""
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.coverage import named
    from havn.engine.wizard.reconcile import _fmt

    if not any(due for due, _ in rows):
        return None
    overdue, split = ages(rows, day)
    when = named(day, "day", locale)
    if not split:
        return t("drill.not_due", locale, day=when)
    first = 0
    said = []
    for last in AGES:
        amount = dict(split).get(last)
        if amount is not None:
            said.append(t("drill.age" if last else "drill.age_over", locale, first=first + 1, last=last or first, amount=_fmt(amount, locale)))
        first = last or first
    return f'{t("drill.overdue", locale, day=when, amount=_fmt(overdue, locale))} {", ".join(said)}.'

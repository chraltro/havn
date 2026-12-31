"""Names with a number in front that is there for the sorting: "1 mandag" is shown as "mandag".

A question per weekday is answered from a column written so that it sorts right.
That number says nothing to the person who asked. It is only taken off where
someone reads the name: the value itself is what the rows behind it are found by.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

import sqlglot
from sqlglot import exp

from havn.engine import account_names
from havn.engine.ai.spec import spec_of
from havn.engine.report_charts.text import date_text, day_in, grain_of, text_of
from havn.engine.wizard.plans.plan import sql_body

_NUMBERED = re.compile(r"(\d{1,2})[.:)]?[ \u00a0]+(?=[^\d\s])(.+)", re.DOTALL)

#: Names anyone would put in order by a number of their own.
_CALENDAR = {
    *"mandag tirsdag onsdag torsdag fredag lørdag søndag man tir ons tor fre lør søn".split(),
    *"monday tuesday wednesday thursday friday saturday sunday mon tue wed thu fri sat sun".split(),
    *"januar februar mars april mai juni juli august september oktober november desember".split(),
    *"january february march may june july october december".split(),
    *"jan feb mar apr jun jul aug sep sept okt oct nov des dec".split(),
}


def plain(value: Any) -> Any:
    """``value`` without the number in front of it."""
    found = _NUMBERED.fullmatch(value) if isinstance(value, str) else None
    return found[2] if found else value


def is_numbered(values: Iterable[Any], known: bool = False) -> bool:
    """Whether every name in ``values`` has a number that is only for the sorting.

    ``known`` says that the calculation wrote the numbers itself (:func:`in_plan`). Without it only weekdays and
    months count: "10 Salg" can be a department that is called that.
    """
    texts = {v for v in values if v is not None}
    found = [_NUMBERED.fullmatch(v) if isinstance(v, str) else None for v in texts]
    if not found or not all(found):
        return False
    names = {m[2].strip().lower() for m in found}
    return len(names) == len(found) == len({m[1] for m in found}) and (known or names <= _CALENDAR)


def names(values: Iterable[Any], known: bool = False, locale: str = "nb", column: str | None = None) -> dict[Any, Any]:
    """Each of ``values`` in ``column`` with how it is shown in ``locale``, where that is another way."""
    values = list(values)
    if is_numbered(values, known):
        shown = {v: plain(v) for v in values if v is not None}
        said = account_names.names(shown.values(), locale, column)
        return {v: said.get(name, name) for v, name in shown.items()}
    if any(isinstance(v, bool) for v in values):
        return {v: text_of(v, locale) for v in values if isinstance(v, bool)}
    if days := _days(values):
        grain = grain_of(list(days.values()))
        return {v: date_text(d, grain, locale) for v, d in days.items()}
    return account_names.names(values, locale, column)


def _days(values: list) -> dict[Any, datetime]:
    """Each of ``values`` as a day, where all of them are dates; else nothing."""
    known = [v for v in values if v is not None]
    found = {v: d for v in known if (d := day_in(v)) and (isinstance(v, date) or _DATE.match(v))}
    return found if len(found) == len(set(known)) else {}


_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[ T][\d:.+Z-]*)?$")
_WEEK = {n: i % 7 for names in ("mandag tirsdag onsdag torsdag fredag lørdag søndag", "man tir ons tor fre lør søn",
                                "monday tuesday wednesday thursday friday saturday sunday", "mon tue wed thu fri sat sun")
         for i, n in enumerate(names.split())}


def from_the_first_day(got: dict, order_by: list, week_starts: int) -> list[list]:
    """The rows of ``got`` from the day the week begins on, where they are in order by weekdays with a number."""
    rows, columns = got["rows"], [c.lower() for c in got["columns"]]
    if not week_starts or not order_by or str(order_by[0].field).lower() not in columns:
        return rows
    at = columns.index(str(order_by[0].field).lower())
    if not is_numbered(r[at] for r in rows):
        return rows
    days = [_WEEK.get(str(plain(r[at]) or "").strip().lower()) for r in rows]
    known = [d for d in days if d is not None]
    # Another order, such as the largest first, is what somebody asked for.
    if len(known) < len({r[at] for r in rows}) or None in days or days != sorted(days):
        return rows
    return [r for _, r in sorted(zip(days, rows), key=lambda x: (x[0] - week_starts) % 7)]


def in_plan(plan: dict) -> list[str]:
    """The dimensions of a plan's answer that its own SQL writes with a number in front, as ``'1 Top 3'``."""
    dims = {str(d).lower(): str(d) for d in spec_of(plan.get("answer")).dimensions}
    out: set[str] = set()
    for f in (plan.get("files") or []) if dims else []:
        if not str(f.get("path") or "").endswith(".sql"):
            continue
        try:
            tree = sqlglot.parse_one(sql_body(str(f.get("content") or "")), read="duckdb")
        except Exception:  # noqa: BLE001 - what is wrong with the SQL is told where the plan is checked
            continue
        found = [(alias.alias, [s.this for s in alias.this.find_all(exp.Literal) if s.is_string and _NUMBERED.fullmatch(s.this)])
                 for alias in tree.find_all(exp.Alias)] if tree else []
        # A list of groups written out: every name in the column has its number.
        for listed in tree.find_all(exp.Values) if tree else ():
            for i, name in enumerate(listed.alias_column_names):
                cells = [row.expressions[i] for row in listed.expressions if isinstance(row, exp.Tuple) and i < len(row.expressions)]
                found.append((name, [c.this if isinstance(c, exp.Literal) and c.is_string else None for c in cells]))
        for name, written in found:
            if name.lower() in dims and is_numbered(written, known=True) and len(set(written)) > 1:
                out.add(dims[name.lower()])
    return sorted(out)

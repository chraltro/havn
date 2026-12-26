"""Names with a number in front that is there for the sorting: "1 mandag" is shown as "mandag".

A question per weekday is answered from a column written so that it sorts right.
That number says nothing to the person who asked. It is only taken off where
someone reads the name: the value itself is what the rows behind it are found by.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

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


def names(values: Iterable[Any], known: bool = False) -> dict[Any, Any]:
    """Each of ``values`` with how it is shown, where that is another way."""
    values = list(values)
    return {v: plain(v) for v in values if v is not None} if is_numbered(values, known) else {}


def in_plan(plan: dict) -> list[str]:
    """The dimensions of a plan's answer that its own SQL writes with a number in front, as ``'1 Top 3'``."""
    import sqlglot
    from sqlglot import exp

    from havn.engine.wizard.plan import sql_body

    dims = {str(d).lower(): str(d) for d in ((plan.get("answer") or {}).get("spec") or {}).get("dimensions") or []}
    out: set[str] = set()
    for f in (plan.get("files") or []) if dims else []:
        if not str(f.get("path") or "").endswith(".sql"):
            continue
        try:
            tree = sqlglot.parse_one(sql_body(str(f.get("content") or "")), read="duckdb")
        except Exception:  # noqa: BLE001 - what is wrong with the SQL is told where the plan is checked
            continue
        for alias in tree.find_all(exp.Alias) if tree else ():
            written = [s.this for s in alias.this.find_all(exp.Literal) if s.is_string and _NUMBERED.fullmatch(s.this)]
            if alias.alias.lower() in dims and is_numbered(written, known=True) and len(set(written)) > 1:
                out.add(dims[alias.alias.lower()])
    return sorted(out)

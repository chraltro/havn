"""The sums inside a table: its rows put together by one of its columns, with a line for each of them.

Every group is summed from all the rows there are, also when a tile shows only the first of them. A table where some
rows were left out has none: the sum of a part would read as the whole.
"""

from __future__ import annotations

import math
from typing import Any

from havn.engine import differences
from havn.engine.differences import number

#: In a widget's settings: the column to have a sum for each value of.
BY = "subtotalBy"

#: How many rows a tile shows with sums in it, where nobody has chosen a number.
ROWS = 100


def _words(kind: Any) -> bool:
    return str(kind).upper().startswith(("VARCHAR", "ENUM", "DATE", "BOOLEAN"))


def dividing(columns: list[str], types: list[str], rows: list[list], hidden: Any = ()) -> list[str]:
    """The columns that can have a sum for each value: words or dates that come again, in two groups or more."""
    out = []
    for i, (name, kind) in enumerate(zip(columns, types)):
        found = {str(row[i]) for row in rows}
        if name not in hidden and _words(kind) and 1 < len(found) <= len(rows) / 2:
            out.append(name)
    return out


def _called(by: Any, columns: list[str], labels: list[str | None]) -> int | None:
    wanted = " ".join(str(by or "").split()).lower()
    names = [n.lower() for n in columns]
    if wanted in names:
        return names.index(wanted)
    same = [i for i, label in enumerate(labels) if label and label.lower() == wanted]
    return same[0] if wanted and len(same) == 1 else None


def put_together(columns: list[str], rows: list[list], by: Any, how: list[str], labels: list[str | None] | None = None) -> tuple[list[list], dict | None]:
    """``(rows, per)``: the rows with those of a group after each other, in the order the first of each stands, and
    ``{"by", "sums": [[value, one number per column or None]]}``. ``how`` is ``sum``, ``avg`` or something else per column."""
    at = _called(by, columns, labels or [])
    if at is None or not rows:
        return rows, None
    groups: dict[str, list[list]] = {}
    for row in rows:
        groups.setdefault(str(row[at]), []).append(row)

    def of(own: list[list], i: int) -> float | None:
        known = [n for row in own if (n := number(row[i])) is not None] if i != at and how[i] in ("sum", "avg") else []
        return float(f"{math.fsum(known) / (len(known) if how[i] == 'avg' else 1):.15g}") if known else None

    sums = [[own[0][at], [of(own, i) for i in range(len(columns))]] for own in groups.values()]
    return [row for own in groups.values() for row in own], {"by": columns[at], "sums": sums}


def settled(columns: list[str], labels: list[str | None], rows: list[list], numbers: list, how: list[str], per: dict, hidden: Any = ()) -> tuple[dict, list[dict]]:
    """``per`` as its sums can stand beside each other, and which rows of a difference have only one of its two numbers (:mod:`havn.engine.differences`)."""
    totals = [math.fsum(v for v in n if v is not None) if n and how[i] == "sum" else None for i, n in enumerate(numbers)]
    _, without, dropped = differences.of_table(columns, labels, rows, numbers, totals, how, hidden)
    called, at = [f"{c}\n{label or ''}" for c, label in zip(columns, labels)], columns.index(per["by"])
    naming = [i for i, c in enumerate(columns) if numbers[i] is None and c not in hidden]
    parts = {d: each for d, each in differences.in_parts(called, numbers, differences.periods_in(called, rows, naming)).items() if how[d] == "sum"}

    def one(value: Any, i: int, now: float | None) -> float | None:
        if i in dropped or i not in parts:
            return None if i in dropped else now
        known = [v for row, v in zip(rows, parts[i]) if v is not None and str(row[at]) == str(value)]
        return float(f"{math.fsum(known):.15g}") if known else None

    if dropped or parts:
        per = {**per, "sums": [[value, [one(value, i, s) for i, s in enumerate(sums)]] for value, sums in per["sums"]]}
    return per, without


def ways(columns: list[str], numbers: list[Any], asked: dict) -> list[str]:
    """How each column of a table is added up: as somebody has asked for, and not at all for shares and codes. ``numbers``
    has None for a column that holds none."""
    from havn.engine.report_charts import SHARE
    from havn.engine.report_render import _is_code

    out = []
    for name, known in zip(columns, numbers):
        own = (asked.get(name) or {}).get("how")
        plain = [n for n in known or [] if n is not None]
        out.append(own if own else "sum" if plain and not SHARE.search(name) and not _is_code(name, plain) else "none")
    return out

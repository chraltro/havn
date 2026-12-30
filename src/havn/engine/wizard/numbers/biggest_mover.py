"""Which account, customer or product moved a number most, for an answer that was not asked why.

An answer about why something changed has a ``comparison`` (:mod:`.compare`).
Any other keeps the rows behind its number, which is enough to add them up by
who they are about in two periods and see what the change is made of. The
arithmetic is the one :func:`.compare.groups` has, and it is used only when the
groups add up to both numbers on the page.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import Any, Callable

from havn.engine.rounding import rounded
from havn.engine.utils import quote_identifier
from havn.engine.wizard.numbers import compare
from havn.engine.wizard.numbers.periods import MONTHS_IN, add_months
from havn.engine.wizard.plans.plan import CODE_RE, NAME_RE

#: So many columns are tried, and so many values make one that sorts the rows into groups.
MOST_COLUMNS, MOST_GROUPS = 12, 500
#: Groups that are told, and how much of the change the first has to be before it says why.
TOLD = 3
ENOUGH = Decimal("0.2")
_CENT = Decimal("0.01")

Read = Callable[..., Any]


def _about(columns: list[tuple[str, str]]) -> list[str]:
    """The columns with text in them. One with the code of a thing is left out where its name stands beside it."""
    texts = [c for c, kind in columns if str(kind).upper().startswith(("VARCHAR", "ENUM"))]
    named = {m[1] for c in texts if (m := NAME_RE.match(c.lower()))}
    return [c for c in texts if not ((m := CODE_RE.match(c.lower())) and m[1] in named)][:MOST_COLUMNS]


def _starts(answer: dict, sql: str, day: date, grain: str) -> list[date]:
    """What ``$period`` is for the rows of the period that begins on ``day``: several months for a quarter, when the rows are per month."""
    own = re.search(r"date_trunc\(\s*'(\w+)'|INTERVAL\s+'?1'?\s+(\w+)", sql, re.IGNORECASE)
    step = str(own.group(1) or own.group(2)).lower().rstrip("s") if own else grain
    if step == grain or step not in MONTHS_IN or grain not in MONTHS_IN or MONTHS_IN[grain] <= MONTHS_IN[step]:
        return [day]
    every = [add_months(day, n) for n in range(0, MONTHS_IN[grain], MONTHS_IN[step])]
    return every[-1:] if answer.get("balance") else every


def groups(answer: dict, grain: str, now: tuple[date, Decimal], then: tuple[date, Decimal], columns_of: Callable[[str, dict], list[tuple[str, str]]],
           read: Read) -> tuple[str, list[dict]] | None:
    """``(column, groups)``, the largest first and each with ``label``, ``from``, ``to`` and ``effect``.

    None when the rows do not add up to the two numbers, or no group is
    enough of the change to say anything. ``read`` reads for whoever is to
    have it, and ``columns_of`` gives the names and types of the rows' columns.
    """
    drill = answer.get("drill") or {}
    sql, measure, below, how = (str(drill.get("sql") or "").strip().rstrip(";"), drill.get("measure_column"),
                                drill.get("denominator_column"), drill.get("aggregate"))
    if drill.get("params") != ["period"] or not sql or not measure or how not in ("sum", "ratio") or (how == "ratio") != bool(below):
        return None
    change = rounded(now[1] - then[1], 2)
    if not change:
        return None

    comparison = {"scale": drill.get("scale") or 1, "parts": [{"label": "", "numerator": 1, "denominator": 0},
                                                              *([{"label": "", "numerator": 0, "denominator": 1}] if below else [])]}
    best: tuple[Decimal, str, list[dict]] | None = None
    tried: list[tuple[str, list[list]]] = []
    for column in _about(columns_of(sql, {"period": now[0]})):
        rows: list[list] = []
        for day, _ in (now, then):
            sums: dict[Any, list[Decimal]] = {}
            for start in _starts(answer, sql, day, grain):
                parts = ", ".join(f"SUM({quote_identifier(str(c))})" for c in (measure, below) if c)
                got = read(f"SELECT {quote_identifier(column)}, {parts} FROM ({sql}) AS behind GROUP BY 1 LIMIT {MOST_GROUPS + 1}", params={"period": start})
                if not got or any(c["shown"] != "value" for c in got.columns[1:]):
                    return None
                if got.columns[0]["shown"] == "hidden" or got.truncated or len(got.rows) > MOST_GROUPS:
                    sums = {}
                    break
                for r in got.rows:
                    values = [Decimal(0) if v is None else compare.decimal_or_none(v) for v in r[1:]]
                    if None in values:
                        return None
                    sums[r[0]] = [a + b for a, b in zip(sums.get(r[0], [Decimal(0)] * len(values)), values)]
            if not sums:
                break
            rows += [[day, label, None, *values] for label, values in sums.items()]
        else:
            tried.append((column, rows))
    for column, rows in tried:
        # A number of its own on every row, such as a voucher's, is in one period only and sorts them into nothing.
        if not {r[1] for r in rows if r[0] == now[0]} & {r[1] for r in rows if r[0] == then[0]}:
            continue
        whole = [[sum((r[3 + i] for r in rows if r[0] == day), Decimal(0)) for i in range(len(comparison["parts"]))]
                 for day in (then[0], now[0])]
        shown = [compare.formula(comparison, s) for s in whole]
        if any(v is None or abs(v - n) > _CENT for v, n in zip(shown, (then[1], now[1]))):
            return None
        found = [g for g in compare.groups(comparison, now[0], then[0], rows, whole, change) if g["effect"]]
        with_it = [g for g in found if (g["effect"] > 0) == (change > 0)]
        if len({r[1] for r in rows}) < 2 or not with_it:
            continue
        # Sales are on one account and their cost on another: neither has a margin.
        if below and any(g["from"] is None and g["to"] is None for g in found):
            continue
        weight = with_it[0]["effect"] / sum(g["effect"] for g in with_it)
        if weight >= ENOUGH and (best is None or weight > best[0]):
            # What pulled hard the other way is told too, but never alone.
            best = (weight, column, sorted([with_it[0], *[g for g in found if g is not with_it[0]][:TOLD - 1]], key=lambda g: -abs(g["effect"])))
    return (best[1], best[2]) if best else None

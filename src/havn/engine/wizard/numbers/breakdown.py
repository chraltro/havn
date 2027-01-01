"""What one number is put together from, in a few lines with amounts: sales, less cost of goods, less freight.

It is read from the rows behind the number, not from what somebody has
written about them. The lines are shown only where they add up to the number
on every row, so that they cannot say anything else than the number does.
"""

from __future__ import annotations

import re
from decimal import Decimal
from itertools import combinations, product
from typing import Any

from sqlglot import exp

from havn.engine.rounding import rounded
from havn.engine.wizard.copy import pick
from havn.engine.wizard.plans.parts import expression

#: The columns that are tried against each other, and how many of them a number is explained with.
MOST_COLUMNS, MOST_PARTS = 9, 5
#: The largest accounts are named. The rest stand together.
MOST_NAMES = 4

_NUMBER = ("DECIMAL", "DOUBLE", "FLOAT", "REAL", "INTEGER", "BIGINT", "HUGEINT", "SMALLINT", "TINYINT", "UBIGINT", "UINTEGER")
_NAMES = "account_name"
#: A column that is what is left of another one.
_LEFT = re.compile(r"result|profit|margin|contribution|(^|_)(after|net|left|earnings)(_|$)", re.IGNORECASE)


def _amount(value: Any) -> float:
    return float(value) if isinstance(value, (int, float, Decimal)) else 0.0


def candidates(columns: list[str], types: list[Any], measure: str, masked: list[str] = ()) -> list[str]:
    """The columns a number can be put together from. Empty when there are too many to tell."""
    hidden = {m.lower() for m in masked} | {measure.lower()}
    found = [c for c, k in zip(columns, types) if str(k).upper().startswith(_NUMBER) and c.lower() not in hidden]
    return found if len(found) <= MOST_COLUMNS else []


def _signs(rows: list[list[float]], totals: list[float], most_first: bool = False) -> list[tuple[int, int]] | None:
    """``(column, 1 or -1)`` of the fewest columns that give the total on every row, or of the most."""
    def close(a: float, b: float) -> bool:
        return abs(a - b) <= 0.006 + 1e-9 * abs(b)

    used = [j for j in range(len(rows[0])) if any(r[j] for r in rows)]
    # The rows with the most in them tell the columns apart the fastest.
    order = sorted(range(len(rows)), key=lambda i: -sum(1 for j in used if rows[i][j]))
    sizes = range(2, min(len(used), MOST_PARTS) + 1)
    for size in reversed(sizes) if most_first else sizes:
        for columns in combinations(used, size):
            for signs in product((1, -1), repeat=size):
                if all(close(sum(s * rows[i][j] for j, s in zip(columns, signs)), totals[i]) for i in order):
                    return list(zip(columns, signs))
    return None


def signs(rows: list[list[Any]], totals: list[Any]) -> list[tuple[int, int]] | None:
    """``(column, 1 or -1)`` of the columns that give the total on every row, as many of them as do."""
    if len({t for t in totals}) < 2 or len(rows[0]) > MOST_COLUMNS:
        return None
    return _signs([[_amount(v) for v in r] for r in rows], [_amount(t) for t in totals], most_first=True)


def by_columns(columns: list[str], rows: list, measure: str, offered: list[str]) -> list[dict]:
    """The columns that make up the measure, each with its sum: ``{"name", "value"}``, what is taken from it below zero."""
    at = {c.lower(): i for i, c in enumerate(columns)}
    picked = [c for c in offered if c.lower() in at]
    if len(picked) < 2 or len(rows) < 2:
        return []
    amounts = [[_amount(r[at[c.lower()]]) for c in picked] for r in rows]
    totals = [_amount(r[at[measure.lower()]]) for r in rows]
    # One amount on every row can be met by chance: a quantity of 1 and an amount of 1.
    if len(set(totals)) < 2:
        return []
    # What stands before the number in its table is what it was worked out from: sales, less each cost, and not what is
    # left after yet another one.
    order = [c.lower() for c in columns]
    before = [j for j, c in enumerate(picked) if order.index(c.lower()) < order.index(measure.lower()) and not _LEFT.search(c)]
    found = _signs([[r[j] for j in before] for r in amounts], totals, most_first=True) if len(before) > 1 else None
    if found:
        found = [(before[j], s) for j, s in found]
    else:
        found = _signs(amounts, totals)
    # A number that is another one plus what is left of it is told backwards.
    if found is None or all(s > 0 for _, s in found) and any(_LEFT.search(picked[j]) for j, _ in found):
        return []
    parts = [{"name": picked[j], "value": float(rounded(s * sum(r[j] for r in amounts), 2))} for j, s in found]
    return sorted(parts, key=lambda p: p["value"] < 0)


def kinds(columns: list[str], types: list[Any], rows: list, masked: list[str] = ()) -> list[str]:
    """The text columns with so few values among ``rows`` that they can say which kind each row is, the fewest first."""
    hidden = {m.lower() for m in masked}
    text = [i for i, k in enumerate(types) if str(k).upper().startswith("VARCHAR") and columns[i].lower() not in hidden]
    values = {i: len({r[i] for r in rows}) for i in text}
    return [columns[i] for i in sorted(text, key=values.__getitem__) if 1 <= values[i] <= MOST_PARTS]


def by_kind(columns: list[str], rows: list, measure: str, offered: list[str]) -> list[dict]:
    """What each kind of row comes to, when one kind is taken from another: ``{"label", "value"}``, the largest first.

    Invoices, materials and hours can lie in one column of amounts, the last two below zero.
    """
    at = {c.lower(): i for i, c in enumerate(columns)}
    amount = at[measure.lower()]
    for name in offered:
        of: dict[Any, list[Decimal]] = {}
        for r in rows:
            of.setdefault(r[at[name.lower()]], []).append(Decimal(str(r[amount] or 0)))
        taken = [k for k, v in of.items() if max(v) <= 0 and sum(v) < 0]
        added = [k for k, v in of.items() if sum(v) > 0]
        if taken and added and None not in of and len(of) <= min(MOST_PARTS, len(rows) - 1):
            sums = sorted(((k, sum(v)) for k, v in of.items()), key=lambda x: (x[1] < 0, -abs(x[1]), str(x[0])))
            return [{"label": str(k), "value": float(rounded(v, 2))} for k, v in sums]
    return []


def called_by_controls(answer: dict, locale: str) -> dict[str, str]:
    """What each column is, by the label of the control that checks its sum and nothing else.

    A plan names its controls in the reader's language always, and the columns its numbers are made of when it
    remembers to.
    """
    out: dict[str, str] = {}
    for control in answer.get("controls") or []:
        tree = expression(str(control.get("of") or ""))
        label = pick(control.get("label"), locale)
        if isinstance(tree, exp.Sum) and isinstance(tree.this, exp.Column) and label:
            out.setdefault(tree.this.name.lower(), str(label))
    return out


def by_name(columns: list[str], rows: list, measure: str, masked: list[str] = ()) -> list[dict]:
    """The accounts a number is the sum of, the largest first: ``{"label", "value"}`` and ``{"rest", "value"}`` last."""
    at = {c.lower(): i for i, c in enumerate(columns)}
    if _NAMES not in at or _NAMES in {m.lower() for m in masked}:
        return []
    sums: dict[Any, Decimal] = {}
    for r in rows:
        name = r[at[_NAMES]]
        sums[name] = sums.get(name, Decimal(0)) + Decimal(str(r[at[measure.lower()]] or 0))
    if len(sums) < 2 or None in sums:
        return []
    ordered = sorted(sums.items(), key=lambda x: (-abs(x[1]), str(x[0])))
    named = ordered if len(ordered) <= MOST_NAMES + 1 else ordered[:MOST_NAMES]
    rest = ordered[len(named):]
    return [{"label": str(n), "value": float(rounded(v, 2))} for n, v in named] + (
        [{"rest": len(rest), "value": float(rounded(sum(v for _, v in rest), 2))}] if rest else [])

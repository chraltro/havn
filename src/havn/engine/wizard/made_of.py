"""What one number is put together from, in a few lines with amounts: sales, less cost of goods, less freight.

It is read from the rows behind the number, not from what somebody has
written about them. The lines are shown only where they add up to the number
on every row, so that they cannot say anything else than the number does.
"""

from __future__ import annotations

from decimal import Decimal
from itertools import combinations, product
from typing import Any

#: The columns that are tried against each other, and how many of them a number is explained with.
MOST_COLUMNS, MOST_PARTS = 9, 5
#: The largest accounts are named. The rest stand together.
MOST_NAMES = 4

_NUMBER = ("DECIMAL", "DOUBLE", "FLOAT", "REAL", "INTEGER", "BIGINT", "HUGEINT", "SMALLINT", "TINYINT", "UBIGINT", "UINTEGER")
_NAMES = "account_name"


def _amount(value: Any) -> float:
    return float(value) if isinstance(value, (int, float, Decimal)) else 0.0


def candidates(columns: list[str], types: list[Any], measure: str, masked: list[str] = ()) -> list[str]:
    """The columns a number can be put together from. Empty when there are too many to tell."""
    hidden = {m.lower() for m in masked} | {measure.lower()}
    found = [c for c, k in zip(columns, types) if str(k).upper().startswith(_NUMBER) and c.lower() not in hidden]
    return found if len(found) <= MOST_COLUMNS else []


def _signs(rows: list[list[float]], totals: list[float]) -> list[tuple[int, int]] | None:
    """``(column, 1 or -1)`` of the fewest columns that give the total on every row."""
    def close(a: float, b: float) -> bool:
        return abs(a - b) <= 0.006 + 1e-9 * abs(b)

    used = [j for j in range(len(rows[0])) if any(r[j] for r in rows)]
    # The rows with the most in them tell the columns apart the fastest.
    order = sorted(range(len(rows)), key=lambda i: -sum(1 for j in used if rows[i][j]))
    for size in range(2, min(len(used), MOST_PARTS) + 1):
        for columns in combinations(used, size):
            for signs in product((1, -1), repeat=size):
                if all(close(sum(s * rows[i][j] for j, s in zip(columns, signs)), totals[i]) for i in order):
                    return list(zip(columns, signs))
    return None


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
    found = _signs(amounts, totals)
    if found is None:
        return []
    parts = [{"name": picked[j], "value": round(s * sum(r[j] for r in amounts), 2)} for j, s in found]
    return sorted(parts, key=lambda p: p["value"] < 0)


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
    return [{"label": str(n), "value": round(float(v), 2)} for n, v in named] + (
        [{"rest": len(rest), "value": round(float(sum(v for _, v in rest)), 2)}] if rest else [])

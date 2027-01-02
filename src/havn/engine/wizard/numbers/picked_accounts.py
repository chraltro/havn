"""Which accounts of the ledger a condition picks, as far as it names them in numbers."""

from __future__ import annotations

import re
from typing import Any

from sqlglot import exp

Ranges = frozenset[tuple[int, int]]
_ACCOUNT = re.compile(r"account|konto", re.IGNORECASE)


def _int(node: Any) -> int | None:
    if isinstance(node, exp.Literal) and str(node.name).isdigit():
        return int(node.name)
    return None


def accounts_of(node: Any) -> Ranges:
    """The accounts a condition lets through, as far as it names them in numbers."""
    def account(x: Any) -> bool:
        while isinstance(x, (exp.Cast, exp.TryCast, exp.Paren)):
            x = x.this
        return isinstance(x, exp.Column) and bool(_ACCOUNT.search(x.name)) and "name" not in x.name.lower()

    out: set[tuple[int, int]] = set()
    ends: dict[str, int] = {}
    for x in node.walk():
        if isinstance(x.find_ancestor(exp.Not), exp.Not):
            continue
        if isinstance(x, exp.Between) and account(x.this):
            low, high = _int(x.args["low"]), _int(x.args["high"])
            if low is not None and high is not None:
                out.add((low, high))
        elif isinstance(x, exp.In) and account(x.this):
            out |= {(n, n) for e in x.expressions if (n := _int(e)) is not None}
        elif isinstance(x, exp.EQ) and account(x.this) and (n := _int(x.expression)) is not None:
            out.add((n, n))
        elif isinstance(x, (exp.GTE, exp.GT, exp.LTE, exp.LT)) and account(x.this) and (n := _int(x.expression)) is not None:
            ends["low" if isinstance(x, (exp.GTE, exp.GT)) else "high"] = n + isinstance(x, exp.GT) - isinstance(x, exp.LT)
    if len(ends) == 2:
        out.add((ends["low"], ends["high"]))
    return frozenset(out)


def stands_on_a_day(where: Any) -> bool:
    """Whether a condition picks every posting on some assets and debts: what such an account adds up to is its balance.

    With more in it, such as the amounts above zero, it is what came in over the days of its postings.
    """
    accounts = accounts_of(where)
    only = all(_ACCOUNT.search(c.name) for c in where.find_all(exp.Column))
    return bool(accounts) and only and all(low >= 1000 and high < 3000 for low, high in accounts)

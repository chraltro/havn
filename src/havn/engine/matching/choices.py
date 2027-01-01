"""The lists a person can choose between when two are held against each other.

The ledger is one list for each account that stands for money somewhere else: a bank account, a till, what customers
owe and what suppliers are owed. Any other table with a day and an amount is a list, and one for each of its accounts
when it has several. A source's own table is left out where the shared shape has the same rows.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from havn.engine.matching.lists import Side, columns
from havn.engine.utils import quote_identifier

POSTINGS, ACCOUNTS = "bronze.acc_ledger_posting", "bronze.acc_ledger_account"
#: The accounts of the Norwegian chart that somebody else has a list of too.
_KEPT_ELSEWHERE = " OR ".join(f"account_number BETWEEN {a} AND {a + 99}" for a in (1500, 1900, 2400))
_ACCOUNT = re.compile(r"^(bank_?)?(account|konto)(_?(id|no|nr|number|nummer|name|navn))?$", re.IGNORECASE)
_SHARED = ("acc_", "shop_")
#: More accounts than this in a table is another kind of column.
_MOST_ACCOUNTS = 20


@dataclass(frozen=True)
class Choice:
    id: str
    side: Side
    #: The account of the ledger, or of the table, that the list is of.
    account: str | None = None
    ledger: bool = False


def tables(conn: Any) -> dict[str, list[tuple[str, str]]]:
    """``schema.table`` to its columns with their types, for what the sources gave."""
    out: dict[str, list[tuple[str, str]]] = {}
    for schema, table, column, kind in conn.execute(
        "SELECT table_schema, table_name, column_name, data_type FROM information_schema.columns "
        "WHERE table_schema IN ('bronze', 'landing') AND table_catalog = current_database() "
        "ORDER BY table_schema, table_name, ordinal_position"
    ).fetchall():
        out.setdefault(f"{schema}.{table}", []).append((column, kind))
    shared = {name.removeprefix(f"bronze.{p}") for name in out for p in _SHARED if name.startswith(f"bronze.{p}")}
    return {name: cols for name, cols in out.items()
            if name.startswith("bronze.") or not any(name.endswith(f"_{s}") for s in shared)}


def choices(conn: Any, ask: Callable[[str], list[list]]) -> list[Choice]:
    """Every list there is, those of the ledger first. ``ask`` runs a query as the person who asks."""
    found = tables(conn)
    out = _of_ledger(found[POSTINGS], ACCOUNTS in found, ask) if POSTINGS in found else []
    for name, cols in found.items():
        known = columns(cols) if name != POSTINGS else None
        if not known:
            continue
        side = Side(name, **known)
        held = next((c for c, _ in cols if _ACCOUNT.match(c)), None)
        values = _accounts(name, held, ask) if held else []
        if 1 < len(values) <= _MOST_ACCOUNTS:
            out += [Choice(f"{name}:{v}", replace(side, where=(held, v)), v) for v, in values]
        else:
            out.append(Choice(name, side))
    return out


def _accounts(table: str, held: str, ask: Callable[[str], list[list]]) -> list[list]:
    column = quote_identifier(held)
    return ask(f"SELECT DISTINCT CAST({column} AS VARCHAR) AS account FROM {_named(table)} "
               f"WHERE {column} IS NOT NULL ORDER BY 1 LIMIT {_MOST_ACCOUNTS + 1}")


def _of_ledger(cols: list[tuple[str, str]], with_names: bool, ask: Callable[[str], list[list]]) -> list[Choice]:
    names = {c for c, _ in cols}
    side = Side(POSTINGS, "posting_date", "amount", text="description",
                voucher="voucher_number" if "voucher_number" in names else None,
                opening="is_opening_balance" if "is_opening_balance" in names else None)
    called = (f"(SELECT ANY_VALUE(a.account_name) FROM {ACCOUNTS} AS a WHERE a.account_number = p.account_number)"
              if with_names else "NULL")
    rows = ask(f"SELECT CAST(p.account_number AS VARCHAR) AS account, {called} AS called "
               f"FROM {POSTINGS} AS p WHERE {_KEPT_ELSEWHERE} "
               "GROUP BY p.account_number ORDER BY p.account_number NOT BETWEEN 1900 AND 1999, COUNT(*) DESC, 1")
    return [Choice(f"{POSTINGS}:{number}", replace(side, where=("account_number", number)),
                   f"{number} {name or ''}".strip(), True) for number, name in rows]


def _named(table: str) -> str:
    return ".".join(quote_identifier(p) for p in table.split(".", 1))

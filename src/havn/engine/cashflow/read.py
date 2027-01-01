"""What :mod:`.forecast` counts from, read out of the shared accounting tables as the person who asks."""

from __future__ import annotations

import datetime as _dt
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from havn.engine.cashflow.forecast import Invoice, Line

POSTINGS, INVOICES, CUSTOMERS = "bronze.acc_ledger_posting", "bronze.acc_invoice", "bronze.acc_customer"
#: Days of the past that say what is usual: two years, and the months the misses are counted from.
_PAST = 800
_CASH = "account_number BETWEEN 1900 AND 1949"
MOST_ROWS = 50_000
#: What an invoice has to say of itself to be counted on.
_NEEDS = {"invoice_id", "customer_id", "invoice_date", "due_date", "amount_inc_vat", "amount_outstanding", "paid_date"}

#: ``fetch(sql, limit)`` gives ``{"columns", "rows", "masked", "truncated"}``.
Fetch = Callable[[str, int], dict]


class NotShown(Exception):
    """The amounts, the days or the accounts are hidden from whoever asks."""


class TooMany(Exception):
    """More rows than are read at once."""


@dataclass
class Books:
    start: _dt.date
    balance: int
    lines: list[Line]
    invoices: list[Invoice]
    #: What is left to pay of each open invoice, its number and its customer, by its key.
    said: dict[str, tuple[str | None, str | None]]


def read(known: dict[str, set[str]], fetch: Fetch, today: _dt.date) -> Books | None:
    """The books as they are. None when there is no ledger, or no money has moved in it. ``known`` are the tables."""
    there = known.get(POSTINGS, set())
    if not {"posting_date", "account_number", "amount", "voucher_number"} <= there:
        return None
    last = _rows(fetch, f"SELECT MAX(posting_date) AS posting_date, CAST(ROUND(SUM(amount) * 100) AS BIGINT) AS amount "
                        f"FROM {POSTINGS} WHERE {_CASH} AND posting_date <= DATE '{today.isoformat()}'")
    if not last or last[0][0] is None:
        return None
    start, balance = _day(last[0][0]), int(last[0][1])
    lines = [Line(_day(day), int(account), int(amount), bool(cash), bool(sale), bool(apart))
             for day, account, amount, cash, sale, apart, _ in _rows(fetch, _lines_sql(there, start))]
    invoices, said = _invoices(known, fetch, start)
    return Books(start, balance, lines, invoices, said)


def _lines_sql(there: set[str], start: _dt.date) -> str:
    """Added up by day and account, as the days are what is counted and there can be a great many vouchers.

    A column is given under its own name, which is how it is told that it is hidden. The voucher's number is there
    for that alone: without it nobody can say which lines belong together.
    """
    opening = " AND is_opening_balance IS NOT TRUE" if "is_opening_balance" in there else ""
    first = start - _dt.timedelta(_PAST)
    touches = ", ".join(
        f"MAX(CASE WHEN account_number BETWEEN {a} AND {b} THEN 1 ELSE 0 END) "
        f"OVER (PARTITION BY voucher_number, posting_date) AS {name}"
        for name, a, b in (("cash", 1900, 1949), ("sale", 3000, 3999), ("apart", 1950, 1959)))
    return (
        f"WITH p AS (SELECT posting_date, account_number, amount, voucher_number, {touches} FROM {POSTINGS} "
        f"WHERE posting_date BETWEEN DATE '{first.isoformat()}' AND DATE '{start.isoformat()}'{opening}) "
        "SELECT posting_date, account_number, CAST(ROUND(SUM(amount) * 100) AS BIGINT) AS amount, "
        "cash, sale, apart, ANY_VALUE(voucher_number) AS voucher_number FROM p "
        "WHERE cash = 1 OR account_number BETWEEN 2400 AND 2499 OR account_number BETWEEN 2600 AND 2779 "
        "OR account_number BETWEEN 1950 AND 1959 "
        "GROUP BY posting_date, account_number, cash, sale, apart ORDER BY 1, 2, 4, 5, 6")


def _invoices(known: dict[str, set[str]], fetch: Fetch,
              start: _dt.date) -> tuple[list[Invoice], dict[str, tuple[str | None, str | None]]]:
    if not known.get(INVOICES, set()) >= _NEEDS:
        return [], {}
    names = {"invoice_number", "customer_name", "customer_id"}
    try:
        rows = _rows(fetch, _invoices_sql(known, start), may_hide=names)
    except NotShown:
        return [], {}
    out, said = [], {}
    for n, (key, customer, due, issued, amount, left, paid, no, who) in enumerate(rows):
        open_now = left is not None and left > 0
        if None in (due, issued, amount) or (paid is None and not open_now):
            continue
        # One paid in part is open with what is left of it.
        out.append(Invoice(f"{key or n}", str(customer), _day(due), _day(issued), left if open_now else amount,
                           None if open_now else _day(paid)))
        if open_now:
            said[out[-1].key] = (_text(no), _text(who))
    return out, said


def _invoices_sql(known: dict[str, set[str]], start: _dt.date) -> str:
    there = known[INVOICES]
    number = "i.invoice_number" if "invoice_number" in there else "NULL"
    who = f"(SELECT ANY_VALUE(c.customer_name) FROM {CUSTOMERS} AS c WHERE c.customer_id = i.customer_id)"
    named = {"customer_id", "customer_name"} <= known.get(CUSTOMERS, set())
    credit = " AND i.is_credit_note IS NOT TRUE" if "is_credit_note" in there else ""
    first = start - _dt.timedelta(_PAST)
    return (
        "SELECT i.invoice_id, i.customer_id, COALESCE(i.due_date, i.invoice_date) AS due_date, i.invoice_date, "
        "CAST(ROUND(i.amount_inc_vat * 100) AS BIGINT) AS amount_inc_vat, "
        "CAST(ROUND(i.amount_outstanding * 100) AS BIGINT) AS amount_outstanding, i.paid_date, "
        f"{number} AS invoice_number, {who if named else 'NULL'} AS customer_name FROM {INVOICES} AS i "
        f"WHERE i.invoice_date >= DATE '{first.isoformat()}'{credit} ORDER BY 1")


def _rows(fetch: Fetch, sql: str, may_hide: set[str] | None = None) -> list[list[Any]]:
    got = fetch(sql, MOST_ROWS)
    if got.get("truncated"):
        raise TooMany
    hidden = set(got.get("masked") or ())
    if hidden - (may_hide or set()):
        raise NotShown
    at = [i for i, c in enumerate(got["columns"]) if c in hidden]
    return [[None if i in at else int(v) if isinstance(v, Decimal) else v for i, v in enumerate(r)]
            for r in got["rows"]]


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


def _day(value: Any) -> _dt.date:
    return _dt.date.fromisoformat(str(value)[:10])

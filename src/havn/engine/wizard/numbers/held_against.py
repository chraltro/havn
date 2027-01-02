"""What a posting on the list of odd ones is odd beside.

A voucher that is flagged mostly adds up by itself. What is wrong with it is seen beside something else: the other
months of its account, the other bills of the same supplier, or what the customer had been invoiced before. The list
(``gold.odd_postings`` in the library of sources) says in the id of a row what it looked at, and this reads the same
again from the postings, as the reader may see them.
"""

from __future__ import annotations

import re
from typing import Any

from havn.engine.wizard.numbers.vouchers import ACCOUNTS, POSTINGS, VOUCHER, Read

#: Months of an account that are shown, and how many of them come after the one it is about.
MONTHS, MONTHS_AFTER = 12, 1
#: What else there was, before and after the one it is about.
AROUND = (4, 1)
#: Whether an invoice was paid is seen after it.
AROUND_INVOICE = (1, 5)
#: The accounts that say what was bought or sold: things that are written off over years, sales and costs.
TRADE = "(p.account_number BETWEEN 1200 AND 1299 OR p.account_number BETWEEN 3000 AND 7999)"
SALES, CLAIMS, DEBTS = (3000, 3999), (1500, 1500), (2400, 2400)

_MONTH = re.compile(r"(far_above_normal|cost_missing):(\d+)-(\d{4}-\d{2})")
_MONTH_OF = re.compile(r"(bill_missing|not_invoiced):(\d+)-(.+)-(\d{4}-\d{2})")
_LINE = re.compile(r"(unusual_vat|unusual_account|unusual_bill|asset_or_cost):.+-(\d+)")
_STANDING = re.compile(r"(left_standing):(\d+)-.+")
_BY_CUSTOMER = ("customer_credit", "wrong_customer", "invoiced_twice")
_BY_BILL = ("paid_too_much", "paid_otherwise")


def lines_of(flag: str) -> tuple[int, int] | None:
    """The accounts of the lines in the voucher that ``flag`` is about, first and last."""
    for pattern in (_MONTH, _LINE, _STANDING):
        if m := pattern.fullmatch(flag):
            return int(m[2]), int(m[2])
    kind = flag.partition(":")[0]
    return SALES if kind == "payment_as_sale" else CLAIMS if kind in _BY_CUSTOMER else DEBTS if kind in _BY_BILL else None


def beside(flags: list[str], voucher: str | None, own: dict | None, read: Read) -> dict[str, Any]:
    """``{"lines", "months", "others"}`` for what was found together.

    The first of ``flags`` that has something to show decides what it is.

    ``months`` is ``{"account", "at", "rows": [[month, amount]]}``, and ``others`` ``{"about", "got"}`` with rows.
    """
    lines = [found for found in dict.fromkeys(map(lines_of, flags)) if found]
    for flag in flags:
        months = _months(flag, flags, own, read)
        others = None if months else _others(flag, voucher, own, read)
        if months or others:
            return {"lines": lines, "months": months, "others": others}
    return {"lines": lines, "months": None, "others": None}


def _months(flag: str, flags: list[str], own: dict | None, read: Read) -> dict | None:
    if m := _MONTH.fullmatch(flag):
        account, where, params = m[2], "TRUE", {}
        at = [x[3] for x in map(_MONTH.fullmatch, flags) if x and x[2] == account]
    elif (m := _MONTH_OF.fullmatch(flag)) and own and "supplier" in own:
        account, at, params = m[2], [m[4]], {"who": m[3]}
        who = own["supplier" if m[1] == "bill_missing" else "customer"]
        where = f"p.amount > 0 AND {_in_vouchers(f'{who} = $who', own)}"
    else:
        return None
    got = read(
        "SELECT strftime(p.posting_date, '%Y-%m') AS month, "
        f"SUM(p.amount) FILTER (p.account_number = CAST($account AS INTEGER) AND {where}) AS amount "
        f"FROM {POSTINGS} AS p GROUP BY 1 ORDER BY 1",
        {"account": account, **params})
    if not got or not got["rows"] or got.get("masked"):
        return None
    # From where the books begin: a month without anything says as much as one with.
    sums = {month: amount or 0 for month, amount in got["rows"]}
    last = _month(max(at))
    until = max(last, min(last + MONTHS_AFTER, _month(max(sums))))
    first = max(until + 1 - MONTHS, min(_month(x) for x in [*sums, *at]))
    months = [f"{n // 12}-{n % 12 + 1:02}" for n in range(first, until + 1)]
    return {
        "account": _named(account, read),
        "at": [f"{x}-01" for x in sorted(at)],
        "rows": [[f"{x}-01", sums.get(x, 0)] for x in months],
        "columns": got["columns"], "column_types": got["column_types"],
    }


def _month(text: str) -> int:
    year, month = text.split("-")
    return int(year) * 12 + int(month) - 1


def _named(account: str, read: Read) -> str:
    got = read(f"SELECT account_name FROM {ACCOUNTS} WHERE account_number = CAST($account AS INTEGER) LIMIT 1",
               {"account": account})
    return f"{account} {got['rows'][0][0] or ''}".strip() if got and got["rows"] else account


def _others(flag: str, voucher: str | None, own: dict | None, read: Read) -> dict | None:
    """The rows ``flag`` is held against, with the one it is about among them."""
    asked = _asked(flag, voucher, own or {})
    got = read(*asked[1:]) if asked else None
    # Alone it is beside nothing.
    if not got or len(got["rows"]) < 2:
        return None
    numbers = [str(r[got["columns"].index(VOUCHER)]) for r in got["rows"]]
    at = numbers.index(voucher) if voucher in numbers else len(numbers) - 1
    before, after = AROUND_INVOICE if flag.startswith("invoiced_twice:") else AROUND
    rows = got["rows"][max(0, at - before):at + after + 1]
    return {"about": asked[0], "got": {**got, "rows": rows, "row_count": len(rows), "truncated": False}}


def _asked(flag: str, voucher: str | None, sides: dict) -> tuple[str, str, dict] | None:
    """What the rows beside ``flag`` are, the SQL of them and its params."""
    kind, line = flag.partition(":")[0], _LINE.fullmatch(flag)
    params = {"voucher": voucher}
    balance, vat = False, None
    if m := _STANDING.fullmatch(flag):
        about, where, balance = "account", "p.account_number = CAST($account AS INTEGER)", True
        params = {"account": m[2]}
    elif not voucher:
        return None
    elif kind in _BY_CUSTOMER and "customer" in sides:
        about, balance = "customer", True
        where = f"p.account_number = {CLAIMS[0]} AND p.customer_id = ({_who('customer', sides)})"
    elif kind in _BY_BILL and "bill" in sides:
        about = "bill"
        same = " AND ".join(f"{sides[x]} = ({_who(x, sides)})" for x in ("supplier", "bill"))
        where = f"p.account_number = {DEBTS[0]} AND {_in_vouchers(same, sides)}"
    elif line and kind != "asset_or_cost" and "supplier" in sides:
        about = "buyer" if SALES[0] <= int(line[2]) <= SALES[1] else "supplier"
        same = " OR ".join(f"{sides[x]} = ({_who(x, sides)})" for x in ("supplier", "customer"))
        where = f"{TRADE} AND {_in_vouchers(same, sides)}"
        vat = sides.get("vat") if kind == "unusual_vat" else None
    else:
        return None
    return about, _rows_where(where, balance, vat, sides), params


def _rows_where(where: str, balance: bool, vat: str | None, own: dict) -> str:
    """One row for each account of each voucher, the oldest first."""
    more = ""
    if balance:
        more += ", SUM(SUM(p.amount)) OVER (ORDER BY MIN(p.posting_date), p.voucher_number) AS balance"
    if vat:
        more += (f", (SELECT MAX({vat}) FROM {own['postings']} WHERE {own['voucher']} = p.voucher_number "
                 "AND account_number = p.account_number) AS vat_percent")
    return (
        "SELECT MIN(p.posting_date) AS posting_date, p.voucher_number, p.account_number, "
        "ANY_VALUE(a.account_name) AS account_name, ARG_MAX(p.description, ABS(p.amount)) AS description, "
        f"SUM(p.amount) AS amount{more} "
        f"FROM {POSTINGS} AS p LEFT JOIN {ACCOUNTS} AS a ON a.account_number = p.account_number "
        f"WHERE {where} GROUP BY p.voucher_number, p.account_number ORDER BY 1, 2, 3")


def _in_vouchers(same: str, own: dict) -> str:
    return f"p.voucher_number IN (SELECT {own['voucher']} FROM {own['postings']} WHERE {same})"


def _who(what: str, own: dict) -> str:
    return f"SELECT MAX({own[what]}) FROM {own['postings']} WHERE {own['voucher']} = $voucher"

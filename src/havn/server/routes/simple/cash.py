"""What the bank account will hold each of the next thirteen weeks, and what each week is made of."""

from __future__ import annotations

import datetime as _dt
import logging
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.engine.audit import log_audit
from havn.engine.cashflow import forecast as count
from havn.engine.cashflow import own, read
from havn.engine.dashboards.windows import workspace_today
from havn.engine.wizard import warehouse
from havn.engine.wizard.copy import t
from havn.engine.wizard.flows.question.result import table_payload
from havn.engine.wizard.numbers.money import project_currency, symbol
from havn.server.deps import DbConn, DbConnReadOnly, get_config, get_project_dir
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.base import (
    books_kept_back,
    has_all,
    locale_of,
    name_of_person,
    read_for,
    require_enabled,
)

logger = logging.getLogger("havn.server.simple")

router = APIRouter()

#: Months of the books that are needed to say anything of what is usual.
LEAST_DAYS = 90
#: Days without a movement before the page says that the books are behind.
OLD = 14
#: Invoices listed in one week, the largest first.
MOST_LISTED = 50


@router.get("/api/simple/cash")
def get_cash(request: Request, conn: DbConnReadOnly) -> dict:
    require_enabled()
    return _page(conn, _require_permission(request, "read"), locale_of(request))


class NewLine(BaseModel):
    day: _dt.date
    #: Money in is a plus and money out a minus.
    amount: float = Field(ge=-1e12, le=1e12, allow_inf_nan=False)
    text: str = Field(min_length=1, max_length=200)


@router.post("/api/simple/cash/lines")
def add_line(body: NewLine, request: Request, conn: DbConn) -> dict:
    """Add something the books do not know of. It is for everybody who reads the page."""
    require_enabled()
    user, locale = _require_permission(request, "write"), locale_of(request)
    text, amount = body.text.strip(), round(body.amount * 100)
    if not text or not amount:
        raise HTTPException(400, "Write what it is, and an amount")
    page = _page(conn, user, locale)
    if page["problem"]:
        # Nothing is shown to this reader that it could be added to, and the page says why.
        return page
    start = _dt.date.fromisoformat(page["start"])
    if body.day <= start:
        raise HTTPException(400, t("cash.day_passed", locale, day=_said(start, locale)))
    own.add(conn, body.day, amount, text, name_of_person(user))
    _log(conn, user, "added")
    return _page(conn, user, locale)


@router.delete("/api/simple/cash/lines/{line}")
def remove_line(line: str, request: Request, conn: DbConn) -> dict:
    require_enabled()
    user = _require_permission(request, "write")
    if own.remove(conn, line):
        _log(conn, user, "removed")
    return _page(conn, user, locale_of(request))


def _log(conn: Any, user: dict, what: str) -> None:
    log_audit(conn, user=str(user.get("username") or "local"), action=f"cash_line_{what}", resource="cash_flow")


def _said(day: _dt.date, locale: str) -> str:
    return f"{day.day}.{day.month}.{day.year}" if locale == "nb" else day.strftime("%d/%m/%Y")


def _books(conn: Any, user: dict, locale: str) -> read.Books | None:
    known = warehouse.source_columns(conn)
    return read.read(known, lambda sql, limit: read_for(conn, sql, user, locale, limit=limit),
                     workspace_today(get_config()))


def _page(conn: Any, user: dict, locale: str) -> dict:
    out: dict[str, Any] = {"problem": None, "can_change": has_all(user, "write")}
    if books_kept_back(conn, user):
        return {**out, "problem": "hidden"}
    try:
        books = _books(conn, user, locale)
    except read.TooMany:
        return {**out, "problem": "too_many"}
    except read.NotShown:
        return {**out, "problem": "hidden"}
    except HTTPException as e:
        if e.status_code != 403:
            raise
        return {**out, "problem": "hidden"}
    if books is None or not books.lines:
        return {**out, "problem": "no_books"}
    if (books.start - min(x.day for x in books.lines)).days < LEAST_DAYS:
        return {**out, "problem": "too_short"}
    return {**out, **_counted(books, own.added(conn, books.start), locale)}


def _counted(books: read.Books, added: list[dict], locale: str) -> dict:
    found = count.forecast(books.balance, books.lines, books.invoices, books.start)
    flows = [(f.day, f.amount, f) for f in found.flows] + [(x["day"], x["amount"], x) for x in added]
    invoices = {i.key: i for i in books.invoices}
    balance, weeks, end = books.balance, [], books.start
    for _ in range(count.WEEKS):
        start = end + _dt.timedelta(1)
        # Weeks as they are in a calendar: the first is what is left of the one the books end in.
        end = start + _dt.timedelta(6 - start.weekday())
        here = [x for x in flows if start <= x[0] <= end]
        balance += sum(amount for _, amount, _ in here)
        weeks.append({
            "start": start.isoformat(), "end": end.isoformat(), "balance": balance / 100,
            "in": sum(a for _, a, _ in here if a > 0) / 100, "out": sum(a for _, a, _ in here if a < 0) / 100,
            "lines": _lines(here, found.ways, locale),
            "invoices": _invoices([(f.day, invoices[f.source]) for _, _, f in here
                                   if isinstance(f, count.Flow) and f.source in invoices], books, locale)})
    lowest = min(range(len(weeks)), key=lambda n: weeks[n]["balance"])
    misses = count.misses(books.lines, books.invoices, books.start)
    near = next((m.amount / 100 for m in misses if lowest < m.weeks), None)
    return {
        "start": books.start.isoformat(), "balance": books.balance / 100, "weeks": weeks,
        "old": (workspace_today(get_config()) - books.start).days > OLD,
        # With the miss that is usual that far ahead, as what is above zero by less than that is not safely above it.
        "lowest": {k: weeks[lowest][k] for k in ("balance", "start", "end")} | {"miss": near},
        "unit": symbol(project_currency(get_project_dir())),
        "misses": [{"weeks": m.weeks, "amount": m.amount / 100, "times": m.times} for m in misses],
        "given_up": _invoices([(None, i) for i in found.given_up], books, locale),
        "own": [{**x, "day": x["day"].isoformat(), "amount": x["amount"] / 100} for x in added],
    }


def _lines(here: list[tuple[_dt.date, int, Any]], ways: dict[str, str], locale: str) -> list[dict]:
    """What a week is made of, a line for each kind and how it was counted. The largest first."""
    sums: dict[tuple[str, str], int] = defaultdict(int)
    for _, amount, x in here:
        if isinstance(x, count.Flow):
            how = x.source if x.source in (count.BILL, count.TERM) else "invoice" if x.source else ways[x.kind]
            # Beside what is known already stands what usually comes on top of it.
            on_top = not x.source and x.kind in (count.CUSTOMERS, count.SUPPLIERS)
            label = t(f"cash.kind.{x.kind}", locale)
            sums[t("cash.on_top", locale, kind=label) if on_top else label, t(f"cash.how.{how}", locale)] += amount
        else:
            sums[x["text"], t("cash.how.own", locale, who=x["created_by"])] += amount
    return [{"label": label, "how": how, "amount": amount / 100}
            for (label, how), amount in sorted(sums.items(), key=lambda x: -abs(x[1])) if amount]


def _invoices(of: list[tuple[_dt.date | None, count.Invoice]], books: read.Books, locale: str) -> dict:
    names = ("number", "who", "due", "day", "amount")
    rows = []
    for day, i in sorted(of, key=lambda x: (-x[1].amount, x[1].key))[:MOST_LISTED]:
        number, who = books.said.get(i.key, (None, None))
        rows.append((number, who, i.due.isoformat(), day and day.isoformat(), i.amount / 100))
    keep = [n for n, name in enumerate(names) if name == "amount" or any(r[n] is not None for r in rows)]
    kinds = {"due": "DATE", "day": "DATE", "amount": "DECIMAL(18,2)"}
    called = {"number": "invoice_number", "who": "customer_name"}
    got = {"columns": [called.get(names[n], names[n]) for n in keep],
           "column_types": [kinds.get(names[n], "VARCHAR") for n in keep],
           "rows": [[r[n] for n in keep] for r in rows], "row_count": len(of), "truncated": len(of) > len(rows)}
    words = {called.get(n, n): t(f"cash.column.{n}", locale) for n in names}
    return {**table_payload(got, words, None, locale, ["amount"]), "sum": sum(i.amount for _, i in of) / 100}

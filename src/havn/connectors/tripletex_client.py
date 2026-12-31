"""Reads the tables of a company from the Tripletex API.

Written from Tripletex's OpenAPI document, version 2.75.25. Only GET is sent,
apart from the one POST that creates a session.

A connection's ingest script calls :func:`load`. Scripts made by an older havn
carry a copy of this file instead, and get no corrections from here.
"""

from __future__ import annotations

import base64
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from havn.connectors.loading import columns_of, left_out, position_store, transaction
from havn.connectors.tripletex_tables import tables as every_table

BASE_URLS = {
    "production": "https://tripletex.no/v2",
    "test": "https://api-test.tripletex.tech/v2",
}
PAGE = 1000
# A list request matches at most this many objects, and paging does not get past it.
MATCH_LIMIT = 10_000
TOO_LARGE = 23000
SESSION_SECONDS = 3600
#: The tables Tripletex gives by date, and which of our columns that date is.
DATED = {"tripletex_invoice": "invoice_date", "tripletex_ledger_posting": "date"}
RETRIES = 5
_A_DAY = re.compile(r"\d{4}-\d\d-\d\d$")

#: What the trial balance in Tripletex is the sum of.
_LEDGER = "tripletex_ledger_posting"
_ADDED = ("date", "account_number", "amount")

TABLES = {
    "tripletex_customer": [
        ("id", "BIGINT"), ("customer_number", "INTEGER"), ("name", "VARCHAR"), ("organization_number", "VARCHAR"),
        ("email", "VARCHAR"), ("phone_number", "VARCHAR"), ("city", "VARCHAR"),
        ("is_private_individual", "BOOLEAN"), ("is_inactive", "BOOLEAN"),
    ],
    "tripletex_invoice": [
        ("id", "BIGINT"), ("invoice_number", "INTEGER"), ("customer_id", "BIGINT"), ("invoice_date", "DATE"),
        ("invoice_due_date", "DATE"), ("is_credit_note", "BOOLEAN"), ("is_historical", "BOOLEAN"),
        ("currency", "VARCHAR"), ("amount", "DECIMAL(18,2)"), ("amount_currency", "DECIMAL(18,2)"),
        ("amount_excluding_vat", "DECIMAL(18,2)"), ("amount_currency_outstanding", "DECIMAL(18,2)"),
        ("last_payment_date", "DATE"), ("paid_date", "DATE"),
    ],
    "tripletex_ledger_account": [
        ("id", "BIGINT"), ("number", "INTEGER"), ("name", "VARCHAR"), ("type", "VARCHAR"), ("is_inactive", "BOOLEAN"),
    ],
    "tripletex_ledger_posting": [
        ("id", "BIGINT"), ("date", "DATE"), ("voucher_id", "BIGINT"), ("voucher_number", "INTEGER"),
        ("voucher_year", "INTEGER"), ("account_id", "BIGINT"), ("account_number", "INTEGER"),
        ("customer_id", "BIGINT"), ("amount", "DECIMAL(18,2)"), ("description", "VARCHAR"),
        ("invoice_number", "VARCHAR"),
    ],
}


#: What our own columns are worked out from: more to ask for, and how.
_OWN = {
    "tripletex_invoice": ("currency(id,code),postings(id,date,amount,type)", {
        "currency": lambda r: _of(r, "currency", "code"),
        "last_payment_date": lambda r: _paid(r)[0],
        "paid_date": lambda r: _paid(r)[1],
    }),
    "tripletex_ledger_posting": ("voucher(id,number,year),account(id,number)", {
        "voucher_number": lambda r: _of(r, "voucher", "number"),
        "voucher_year": lambda r: _of(r, "voucher", "year"),
        "account_number": lambda r: _of(r, "account", "number"),
    }),
}
#: Fields no row can be without. A sum over the rest would be wrong and look right.
_NEEDED = {
    "tripletex_customer": ("customer", ("id", "name")),
    "tripletex_invoice": ("invoice", ("id", "invoiceDate", "isCreditNote", "amount", "amountCurrency", "amountExcludingVat",
                                      "amountCurrencyOutstanding")),
    "tripletex_ledger_account": ("ledger account", ("id", "number")),
    "tripletex_ledger_posting": ("ledger posting", ("id", "date", "account", "amount")),
}


class TripletexError(Exception):
    """A refused or failed call. ``reason`` is a stable word, ``status`` and ``code`` are Tripletex's."""

    def __init__(self, message: str, reason: str = "failed", status: int = 0, code: int = 0) -> None:
        super().__init__(message)
        self.reason = reason
        self.status = status
        self.code = code


class _NoRedirect(HTTPRedirectHandler):
    """urllib repeats the Authorization header at whatever address a redirect names."""

    def redirect_request(self, *args, **kwargs):
        return None


class Tripletex:
    """One company's data, through a session made from its tokens.

    ``company_id`` is the user name of every request: 0 for the company the
    token belongs to, or the id of a client that ``clients`` lists, for an
    accounting office that reads a client's books with its own token.
    """

    def __init__(self, base: str, api_token: str = "", consumer_token: str = "", employee_token: str = "",
                 max_wait: float = 120, send=None, sleep=time.sleep, company_id: str | int = 0) -> None:
        if base == "${HAVN_TRIPLETEX_URL}":
            # The script of a source connected to a stand-in. It asks at every load, and never turns to Tripletex instead.
            from havn.connectors.tripletex import test_server

            base = str(test_server(required=True))
        self.base = base.rstrip("/")
        self.api_token = api_token.strip()
        self.consumer_token = consumer_token.strip()
        self.employee_token = employee_token.strip()
        self.company_id = int(str(company_id or "").strip() or 0)
        self.max_wait = max_wait
        self._send = send or build_opener(_NoRedirect()).open
        self._sleep = sleep
        self._session = ""

    # -- calls --------------------------------------------------------------

    def _new_session(self) -> None:
        if self.api_token:
            path = "/token/session/:createFromRefreshToken"
            body = {"refreshToken": self.api_token, "ttlSeconds": SESSION_SECONDS}
        else:
            path = "/token/session/:create"
            # The session ends when this date begins in Norway, which can be before it does in UTC.
            expires = datetime.now(timezone.utc).date() + timedelta(days=2)
            body = {"consumerToken": self.consumer_token, "employeeToken": self.employee_token,
                    "expirationDate": expires.isoformat()}
        try:
            answer = self._call(Request(self.base + path, data=json.dumps(body).encode(), method="POST",
                                        headers={"Content-Type": "application/json"}))
        except TripletexError as e:
            if e.status in (400, 401, 403, 404, 422):
                raise TripletexError(f"Tripletex did not accept the token (HTTP {e.status})", "token_refused",
                                     e.status, e.code) from None
            raise
        self._session = (answer.get("value") or {}).get("token") or ""
        if not self._session:
            raise TripletexError("Tripletex answered without a session token", "token_refused")

    def _call(self, request: Request) -> dict:
        """Send, and wait and send again when Tripletex is busy or limits the rate."""
        request.add_header("Accept", "application/json")
        for attempt in range(RETRIES):
            try:
                with self._send(request, timeout=60) as response:
                    # Amounts stay decimal: a float cannot hold every øre.
                    return json.loads(response.read(), parse_float=Decimal)
            except HTTPError as e:
                if e.code != 429 and e.code < 500:
                    raise self._error(e) from None
                error = self._error(e)
                wait = _seconds(e.headers.get("Retry-After")) or _seconds(e.headers.get("X-Rate-Limit-Reset")) or 2**attempt
            except ValueError:
                error, wait = TripletexError("Tripletex answered with something that is not JSON", "unreadable"), 2**attempt
            except (URLError, TimeoutError, ConnectionError) as e:
                error = TripletexError(f"Could not reach Tripletex: {getattr(e, 'reason', None) or type(e).__name__}", "unreachable")
                wait = 2**attempt
            if attempt == RETRIES - 1:
                break
            if wait > self.max_wait and error.reason != "busy":
                break  # nobody asked to wait: what is wrong is that it does not answer
            if wait > self.max_wait:
                raise TripletexError(f"Tripletex asks to wait {wait:.0f} seconds before the next request", "busy", error.status)
            self._sleep(wait)
        raise error

    @staticmethod
    def _error(e: HTTPError) -> TripletexError:
        try:
            detail = json.loads(e.read())
        except (ValueError, OSError):
            detail = {}
        if not isinstance(detail, dict):
            detail = {}
        said = str(detail.get("message") or "")[:200]
        reason = "forbidden" if e.code == 403 else "busy" if e.code == 429 else "failed"
        return TripletexError(f"Tripletex answered HTTP {e.code}" + (f": {said}" if said else ""), reason, e.code,
                              int(detail.get("code") or 0))

    def get(self, path: str, *, as_company: int | None = None, **params) -> dict:
        company = self.company_id if as_company is None else as_company
        url = self.base + quote(path, safe="/:") + ("?" + urlencode(params) if params else "")
        for fresh in (False, True):
            if fresh or not self._session:
                self._new_session()
            login = base64.b64encode(f"{company}:{self._session}".encode()).decode()
            try:
                return self._call(Request(url, headers={"Authorization": f"Basic {login}"}))
            except TripletexError as e:
                # A long load can outlive its session: one new one, then give up.
                if e.status != 401 or fresh:
                    raise
        raise AssertionError("unreachable")

    def list(self, path: str, fields: str, *, as_company: int | None = None, by_id: bool = True, **params) -> list[dict]:
        """Every page of a list. ``fullResultSize`` is not exact, so a short page is the end."""
        rows: list[dict] = []
        if by_id:
            params["sorting"] = "id"
        while True:
            values = self.get(path, as_company=as_company, **params, fields=fields, count=PAGE, **{"from": len(rows)}).get("values") or []
            rows += values
            if len(values) < PAGE:
                return rows
            if len(rows) >= MATCH_LIMIT:
                raise TripletexError(f"More than {MATCH_LIMIT} rows match", "too_large", 422, TOO_LARGE)

    def between(self, path: str, fields: str, names: tuple[str, str], start: date, end: date, **params) -> list[dict]:
        """Rows dated from ``start`` up to, not including, ``end``: a month at a time, halved while too large."""
        found: dict = {}
        todo = list(reversed(_months(start, end)))
        while todo:
            first, last = todo.pop()
            try:
                rows = self.list(path, fields, **params, **{names[0]: first.isoformat(), names[1]: last.isoformat()})
            except TripletexError as e:
                days = (last - first).days
                if e.code != TOO_LARGE or days < 2:
                    raise
                middle = first + timedelta(days=days // 2)
                todo += [(middle, last), (first, middle)]
                continue
            # By id: a row whose date is changed during the load can turn up in two months.
            found.update((r.get("id"), r) for r in rows)
        return list(found.values())

    # -- which company ------------------------------------------------------

    def company(self) -> dict:
        """``{"id", "name", "org_number"}`` of the company the token belongs to. Tripletex leaves
        out fields a user may not see, so a name or number can be None."""
        me = self.get("/token/session/>whoAmI", as_company=0,
                      fields="companyId,company(id,name,organizationNumber)").get("value") or {}
        found = me.get("company") or {}
        return _company(me.get("companyId") or found.get("id"), found)

    def clients(self) -> list[dict]:
        """The clients an accounting office's token opens, by name. Empty for any other company's token."""
        rows = self.list("/company/>withLoginAccess", "id,name,organizationNumber", as_company=0)
        return sorted((_company(r["id"], r) for r in rows if r.get("id")), key=lambda c: (c["name"] or "").lower())

    # -- what havn loads ----------------------------------------------------

    def check(self) -> None:
        """Raise unless the tokens can read everything the load needs."""
        today = datetime.now(timezone.utc).date()
        self.get("/token/session/>whoAmI", as_company=0)
        days = {"dateFrom": today.isoformat(), "dateTo": (today + timedelta(days=1)).isoformat()}
        try:
            # Tripletex leaves out rows a user may not see without saying so. This
            # endpoint refuses instead, unless the user can see every voucher.
            self.get("/ledger/postingByDate", **days, count=1)
        except TripletexError as e:
            if e.status not in (403, 422):
                raise
            raise TripletexError("This user cannot see every voucher in Tripletex, so totals would be too low",
                                 "not_all_vouchers", e.status, e.code) from None
        self.get("/customer", count=1, fields="id")
        self.get("/ledger/account", count=1, fields="id")
        self.get("/invoice", invoiceDateFrom=days["dateFrom"], invoiceDateTo=days["dateTo"], count=1, fields="id")

    def trial_balance(self, start: date, end: date) -> tuple[dict[tuple[date, str], Decimal], dict[str, str]]:
        """What Tripletex itself says each account changed by in each month, ``{(first day, account number): amount}``,
        and what the accounts are called."""
        out: dict[tuple[date, str], Decimal] = {}
        names: dict[str, str] = {}
        for first, last in _months(start, end):
            found = self.list(
                "/balanceSheet",
                "account(id,number,name),balanceChange",
                by_id=False,
                dateFrom=first.isoformat(),
                dateTo=last.isoformat(),
            )
            _need(found, "line of the trial balance", "account", "balanceChange")
            _need([r["account"] for r in found], "account in the trial balance", "number")
            for r in found:
                at = first, str(r["account"]["number"])
                names[at[1]] = r["account"].get("name")
                out[at] = out.get(at, Decimal(0)) + Decimal(str(r["balanceChange"]))
        return out, names

    def rows(self, table: str, start: date, end: date) -> list[tuple]:
        """The rows of one of :data:`TABLES`, in its column order."""
        return getattr(self, "_" + table.removeprefix("tripletex_"))(start, end)

    def every_column(self, name: str, start: date, end: date) -> list[tuple]:
        """The rows of a table with every column of :func:`havn.connectors.tripletex_tables.tables`."""
        table = every_table()[name]
        more, own = _OWN.get(name, ("", {}))
        fields = f"{table.fields},{more}" if more else table.fields
        found = [row for params in self._asked(table, start, end) for row in self._part(table, fields, params, start, end)]
        if name in _NEEDED:
            what, needed = _NEEDED[name]
            _need(found, what, *needed)
        if table.inside:
            pairs = [(line, row) for row in found for line in row.get(table.inside) or []]
        else:
            pairs = [(row, row) for row in found]
        if table.has_id:
            pairs = list({row.get("id"): (row, parent) for row, parent in pairs}.values())
        read = [own[c] if where == "=" else _reader(where, kind) for c, kind, where in table.columns]
        return [tuple(get(parent if where.startswith("^") else row) for get, (_, _, where) in zip(read, table.columns))
                for row, parent in pairs]

    def _asked(self, table, start: date, end: date) -> list[dict]:
        """What to ask with, besides the time: once, or once for each of what the list belongs to."""
        always = dict(table.always)
        if table.one_by_one:
            parameter, whose = table.one_by_one
            parent = next(t for t in every_table().values() if t.path == whose and not t.inside)
            ids = (r["id"] for params in self._asked(parent, start, end) for r in self._part(parent, "id", params, start, end))
            return [{**always, parameter: i} for i in dict.fromkeys(ids)]
        # The filter is off for some lists' inactive rows unless asked, and old rows point to them too.
        return [{**always, "isInactive": flag} for flag in ("false", "true")] if table.inactive else [always]

    def _part(self, table, fields: str, params: dict, start: date, end: date) -> list[dict]:
        if table.dates:
            return self.between(table.path, fields, table.dates, start, end, **params)
        if table.by_year:
            found, this = [], datetime.now(timezone.utc).year
            for year in range(start.year, this + 2):
                try:
                    found += self.list(table.path, fields, by_id=table.has_id, year=year, **params)
                except TripletexError as e:
                    if e.status != 422 or year <= this:
                        raise  # the year to come is refused until the company has opened it
            return found
        return self.list(table.path, fields, by_id=table.has_id, **params)

    def _customer(self, start: date, end: date) -> list[tuple]:
        fields = ("id,customerNumber,name,organizationNumber,email,phoneNumber,isPrivateIndividual,isInactive,"
                  "postalAddress(city)")
        # The filter is off for inactive customers unless asked, and old invoices belong to them too.
        found = {r.get("id"): r for flag in ("false", "true") for r in self.list("/customer", fields, isInactive=flag)}
        _need(found.values(), "customer", "id", "name")
        return [(r["id"], r.get("customerNumber"), r["name"], r.get("organizationNumber"), r.get("email"),
                 r.get("phoneNumber"), _of(r, "postalAddress", "city"), r.get("isPrivateIndividual"),
                 bool(r.get("isInactive"))) for r in found.values()]

    def _invoice(self, start: date, end: date) -> list[tuple]:
        fields = ("id,invoiceNumber,customer(id),invoiceDate,invoiceDueDate,isCreditNote,isHistorical,currency(code),"
                  "amount,amountCurrency,amountExcludingVat,amountCurrencyOutstanding,postings(date,amount,type)")
        found = self.between("/invoice", fields, ("invoiceDateFrom", "invoiceDateTo"), start, end)
        _need(found, "invoice", "id", "invoiceDate", "isCreditNote", "amount", "amountCurrency", "amountExcludingVat",
              "amountCurrencyOutstanding")
        return [(r["id"], r.get("invoiceNumber"), _of(r, "customer", "id"), r["invoiceDate"], r.get("invoiceDueDate"),
                 r["isCreditNote"], bool(r.get("isHistorical")), _of(r, "currency", "code"), r["amount"],
                 r["amountCurrency"], r["amountExcludingVat"], r["amountCurrencyOutstanding"], *_paid(r)) for r in found]

    def _ledger_account(self, start: date, end: date) -> list[tuple]:
        found = self.list("/ledger/account", "id,number,name,type,isInactive")
        _need(found, "ledger account", "id", "number")
        return [(r["id"], r["number"], r.get("name"), r.get("type"), bool(r.get("isInactive"))) for r in found]

    def _ledger_posting(self, start: date, end: date) -> list[tuple]:
        fields = "id,date,voucher(id,number,year),account(id,number),customer(id),amount,description,invoiceNumber"
        found = self.between("/ledger/posting", fields, ("dateFrom", "dateTo"), start, end)
        _need(found, "ledger posting", "id", "date", "account", "amount")
        return [(r["id"], r["date"], _of(r, "voucher", "id"), _of(r, "voucher", "number"), _of(r, "voucher", "year"),
                 _of(r, "account", "id"), _of(r, "account", "number"), _of(r, "customer", "id"), r["amount"],
                 r.get("description"), str(r.get("invoiceNumber") or "").strip() or None) for r in found]


def _company(company_id, found: dict) -> dict:
    return {"id": str(company_id or ""), "name": (found.get("name") or "").strip() or None,
            "org_number": (found.get("organizationNumber") or "").replace(" ", "") or None}


def _paid(invoice: dict) -> tuple[str | None, str | None]:
    """The day the last money came in for an invoice, and the day it was paid in full.

    On its account in the ledger an invoice has its own posting, one for each payment, and that of the credit note
    if it was credited. A credit note is not a payment, and an invoice that was only credited has never been paid.
    """
    days = [p["date"] for p in invoice.get("postings") or []
            if p.get("type") != "OUTGOING_INVOICE_CUSTOMER_POSTING" and p.get("date") and (p.get("amount") or 0) * (invoice["amount"] or 0) < 0]
    last = max(days, default=None)
    return last, last if not invoice["amountCurrencyOutstanding"] else None


def _reader(where: str, kind: str):
    """What takes a column's value out of a row: ``customer.id``, or ``orders[].id`` for the ids of several, with commas."""
    steps = where.removeprefix("^").split(".")

    def read(value):
        for step in steps:
            if step.endswith("[]"):
                value = [v for v in value.get(step[:-2]) or [] if v] if isinstance(value, dict) else []
            elif isinstance(value, list):
                value = [v.get(step) for v in value]
            else:
                value = value.get(step) if isinstance(value, dict) else None
        if isinstance(value, list):
            simple = not any(isinstance(v, (dict, list)) for v in value)
            value = ", ".join(str(v) for v in value if v is not None) if simple else json.dumps(value, ensure_ascii=False, default=str)
        elif isinstance(value, dict):
            value = json.dumps(value, ensure_ascii=False, default=str)
        return None if value == "" else value

    return read


def _of(row: dict, ref: str, field: str):
    return (row.get(ref) or {}).get(field)


def _need(rows, what: str, *fields: str) -> None:
    """Tripletex leaves out fields the user may not see. A sum over the rest would be wrong and look right."""
    for row in rows:
        for field in fields:
            if row.get(field) is None:
                raise TripletexError(f"Tripletex left out {field} on a {what}. The user behind the token may lack access to it",
                                     "forbidden")


def _seconds(value) -> float:
    try:
        return max(float(value), 0)
    except (TypeError, ValueError):
        return 0


def _months(start: date, end: date) -> list[tuple[date, date]]:
    out = []
    while start < end:
        following = (start.replace(day=1) + timedelta(days=32)).replace(day=1)
        out.append((start, min(following, end)))
        start = following
    return out


def fill(db, table: str, rows: list[tuple]) -> None:
    """Insert ``rows`` a few hundred at a time; one statement per row takes minutes for a ledger."""
    for first in range(0, len(rows), 500):
        chunk = rows[first:first + 500]
        marks = "(" + ", ".join("?" for _ in chunk[0]) + ")"
        db.execute(f"INSERT INTO {table} VALUES " + ", ".join([marks] * len(chunk)), [v for r in chunk for v in r])
    print(f"Loaded {len(rows)} rows into {table}")


def load(db, tables: list[str], schema: str, client: Tripletex, start: date, *,
         recent_months: int = 3, everything_every_days: int = 7, every_column: bool = False) -> None:
    """Bring ``tables`` in ``schema`` up to date with everything dated from ``start``.

    Tripletex does not say what has changed in the ledger. So the last months
    are fetched again each time, with every older month that has an unpaid
    invoice, and all of it once a week, which finds what somebody has corrected
    further back. All of it is also fetched when the table, the company or the
    start date is another than last time, and when something that was there has
    gone or got another date.

    Everything is fetched before anything is written, so a load that fails
    leaves the last one in place. A table that Tripletex refuses, since the
    company does not pay for the module or the user may not see it, does not
    stop the others. One that has been loaded before is an error at the end.

    Last, the ledger is held against the trial balance in Tripletex, which
    finds a correction further back in the same load.

    ``every_column`` is False in scripts from before havn offered them all:
    their tables keep the columns they were made with.
    """
    try:
        positions = position_store()
    except PermissionError:
        # Whoever runs this may not see how far the last load came.
        positions = None
    today = datetime.now(timezone.utc).date()
    end = today + timedelta(days=1)
    recent = _months_back(today, recent_months)
    whose = f"{client.base}|{client.company()['id']}|{client.company_id}|{start.isoformat()}" if positions else ""

    shapes = {name: [(c, t) for c, t, _ in every_table()[name].columns] if every_column or name not in TABLES else TABLES[name] for name in tables}
    fetched, refused = {}, {}
    for name in tables:
        kept = [c for c, _ in shapes[name] if c.lower() not in left_out(db, name) - {"id", DATED.get(name)}]
        read = client.rows if shapes[name] is TABLES.get(name) else client.every_column
        target, spans, last_full = f"{schema}.{name}", None, today
        if positions and name in DATED and list(columns_of(db, schema, name)) == kept:
            full, _, same = (positions.get_watermark(db, "tripletex", target) or "").partition(" ")
            if same == whose and 0 <= (today - date.fromisoformat(full)).days < everything_every_days and recent > start:
                last_full, spans = date.fromisoformat(full), _to_refresh(db, target, name, start, recent, end)
        rows = None
        try:
            if spans is not None:
                rows = [row for first, last in spans for row in read(name, first, last)]
                if _ids_between(db, target, DATED[name], spans) - {row[0] for row in rows}:
                    rows, last_full = None, today
            if rows is None:
                spans, rows = None, read(name, start, end)
        except TripletexError as e:
            if name in TABLES or (e.status not in (403, 404, 422) and e.reason != "unreadable"):
                raise
            refused[name] = str(e)
            continue
        fetched[name] = (spans, rows, last_full)

    db.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    with transaction(db):
        for name, (spans, rows, last_full) in fetched.items():
            target, away = f"{schema}.{name}", left_out(db, name) - {"id", DATED.get(name)}
            kept = [i for i, (c, _) in enumerate(shapes[name]) if c.lower() not in away]
            if len(kept) < len(shapes[name]):
                rows = [tuple(row[i] for i in kept) for row in rows]
            if spans is None:
                db.execute(f"CREATE OR REPLACE TABLE {target} ({', '.join(_made(*shapes[name][i], [row[at] for row in rows]) for at, i in enumerate(kept))})")
            else:
                _make_room(db, target, DATED[name], spans, rows)
            fill(db, target, rows)
            if positions and name in DATED:
                positions.update_watermark(db, "tripletex", target, "recent_months",
                                           f"{last_full.isoformat()} {whose}", rows_synced=len(rows))
    if positions and _LEDGER in fetched:
        _compare_ledger(db, schema, client, start, end, shapes[_LEDGER])
    for name, why in refused.items():
        print(f"Not loaded: {name}. {why}")
    stale = [name for name in refused if columns_of(db, schema, name)]
    if stale:
        raise TripletexError(f"Tripletex no longer gives {', '.join(stale)}. {refused[stale[0]]}", "forbidden")


def _make_room(db, target: str, day: str, spans: list[tuple[date, date]], rows: list[tuple]) -> None:
    """Take out what ``rows``, everything Tripletex has in ``spans``, will replace.

    A row that has got another date is found by its id.
    """
    for first, last in spans:
        db.execute(f"DELETE FROM {target} WHERE {day} >= ? AND {day} < ?", [first, last])
    ids = [row[0] for row in rows]
    for at in range(0, len(ids), 500):
        some = ids[at:at + 500]
        db.execute(f"DELETE FROM {target} WHERE id IN ({', '.join('?' for _ in some)})", some)


def _compare_ledger(db, schema: str, client: Tripletex, start: date, end: date, shape: list[tuple]) -> None:
    """Hold the ledger, with the columns of ``shape`` that are kept, against the trial balance."""
    away = left_out(db, _LEDGER) - {"id", DATED[_LEDGER]}
    kept = [i for i, (c, _) in enumerate(shape) if c.lower() not in away]
    all_of = client.rows if shape is TABLES[_LEDGER] else client.every_column

    def read(first: date, last: date) -> list[tuple]:
        return [tuple(row[i] for i in kept) for row in all_of(_LEDGER, first, last)]

    try:
        _hold_against_trial_balance(db, f"{schema}.{_LEDGER}", client, start, end, read, {shape[i][0] for i in kept})
    except Exception as e:  # noqa: BLE001 - the rows are in, and whoever runs this may not write a comparison down
        print(f"Not held against the trial balance in Tripletex ({type(e).__name__})")


def _hold_against_trial_balance(
    db, target: str, client: Tripletex, start: date, end: date, read, columns: set[str]
) -> None:
    """Compare every account in every month with the trial balance in Tripletex, and keep what was found.

    A month that differs is fetched once more: somebody has corrected it, or posted while it was being loaded. One that
    differed by the same the last time is not, since that did not help then.
    """
    # Not at the top: it loads DuckDB, which a sealed script may not.
    from havn.engine import control_totals

    if not columns.issuperset(_ADDED):
        return  # the script leaves out what it would be compared by
    of, stated, problem = control_totals.Added(target, *_ADDED), None, None
    names: dict[str, str] = {}
    try:
        stated, names = client.trial_balance(start, end)
        apart = control_totals.apart(stated, control_totals.loaded(db, of, start, end))
        known = control_totals.known_differences(db, target)
        again = sorted(
            {max(month, start) for (month, account), by in apart.items() if known.get((month, account)) != by}
        )
        spans = [(first, last) for first, last in _months(start, end) if first in again]
        if spans:
            rows = [row for first, last in spans for row in read(first, last)]
            for first, last in spans:
                now, called = client.trial_balance(first, last)
                stated, names = {at: v for at, v in stated.items() if at[0] != first} | now, names | called
            with transaction(db):
                _make_room(db, target, DATED[_LEDGER], spans, rows)
                fill(db, target, rows)
    except TripletexError as e:
        stated, problem = None, e.reason
        print(f"Not held against the trial balance in Tripletex. {e}")
    with transaction(db):
        control_totals.keep(db, of, "Tripletex", start, end, stated, names, problem)
    if stated is None:
        return
    left = control_totals.apart(stated, control_totals.loaded(db, of, start, end))
    accounts = {account for _, account in stated} | {account for _, account in left}
    print(
        f"Differs from the trial balance in Tripletex on {len({a for _, a in left})} of {len(accounts)} accounts"
        if left
        else f"Agrees with the trial balance in Tripletex on all {len(accounts)} accounts"
    )


def _made(column: str, kind: str, values: list) -> str:
    """A column as a table is made with it. One that is said to hold days, and holds something else, is text."""
    if kind == "DATE" and any(v is not None and not _A_DAY.match(str(v)) for v in values):
        kind = "VARCHAR"
    return f'"{column}" {kind}'


def _months_back(day: date, months: int) -> date:
    at = day.year * 12 + day.month - 1 - months
    return date(at // 12, at % 12 + 1, 1)


def _to_refresh(db, target: str, name: str, start: date, recent: date, end: date) -> list[tuple[date, date]]:
    """The stretches of time to fetch again: what is recent, and the months with an unpaid invoice."""
    spans = [(recent, end)]
    if name == "tripletex_invoice":
        unpaid = db.execute(
            f"SELECT DISTINCT year(invoice_date), month(invoice_date) FROM {target} "
            "WHERE amount_currency_outstanding <> 0 AND invoice_date >= ? AND invoice_date < ?", [start, recent]
        ).fetchall()
        for year, month in sorted(unpaid):
            first = date(year, month, 1)
            spans.append((max(first, start), _months_back(first, -1)))
    return spans


def _ids_between(db, target: str, column: str, spans: list[tuple[date, date]]) -> set:
    found = set()
    for first, last in spans:
        found |= {r[0] for r in db.execute(
            f"SELECT id FROM {target} WHERE {column} >= ? AND {column} < ?", [first, last]).fetchall()}
    return found

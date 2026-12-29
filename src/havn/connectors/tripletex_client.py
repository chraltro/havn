"""Reads customers, invoices and the general ledger from the Tripletex API.

Written from Tripletex's OpenAPI document, version 2.75.25. Only GET is sent,
apart from the one POST that creates a session.

A connection's ingest script calls :func:`load`. Scripts made by an older havn
carry a copy of this file instead, and get no corrections from here.
"""

from __future__ import annotations

import base64
import json
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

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
    ],
    "tripletex_ledger_account": [
        ("id", "BIGINT"), ("number", "INTEGER"), ("name", "VARCHAR"), ("type", "VARCHAR"), ("is_inactive", "BOOLEAN"),
    ],
    "tripletex_ledger_posting": [
        ("id", "BIGINT"), ("date", "DATE"), ("voucher_id", "BIGINT"), ("voucher_number", "INTEGER"),
        ("voucher_year", "INTEGER"), ("account_id", "BIGINT"), ("account_number", "INTEGER"),
        ("customer_id", "BIGINT"), ("amount", "DECIMAL(18,2)"), ("description", "VARCHAR"),
    ],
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
            except (URLError, TimeoutError, ConnectionError, ValueError) as e:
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

    def list(self, path: str, fields: str, *, as_company: int | None = None, **params) -> list[dict]:
        """Every page of a list. ``fullResultSize`` is not exact, so a short page is the end."""
        rows: list[dict] = []
        while True:
            values = self.get(path, as_company=as_company, **params, fields=fields, sorting="id", count=PAGE, **{"from": len(rows)}).get("values") or []
            rows += values
            if len(values) < PAGE:
                return rows
            if len(rows) >= MATCH_LIMIT:
                raise TripletexError(f"More than {MATCH_LIMIT} rows match", "too_large", 422, TOO_LARGE)

    def between(self, path: str, fields: str, names: tuple[str, str], start: date, end: date) -> list[dict]:
        """Rows dated from ``start`` up to, not including, ``end``: a month at a time, halved while too large."""
        found: dict = {}
        todo = list(reversed(_months(start, end)))
        while todo:
            first, last = todo.pop()
            try:
                rows = self.list(path, fields, **{names[0]: first.isoformat(), names[1]: last.isoformat()})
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

    def rows(self, table: str, start: date, end: date) -> list[tuple]:
        """The rows of one of :data:`TABLES`, in its column order."""
        return getattr(self, "_" + table.removeprefix("tripletex_"))(start, end)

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
                  "amount,amountCurrency,amountExcludingVat,amountCurrencyOutstanding")
        found = self.between("/invoice", fields, ("invoiceDateFrom", "invoiceDateTo"), start, end)
        _need(found, "invoice", "id", "invoiceDate", "isCreditNote", "amount", "amountCurrency", "amountExcludingVat",
              "amountCurrencyOutstanding")
        return [(r["id"], r.get("invoiceNumber"), _of(r, "customer", "id"), r["invoiceDate"], r.get("invoiceDueDate"),
                 r["isCreditNote"], bool(r.get("isHistorical")), _of(r, "currency", "code"), r["amount"],
                 r["amountCurrency"], r["amountExcludingVat"], r["amountCurrencyOutstanding"]) for r in found]

    def _ledger_account(self, start: date, end: date) -> list[tuple]:
        found = self.list("/ledger/account", "id,number,name,type,isInactive")
        _need(found, "ledger account", "id", "number")
        return [(r["id"], r["number"], r.get("name"), r.get("type"), bool(r.get("isInactive"))) for r in found]

    def _ledger_posting(self, start: date, end: date) -> list[tuple]:
        fields = "id,date,voucher(id,number,year),account(id,number),customer(id),amount,description"
        found = self.between("/ledger/posting", fields, ("dateFrom", "dateTo"), start, end)
        _need(found, "ledger posting", "id", "date", "account", "amount")
        return [(r["id"], r["date"], _of(r, "voucher", "id"), _of(r, "voucher", "number"), _of(r, "voucher", "year"),
                 _of(r, "account", "id"), _of(r, "account", "number"), _of(r, "customer", "id"), r["amount"],
                 r.get("description")) for r in found]


def _company(company_id, found: dict) -> dict:
    return {"id": str(company_id or ""), "name": (found.get("name") or "").strip() or None,
            "org_number": (found.get("organizationNumber") or "").replace(" ", "") or None}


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
         recent_months: int = 3, everything_every_days: int = 7) -> None:
    """Bring ``tables`` in ``schema`` up to date with everything dated from ``start``.

    Tripletex does not say what has changed in the ledger. So the last months
    are fetched again each time, with every older month that has an unpaid
    invoice, and all of it once a week, which finds what somebody has corrected
    further back. All of it is also fetched when the table, the company or the
    start date is another than last time, and when something that was there has
    gone or got another date.

    Everything is fetched before anything is written, so a load that fails
    leaves the last one in place.
    """
    from havn.connectors.loading import _positions, _transaction, columns_of

    try:
        positions = _positions()
    except PermissionError:
        # Whoever runs this may not see how far the last load came.
        positions = None
    today = datetime.now(timezone.utc).date()
    end = today + timedelta(days=1)
    recent = _months_back(today, recent_months)
    whose = f"{client.base}|{client.company()['id']}|{client.company_id}|{start.isoformat()}" if positions else ""

    fetched = {}
    for name in tables:
        target, spans, last_full = f"{schema}.{name}", None, today
        if positions and name in DATED and list(columns_of(db, schema, name)) == [c for c, _ in TABLES[name]]:
            full, _, same = (positions.get_watermark(db, "tripletex", target) or "").partition(" ")
            if same == whose and 0 <= (today - date.fromisoformat(full)).days < everything_every_days and recent > start:
                last_full, spans = date.fromisoformat(full), _to_refresh(db, target, name, start, recent, end)
        rows = None
        if spans is not None:
            rows = [row for first, last in spans for row in client.rows(name, first, last)]
            if _ids_between(db, target, DATED[name], spans) - {row[0] for row in rows}:
                rows, last_full = None, today
        if rows is None:
            spans, rows = None, client.rows(name, start, end)
        fetched[name] = (spans, rows, last_full)

    db.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    with _transaction(db):
        for name, (spans, rows, last_full) in fetched.items():
            target = f"{schema}.{name}"
            if spans is None:
                db.execute(f"CREATE OR REPLACE TABLE {target} ({', '.join(f'{c} {t}' for c, t in TABLES[name])})")
            else:
                for first, last in spans:
                    db.execute(f"DELETE FROM {target} WHERE {DATED[name]} >= ? AND {DATED[name]} < ?", [first, last])
                ids = [row[0] for row in rows]
                for at in range(0, len(ids), 500):
                    some = ids[at:at + 500]
                    db.execute(f"DELETE FROM {target} WHERE id IN ({', '.join('?' for _ in some)})", some)
            fill(db, target, rows)
            if positions and name in DATED:
                positions.update_watermark(db, "tripletex", target, "recent_months",
                                           f"{last_full.isoformat()} {whose}", rows_synced=len(rows))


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

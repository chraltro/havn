"""What was owed, or stood on an account, on a day that is past.

The accounting system says what is unpaid today. An answer without a period, such as what each customer owes, is
calculated from that, and a report for October would show what is owed in December. So while :func:`on` holds, the
tables behind such an answer are read as the books stood at the end of a day: the general ledger up to that day, and
each invoice with what was left of it then, worked out from the postings on the receivables accounts. It is put on
a query after every mask and row policy (:func:`holder`), and nothing in the warehouse changes.

Two ways of counting a payment are both in use, and which one holds is a rule of the company (``payments`` in
:mod:`.house`). ``"invoice"`` counts it against the invoice it was posted on, as the accounting system does itself, and
a credit note against the invoice it credits. ``"oldest"`` counts it against the oldest invoice the customer has. Only
what is overdue differs: what a customer owes altogether is the same. Where the second way is chosen it holds for what
is owed today too.
"""

from __future__ import annotations

import datetime as _dt
import logging
import re
import secrets
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

from havn.engine.ai.spec import spec_of
from havn.engine.governance.python_host import warehouse_path
from havn.engine.utils import quote_text
from havn.engine.wizard import house
from havn.engine.wizard.numbers.figures import say_period
from havn.engine.wizard.plans import fixed_dates
from havn.engine.wizard.plans.plan import table_refs

logger = logging.getLogger("havn.wizard.as_it_stood")

INVOICES, LEDGER = "bronze.acc_invoice", "bronze.acc_ledger_posting"
_DAY_OF = {INVOICES: "invoice_date", LEDGER: "posting_date"}
WAYS = ("invoice", "oldest")
#: The accounts for what customers owe, in the Norwegian standard chart.
_OWED = "account_number BETWEEN 1500 AND 1529 AND customer_id IS NOT NULL"

#: Where the invoices of a day, and the text of a model, go in a query. They are put in when the rest is done, and
#: nobody who writes a query can know the names.
_INVOICES_HERE = f"invoices_as_they_stood_{secrets.token_hex(16)}"
_TEXT_HERE = f"text_goes_here_{secrets.token_hex(16)}"

_at: ContextVar[tuple[Path, _dt.date, dict] | None] = ContextVar("as_it_stood", default=None)
#: What has been read and worked out of the books for each day, while :func:`one_page` holds.
_page: ContextVar[dict[tuple[Path, _dt.date], dict] | None] = ContextVar("as_it_stood_on_a_page", default=None)


def read_books(conn, sql: str, params: list | None = None) -> list[tuple]:
    """The ledger and the invoices as they stood on a day, read as the system: totals to hold against each other,
    never shown as they are."""
    return conn.execute(sql, params or []).fetchall()


class Rewritten:
    """A connection that sends every statement through ``change`` first."""

    def __init__(self, conn, change: Callable[[str], str]) -> None:
        self._conn, self._change = conn, change

    def execute(self, sql: str, *params: Any):
        return self._conn.execute(self._change(sql), *params)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conn, name)


@contextmanager
def on(project_dir: Path | None, day: _dt.date | None) -> Iterator[None]:
    """Everything the simple view reads in here is as it stood at the end of ``day``. None changes nothing."""
    page = _page.get()
    kept = {} if page is None or not (day and project_dir) else page.setdefault((Path(project_dir), day), {})
    token = _at.set((Path(project_dir), day, kept) if day and project_dir else _at.get())
    try:
        yield
    finally:
        _at.reset(token)


@contextmanager
def one_page() -> Iterator[None]:
    """What is read on one connection for one page reads the books once for each day, not once for each number."""
    token = _page.set({} if _page.get() is None else _page.get())
    try:
        yield
    finally:
        _page.reset(token)


def day_now() -> _dt.date | None:
    """The day :func:`on` holds for."""
    held = _at.get()
    return held[1] if held else None


# ---------------------------------------------------------------------------
# The calculation behind a table, down to the books
# ---------------------------------------------------------------------------

_models_lock = threading.Lock()
_models: dict[Path, tuple[tuple, dict[str, str]]] = {}


def model_queries(project_dir: Path) -> dict[str, str]:
    """``{relation: SQL}`` of the project's own models, read again when a file changed."""
    from havn.engine.transform.discovery import discover_all_models

    folder = project_dir / "transform"
    files = sorted((str(f), f.stat().st_mtime_ns) for f in folder.rglob("*.sql")) if folder.is_dir() else []
    with _models_lock:
        held = _models.get(project_dir)
        if held and held[0] == tuple(files):
            return held[1]
    try:
        found = {m.full_name.lower(): m.query for m in discover_all_models(project_dir) if not getattr(m, "is_python", False)}
    except Exception:  # noqa: BLE001 - a project that does not parse is told about elsewhere
        logger.info("The models could not be read", exc_info=True)
        found = {}
    with _models_lock:
        _models[project_dir] = (tuple(files), found)
    return found


def parsed_sql(sql: str):
    return sqlglot.parse_one(sql.strip().rstrip(";"), read="duckdb")


@lru_cache(maxsize=1024)
def _tables(sql: str) -> frozenset[str]:
    return frozenset(t.lower() for t in table_refs(sql)[0])


def _books(relations: set[str], queries: dict[str, str]) -> tuple[set[str], set[str]]:
    """``(the tables of the books under relations, every model on the way down to them)``."""
    found: set[str] = set()
    seen: set[str] = set()
    queue = list(relations)
    while queue:
        name = queue.pop()
        if name in _DAY_OF:
            found.add(name)
        elif name in queries and name not in seen and name.split(".")[0] not in ("landing", "bronze"):
            seen.add(name)
            try:
                queue += _tables(queries[name])
            except Exception:  # noqa: BLE001 - what cannot be parsed is not followed
                return set(), seen
    return found, seen


def raw_tables(project_dir: Path, answer: dict) -> set[str]:
    """The tables from a source that the answer is made from, down through the project's models."""
    return calculation(project_dir, answer)[0]


def calculation(project_dir: Path, answer: dict) -> tuple[set[str], set[str]]:
    """``(the tables from a source, the models on the way down to them)`` that the answer is made from."""
    queries = model_queries(Path(project_dir))
    found: set[str] = set()
    seen: set[str] = set()
    queue = list(_read_from(answer))
    while queue:
        name = queue.pop()
        if name in queries and name not in seen and name.split(".")[0] not in ("landing", "bronze"):
            seen.add(name)
            queue += _tables(queries[name])
        elif name.split(".")[0] in ("landing", "bronze"):
            found.add(name)
    return found, seen


def _outstanding(sql: str) -> bool:
    return "amount_outstanding" in sql.lower()


def _read_from(answer: dict) -> set[str]:
    return {str(m).lower() for m in answer.get("models") or []}


def follows(conn, project_dir: Path | None, answer: dict) -> bool:
    """Whether the answer can be taken at another day than today.

    It can when all it counts comes from the books, and it has no date of its own: not in its name and not in its SQL.
    """
    if project_dir is None or spec_of(answer).grain or not _read_from(answer):
        return False
    if fixed_dates.names_a_time(*fixed_dates.asked_in(answer)):
        return False
    queries = model_queries(Path(project_dir))
    try:
        books, between = _books(_read_from(answer), queries)
        if not books or any(fixed_dates.years_in(queries[m]) for m in between):
            return False
        others = {t for m in between for t in _tables(queries[m])} - between - books
        # A register of customers or accounts has no day. A shop's orders have, and they are not in the books.
        if any(t.split(".")[0] in ("bronze", "landing") and not t.split(".")[-1].startswith("acc_") for t in others):
            return False
        return INVOICES not in books or not any(_outstanding(queries[m]) for m in between) or holds(conn)
    except Exception:  # noqa: BLE001 - then it is shown as it stands today, with that day
        logger.info("Answer %s cannot be taken at another day", answer.get("slug"), exc_info=True)
        return False


def owes(project_dir: Path | None, answer: dict) -> bool:
    """Whether the answer counts what is unpaid on each invoice, so that the company's rule is about it."""
    if project_dir is None:
        return False
    try:
        queries = model_queries(Path(project_dir))
        books, between = _books(_read_from(answer), queries)
        return INVOICES in books and any(_outstanding(queries[m]) for m in between)
    except Exception:  # noqa: BLE001 - nothing is said about a rule then
        return False


# ---------------------------------------------------------------------------
# The books on a day
# ---------------------------------------------------------------------------


def holds(conn) -> bool:
    """Whether the ledger and the invoices say the same about what each customer owes today, so that the ledger can
    tell what they owed before."""
    held = _at.get()
    if held and "holds" in held[2]:
        return held[2]["holds"]
    try:
        ((apart,),) = read_books(
            conn,
            f"WITH a AS (SELECT customer_id, SUM(amount) AS v FROM {LEDGER} WHERE {_OWED} GROUP BY 1), "
            f"b AS (SELECT customer_id, SUM(amount_outstanding) AS v FROM {INVOICES} GROUP BY 1) "
            "SELECT COUNT(*) FROM a FULL JOIN b USING (customer_id) "
            "WHERE abs(coalesce(a.v, 0) - coalesce(b.v, 0)) >= 0.01")
        ((some,),) = read_books(conn, f"SELECT COUNT(*) FROM {LEDGER} WHERE {_OWED}")
    except Exception:  # noqa: BLE001 - no ledger, or one of another shape
        return False
    found = apart == 0 and some > 0
    if held:
        held[2]["holds"] = found
    return found


def owed(conn, day: _dt.date) -> tuple[Any, Any]:
    """What is unpaid on all the invoices at the end of ``day``, as answers count it, and the balance of the ledger."""
    way = way_of((_at.get() or (None,))[0])
    ((left,),) = read_books(conn, f"SELECT SUM(amount_outstanding) FROM ({_invoices_on(conn, day, way)}) AS i")
    ((right,),) = read_books(conn, f"SELECT SUM(amount) FROM {LEDGER} WHERE {_OWED} AND posting_date <= ?", [day])
    return left, right


_BY_INVOICE = """
owed AS (
    SELECT p.posting_id, p.customer_id, p.posting_date, p.amount, i.invoice_id
    FROM (SELECT * FROM {ledger} WHERE {owed}) AS p
    LEFT JOIN {invoices} AS i ON i.customer_id = p.customer_id AND i.invoice_date <= p.posting_date
        AND list_contains(regexp_extract_all(p.description, '[0-9]+'), i.invoice_number)
    QUALIFY row_number() OVER (PARTITION BY p.posting_id ORDER BY i.invoice_date DESC NULLS LAST, i.invoice_id) = 1
),
posted AS (
    SELECT invoice_id, SUM(amount) AS now, SUM(amount) FILTER (WHERE posting_date <= {day}) AS then
    FROM owed WHERE invoice_id IS NOT NULL GROUP BY 1
),
settled AS (
    SELECT i.invoice_id, i.customer_id, i.invoice_date, coalesce(p.now, 0) - i.amount_outstanding AS other_way
    FROM {invoices} AS i LEFT JOIN posted AS p USING (invoice_id)
),
credited AS (
    SELECT c.invoice_id AS credit, b.invoice_id AS bill, b.other_way AS amount
    FROM settled AS c
    JOIN settled AS b ON b.customer_id = c.customer_id AND b.other_way = -c.other_way AND b.invoice_date <= c.invoice_date
    WHERE c.other_way < 0 AND c.invoice_date <= {day}
    QUALIFY row_number() OVER (PARTITION BY c.invoice_id ORDER BY b.invoice_date DESC, b.invoice_id) = 1
),
moved AS (
    SELECT credit AS invoice_id, amount FROM credited
    UNION ALL SELECT bill, -amount FROM credited
),
open AS (
    SELECT i.invoice_id, coalesce(MAX(p.then), 0) + coalesce(SUM(m.amount), 0) AS amount
    FROM {invoices} AS i
    LEFT JOIN posted AS p USING (invoice_id)
    LEFT JOIN moved AS m USING (invoice_id)
    GROUP BY 1
),
rest AS (
    SELECT customer_id, SUM(amount) AS amount, MIN(posting_date) AS since, MIN(posting_date) AS due
    FROM owed WHERE invoice_id IS NULL AND posting_date <= {day} GROUP BY 1
)"""

_BY_AGE = """
owes AS (
    SELECT customer_id, SUM(amount) AS amount, MIN(posting_date) AS since
    FROM {ledger} WHERE {owed} AND posting_date <= {day} GROUP BY 1
),
bills AS (
    SELECT i.invoice_id, i.customer_id, i.amount_inc_vat AS amount, o.amount - (SUM(i.amount_inc_vat) OVER (
        PARTITION BY i.customer_id ORDER BY i.invoice_date DESC, i.invoice_id DESC ROWS UNBOUNDED PRECEDING) - i.amount_inc_vat) AS left_for_it
    FROM {invoices} AS i JOIN owes AS o USING (customer_id)
    WHERE i.amount_inc_vat > 0 AND i.invoice_date <= {day}
),
open AS (SELECT invoice_id, customer_id, greatest(0, least(amount, left_for_it)) AS amount FROM bills),
rest AS (
    SELECT o.customer_id, o.amount - coalesce(SUM(b.amount), 0) AS amount, o.since,
        CASE WHEN o.amount > 0 THEN o.since END AS due
    FROM owes AS o LEFT JOIN open AS b USING (customer_id) GROUP BY o.customer_id, o.amount, o.since
)"""


def _unpaid(conn, day: _dt.date, way: str) -> tuple[list, list]:
    """``([(invoice, unpaid)], [(customer, since, due, amount)])`` at the end of ``day``, read once for everything :func:`on` holds for."""
    held = _at.get()
    kept, key = held[2] if held else {}, (day, way)
    if key not in kept:
        counted = (_BY_AGE if way == "oldest" else _BY_INVOICE).format(ledger=LEDGER, invoices=INVOICES, owed=_OWED, day=f"DATE '{day}'")
        cast = "CAST(amount AS DECIMAL(18, 2))"
        kept[key] = (
            read_books(conn, f"WITH {counted.strip()} "
                       f"SELECT CAST(invoice_id AS VARCHAR), {cast} FROM open WHERE {cast} <> 0"),
            read_books(conn, f"WITH {counted.strip()} "
                       f"SELECT CAST(customer_id AS VARCHAR), since, due, {cast} FROM rest WHERE {cast} <> 0"))
    return kept[key]


def _text(value: Any) -> str:
    return "NULL" if value is None else quote_text(value)


def _invoices_on(conn, day: _dt.date, way: str, invoices: str = INVOICES) -> str:
    """The invoices up to ``day``, each with what was unpaid of it at the end of that day. What a customer owes beyond
    his invoices, and what he has paid without saying for which, is a row without a number."""
    unpaid, rest = _unpaid(conn, day, way)
    held = ", ".join(f"({_text(i)}, {v})" for i, v in unpaid) or "(NULL, 0)"
    sql = (f"SELECT i.* REPLACE (CAST(coalesce(o.amount, 0) AS DECIMAL(18, 2)) AS amount_outstanding) FROM {invoices} AS i "
           f"LEFT JOIN (VALUES {held}) AS o (invoice, amount) ON o.invoice = i.invoice_id WHERE i.invoice_date <= DATE '{day}'")
    if rest:
        rows = ", ".join(f"({_text(f'rest-{c}')}, {_text(c)}, CAST({_text(since)} AS DATE), CAST({_text(due)} AS DATE), CAST({v} AS DECIMAL(18, 2)))"
                         for c, since, due, v in rest)
        sql += f" UNION ALL BY NAME SELECT * FROM (VALUES {rows}) AS r (invoice_id, customer_id, invoice_date, due_date, amount_outstanding)"
    return sql


def _known_on(conn, day: _dt.date) -> str:
    """The invoices as a query, without the payments that came after ``day``. A source need not say when one was paid."""
    held = _at.get()
    kept = held[2] if held else {}
    if "paid_date" not in kept:
        kept["paid_date"] = any(r[0].lower() == "paid_date" for r in read_books(conn, f"DESCRIBE {INVOICES}"))
    if not kept["paid_date"]:
        return INVOICES
    return f"(SELECT * REPLACE (CASE WHEN paid_date <= DATE '{day}' THEN paid_date END AS paid_date) FROM {INVOICES})"


def _say_the_day(tree, day: _dt.date) -> None:
    """The newest date in the books, and today, are ``day`` in ``tree``."""
    said = exp.cast(exp.Literal.string(day.isoformat()), "date")
    for newest in list(tree.find_all(exp.Max)):
        select = newest.find_ancestor(exp.Select)
        of = select.args.get("from") or select.args.get("from_") if select else None
        if of is not None and isinstance(of.this, exp.Table) and isinstance(newest.this, exp.Column) \
                and _DAY_OF.get(f"{of.this.db}.{of.this.name}".lower()) == newest.this.name.lower():
            newest.set("this", said.copy())
    for today in list(tree.find_all(exp.CurrentDate)):
        today.replace(said.copy())


def _on_a_day(sql: str, queries: dict[str, str], day: _dt.date, past: bool, done: dict[str, str | None]) -> str | None:
    """``sql`` with what stood at the end of ``day`` in the place of the tables that come from the books, or None when
    it reads none of them. The invoices are named :data:`_INVOICES_HERE`.

    Without ``past`` it is today, and only the invoices change: what is unpaid of each, the way the company counts it.
    Each model is done once, kept in ``done``, and put in as text: a tree of all of them is slow to copy and to write.
    """
    tree = parsed_sql(sql)
    if past:
        _say_the_day(tree, day)
    put: list[str] = []
    for table in list(tree.find_all(exp.Table)):
        name = f"{table.db}.{table.name}".lower()
        if name == INVOICES:
            text = f"SELECT * FROM {_INVOICES_HERE}"
        elif name == LEDGER and past:
            text = f"SELECT * FROM {LEDGER} WHERE posting_date <= DATE '{day}'"
        elif name in queries and name.split(".")[0] not in ("landing", "bronze"):
            if name not in done:
                books, _ = _books({name}, queries)
                of_the_books = books if past else INVOICES in books and _counts_unpaid(name, queries)
                done[name] = _on_a_day(queries[name], queries, day, past, done) if of_the_books else None
            text = done[name]
        else:
            continue
        if text is None:
            continue
        called = exp.TableAlias(this=exp.to_identifier(table.alias or table.name, quoted=True))
        table.replace(exp.Table(this=exp.to_identifier(f"{_TEXT_HERE}_{len(put)}_"), alias=called))
        put.append(text)
    if not put:
        return None
    return re.sub(rf"{_TEXT_HERE}_(\d+)_", lambda m: f"({put[int(m[1])]})", tree.sql(dialect="duckdb"))


def _counts_unpaid(name: str, queries: dict[str, str]) -> bool:
    _, between = _books({name}, queries)
    return any(_outstanding(queries[m]) for m in between)


def project_of(conn) -> Path | None:
    file = warehouse_path(conn)
    return next((p for p in file.parents if (p / "project.yml").is_file()), None) if file else None


def way_of(project_dir: Path | None) -> str:
    return str(house.load(project_dir)["payments"])


def holder(conn) -> Callable[[str], str] | None:
    """What makes a checked query read the books as they stood, or as the company counts them. None when neither is asked for."""
    held = _at.get()
    project_dir = held[0] if held else project_of(conn)
    if project_dir is None or not held and way_of(project_dir) == "invoice":
        return None
    way = way_of(project_dir)

    def hold(sql: str) -> str:
        queries = model_queries(project_dir)
        lowered = sql.lower()
        if not any(n.split(".", 1)[1] in lowered for n in (*queries, *_DAY_OF)):
            return sql
        day, amounts = held[1] if held else _newest(conn), True
        if INVOICES in _books(_tables(sql), queries)[0] and not holds(conn):
            if not held:
                return sql
            amounts = False
        done = held[2].setdefault("models", {}) if held else {}
        text = _on_a_day(sql, queries, day, bool(held), done) if day else None
        if text is None or _INVOICES_HERE not in text:
            return text or sql
        known = _known_on(conn, day) if held else INVOICES
        invoices = f"SELECT * FROM {known} WHERE invoice_date <= DATE '{day}'"
        if amounts:
            invoices = _invoices_on(conn, day, way, known)
        return text.replace(_INVOICES_HERE, f"({invoices})")

    return hold


def through(conn):
    """``conn`` for the checks of an answer: they read what the answer reads."""
    hold = holder(conn)
    if not hold:
        return conn

    def change(sql: str) -> str:
        try:
            return hold(sql)
        except Exception:  # noqa: BLE001 - what cannot be parsed is read as it stands
            logger.info("A check could not be read as the books are counted", exc_info=True)
            return sql

    return Rewritten(conn, change)


def _newest(conn) -> _dt.date | None:
    try:
        return read_books(conn,
            f"SELECT greatest((SELECT MAX(posting_date) FROM {LEDGER}), (SELECT MAX(invoice_date) FROM {INVOICES}))")[0][0]
    except Exception:  # noqa: BLE001 - no books
        return None


def changed_at(project_dir: Path | None, models: list[str]) -> str | None:
    """When somebody last changed how payments are counted, where what is in ``models`` depends on it."""
    changed = house.load(project_dir)["payments_changed"] if project_dir else None
    return str(changed["at"]) if changed and owes(project_dir, {"models": models}) else None


def rule_said(project_dir: Path | None, answer: dict, locale: str) -> str | None:
    """How a payment is counted, beside a number it matters to, where the company has chosen or changed it."""
    from havn.engine.wizard.copy import t

    kept: dict[str, Any] = house.load(project_dir)
    changed = kept["payments_changed"]
    if kept["payments"] == "invoice" and not changed or not owes(project_dir, answer):
        return None
    said = t(f"payments.{kept['payments']}", locale)
    if not changed:
        return said
    return said + " " + t("payments.changed", locale, when=say_period(str(changed["at"])[:10], "day", locale), who=changed["by"],
                          before=t(f"payments.was_{changed['before']}", locale))

"""The sample company's books, generated from a fixed seed.

This module is copied verbatim into the ingest script the ``demo_accounting``
connector writes, so it uses the standard library only and must stay
self-contained. Every value is drawn from one ``random.Random(20261218)`` in a
fixed order, so a given end month always gives the same rows.
"""

from __future__ import annotations

import datetime as _dt
import os as _os
import random as _random
from decimal import ROUND_HALF_UP, Decimal

SEED = 20261218
MONTHS = 24
CUSTOMERS = 40
INVOICES_PER_MONTH = 62
CENT = Decimal("0.01")

_PLACES = [
    "Fjell", "Nordvik", "Solberg", "Haugen", "Bakke", "Lund", "Strand", "Dahl", "Berg", "Moen",
    "Lie", "Vik", "Holm", "Eide", "Brekke", "Hagen", "Myhre", "Sande", "Rønning", "Aasen",
    "Fossum", "Lien", "Tangen", "Bråten", "Kvam", "Steen",
]
_TRADES = [
    "Bygg", "Elektro", "Rør", "Regnskap", "Transport", "Maskin", "Data", "Interiør", "Eiendom",
    "Marine", "Snekkeri", "Maling", "Catering", "Trykkeri", "Revisjon", "Landskap", "Ventilasjon",
]
_FIRST = [
    "Kari", "Ola", "Ingrid", "Lars", "Silje", "Per", "Hanne", "Erik", "Marte", "Jonas", "Nora",
    "Anders", "Ida", "Magnus", "Ragnhild", "Tor", "Line", "Bjørn", "Eva", "Sindre", "Åse", "Håkon",
]
_LAST = [
    "Hansen", "Johansen", "Olsen", "Larsen", "Andersen", "Pedersen", "Nilsen", "Kristiansen",
    "Jensen", "Karlsen", "Johnsen", "Pettersen", "Eriksen", "Halvorsen", "Jacobsen", "Sørensen",
]
_CITIES = [
    ("Oslo", "01"), ("Bergen", "50"), ("Trondheim", "70"), ("Stavanger", "40"), ("Drammen", "30"),
    ("Kristiansand", "46"), ("Tromsø", "90"), ("Fredrikstad", "16"), ("Bodø", "80"), ("Ålesund", "60"),
    ("Hamar", "23"), ("Molde", "64"),
]
_STREETS = ["Storgata", "Kirkegata", "Industriveien", "Havnegata", "Bjørkeveien", "Fjordveien", "Torggata"]
_COMMENTS = [
    "Avtalt med {p} at fakturaen betales innen forfall.",
    "{p} ba om at fakturaen sendes til regnskapsavdelingen.",
    "Levert etter avtale med {p}, se ordrebekreftelse.",
    "Purring sendt, {p} har bekreftet at betaling kommer.",
    "{p} ønsker samlefaktura fra neste måned.",
]

LEDGER_ACCOUNTS = [
    (1500, "Kundefordringer"),
    (1920, "Bankinnskudd"),
    (2700, "Utgående merverdiavgift"),
    (3000, "Salgsinntekt"),
    (5000, "Lønn"),
    (6300, "Leie lokale"),
]

TABLES = {
    "demo_customer": [
        ("id", "INTEGER"), ("name", "VARCHAR"), ("organization_number", "VARCHAR"),
        ("contact_person", "VARCHAR"), ("email", "VARCHAR"), ("phone", "VARCHAR"),
        ("postal_address", "VARCHAR"), ("city", "VARCHAR"), ("is_inactive", "BOOLEAN"),
    ],
    "demo_invoice": [
        ("id", "INTEGER"), ("invoice_number", "INTEGER"), ("customer_id", "INTEGER"),
        ("invoice_date", "DATE"), ("due_date", "DATE"), ("is_credit_note", "BOOLEAN"),
        ("currency", "VARCHAR"), ("amount_excl_vat", "DECIMAL(18,2)"),
        ("amount_incl_vat", "DECIMAL(18,2)"), ("amount_outstanding", "DECIMAL(18,2)"),
        ("comment", "VARCHAR"),
    ],
    "demo_ledger_account": [("number", "INTEGER"), ("name", "VARCHAR")],
    "demo_ledger_posting": [
        ("id", "INTEGER"), ("voucher_number", "INTEGER"), ("date", "DATE"),
        ("account_number", "INTEGER"), ("customer_id", "INTEGER"),
        ("amount", "DECIMAL(18,2)"), ("description", "VARCHAR"),
    ],
}


def end_month(today: _dt.date | None = None) -> _dt.date:
    """The first day of the last month in the data."""
    raw = _os.environ.get("HAVN_DEMO_END_MONTH", "").strip()
    if raw:
        year, month = raw.split("-")
        return _dt.date(int(year), int(month), 1)
    today = today or _dt.date.today()
    first = today.replace(day=1)
    return (first - _dt.timedelta(days=1)).replace(day=1)


def _add_months(d: _dt.date, n: int) -> _dt.date:
    y, m = divmod(d.month - 1 + n, 12)
    return _dt.date(d.year + y, m + 1, 1)


def _month_end(first: _dt.date) -> _dt.date:
    return _add_months(first, 1) - _dt.timedelta(days=1)


def _ascii(text: str) -> str:
    return (text.lower().replace("æ", "ae").replace("ø", "o").replace("å", "a")
            .replace(" ", ""))


def _org_number(rng: _random.Random) -> str:
    """Nine digits whose control digit is wrong, so no real company has it."""
    digits = [rng.choice([8, 9])] + [rng.randrange(10) for _ in range(7)]
    weights = [3, 2, 7, 6, 5, 4, 3, 2]
    rest = sum(d * w for d, w in zip(digits, weights)) % 11
    valid = 0 if rest == 0 else 11 - rest
    last = rng.randrange(10)
    if valid < 10 and last == valid:
        last = (last + 1 + rng.randrange(9)) % 10
    return "".join(str(d) for d in digits) + str(last)


def build(end: _dt.date | None = None) -> dict[str, list[tuple]]:
    """All four tables as lists of row tuples, in the column order of TABLES."""
    rng = _random.Random(SEED)
    last = end or end_month()
    first = _add_months(last, -(MONTHS - 1))
    period_end = _month_end(last)
    active_from = _add_months(last, -11)

    names: list[str] = []
    pairs = [(p, t) for p in _PLACES for t in _TRADES]
    rng.shuffle(pairs)
    for place, trade in pairs[:CUSTOMERS]:
        names.append(f"{place} {trade} AS")

    customers = []
    inactive_ids = set(rng.sample(range(1, CUSTOMERS + 1), 3))
    for i, name in enumerate(names, start=1):
        person = f"{rng.choice(_FIRST)} {rng.choice(_LAST)}"
        city, prefix = rng.choice(_CITIES)
        first_name, last_name = person.split(" ")
        customers.append((
            i, name, _org_number(rng), person,
            f"{_ascii(first_name)}.{_ascii(last_name)}@example.com",
            f"+47 {rng.randrange(40, 99)} {rng.randrange(10, 99)} {rng.randrange(10, 99)} {rng.randrange(10, 99)}",
            f"{rng.choice(_STREETS)} {rng.randrange(1, 120)}, {prefix}{rng.randrange(10, 99)} {city}",
            city, i in inactive_ids,
        ))
    persons = {c[0]: c[3] for c in customers}

    # A few customers carry most of the turnover: weights fall off with rank.
    order = list(range(1, CUSTOMERS + 1))
    rng.shuffle(order)
    weights = {cid: 1.0 / (rank + 1) ** 1.2 for rank, cid in enumerate(order)}
    active = [cid for cid in order if cid not in inactive_ids]

    drafts = []  # (date, customer_id, amount_excl_vat, credit_of)
    month = first
    while month <= last:
        days = (_month_end(month) - month).days + 1
        pool = order if month < active_from else active
        w = [weights[c] for c in pool]
        for _ in range(INVOICES_PER_MONTH + rng.randrange(-8, 9)):
            cid = rng.choices(pool, weights=w)[0]
            day = month + _dt.timedelta(days=rng.randrange(days))
            amount = Decimal(str(round(rng.lognormvariate(9.6, 0.9), 2))).quantize(CENT)
            drafts.append((day, cid, amount, None))
        month = _add_months(month, 1)

    credits = []
    for idx in sorted(rng.sample(range(len(drafts)), len(drafts) * 3 // 100)):
        day, cid, amount, _ = drafts[idx]
        when = min(day + _dt.timedelta(days=rng.randrange(3, 31)), period_end)
        if cid in inactive_ids and when >= active_from:
            continue
        share = rng.choice([Decimal("1"), Decimal("0.5"), Decimal("0.2")])
        credits.append((when, cid, -(amount * share).quantize(CENT, ROUND_HALF_UP), idx))
    drafts_sorted = sorted(
        [(d[0], 0, i, d) for i, d in enumerate(drafts)] + [(c[0], 1, i, c) for i, c in enumerate(credits)],
        key=lambda x: (x[0], x[1], x[2]),
    )

    recent = _add_months(last, -1)
    invoices = []
    number_of: dict[int, int] = {}
    for n, (_, is_credit, src, (day, cid, excl, credit_of)) in enumerate(drafts_sorted, start=1):
        number = 10000 + n
        if not is_credit:
            number_of[src] = number
        vat = (excl * Decimal("0.25")).quantize(CENT, ROUND_HALF_UP)
        incl = excl + vat
        outstanding = Decimal("0.00")
        if not is_credit:
            if day >= recent:
                if rng.random() < 0.5:
                    outstanding = incl
            elif rng.random() < 0.02:
                outstanding = incl
        comment = None
        if is_credit:
            comment = f"Kreditnota for faktura {number_of[credit_of]}."
        if rng.random() < 0.4:
            text = rng.choice(_COMMENTS).format(p=persons[cid])
            comment = text if comment is None else f"{comment} {text}"
        invoices.append((
            n, number, cid, day, day + _dt.timedelta(days=14), bool(is_credit), "NOK",
            excl, incl, outstanding, comment,
        ))

    postings = []
    pid = 0
    voucher = 0

    def post(day, account, cid, amount, text):
        nonlocal pid
        pid += 1
        postings.append((pid, voucher, day, account, cid, amount, text))

    for inv in invoices:
        voucher += 1
        _id, number, cid, day, _due, is_credit, _cur, excl, incl, _out, _c = inv
        label = f"Kreditnota {number}" if is_credit else f"Faktura {number}"
        post(day, 1500, cid, incl, label)
        post(day, 3000, cid, -excl, label)
        post(day, 2700, cid, -(incl - excl), label)

    month = first
    salary = Decimal("185000.00")
    rent = Decimal("42500.00")
    while month <= last:
        pay_day = month.replace(day=25)
        voucher += 1
        post(pay_day, 5000, None, salary, f"Lønn {month:%Y-%m}")
        post(pay_day, 1920, None, -salary, f"Lønn {month:%Y-%m}")
        voucher += 1
        post(month, 6300, None, rent, f"Husleie {month:%Y-%m}")
        post(month, 1920, None, -rent, f"Husleie {month:%Y-%m}")
        if month.month == 1:
            rent = (rent * Decimal("1.03")).quantize(CENT, ROUND_HALF_UP)
        month = _add_months(month, 1)

    return {
        "demo_customer": customers,
        "demo_invoice": invoices,
        "demo_ledger_account": list(LEDGER_ACCOUNTS),
        "demo_ledger_posting": postings,
    }


def load(db, tables: list[str], schema: str = "landing", end: _dt.date | None = None) -> dict[str, int]:
    """Write ``tables`` with CREATE OR REPLACE TABLE; returns the row counts."""
    data = build(end)
    db.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    counts = {}
    for name in tables:
        cols = TABLES[name]
        ddl = ", ".join(f"{c} {t}" for c, t in cols)
        db.execute(f"CREATE OR REPLACE TABLE {schema}.{name} ({ddl})")
        rows = data[name]
        row_marks = "(" + ", ".join("?" for _ in cols) + ")"
        # One statement per chunk: executemany runs a statement per row,
        # which takes seconds for the postings.
        for start in range(0, len(rows), 500):
            chunk = rows[start:start + 500]
            params = [v for r in chunk for v in r]
            db.execute(f"INSERT INTO {schema}.{name} VALUES " + ", ".join([row_marks] * len(chunk)), params)
        counts[name] = len(rows)
    return counts

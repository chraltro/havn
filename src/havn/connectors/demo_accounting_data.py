"""The sample company: its books and its webshop, generated from a fixed seed.

A small trading company that sells workwear and tools to other companies,
two thirds of it through a webshop. :func:`build` gives the books and
:func:`build_shop` the webshop's own export. Both come from the same orders,
so an order's lines add up to its invoice, and what the goods cost adds up to
the ledger's cost of goods.

This module is copied verbatim into the ingest scripts that the
``demo_accounting`` and ``demo_webshop`` connectors write, so it uses the
standard library only, must stay self-contained, and never names a table: a
job takes a script that names a table for one that loads it.

Customers and invoices are drawn from ``random.Random(SEED)``. Everything else
has generators of its own, so changing it leaves customers, invoices and
revenue as they were. A given end month always gives the same rows.
"""

from __future__ import annotations

import datetime as _dt
import os as _os
import random as _random
from decimal import ROUND_HALF_UP, ROUND_UP, Decimal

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

# Numbers and names follow the Norwegian standard chart of accounts (NS 4102).
LEDGER_ACCOUNTS = [
    (1460, "Innkjøpte varer for videresalg"),
    (1500, "Kundefordringer"),
    (1920, "Bankinnskudd"),
    (2000, "Aksjekapital"),
    (2050, "Annen egenkapital"),
    (2400, "Leverandørgjeld"),
    (2600, "Forskuddstrekk"),
    (2700, "Utgående merverdiavgift"),
    (2710, "Inngående merverdiavgift"),
    (2740, "Oppgjørskonto merverdiavgift"),
    (2770, "Skyldig arbeidsgiveravgift"),
    (2780, "Påløpt arbeidsgiveravgift"),
    (2940, "Skyldige feriepenger"),
    (3000, "Salgsinntekt"),
    (4300, "Innkjøp av varer for videresalg"),
    (5000, "Lønn"),
    (5180, "Feriepenger"),
    (5400, "Arbeidsgiveravgift"),
    (6100, "Frakt og transport ved salg"),
    (6300, "Leie lokale"),
    (6340, "Lys, varme"),
    (6540, "Inventar"),
    (6705, "Regnskapshonorar"),
    (6800, "Kontorrekvisita"),
    (7100, "Bilgodtgjørelse"),
    (7140, "Reisekostnad"),
    (7320, "Reklamekostnad"),
    (7770, "Bank- og kortgebyr"),
]

# Product group: its share of the webshop's sales, and its products as
# (name, list price, unit cost). The last product of each group is a cheap one
# that fills an order up to the invoiced amount.
PRODUCTS = {
    "Arbeidsklær": (0.25, [("Vinterjakke", 1690, 930), ("Arbeidsbukse", 899, 490),
                           ("T-skjorte, 5 stk.", 349, 188), ("Arbeidssokker, 3 par", 129, 68)]),
    "Verneutstyr": (0.20, [("Vernesko", 1290, 700), ("Hørselvern", 449, 238),
                           ("Arbeidshansker, 12 par", 299, 158), ("Vernebriller", 149, 76)]),
    "Håndverktøy": (0.20, [("Verktøysett", 1890, 1130), ("Skrutrekkersett", 449, 264),
                           ("Hammer", 329, 193), ("Målebånd", 119, 66)]),
    "Elektroverktøy": (0.20, [("Drill 18 V", 2390, 1625), ("Vinkelsliper", 1490, 1010),
                              ("Batteri 5 Ah", 990, 665), ("Borsett", 149, 98)]),
    "Festemidler": (0.15, [("Monteringslim, 12 stk.", 590, 295), ("Ekspansjonsbolter, 50 stk.", 249, 122),
                           ("Treskruer, 200 stk.", 189, 92), ("Plugger, 100 stk.", 99, 47)]),
}

#: What the bank holds on its lowest day.
LOWEST_BANK = Decimal("180000")
CAMPAIGN_GROUP = "Elektroverktøy"
CAMPAIGN = "Høstkampanje elektroverktøy"
CAMPAIGN_DISCOUNT = Decimal("0.30")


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


def _sales(last: _dt.date) -> tuple[list[tuple], list[tuple], list[int], dict[int, int]]:
    """Customers, invoices without their paid date, customer ids with the biggest
    buyer first, and for each credit note the invoice it credits."""
    rng = _random.Random(SEED)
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
    credited: dict[int, int] = {}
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
            credited[number] = number_of[credit_of]
        if rng.random() < 0.4:
            text = rng.choice(_COMMENTS).format(p=persons[cid])
            comment = text if comment is None else f"{comment} {text}"
        invoices.append((
            n, number, cid, day, day + _dt.timedelta(days=14), bool(is_credit), "NOK",
            excl, incl, outstanding, comment,
        ))

    return customers, invoices, order, credited


def _share(amount: Decimal, share: float) -> Decimal:
    return (amount * Decimal(str(share))).quantize(CENT, ROUND_HALF_UP)


def _latest_october(last: _dt.date) -> _dt.date:
    return _dt.date(last.year if last.month >= 10 else last.year - 1, 10, 1)


def _prices(day: _dt.date, last: _dt.date) -> tuple[Decimal, Decimal]:
    """What list prices and unit costs are multiplied with on ``day``.

    Suppliers raise their prices in January and the company raises its own in
    March, so the margin is thinner for two months every year.
    """
    list_year = day.year if day.month >= 3 else day.year - 1
    base = last.year if last.month >= 3 else last.year - 1
    return Decimal("1.03") ** (list_year - base), Decimal("1.03") ** (day.year - base)


def _discount(group: str, day: _dt.date, agreed: Decimal, october: _dt.date) -> tuple[Decimal, str | None]:
    if group == CAMPAIGN_GROUP and _dt.date(day.year, day.month, 1) == october:
        return CAMPAIGN_DISCOUNT, CAMPAIGN
    if group == "Arbeidsklær" and day.month == 7:
        return Decimal("0.15"), "Sommersalg arbeidsklær"
    return agreed, None


def _orders(last: _dt.date, invoices: list[tuple]) -> list[dict]:
    """The webshop's orders, one for each invoice that came from the shop."""
    rng = _random.Random(SEED + 1)
    october = _latest_october(last)
    recent = _add_months(last, -5)
    ids = {name: n for n, name in enumerate((p[0] for _, ps in PRODUCTS.values() for p in ps), start=101)}
    sold: dict[tuple[_dt.date, str], Decimal] = {}
    orders: list[dict] = []
    billed = [inv for inv in invoices if not inv[5]]
    from_shop = {inv[1]: inv[3] - _dt.timedelta(days=rng.choice([0, 0, 0, 1, 1, 2]))
                 for inv in billed if rng.random() < 0.66}
    # In October the campaign takes the same part of all sales whatever part the webshop has.
    all_sales = sum((inv[7] for inv in billed if inv[3].replace(day=1) == october), Decimal(0))
    shop_sales = sum((inv[7] for inv in billed if from_shop.get(inv[1], last).replace(day=1) == october
                      and inv[1] in from_shop), Decimal(0))
    campaign_share = min(0.6, max(0.25, 0.205 * float(all_sales / (shop_sales or 1))))
    for inv in billed:
        _id, number, cid, day, _due, _credit, _cur, amount, *_rest = inv
        if number not in from_shop:
            continue
        ordered = from_shop[number]
        month = _dt.date(ordered.year, ordered.month, 1)
        agreed = rng.choice([Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0.05"), Decimal("0.05"), Decimal("0.10")])
        shares = {g: s for g, (s, _) in PRODUCTS.items()}
        if month == october:
            shares = {g: campaign_share if g == CAMPAIGN_GROUP else s * (1 - campaign_share) / 0.8 for g, s in shares.items()}
        list_factor, cost_factor = _prices(ordered, last)
        lines: list[tuple] = []
        units = 0
        parts = 1 if amount < 6000 else min(5, 2 + int(amount) // 15000)
        left = amount
        for n in range(parts):
            part = left if n == parts - 1 else (amount / parts).quantize(CENT, ROUND_HALF_UP)
            left -= part
            # The group furthest behind its share of the month gets the next part.
            total = sum((sold.get((month, g), Decimal(0)) for g in PRODUCTS), Decimal(0)) + part
            group = max(PRODUCTS, key=lambda g: Decimal(str(shares[g])) * total - sold.get((month, g), Decimal(0)))
            sold[(month, group)] = sold.get((month, group), Decimal(0)) + part
            discount, campaign = _discount(group, ordered, agreed, october)
            *main, filler = PRODUCTS[group][1]
            filler_price = (filler[1] * list_factor).quantize(Decimal("1"), ROUND_HALF_UP)
            picked = rng.sample(main, 1 if part < 12000 else 2)
            for k, (name, price, cost) in enumerate(picked):
                price = (price * list_factor).quantize(Decimal("1"), ROUND_HALF_UP)
                room = (part - 6 * filler_price) / (len(picked) - k)
                quantity = int(room / (price * (1 - discount)))
                if quantity < 1:
                    continue
                gross = price * quantity
                off = (gross * discount).quantize(CENT, ROUND_HALF_UP)
                lines.append((ids[name], name, group, quantity, price, off, gross - off,
                              (cost * cost_factor).quantize(CENT, ROUND_HALF_UP), campaign))
                part -= gross - off
                units += quantity
            name, _price, cost = filler
            quantity = int((part / (filler_price * (1 - discount))).to_integral_value(ROUND_UP))
            lines.append((ids[name], name, group, quantity, filler_price, filler_price * quantity - part, part,
                          (cost * cost_factor).quantize(CENT, ROUND_HALF_UP), campaign))
            units += quantity
        # Carriers charge per package and per unit, and more for every month of the last half year.
        shipping = Decimal(139) + Decimal("3.4") * units
        if month >= recent:
            shipping *= 1 + Decimal("0.07") * ((month.year - recent.year) * 12 + month.month - recent.month + 1)
        if any(ln[8] == CAMPAIGN for ln in lines):
            shipping *= Decimal("1.5")
        orders.append({"invoice": number, "customer": cid, "day": day, "ordered": ordered, "amount": amount,
                       "shipping": shipping.quantize(CENT, ROUND_HALF_UP), "lines": lines,
                       "cost": sum((ln[3] * ln[7] for ln in lines), Decimal(0))})
    return orders


def _weekday(day: _dt.date) -> _dt.date:
    """``day``, or the Monday after when it falls in a weekend."""
    return day + _dt.timedelta(days=max(0, 7 - day.weekday()) if day.weekday() > 4 else 0)


def _settled(last: _dt.date, invoices: list[tuple], customers: list[tuple], order: list[int],
             credited: dict[int, int]) -> dict[int, _dt.date | None]:
    """When each invoice was settled, by number. Three of the larger customers pay weeks late."""
    rng = _random.Random(SEED + 2)
    period_end = _month_end(last)
    inactive = {c[0] for c in customers if c[8]}
    active = [cid for cid in order if cid not in inactive]
    slow = {active[2]: 24, active[5]: 41, active[8]: 33}
    out: dict[int, _dt.date | None] = {}
    for inv in invoices:
        _id, number, cid, day, due, is_credit, _cur, _excl, _incl, outstanding, _c = inv
        if cid in slow:
            late = slow[cid] + rng.randrange(-12, 13)
        else:
            kind = rng.random()
            late = (rng.randrange(-3, 2) if kind < 0.62 else rng.randrange(2, 10) if kind < 0.85
                    else rng.randrange(-10, -3) if kind < 0.97 else rng.randrange(10, 26))
        spread = rng.random()
        if outstanding:
            out[number] = None
            continue
        if is_credit:
            late = -14 + rng.randrange(2, 9)  # paid back within days, unless it is set off below
        paid = _weekday(max(day + _dt.timedelta(days=1), due + _dt.timedelta(days=late)))
        if paid > period_end:
            # Settled before the books end, on a day between the invoice and that.
            paid = day + _dt.timedelta(days=round((period_end - day).days * (0.4 + 0.6 * spread)))
        out[number] = paid
    for credit, number in credited.items():
        day = next(i[3] for i in invoices if i[1] == credit)
        if out[number] is not None and day <= out[number]:
            out[credit] = out[number]
    return out


def _term_end(month: _dt.date) -> _dt.date:
    """The last month of the two-month term ``month`` is in: VAT and payroll tax have six a year."""
    return month if month.month % 2 == 0 else _add_months(month, 1)


def _vat_due(term: _dt.date) -> _dt.date:
    # A month and ten days after the term, except that May and June are due on 31 August.
    return _dt.date(term.year, 8, 31) if term.month == 6 else _add_months(term, 2).replace(day=10)


def _company(last: _dt.date) -> dict:
    customers, invoices, order, credited = _sales(last)
    return {"customers": customers, "invoices": invoices, "credited": credited, "order": order,
            "orders": _orders(last, invoices), "settled": _settled(last, invoices, customers, order, credited)}


def build(end: _dt.date | None = None) -> dict[str, list[tuple]]:
    """The books: customers, invoices, accounts and postings as lists of row tuples."""
    last = end or end_month()
    company = _company(last)
    settled = company["settled"]
    return {
        "customer": company["customers"],
        "invoice": [(*inv, settled[inv[1]]) for inv in company["invoices"]],
        "ledger_account": list(LEDGER_ACCOUNTS),
        "ledger_posting": _ledger(last, company),
    }


def build_shop(end: _dt.date | None = None) -> dict[str, list[tuple]]:
    """The webshop: orders, order lines and products as lists of row tuples."""
    last = end or end_month()
    company = _company(last)
    names = {c[0]: (c[1], c[2]) for c in company["customers"]}
    orders, lines = [], []
    for n, o in enumerate(company["orders"], start=1):
        name, org = names[o["customer"]]
        orders.append((n, f"N{50000 + n}", o["ordered"], name, org, o["invoice"], o["amount"], o["shipping"]))
        lines += [(n, k, *line) for k, line in enumerate(o["lines"], start=1)]
    list_factor, cost_factor = _prices(_month_end(last), last)
    products = [
        (name, group, (price * list_factor).quantize(Decimal("1"), ROUND_HALF_UP),
         (cost * cost_factor).quantize(CENT, ROUND_HALF_UP))
        for group, (_, items) in PRODUCTS.items() for name, price, cost in items
    ]
    return {
        "order": orders,
        "order_line": lines,
        "product": [(n, *p) for n, p in enumerate(products, start=101)],
    }


def _payroll(first: _dt.date, last: _dt.date, book, owed) -> None:
    """Pay, holiday pay, tax withheld and payroll tax.

    Holiday pay is earned one year and paid in June the next, in place of that
    month's pay and without tax withheld. Tax withheld was paid every other
    month until 2026; since then it is due the first weekday after pay day.
    """
    monthly = [58000, 52500, 49000, 47500, 45500, 44500]
    hired = _add_months(last, -9)

    def raises(m: _dt.date) -> int:
        """Pay goes up in May."""
        return m.year - (1 if m.month < 5 else 0)

    tax_due: dict[_dt.date, Decimal] = {}
    fee_due: dict[_dt.date, Decimal] = {}
    earned: dict[int, list[Decimal]] = {}
    month = _dt.date(first.year - 2, 1, 1)
    while month <= last:
        stamp = f"{month:%Y-%m}"
        pay_day = month.replace(day=25)
        pay_day -= _dt.timedelta(days=max(0, pay_day.weekday() - 4))
        term_due = _weekday(_add_months(_term_end(month), 1).replace(day=15))
        staff = monthly + ([46500] if month >= hired else [])
        pay = (sum(staff) * Decimal("1.04") ** (raises(month) - raises(last))).quantize(Decimal("1"), ROUND_HALF_UP)
        fee = withheld = holiday = holiday_fee = Decimal("0.00")
        lines: list[tuple] = []
        if month.month == 6:
            out, out_fee = earned.pop(month.year - 1, [Decimal("0.00"), Decimal("0.00")])
            if month >= first:
                book(pay_day, f"Feriepenger {month.year - 1} utbetalt", (2940, None, out), (1920, None, -out))
                book(pay_day, f"Arbeidsgiveravgift av feriepenger {month.year - 1}", (2780, None, out_fee), (2770, None, -out_fee))
            fee = out_fee
        else:
            withheld = _share(pay, 0.15 if month.month == 12 else 0.30).quantize(Decimal("1"), ROUND_HALF_UP)
            fee, holiday = _share(pay, 0.141), _share(pay, 0.12)
            holiday_fee = _share(holiday, 0.141)
            lines = [(5000, None, pay), (2600, None, -withheld), (1920, None, -(pay - withheld))]
        if month >= first and lines:
            book(pay_day, f"Lønn {stamp}", *lines)
            book(pay_day, f"Arbeidsgiveravgift {stamp}", (5400, None, fee), (2770, None, -fee))
            book(pay_day, f"Avsatt feriepenger {stamp}", (5180, None, holiday), (2940, None, -holiday),
                 (5400, None, holiday_fee), (2780, None, -holiday_fee))
        year = earned.setdefault(month.year, [Decimal("0.00"), Decimal("0.00")])
        year[0] += holiday
        year[1] += holiday_fee
        tax_day = _weekday(pay_day + _dt.timedelta(days=1)) if month.year >= 2026 else term_due
        if month < first:
            if tax_day >= first:
                owed(2600, withheld)
            if term_due >= first:
                owed(2770, fee)
        if tax_day >= first:
            tax_due[tax_day] = tax_due.get(tax_day, Decimal("0.00")) + withheld
        if term_due >= first:
            fee_due[term_due] = fee_due.get(term_due, Decimal("0.00")) + fee
        month = _add_months(month, 1)
        if month == first:
            for before in earned.values():
                owed(2940, before[0])
                owed(2780, before[1])
    for day, amount in tax_due.items():
        book(day, "Betalt forskuddstrekk", (2600, None, amount), (1920, None, -amount))
    for day, amount in fee_due.items():
        book(day, "Betalt arbeidsgiveravgift", (2770, None, amount), (1920, None, -amount))


def _vat(first: _dt.date, last: _dt.date, vouchers: list[tuple], book, owed) -> None:
    """VAT is settled every other month and paid when it falls due."""
    before = Decimal("104000.00")  # a month's VAT from before the first month
    totals: dict[_dt.date, dict[int, Decimal]] = {}
    for day, _rank, _n, _text, lines in vouchers:
        term = totals.setdefault(_term_end(day.replace(day=1)), {2700: Decimal("0.00"), 2710: Decimal("0.00")})
        for account, _cid, amount in lines:
            if account in term:
                term[account] += amount
    term = _add_months(_term_end(first), -6)
    while term <= last:
        out, into = (totals.get(term) or {2700: Decimal("0.00"), 2710: Decimal("0.00")}).values()
        name = f"termin {term.month // 2} {term.year}"
        net = -(out + into)
        if term >= first:
            book(_month_end(term), f"Merverdiavgift {name}", (2700, None, -out), (2710, None, -into), (2740, None, -net), rank=8)
        due = _weekday(_vat_due(term))
        if due >= first:
            early = before * sum(1 for m in (_add_months(term, -1), term) if m < first)
            owed(2740, early)
            net += early
            book(due, f"Betalt merverdiavgift {name}", (2740, None, net), (1920, None, -net))
        term = _add_months(term, 2)


def _ledger(last: _dt.date, company: dict) -> list[tuple]:
    """Every posting of the 24 months, voucher by voucher in date order.

    A voucher is ``(date, order within the day, text, [(account, customer, amount)])``
    and adds up to zero. What falls due after the last month is left as a debt.
    """
    rng = _random.Random(SEED + 3)
    first = _add_months(last, -(MONTHS - 1))
    period_end = _month_end(last)
    october = _latest_october(last)
    recent = _add_months(last, -5)
    months = [_add_months(first, n) for n in range(MONTHS)]
    zero = Decimal("0.00")
    vouchers: list[tuple] = []
    opening: dict[int, Decimal] = {}

    def book(day: _dt.date, text: str, *lines: tuple, rank: int = 5) -> None:
        if day <= period_end:
            vouchers.append((day, rank, len(vouchers), text, [ln for ln in lines if ln[2]]))

    def owed(account: int, amount: Decimal) -> None:
        """A debt from before the first month."""
        opening[account] = opening.get(account, zero) - amount

    def bill(day: _dt.date, account: int, net: Decimal, text: str, *, vat: bool = True, days: int = 14) -> None:
        """A supplier's invoice, and its payment ``days`` later."""
        tax = _share(net, 0.25) if vat else zero
        book(day, text, (account, None, net), (2710, None, tax), (2400, None, -(net + tax)))
        book(_weekday(day + _dt.timedelta(days=days)), f"Betalt: {text}", (2400, None, net + tax), (1920, None, -(net + tax)))

    def around(amount: float, spread: float = 0.12) -> Decimal:
        return Decimal(str(round(amount * (1 + rng.uniform(-spread, spread)), 2))).quantize(CENT)

    # Sales, what the goods cost, and what the customers pay.
    cost_of = {o["invoice"]: o["cost"] for o in company["orders"]}
    cost_in = dict.fromkeys(months, zero)
    freight = {m: {"shop": zero, "other": zero} for m in months}
    settled, credited = company["settled"], company["credited"]
    amounts = {inv[1]: (inv[8], inv[9]) for inv in company["invoices"]}
    set_off: dict[int, Decimal] = {}
    for credit, number in credited.items():
        if settled[number] is not None and settled[credit] == settled[number]:
            set_off[number] = amounts[credit][0]
    for inv in company["invoices"]:
        _id, number, cid, day, _due, is_credit, _cur, excl, incl, outstanding, _c = inv
        month = day.replace(day=1)
        if is_credit:
            # Goods come back only when the whole invoice is credited; the rest are price reductions.
            whole = -incl == amounts[credited[number]][0]
            cost = -cost_of[credited[number]] if whole else zero
        elif number in cost_of:
            cost = cost_of[number]
        else:
            thin = 0.018 if day.month <= 2 else 0
            cost = _share(excl, 0.585 + thin + rng.uniform(-0.03, 0.03))
            cost_of[number] = cost
            freight[month]["other"] += around(150 + float(excl) * 0.004)
        cost_in[month] += cost
        label = f"Kreditnota {number}" if is_credit else f"Faktura {number}"
        book(day, label, (1500, cid, incl), (3000, cid, -excl), (2700, cid, -(incl - excl)),
             (4300, cid, cost), (1460, None, -cost), rank=3)
        paid = settled[number]
        if paid is None:
            continue
        if is_credit:
            if credited[number] not in set_off:
                book(paid, f"Tilbakebetalt kreditnota {number}", (1500, cid, -incl), (1920, None, incl))
        else:
            received = incl + set_off.get(number, zero)
            book(paid, f"Innbetaling faktura {number}", (1920, None, received), (1500, cid, -received), rank=1)
    for o in company["orders"]:
        freight[o["day"].replace(day=1)]["shop"] += o["shipping"]

    # Customers who owed money when the books start pay during the first five weeks.
    receivables = []
    for n, cid in enumerate(company["order"][:12]):
        amount = around(550_000 / (n + 2.2), 0.2)
        receivables.append((1500, cid, amount))
        book(_weekday(first + _dt.timedelta(days=3 + n * 3)), "Innbetaling fra før perioden",
             (1920, None, amount), (1500, cid, -amount), rank=1)

    # Goods: four deliveries a month, a little more than what is sold during the last half year.
    opening[1460] = Decimal("1850000.00")
    for month in months:
        stock_up = 1.05 if month >= recent else 1.0
        for n in range(4):
            net = _share(cost_in[month], 0.25 * stock_up * rng.uniform(0.9, 1.1))
            bill(month + _dt.timedelta(days=2 + n * 7), 1460, net, f"Varekjøp {month:%Y-%m}, levering {n + 1}", days=30)
    before = _share(cost_in[first], 0.25)
    for n in range(4):
        amount = before + _share(before, 0.25)
        owed(2400, amount)
        book(_weekday(first + _dt.timedelta(days=2 + n * 7)), "Betalt: leverandørgjeld fra før perioden",
             (2400, None, amount), (1920, None, -amount))

    # Running costs.
    rent = Decimal("42500.00")
    winter = {12: 1.45, 1: 1.6, 2: 1.5, 3: 1.2, 4: 1.0, 5: 0.8, 6: 0.65, 7: 0.6, 8: 0.65, 9: 0.8, 10: 1.0, 11: 1.25}
    furniture = {months[4]: 38900, months[11]: 21400, months[15]: 26800, months[20]: 18200}
    for n, month in enumerate(months):
        grown = max(0, n - (MONTHS - 7))  # 1 to 6 during the last half year
        stamp = f"{month:%Y-%m}"
        month_end = _month_end(month)
        book(month, f"Husleie {stamp}", (6300, None, rent), (1920, None, -rent))
        if month.month == 1:
            rent = (rent * Decimal("1.03")).quantize(CENT, ROUND_HALF_UP)
        bill(month_end, 6100, freight[month]["shop"], f"Frakt nettbutikk {stamp}")
        bill(month_end, 6100, freight[month]["other"], f"Frakt andre leveranser {stamp}")
        bill(month_end, 6340, around(9800 * winter[month.month] * (1 + 0.09 * grown), 0.06), f"Strøm {stamp}")
        advertising = 17500 * (1 + 0.16 * grown) * (1.7 if month == october else 1)
        bill(month + _dt.timedelta(days=19), 7320, around(advertising, 0.08), f"Annonsering {stamp}")
        bill(month + _dt.timedelta(days=9), 6705, Decimal("9800.00"), f"Regnskapsfører {stamp}")
        bill(month + _dt.timedelta(days=rng.randrange(4, 24)), 6800, around(4600, 0.35), f"Kontorrekvisita {stamp}")
        if month in furniture:
            bill(month + _dt.timedelta(days=11), 6540, around(furniture[month], 0.05), f"Inventar {stamp}", days=30)
        trips = 0.4 if month.month == 7 else 1.0
        car = around(5200 * trips, 0.25)
        book(_weekday(month + _dt.timedelta(days=14)), f"Kjøregodtgjørelse {stamp}", (7100, None, car), (1920, None, -car))
        travel = around(6400 * trips, 0.4)
        book(_weekday(month + _dt.timedelta(days=16)), f"Reiseutlegg {stamp}", (7140, None, travel), (1920, None, -travel))

    _payroll(first, last, book, owed)
    _vat(first, last, vouchers, book, owed)

    for month in months:
        month_end = _month_end(month)
        moved = sum(1 for v in vouchers if v[0].replace(day=1) == month and any(ln[0] == 1920 for ln in v[4]))
        fee = Decimal("245.00") + Decimal("6.50") * moved
        book(month_end, f"Bankgebyr {month:%Y-%m}", (7770, None, fee), (1920, None, -fee), rank=9)

    # The money in the bank on the first day is what the lowest day needs to stay above LOWEST_BANK.
    moves: dict[_dt.date, Decimal] = {}
    for day, _rank, _n, _text, lines in vouchers:
        moves[day] = moves.get(day, zero) + sum((ln[2] for ln in lines if ln[0] == 1920), zero)
    balance = lowest = zero
    for day in sorted(moves):
        balance += moves[day]
        lowest = min(lowest, balance)
    opening[1920] = (LOWEST_BANK - lowest).quantize(Decimal("1E3"), ROUND_UP) + zero

    opening[2000] = Decimal("-100000.00")
    lines = [(account, None, amount) for account, amount in sorted(opening.items())] + receivables
    lines.append((2050, None, -sum((ln[2] for ln in lines), zero)))
    vouchers.append((first, 0, -1, "Inngående balanse", sorted(lines, key=lambda ln: (ln[0], ln[1] or 0))))

    postings: list[tuple] = []
    for number, (day, rank, _n, text, lines) in enumerate(sorted(vouchers, key=lambda v: v[:3]), start=1):
        for account, cid, amount in lines:
            postings.append((len(postings) + 1, number, day, account, cid, amount, text, rank == 0))
    return postings


def fill(db, table: str, rows: list[tuple]) -> None:
    """Insert ``rows`` into ``table`` and print how many there were.

    One statement per chunk: executemany runs a statement per row, which
    takes seconds for the postings.
    """
    for start in range(0, len(rows), 500):
        chunk = rows[start:start + 500]
        marks = "(" + ", ".join("?" for _ in chunk[0]) + ")"
        db.execute(f"INSERT INTO {table} VALUES " + ", ".join([marks] * len(chunk)), [v for r in chunk for v in r])
    print(f"Loaded {len(rows)} rows into {table}")

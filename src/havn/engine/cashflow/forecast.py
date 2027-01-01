"""What the bank account will hold each of the next weeks, worked out from the books.

Every movement on the cash accounts is of a kind, by the accounts on the other side of its voucher:
customers, suppliers, wages, VAT and so on. For each kind :func:`forecast` counts ahead what a month
usually comes to. There is more than one fair way of saying what is usual, such as the average of the
last months or the same month a year ago. Which one is used depends on how often the kind is paid and
on how many months there are (:func:`_best_way`). The days within the month are those the kind usually
falls on.

What customers owe already is known: each open invoice is expected on its due date and the days that customer usually
takes. Only what a month usually has beyond that is added to it.

:func:`misses` runs the same count from days that are past and holds it against what came. That is how far off
it can be expected to be, and the page says so.
"""

from __future__ import annotations

import datetime as _dt
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from statistics import median

WEEKS = 13
#: Where a flow is from when it is in the books already and no invoice of a customer's.
BILL, TERM = "bill", "term"
KINDS = ("customers", "suppliers", "wages", "payroll_tax", "vat", "tax", "loans", "borrowed", "assets", "owners",
         "other")
CUSTOMERS, SUPPLIERS, WAGES, PAYROLL_TAX, VAT, TAX, LOANS, BORROWED, ASSETS, OWNERS, OTHER = KINDS
#: First account of each kind in the Norwegian standard chart, up to the next.
_KIND_FROM = (
    (1000, ASSETS), (1400, SUPPLIERS), (1500, CUSTOMERS), (1600, VAT), (1700, SUPPLIERS), (1800, ASSETS),
    (1950, WAGES), (1960, OTHER), (2000, OWNERS), (2200, LOANS), (2400, SUPPLIERS), (2500, TAX), (2600, PAYROLL_TAX),
    (2700, VAT), (2770, PAYROLL_TAX), (2800, OWNERS), (2900, WAGES), (2950, OTHER), (3000, CUSTOMERS),
    (4000, SUPPLIERS), (5000, WAGES), (5400, PAYROLL_TAX), (5500, WAGES), (6000, SUPPLIERS), (8000, OTHER),
    (8100, LOANS), (8200, OTHER), (8300, TAX), (8400, OTHER))
#: Happens once and not every month: what it was is no sign of what it will be.
ONCE = (BORROWED, ASSETS, OWNERS)
#: Months a way of counting is tried on before it is used.
_TRIED = 6
#: Days around the one most is paid on that are taken to be that day, moved by a weekend.
_SAME_DAY = 2
#: Days from when a term is due that a payment is taken to be for it.
_AROUND = 10
#: Times the count is tried from a day that is past, four weeks between each.
_TIMES = 9
#: An invoice this many days past when it was expected is not counted on.
GIVEN_UP = 60


@dataclass(frozen=True)
class Line:
    """What was posted on an account on a day, in øre as in the ledger, by what its vouchers touch besides."""

    day: _dt.date
    account: int
    amount: int
    #: A cash account.
    cash: bool = False
    #: An account for sales.
    sale: bool = False
    #: The account the tax withheld from wages is kept on.
    apart: bool = False


@dataclass(frozen=True)
class Invoice:
    key: str
    customer: str
    due: _dt.date
    issued: _dt.date
    amount: int
    paid: _dt.date | None


@dataclass
class Flow:
    """What is expected of one kind on one day. ``source`` is the invoice, or None for what is usual."""

    day: _dt.date
    kind: str
    amount: int
    source: str | None = None


@dataclass
class Forecast:
    start: _dt.date
    balance: int
    flows: list[Flow]
    #: How each kind was counted: one of the names in :data:`WAYS`.
    ways: dict[str, str]
    given_up: list[Invoice] = field(default_factory=list)

    def weeks(self, count: int = WEEKS) -> list[int]:
        """The balance at the end of each week."""
        out, now = [], self.balance
        by_week = defaultdict(int)
        for f in self.flows:
            by_week[(f.day - self.start).days - 1] += f.amount
        for w in range(count):
            now += sum(by_week[d] for d in range(7 * w, 7 * w + 7))
            out.append(now)
        return out


def is_cash(account: int) -> bool:
    """Money the company can use. Tax withheld from wages (1950) is kept apart by law."""
    return 1900 <= account < 1950


def kind_of(account: int) -> str:
    return next((kind for first, kind in reversed(_KIND_FROM) if account >= first), OTHER)


def moved(lines: Iterable[Line]) -> list[tuple[_dt.date, str, int]]:
    """Each day's movement on the cash accounts, by kind: ``(day, kind, amount)`` with money in as a plus."""
    lines = list(lines)
    set_aside = any(1950 <= x.account < 1960 for x in lines)
    kinds: dict[tuple[_dt.date, str], int] = defaultdict(int)
    for x in lines:
        if not x.cash:
            continue
        if is_cash(x.account):
            # What no other account says anything of is left here, and that is nothing in a voucher that balances.
            kinds[x.day, OTHER] += x.amount
            continue
        kind = kind_of(x.account)
        if x.sale and kind == VAT:
            # The VAT of a sale over the counter came in with the sale.
            kind = CUSTOMERS
        elif set_aside and 2600 <= x.account < 2700:
            # The tax withheld is moved to an account of its own on payday, and paid from there.
            kind = WAGES
        elif kind == LOANS and x.amount < 0:
            kind = BORROWED
        kinds[x.day, kind] -= x.amount
        kinds[x.day, OTHER] += x.amount
    return [(day, kind, amount) for (day, kind), amount in sorted(kinds.items()) if amount]


Month = tuple[int, int]


def _month(day: _dt.date) -> Month:
    return day.year, day.month


def _back(month: Month, by: int) -> Month:
    at = month[0] * 12 + month[1] - 1 - by
    return at // 12, at % 12 + 1


def _first(month: Month) -> _dt.date:
    return _dt.date(month[0], month[1], 1)


def _last(month: Month) -> _dt.date:
    return _first(_back(month, -1)) - _dt.timedelta(1)


def _mean(of: dict[Month, int], month: Month, months: int, after: int) -> float:
    """The average of the ``months`` last whole months that are known ``after`` months before ``month``."""
    return sum(of.get(_back(month, after + i), 0) for i in range(months)) / months


def _year_ago(of: dict[Month, int], month: Month, _after: int) -> float:
    return of.get(_back(month, 12), 0)


def _grown(of: dict[Month, int], month: Month, after: int) -> float:
    """The same month last year, and as much more as a month lately usually is more than the same one a year before."""
    pairs = [(of[_back(month, after + i)], of[_back(month, after + 12 + i)]) for i in range(6)
             if _back(month, after + i) in of and of.get(_back(month, after + 12 + i))]
    by = median(now / then for now, then in pairs) if len(pairs) >= 3 else 1
    return of.get(_back(month, 12), 0) * min(max(by, 0.5), 2)


def _season(of: dict[Month, int], month: Month, after: int) -> float:
    """Halfway between the average of a year and the same month last year.

    Last year is one example: half of what was special about a month is taken to come again.
    """
    return (_mean(of, month, 12, after) + _year_ago(of, month, after)) / 2


def _every(of: dict[Month, int], month: Month, after: int, months: int) -> float:
    """The last month that is a whole number of ``months`` back, for what is paid every other month or every quarter."""
    back = months
    while back < after:
        back += months
    return of.get(_back(month, back), 0)


#: The ways there are of saying what a month comes to, from the months known ``after`` months before it, and how many
#: months each needs.
WAYS: dict[str, tuple[Callable[[dict[Month, int], Month, int], float], int]] = {
    "last_3": (lambda of, m, after: _mean(of, m, 3, after), 3),
    "last_6": (lambda of, m, after: _mean(of, m, 6, after), 6),
    "season": (_season, 12),
    "year_ago_grown": (_grown, 12),
    "every_2": (lambda of, m, after: _every(of, m, after, 2), 4),
    "every_3": (lambda of, m, after: _every(of, m, after, 3), 6),
    "year_ago": (_year_ago, 12),
}
#: For what comes every month, and for what comes in some of them.
_STEADY, _SOMETIMES = ("season", "last_6", "last_3"), ("year_ago", "every_2", "every_3")


def _best_way(of: dict[Month, int], known: Month, first: Month, kind: str = "") -> str:
    """The way to count ``of``: the first that fits, and without the months it needs the one that was closest lately."""
    there = (known[0] - first[0]) * 12 + known[1] - first[1] + 1
    year = [of.get(_back(known, i), 0) for i in range(min(there, 12))]
    fits = _STEADY if sum(1 for a in year if a) > 0.6 * len(year) else _SOMETIMES
    if kind == WAGES and there >= 12:
        # Holiday pay in place of wages, and half the tax: what is special about a month is so every year.
        return "year_ago_grown"
    if there >= WAYS[fits[0]][1]:
        return fits[0]
    score = {}
    for name in fits[1:]:
        count, needs = WAYS[name]
        tried = min(_TRIED, there - needs - 1)
        if tried >= 2:
            months = [_back(known, i) for i in range(tried)]
            score[name] = sum(abs(count(of, m, 2) - of.get(m, 0)) for m in months) / tried
    return min(score, key=lambda n: score[n]) if score else "last_6" if there >= 6 else "last_3"


def _spread(days: list[tuple[_dt.date, int]]) -> list[float]:
    """How much of a month's amount falls on each day of it, the last day being 31 in every month."""
    weight = [0.0] * 32
    for day, amount in days:
        at = 31 if day == _last(_month(day)) else day.day
        weight[at] += abs(amount)
    whole = sum(weight)
    if not whole:
        return [0.0, *([1 / 31] * 31)]
    # A payday that is a weekend in some months is one day, and not three.
    left, out = [w / whole for w in weight], [0.0] * 32
    while max(left) > 0:
        peak = max(range(32), key=lambda d: left[d])
        near = range(max(0, peak - _SAME_DAY), min(32, peak + _SAME_DAY + 1))
        out[peak] = sum(left[d] for d in near)
        for d in near:
            left[d] = 0.0
    return out


def _easter(year: int) -> _dt.date:
    """Easter Sunday, by the anonymous Gregorian way of counting it."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    left = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    at = h + left - 7 * ((a + 11 * h + 22 * left) // 451) + 114
    return _dt.date(year, at // 31, at % 31 + 1)


def _closed(day: _dt.date) -> bool:
    """A weekend or a public holiday in Norway, when banks move no money."""
    fixed = {(1, 1), (5, 1), (5, 17), (12, 25), (12, 26)}
    return (day.weekday() > 4 or (day.month, day.day) in fixed
            or (day - _easter(day.year)).days in (-3, -2, 1, 39, 50))


def _bank_day(day: _dt.date) -> _dt.date:
    """Money that falls on a day the banks are closed moves on the next one they are open."""
    while _closed(day):
        day += _dt.timedelta(1)
    return day


def _usual(kind: str, kind_days: list[tuple[_dt.date, int]], start: _dt.date, until: _dt.date,
           first: Month) -> tuple[str, list[tuple[_dt.date, float]]]:
    """What is usual from ``start`` to ``until``, day by day."""
    by_month: dict[Month, int] = defaultdict(int)
    for day, amount in kind_days:
        by_month[_month(day)] += amount
    # A month that is not over says too little.
    known = _month(start) if start == _last(_month(start)) else _back(_month(start), 1)
    way = _best_way(by_month, known, first, kind)
    spread = _spread([d for d in kind_days if d[0] > start - _dt.timedelta(366)])
    out, month = [], _month(start + _dt.timedelta(1))
    while _first(month) <= until:
        after = (month[0] - known[0]) * 12 + month[1] - known[1]
        whole = WAYS[way][0](by_month, month, after)
        end = _last(month).day
        for d in range(1, 32):
            day = _first(month).replace(day=min(d, end))
            if spread[d] and start < day <= until:
                out.append((day, whole * spread[d]))
        month = _back(month, -1)
    return way, out


def _lateness(invoices: list[Invoice], start: _dt.date) -> Callable[[str], int]:
    """Days after the due date a customer usually pays."""
    per: dict[str, list[int]] = defaultdict(list)
    for i in invoices:
        if i.paid and start - _dt.timedelta(366) < i.paid <= start:
            per[i.customer].append((i.paid - i.due).days)
    everybody = [d for of in per.values() for d in of]
    usual = round(median(everybody)) if everybody else 0
    return lambda customer: round(median(per[customer])) if len(per.get(customer, ())) >= 3 else usual


def expected(invoices: list[Invoice], start: _dt.date) -> tuple[list[tuple[_dt.date, Invoice]], list[Invoice]]:
    """When each invoice that is open on ``start`` is likely to be paid, and those nobody should count on."""
    late = _lateness(invoices, start)
    there, given_up = [], []
    for i in invoices:
        if i.issued > start or (i.paid and i.paid <= start) or i.amount <= 0:
            continue
        day = i.due + _dt.timedelta(late(i.customer))
        if (start - day).days > GIVEN_UP:
            given_up.append(i)
        else:
            # One that should have come already takes as long again as it has taken.
            there.append((start + max(start - day, _dt.timedelta(7)) if day <= start else day, i))
    return there, given_up


def open_bills(lines: list[Line], start: _dt.date) -> list[tuple[_dt.date, int]]:
    """What suppliers are owed on ``start``, and when it is likely to be paid.

    The ledger does not say which bill a payment is for. The oldest is taken to be paid first.
    """
    waiting: list[list] = []
    days: list[tuple[int, int]] = []
    owed = [x for x in lines if 2400 <= x.account < 2500 and x.day <= start]
    for x in sorted(owed, key=lambda x: (x.day, x.amount)):
        if x.amount < 0:
            waiting.append([x.day, -x.amount])
            continue
        left = x.amount
        while left and waiting:
            took = min(left, waiting[0][1])
            if x.day > start - _dt.timedelta(366):
                days.append(((x.day - waiting[0][0]).days, took))
            left -= took
            waiting[0][1] -= took
            if not waiting[0][1]:
                waiting.pop(0)
    usual = _middle(days)
    return [(max(day + _dt.timedelta(usual), start + _dt.timedelta(1)), -amount) for day, amount in waiting
            if (start - day).days <= usual + GIVEN_UP]


def _middle(days: list[tuple[int, int]]) -> int:
    """The number of days that half the money takes."""
    half, so_far = sum(a for _, a in days) / 2, 0
    for day, amount in sorted(days):
        so_far += amount
        if so_far >= half:
            return day
    return 14


def _due_vat(year: int, term: int) -> _dt.date:
    """The day the VAT of the two months that end with ``2 * term`` is due. The summer's has until the end of August."""
    month = 2 * term + 2
    return _dt.date(year, 8, 31) if term == 3 else _dt.date(year + (month > 12), (month - 1) % 12 + 1, 10)


def _due_payroll(year: int, term: int) -> _dt.date:
    month = 2 * term + 1
    return _dt.date(year + (month > 12), (month - 1) % 12 + 1, 15)


#: What is paid by the term, two months at a time: the accounts it builds up on, and when it is due.
TERMS = {VAT: (lambda a: 2700 <= a < 2770, _due_vat),
         PAYROLL_TAX: (lambda a: 2600 <= a < 2700 or 2770 <= a < 2780, _due_payroll)}


def _built_up(kind: str, lines: list[Line], start: _dt.date) -> tuple[dict[tuple[int, int], int], float]:
    """What the books have put aside of ``kind`` in each term, and a day's worth of it lately."""
    builds = TERMS[kind][0]
    # The tax withheld has left the cash accounts already, on payday, where it has an account of its own.
    first = 2770 if kind == PAYROLL_TAX and any(1950 <= x.account < 1960 for x in lines) else 0
    built: dict[tuple[int, int], int] = defaultdict(int)
    lately = 0
    for x in lines:
        if x.account >= first and builds(x.account) and (x.sale or not (x.cash or x.apart)):
            built[x.day.year, (x.day.month + 1) // 2] += x.amount
            lately += x.amount if x.day > start - _dt.timedelta(182) else 0
    return built, lately / 182


def _share_paid(due: Callable[[int, int], _dt.date], built: dict[tuple[int, int], int],
                paid: list[tuple[_dt.date, int]], start: _dt.date) -> float | None:
    """How much of what was put aside is usually paid when it is due. None when it is not paid on those days."""
    shares, near = [], 0
    for term in [(year, n) for year in (start.year - 1, start.year) for n in range(1, 7)]:
        day = due(*term)
        if start - _dt.timedelta(366) <= day <= start - _dt.timedelta(_AROUND) and built.get(term):
            came = sum(a for d, a in paid if abs((d - day).days) <= _AROUND)
            near += came
            shares.append(came / built[term])
    whole = sum(a for d, a in paid if d > start - _dt.timedelta(366))
    return median(shares) if len(shares) >= 3 and whole and 0.7 <= near / whole <= 1.3 else None


def _by_term(kind: str, lines: list[Line], moves: list[tuple[_dt.date, str, int]], start: _dt.date,
             until: _dt.date) -> list[tuple[_dt.date, int]] | None:
    """What has built up in the books of ``kind`` and is paid by the term. None when that is not how it has been paid.

    ``lines`` and ``moves`` are those up to ``start``.
    """
    due = TERMS[kind][1]
    paid = [(day, amount) for day, k, amount in moves if k == kind]
    built, a_day = _built_up(kind, lines, start)
    share = _share_paid(due, built, paid, start)
    if share is None:
        return None
    out = []
    for year, n in [*((y, n) for y in (start.year - 1, start.year) for n in range(1, 7)), (start.year + 1, 1)]:
        day = due(year, n)
        if not start < day <= until or any(abs((d - day).days) <= _AROUND for d, _ in paid):
            continue
        before = _first((year, 2 * n - 1)) - _dt.timedelta(1)
        to_come = max(0, (_last((year, 2 * n)) - max(start, before)).days)
        out.append((day, round(share * (built.get((year, n), 0) + a_day * to_come))))
    return out


def forecast(balance: int, lines: list[Line], invoices: list[Invoice], start: _dt.date, weeks: int = WEEKS) -> Forecast:
    """The weeks after ``start``, the last day that is in the books. ``balance`` is what the accounts held then."""
    until = start + _dt.timedelta(7 * weeks)
    lines = [x for x in lines if x.day <= start]
    past = moved(lines)
    out = Forecast(start, balance, [], {})
    if not past:
        return out
    first = _month(min(m[0] for m in past))
    there, out.given_up = expected(invoices, start)
    owed = open_bills(lines, start)
    known = {CUSTOMERS: [(day, i.amount) for day, i in there], SUPPLIERS: owed}
    out.flows += [Flow(day, SUPPLIERS, amount, BILL) for day, amount in owed]
    for kind in sorted({k for _, k, _ in past} - {*ONCE}):
        by_term = _by_term(kind, lines, past, start, until) if kind in TERMS else None
        if by_term is not None:
            out.ways[kind] = TERM
            out.flows += [Flow(day, kind, amount, TERM) for day, amount in by_term if amount]
            continue
        of = [(day, amount) for day, k, amount in past if k == kind]
        out.ways[kind], usual = _usual(kind, of, start, until, first)
        out.flows += [Flow(day, kind, round(amount)) for day, amount in _beyond(usual, known.get(kind, []))
                      if round(amount)]
    out.flows += [Flow(day, CUSTOMERS, i.amount, i.key) for day, i in there]
    out.flows = [replace(f, day=min(_bank_day(f.day), until)) for f in out.flows if f.day <= until]
    out.flows.sort(key=lambda f: (f.day, KINDS.index(f.kind), f.source or ""))
    return out


def _beyond(usual: list[tuple[_dt.date, float]], known: list[tuple[_dt.date, int]]) -> list[tuple[_dt.date, float]]:
    """What is usual less what is known to come, month by month."""
    whole: dict[Month, float] = defaultdict(float)
    for day, amount in usual:
        whole[_month(day)] += amount
    come: dict[Month, float] = defaultdict(float)
    for day, amount in known:
        come[_month(day)] += amount
    left = {m: max(0.0, 1 - come[m] / w) if w else 0.0 for m, w in whole.items()}
    return [(day, amount * left[_month(day)]) for day, amount in usual]


@dataclass(frozen=True)
class Miss:
    """How far off the count usually was, in øre, ``weeks`` after it was made."""

    weeks: int
    amount: int
    times: int


def misses(lines: list[Line], invoices: list[Invoice], start: _dt.date, at: tuple[int, ...] = (4, WEEKS)) -> list[Miss]:
    """The same count from earlier days, held against what came. What happens once is not counted as a miss."""
    moves = [m for m in moved(lines) if m[1] not in ONCE]
    if not moves:
        return []
    first = min(m[0] for m in moves)
    out = []
    for weeks in at:
        off = []
        for back in range(_TIMES):
            then = start - _dt.timedelta(7 * weeks + 28 * back)
            if (then - first).days < 180:
                break
            end = then + _dt.timedelta(7 * weeks)
            came = sum(amount for day, _, amount in moves if then < day <= end)
            off.append(abs(forecast(0, lines, invoices, then, weeks).weeks(weeks)[-1] - came))
        if len(off) >= 3:
            out.append(Miss(weeks, round(median(off)), len(off)))
    return out

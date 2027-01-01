"""Which rows of two lists are the same money, and which rows make the one sum differ from the other.

A bank statement and the ledger's bank account, or a shop's payouts and what was booked of them, hold the same amounts
under other names, on other days, and now and then as several rows on one side and one on the other. :func:`match`
puts together what belongs together, the surest first:

1. the same reference and the same amount
2. the same reference and the same sum over several rows
3. the same amount, a few days apart
4. a row and its reversal in one of the lists
5. one row that is the sum of several in the other list
6. the same reference with two amounts, and payments that all have had the same share taken off, as a fee is

What is left has nothing on the other side. Nothing is put together on a guess: when several rows could be parts of
one sum in more than one way, they are left, and whoever reads the list decides.

:func:`apart` says why two sums differ on a day. Every øre of the difference is in a row that has nothing on the other
side, in rows whose other half came after that day, or in what one half is less than the other.
"""

from __future__ import annotations

import datetime as _dt
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import combinations

LEFT, RIGHT = 0, 1
#: How a group was found, the surest first.
REFERENCE, REFERENCE_SUM, AMOUNT, REVERSED, PARTS, UNEVEN = (
    "reference", "reference_sum", "amount", "reversed", "parts", "uneven")
#: Days there can be between the two halves of the same payment.
DAYS = 5
#: Rows that are tried as parts of one sum, those nearest in time, and how many of them one sum can be made of
#: when nothing but the amounts says that they belong together.
_TRIED, _MOST_PARTS = 14, 5
#: Sums whose parts are looked for that way, the largest first. More than this is not two lists of the same money.
_MOST_SUMS = 1000
#: Rows of one amount, on one side times the other, that are weighed against each other. Beyond it the first free one
#: is taken.
_MOST_WEIGHED = 250_000
#: The largest share a fee can take, how much it can vary from one payment to the next, and how many payments have to
#: have had it taken before it is a fee and not two amounts that happen to be near each other.
_MOST_FEE, _SAME_FEE, _LEAST_FEES = 0.1, 0.001, 3


@dataclass(frozen=True)
class Row:
    """One row of a list. ``amount`` is in the smallest unit of its currency, so that sums are exact."""

    key: str
    day: _dt.date
    amount: int
    reference: str | None = None


@dataclass(frozen=True)
class Group:
    """Rows that are the same money. For a reversal one of the sides is empty."""

    left: tuple[Row, ...]
    right: tuple[Row, ...]
    how: str


@dataclass
class Matched:
    groups: list[Group] = field(default_factory=list)
    left: list[Row] = field(default_factory=list)
    right: list[Row] = field(default_factory=list)


class _Open:
    """The rows nothing has been found for yet, on both sides."""

    def __init__(self, left: Iterable[Row], right: Iterable[Row]) -> None:
        self.rows: tuple[dict[int, Row], dict[int, Row]] = (dict(enumerate(left)), dict(enumerate(right)))
        self.groups: list[Group] = []

    def take(self, left: Iterable[int], right: Iterable[int], how: str) -> None:
        mine, theirs = (tuple(self.rows[side].pop(i) for i in of) for side, of in ((LEFT, left), (RIGHT, right)))
        self.groups.append(Group(mine, theirs, how))

    def by(self, side: int, what) -> dict:
        out = defaultdict(list)
        for i, row in self.rows[side].items():
            if (name := what(row)) is not None:
                out[name].append(i)
        return out


def match(left: Iterable[Row], right: Iterable[Row], days: int = DAYS) -> Matched:
    """What belongs together in the two lists, and what has nothing on the other side."""
    rows = _Open((r for r in left if r.amount), (r for r in right if r.amount))
    _pairs(rows, lambda r: (r.reference, r.amount) if r.reference else None, None, REFERENCE)
    _same_reference(rows)
    _pairs(rows, lambda r: r.amount, days, AMOUNT)
    for side in (LEFT, RIGHT):
        _reversed(rows, side, days)
    for side in (LEFT, RIGHT):
        _parts(rows, side, days)
    _two_amounts(rows)
    for side in (LEFT, RIGHT):
        _less_a_fee(rows, side, days)
    return Matched(rows.groups, *(sorted(side.values(), key=lambda r: (r.day, r.key)) for side in rows.rows))


def _pairs(rows: _Open, what, days: int | None, how: str) -> None:
    """One row on each side with the same ``what``, those nearest in time first."""
    mine, theirs = rows.by(LEFT, what), rows.by(RIGHT, what)
    for name in mine.keys() & theirs.keys():
        for i, j in _nearest([(i, rows.rows[LEFT][i].day) for i in mine[name]],
                             [(j, rows.rows[RIGHT][j].day) for j in theirs[name]], days):
            rows.take([i], [j], how)


def _nearest(mine: list[tuple], theirs: list[tuple], days: int | None) -> list[tuple[int, int]]:
    """As many pairs as there can be, in the order of their days: what came first on one side did so on the other."""
    mine, theirs = sorted(mine, key=lambda x: (x[1], x[0])), sorted(theirs, key=lambda x: (x[1], x[0]))
    if days is None or len(mine) == len(theirs) == 1:
        near = days is None or abs((mine[0][1] - theirs[0][1]).days) <= days
        return [(a[0], b[0]) for a, b in zip(mine, theirs, strict=False)] if near else []
    if len(mine) * len(theirs) > _MOST_WEIGHED:
        return _first_free(mine, theirs, days)
    # The most pairs, and of those the fewest days between: the best of leaving out either or taking both.
    best = [[(0, 0)] * (len(theirs) + 1) for _ in range(len(mine) + 1)]
    for i in range(len(mine) - 1, -1, -1):
        for j in range(len(theirs) - 1, -1, -1):
            best[i][j] = max(best[i + 1][j], best[i][j + 1])
            apart_by = abs((mine[i][1] - theirs[j][1]).days)
            if apart_by <= days:
                found, close = best[i + 1][j + 1]
                best[i][j] = max(best[i][j], (found + 1, close - apart_by))
    out, i, j = [], 0, 0
    while i < len(mine) and j < len(theirs):
        if best[i][j] == best[i + 1][j]:
            i += 1
        elif best[i][j] == best[i][j + 1]:
            j += 1
        else:
            out.append((mine[i][0], theirs[j][0]))
            i, j = i + 1, j + 1
    return out


def _first_free(mine: list[tuple], theirs: list[tuple], days: int) -> list[tuple[int, int]]:
    out, j = [], 0
    for i, day in mine:
        while j < len(theirs) and (day - theirs[j][1]).days > days:
            j += 1
        if j < len(theirs) and (theirs[j][1] - day).days <= days:
            out.append((i, theirs[j][0]))
            j += 1
    return out


def _same_reference(rows: _Open) -> None:
    mine, theirs = rows.by(LEFT, lambda r: r.reference or None), rows.by(RIGHT, lambda r: r.reference or None)
    for name in mine.keys() & theirs.keys():
        if sum(rows.rows[LEFT][i].amount for i in mine[name]) == sum(rows.rows[RIGHT][j].amount for j in theirs[name]):
            rows.take(mine[name], theirs[name], REFERENCE_SUM)


def _reversed(rows: _Open, side: int, days: int) -> None:
    """A row and one that takes it back, in the same list. Those with the same reference first, whenever they are."""
    for named in (True, False):
        plus = rows.by(side, lambda r: _taken_back(r, named) if r.amount > 0 else None)
        minus = rows.by(side, lambda r: _taken_back(r, named) if r.amount < 0 else None)
        for name in plus.keys() & minus.keys():
            for i, j in _nearest([(i, rows.rows[side][i].day) for i in plus[name]],
                                 [(j, rows.rows[side][j].day) for j in minus[name]], None if named else days):
                both = [i, j]
                rows.take(both if side == LEFT else [], both if side == RIGHT else [], REVERSED)


def _taken_back(row: Row, named: bool):
    return abs(row.amount) if not named else (row.reference, abs(row.amount)) if row.reference else None


def _parts(rows: _Open, side: int, days: int) -> None:
    """One row in the list ``side`` that is the sum of several in the other. The largest first, as they say the most."""
    other = RIGHT if side == LEFT else LEFT
    by_day = rows.by(other, lambda r: r.day)
    for i in sorted(rows.rows[side], key=lambda i: (-abs(rows.rows[side][i].amount), i))[:_MOST_SUMS]:
        whole = rows.rows[side][i]
        near = [(j, rows.rows[other][j]) for d in range(-days, days + 1)
                for j in by_day.get(whole.day + _dt.timedelta(d), ()) if j in rows.rows[other]]
        found = _of_one_kind(near, whole) or _by_amount_alone(near, whole)
        if found:
            rows.take([i] if side == LEFT else found, found if side == LEFT else [i], PARTS)


def _of_one_kind(near: list[tuple[int, Row]], whole: Row) -> list[int] | None:
    """All the rows with one reference, or all of one day, when they make up ``whole`` and no others like them do."""
    for what in (lambda r: r.reference, lambda r: r.day):
        kinds = defaultdict(list)
        for j, r in near:
            if what(r):
                kinds[what(r)].append((j, r.amount))
        fits = [of for of in kinds.values() if len(of) > 1 and sum(a for _, a in of) == whole.amount]
        if len(fits) == 1:
            return sorted(j for j, _ in fits[0])
    return None


def _by_amount_alone(near: list[tuple[int, Row]], whole: Row) -> list[int] | None:
    """The few rows that make up ``whole``, when there is one way to do it."""
    near = [(j, r) for j, r in near if abs(r.amount) < abs(whole.amount) and (r.amount > 0) == (whole.amount > 0)]
    near = sorted(near, key=lambda x: (abs((x[1].day - whole.day).days), x[0]))[:_TRIED]
    fits = (c for size in range(2, _MOST_PARTS + 1) for c in combinations(near, size)
            if sum(r.amount for _, r in c) == whole.amount)
    only, another = next(fits, None), next(fits, None)
    return sorted(j for j, _ in only) if only and not another else None


def _two_amounts(rows: _Open) -> None:
    """One row on each side with the same reference, and not the same amount. Money goes the same way in both."""
    mine, theirs = rows.by(LEFT, lambda r: r.reference or None), rows.by(RIGHT, lambda r: r.reference or None)
    for name in mine.keys() & theirs.keys():
        if len(mine[name]) == len(theirs[name]) == 1:
            [i], [j] = mine[name], theirs[name]
            if (rows.rows[LEFT][i].amount > 0) == (rows.rows[RIGHT][j].amount > 0):
                rows.take([i], [j], UNEVEN)


def _less_a_fee(rows: _Open, side: int, days: int) -> None:
    """Rows in the list ``side`` that are in the other with one and the same share taken off."""
    other = RIGHT if side == LEFT else LEFT
    fee = _alike(sorted(_shares(rows, side, other, days)))
    # An amount with two that fit could be either of them.
    mine, theirs = Counter(a for _, a, _ in fee), Counter(b for _, _, b in fee)
    wholes, lesses = rows.by(side, lambda r: r.amount), rows.by(other, lambda r: r.amount)
    sure = [_nearest([(i, rows.rows[side][i].day) for i in wholes[a]],
                     [(j, rows.rows[other][j].day) for j in lesses[b]], days)
            for _, a, b in fee if mine[a] == theirs[b] == 1]
    # Among a great many rows there are always a few that lie near each other.
    enough = min(len(rows.rows[side]), len(rows.rows[other])) / 3
    if len(sure) >= _LEAST_FEES and sum(map(len, sure)) >= enough:
        for i, j in (pair for pairs in sure for pair in pairs):
            rows.take([i] if side == LEFT else [j], [j] if side == LEFT else [i], UNEVEN)


def _shares(rows: _Open, side: int, other: int, days: int) -> set[tuple[float, int, int]]:
    """Every share that could have been taken off an amount in ``side`` to make one in ``other`` a few days from it."""
    by_day, out = rows.by(other, lambda r: r.day), set()
    for whole in rows.rows[side].values():
        for d in range(-days, days + 1):
            for j in by_day.get(whole.day + _dt.timedelta(d), ()):
                less = rows.rows[other][j].amount
                if 0 < 1 - less / whole.amount <= _MOST_FEE:
                    out.add((1 - less / whole.amount, whole.amount, less))
    return out


def _alike(shares: list[tuple[float, int, int]]) -> list[tuple[float, int, int]]:
    """The most of ``shares``, which are in order, that are the same but for what rounding does."""
    best, first = (0, 0), 0
    for last in range(len(shares)):
        while shares[last][0] - shares[first][0] > _SAME_FEE:
            first += 1
        if last + 1 - first > best[1] - best[0]:
            best = first, last + 1
    return shares[slice(*best)]


@dataclass(frozen=True)
class Apart:
    """Why the sum of one list is another than that of the other up to a day. ``difference`` is left less right."""

    difference: int
    #: With nothing on the other side.
    left: list[Row]
    right: list[Row]
    #: Groups with a part in that time and a part outside it, and what each does to the difference.
    later: list[tuple[Group, int]]
    #: Groups that are in that time on both sides, with another amount on each.
    uneven: list[tuple[Group, int]]


def apart(found: Matched, until: _dt.date, since: _dt.date | None = None) -> Apart:
    """What makes the sums differ up to ``until``, when both lists go some days past it.

    With ``since`` it is the time from that day that counts, and both lists begin some days before it.
    """
    def within(rows: Iterable[Row]) -> list[Row]:
        return [r for r in rows if r.day <= until and (since is None or r.day >= since)]

    def summed(rows: Iterable[Row]) -> int:
        return sum(r.amount for r in within(rows))

    left, right = within(found.left), within(found.right)
    by = [(g, summed(g.left) - summed(g.right)) for g in found.groups]
    uneven = [(g, n) for g, n in by if g.how == UNEVEN and len(within(g.left)) == len(within(g.right)) == 1]
    settled = {id(g) for g, _ in uneven}
    later = [(g, n) for g, n in by if n and id(g) not in settled]
    difference = summed(left) - summed(right) + sum(n for _, n in by)
    return Apart(difference, left, right, later, uneven)

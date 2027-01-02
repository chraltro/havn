"""Two lists of the same money held against each other: what each has that the other does not."""

from __future__ import annotations

import datetime as _dt
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from havn.engine.matching import lists
from havn.engine.matching.choices import Choice, choices
from havn.engine.matching.pair import DAYS, Group, Row, apart, match
from havn.engine.utils import or_without
from havn.engine.wizard.copy import t
from havn.engine.wizard.flows.question.result import table_payload
from havn.engine.wizard.numbers import small_groups
from havn.engine.wizard.numbers.money import project_currency, symbol
from havn.engine.wizard.sources.tables import in_words
from havn.server.deps import DbConnReadOnly, get_project_dir
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.simple.base import locale_of, read_for, require_enabled

logger = logging.getLogger("havn.server.simple")

router = APIRouter()

#: Rows of each kind that the page shows, the largest first. The sums are of all of them.
MOST_SHOWN = 500
#: Months there are to choose between.
MOST_MONTHS = 36
#: Letters in the name of a list that a column can be headed by.
LONG_NAME = 20
#: Lists that are looked into for the one to open on.
MOST_TRIED = 12
#: The share of its amounts a list has to have in common with the first to be chosen for the reader.
ALIKE = 0.25

Fetch = Callable[[str, int], dict]
Ask = Callable[[str], list[list]]


@router.get("/api/simple/matching")
def get_matching(request: Request, conn: DbConnReadOnly, left: str = "", right: str = "", month: str = "") -> dict:
    """The lists there are, and what makes ``left`` differ from ``right`` in ``month``, a ``2026-12``.

    Without the two it is the bank account in the books that is used most, against the list from somewhere
    else that has most of its amounts. That is also shown in place of a list that is not there any more, and then
    ``gone`` says so.
    """
    require_enabled()
    user, locale = _require_permission(request, "read"), locale_of(request)

    def fetch(sql: str, limit: int) -> dict:
        return read_for(conn, sql, user, locale, limit=limit)

    def ask(sql: str) -> list[list]:
        return or_without([], lambda: fetch(sql, 1_000)["rows"], logger, "A list was left out")

    # A table about people is not opened row by row here either.
    kept = small_groups.kept_in(conn, get_project_dir(), user)
    found = {c.id: c for c in choices(conn, ask) if not kept(_split(c.side.table))}
    one, other = _chosen(found, left, right, ask)
    named = _called(list(found.values()), locale)
    out = {"lists": named, "left": one and one.id, "right": other and other.id, "months": [], "month": None,
           "gone": any(x and x not in found for x in (left, right)), "problem": None, "result": None}
    if not one or not other:
        return out
    try:
        return {**out, **_compared(one, other, month, named, locale, fetch)}
    except HTTPException as e:
        # What is refused is one of the lists. The choices stay, for the others.
        if e.status_code != 403:
            raise
        return {**out, "problem": "hidden"}


def _compared(one: Choice, other: Choice, month: str, named: list[dict], locale: str, fetch: Fetch) -> dict:
    months = sorted(_months(one, fetch) & _months(other, fetch), reverse=True)[:MOST_MONTHS]
    if not months:
        return {}
    asked = _as_month(month) if month else None
    chosen = asked if asked in months else months[0]
    labels = {x["id"]: x["label"] for x in named}
    page = _Page(_Span(chosen), locale, [_about(c, "match.day", labels, locale) for c in (one, other)],
                 [_about(c, "match.missing", labels, locale) for c in (one, other)])
    out = {"months": [m.strftime("%Y-%m") for m in months], "month": chosen.strftime("%Y-%m")}
    try:
        return {**out, "result": page.held_together(one, other, fetch)}
    except lists.TooMany:
        return {**out, "problem": "too_many"}


def _split(table: str) -> tuple[str, str]:
    schema, _, name = table.partition(".")
    return schema, name


def _chosen(found: dict[str, Choice], left: str, right: str, ask: Ask) -> tuple[Choice | None, Choice | None]:
    if left and left == right:
        raise HTTPException(400, "Choose two different lists")
    one = found.get(left) or next((c for c in found.values() if c.ledger and c.id != right), None)
    if not one or right in found:
        return one, found.get(right)
    elsewhere = [c for c in found.values() if not c.ledger and c.side.table.startswith("landing.") and c != one]
    alike = [(n, has, c) for c in elsewhere[:MOST_TRIED] for n, has in ask(lists.alike_sql(one.side, c.side))]
    n, has, best = max(alike, key=lambda x: x[0], default=(0, 1, None))
    # Two lists of other money would open with a large difference that is none.
    return one, best if n >= ALIKE * (has or 1) else None


def _called(found: list[Choice], locale: str) -> list[dict]:
    words = in_words(get_project_dir(), [c.side.table for c in found], locale)
    return [{"id": c.id, "label": t("match.in_books", locale, account=c.account) if c.ledger
             else f"{name}, {c.account}" if c.account else name}
            for c, name in zip(found, words, strict=True)]


def _about(choice: Choice, what: str, labels: dict[str, str], locale: str) -> str:
    """``what`` said of the list: that something is missing in it, or the heading of its days."""
    if choice.ledger:
        return t(f"{what}_in_books", locale, account=str(choice.account).split(" ")[0])
    name = labels[choice.id]
    # A heading as wide as a long name pushes the amounts off the page.
    if what == "match.day" and len(name) > LONG_NAME:
        return t("match.day_in_other", locale)
    return t(f"{what}_in", locale, list=name)


def _as_month(said: str) -> _dt.date:
    try:
        return _dt.datetime.strptime(said, "%Y-%m").date()
    except ValueError:
        raise HTTPException(400, "Unknown month") from None


def _day(value: Any) -> _dt.date:
    return _dt.date.fromisoformat(str(value)[:10])


def _months(choice: Choice, fetch: Fetch) -> set[_dt.date]:
    return {_day(m) for m, in fetch(lists.months_sql(choice.side), 2_000)["rows"]}


class _Span:
    def __init__(self, month: _dt.date):
        self.start = month
        self.until = (month + _dt.timedelta(32)).replace(day=1) - _dt.timedelta(1)

    def has(self, r: Row) -> bool:
        return self.start <= r.day <= self.until


@dataclass
class _Page:
    span: _Span
    locale: str
    #: What is said of each of the two lists.
    days: list[str]
    missing: list[str]

    def held_together(self, one: Choice, other: Choice, fetch: Fetch) -> dict:
        around = self.span.start - _dt.timedelta(DAYS), self.span.until + _dt.timedelta(DAYS)
        read = self._unhidden(fetch)
        mine, said = lists.read(one.side, "l", *around, read)
        theirs, also = lists.read(other.side, "r", *around, read)
        turned = lists.facing(mine, theirs)
        if turned:
            theirs = [Row(r.key, r.day, -r.amount, r.reference) for r in theirs]
        found, said = match(mine, theirs), {**said, **also}
        why = apart(found, self.span.until, self.span.start)
        left, right = (sum(r.amount for r in rows if self.span.has(r)) for rows in (mine, theirs))
        together = [g for g in found.groups if g.left and g.right and any(map(self.span.has, (*g.left, *g.right)))]
        return {
            "left": left / 100, "right": right / 100, "difference": why.difference / 100, "turned": turned,
            "matched": len(together), "missing": {"left": self.missing[0], "right": self.missing[1]},
            "unit": symbol(project_currency(get_project_dir())),
            "only_left": self._only(why.left, said), "only_right": self._only(why.right, said),
            "later": self._later(why.later, said), "uneven": self._uneven(why.uneven, said),
            "ends": {side: last.isoformat() for side, last, theirs_alone in (
                ("left", self._last(one, fetch), why.right), ("right", self._last(other, fetch), why.left))
                if last < self.span.until and any(r.day > last for r in theirs_alone)},
        }

    def _unhidden(self, fetch: Fetch) -> Fetch:
        """``fetch`` with nothing in place of what is hidden.

        It reads the same on every row, and would put together what does not belong together.
        """
        def read(sql: str, limit: int) -> dict:
            got = fetch(sql, limit)
            hidden = set(got.get("masked") or ())
            if hidden & {"day", "amount"}:
                raise HTTPException(403, t("refused.hidden", self.locale))
            return {"rows": [[None if c in hidden else v for c, v in zip(got["columns"], r, strict=True)]
                             for r in got["rows"]]}
        return read

    def _last(self, choice: Choice, fetch: Fetch) -> _dt.date:
        return _day(fetch(lists.days_sql(choice.side), 1)["rows"][0][0])

    def _only(self, rows: list[Row], said: dict) -> dict:
        largest = sorted(rows, key=lambda r: (-abs(r.amount), r.day, r.key))[:MOST_SHOWN]
        lines = [(r.day.isoformat(), said[r.key][0], r.reference, said[r.key][1], r.amount / 100)
                 for r in sorted(largest, key=lambda r: (r.day, r.key))]
        return self._table(lines, ("day", "text", "reference", "voucher_number", "amount"), rows)

    def _later(self, groups: list[tuple[Group, int]], said: dict) -> dict:
        """The halves that are in this month while the other half is in another."""
        lines = []
        for g, by in sorted(groups, key=lambda x: -abs(x[1]))[:MOST_SHOWN]:
            rows = (*g.left, *g.right)
            text = next((said[r.key][0] for r in rows if said[r.key][0]), None)
            if not g.left or not g.right:
                text = ", ".join(x for x in (text, t("match.reversed", self.locale)) if x)
            voucher = next((said[r.key][1] for r in rows if said[r.key][1]), None)
            days = [min(r.day for r in side).isoformat() if side else None for side in (g.left, g.right)]
            lines.append((*days, text, voucher, by / 100))
        return self._table(lines, ("left_day", "right_day", "text", "voucher_number", "amount"), groups)

    def _uneven(self, groups: list[tuple[Group, int]], said: dict) -> dict:
        """The same payment with two amounts, such as one that a fee was taken off."""
        lines = []
        for g, by in sorted(groups, key=lambda x: (-abs(x[1]), x[0].left[0].day))[:MOST_SHOWN]:
            [one], [other] = g.left, g.right
            text, voucher = (next((said[r.key][n] for r in (one, other) if said[r.key][n]), None) for n in (0, 1))
            lines.append((one.day.isoformat(), text, voucher, one.amount / 100, other.amount / 100, by / 100))
        return self._table(lines, ("day", "text", "voucher_number", "left_amount", "right_amount", "amount"), groups)

    def _table(self, lines: list[tuple], names: tuple[str, ...], all_of: list) -> dict:
        """``lines`` as the page draws them, without the columns that are empty in all of them."""
        keep = [i for i, n in enumerate(names) if n == "amount" or any(line[i] is not None for line in lines)]
        money = dict.fromkeys(("amount", "left_amount", "right_amount"), "DECIMAL(18,2)")
        kinds = {**money, "day": "DATE", "left_day": "DATE", "right_day": "DATE"}
        days = {"left_day": self.days[0], "right_day": self.days[1]}
        said = {"amount": "apart"} if "left_amount" in names else {}
        words = {n: days.get(n) or t(f"match.column.{said.get(n, n)}", self.locale) for n in names}
        got = {"columns": [names[i] for i in keep], "column_types": [kinds.get(names[i], "VARCHAR") for i in keep],
               "rows": [[line[i] for i in keep] for line in lines], "row_count": len(all_of),
               "truncated": len(all_of) > len(lines)}
        table = table_payload(got, words, None, self.locale, ["amount"])
        whole = sum(x[1] if isinstance(x, tuple) else x.amount for x in all_of)
        return {**table, "sum": whole / 100}

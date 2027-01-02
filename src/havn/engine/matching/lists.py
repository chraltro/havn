"""The two lists that are held against each other: which table each is in, and what its columns are.

A list is some rows of a table with a day and an amount. What else there is helps: a reference that stands on both
sides, such as a KID, an invoice number or a payout's id, and a text for people to know the row by. :func:`columns`
says which columns those most likely are, from their names and types, and whoever sets the lists up can say otherwise.

The rows are read as the person who asks.
"""

from __future__ import annotations

import datetime as _dt
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from typing import Any

from havn.clock import as_date
from havn.engine.matching.pair import Row, match
from havn.engine.utils import quote_identifier, quote_text
from havn.engine.wizard.numbers import money
from havn.engine.wizard.numbers.due_dates import DUE

#: Rows of one list. With more, a shorter time has to be chosen.
MOST_ROWS = 200_000

_DATE = re.compile(r"^(DATE|TIMESTAMP)", re.IGNORECASE)
_NUMBER = re.compile(r"^(DECIMAL|DOUBLE|FLOAT|REAL|BIGINT|INTEGER|HUGEINT)", re.IGNORECASE)
#: The day something was entered, before the day it was created, changed or is about.
_DAYS = (r"^(posted|posting|booked|booking|voucher|transaction|payout|bokf\w*|bilags?|utbetal\w*)_?(date|day|dato)$",
         r"^(date|dato|day|dag)$", r"(paid|payment|arriv\w*|betal\w*|invoice|order|faktura|ordre)", r".")
_NOT_A_DAY = re.compile(r"creat|updat|chang|modif|load|sync|opprett|endret", re.IGNORECASE)
#: What is moved before what is left of it or was part of it.
_AMOUNTS = (r"^(net|netto)(_?(amount|beløp|belop))?$", r"^(amount|beløp|belop|sum)$", r"(amount|beløp|belop)", r".")
_AMOUNT = re.compile(r"(^|_)(amount|beløp|belop)(_|$)", re.IGNORECASE)
_NOT_THE_AMOUNT = re.compile(r"outstand|balance|saldo|vat|mva|fee|gebyr|excl|ex_|utest|discount|rabatt", re.IGNORECASE)
#: What can stand on both sides, the one most made for it first.
_REFERENCES = (r"^kid(_|$)", r"^(payout|payment|utbetaling\w*|betaling\w*)_?(id|no|nr|number|nummer)$",
               r"(^|_)(reference|referanse|ref)$", r"^(invoice|faktura)_?(no|nr|number|nummer)$",
               r"^(order|ordre)_?(no|nr|number|nummer)$")
_TEXTS = (r"(description|text|tekst|beskrivelse|narrative|message|melding)",
          r"(comment|kommentar|memo|note)", r"name|navn")


@dataclass(frozen=True)
class Side:
    """One of the two lists. ``where`` keeps the rows whose column holds the value: one account of the ledger."""

    table: str
    day: str
    amount: str
    reference: str | None = None
    text: str | None = None
    where: tuple[str, str] | None = None
    #: Money in is negative here and positive in the other list.
    opposite: bool = False
    #: The voucher a row stands on, and the column that is true for what the books opened with.
    voucher: str | None = None
    opening: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(self).items() if v not in (None, False)}

    @classmethod
    def from_dict(cls, said: dict[str, Any]) -> Side:
        where = said.get("where")
        return cls(**{**said, "where": tuple(str(x) for x in where) if where else None})


class TooMany(ValueError):
    """A list with more rows than :data:`MOST_ROWS` in the time that was asked for."""


def columns(named: list[tuple[str, str]]) -> dict[str, str | None] | None:
    """Which of a table's columns are the day, the amount, the reference and the text. None when it has no money."""
    days = [c for c, kind in named if _DATE.match(kind) and not DUE.search(c)]
    numbers = [c for c, kind in named if _NUMBER.match(kind) and (money.amount_column(c, None) or _AMOUNT.search(c))]
    day = _first(_DAYS, [c for c in days if not _NOT_A_DAY.search(c)])
    amount = _first(_AMOUNTS, [c for c in numbers if not _NOT_THE_AMOUNT.search(c)]) or _first(_AMOUNTS, numbers)
    if not day or not amount:
        return None
    words = [c for c, kind in named if kind.upper().startswith("VARCHAR")]
    return {"day": day, "amount": amount, "reference": _first(_REFERENCES, [c for c, _ in named]),
            "text": _first(_TEXTS, words)}


def _first(patterns: tuple[str, ...], among: list[str]) -> str | None:
    for pattern in patterns:
        for name in among:
            if re.search(pattern, name, re.IGNORECASE):
                return name
    return None


def sql(side: Side, start: _dt.date, until: _dt.date) -> str:
    day = f"CAST({quote_identifier(side.day)} AS DATE)"
    amount = f"CAST(ROUND({quote_identifier(side.amount)} * {-100 if side.opposite else 100}) AS BIGINT)"
    others = ", ".join(f"{f'CAST({quote_identifier(c)} AS VARCHAR)' if c else 'NULL'} AS {name}" for c, name in (
        (side.reference, "reference"), (side.text, "said"), (side.voucher, "voucher")))
    return (f"SELECT {day} AS day, {amount} AS amount, {others} FROM {_from(side)} "
            f"WHERE {day} BETWEEN DATE '{start.isoformat()}' AND DATE '{until.isoformat()}' "
            f"AND {quote_identifier(side.amount)} IS NOT NULL{_kept(side)} ORDER BY 1, 3, 2, 4, 5")


def months_sql(side: Side) -> str:
    """The months the list has rows in."""
    day = f"CAST({quote_identifier(side.day)} AS DATE)"
    return (f"SELECT DISTINCT CAST(DATE_TRUNC('month', {day}) AS DATE) AS month FROM {_from(side)} "
            f"WHERE {day} IS NOT NULL AND {quote_identifier(side.amount)} IS NOT NULL{_kept(side)}")


def days_sql(side: Side) -> str:
    """The last day the list has a row on."""
    return (f"SELECT MAX(CAST({quote_identifier(side.day)} AS DATE)) AS day FROM {_from(side)} "
            f"WHERE {quote_identifier(side.amount)} IS NOT NULL{_kept(side)}")


def alike_sql(side: Side, other: Side) -> str:
    """How many of the amounts in ``other`` are in ``side`` too, whichever way each of them counts, and how many
    it has."""
    def amount(s: Side) -> str:
        return f"ABS(CAST(ROUND({quote_identifier(s.amount)} * 100) AS BIGINT))"

    return (f"SELECT COUNT(DISTINCT {amount(other)}) FILTER ({amount(other)} IN "
            f"(SELECT {amount(side)} FROM {_from(side)} "
            f"WHERE {quote_identifier(side.amount)} IS NOT NULL{_kept(side)})) AS alike, "
            f"COUNT(DISTINCT {amount(other)}) AS has FROM {_from(other)} WHERE TRUE{_kept(other)}")


def _from(side: Side) -> str:
    return ".".join(quote_identifier(p) for p in side.table.split(".", 1))


def _kept(side: Side) -> str:
    kept = ""
    if side.where:
        kept = f" AND CAST({quote_identifier(side.where[0])} AS VARCHAR) = {quote_text(side.where[1])}"
    return kept + (f" AND {quote_identifier(side.opening)} IS NOT TRUE" if side.opening else "")


def read(side: Side, name: str, start: _dt.date, until: _dt.date,
         fetch: Callable[[str, int], dict]) -> tuple[list[Row], dict[str, tuple[str | None, str | None]]]:
    """The rows of a list from ``start`` to ``until``, and the text and the voucher of each by its key.

    ``name`` begins the keys.
    """
    got = fetch(sql(side, start, until), MOST_ROWS + 1)["rows"]
    if len(got) > MOST_ROWS:
        raise TooMany(f"{side.table} has more than {MOST_ROWS} rows in this time")
    rows, said = [], {}
    for n, (day, amount, reference, text, voucher) in enumerate(got):
        rows.append(Row(f"{name}{n}", as_date(day), int(amount), (reference or "").strip() or None))
        said[rows[-1].key] = (text, voucher)
    return rows, said


def facing(left: list[Row], right: list[Row]) -> bool:
    """Whether money in on one side is money out on the other: more amounts are found again with the sign turned.

    With as many either way, as when a fee is taken off every one of them, it is the way more of them belong together.
    """
    mine = Counter(r.amount for r in left)
    same, turned = (sum((mine & Counter(way * r.amount for r in right)).values()) for way in (1, -1))
    if turned == same:
        same, turned = (len(match(left, [replace(r, amount=way * r.amount) for r in right]).groups) for way in (1, -1))
    return turned > same

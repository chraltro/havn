"""The same line twice on one order, said under the number it is in.

It can be a customer who wanted the same thing twice, or a line somebody typed or a program sent two times. Nothing here
decides which: the number is not changed, and the order is named so that a person can look at it.
"""

from __future__ import annotations

import datetime as _dt
import logging
import re
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from havn.engine.utils import error_place, quote_relation
from havn.engine.wizard import warehouse
from havn.engine.wizard.numbers import past_balances
from havn.engine.wizard.saved import answers

logger = logging.getLogger("havn.wizard.repeated")

#: As many orders as are named; the rest are counted.
NAMED = 3
_ORDER = re.compile(r"^(order|ordre)s?_?(number|no|nr|nummer)$", re.IGNORECASE)
_LINE = re.compile(r"^(line|linje)_?(number|no|nr|nummer|id)$", re.IGNORECASE)
_WHAT = re.compile(r"^(product|produkt|item|vare|sku)(_?(name|navn|id|number|nr))?$", re.IGNORECASE)
#: What a line is worth, or how much of it there is: without either two lines cannot be held against each other.
_WORTH = re.compile(r"amount|belop|beløp|price|pris|quantity|antall|sales|cost|profit", re.IGNORECASE)
_STAMP = re.compile(r"_at$|^_", re.IGNORECASE)


def text(orders: Iterable[str], locale: str, most: int = 2) -> str | None:
    """The sentence about ``orders``, the ones to look at first. ``most`` is how many times a line is there."""
    from havn.engine.wizard.copy import t

    found = [str(o) for o in dict.fromkeys(orders)]
    if not found:
        return None
    times = t("repeated.twice" if most == 2 else "repeated.times", locale)
    if len(found) == 1:
        return t("repeated.one", locale, order=found[0], times=times)
    if len(found) > NAMED:
        return t("repeated.many", locale, count=len(found), names=", ".join(found[:NAMED]), times=times, more=len(found) - NAMED)
    return t("repeated.some", locale, count=len(found), names=f"{', '.join(found[:-1])} {t('repeated.and', locale)} {found[-1]}", times=times)


def in_rows(columns: list[str], rows: list, locale: str, masked: Iterable[str] = ()) -> str | None:
    """:func:`text` of the rows behind a number, when they are the lines of orders."""
    hidden = {m.lower() for m in masked}
    order = next((i for i, c in enumerate(columns) if _ORDER.search(c)), None)
    if order is None or columns[order].lower() in hidden or not any(_WHAT.search(c) for c in columns):
        return None
    told = [i for i, c in enumerate(columns) if not _LINE.search(c)]
    counted = Counter(tuple(r[i] for i in told) for r in rows if r[order] is not None)
    twice = {key: n for key, n in counted.items() if n > 1}
    return text((key[told.index(order)] for key in twice), locale, max(twice.values(), default=2))


def _tables(conn, beneath: set[str]) -> tuple[str, str, str, str, str, list[str]] | None:
    """``(table of lines, table of orders, the column they share, the order's number, its date, what a line is told by)``."""
    held: dict[str, list[tuple[str, str]]] = {}
    for schema, table, column, kind in warehouse.every_column(conn):
        held.setdefault(f"{schema}.{table}".lower(), []).append((column, kind))
    for name in sorted(beneath):
        columns = [c for c, _ in held.get(name, [])]
        if not any(_LINE.search(c) for c in columns) or not any(_WHAT.search(c) for c in columns) or not any(_WORTH.search(c) for c in columns):
            continue
        for other in sorted(beneath - {name}, key=len):
            # The lines of shop_order are in shop_order_line.
            theirs = dict(held.get(other, []))
            shared = next((c for c in theirs if c in columns and c.lower().endswith("_id")), None)
            number = next((c for c in theirs if _ORDER.search(c)), None)
            day = next((c for c, kind in theirs.items() if kind.upper().startswith(("DATE", "TIMESTAMP")) and not _STAMP.search(c)), None)
            if name.startswith(other) and shared and number and day:
                return name, other, shared, number, day, [c for c in columns if not _LINE.search(c) and not _STAMP.search(c)]
    return None


def said(conn, project_dir: Path | None, answer: dict, user: dict, locale: str, start: _dt.date | None, end: _dt.date | None) -> str | None:
    """:func:`text` of the orders from ``start`` up to ``end`` under ``answer``, those with the most in them first."""
    if project_dir is None or start is None or end is None:
        return None
    try:
        found = _tables(conn, past_balances.raw_tables(project_dir, answer))
        if found is None:
            return None
        lines, orders, shared, number, day, told = found
        worth = next((c for c in told if re.search(r"amount|belop|beløp|sales", c, re.IGNORECASE)), None)

        same = ", ".join(f"l.{quote_relation(c)}" for c in told)
        sql = (f"SELECT o.{quote_relation(number)} AS {quote_relation(number)}, MAX(twice.times) AS times FROM (SELECT {same}, COUNT(*) AS times, "
               f"{f'SUM(l.{quote_relation(worth)})' if worth else '0'} AS worth FROM {quote_relation(lines)} AS l GROUP BY ALL HAVING COUNT(*) > 1) AS twice "
               f"JOIN {quote_relation(orders)} AS o ON o.{quote_relation(shared)} = twice.{quote_relation(shared)} WHERE o.{quote_relation(day)} >= DATE '{start}' AND o.{quote_relation(day)} < DATE '{end}' "
               f"GROUP BY 1 ORDER BY SUM(twice.worth) DESC, 1")
        got = answers.read_rows(conn, sql, user)
        if answers.masked_columns(conn, project_dir, sql, got["columns"], user):
            return None
        return text((r[0] for r in got["rows"]), locale, max((int(r[1]) for r in got["rows"]), default=2))
    except Exception as e:  # noqa: BLE001 - the number still shows, without a word about its lines
        logger.info("The lines behind %s could not be looked at: %s", answer.get("slug"), error_place(e))
        return None

"""One number for the front page before anybody has asked for one.

Worked out from the shapes the connectors give (:data:`library.PROVIDES`)
while the page is read, so nothing is saved and nothing has to be undone: the
last day of a web shop, otherwise the last whole month of the books.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path

from havn.engine.currency import project_currency
from havn.engine.wizard import house, warehouse
from havn.engine.wizard.numbers import money, yesterday
from havn.engine.wizard.saved import answers

logger = logging.getLogger("havn.wizard")

#: A web shop whose last order is older than this is told of by the month.
RECENT_DAYS = 7

_SHOP = ("bronze.shop_order", "order_date")
_BOOKS = ("bronze.acc_invoice", "invoice_date")


def following(source: str) -> dict:
    """The choices that make an answer of the number: the same column by the same date, per day for a shop and per month for the books."""
    table, day = _SHOP if source == "shop" else _BOOKS
    return {"metric": f"fields:{table}:amount_ex_vat", "day": day, "step": "day" if source == "shop" else "month"}


def _seen(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "wizard" / "first_number"


def on_front(project_dir: Path, first: bool) -> bool:
    """Whether the number belongs on the front page: before the ``first`` answer, and from then on where it has stood.
    A workspace that had answers before it got one is left as it was."""
    return first or _seen(project_dir).is_file()


def stands(project_dir: Path) -> None:
    """Remember that the number has been on the front page. It stays there until somebody takes it away."""
    at = _seen(project_dir)
    if not at.is_file():
        try:
            at.parent.mkdir(parents=True, exist_ok=True)
            at.touch()
        except OSError:
            logger.debug("No note of the first number", exc_info=True)


def _month_before(day: date) -> tuple[date, date]:
    end = day.replace(day=1)
    return (end - timedelta(days=1)).replace(day=1), end


def shown(conn, project_dir: Path, user: dict, today: date, locale: str = "nb", wanted: bool = False) -> dict | None:
    """``{"from", "start", "end", "value", "unit", "yesterday", "left", "than_usual"}``, read as ``user``. None when there is nothing to show, or somebody took it away.
    ``wanted`` is for somebody who has asked for it, wherever it stands."""
    if not wanted and not house.load(project_dir)["first_number"]:
        return None
    columns = warehouse.source_columns(conn)

    def read(table: str, day: str, start: date, end: date) -> tuple[float, date] | None:
        ((value, last),) = answers.read_rows(
            conn, f"SELECT SUM(amount_ex_vat), CAST(MAX({day}) AS VARCHAR) FROM {table} WHERE {day} >= $start AND {day} < $end",
            user, params={"start": start.isoformat(), "end": end.isoformat()})["rows"]
        try:
            return float(value), date.fromisoformat(str(last)[:10])
        except (TypeError, ValueError):
            return None  # no rows, or a number this reader does not see

    def days(table: str, day: str, end: date) -> list[tuple]:
        return [tuple(r) for r in answers.read_rows(
            conn, f"SELECT CAST({day} AS VARCHAR), SUM(amount_ex_vat) FROM {table} WHERE {day} >= $start AND {day} < $end GROUP BY 1",
            user, params={"start": (end - timedelta(weeks=9)).isoformat(), "end": end.isoformat()})["rows"]]

    for table, day in (_SHOP, _BOOKS):
        if not {day, "amount_ex_vat"} <= set(columns.get(table, ())):
            continue
        source = "shop" if table == _SHOP[0] else "books"
        start, end = _month_before(today)
        if source == "shop" and (recent := read(table, day, today - timedelta(days=RECENT_DAYS), today)):
            start, end = recent[1], recent[1] + timedelta(days=1)
            if end < today and any(kind == source and yesterday.loaded_day(conn, entry) == today for _, entry, (kind, _, _) in yesterday.sources_of(project_dir)):
                # Everything up to today is loaded, so nothing was sold yesterday.
                return {"from": source, "start": (today - timedelta(days=1)).isoformat(), "end": today.isoformat(), "value": 0.0,
                        "unit": money.symbol(project_currency(project_dir)), "yesterday": True, "left": None, "than_usual": None}
        elif not read(table, day, start, end) and (older := read(table, day, date(1900, 1, 1), end)):
            start, end = _month_before((older[1].replace(day=28) + timedelta(days=4)).replace(day=1))
        if got := read(table, day, start, end):
            return {"from": source, "start": start.isoformat(), "end": end.isoformat(), "value": got[0],
                    "unit": money.symbol(project_currency(project_dir)), "yesterday": source == "shop" and end == today,
                    "left": yesterday.left(conn, user, start, got[0], money.symbol(project_currency(project_dir)), locale) if source == "shop" and end - start == timedelta(days=1) else None,
                    "than_usual": yesterday.usual(days(table, day, end), start, money.symbol(project_currency(project_dir)), locale) if source == "shop" else None}
    return None

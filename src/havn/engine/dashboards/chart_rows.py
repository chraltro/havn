"""The rows and series every chart of an answer is put together from.

Shared by a chart per name and over time (:mod:`.pictures`) and one with a series per name (:mod:`.split`).
"""

from __future__ import annotations

from decimal import Decimal
from itertools import pairwise
from typing import Any

from havn.engine.wizard.numbers import money

#: Colours that are told apart at once. More names than this are only shown where someone asked for them.
COLOURS = 8
#: Names a split shows at once: as many as there are colours, else the first ``MOST`` and the rest together.
MOST = 6
#: Names in the rest that are listed when someone opens it, and the most numbers they may come to.
LEFT = 200
LEFT_CELLS = 4000
PANELS = 3
#: In one panel the smaller number has to be visible beside the larger.
FAR_APART = 50
#: Rows read to split an answer; more than this is no chart.
READ = 100_000
#: So many names are sent along for a page that can show all of them.
EVERY = 1000
#: With more names than this, all of them are a list of bars whatever the chart is.
PIECES = 40


def _size(values: list) -> float:
    return max((abs(float(v)) for v in values if v is not None), default=0.0)


def panels(names: list[str], values: dict[str, list], units: dict[str, str | None]) -> dict[str, int]:
    """Which panel each metric is drawn in; one that there is no room for is not in it."""
    out: dict[str, int] = {}
    held: list[tuple[str | None, float, float]] = []
    for name in names:
        size, own = _size(values[name]), units.get(name)
        for i, (their, low, high) in enumerate(held):
            low, high = (min(low, size), max(high, size)) if size else (low, high)
            if their == own and (low == 0 or high / low <= FAR_APART):
                held[i], out[name] = (their, low, high), i
                break
        else:
            if len(held) < PANELS:
                out[name] = len(held)
                held.append((own, size, size))
    return out


def full_of_gaps(values: list) -> bool:
    """Whether a line of ``values`` would be loose ends: a third or more is missing here and there, between its first
    and its last. A number that is there every third month is missing by its nature, and one that began late is whole.
    """
    at = [i for i, v in enumerate(values) if v is not None]
    if len({b - a for a, b in pairwise(at)}) < 2:
        return False
    places = at[-1] - at[0] + 1
    return 3 * (places - len(at)) >= places


def order_of(reader, dim: str) -> tuple[str, str]:
    """``(order, metric)``: whether the names of ``dim`` stand by a number, lowest (``asc``) or highest first
    (``desc``), or in an order of their own, such as age bands (``own``)."""
    if sorted_by(reader, dim):
        return "own", reader.metric
    terms = reader.ordering({dim, *reader.spec.metrics})
    if not terms:
        return "desc", reader.metric
    if terms[0].field == dim:
        return "own", reader.metric
    return ("asc" if terms[0].direction == "asc" else "desc"), terms[0].field


def sorted_by(reader, dim: str) -> str | None:
    """Another column the names of ``dim`` are to stand by: customers "sorted by city"."""
    dims = [d for d in reader.spec.dimensions if d != dim]
    first = next(iter(reader.ordering({dim, *dims, *reader.spec.metrics})), None)
    return first.field if first is not None and first.field in dims else None


def shown_unit(reader, name: str) -> str | None:
    """What stands after a number of ``name``: what it counts, or the currency of an amount."""
    return money.units(reader.answer, reader.metrics, reader.locale, reader.currency).get(name)


def series_of(reader, metric: str, **more: Any) -> dict:
    return {"name": metric, "metric": metric, "unit": shown_unit(reader, metric), "type": reader.types.get(metric.lower()),
            "panel": 0, "mark": "column", "rest": False, **more}


def usable(reader, got: dict, names: list[str]) -> dict[str, list]:
    """The columns of ``names`` that hold numbers. A mask on the second number hides that one, not the first."""
    from havn.engine.dashboards.reader import Unreadable, plain_number

    out: dict[str, list] = {}
    at = {c.lower(): i for i, c in enumerate(got["columns"])}
    for name in names:
        try:
            out[name] = [plain_number(row[at[name.lower()]]) for row in got["rows"]]
        except Unreadable:
            if name == reader.metric:
                raise
    return out


def every_place(rows: list[list], grain: str | None) -> list[list]:
    """``rows`` with an empty one where the data has no period."""
    from havn.engine.dashboards.reader import filled_in as fill
    from havn.engine.dashboards.reader import to_day

    if not grain or not rows:
        return rows
    held = {to_day(row[0]): row for row in rows}
    empty = [None] * (len(rows[0]) - 1)
    return [held.get(day) or [day, *empty] for day, _ in fill([(d, None) for d in held], grain)]


def made_of(names: list, rows: list[list]) -> dict | None:
    """What the rest is made of, the largest first: a name for each column of ``rows``."""
    if not names:
        return None
    size = [sum(abs(float(row[i])) for row in rows if row[i] is not None) for i in range(len(names))]
    most = max(1, min(LEFT, LEFT_CELLS // max(1, len(rows))))
    listed = sorted(range(len(names)), key=lambda i: -size[i])[:most]
    return {"names": [names[i] for i in listed], "rows": [[row[i] for i in listed] for row in rows],
            "more": len(names) - len(listed)}


def left_over(whole: Any, shown: list) -> Any:
    """``whole`` less what is shown, with the noise a float subtraction leaves taken off."""
    left = whole - sum((v for v in shown if v is not None), type(whole)(0))
    return left if isinstance(left, Decimal) or abs(left) > abs(whole) * 1e-9 else 0

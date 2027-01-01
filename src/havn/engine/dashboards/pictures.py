"""What a chart of an answer is drawn from: rows along an axis, and one or more series.

The simple view's answer page, its tiles, its front page and its reports all
draw this one shape, so that they show the same numbers::

    {"form", "x", "grain", "rows": [[along, number, ...], ...],
     "series": [{"name", "metric", "unit", "panel", "mark", "rest"}],
     "names", "shown", "ends", "order"}

Numbers in different units, or so far apart that one would lie flat, go in
panels of their own under each other. Two scales in one chart are easy to
misread, so that is only done when someone has asked for one chart: a series
with ``"axis": "right"`` is then read against a scale of its own. Where a split
has more names than colours, the first ones are shown and the rest is the
whole minus them, so that the pieces always add up to the figure above. That
takes a number that can be added up; for a share or an average the rest is
left out, and ``names`` against ``shown`` says so. How many are shown and what
becomes of the rest can both be chosen, and a chosen number is never cut.

Over time, a further number in a panel of its own that is missing here and there
is not drawn, and ``gaps`` names it: loose ends of a line say nothing.

``left`` holds what the rest is made of, ``{"names", "rows", "more"}`` with a
row per place along the axis, for the pages whose reader may open it.

Everything is read through :class:`.reader.Reader`, so masks and row policies hold.
"""

from __future__ import annotations

from typing import Any

from sqlglot import exp

from havn.engine.ai.spec import OrderTerm, QuerySpec, spec_of
from havn.engine.dashboards.chart_rows import (
    EVERY,
    every_place,
    full_of_gaps,
    panels,
    series_of,
    usable,
)
from havn.engine.dashboards.forms import SPLITS, adds_up, asked_rows, axes_of, drawn_metrics, form_named
from havn.engine.dashboards.per_name import per_name
from havn.engine.dashboards.reader import to_day
from havn.engine.dashboards.split import split
from havn.engine.wizard.plans import parts
from havn.engine.wizard.plans.plan import bounds
from havn.geo.gazetteer import known_places

#: Charts that show what the names come to together, and so have a piece for those that are not shown.
OF_ALL = ("waterfall", "treemap")
#: Names down a heat map. They have a row each and need no colour of their own, so there is room for more.
ROWS_OF_COLOUR = 12
#: Charts whose pieces have a size, and none for a number below zero.
ABOVE_ZERO = ("treemap", "funnel", "stacked_area")


def figure_of(answer: dict, metrics: dict, total: int | None, drawn: dict | None = None,
              rows: int | None = None) -> dict | None:
    """What the one number above a list is of, so that it is never read as something it is not.

    ``{"kind": "all", "count", "adds"}`` for the whole list, added up (``adds``) or worked out as one, such as a margin.
    ``{"kind": "listed", "count", "value", "of"}`` when the question named how many it wants: ``value`` is those
    together, ``of`` how many there are.
    ``{"kind": "none"}`` when the names have no number together, such as the highest price of each.
    ``total`` is how many names there are, None when nobody counted, ``drawn`` the bars of the ones shown, and ``rows``
    how many of them someone chose here.
    """
    name = spec_of(answer).metric
    if total is not None and total < 2:
        return None
    adds = adds_up(answer, metrics, name)
    metric = metrics.get(name)
    tree = parts.expression(metric.measure) if metric is not None and not adds else None
    found = parts.aggregates(tree) if tree is not None else []
    if found and all(isinstance(a, (exp.Max, exp.Min, exp.ArgMax, exp.ArgMin, exp.AnyValue, exp.First, exp.Last)) for a in found):
        return {"kind": "none"}
    at = next((i for i, s in enumerate(drawn["series"], 1) if s["metric"] == name), None) if drawn else None
    if adds and at and drawn["form"] == "bars" and not drawn.get("rest") and (rows or asked_rows(answer)) and drawn["shown"] < drawn["names"]:
        shown = [row[at] for row in drawn["rows"] if row[at] is not None]
        if shown:
            return {"kind": "listed", "count": len(shown), "value": sum(shown[1:], shown[0]), "of": drawn["names"],
                    "order": drawn.get("order") or "desc", "ends": drawn.get("ends")}
    return {"kind": "all", "count": total, "adds": adds}


def asks_which(answer: dict) -> bool:
    """Whether the question is which of the names it is ("the best seller", "who bought the least").

    The answer is then a name: the first in the answer's order, and what stands
    large. All of them together is another number, and is said after it.
    """
    spec = QuerySpec.from_dict(answer["spec"])
    first = next(iter(spec.order_by), None)
    if len(spec.dimensions) != 1 or first is None or first.field != spec.metrics[0]:
        return False
    return asked_rows(answer) == 1 or first.direction == "asc"


def all_or_none(value: Any, answer: dict) -> str | None:
    """``"all"`` or ``"none"`` for a share that is the whole or nothing of it: 100 % looks like a number and says none."""
    if value is None or [float(b) if b is not None else None for b in bounds(answer)] != [0, 100]:
        return None
    return {0: "none", 100: "all"}.get(round(float(value), 6))  # type: ignore[call-overload]


def along_time(reader, form: str) -> bool:
    """Whether ``form`` of the answer has time along its axis."""
    if form in ("bars", "pie") or not reader.grain:
        return False
    return not (form in SPLITS and reader.spec.dimensions) or axes_of(reader.answer)[0] == reader.grain


def picture(reader, form: str, r=None, grain: str | None = None, rows: int | None = None, together: bool = False, *,
            series: int | None = None, along: int | None = None, rest: str | None = None,
            way: str | None = None) -> dict | None:
    """The chart of ``reader``'s answer as ``form`` over ``r``, with time per ``grain``; None when there is nothing to draw.

    ``rows`` is how many bars or slices to show; without it the number the question named, or :data:`.per_name.BARS`. ``series``
    is how many names someone chose to have a colour each, ``along`` how many along the axis beside them, and ``rest``
    what they chose for the others (:data:`.forms.RESTS`). A reader that ``opens`` gets the same chart of every name in ``all`` where
    this one shows only some, and what else the answer says of each in ``beside``. ``together`` when someone asked for one chart, whatever its
    numbers count. ``way`` is the chart they are to be drawn as, where that is another than the usual one for ``form``.
    """
    dims = reader.spec.dimensions
    if form in ("bars", "pie"):
        return _each_name(reader, form, r, rows, rest, way)
    if form in SPLITS and dims and way == "heatmap":
        # What the others come to together would be the darkest row, and say nothing.
        return split(reader, form, r, grain, series or ROWS_OF_COLOUR, along, rest or "out")
    if form in SPLITS and dims:
        return split(reader, form, r, grain, series, along, rest)
    if form in ("column", "line", "combo", "stacked") and reader.grain:
        return over_time(reader, form, r, grain or str(reader.grain), together)
    return None


def _each_name(reader, form: str, r, rows: int | None, rest: str | None, way: str | None) -> dict | None:
    if way == "map":
        # There is room for every place, and the others together are nowhere.
        return per_name(reader, form, r, rows or asked_rows(reader.answer) or EVERY, rest or "out")
    rest = rest or ("together" if way in OF_ALL else None)
    return per_name(reader, form, r, rows, rest, steps=way == "waterfall")


def as_way(drawn: dict | None, way: str) -> dict | None:
    """``drawn`` with ``way`` as its ``kind``, the chart somebody chose for the answer, where its numbers were drawn in
    that form. One that they cannot be drawn as is in ``not_as``."""
    if not drawn or way == drawn["form"] or form_named(way) != drawn["form"]:
        return drawn
    return {**drawn, "not_as" if no_place_in(drawn, way) else "kind": way}


def no_place_in(drawn: dict, way: str | None) -> bool:
    """Whether ``way`` has no room for some of the numbers behind ``drawn``, as they are less than nothing, or for any
    of its names, as none of them is on the map."""
    if way == "map":
        return not known_places([row[0] for row in drawn["rows"]], drawn["x"])[0]
    if way == "treemap" and not drawn["adds"]:
        return True
    return way in ABOVE_ZERO and any(v is not None and v < 0 for row in drawn["rows"] for v in row[1:])


def over_time(reader, form: str, r, grain: str, together: bool = False) -> dict | None:
    """Every number of the answer per ``grain``."""
    names = drawn_metrics(reader.answer)
    got = reader.rows(reader.sql(r, metrics=names, dimensions=[], grain=grain, order_by=[OrderTerm(grain, "desc")]))
    got["rows"] = every_place([[to_day(row[0]), *row[1:]] for row in reversed(got["rows"]) if row[0] is not None], grain)
    values = usable(reader, got, names)
    drawn = panels([n for n in names if n in values and any(v is not None for v in values[n])], values, reader.units)
    gaps = [] if together else [n for n, panel in drawn.items() if panel and full_of_gaps(values[n])]
    if gaps:
        drawn = panels([n for n in drawn if n not in gaps], values, reader.units)
    if not drawn or not got["rows"]:
        return None
    if form == "stacked" and (any(min((v for v in values[n] if v is not None), default=0) < 0 for n in drawn) or set(drawn.values()) != {0}):
        # A pile only says something when all of it is one kind of amount, and nothing is taken away.
        form = "column"
    # One chart has room for two scales, one on each side.
    right = {n for n, panel in drawn.items() if panel == 1} if together else set()
    series = []
    for i, (name, panel) in enumerate(drawn.items()):
        # A share has no length of its own to stand up from zero with, beside amounts that do.
        line = form == "line" or (form == "combo" and i > 0) or (reader.units.get(name) == "%" and len(set(drawn.values())) > 1)
        # Columns of two scales beside each other would be held against each other.
        line = line or name in right
        series.append(series_of(reader, name, panel=max(panel - 1, 0) if right else panel, **({"axis": "right"} if name in right else {}),
                              mark="line" if line else "stack" if form == "stacked" else "column"))
    return {"form": form, "x": grain, "grain": grain, "series": series, "names": None, "shown": None, "order": "own",
            "rows": [[row[0], *(values[n][i] for n in drawn)] for i, row in enumerate(got["rows"])],
            **({"gaps": [{"metric": n} for n in gaps]} if gaps else {})}

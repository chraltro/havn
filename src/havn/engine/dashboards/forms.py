"""How a widget is drawn, and which forms suit what it holds.

A *form* is what a person chooses between: a figure, a line, columns, a split
shown as stacks or lines, bars per name, a pie, or a table. It is stored as the
``widget_type`` and ``chart_type`` every widget has, so the two front ends mean
the same thing by it. What a chart of an answer is drawn from is worked out in
:mod:`.pictures`.
"""

from __future__ import annotations

import re
from typing import Any

from havn.engine.ai.spec import spec_of
from havn.engine.dashboards.widget import config_of
from havn.engine.wizard.numbers import own_words
from havn.engine.wizard.plans import parts
from havn.engine.wizard.saved.answers import RESULT_ROW_CAP
from havn.geo.gazetteer import level_of, looks_like_places

#: Lengths of time a tile can show its numbers in, shortest first.
STEPS = ("day", "week", "month", "quarter", "year")

#: Forms that show one series per name: ``lines`` is a line for each, and ``line`` one for all of them together.
SPLITS = ("stacked", "grouped", "stacked100", "lines")
#: Forms whose pieces are read as parts of a sum.
SUMS = ("stacked", "stacked100", "pie")
FORMS = ("figure", "line", "column", "combo", *SPLITS, "bars", "pie", "table")
SIZES = ("small", "wide", "full")

#: Grid columns of a dashboard, and what a narrow, a wide and a full tile take of them.
GRID_COLUMNS = 24
WIDTH = {"small": 8, "wide": 16, "full": GRID_COLUMNS}
HEIGHT = {"figure": 4, **{f: 5 for f in FORMS if f != "figure"}}

#: How high the chart of a tile is drawn in the simple view, when somebody chose that. The engineer view has the grid for it.
HEIGHTS = ("low", "high")
#: Forms with a height of their own: as many lines as there are rows, or one number.
_NO_HEIGHT = ("figure", "bars", "table", "text")

_STORED = {"figure": ("kpi", None), "line": ("chart", "line"), "column": ("chart", "bar"), "combo": ("chart", "combo"),
           "stacked": ("chart", "stacked"), "grouped": ("chart", "grouped"), "stacked100": ("chart", "stacked100"),
           "lines": ("chart", "line"), "bars": ("chart", "hbar"), "pie": ("chart", "pie"), "table": ("table", None)}
#: Other charts of the same numbers as a form, and whether they need parts that add up. They are chosen like a form is.
CHARTS_OF = {"area": ("line", False), "stacked_area": ("stacked", True), "heatmap": ("grouped", False),
             "bar": ("bars", False), "waterfall": ("bars", True), "treemap": ("bars", True), "funnel": ("bars", False),
             "map": ("bars", False), "donut": ("pie", True)}
#: All that a person or the language model can ask for.
WAYS = (*FORMS, *CHARTS_OF)
_LINES = {"line", "area", "sparkline"}
_COLUMNS = {"bar", "waterfall"}
_BARS = {"hbar", "treemap", "funnel", "map"}
_SAME = {"stacked": "stacked", "stacked_area": "stacked", "grouped": "grouped", "stacked100": "stacked100",
         "combo": "combo", "heatmap": "grouped", "pie": "pie", "donut": "pie"}
#: What a chart of several series is with only one.
_OF_SEVERAL = {"stacked": "bar", "grouped": "bar", "stacked100": "bar", "combo": "bar", "stacked_area": "area"}
#: Charts of one number, and charts of the rows of an answer as they are.
_OF_FIGURE = {"gauge", "progress", "bullet"}
_OF_ROWS = {"scatter", "bubble", "sankey", "histogram", "radar", "boxplot"}

#: Rows of a table or bars on a tile, at most.
MAX_ROWS = 500

#: Leaving out this many names or fewer saves no room worth the question of which they are, however few are shown.
SPARE = 2
#: Names in an order of their own, such as weekdays, months or hours, that are always all shown.
OWN_ORDER = 31


def stored_as(form: str) -> tuple[str, str | None]:
    """``(widget_type, chart_type)`` for ``form``. ``lines`` is also told apart in the widget's settings: :func:`with_form`."""
    return ("chart", form) if form in CHARTS_OF else _STORED[form]


def form_named(way: str) -> str:
    """The form whose numbers ``way`` shows: a donut has those of a pie."""
    return CHARTS_OF[way][0] if way in CHARTS_OF else way


def way_of(form: str, chart: Any) -> str:
    """``form``, or the chart of the same numbers that was chosen for it."""
    return chart if chart in CHARTS_OF and CHARTS_OF[chart][0] == form else form


def with_form(config: dict, way: str) -> dict:
    """``config`` of a widget shown as ``way``."""
    kept = {k: v for k, v in config.items() if k not in ("split", "perName")}
    if way == "lines":
        return {**kept, "split": True}
    # Columns of an answer with both names and time are over time, unless the names were chosen.
    return {**kept, "perName": True} if form_named(way) == "bars" and way in _COLUMNS else kept


def form_of(widget: dict, *, timed: bool) -> str | None:
    """The form nearest to how ``widget`` is stored; None for one that shows no data.

    ``timed`` says whether its first column is a point in time: vertical bars
    per customer are bars per name.
    """
    kind, chart = widget.get("widget_type"), widget.get("chart_type")
    if kind == "kpi" or (kind == "chart" and chart in _OF_FIGURE):
        return "figure"
    if kind == "chart":
        if chart in _LINES:
            if not timed:
                return "bars"
            return "lines" if config_of(widget).get("split") else "line"
        if chart in _COLUMNS:
            return "column" if timed and not config_of(widget).get("perName") else "bars"
        return "bars" if chart in _BARS else _SAME.get(str(chart), "table")
    return "table" if kind == "table" else None


def drawn_as(widget: dict, form: str, *, timed: bool, drawn: str | None = None) -> tuple[str, str | None]:
    """``(widget_type, chart_type)`` that ``widget`` is drawn as in both views, when its numbers are read as ``form``.

    A form says which numbers there are. Several charts can show the same ones: a donut is a pie with a hole, and an
    area is a line. The chart someone picked is the one that is drawn, and never the usual one for its form instead.
    ``drawn`` is what the numbers could be drawn as, where they say no to the form itself, such as a pie of losses.
    """
    kind, chart = widget.get("widget_type"), str(widget.get("chart_type"))
    if drawn and drawn != form:
        return stored_as(drawn)
    wanted = form_of(widget, timed=timed) if kind == "chart" else None
    if wanted == form and (chart in _LINES | _COLUMNS | _BARS | _OF_FIGURE | _OF_ROWS or chart in _SAME):
        return "chart", chart
    # Names it does not have: the points in time are drawn as the slices or bars that were asked for.
    if timed and wanted in ("pie", "bars") and form in ("column", "line"):
        return "chart", chart
    # Nothing to stack or to stand beside each other is still an area or columns over time, whatever the answer's own chart is.
    if timed and chart in _OF_SEVERAL and form in ("column", "line"):
        return "chart", _OF_SEVERAL[chart]
    return stored_as(form)


# ---------------------------------------------------------------------------
# What an answer holds
# ---------------------------------------------------------------------------


def _chart(shape: dict) -> dict:
    chart = shape.get("chart")
    return chart if isinstance(chart, dict) else {}


def _names(value: Any) -> list[str]:
    return [str(v) for v in (value if isinstance(value, list) else [value]) if v]


def metrics_of(shape: dict) -> list[str]:
    """The answer's metrics, the ones its chart is of first."""
    named = spec_of(shape).metrics
    first = [m for m in _names(_chart(shape).get("y")) if m in named]
    return [*dict.fromkeys(first), *(m for m in named if m not in first)]


def drawn_metrics(answer: dict) -> list[str]:
    """Those of :func:`metrics_of` a chart over time has: one that is told in a sentence is not drawn too."""
    names = metrics_of(answer)
    return [*names[:1], *(m for m in names[1:] if m not in own_words.told(answer))]


def axes_of(shape: dict) -> tuple[str | None, str | None]:
    """``(along, split)``: what stands along the axis of the answer's chart and what makes its series,
    each the length of time or a dimension. The chart's own words decide where they fit the answer."""
    spec, chart = spec_of(shape), _chart(shape)
    dims, grain = spec.dimensions, spec.grain
    x, series = chart.get("x"), chart.get("series")
    if grain and not (x in dims and series == grain):
        return grain, series if series in dims else next((d for d in dims if d != x), dims[0] if dims else None)
    if grain:
        return x, grain
    along = x if x in dims else next((d for d in dims if d != series), None)
    return along, series if series in dims and series != along else next((d for d in dims if d != along), None)


def names_of(shape: dict) -> str | None:
    """The dimension of a chart with one bar or slice per name."""
    dims = spec_of(shape).dimensions
    chart = _chart(shape)
    return next((chart[k] for k in ("x", "series") if chart.get(k) in dims), dims[0] if dims else None)


def adds_up(shape: dict, metrics: dict | None = None, name: str | None = None) -> bool:
    """Whether the answer's number for a whole is the sum of its parts. Only then can parts be stacked or make a pie.

    A share, an average or a count of different things is not. ``metrics`` are
    the definitions; without them only a number in percent is known to be none.
    """
    name = name or next(iter(metrics_of(shape)), "")
    if name == next(iter(spec_of(shape).metrics), None):
        unit = shape.get("unit")
        if any("%" in str(u) for u in (unit.values() if isinstance(unit, dict) else [unit])):
            return False
    metric = (metrics or {}).get(name)
    return metric is None or parts.is_sum(metric.measure)


def forms_for(shape: dict, metrics: dict | None = None) -> list[str]:
    """The forms an answer can take, from its ``spec``; with the metrics' definitions, only those that are true of them."""
    spec = spec_of(shape)
    dims, several = spec.dimensions, len(spec.metrics) > 1
    forms = ["figure"]
    if spec.grain:
        forms += ["column", "line"]
        if several and not dims:
            forms += ["combo", "stacked"]
    if dims and (spec.grain or len(dims) > 1):
        forms += SPLITS if spec.grain else SPLITS[:3]
    if dims:
        forms += ["bars", "pie"]
    if any(f in SUMS for f in forms) and not all(
            adds_up(shape, metrics, m) for m in (metrics_of(shape)[:1] if dims else metrics_of(shape))):
        forms = [f for f in forms if f not in SUMS]
    return [*forms, "table"]


def ways_for(shape: dict, metrics: dict | None = None) -> list[str]:
    """Everything an answer can be shown as: its forms, each followed by the other charts of the same numbers."""
    adds = adds_up(shape, metrics)
    others = [(chart, of) for chart, (of, sums) in CHARTS_OF.items() if adds or not sums]
    return [way for form in forms_for(shape, metrics) for way in (form, *(chart for chart, of in others if of == form))]


def default_form(shape: dict, metrics: dict | None = None) -> str:
    """The form that shows the question: what the answer's own chart is, as far as its numbers can be drawn that way."""
    spec, chart = spec_of(shape), _chart(shape)
    dims, grain, kind = spec.dimensions, spec.grain, str(chart.get("type") or "")
    can = forms_for(shape, metrics)
    if kind in ("table", "pie", "combo") and kind in can:
        return kind
    if dims:
        # One number per name: the chart has names along its axis and nothing that splits them.
        if not chart and grain and shape.get("origin") == "by_hand":
            # Whoever put the number together chose both the name and the month, and sees both.
            kind = "stacked"
        elif not chart or (chart.get("x") in dims and not chart.get("series")) or not (grain or len(dims) > 1):
            return "bars"
        wanted = {"line": "lines", "bar": "stacked"}.get(kind, kind)
        return next((f for f in (wanted, "lines", "grouped") if f in can), "bars")
    if grain:
        return kind if kind in ("line", "stacked") and kind in can else "column"
    return "figure"


def own_way(shape: dict, metrics: dict | None = None) -> str:
    """:func:`default_form`, or the other chart of the same numbers that somebody chose for the answer."""
    form = default_form(shape, metrics)
    way = way_of(form, _chart(shape).get("kind"))
    return way if way in ways_for(shape, metrics) else form


def chart_as(shape: dict, way: str) -> dict:
    """The answer's own chart as ``way``: what :func:`own_way` reads back as that."""
    return {**_as_form(shape, form_named(way)), **({"kind": way} if way in CHARTS_OF else {})}


def _as_form(shape: dict, form: str) -> dict:
    spec = spec_of(shape)
    dims, grain = spec.dimensions, spec.grain
    kept = {k: v for k, v in _chart(shape).items() if k not in ("type", "kind", "x", "series")}
    if form in ("table", "combo", "pie"):
        return {**kept, "type": form, **({"x": dims[0]} if form == "pie" and dims else {})}
    if dims and form == "bars":
        return {**kept, "type": "bar", "x": dims[0]}
    if dims:
        return {**kept, "type": "line" if form == "lines" else form, "x": grain or dims[0], "series": dims[0] if grain else dims[-1]}
    return {**kept, "type": form if form in ("line", "stacked") else "bar"}


def own_ways(shape: dict, metrics: dict | None = None) -> list[str]:
    """What an answer's own chart can be shown as. Its figure stands above whichever it is, and one line for
    all the names together is a form a tile can have, not the answer."""
    return [w for w in ways_for(shape, metrics)
            if w != "figure" and own_way({**shape, "chart": chart_as(shape, w)}, metrics) == w]


def offered(ways: list[str], shape: dict, now: str, drawn: dict | None = None) -> list[str]:
    """The ones of ``ways`` a person is asked to choose between: a map is only there where the names are places.

    ``now`` is how it is shown already, and ``drawn`` the picture of it, where the names can be read.
    """
    names = names_of(shape)
    if "map" not in ways or now == "map" or names is None or level_of(names):
        return ways if names or now == "map" else [w for w in ways if w != "map"]
    along = [row[0] for row in drawn["rows"]] if drawn and drawn.get("x") == names else []
    return ways if looks_like_places(along, names) else [w for w in ways if w != "map"]


def default_size(form: str) -> str:
    return "small" if form in ("figure", "bars", "pie", "table") else "wide"


def fit_form(shape: dict, form: Any, metrics: dict | None = None) -> str:
    """``form`` when the data can take it, else the one havn would pick."""
    return str(form) if form in forms_for(shape, metrics) else default_form(shape, metrics)


def fit_way(shape: dict, way: Any, metrics: dict | None = None) -> str:
    """As :func:`fit_form`, where another chart of the same numbers can be asked for too."""
    return str(way) if way in ways_for(shape, metrics) else own_way(shape, metrics)


def _count(value: Any) -> int | None:
    return min(value, MAX_ROWS) if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _asked_last(shape: dict) -> int | None:
    """How many the question named from the other end as well ("the 3 largest and the 3 smallest")."""
    return _count(_chart(shape).get("bottom"))


#: Forms someone asks for by name, and does not get another one instead of without being told.
NAMED = ("pie", "stacked100", "stacked", "combo")


def why_not(shape: dict, form: str, metrics: dict | None = None) -> str | None:
    """Why an answer cannot be drawn as ``form``, as the last part of a text's id; None when it can."""
    if form in forms_for(shape, metrics):
        return None
    spec = spec_of(shape)
    if form in SUMS and not adds_up(shape, metrics):
        return "share"
    if form == "combo" or (form == "stacked" and not spec.dimensions):
        return "time" if not spec.grain else "one"
    return "whole"


def asked_rows(shape: dict) -> int | None:
    """How many rows the question named ("the 20 largest"), from both ends together; None when it named no number."""
    spec, top, last = spec_of(shape), _chart(shape).get("top"), _asked_last(shape)
    if not top and not last and not spec.grain and spec.dimensions:
        top = spec.limit if (spec.limit or RESULT_ROW_CAP) < RESULT_ROW_CAP else None
    top = _count(top)
    return min((top or last) + last, MAX_ROWS) if last else top


def spare(most: int) -> int:
    """How many names more than ``most`` are still shown whole: a cut hides at least half as many as it leaves."""
    return max(SPARE, most // 2)


def ends(shape: dict, total: int, order: str, most: int, rows: int | None = None) -> tuple[int, int]:
    """``(from the start, from the end)``: how many of ``total`` names in ``order`` are shown.

    ``rows`` is a number someone chose here, and goes before the question's. Where nobody named one it is ``most``,
    but a list in an order of its own is whole, and so is one that would lose only a few names: :func:`spare`.
    """
    asked, last = rows or asked_rows(shape), _asked_last(shape)
    if asked is None:
        whole = total <= most + spare(most) or (order == "own" and total <= OWN_ORDER)
        return (total if whole else most), 0
    if asked >= total:
        return total, 0
    if not last:
        return asked, 0
    # Someone who chose another number of rows here still gets some from each end.
    last = min(last, asked // 2) if rows else min(last, asked - 1)
    return asked - last, last


def cut(items: list, shown: tuple[int, int]) -> list:
    """``items`` with only the ends :func:`ends` says."""
    first, last = shown
    return [*items[:first], *(items[-last:] if last else [])]


def few(items: list, most: int, order: str | None = None, both: Any = None) -> list:
    """``items`` where there is room for ``most``: whole where that is a few names more, or a year of months, and
    with both ends where both were asked for."""
    if len(items) <= most + spare(most) or (order == "own" and len(items) <= 12):
        return list(items)
    return cut(items, (most - most // 2, most // 2) if both else (most, 0))


#: The orders someone can give the names on a tile: by the number, largest or smallest first, or by the name.
ORDERS = ("desc", "asc", "name")
#: Forms whose names stand one after the other, so that their order can be chosen.
ORDERED = ("bars", "pie", "table")


def orders_for(shape: dict, form: str | None) -> list[str]:
    """The orders a tile shown as ``form`` can have its names in; none where there are no names, or time decides."""
    spec = spec_of(shape)
    if form not in ORDERED or not spec.dimensions or (form == "table" and spec.grain):
        return []
    return list(ORDERS)


def order_of(widget: dict) -> str | None:
    """The order someone chose for a widget's names; None leaves it to the answer."""
    chosen = config_of(widget).get("order")
    return chosen if chosen in ORDERS else None


def with_order(config: dict, order: Any) -> dict:
    """``config`` with the order of a tile's names; anything that is none of :data:`ORDERS` gives the answer's own back."""
    kept = {k: v for k, v in config.items() if k != "order"}
    return {**kept, "order": order} if order in ORDERS else kept


def ordered(shape: dict, order: str | None) -> dict:
    """The answer ``shape`` with its names in ``order``: by its first number, or by the name they are split by."""
    spec = shape.get("spec") or {}
    dims, metrics = spec.get("dimensions") or [], spec.get("metrics") or []
    if order not in ORDERS or not dims or not metrics:
        return shape
    term = {"field": str(dims[0]), "direction": "asc"} if order == "name" else {"field": str(metrics[0]), "direction": order}
    return {**shape, "spec": {**spec, "order_by": [term]}}


#: What becomes of the names a chart does not show one by one: added together as one piece, or left out.
RESTS = ("together", "out")


def rest_of(widget: dict) -> str | None:
    """What someone chose for the names that are not shown; None leaves it to the chart."""
    chosen = config_of(widget).get("rest")
    return chosen if chosen in RESTS else None


def with_rest(config: dict, rest: Any) -> dict:
    """``config`` with what becomes of the rest; anything that is none of :data:`RESTS` leaves it to the chart again."""
    kept = {k: v for k, v in config.items() if k != "rest"}
    return {**kept, "rest": rest} if rest in RESTS else kept


def along_of(widget: dict) -> int | None:
    """How many names someone chose to have along the axis of a chart that also splits them."""
    return _count(config_of(widget).get("along"))


def chosen_rows(widget: dict) -> int | None:
    """How many rows, bars, slices or series someone chose, whatever the question named."""
    return _count(config_of(widget).get("rows"))


def rows_of(widget: dict, shape: dict) -> int | None:
    """How many rows a widget shows of its answer: what someone chose, else what the question named.

    How numbers are spread is not seen in the largest of them, so a histogram is of all it can hold.
    """
    return chosen_rows(widget) or asked_rows(shape) or (MAX_ROWS if widget.get("chart_type") == "histogram" else None)


def size_of(position: dict | None) -> str:
    try:
        width = float((position or {}).get("w") or 0)
        return "full" if width >= GRID_COLUMNS else "wide" if width > GRID_COLUMNS / 2 else "small"
    except (TypeError, ValueError):
        return "small"


def height_of(widget: dict, form: str | None) -> str | None:
    """The height somebody chose for a tile: "" for the usual one, and None for a form that has its own."""
    if form is None or form in _NO_HEIGHT:
        return None
    chosen = config_of(widget).get("height")
    return chosen if chosen in HEIGHTS else ""


def with_height(config: dict, height: str) -> dict:
    """``config`` with the height a tile's chart is drawn in; an empty one is the usual."""
    kept = {k: v for k, v in config.items() if k != "height"}
    return {**kept, "height": height} if height else kept


def steps_for(shape: dict) -> list[str]:
    """What an answer with a time in it can be shown per: its own length of time and every longer one.

    A shorter one is not there: rows per month hold nothing about a week.
    """
    grain = spec_of(shape).grain
    return list(STEPS[STEPS.index(grain):]) if grain in STEPS else []


def fit_step(shape: dict, step: Any) -> str | None:
    """``step`` when the data can be shown per it, else the answer's own; None without a time."""
    steps = steps_for(shape)
    return str(step) if step in steps else steps[0] if steps else None


#: How a title says which length of time it is per.
_PER = {
    "nb": {"day": "dag", "week": "uke", "month": "måned", "quarter": "kvartal", "year": "år"},
    "en": {"day": "day", "week": "week", "month": "month", "quarter": "quarter", "year": "year"},
}


def title_per(title: str, own: str | None, step: str | None, locale: str) -> str:
    """``title`` with "per month" as "per year" when a tile shows its answer per year."""
    words = _PER.get(locale, _PER["en"])
    if not own or not step or own == step or own not in words:
        return title
    return re.sub(rf"\b(per|og|and) {words[own]}\b", lambda m: f"{m[1]} {words[step]}", title)


def title_rows(title: str, asked: int | None, rows: int | None) -> str:
    """``title`` with "the 20 largest" as "the 5 largest" when a tile shows five of them."""
    if not asked or not rows or asked == rows:
        return title
    return re.sub(rf"(?<![\d.,]){asked}(?![\d.,%])", str(rows), title, count=1)

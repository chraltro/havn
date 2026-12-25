"""How a widget is drawn, and which forms suit what it holds.

A *form* is what a person chooses between: a figure, a line, columns, bars
per name, or a table. It is stored as the ``widget_type`` and ``chart_type``
every widget has, so the two front ends mean the same thing by it.
"""

from __future__ import annotations

from typing import Any

FORMS = ("figure", "line", "column", "bars", "table")
SIZES = ("small", "wide")

#: Grid columns of a dashboard, and what a small and a wide tile take of them.
GRID_COLUMNS = 24
WIDTH = {"small": 8, "wide": 16}
HEIGHT = {"figure": 4, "line": 5, "column": 5, "bars": 5, "table": 5}

_STORED = {"figure": ("kpi", None), "line": ("chart", "line"), "column": ("chart", "bar"),
           "bars": ("chart", "hbar"), "table": ("table", None)}
_LINES = {"line", "area", "stacked_area", "sparkline"}
_COLUMNS = {"bar", "grouped", "stacked", "stacked100", "combo", "waterfall"}
_BARS = {"hbar", "pie", "donut", "treemap", "funnel"}


def stored_as(form: str) -> tuple[str, str | None]:
    """``(widget_type, chart_type)`` for ``form``."""
    return _STORED[form]


def form_of(widget: dict, *, timed: bool) -> str | None:
    """The form nearest to how ``widget`` is stored; None for one that shows no data.

    ``timed`` says whether its first column is a point in time: vertical bars
    per customer are bars per name.
    """
    kind, chart = widget.get("widget_type"), widget.get("chart_type")
    if kind == "kpi" or (kind == "chart" and chart in ("gauge", "progress", "bullet")):
        return "figure"
    if kind == "chart":
        if chart in _LINES:
            return "line" if timed else "bars"
        if chart in _COLUMNS:
            return "column" if timed else "bars"
        return "bars" if chart in _BARS else "table"
    return "table" if kind == "table" else None


def forms_for(shape: dict) -> list[str]:
    """The forms an answer can take, from its ``spec``."""
    spec = shape.get("spec") or {}
    forms = ["figure"]
    if spec.get("grain"):
        forms += ["column", "line"]
    if spec.get("dimensions"):
        forms.append("bars")
    return [*forms, "table"]


def default_form(shape: dict) -> str:
    """Per customer or product: bars. Over time: what the answer's own chart is. A single number: a figure."""
    spec = shape.get("spec") or {}
    kind = str((shape.get("chart") or {}).get("type") or "")
    if spec.get("dimensions"):
        return "bars"
    if spec.get("grain"):
        return "line" if kind == "line" else "column"
    return "figure"


def default_size(form: str) -> str:
    return "wide" if form in ("line", "column") else "small"


def fit_form(shape: dict, form: Any) -> str:
    """``form`` when the data can take it, else the one havn would pick."""
    return str(form) if form in forms_for(shape) else default_form(shape)


def size_of(position: dict | None) -> str:
    try:
        return "wide" if float((position or {}).get("w") or 0) > GRID_COLUMNS / 2 else "small"
    except (TypeError, ValueError):
        return "small"

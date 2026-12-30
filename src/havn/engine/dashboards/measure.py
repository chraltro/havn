"""The number itself first, and how far it has moved beside it.

An answer that sets this year against last year may name the change first. Over a chart the change alone is read as
the number it is a change of, so the number stands large and the change after it, as on every other tile.
"""

from __future__ import annotations

import re
from typing import Any

from havn.engine.dashboards.look import which_year
from havn.engine.dashboards.naming import mid
from havn.engine.wizard.numbers.figures import percent_of


def _close(a: Any, b: Any) -> bool:
    a, b = float(a), float(b)
    return abs(a - b) <= max(abs(a), abs(b), 1.0) * 1e-6


def _said(label: Any) -> tuple[str, str | None]:
    """What a number is called without the unit after it, and which of the years it is of."""
    return which_year(re.sub(r"\s*\([^()]*\)\s*$", "", str(label or "")))


def _mid(name: str | None) -> str | None:
    return mid(name) if name else None


def measure_first(got: dict, label: str | None, unit: str | None) -> dict:
    """What changes in ``got`` when one of its other numbers is the same one a year earlier; nothing when none is.

    ``label`` and ``unit`` are of the figure it has now. A result beside the revenue and the costs it is worked out
    from stays: neither of those is the other a year before.
    """
    value = got.get("value")
    also = [a for a in got.get("also") or [] if a.get("value") is not None and not a.get("when")]
    named = {a["metric"]: _said(a.get("label") or a["metric"]) for a in also}
    before = [a for a in also if named[a["metric"]][1] == "before"]
    if value is None or got.get("lead") or len(before) != 1:
        return {}
    then = before[0]
    called = named[then["metric"]][0]

    def moved(now: Any, rest: list[dict]) -> dict:
        return {"also": rest, "year_change": None, "change": {
            "kind": "beside", "difference": now - then["value"], "previous": then["value"], "label": then.get("label"),
            "percent": percent_of(now - then["value"], then["value"]), "now": [None, None], "then": [None, None]}}

    for a in also:
        if a is then or named[a["metric"]][0] != called or a.get("unit") != then.get("unit"):
            continue
        difference = a["value"] - then["value"]
        share = percent_of(difference, then["value"]) if unit == "%" and a.get("unit") != "%" else None
        if _close(value, difference) or share is not None and _close(value, share):
            return {"value": a["value"], "metric": a["metric"], "label": a.get("label"), "called": _mid(a.get("label")), "unit": a.get("unit"),
                    **moved(a["value"], [x for x in got["also"] if x is not a and x is not then])}
    if _said(label)[0] == called and unit == then.get("unit"):
        return moved(value, [x for x in got["also"] if x is not then])
    return {}

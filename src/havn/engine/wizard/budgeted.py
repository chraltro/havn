"""A figure held against the budget its answer has beside it.

There are three numbers and a share: what it was, what was planned, how far apart they are, and how much of the plan that
is. An answer is about the first of them or about the third, and which of the two is seen in the numbers themselves.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from havn.engine.rounding import exact, rounded


def against(answer: dict, metrics: dict, value: Any, total: Callable[[str], Any], locale: str,
            same_months: Callable[[str], bool] = lambda _: True) -> dict | None:
    """The answer's own budget, and how far what it is a budget of is from it, or None when it has none.

    ``total`` reads one of the answer's numbers for the dates ``value`` is of. ``deviates`` when ``value`` is that
    difference already, as in an answer about the deviation: what it is the difference between then stands in
    ``actual``, and nothing is taken from it once more. Nothing where the two have not the ``same_months``: the
    difference would be of the missing months.
    """
    from havn.engine.wizard import money
    from havn.engine.wizard.flows.new_question import _json_value
    from havn.engine.wizard.missing import _AGAINST, _planned_names
    from havn.engine.wizard.plan import column_labels

    names, planned = [str(m) for m in answer["spec"].get("metrics") or []], _planned_names(answer, metrics)
    found = next((n for n in names[1:] if n.lower() in planned), None)
    if value is None or found is None or names[0].lower() in planned or not same_months(found):
        return None
    was = total(found)
    if not was:
        return None
    was, value = exact(was), exact(value)
    actual, name, deviates = value, names[0], False
    for other in (n for n in names[1:] if n.lower() not in planned):
        held = total(other)
        if held is not None and abs(abs(rounded(exact(held) - was, 2)) - abs(rounded(value, 2))) <= Decimal("0.01"):
            actual, name, deviates = exact(held), other, True
            break
    labels = column_labels(answer, locale)
    if not deviates and _AGAINST.search(labels.get(name.lower()) or name.replace("_", " ")):
        # A share of a budget, or a deviation from it, is not an amount to hold against it.
        return None
    diff = actual - was

    def called(metric: str) -> str | None:
        said = labels.get(metric.lower())
        return money.named(said, "kr") if said else None

    return {"value": _json_value(was), "difference": _json_value(diff), "percent": float(diff) / float(was) * 100 if was > 0 else None,
            "actual": _json_value(actual), "label": called(name), "budget_label": called(found), "deviates": deviates}

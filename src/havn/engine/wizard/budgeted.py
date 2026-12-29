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


def sides(answer: dict, metrics: dict) -> tuple[str, str] | None:
    """The two of the answer's numbers that it holds against each other: a number and its budget, or this year and the one before."""
    from havn.engine.wizard.missing import _planned_names
    from havn.engine.wizard.parts import expression

    names = [str(m) for m in (answer.get("spec") or {}).get("metrics") or [] if str(m) in metrics]
    if found := next((metrics[n].apart for n in names if metrics[n].apart), None):
        added = {str(expression(metrics[n].measure)).lower(): n for n in reversed(names)}
        of = [added.get(f"sum({column})") for column in found[1:]]
        if None not in of:
            return of[0], of[1]
    planned = _planned_names(answer, metrics)
    ours, theirs = next((n for n in names if n.lower() not in planned), None), next((n for n in names if n.lower() in planned), None)
    return (ours, theirs) if ours and theirs else None


def counted(answer: dict, metrics: dict, columns: list[str], rows: list, locale: str) -> str | None:
    """The names that have only one of the two, and are in how far apart they are all the same: "Uten varegruppe har ikke
    budsjett, men er regnet med i avviket." ``rows`` are all of those the figure is of."""
    from havn.engine import differences
    from havn.engine.dashboards import numbered
    from havn.engine.wizard.copy import t
    from havn.engine.wizard.plan import column_labels

    held, at = sides(answer, metrics), [c.lower() for c in columns]
    dims = [str(d) for d in (answer.get("spec") or {}).get("dimensions") or []]
    if held is None or not dims or not {n.lower() for n in (*held, *dims)} <= set(at):
        return None
    labels, said = column_labels(answer, locale), []
    where = [at.index(d.lower()) for d in dims]
    shown = [numbered.names({r[i] for r in rows}, d in (answer.get("numbered") or []), locale, d) for i, d in zip(where, dims)]
    for has, lacks in (held, held[::-1]):
        alone = [r for r in rows if r[at.index(has.lower())] and r[at.index(lacks.lower())] is None]
        if not alone or len(alone) == len(rows):
            continue
        names = [" / ".join(str(s.get(r[i], r[i])) for i, s in zip(where, shown) if r[i] is not None) for r in alone[:differences.NAMED]]
        word = differences._low(labels.get(lacks.lower()) or lacks.replace("_", " "))
        said.append(t(f"budget.counted_{'one' if len(alone) == 1 else 'more'}", locale, rows=differences.named([n for n in names if n], len(alone), locale), lacks=word))
    return " ".join(x[:1].upper() + x[1:] for x in said) or None

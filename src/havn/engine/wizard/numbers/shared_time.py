"""A change that is not the difference between the two numbers beside it, because one of them covers a longer time.

Sales of the last twelve months, the same months a year earlier and the change between them: where the data has no year
before the first of the months, the change leaves that month out and the sales do not. Each number is right and the row
does not add up, which is said under it.
"""

from __future__ import annotations

from typing import Any

from sqlglot import exp

from havn.engine.semantic import MetricDef
from havn.engine.utils import number_in
from havn.engine.wizard.copy import t
from havn.engine.wizard.plans.parts import expression

#: What a rounded amount may be off by.
_OFF = 0.006


def _added(node: Any) -> str | None:
    return node.this.name.lower() if isinstance(node, exp.Sum) and isinstance(node.this, exp.Column) else None


def _held_against(measure: str) -> tuple[str, str] | None:
    """``("sales", "before")`` for ``SUM(sales) FILTER (WHERE before IS NOT NULL) - SUM(before)``."""
    tree = expression(measure)
    if not isinstance(tree, exp.Sub) or not isinstance(tree.this, exp.Filter):
        return None
    one, other = _added(tree.this.this), _added(tree.expression)
    return (one, other) if one and other else None


def said(names: list[str], metrics: dict[str, MetricDef], table: dict, locale: str) -> str | None:
    """The sentence for a table with the metrics ``names``, when one of its rows does not add up."""
    here = {n.lower(): metrics[n] for n in names if n in metrics}
    at = {c["name"].lower(): i for i, c in enumerate(table["columns"]) if not c.get("hidden")}
    for name, metric in here.items():
        if not (sides := _held_against(metric.measure)):
            continue
        sums = {_added(expression(m.measure)): n for n, m in here.items() if m.model == metric.model}
        found = [sums.get(side) for side in sides]
        if not all(n in at for n in (name, *found)):
            continue
        rows = [[number_in(row[at[n]]) for n in (*found, name)] for row in table["rows"]]
        if any(None not in row and abs(row[0] - row[1] - row[2]) > _OFF + 1e-9 * abs(row[0]) for row in rows):
            labels = [table["columns"][at[n]].get("label") or n.replace("_", " ") for n in (*found, name)]
            return t("shared_time", locale, **dict(zip(("one", "other", "change"), labels)))
    return None

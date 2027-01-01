"""A control of one sum holds for every number of the answer that the sum is a part of.

An answer with sales, hours and what is left has a control of the sales and one of the hours. What is left is made of
the same two columns, so it is checked by them too, and nobody has to write them once more.
"""

from __future__ import annotations

from typing import Any

from havn.engine.ai.spec import spec_of
from havn.engine.wizard.plans.parts import aggregates, expression
from havn.engine.wizard.plans.plan import MAX_CONTROLS, metrics_in


def shared_controls(plan: dict) -> dict:
    """``plan`` with the controls of a part given to each further metric of the answer that it is a part of."""
    asked = [str(m) for m in spec_of(plan.get("answer")).metrics]
    controls = plan.get("controls")
    if len(asked) < 2 or not isinstance(controls, list) or not all(isinstance(c, dict) for c in controls):
        return plan
    defined = {name: m for name, m in metrics_in(plan).items() if name in asked}
    known = [(c, of, _part(c, defined.get(of))) for c in controls for of in [str(c.get("metric") or asked[0])]]
    added = [c for metric in defined.values() for c in _from_others(metric, known, defined)]
    return {**plan, "controls": [*controls, *added]} if added and len(controls) + len(added) <= MAX_CONTROLS else plan


def _from_others(metric: Any, known: list[tuple[dict, str, Any]], defined: dict[str, Any]) -> list[dict]:
    """The controls that others have of the parts ``metric`` has none of its own for."""
    tree = expression(metric.measure)
    own = [part for _, of, part in known if of == metric.name]
    missing = [part for part in (aggregates(tree) if tree is not None else []) if part not in own]
    return [{**c, "id": f"{c.get('id')}_{metric.name}", "metric": metric.name, "of": part.sql(dialect="duckdb")}
            for part in missing for c, of, at in known if at == part and _same_rows(metric, defined.get(of))]


def _part(control: dict, metric: Any) -> Any:
    """The one sum ``control`` is of, as it stands in its metric."""
    tree = expression(str(control.get("of") or (metric.measure if metric else "")))
    return tree if tree is not None and aggregates(tree) == [tree] else None


def _same_rows(one: Any, other: Any) -> bool:
    return other is not None and one.model.lower() == other.model.lower() and one.filters == other.filters

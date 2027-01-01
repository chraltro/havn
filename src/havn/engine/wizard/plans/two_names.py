"""Two names that look alike, where one has a part of the calculation that the other lacks altogether.

``BERGLI BYGG`` on top with its sales and no costs, and ``Bergli Bygg AS`` last with the costs and no sales: the total
is right and every control agrees, and both lines are wrong. It comes of finding the customer in two ways, the sales by
the invoice and the costs by the job. Nothing here decides that the two are one. The plan is sent back once with what
was found, and if it still is so the page says it.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlglot import exp

from havn.engine.ai.spec import QuerySpec
from havn.engine.utils import or_without, quote_identifier
from havn.engine.wizard.copy import COPY
from havn.engine.wizard.numbers import similar_names
from havn.engine.wizard.plans.parts import SourceMap, aggregates, expression

logger = logging.getLogger("havn.wizard")

CHECK = "two_names"
#: More names than this are not read for it.
MOST = 50_000

#: What the plan is sent back with. No name is in it.
SAID = (
    "two values of {column} look like one and the same, and one of them has a part of the calculation ({parts}) that is 0 "
    "for the other on every row. The parts find what they belong to in different ways, such as the sales by the customer "
    "on the invoice and the costs by the customer on the job. Take every part through the same one: where a table says "
    "which job, order or project an invoice is for, the sales go through it to the same customer as the costs, and only "
    "an invoice without one keeps its own. If they already do, answer with the same plan")


def _summed(metrics: dict, names: list[str], model: str) -> list[str]:
    """The columns of ``model`` the numbers of an answer add up."""
    trees = [expression(metrics[n].measure) for n in names if n in metrics and metrics[n].model.lower() == model]
    return list(dict.fromkeys(a.this.name.lower() for tree in trees if tree is not None for a in aggregates(tree)
                              if isinstance(a, exp.Sum) and isinstance(a.this, exp.Column)))


def _split_in_two(rows: list[tuple], parts: list[str], tables: dict[str, set[str]]) -> set[str]:
    """The parts one of two names that look alike has alone, while the other has parts from other tables."""
    of = {row[0]: {p for p, v in zip(parts, row[1:]) if v} for row in rows}
    out: set[str] = set()
    for same in similar_names.groups(of):
        for one in same:
            for other in same:
                lacks = of[one] - of[other]
                if any(not tables[p] & tables[q] for p in lacks for q in of[other]):
                    out |= lacks
    return out


def checks(conn, plan: dict, metrics: dict, sources: SourceMap | None) -> list[dict]:
    """The check for :func:`.reconcile.reconcile`: one that warns, or none."""
    if sources is None:
        return []
    spec = QuerySpec.from_dict(plan["answer"]["spec"])
    said = or_without(None, lambda: found(conn, spec, metrics, sources), logger, "Names that look alike were not read")
    return [{"id": CHECK, "label": COPY["check.two_names"], "status": "warn", "detail": COPY["check.two_names_apart"],
             "summary": said}] if said else []


def found(conn, spec: Any, metrics: dict, sources: SourceMap) -> str | None:
    """:data:`SAID` of the first dimension it holds for, or None."""
    first = metrics.get(spec.metrics[0])
    if first is None:
        return None
    model = first.model.lower()
    parts = _summed(metrics, spec.metrics, model)
    tables = {p: {relation for relation, _ in sources.origins(model, p)} for p in parts}
    if len(parts) < 2 or len(set().union(*tables.values())) < 2:
        return None
    from havn.engine.wizard.plans.reconcile import values

    sums = ", ".join(f"SUM(abs({quote_identifier(p)}))" for p in parts)
    for column in spec.dimensions:
        name = quote_identifier(column)
        rows = values(conn, f"SELECT {name}, {sums} FROM {first.model} WHERE typeof({name}) = 'VARCHAR' "
                            f"GROUP BY 1 LIMIT {MOST + 1}")
        if len(rows) <= MOST and (lacks := _split_in_two(rows, parts, tables)):
            return SAID.format(column=column, parts=", ".join(p for p in parts if p in lacks))
    return None

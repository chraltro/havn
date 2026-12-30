"""When a bill is overdue: from the day after its due date, as in the ledger of every accounting system.

"Due on 31 October or earlier" is one day too early for what was overdue on 31
October, and a control written by the same hand has the same mistake in it. So
the SQL itself is looked at: a due date that may equal the day it is measured
to, in something that is called overdue.
"""

from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

from havn.engine.wizard.plans.fixed_dates import parts_of_plan

DUE = re.compile(r"due|forfall", re.IGNORECASE)
_OVERDUE = re.compile(r"over_?due|past_?due|not_?due|forfalt|purr", re.IGNORECASE)


def counts_the_due_day(sql: str, about: str = "") -> bool:
    """Whether ``sql`` calls a bill overdue on the very day it is due. ``about`` is what the query is called."""
    if not DUE.search(sql):
        return False
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return False

    def due(node: exp.Expression) -> bool:
        return isinstance(node, exp.Column) and bool(DUE.search(node.name)) and not _OVERDUE.search(node.name)

    def bare(node: exp.Expression) -> exp.Expression:
        while isinstance(node, (exp.Cast, exp.TryCast, exp.Paren, exp.TsOrDsToDate)):
            node = node.this
        return node

    def a_day(node: exp.Expression) -> bool:
        # What falls due within 30 days is another question.
        return not any(due(c) for c in node.find_all(exp.Column)) and not any(node.find_all(exp.Interval, exp.Add, exp.Sub, exp.DateAdd, exp.DateSub))

    def called_overdue(node: exp.Expression) -> bool:
        at = node
        while at is not None:
            if isinstance(at, exp.Alias) and _OVERDUE.search(at.alias):
                return True
            if isinstance(at, exp.CTE) and _OVERDUE.search(at.alias):
                return True
            if isinstance(at, exp.Select) and at.args.get("where") is not None and any(n is node for n in at.args["where"].walk()):
                return bool(_OVERDUE.search(about) or any(_OVERDUE.search(e.alias_or_name) for e in at.expressions)
                            or (at.parent and called_overdue(at.parent)))
            at = at.parent
        return False

    for node in tree.find_all(exp.LTE, exp.GTE):
        low, high = (node.this, node.expression) if isinstance(node, exp.LTE) else (node.expression, node.this)
        low, high = bare(low), bare(high)
        days_between = isinstance(high, exp.DateDiff) and isinstance(low, exp.Literal) and low.name == "0" and any(
            due(c) for c in high.args["expression"].find_all(exp.Column))
        if (days_between or (due(low) and a_day(high))) and called_overdue(node):
            return True
    return False


def problems(plan: dict, queries: dict[str, str]) -> list[str]:
    """Where in a plan a bill is overdue one day too early, for the builder to put right."""
    own, below, checks = parts_of_plan(plan, queries)
    found = [name for name, sql in {**own, **below, **checks}.items() if counts_the_due_day(sql, name)]
    if not found:
        return []
    return [f"{', '.join(found)} counts a bill as overdue on its own due date. It is overdue from the day after: compare with < and "
            "not <=, and let what is due that very day be not overdue. Change the models, the checks, drill.sql and the words alike"]

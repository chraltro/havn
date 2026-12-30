"""A share of all the rows of a table, for the line with their sums.

Shares in a table cannot be added up. That of all of it is worked out from the same sums as each row's is.
"""

from __future__ import annotations

import re
from typing import Any

from havn.engine.wizard.plans.parts import expression, is_ratio
from havn.engine.wizard.saved import answers

#: A question that asks for a sum of each group.
_ASKED = re.compile(r"\b(?:del|sub|mellom)[- ]?(?:sum|total)(?:s|er|mer)?\b", re.IGNORECASE)


def shares(conn, answer: dict, metrics: dict, user: dict, spec: Any, got: dict) -> dict[str, Any]:
    """Each ratio among the numbers of ``spec``, over all the rows ``got`` holds; nothing where some of them are not there."""
    from havn.engine.ai.spec import compile_spec
    from havn.engine.wizard.flows.question.result import summed_columns

    if len(got["rows"]) < 2 or got.get("truncated") or got.get("few") or got.get("masked") or (spec.limit and len(got["rows"]) >= spec.limit) or not summed_columns(answer, metrics):
        return {}
    asked = [m for m in spec.metrics if m in metrics and (tree := expression(metrics[m].measure)) is not None and is_ratio(tree)]
    if not asked:
        return {}
    of_all = type(spec).from_dict({**spec.to_dict(), "metrics": asked, "dimensions": [], "grain": None, "order_by": [], "limit": None})
    rows = answers.read_rows(conn, compile_spec(of_all, metrics), user)["rows"]
    return {m: v for m, v in zip(asked, rows[0]) if v is not None} if rows else {}


def subtotals(answer: dict, got: dict) -> str | None:
    """The column a table has a sum for each value of from the start, where the question asked for it: the first one with names that come again."""
    if not _ASKED.search(str(answer.get("goal") or "")):
        return None
    for i, (name, kind) in enumerate(zip(got["columns"], got["column_types"])):
        found = {str(row[i]) for row in got["rows"]}
        if str(kind).upper().startswith(("VARCHAR", "ENUM")) and 1 < len(found) <= len(got["rows"]) / 2:
            return name
    return None

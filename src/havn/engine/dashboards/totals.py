"""The last line of a table: what each column comes to for all the rows.

A column is a sum, an average, nothing, or worked out again: a share is not the sum of the shares, but the same formula
on all the rows at once. The formula is read out of the query where it is there, and written by hand where it is not:
``config.columnTotals`` is ``{column: {"how": "sum" | "avg" | "none" | "again", "sql": "sum(a) / sum(b)"}}``.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Callable

from havn.engine import differences
from havn.engine.differences import number

logger = logging.getLogger("havn.engine.dashboards.totals")

HOWS = ("sum", "avg", "none", "again")


def asked(config: dict | None) -> dict[str, dict]:
    """How somebody has asked for the columns to be totalled."""
    chosen = (config or {}).get("columnTotals")
    return {str(c): t for c, t in chosen.items() if isinstance(t, dict) and t.get("how") in HOWS} if isinstance(chosen, dict) else {}


def again(sql: str) -> tuple[Any, dict[int, bool]]:
    """``(the query for one line of all the rows, {column: whether its rows add up})`` for what can be worked out again.

    With groups the line is the same query without them. Without groups each column in a formula becomes its sum.
    """
    import sqlglot
    from sqlglot import exp

    from havn.engine.wizard.parts import adds

    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return None, {}
    if not isinstance(tree, exp.Select) or not tree.args.get("from_", tree.args.get("from")) or tree.is_star \
            or any(tree.args.get(k) for k in ("limit", "offset", "having", "qualify", "distinct")):
        return None, {}
    group = tree.args.get("group")
    if group is not None and any(group.args.get(k) for k in ("rollup", "cube", "grouping_sets")):
        return None, {}
    grouped = group is not None or any(e.find(exp.AggFunc) for e in tree.expressions)
    line, kept = [], {}
    for i, e in enumerate(tree.expressions):
        formula = e.unalias().copy()
        if formula.find(exp.Window, exp.Subquery, exp.Select):
            continue
        if grouped:
            if formula.find(exp.AggFunc) is None:
                continue
            kept[i] = adds(formula)
        else:
            if not any(d.expression.find(exp.Column) for d in formula.find_all(exp.Div)):
                continue
            if isinstance(formula, exp.Column) or formula.find(exp.AggFunc, exp.Anonymous):
                continue
            for column in list(formula.find_all(exp.Column)):
                column.replace(exp.Sum(this=column.copy()))
            kept[i] = False
        line.append(exp.alias_(formula, f"t{i}"))
    if not line:
        return None, {}
    out = tree.copy()
    for part in ("group", "order"):
        out.set(part, None)
    out.set("expressions", line)
    return out, kept


def one_formula(text: str) -> Any:
    """``text`` as one expression, or ValueError."""
    import sqlglot
    from sqlglot import exp

    try:
        trees = sqlglot.parse(f"SELECT {text}\n", read="duckdb")
    except sqlglot.errors.SqlglotError:
        trees = []
    tree = trees[0] if len(trees) == 1 else None
    if not isinstance(tree, exp.Select) or len(tree.expressions) != 1 or any(v for k, v in tree.args.items() if k != "expressions"):
        raise ValueError("one")
    return tree.expressions[0].unalias()


def line(sql: str, got: dict, config: dict, run: Callable[[str], dict]) -> dict:
    """``{totals, total_by, total_problems, without}`` of a table with the rows ``got``. ``run`` reads a query for whoever looks.

    ``totals`` has a number or None for each column, and is of all the rows, also those past the first ``got`` holds.
    ``without`` says which rows the total of a difference is not of (:mod:`havn.engine.differences`).
    """
    from havn.engine.dashboards.look import given_names
    from havn.engine.governed_query import GovernedQueryError
    from havn.engine.report_charts import SHARE
    from havn.engine.report_render import _is_code, _numbers

    names, hidden = [str(c) for c in got["columns"]], got.get("masked") or {}
    chosen = asked(config)
    query, can = again(sql)
    numbers = [_numbers(got, i, [r[i] for r in got["rows"]]) if name not in hidden else None for i, name in enumerate(names)]
    by: list[str] = []
    for i, name in enumerate(names):
        known = [n for n in numbers[i] or [] if n is not None]
        if (own := chosen.get(name)) and name not in hidden:
            by.append(own["how"])
        elif not known or _is_code(name, known):
            by.append("none")
        elif i in can and not can[i]:
            by.append("again")
        else:
            by.append("none" if SHARE.search(name) else "sum")

    values: list[float | None] = [None] * len(names)
    problems: dict[str, str] = {}

    def read(text: str, at: list[int]) -> None:
        found = run(text)
        for i, value, column in zip(at, found["rows"][0] if found["rows"] else [], found["columns"]):
            if column not in (found.get("masked") or {}):
                values[i] = number(value)

    automatic = [i for i, how in enumerate(by) if how == "again" and not str((chosen.get(names[i]) or {}).get("sql") or "").strip()]
    for i in automatic:
        if i not in can:
            problems[names[i]] = "unknown"
    if query is not None and (at := [i for i in automatic if i in can]):
        try:
            found = run(query.sql(dialect="duckdb"))
            row = dict(zip(found["columns"], found["rows"][0] if found["rows"] else []))
            for i in at:
                values[i] = number(row.get(f"t{i}")) if f"t{i}" not in (found.get("masked") or {}) else None
        except GovernedQueryError as e:
            logger.debug("The line of totals could not be read", exc_info=True)
            problems.update({names[i]: str(e) for i in at if names[i] in chosen})
    for i, how in enumerate(by):
        text = str((chosen.get(names[i]) or {}).get("sql") or "").strip()
        if how != "again" or not text:
            continue
        try:
            read(f"SELECT {one_formula(text).sql(dialect='duckdb')} AS t{i} FROM ({sql}\n) AS _rows", [i])
        except (ValueError, GovernedQueryError) as e:
            problems[names[i]] = str(e)
    simple = [i for i, how in enumerate(by) if how in ("sum", "avg") and numbers[i] is not None]
    if got.get("truncated") and simple:
        quoted = {i: '"' + names[i].replace('"', '""') + '"' for i in simple}
        try:
            read(f"SELECT {', '.join(f'{by[i]}({quoted[i]}) AS t{i}' for i in simple)} FROM ({sql}\n) AS _rows", simple)
        except GovernedQueryError:
            logger.debug("The sums of all rows could not be read", exc_info=True)
    else:
        for i in simple:
            known = [n for n in numbers[i] or [] if n is not None]
            if known:
                values[i] = float(f"{math.fsum(known) / (len(known) if by[i] == 'avg' else 1):.15g}")
    amounts = [None if n is None or _is_code(names[i], [v for v in n if v is not None]) else n for i, n in enumerate(numbers)]
    labels = [given_names(config).get(c) for c in names]
    if got.get("truncated"):
        values, without, dropped = _of_all(sql, names, labels, amounts, values, by, read_row=lambda text: (run(text)["rows"] or [[]])[0])
    else:
        values, without, dropped = differences.of_table(names, labels, got["rows"], amounts, values, by, hidden)
    problems.update({names[i]: "apart" for i in dropped})
    return {"totals": values, "total_by": by, **({"total_problems": problems} if problems else {}), **({"without": without} if without else {})}


def _of_all(sql: str, names: list[str], labels: list, amounts: list, values: list, by: list[str], read_row: Callable[[str], list]) -> tuple[list, list[dict], list[int]]:
    """:func:`havn.engine.differences.settled` where the page has only the first rows: the others are counted in the database."""
    from havn.engine.governed_query import GovernedQueryError

    out, without, dropped = list(values), [], []
    quoted = ['"' + c.replace('"', '""') + '"' for c in names]
    for d, pair in differences.pairs([f"{c}\n{label or ''}" for c, label in zip(names, labels)], amounts).items():
        if values[d] is None or by[d] != "sum" or (pair and differences.follows(d, pair, values)):
            continue
        z, (x, y) = quoted[d], (quoted[i] for i in pair) if pair else (None, None)
        asked = [f"{x} <> 0 AND {y} IS NULL AND {z} IS NULL", f"{y} <> 0 AND {x} IS NULL AND {z} IS NULL", f"{x} <> {y} AND {z} IS NULL"] if pair else [f"{z} IS NULL"]
        try:
            counts = [int(n or 0) for n in read_row(f"SELECT {', '.join(f'count(*) FILTER (WHERE {a})' for a in asked)} FROM ({sql}\n) AS _rows")]
        except (GovernedQueryError, TypeError, ValueError):
            logger.debug("The rows without one of the two could not be counted", exc_info=True)
            counts = []
        if pair is None or not counts or counts[2]:
            if not counts or counts[-1]:
                out[d] = None
                dropped.append(d)
            continue
        without += [{"of": names[d], "has": names[has], "lacks": names[lacks], "by": [], "names": [], "count": n}
                    for has, lacks, n in ((pair[0], pair[1], counts[0]), (pair[1], pair[0], counts[1])) if n]
    if without or dropped:
        # How large a part it is of the rows that have both cannot be told from the first of them.
        for i in differences.shares_of_difference([f"{c}\n{label or ''}" for c, label in zip(names, labels)], amounts):
            if out[i] is not None:
                out[i] = None
                dropped.append(i)
    return out, without, dropped

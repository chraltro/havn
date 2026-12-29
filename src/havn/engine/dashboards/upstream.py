"""A choice that a table was added up without, taken to the rows the table is made from.

"Revenue per month" has one row a month and no customer. Its model reads the invoices, which know the customer. Here the
model's own query is put in the table's place, with only the rows of one customer in it.

That is right for sums, and wrong for many other things: an average, a rank, "the latest year" found among fewer rows.
So nothing is taken for granted. The numbers for the choice and the numbers for all the others have to give the table's
own numbers back, group by group, for whoever looks; otherwise the card does not follow, and says so.
A date that is found among all rows (``max(date)`` without a group) is still found among all of them.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("havn.engine.dashboards.upstream")

#: No model is opened further down than this.
DEEPEST = 6
_NUMBER = re.compile(r"DECIMAL|DOUBLE|FLOAT|REAL|INT", re.IGNORECASE)
_WHOLE = re.compile(r"INT", re.IGNORECASE)
_KEY = re.compile(r"(^|_)(id|no|nr|num|number|nummer|code|kode|year|month|quarter|week|day|aar|maaned|uke|dag)$|(nummer|kode)$", re.IGNORECASE)
_ALL = "_all_rows"


class CannotOpen(Exception):
    """The table cannot be opened: ``why`` is the end of a key in copy.py."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


@dataclass
class Models:
    #: The SQL of the models that are plainly built from it, by table.
    queries: Mapping[str, str]
    made_from: Mapping[str, list[str]]

    def above(self, table: str) -> set[str]:
        seen: set[str] = set()
        queue = [table]
        while queue:
            for up in self.made_from.get(queue.pop(), []):
                if up not in seen:
                    seen.add(up)
                    queue.append(up)
        return seen


def _is_clock(select: Any) -> bool:
    """``SELECT max(date) FROM ...``: what the latest date is, over all rows."""
    from sqlglot import exp

    if select.args.get("group") or not select.expressions:
        return False
    return all(e.find(exp.Max, exp.Min) and not e.find(exp.Sum, exp.Count, exp.Avg, exp.Window) for e in select.expressions)


def opened(table: str, models: Models, asked: Callable[[str], str | None], depth: int = 0) -> str | None:
    """The query of ``table`` with ``asked(source)`` on the rows of each source it reads; None when no source has one.

    Raises CannotOpen for a model whose query is not known.
    """
    import sqlglot
    from sqlglot import exp

    if table not in models.queries or depth > DEEPEST:
        raise CannotOpen("summed")
    try:
        tree = sqlglot.parse_one(models.queries[table], read="duckdb")
    except sqlglot.errors.SqlglotError as e:
        raise CannotOpen("summed") from e
    if not isinstance(tree, exp.Query):
        raise CannotOpen("summed")
    inside: dict[str, Any] = {}

    def source(name: str) -> Any | None:
        """What is read in place of ``name``, or None for the table itself."""
        if name not in inside:
            if (condition := asked(name)) is not None:
                inside[name] = exp.select("*").from_(exp.table_(name.split(".", 1)[1], db=name.split(".", 1)[0], quoted=True)).where(condition, dialect="duckdb")
            else:
                below = opened(name, models, asked, depth + 1) if any(asked(up) is not None for up in models.above(name)) else None
                inside[name] = sqlglot.parse_one(below, read="duckdb") if below else None
        return inside[name]

    if any(w.args.get("recursive") for w in tree.find_all(exp.With)):
        raise CannotOpen("summed")
    # Each step twice: with the rows that were asked for, and with all of them for the dates that are found in them.
    steps = {c.alias.lower() for c in tree.find_all(exp.CTE)}
    for w in list(tree.find_all(exp.With)):
        copies = []
        for cte in w.expressions:
            whole = cte.copy()
            whole.set("alias", exp.TableAlias(this=exp.to_identifier(f"{cte.alias}{_ALL}", quoted=True), columns=cte.args["alias"].args.get("columns")))
            whole.meta["whole"] = True
            copies += [whole, cte]
        w.set("expressions", copies)
    found = False
    for ref in list(tree.find_all(exp.Table)):
        whole, at = False, ref.parent
        while at is not None and not whole:
            whole = bool(at.meta.get("whole")) or (isinstance(at, exp.Select) and _is_clock(at))
            at = at.parent
        alias = ref.args.get("alias") or exp.TableAlias(this=exp.to_identifier(ref.name, quoted=True))
        if not ref.db:
            if whole and ref.name.lower() in steps:
                ref.set("alias", alias.copy())
                ref.set("this", exp.to_identifier(f"{ref.name}{_ALL}", quoted=True))
            continue
        name = f"{ref.db}.{ref.name}".lower()
        rows = None if whole else source(name)
        if rows is None:
            continue
        found = True
        put = exp.Subquery(this=rows.copy(), alias=alias.copy())
        for part in ("joins", "pivots", "sample"):
            if ref.args.get(part):
                put.set(part, ref.args[part])
        ref.replace(put)
        for column in tree.find_all(exp.Column):
            if column.args.get("db") and f"{column.args['db'].name}.{column.table}".lower() == name:
                column.set("db", None)
    return tree.sql(dialect="duckdb") if found else None


def read_from(sql: str, table: str, columns: Mapping[str, str]) -> set[str]:
    """The columns of ``table`` that ``sql`` may read. All of them when it asks for ``*``."""
    import sqlglot
    from sqlglot import exp

    tree = sqlglot.parse_one(sql, read="duckdb")
    if any(not isinstance(s.parent, exp.Count) for s in tree.find_all(exp.Star)):
        return set(columns)
    # A query that says "revenue" may mean its own word for it: rather one too many than one too few.
    return {c.name.lower() for c in tree.find_all(exp.Column)} & set(columns)


def counts_rows(sql: str) -> bool:
    import sqlglot
    from sqlglot import exp

    return sqlglot.parse_one(sql, read="duckdb").find(exp.Count) is not None


def numbers_of(columns: Mapping[str, str], used: Iterable[str]) -> list[str]:
    """The columns that are amounts, and not what says which row is meant. One that is mistaken fails the proof."""
    return [c for c in columns if c in used and _NUMBER.search(columns[c]) and not (_WHOLE.search(columns[c]) and _KEY.search(c))]


def proof(table: str, columns: Mapping[str, str], used: set[str], *, whole: str, chosen: str, others: str, known: str) -> str:
    """A query that gives ``(groups where the parts are not the whole, groups with something in rows that do not say)``.

    ``whole`` is the table's own query with all rows, ``chosen`` with the ones that were picked, ``others`` with the
    rest, and ``known`` with the rows that say what they are of.
    """
    def q(name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    every = numbers_of(columns, columns)
    keys = [c for c in columns if c not in every]
    numbers = [c for c in every if c in used]
    if not numbers:
        raise CannotOpen("summed")
    own = ".".join(q(p) for p in table.split("."))
    parts = [f"SELECT * FROM {own}", *(f"SELECT * FROM ({s})" for s in (whole, chosen, others, known))]
    names = ", ".join(q(c) for c in [*keys, *numbers])
    rows = " UNION ALL ".join(f"SELECT {n} AS _part, {names} FROM ({p}) AS p{n}" for n, p in enumerate(parts))
    sums = ", ".join(f"coalesce(sum(CAST({q(c)} AS DOUBLE)) FILTER (WHERE _part = {n}), 0) AS s{i}_{n}" for i, c in enumerate(numbers) for n in range(len(parts)))

    def apart(a: str, b: str) -> str:
        return f"abs({a} - ({b})) > 0.011 + 1e-9 * abs({a})"

    wrong = " OR ".join(f"{apart(f's{i}_0', f's{i}_1')} OR {apart(f's{i}_1', f's{i}_2 + s{i}_3')}" for i in range(len(numbers)))
    lost = " OR ".join(apart(f"s{i}_1", f"s{i}_4") for i in range(len(numbers)))
    group = f" GROUP BY {', '.join(q(c) for c in keys)}" if keys else ""
    return f"SELECT count(*) FILTER (WHERE {wrong}), count(*) FILTER (WHERE {lost}) FROM (SELECT {sums} FROM ({rows}) AS r{group}) AS g"

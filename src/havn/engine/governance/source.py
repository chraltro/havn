"""Policies applied where a table is read.

Every reference to a relation with a policy becomes a subquery in its place
that gives the masked columns and the allowed rows, under the same alias:

    FROM silver.customers c
    FROM (SELECT * REPLACE (<mask> AS email) FROM silver.customers WHERE <filter>) AS c

Whatever the rest of the query says then works on what the viewer may see.
DuckDB has many ways to name a column (``email``, ``c.email.lower()``,
``to_json(c)``, ``COLUMNS(...)``), and none of them has to be recognised.
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Callable

from sqlglot import exp

#: What sqlglot hangs on a table that belongs to its place in FROM, and what is part of the reading itself.
_AROUND = frozenset({"joins", "laterals", "pivots", "sample"})
_INSIDE = frozenset({"this", "db", "catalog", "when", "version"})


def type_label(kind: str) -> str:
    """A column's type without the values an ENUM lists: they are data."""
    return re.sub(r"ENUM\(.*\)", "ENUM", kind, flags=re.IGNORECASE | re.DOTALL)


def write_targets(tree: exp.Expression) -> set[int]:
    """ids of Table nodes a statement writes to (never wrapped)."""
    targets: set[int] = set()
    for node in tree.walk():
        if isinstance(node, (exp.Insert, exp.Create, exp.Merge, exp.Update, exp.Delete)) or (
                isinstance(node, exp.Copy) and node.args.get("kind")):
            target = node.this.this if isinstance(node.this, exp.Schema) else node.this
            if isinstance(target, exp.Table):
                targets.add(id(target))
    return targets


def read_through(table: exp.Table, build: Callable[[exp.Table], exp.Query]) -> None:
    """Put ``build(bare table)`` where ``table`` stands, with its alias and whatever was joined to it.

    Raises ValueError for a part that has no place in either.
    """
    bare = exp.Table(**{k: v for k, v in table.args.items() if k in _INSIDE and v})
    around = {k: v for k, v in table.args.items() if v and k not in _INSIDE and k != "alias"}
    if unknown := set(around) - _AROUND:
        raise ValueError(f"{', '.join(sorted(unknown))} on a table")
    query = build(bare)
    if isinstance(table.parent, (exp.Summarize, exp.Describe)):
        # These take a query, not an aliased subquery.
        table.replace(query)
        return
    given = table.args.get("alias")
    named = given.this.copy() if given is not None and given.this is not None else exp.to_identifier(table.name, quoted=True)
    columns = [c.copy() for c in given.columns] if given is not None else []
    table.replace(exp.Subquery(this=query, alias=exp.TableAlias(this=named, columns=columns or None), **around))


def shorten_columns(tree: exp.Expression, wrapped: set[tuple[str, str]]) -> None:
    """``silver.customers.x`` -> ``customers.x`` for the relations that are subqueries now."""
    for column in tree.find_all(exp.Column):
        if (column.text("db").lower(), column.table.lower()) in wrapped:
            column.set("catalog", None)
            column.set("db", None)


def mask_sources(
    tree: exp.Expression,
    policy_of: Callable[[exp.Table], dict[str, dict]],
    columns_of: Callable[[exp.Table], dict[str, str]],
    mask: Callable[[str, dict, dict[str, str]], str],
    skip: Callable[[exp.Table], bool] = lambda _: False,
) -> set[str]:
    """Read every table that has a masked column through its masks. Returns the ids of the policies applied.

    ``policy_of(table)`` is ``{column: policy}``, ``columns_of(table)`` its
    real columns with their types, and ``mask(column, policy, columns)`` the
    SQL that stands for a column.
    """
    import sqlglot

    targets = write_targets(tree)
    applied: set[str] = set()
    wrapped: set[tuple[str, str]] = set()
    for table in list(tree.find_all(exp.Table)):
        if not isinstance(table.this, exp.Identifier) or id(table) in targets or skip(table):
            continue
        policies = policy_of(table)
        columns = columns_of(table) if policies else {}
        masked = {c: policies[c.lower()] for c in columns if c.lower() in policies}
        if not masked:
            continue
        given = [f"{mask(c, p, columns)} AS {_quoted(c)}" for c, p in masked.items()]
        given += [f"{_same(c)} AS {_quoted(name)}" for c, name in _grouping_keys(tree, table, masked)]
        replaced, added = given[:len(masked)], given[len(masked):]
        query = sqlglot.parse_one(
            f"SELECT {', '.join([f'* REPLACE ({chr(44).join(replaced)})', *added])} FROM t", read="duckdb")

        def build(bare: exp.Table, query: exp.Select = query) -> exp.Select:
            return query.from_(bare, append=False, copy=False)

        wrapped.add((table.db.lower(), table.name.lower()))
        read_through(table, build)
        applied |= {p["id"] for p in masked.values()}
    shorten_columns(tree, wrapped)
    return applied


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _same(column: str) -> str:
    """Something that is the same for the same value and says nothing else of it."""
    return f"HASH({_quoted(column)}, '{uuid.uuid4().hex}')"


def _grouping_keys(tree: exp.Expression, table: exp.Table, masked: dict[str, Any]) -> list[tuple[str, str]]:
    """Keep ``GROUP BY name`` one group per name, though every name reads ``***``.

    A grouping column that is masked gets a second one next to it, by a name
    nobody can know. Not where a ``*`` could show it.
    """
    select = table.find_ancestor(exp.Select)
    group = select.args.get("group") if select is not None else None
    if group is None or not any(source is table for source in _sources(select)):
        return []
    if any(not isinstance(s.parent, exp.Count) for s in tree.find_all(exp.Star)) or tree.find(exp.Columns, exp.Dot):
        return []
    out = []
    names = {c.lower(): c for c in masked}
    alone = sum(1 for _ in _sources(select)) == 1
    for by in list(group.expressions):
        if not isinstance(by, exp.Column) or by.name.lower() not in names:
            continue
        if by.table.lower() == table.alias_or_name.lower() or (not by.table and alone):
            name = f"g{uuid.uuid4().hex}"
            out.append((names[by.name.lower()], name))
            group.append("expressions", exp.column(name, table=table.alias_or_name, quoted=True))
    return out


def _sources(select: exp.Select) -> list[exp.Expression]:
    start = select.args.get("from_") or select.args.get("from")
    return [f.this for f in ([start] if start is not None else []) + list(select.args.get("joins") or [])]

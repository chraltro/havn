"""What a model leaves out: the conditions of its outermost WHERE, and the same model with one more or one fewer."""

from __future__ import annotations

import hashlib
from typing import Any

import sqlglot
from sqlglot import exp

from havn.engine.wizard.plans.plan import sql_body


def _outer(sql: str) -> exp.Select | None:
    """The one SELECT a model is, or None for a union and what else cannot be read."""
    try:
        tree = sqlglot.parse_one(sql_body(sql), read="duckdb")
    except sqlglot.errors.SqlglotError:
        return None
    return tree if isinstance(tree, exp.Select) else None


def _tables(select: exp.Select) -> dict[str, str]:
    """``{alias: schema.table}`` of what the outermost FROM reads. A table inside it has its own conditions."""
    joins = [j.this for j in select.args.get("joins") or []]
    start = select.args.get("from_") or select.args.get("from")
    found = [t for t in [start.this if start else None, *joins] if isinstance(t, exp.Table) and t.db]
    return {t.alias_or_name.lower(): f"{t.db}.{t.name}".lower() for t in found}


def _parts(select: exp.Select) -> list[exp.Expression]:
    where = select.args.get("where")
    if where is None:
        return []
    return list(where.this.flatten()) if isinstance(where.this, exp.And) else [where.this]


def _about(part: exp.Expression, tables: dict[str, str]) -> str | None:
    """The one table a condition is about, or None for one about several, or that looks something up."""
    if part.find(exp.Select):
        return None
    names = {c.table.lower() for c in part.find_all(exp.Column)}
    if names == {""} and len(tables) == 1:
        return next(iter(tables.values()))
    return tables.get(next(iter(names))) if len(names) == 1 else None


def _plain(part: exp.Expression) -> str:
    """The condition without the names a model gives its tables, for two models to be held against each other."""
    bare = part.copy()
    for column in bare.find_all(exp.Column):
        column.set("table", None)
    return bare.unnest().sql(dialect="duckdb", normalize=True, comments=False)


def conditions(sql: str) -> list[dict[str, Any]]:
    """``[{id, table, sql}]``. ``table`` is None for one that cannot be put into another model as it stands."""
    select = _outer(sql)
    if select is None:
        return []
    tables = _tables(select)
    out = []
    for part in _parts(select):
        text, table = _plain(part), _about(part, tables)
        out.append({"id": hashlib.sha256(f"{table}|{text}".encode()).hexdigest()[:12], "table": table, "sql": text})
    return out


def can_have(sql: str, condition: dict[str, Any]) -> bool:
    """Whether the model reads the table the condition is about, once and in its outermost FROM."""
    select = _outer(sql)
    return select is not None and list(_tables(select).values()).count(condition["table"]) == 1


def with_condition(sql: str, condition: dict[str, Any], on: bool) -> str:
    """The model's query with the condition in it, or without it. The comments and the directives are left out."""
    select = _outer(sql)
    if select is None:
        raise ValueError("not one SELECT")
    has = [p for p, c in zip(_parts(select), conditions(sql), strict=True) if c["id"] == condition["id"]]
    if on and not has:
        alias = next(a for a, t in _tables(select).items() if t == condition["table"])
        new = sqlglot.parse_one(condition["sql"], read="duckdb")
        for column in new.find_all(exp.Column):
            column.set("table", exp.to_identifier(alias))
        select = select.where(exp.paren(new) if isinstance(new, exp.Or) else new, dialect="duckdb")
    if not on and has:
        left = [p for p in _parts(select) if p not in has]
        select.set("where", exp.Where(this=exp.and_(*left)) if left else None)
    return select.sql(dialect="duckdb", pretty=True)

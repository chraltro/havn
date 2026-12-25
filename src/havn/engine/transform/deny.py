"""``policies.deny`` in project.yml: columns that models in some schemas may not use.

A rule names a column alone (``national_id``: that name from any table) or a
column of one table (``silver.customers.national_id``, or
``customers.national_id`` for a table of that name in any schema).

The check reads the SQL, not the database, so where a mention could belong to
the denied table it counts as belonging to it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlglot import exp


@dataclass(frozen=True)
class DeniedColumn:
    """The ``column`` of a rule, split. ``schema`` and ``table`` are None when not given."""

    column: str
    table: str | None = None
    schema: str | None = None

    @classmethod
    def parse(cls, text: str) -> DeniedColumn:
        parts = [p.strip().strip('"').lower() for p in str(text or "").split(".")]
        column = parts[-1]
        table = parts[-2] if len(parts) > 1 else None
        schema = parts[-3] if len(parts) > 2 else None
        return cls(column, table, schema)

    def is_table(self, schema: str, table: str) -> bool:
        return table.lower() == self.table and self.schema in (None, schema.lower())


def violated_rules(model: Any, rules: list) -> list:
    """The deny rules ``model`` breaks. A Python model has no SQL to read."""
    if model.ast is None:
        return []
    schema = model.schema.lower()
    broken = []
    for rule in rules:
        if schema not in {s.lower() for s in rule.forbid_in_schemas or []}:
            continue
        denied = DeniedColumn.parse(rule.column)
        if denied.column and _uses(model.ast, denied):
            broken.append(rule)
    return broken


def _uses(parsed: exp.Expression, denied: DeniedColumn) -> bool:
    mentions = [
        c for c in parsed.find_all(exp.Column)
        if (c.name or "").lower() == denied.column and not _is_excluded(c)
    ]
    if denied.table is None or not mentions:
        return bool(mentions)
    relations = _relations(parsed, denied)
    if not any(r.denied for rels in relations.values() for r in rels):
        return False
    # A CTE or subquery passes the column on under its own name only through a
    # star; written out, the mention inside it is found by itself.
    passed_on = any(
        _has_star(select, denied.column) and any(r.denied for r in relations.get(id(select), ()))
        for select in parsed.find_all(exp.Select)
    )
    return any(_from_denied(c, relations, passed_on) for c in mentions)


@dataclass(frozen=True)
class _Relation:
    name: str            # what the query calls it
    schema: str
    denied: bool         # it is the table of the rule
    derived: bool        # a CTE or a subquery


def _relations(parsed: exp.Expression, denied: DeniedColumn) -> dict[int, list[_Relation]]:
    """What each SELECT reads, by ``id(select)``; None's id for what is outside one."""
    ctes = {(c.alias or "").lower() for c in parsed.find_all(exp.CTE)}
    out: dict[int, list[_Relation]] = {}
    for node in parsed.find_all(exp.Table, exp.Subquery):
        select = node.find_ancestor(exp.Select)
        alias = (node.alias or "").lower()
        if isinstance(node, exp.Subquery):
            relation = _Relation(alias, "", False, True)
        else:
            schema, table = (node.db or "").lower(), (node.name or "").lower()
            cte = not schema and table in ctes
            relation = _Relation(
                alias or table, "" if alias else schema,
                not cte and denied.is_table(schema, table), cte,
            )
        out.setdefault(id(select), []).append(relation)
    return out


def _from_denied(column: exp.Column, relations: dict[int, list[_Relation]], passed_on: bool) -> bool:
    """Whether this mention can be the denied table's column.

    Looks in the SELECT the column is written in and then outwards, as a
    correlated subquery does.
    """
    qualifier, schema = (column.table or "").lower(), (column.db or "").lower()
    select = column.find_ancestor(exp.Select)
    while True:
        for r in relations.get(id(select), ()):
            if qualifier and (r.name != qualifier or (schema and r.schema and r.schema != schema)):
                continue
            if r.denied or (r.derived and passed_on):
                return True
            if qualifier:
                return False
        if select is None:
            return False
        if not qualifier and relations.get(id(select)) and _is_from_item(select):
            return False  # it has tables of its own to take the name from
        outer = select.find_ancestor(exp.CTE, exp.Select)
        if isinstance(outer, exp.CTE):
            return False  # a CTE does not see the query that uses it
        select = outer


def _is_from_item(select: exp.Select) -> bool:
    """Whether the SELECT is a subquery that stands as a table in FROM or JOIN."""
    node = select.parent
    while isinstance(node, exp.SetOperation):
        node = node.parent
    return (
        isinstance(node, exp.Subquery)
        and isinstance(node.parent, (exp.From, exp.Join))
        and node.arg_key == "this"
    )


def _excludes(star: exp.Expression) -> list:
    return star.args.get("except_") or star.args.get("except") or []


def _is_excluded(column: exp.Column) -> bool:
    """``* EXCLUDE (column)`` names a column in order not to read it."""
    return isinstance(column.parent, exp.Star) and any(e is column for e in _excludes(column.parent))


def _has_star(select: exp.Select, column: str) -> bool:
    for projection in select.expressions:
        star = projection.this if isinstance(projection, exp.Column) else projection
        if isinstance(star, exp.Columns):
            return True
        if isinstance(star, exp.Star) and column not in {(e.name or "").lower() for e in _excludes(star)}:
            return True
    return False


def unmatched_rules(
    rules: list,
    models: list,
    *,
    columns: dict[str, set[str]],
    schemas: set[str],
) -> list[str]:
    """A message for each rule that can never apply, most often because of a typo.

    ``columns`` is what is known of every table (``schema.table`` to its
    columns, an empty set when only the table is known) and ``schemas`` the
    schemas that exist. A rule that applies and is kept is not reported.
    """
    known = {t.lower(): {c.lower() for c in cols} for t, cols in columns.items()}
    written: dict[str, set[str]] = {}
    open_ended: set[str] = set()
    for m in models:
        name = m.full_name.lower()
        names = known.setdefault(name, set())
        if m.ast is None:
            open_ended.add(name)
            continue
        if isinstance(m.ast, exp.Query):
            names.update(s.lower() for s in m.ast.named_selects if s != "*")
        else:  # a PIVOT statement: its columns are values in the data
            open_ended.add(name)
        if any(_has_star(s, "") for s in m.ast.find_all(exp.Select)):
            open_ended.add(name)
        written[name] = {(c.name or "").lower() for c in m.ast.find_all(exp.Column)}
    all_schemas = {s.lower() for s in schemas} | {m.schema.lower() for m in models}

    out: list[str] = []
    for rule in rules:
        where = f"policies.deny: '{rule.column}'"
        denied = DeniedColumn.parse(rule.column)
        if not denied.column:
            out.append("policies.deny: an entry has no column, so it forbids nothing")
            continue
        if not rule.forbid_in_schemas:
            out.append(f"{where} has no forbid_in_schemas, so it forbids nothing")
            continue
        missing = [s for s in rule.forbid_in_schemas if s.lower() not in all_schemas]
        if missing:
            out.append(f"{where} is forbidden in {', '.join(missing)}, and there is no such schema")
        if denied.table is None:
            if not any(denied.column in cols for cols in (*known.values(), *written.values())):
                out.append(f"{where} matches no column in the warehouse, sources.yml or the models")
            continue
        tables = [t for t in known if denied.is_table(*t.rpartition(".")[::2])]
        table = ".".join(p for p in (denied.schema, denied.table) if p)
        if not tables:
            out.append(f"{where} matches nothing: there is no table '{table}'")
        elif not any(
            denied.column in known[t] or not known[t] or t in open_ended for t in tables
        ):
            out.append(f"{where} matches nothing: '{table}' has no column '{denied.column}'")
    return out

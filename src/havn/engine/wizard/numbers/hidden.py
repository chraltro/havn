"""Columns that are hidden from everybody on the simple view's pages, and what rests on them.

What is hidden from the language model only is not here: people see it
(:func:`havn.engine.ai.gate.hidden_from_everybody` has the difference). The
masks themselves are applied where rows are read. This is for the words around
the numbers: a question that uses a hidden column says so before anything is
calculated, and an answer says which columns stand as stars.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

import sqlglot
from sqlglot import exp

from havn.engine import people
from havn.engine.ai.spec import QuerySpec
from havn.engine.governance.catalog import get_snapshot
from havn.engine.governance.viewer import on_page
from havn.engine.masking import SIMPLE_VIEW, list_policies

#: Who a page is read as when nobody in particular is asked about.
_ANYBODY = on_page({"username": "anybody", "role": "admin"})


#: Every column of a table: ``SELECT *`` or ``c.*``, and not ``COUNT(*)`` or a product.
_STAR = re.compile(r"(?:\bselect|,)\s*(?:\w+\.)?\*")


def page_snapshot(conn, project_dir: Path | None):
    """The masks as the simple view's pages have them, whoever reads."""
    return get_snapshot(conn, project_dir, simple_view=True, on_page=True)


def columns(conn, project_dir: Path | None) -> dict[str, dict[str, set[tuple[str, str]]]]:
    """``{schema.table: {column: from}}`` that nobody sees on the simple view's pages, with what is made of them.

    ``from`` is the columns somebody hid, as ``(schema.table, column)``.
    """
    from havn.engine.wizard.saved.answers import policies_for

    made = {(f"{p['schema_name']}.{p['table_name']}".lower(), p["column_name"].lower()):
            [tuple(str(f).lower().rsplit(".", 1)) for f in p.get("inherited_from") or []]
            for p in policies_for(conn, project_dir, _ANYBODY).masks if p.get("origin") == SIMPLE_VIEW}

    def roots(at: tuple[str, str], seen: frozenset = frozenset()) -> set[tuple[str, str]]:
        behind = [b for b in made.get(at, []) if b in made and b not in seen]
        return set().union(*(roots(b, seen | {at}) for b in behind)) if behind else {at}

    out: dict[str, dict[str, set[tuple[str, str]]]] = {}
    for relation, column in made:
        out.setdefault(relation, {})[column] = roots((relation, column))
    return out


def read_by(sql: str, hidden: dict[str, dict[str, set[tuple[str, str]]]]) -> set[tuple[str, str]]:
    """The hidden columns ``sql`` rests on, as ``(schema.table, column)`` where they were hidden. Every one of a table
    read as a whole."""
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return set()
    names = {c.name.lower() for c in tree.find_all(exp.Column) if not isinstance(c.this, exp.Star)}
    whole = any(isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star))
                for s in tree.find_all(exp.Select) for e in s.expressions)
    found = set()
    for table in tree.find_all(exp.Table):
        relation = f"{table.db}.{table.name}".lower()
        found |= set().union(*(of for c, of in hidden.get(relation, {}).items() if whole or c in names))
    return found


def without_unread(models: list[str], readers: str) -> list[str]:
    """``models`` without the columns they only pass on and nobody reads: not another of them, nor ``readers``.

    A name that follows along into a model beside the number that says who it is, shows nowhere and decides nothing.
    """
    trees = []
    for sql in models:
        try:
            trees.append(sqlglot.parse_one(sql, read="duckdb"))
        except sqlglot.errors.SqlglotError:
            return models
    out = []
    for i, tree in enumerate(trees):
        read = readers.lower() + " ".join(str(t.sql(dialect="duckdb")).lower() for j, t in enumerate(trees) if j != i)
        by_place = tree.find(exp.Group) and any(isinstance(e, exp.Literal) for e in tree.find(exp.Group).expressions)
        if not isinstance(tree, exp.Select) or tree.args.get("distinct") or by_place or _STAR.search(read):
            out.append(models[i])
            continue
        kept = [e for e in tree.expressions if not isinstance(e.unalias(), exp.Column)
                or re.search(rf"\b{re.escape(e.alias_or_name.lower())}\b", read)]
        out.append(tree.select(*kept, append=False).sql(dialect="duckdb") if kept else models[i])
    return out


def of_answer(conn, project_dir: Path | None, answer: dict, metrics: dict, extra: Iterable[str] = ()) -> set[tuple[str, str]]:
    """The hidden columns an answer shows or counts with: in its numbers and in the rows behind them.

    ``extra`` is the text of its models, for a plan that is not built yet.
    """
    hidden = columns(conn, project_dir)
    if not hidden:
        return set()
    drill = answer.get("drill") or {}
    out: set[tuple[str, str]] = set()
    for sql in [drill.get("sql"), *(a.get("sql") for a in drill.get("also") or []), *extra]:
        if sql:
            out |= read_by(str(sql), hidden)
    spec = QuerySpec.from_dict(answer["spec"])
    for name in spec.metrics:
        if (metric := metrics.get(name)) is not None:
            asked = " , ".join([str(metric.measure), *(f'"{d}"' for d in spec.dimensions)])
            out |= read_by(f"SELECT {asked} FROM {metric.model}", hidden)
    return out


def shut(conn, project_dir: Path | None, answer: dict, metrics: dict) -> dict | None:
    """``{"by": name | None}`` when every number of ``answer`` is made of something that is hidden, so there is nothing to show."""
    asked = [metrics.get(m) for m in QuerySpec.from_dict(answer["spec"]).metrics]
    kept = columns(conn, project_dir) if asked and all(asked) else {}
    behind = [read_by(f"SELECT {m.measure} FROM {m.model}", kept) for m in asked] if kept else []
    if not behind or not all(behind):
        return None
    at = set().union(*behind)
    who = {p.get("created_by") for p in list_policies(conn) if (f"{p['schema_name']}.{p['table_name']}".lower(), p["column_name"].lower()) in at}
    names = {u["username"]: u["display_name"] or u["username"] for u in people.everybody(conn)}
    return {"by": names.get(who.pop()) if len(who) == 1 else None}


def labels(project_dir: Path | None, found: Iterable[tuple[str, str]]) -> list[str]:
    """What the columns are called, as a person reads them: the header of the spreadsheet, or what the model says."""
    from havn.engine.wizard.flows import spreadsheet
    from havn.engine.wizard.flows.new_source import connections

    given: dict[tuple[str, str], str] = {}
    for entry in (connections(project_dir) if project_dir else {}).values():
        for part in spreadsheet.parts_of(entry):
            for column, header in (part.get("columns") or {}).items():
                for schema in ("landing", "bronze"):
                    given[f"{schema}.{part['table']}".lower(), column.lower()] = str(header)
    out: dict[str, None] = {}
    for relation, column in sorted(found):
        text = (given.get((relation, column)) or column.replace("_", " ")).rstrip(" .:?")
        out[text[:1].upper() + text[1:]] = None
    return list(out)

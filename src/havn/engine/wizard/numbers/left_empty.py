"""Rows a number leaves out because nothing is filled in where they are chosen from.

What customers owe is the invoices with "No" under Paid. An invoice with nothing there is neither paid nor unpaid, and
is left out without a word, also when the model that chose them was made for another answer long ago. The number is
not changed: how many they are is said under it.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from pathlib import Path

import duckdb
import sqlglot
from sqlglot import exp

from havn.engine.semantic import SemanticError
from havn.engine.utils import error_place, quote_relation
from havn.engine.wizard.copy import t
from havn.engine.wizard.numbers import hidden, past_balances
from havn.engine.wizard.saved import answers
from havn.engine.wizard.sources.tables import in_words

logger = logging.getLogger("havn.wizard.left_empty")

_DRESSED = (exp.Lower, exp.Upper, exp.Trim, exp.Cast, exp.Paren)
#: The answer says it itself: "the invoices without a mark are not counted".
_SAID = re.compile(
    r"\b(?:tomm?e?t?|blanke?|mangler|manglende|ingen|ingenting|uten|empty|blank|missing|no|nothing|without)\b[^.]*"
    r"\b(?:ikke (?:talt |regnet )?med|utelatt|holdt utenfor|not (?:counted|included)|left out)\b", re.IGNORECASE)


def _held_to_a_word(test: exp.Expression) -> exp.Column | None:
    """The column in ``paid = 'No'``, ``LOWER(paid) <> 'no'`` and ``paid IN ('No', 'no')``."""
    one = [test.expression] if isinstance(test, (exp.EQ, exp.NEQ)) else []
    words = test.expressions if isinstance(test, exp.In) else one
    if not words or not all(isinstance(w, exp.Literal) and w.is_string for w in words):
        return None
    column = test.this
    while isinstance(column, _DRESSED):
        column = column.this
    return column if isinstance(column, exp.Column) else None


def _table_of(column: exp.Column, select: exp.Select) -> str | None:
    """The ``schema.table`` that ``column`` is read from in ``select``."""
    read = {table.alias_or_name.lower(): f"{table.db}.{table.name}".lower()
            for table in select.find_all(exp.Table) if table.db and table.parent_select is select}
    only = next(iter(read.values())) if len(read) == 1 and not column.table else None
    return read.get(column.table.lower(), only)


def _behind(test: exp.Expression, select: exp.Select, queries: dict[str, str],
            kept: bool = True) -> tuple[str, str] | None:
    """The column whose word decides ``test``, also where a model below has made a yes or no of it: ``WHERE is_unpaid``.

    ``kept`` is false under a NOT. ``NOT COALESCE(paid = 'Yes', FALSE)`` counts the ones with nothing there.
    """
    if isinstance(test, exp.Paren):
        return _behind(test.this, select, queries, kept)
    if isinstance(test, exp.Not):
        return _behind(test.this, select, queries, not kept)
    if isinstance(test, exp.Coalesce) and kept and all(e == exp.false() for e in test.expressions):
        return _behind(test.this, select, queries)
    if (column := _held_to_a_word(test)) is not None:
        return (table, column.name) if (table := _table_of(column, select)) else None
    if not isinstance(test, exp.Column) or (table := _table_of(test, select)) not in queries:
        return None
    below = sqlglot.parse_one(queries[table], read="duckdb")
    columns = below.selects if isinstance(below, exp.Select) else []
    made = [e.unalias() for e in columns if e.alias_or_name.lower() == test.name.lower()]
    return _behind(made[0], below, {k: v for k, v in queries.items() if k != table}, kept) if made else None


def _chosen_by(sql: str, queries: dict[str, str]) -> Iterator[tuple[str, str]]:
    """``(schema.table, column)`` of every column a row has to have a certain word in to be counted."""
    for select in sqlglot.parse_one(sql, read="duckdb").find_all(exp.Select):
        if (where := select.args.get("where")) is None:
            continue
        for test in where.this.flatten() if isinstance(where.this, exp.And) else [where.this]:
            if found := _behind(test, select, queries):
                yield found


def _nothing_in(conn, project_dir: Path, table: str, column: str, user: dict) -> tuple[int, int] | None:
    """How many rows of ``table`` have nothing in ``column``, and how many there are. None where that says nothing."""
    name = quote_relation(column)
    empty = f"COALESCE(TRIM(CAST({name} AS VARCHAR)), '') = ''"
    sql = f"SELECT COUNT(*) FILTER (WHERE {empty}) AS nothing, COUNT(*) AS held FROM {quote_relation(table)}"
    if hidden.read_by(sql, hidden.columns(conn, project_dir)):
        return None
    nothing, held = answers.read_rows(conn, sql, user)["rows"][0]
    # Where most are empty, an empty one is how the others are marked: only the cancelled orders say "cancelled".
    return (nothing, held) if nothing and nothing * 2 < held else None


def said(conn, project_dir: Path | None, answer: dict, user: dict, locale: str,
         already: str | None = None) -> str | None:
    """The sentence about the rows with nothing in a column ``answer`` chooses by.

    ``already`` is what stands there from before.
    """
    if project_dir is None or _SAID.search(already or ""):
        return None
    out: dict[str, None] = {}
    try:
        queries = past_balances.model_queries(Path(project_dir))
        models = sorted(past_balances.calculation(project_dir, answer)[1])
        for table, column in dict.fromkeys(c for model in models for c in _chosen_by(queries[model], queries)):
            if (counted := _nothing_in(conn, project_dir, table, column, user)) is None:
                continue
            raw = table.split(".")[0] in ("landing", "bronze")
            out[t("left_empty.of" if raw else "left_empty.rows", locale, count=counted[0], held=counted[1],
                  where=in_words(project_dir, [table], locale)[0],
                  column=hidden.labels(project_dir, [(table, column.lower())])[0])] = None
    except (duckdb.Error, sqlglot.errors.SqlglotError, SemanticError, PermissionError, ValueError) as e:
        logger.info("What %s leaves out could not be counted: %s", answer.get("slug"), error_place(e))
        return None
    return " ".join(out) or None

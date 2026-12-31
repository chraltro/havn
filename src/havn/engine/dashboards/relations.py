"""Relations between tables: what lets a press in one chart reach a chart on another table.

They stand in ``relations.yml`` in the project, one line each, and count once somebody has turned them on:

    relations:
      - many: gold.revenue_by_customer_month.customer_id
        one: bronze.customer.customer_id
        active: true
    columns:
      gold.revenue_by_customer_month.customer_name: bronze.customer.name

``many`` has many rows for each row of ``one``. ``columns`` says that a column is another table's column, also when it is
called something else. A filter goes from the one side to the many, also through a table between, as a condition on the
rows of the table that is read: it is part of the query, which runs with the masks and row rules of whoever looks.
"""

from __future__ import annotations

import logging
import re
from collections import deque
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any, Iterable

import sqlglot
import yaml
from sqlglot import exp

from havn.engine.dashboards.queries import EMPTY, or_empty
from havn.engine.sql_analysis import extract_column_lineage, extract_table_refs
from havn.engine.utils import quote_identifier

logger = logging.getLogger("havn.engine.dashboards.relations")

FILE = "relations.yml"
_COLUMN = re.compile(r"^[\w$]+\.[\w$]+\.[\w$ ]+$")
#: No path from one table to another is longer than this.
MOST_STEPS = 4
MOST = 500

_HEAD = """# Relations between tables. On a dashboard a press or a filter goes from the one side to the many.
# "many" has many rows for each row of "one". Only the ones that are active count.
# "columns" says that a column is another table's column, also when it is called something else.
# havn writes the whole file again when somebody changes it on the screen: your own comments are not kept.
"""


class RelationError(ValueError):
    """A relation that cannot be saved, in words for the screen."""


@dataclass(frozen=True)
class Relation:
    many: str
    one: str
    active: bool = True

    def to_dict(self) -> dict:
        return {"many": self.many, "one": self.one, "active": self.active}


def split(column: str) -> tuple[str, str]:
    """``(table, column)`` of ``schema.table.column``, lower case."""
    table, _, name = column.lower().rpartition(".")
    return table, name


@dataclass(frozen=True)
class Place:
    """What a pressed value is of: the columns that hold the same thing."""

    columns: frozenset[str]

    def in_table(self, table: str) -> str | None:
        return next((split(c)[1] for c in sorted(self.columns) if split(c)[0] == table), None)


@dataclass
class Relations:
    relations: list[Relation] = field(default_factory=list)
    columns: dict[str, str] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.relations or self.columns)

    @cached_property
    def _same(self) -> dict[str, frozenset[str]]:
        """For each column, the ones that hold the same."""
        groups: dict[str, set[str]] = {}
        pairs = [*((r.many, r.one) for r in self.relations if r.active), *self.columns.items()]
        for a, b in ((x.lower(), y.lower()) for x, y in pairs):
            both = groups.get(a, {a}) | groups.get(b, {b})
            for c in both:
                groups[c] = both
        return {c: frozenset(g) for c, g in groups.items()}

    @cached_property
    def _up(self) -> dict[str, list[tuple[str, str, str]]]:
        """From a table to the one side of each of its relations: ``(its own column, table, column)``."""
        out: dict[str, list[tuple[str, str, str]]] = {}
        for r in self.relations:
            if r.active:
                (many, a), (one, b) = split(r.many), split(r.one)
                out.setdefault(many, []).append((a, one, b))
        return out

    def place(self, table: str, column: str) -> Place:
        return Place(self._same.get(f"{table}.{column}".lower(), frozenset({f"{table}.{column}".lower()})))

    def places_named(self, column: str, tables: Iterable[str] = ()) -> list[Place]:
        """The different things that a column called ``column`` can be, in the relations or in ``tables``."""
        name = column.lower()
        known = [c for c in self._same if split(c)[1] == name] + [f"{t}.{name}" for t in tables]
        return list(dict.fromkeys(self.place(*split(c)) for c in known))

    def way(self, table: str, to: Place) -> list[tuple[str, str, str]] | None:
        """The steps from ``table`` to one that has the column, the shortest way; None when there is none, or two."""
        found: list[list[tuple[str, str, str]]] = []
        queue: deque[tuple[str, list]] = deque([(table, [])])
        while queue:
            at, steps = queue.popleft()
            if found and len(steps) > len(found[0]):
                break
            if to.in_table(at) is not None:
                found.append(steps)
                continue
            if len(steps) < MOST_STEPS:
                seen = {table, *(s[1] for s in steps)}
                queue.extend((one, [*steps, (own, one, key)]) for own, one, key in self._up.get(at, []) if one not in seen)
        return found[0] if len(found) == 1 else None

    def two_ways(self, table: str, to: Place) -> bool:
        """Whether there are several ways that are equally short, and nobody has said which counts."""
        return self.way(table, to) is None and self.reaches(table, to)

    def reaches(self, table: str, to: Place) -> bool:
        seen, queue = set(), [table]
        while queue:
            at = queue.pop()
            if to.in_table(at) is not None:
                return True
            if at not in seen:
                seen.add(at)
                queue += [one for _, one, _ in self._up.get(at, [])]
        return False

    def one_sides(self, table: str) -> set[str]:
        """The tables ``table`` has many rows for each row of, also through others."""
        out: set[str] = set()
        queue = [table]
        while queue:
            for _, one, _ in self._up.get(queue.pop(), []):
                if one not in out:
                    out.add(one)
                    queue.append(one)
        return out


# ---------------------------------------------------------------------------
# The file
# ---------------------------------------------------------------------------


def path(project_dir: Path) -> Path:
    return project_dir / FILE


def read(text: str) -> tuple[Relations, list[str]]:
    """The relations in ``text``, and what in it is not understood."""
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        return Relations(), [f"{FILE} cannot be read: {' '.join(str(e).split())[:200]}"]
    if not isinstance(data, dict):
        return Relations(), [f"{FILE} has no list called relations"]
    problems: list[str] = []
    relations: list[Relation] = []
    for item in data.get("relations") or []:
        many, one = (str(item.get(k) or "").strip() for k in ("many", "one")) if isinstance(item, dict) else ("", "")
        if not _COLUMN.match(many) or not _COLUMN.match(one):
            problems.append(f"{FILE}: a relation needs many and one, each as schema.table.column, and not {str(item)[:80]}")
            continue
        relations.append(Relation(many, one, item.get("active") is not False))
    columns: dict[str, str] = {}
    given = data.get("columns") or {}
    for a, b in given.items() if isinstance(given, dict) else []:
        if _COLUMN.match(str(a)) and _COLUMN.match(str(b)):
            columns[str(a)] = str(b)
        else:
            problems.append(f"{FILE}: columns needs schema.table.column on both sides, and not {str(a)[:40]}: {str(b)[:40]}")
    return Relations(relations[:MOST], columns), problems


_kept: dict[Path, tuple[tuple[int, int], tuple[Relations, list[str]]]] = {}


def load(project_dir: Path) -> tuple[Relations, list[str]]:
    file = path(project_dir)
    try:
        stat = file.stat()
        stamp = (stat.st_mtime_ns, stat.st_size)
        if file not in _kept or _kept[file][0] != stamp:
            _kept[file] = (stamp, read(file.read_text(encoding="utf-8")))
        return _kept[file][1]
    except FileNotFoundError:
        return Relations(), []
    except (OSError, UnicodeDecodeError) as e:
        return Relations(), [f"{FILE} cannot be read: {e}"]


def stamp(project_dir: Path) -> str:
    """What changes when the file does."""
    try:
        stat = path(project_dir).stat()
    except OSError:
        return ""
    return f"{stat.st_mtime_ns}.{stat.st_size}"


def write(project_dir: Path, relations: Relations) -> None:
    if len(relations.relations) > MOST:
        raise RelationError(f"There can be at most {MOST} relations")
    for c in [*(x for r in relations.relations for x in (r.many, r.one)), *(x for pair in relations.columns.items() for x in pair)]:
        if not _COLUMN.match(c):
            raise RelationError(f"{c} is not a column. Write it as schema.table.column")
    for r in relations.relations:
        if split(r.many)[0] == split(r.one)[0]:
            raise RelationError("A relation goes between two tables")
    data: dict[str, Any] = {"relations": [r.to_dict() for r in relations.relations]}
    if relations.columns:
        data["columns"] = dict(sorted(relations.columns.items()))
    file = path(project_dir)
    tmp = file.with_name(f".{file.name}.tmp")
    tmp.write_text(_HEAD + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=200), encoding="utf-8")
    tmp.replace(file)


# ---------------------------------------------------------------------------
# A filter on its way
# ---------------------------------------------------------------------------


def _literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return repr(value)
    return "'" + str(value).replace("'", "''") + "'"


def condition(column: str, kind: str, value: Any) -> str | None:
    """What a filter of ``kind`` asks of ``column``. The value has been through ``normalize_filter_value``."""
    at = quote_identifier(column)
    if kind == "known":
        return f"{at} IS NOT NULL"
    if kind == "multi_select":
        named = [v for v in value if v != EMPTY]
        return or_empty(at, f"{at} IN ({', '.join(map(_literal, named))})" if named else None, EMPTY in value)
    if value is None or value == EMPTY:
        return f"{at} IS NULL"
    if kind == "number_range":
        parts = [f"{at} {op} {_literal(value[k])}" for k, op in (("min", ">="), ("max", "<=")) if value.get(k) is not None]
        return " AND ".join(parts) or None
    if kind == "date_range":
        parts = [f"{at} >= {_literal(value['from'])}"] if value.get("from") else []
        if value.get("to"):
            parts.append(f"{at} < CAST({_literal(str(value['to'])[:10])} AS DATE) + INTERVAL 1 DAY")
        return " AND ".join(parts) or None
    if kind == "text":
        return f"contains(lower(CAST({at} AS VARCHAR)), {_literal(str(value).lower())})"
    return f"{at} = {_literal(value)}"


@dataclass(frozen=True)
class Pick:
    """A value somebody has chosen: what it is called on the page, and what it is of."""

    name: str
    place: Place
    kind: str
    value: Any


def rows_of(relations: Relations, table: str, pick: Pick) -> str | None:
    """The condition on the rows of ``table`` that ``pick`` makes, or None when it does not reach them."""
    steps = relations.way(table, pick.place)
    if steps is None:
        return None
    last = steps[-1][1] if steps else table
    asked = condition(pick.place.in_table(last), pick.kind, pick.value)
    for own, one, key in reversed(steps):
        asked = asked and f"{quote_identifier(own)} IN (SELECT {quote_identifier(key)} FROM {'.'.join(map(quote_identifier, one.split('.')))} WHERE {asked})"
    return asked


def tables_of(sql: str) -> list[str]:
    return [t.lower() for t in extract_table_refs(sql)]


@dataclass
class Rows:
    """The rows of a table that are left: the conditions on them, or the query that is read in the table's place."""

    conditions: list[str] = field(default_factory=list)
    instead: str | None = None


def narrowed(sql: str, rows_of_table: dict[str, Rows]) -> str:
    """``sql`` with each table in ``rows_of_table`` read with only the rows that are left, wherever it stands in the query."""
    tree = sqlglot.parse_one(sql, read="duckdb")
    for table in list(tree.find_all(exp.Table)):
        asked = rows_of_table.get(f"{table.db}.{table.name}".lower()) if table.db else None
        if not asked:
            continue
        name, bare = table.alias or table.name, table.copy()
        bare.set("alias", None)
        for part in ("joins", "pivots", "sample"):
            bare.set(part, None)
        source = sqlglot.parse_one(asked.instead, read="duckdb").subquery("made") if asked.instead else bare
        rows = exp.select("*").from_(source).where(*asked.conditions, dialect="duckdb")
        inner = exp.Subquery(this=rows, alias=exp.TableAlias(this=exp.to_identifier(name, quoted=True), columns=(table.args["alias"].args.get("columns") if table.args.get("alias") else None)))
        for part in ("joins", "pivots", "sample"):
            if table.args.get(part):
                inner.set(part, table.args[part])
        table.replace(inner)
        for column in tree.find_all(exp.Column):
            # "gold.sales.amount" names a table that is no longer there by that name.
            if column.args.get("db") and f"{column.args['db'].name}.{column.table}".lower() == f"{bare.db}.{bare.name}".lower():
                column.set("db", None)
    return tree.sql(dialect="duckdb")


def origin(sql: str, column: str, catalog: dict[str, list[str]]) -> tuple[str, str] | None:
    """The table and the column of it that ``column`` of a query's result is, or None for one that is worked out."""
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return None
    found = extract_column_lineage(sql, extract_table_refs(sql, ast=tree), column_catalog=catalog, ast=tree)
    leaves = {k.lower(): v for k, v in found.items()}.get(column.lower()) or []
    places = {(str(leaf["source_table"]).lower(), str(leaf["source_column"]).lower()) for leaf in leaves if leaf["source_column"] != "*"}
    if len(places) != 1:
        return None
    said = next((e for e in getattr(tree, "expressions", []) if e.alias_or_name.lower() == column.lower()), None)
    # A year of a date or half of an amount is not the column itself.
    if said is not None and not isinstance(said.unalias().unnest(), (exp.Column, exp.Cast)):
        return None
    return places.pop()

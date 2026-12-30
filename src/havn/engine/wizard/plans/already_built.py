"""Whether a number that was just built is in the workspace already, in a table somebody else made.

Two tables with one number drift apart, and then nobody knows which is right.
Whether the older one means the same is for the user to say: two numbers can be
equal today and be counted differently. So this only finds the table, by its
rows and not by its name, and says nothing of what they hold.

A table with a name about the same thing and another number is named too
(:func:`another_number`), and the answer stands as it is.
"""

from __future__ import annotations

import logging
import re
from typing import Iterable

import duckdb

from havn.engine.sql_analysis import parse_assertions, parse_grain
from havn.engine.utils import quote_identifier
from havn.engine.wizard import warehouse
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.plans.parts import columns_in, expression

logger = logging.getLogger("havn.wizard")

#: Fewer rows than this can be alike by chance, and in more it takes too long to look.
FEWEST_ROWS, MOST_ROWS = 3, 200_000
#: How much of the new table must be in the other, and of the other in the new.
ROWS_FOUND, ROWS_COVERED = 0.9, 0.75
#: Two numbers this close are the same one, rounded. So many of them must be.
ROUNDED, VALUES_ALIKE = 0.005, 0.95

_NUMBERS = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "FLOAT",
            "DOUBLE", "DECIMAL")


def _kind(type_name: str) -> str | None:
    name = type_name.upper().split("(")[0]
    if name in _NUMBERS:
        return "number"
    if name == "DATE" or name.startswith("TIMESTAMP"):
        return "date"
    return "text" if name in ("VARCHAR", "UUID") else None


def _key(alias: str, column: str, kind: str) -> str:
    c = f"{alias}.{quote_identifier(column)}"
    return f"CAST({c} AS DATE)" if kind == "date" else f"lower(trim(CAST({c} AS VARCHAR)))"


def _what_it_holds(plan: dict) -> tuple[str, list[list[str]], list[str]] | None:
    """``(gold model, the ways to tell its rows apart, the columns its numbers are in)`` of the answer's first metric."""
    metric = plans.first_metric(plan)
    tree = expression(metric.measure) if metric else None
    if metric is None or tree is None:
        return None
    model = metric.model.lower()
    content = next((str(f.get("content") or "") for f in plan.get("files") or []
                    if plans.model_name(str(f.get("path") or "")) == model), None)
    values = columns_in(tree)
    if content is None or not values:
        return None
    named = [a.split("(", 1)[1].rstrip(") ").strip() for a in parse_assertions(content) if a.strip().startswith("unique(")]
    split = [*metric.dimensions, *([metric.time_dimension] if metric.time_dimension else [])]
    ways = [[str(c).lower() for c in way] for way in (split, parse_grain(content), named[:1]) if way]
    return model, ways, values


def find(conn: duckdb.DuckDBPyConnection, plan: dict, others: Iterable[str]) -> dict | None:
    """The table among ``others`` that holds the number of ``plan``, which is built: ``{"table", "exact"}``, or None.

    ``parts`` is set when the number is worked out of several, and it is those that are there.
    """
    held = _what_it_holds(plan)
    if held is None:
        return None
    new, ways, values = held
    columns = _columns(conn, new)
    if any(columns.get(v) != "number" for v in values):
        return None
    size = warehouse.row_count(conn, *new.split(".", 1))
    if not FEWEST_ROWS <= size <= MOST_ROWS:
        return None
    ways = [w for w in ways if all(columns.get(c) for c in w) and _tells_apart(conn, new, w, columns, size)]
    first = quote_identifier(values[0])
    if not ways or warehouse.distinct_count(conn, _table(new), [first], f"{first} <> 0") < FEWEST_ROWS:
        return None
    found: list[dict] = []
    for other in others:
        try:
            if got := _alike(conn, new, other, ways, values, columns, size):
                found.append(got)
        except duckdb.Error:  # a view that no longer works is no table to read from
            logger.info("Could not compare %s with %s", new, other)
    found.sort(key=lambda f: (not f["exact"], not f["table"].startswith("gold."), f["table"]))
    return {**found[0], **({"parts": True} if len(values) > 1 else {})} if found else None


#: Words in the name of a table that say how it is made and not what it is about.
_HOW = {"gold", "by", "per", "of", "and", "the", "for", "in", "with", "month", "monthly", "year", "yearly", "quarter", "week", "day", "daily", "date", "total",
        "totals", "sum", "amount", "summary", "report", "v", "vw", "view", "tbl", "fct", "fact", "dim", "mart", "maned", "måned", "maaned", "mnd", "aar", "år", "uke", "dag", "dato",
        "kvartal", "totalt", "og", "av", "i"}


def _about(name: str) -> set[str]:
    return {w[:-1] if len(w) > 4 and w.endswith("s") else w for w in re.split(r"[^a-zæøå0-9]+", name.lower()) if w} - _HOW


def another_number(conn: duckdb.DuckDBPyConnection, plan: dict, others: Iterable[str]) -> dict | None:
    """The gold table among ``others`` that is about the same as ``plan`` by its name and has another number for the same
    months or names: ``{"table", "column", "key"}``. ``key`` is its date, where one row is one period."""
    held = _what_it_holds(plan)
    if held is None:
        return None
    new, ways, _ = held
    metric = plans.first_metric(plan)
    mine = _about(new.split(".", 1)[1]) | _about(metric.name if metric else "")
    # What two numbers are split by says nothing of whether they are about the same: "overtime by department" and "stops by department".
    split = {w for way in ways for c in way for w in _about(c)}
    columns = _columns(conn, new)
    found = []
    for other in others:
        its = _about(other.split(".", 1)[1])
        if not other.startswith("gold.") or not mine & its - split or len(mine & its) < 2 or len(mine & its) * 3 < len(its) * 2:
            continue
        try:
            theirs = _columns(conn, other)
            key = next((k for w in ways if all(columns.get(c) for c in w) and (k := _same_columns(conn, new, other, w, columns, theirs))), None)
            numbers = [c for c, kind in theirs.items() if kind == "number" and c not in (key or [])]
            if key is None or not numbers or not _tells_apart(conn, other, key, theirs, warehouse.row_count(conn, *other.split(".", 1))):
                continue
        except duckdb.Error:
            logger.info("Could not compare %s with %s", new, other)
            continue
        best = max(numbers, key=lambda c: (len(_about(c) & mine), len(_about(c) & its), -len(_about(c) - mine)))
        if _about(best) & mine:
            found.append((-len(mine & its), other, {"table": other, "column": best, "key": key[0] if len(key) == 1 and theirs[key[0]] == "date" else None}))
    return min(found, key=lambda f: f[:2])[2] if found else None


def newest_rows(found: dict) -> str:
    """The SELECT of the newest numbers in what :func:`another_number` found. Whoever reads it may see the column masked, so nothing is asked of it."""
    key, column = quote_identifier(found["key"]), quote_identifier(found["column"])
    return f"SELECT {key}, {column} FROM {_table(found['table'])} WHERE {key} IS NOT NULL ORDER BY 1 DESC LIMIT 2"


def _table(name: str) -> str:
    return ".".join(quote_identifier(part) for part in name.split(".", 1))


def _columns(conn, name: str) -> dict[str, str]:
    return {c.lower(): kind for c, type_name in warehouse.columns_of(conn, *name.split(".", 1)) if (kind := _kind(type_name))}


def _tells_apart(conn, name: str, key: list[str], columns: dict[str, str], size: int) -> bool:
    return warehouse.distinct_count(conn, _table(name), [_key("t", c, columns[c]) for c in key]) == size


def _alike(conn, new: str, other: str, ways: list[list[str]], values: list[str], columns: dict[str, str], size: int) -> dict | None:
    theirs = _columns(conn, other)
    numbers = [c for c, kind in theirs.items() if kind == "number"]
    rows = warehouse.row_count(conn, *other.split(".", 1)) if numbers else 0
    if not size * ROWS_FOUND <= rows <= size / ROWS_COVERED:
        return None
    for way in ways:
        key = _same_columns(conn, new, other, way, columns, theirs)
        if key is None or not _tells_apart(conn, other, key, theirs, rows):
            continue
        pairs = [(v, c) for v in values for c in numbers if c not in key]
        if not pairs:
            continue
        on = " AND ".join(f"{_key('a', a, columns[a])} = {_key('b', b, theirs[b])}" for a, b in zip(way, key))
        alike: list[str] = []
        for v, c in pairs:
            gap = f"abs(coalesce(CAST(a.{quote_identifier(v)} AS DOUBLE), 0) - coalesce(CAST(b.{quote_identifier(c)} AS DOUBLE), 0))"
            size_of = f"greatest(abs(coalesce(CAST(a.{quote_identifier(v)} AS DOUBLE), 0)), 1e-9)"
            alike += [f"{gap} <= {ROUNDED} * {size_of}", f"{gap} <= 1e-9 * greatest({size_of}, 1)"]
        common, *got = warehouse.paired_counts(conn, _table(new), _table(other), on, alike)
        if common < size * ROWS_FOUND or common < rows * ROWS_COVERED:
            continue
        near = {p: got[2 * i] for i, p in enumerate(pairs)}
        same = {p: got[2 * i + 1] for i, p in enumerate(pairs)}
        if all(max(near[p] for p in pairs if p[0] == v) >= common * VALUES_ALIKE for v in values):
            whole = common == size == rows
            return {"table": other, "exact": whole and all(max(same[p] for p in pairs if p[0] == v) == common for v in values)}
    return None


def _same_columns(conn, new: str, other: str, way: list[str], columns: dict[str, str], theirs: dict[str, str]) -> list[str] | None:
    """The columns of ``other`` that hold what ``way`` holds: of the same name, or else with the same values."""
    out: list[str] = []
    for c in way:
        free = [o for o, kind in theirs.items() if kind == columns[c] and o not in out]
        if c in free:
            out.append(c)
            continue
        if columns[c] == "number":
            return None  # two runs of numbers can hold the same ones and be about different things
        for o in free:
            mine, its = _key("a", c, columns[c]), _key("b", o, theirs[o])
            shared, all_of_them = warehouse.values_found(conn, _table(new), mine, _table(other), its)
            if shared >= all_of_them * ROWS_FOUND:
                out.append(o)
                break
        else:
            return None
    return out

"""Which models are about the same thing, and which models nobody reads.

Two models are about the same thing when their rows are told apart by the same column of the same table, and they have
rows in common. Nothing here asks a language model.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp

from havn.engine.diff import model_key
from havn.engine.sql_analysis import extract_column_lineage
from havn.engine.tidy.conditions import can_have, conditions
from havn.engine.used_by import readers
from havn.engine.utils import quote_identifier, quote_path
from havn.engine.wizard import sessions, warehouse
from havn.engine.wizard.plans.plan import model_name, sql_body

logger = logging.getLogger("havn.tidy")

#: Raw tables, and those each made for something. Gold is only looked at for whether it is used.
_NOT_MERGED = ("landing", "bronze", "gold")
_READERS = ("export", "ingest", "notebooks", "tests", "contracts", "macros", "metrics", "simple", "orchestration")
_READ_BYTES = 2_000_000
#: How long the tables may be held against each other before the rest is left for another time.
SECONDS = 30.0
#: The kinds of value that name a row. Two amounts or dates that are never the same are so by chance.
_NAMES_A_ROW = {"VARCHAR", "UUID", "INTEGER", "BIGINT", "HUGEINT", "SMALLINT", "UINTEGER", "UBIGINT"}
_FIRST_ROWS = 10_000


@dataclass
class Found:
    groups: list[dict[str, Any]] = field(default_factory=list)
    unused: list[dict[str, Any]] = field(default_factory=list)
    #: Whether every pair was looked at.
    all_seen: bool = True
    #: How many models were held against each other, and those that could not be.
    compared: int = 0
    unclear: list[str] = field(default_factory=list)


def drafts(project_dir: Path) -> set[str]:
    """Models of answers nobody has said are right yet. They go with their session."""
    out: set[str] = set()
    for s in sessions.all_sessions(project_dir):
        for version in (s.data, s.data.get("before") or {}):
            build = version.get("build") or {}
            out |= {*(build.get("created_files") or []), *(build.get("adopted") or [])}
    return {str(n).lower() for p in out if (n := model_name(p))}


def texts(project_dir: Path) -> dict[str, str]:
    """Every file outside ``transform/`` that may name a table, in lower case."""
    out = {}
    paths = [project_dir / "project.yml", *(p for f in _READERS for p in sorted((project_dir / f).rglob("*")))]
    for path in paths:
        try:
            if path.is_file() and path.stat().st_size <= _READ_BYTES:
                out[path.relative_to(project_dir).as_posix()] = path.read_text(encoding="utf-8").lower()
        except (OSError, UnicodeDecodeError):
            continue
    return out


def names(name: str, text: str) -> bool:
    return re.search(rf"(?<![\w.]){re.escape(name)}(?!\w)", text.replace('"', "")) is not None


def is_plain(model: Any) -> bool:
    """A table or a view that is one query, built from nothing every time."""
    return model.materialized in ("table", "view") and str(model.path).endswith(".sql")


def _origins(models: dict[str, Any], columns: dict[str, list[str]]) -> dict[str, dict[str, frozenset]]:
    """``{model: {column: the raw columns it is made of}}``, followed through other models."""
    out: dict[str, dict[str, frozenset]] = {}

    def of(name: str) -> dict[str, frozenset]:
        if name in out:
            return out[name]
        out[name] = {}
        model = models[name]
        try:
            made = extract_column_lineage(
                sql_body(model.sql), depends_on=list(model.depends_on), column_catalog=columns
            )
        except (duckdb.Error, sqlglot.errors.SqlglotError, RecursionError, ValueError, KeyError) as e:
            logger.debug("No lineage for %s: %s", name, e)
            return out[name]
        for column, sources in made.items():
            raw: set[tuple[str, str]] = set()
            for s in sources:
                table, at = str(s["source_table"]).lower(), str(s["source_column"]).lower()
                before = of(table) if table in models and not table.startswith(("landing.", "bronze.")) else {}
                raw |= before.get(at) or {(table, at)}
            out[name][column.lower()] = frozenset(raw)
        return out[name]

    for name in models:
        of(name)
    return out


def _compare(conn, a: dict, b: dict) -> dict[str, Any] | None:
    """How the rows of two tables go together, by their keys. None when they have no row in common."""
    ka = [f"a.{quote_identifier(c)}::VARCHAR" for c in a["key"]]
    kb = [f"b.{quote_identifier(c)}::VARCHAR" for c in b["key"]]
    on = " AND ".join(f"{x} IS NOT DISTINCT FROM {y}" for x, y in zip(ka, kb, strict=True))
    shared = [c for c in a["columns"] if c in b["columns"] and c not in a["key"]]
    other = [
        f"count(*) FILTER (WHERE a._in AND b._in AND a.{q}::VARCHAR IS DISTINCT FROM b.{q}::VARCHAR)"
        for q in map(quote_identifier, shared)
    ]
    sides = ("a._in AND b._in", "b._in IS NULL", "a._in IS NULL")
    counted = ", ".join([*(f"count(*) FILTER (WHERE {w})" for w in sides), *other])
    row = conn.execute(
        f"SELECT {counted} FROM (SELECT *, true AS _in FROM {a['relation']}) a "
        f"FULL JOIN (SELECT *, true AS _in FROM {b['relation']}) b ON {on}"
    ).fetchone()
    if not row[0]:
        return None
    return {
        "both": row[0],
        "only": {a["model"]: row[1], b["model"]: row[2]},
        "differ": {c: n for c, n in zip(shared, row[3:], strict=True) if n},
    }


def _told_apart(conn, name: str, key: list[str]) -> int | None:
    """How many rows a table has, or None when its key does not tell them apart."""
    cols = ", ".join(quote_identifier(c) for c in key)
    rows, distinct = conn.execute(
        f"SELECT count(*), (SELECT count(*) FROM (SELECT DISTINCT {cols} FROM {quote_path(*name.split('.', 1))})) "
        f"FROM {quote_path(*name.split('.', 1))}"
    ).fetchone()
    return rows if rows == distinct else None


def _each_different(conn, name: str, columns: list[str]) -> list[str]:
    """The ``columns`` with a value in every row and no value twice. Most are ruled out by the first rows."""
    table = quote_path(*name.split(".", 1))
    for rows in (f"(SELECT * FROM {table} LIMIT {_FIRST_ROWS})", table):
        if not columns:
            break
        counted = ", ".join(f"count(DISTINCT {quote_identifier(c)})" for c in columns)
        total, *distinct = conn.execute(f"SELECT count(*), {counted} FROM {rows}").fetchone()
        columns = [c for c, n in zip(columns, distinct, strict=True) if n == total]
    return columns


def _worked_out(sql: str) -> set[str]:
    """The columns that are a sum, a highest or the like: the last invoice of a customer is not an invoice."""
    try:
        tree = sqlglot.parse_one(sql_body(sql), read="duckdb")
    except sqlglot.errors.SqlglotError:
        return set()
    shown = (e for s in tree.find_all(exp.Select) for e in s.expressions)
    return {e.alias_or_name.lower() for e in shown if e.find(exp.AggFunc)}


def _shown_by_rows(conn, m: Any, made_of: dict[str, frozenset], columns: list[str]) -> list[str]:
    """The columns that each tell the rows of a model apart. In a small table a town can be there once by chance, so
    those that do it in the raw table too go first, and only those of one raw table.
    """
    name = m.full_name.lower()
    types = {f"{s}.{t}.{c}".lower(): kind for s, t, c, kind in warehouse.every_column(conn)}
    left_out = _worked_out(m.sql)
    might = [
        c for c in columns
        if len(made_of.get(c, ())) == 1 and c not in left_out and types.get(f"{name}.{c}") in _NAMES_A_ROW
    ]
    different = _each_different(conn, name, might)
    sure: list[tuple[str, str]] = []
    for c in different:
        ((table, raw),) = made_of[c]
        if f"{table}.{raw}" in types and _each_different(conn, table, [raw]):
            sure.append((table, c))
    return [c for table, c in sure if table == sure[0][0]] or different[:1]


def _keys(
    conn, m: Any, config: Any, made_of: dict[str, frozenset], columns: list[str]
) -> dict[tuple, list[str]]:
    """``{the raw columns: the columns}`` that tell a model's rows apart: what it says itself, or what its rows show."""
    said = [c.lower() for c in model_key(m, config) or []]
    if not said:
        possible = [[c] for c in _shown_by_rows(conn, m, made_of, columns)]
    elif all(c in columns and made_of.get(c) for c in said) and _told_apart(conn, m.full_name, said):
        possible = [said]
    else:
        possible = []
    out: dict[tuple, list[str]] = {}
    for key in possible:
        paired = sorted((str(sorted(made_of[c])), c) for c in key)
        out.setdefault(tuple(o for o, _ in paired), [c for _, c in paired])
    return out


def _candidates(
    conn, project_dir: Path, config: Any, models: dict[str, Any], columns: dict[str, list[str]]
) -> tuple[list[dict], list[str]]:
    """The models to hold against each other, and those where nothing tells the rows apart."""
    not_yet = drafts(project_dir)
    made_of = _origins(models, columns)
    out, unclear = [], []
    for name, m in sorted(models.items()):
        if m.schema.lower() in _NOT_MERGED or name in not_yet or name not in columns or not is_plain(m):
            continue
        relation = quote_path(*name.split(".", 1))
        rows = conn.execute(f"SELECT count(*) FROM {relation}").fetchone()[0]
        if not rows:
            continue
        if keys := _keys(conn, m, config, made_of[name], columns[name]):
            out.append({"model": name, "keys": keys, "rows": rows, "columns": columns[name], "relation": relation})
        else:
            unclear.append(m.full_name)
    return out, unclear


def _together(pairs: list[tuple[str, str]]) -> list[set[str]]:
    groups: list[set[str]] = []
    for a, b in pairs:
        touched = [g for g in groups if a in g or b in g]
        groups = [g for g in groups if g not in touched] + [set().union({a, b}, *touched)]
    return groups


def _differing(members: list[str], models: dict[str, Any]) -> list[dict[str, Any]]:
    """The conditions only some of the models have, and whether the others could have them too."""
    of = {n: conditions(models[n].sql) for n in members}
    out: dict[str, dict[str, Any]] = {}
    for n in members:
        for c in of[n]:
            out.setdefault(c["id"], {**c, "in": []})["in"].append(n)
    return [
        {**c, "can_change": bool(c["table"]) and all(can_have(models[n].sql, c) for n in members)}
        for c in out.values()
        if len(set(c["in"])) < len(members)
    ]


def by_name(models: list) -> dict[str, Any]:
    return {m.full_name.lower(): m for m in models}


def _columns_of(conn, models: dict[str, Any]) -> dict[str, list[str]]:
    schemas = {m.schema for m in models.values()} | {d.split(".", 1)[0] for m in models.values() for d in m.depends_on}
    return {
        f"{s}.{t}".lower(): [c.lower() for c in cols]
        for schema in sorted(schemas)
        for (s, t), cols in warehouse.columns_in(conn, (schema,)).items()
    }


def _alike(conn, there: list[dict], until: float) -> tuple[dict[tuple[str, str], dict], bool]:
    """The pairs with rows in common, and whether there was time to look at every pair."""
    pairs: dict[tuple[str, str], dict] = {}
    for a, b in combinations(there, 2):
        same = next((origin for origin in a["keys"] if origin in b["keys"]), None)
        if same is None:
            continue
        if time.monotonic() > until:
            return pairs, False
        try:
            a["key"], b["key"] = a["keys"][same], b["keys"][same]
            if how := _compare(conn, a, b):
                pairs[a["model"], b["model"]] = how
        except duckdb.Error as e:
            logger.warning("Could not compare %s with %s: %s", a["model"], b["model"], e)
    return pairs, True


def find(conn, project_dir: Path, config: Any, models: dict[str, Any], *, seconds: float = SECONDS) -> Found:
    """The groups of models about one thing, and the models nobody reads."""
    until = time.monotonic() + seconds
    columns = _columns_of(conn, models)
    there, unclear = _candidates(conn, project_dir, config, models, columns)
    pairs, all_seen = _alike(conn, there, until)
    found = Found(all_seen=all_seen, compared=len(there), unclear=unclear)
    seen_by = readers(project_dir, config, conn)
    of = {c["model"]: c for c in there}
    for group in _together(list(pairs)):
        members = sorted(group, key=lambda n: (-of[n]["rows"], n))
        found.groups.append(
            {
                "id": "+".join(sorted(members)),
                "models": [_shown(n, of[n], models, seen_by) for n in members],
                "pairs": [{"models": list(p), **how} for p, how in pairs.items() if set(p) <= group],
                "conditions": _differing(members, models),
            }
        )
    found.unused = _unused(conn, project_dir, models, columns, seen_by)
    return found


def _shown(name: str, at: dict, models: dict[str, Any], seen_by: list[dict]) -> dict[str, Any]:
    m = models[name]
    below = [n for n, o in models.items() if name in {d.lower() for d in o.depends_on}]
    tables = {name, *below}
    return {
        "name": m.full_name,
        "about": m.description or "",
        "rows": at["rows"],
        "key": at["key"],
        "columns": len(at["columns"]),
        "readers": sorted(models[n].full_name for n in below),
        "uses": [
            {k: u.get(k) for k in ("kind", "name", "id")}
            for u in seen_by
            if u["kind"] != "metric" and u["tables"] & tables
        ],
    }


def _unused(
    conn, project_dir: Path, models: dict[str, Any], columns: dict[str, list[str]], seen_by: list[dict]
) -> list[dict]:
    """Models after bronze that no model, answer, dashboard or file names."""
    read = (
        {d.lower() for m in models.values() for d in m.depends_on}
        | {t for r in seen_by for t in r["tables"]}
        | drafts(project_dir)
    )
    files = "\n".join(texts(project_dir).values()) + "\n".join(
        str(r[0]).lower() for r in warehouse.widgets_as_text(conn)
    )
    out = []
    for name, m in sorted(models.items()):
        if (
            m.schema.lower() in ("landing", "bronze")
            or name in read
            or m.materialized == "ephemeral"
            or names(name, files)
        ):
            continue
        rows = (
            conn.execute(f"SELECT count(*) FROM {quote_path(*name.split('.', 1))}").fetchone()[0]
            if name in columns
            else None
        )
        out.append({"name": m.full_name, "about": m.description or "", "rows": rows})
    return out

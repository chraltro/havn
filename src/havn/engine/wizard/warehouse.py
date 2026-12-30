"""Catalog reads and metering for the wizard: names, types and counts only.

With ``reconcile.py`` and ``answers.py`` this is one of three modules of the
wizard package that run SQL (a test enforces it). Nothing here returns a
value from a table: only names, types, row counts and token totals, so
nothing here can carry customer data into a prompt by accident.
"""

from __future__ import annotations

import uuid
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import duckdb

from havn.engine.utils import quote_identifier


def tables_in(conn, schema: str) -> list[str]:
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE lower(table_schema) = ? ORDER BY 1",
        [schema.lower()],
    ).fetchall()
    return [str(r[0]) for r in rows]


def table_exists(conn, schema: str, table: str) -> bool:
    return bool(conn.execute(
        "SELECT 1 FROM information_schema.tables WHERE lower(table_schema) = ? AND lower(table_name) = ?",
        [schema.lower(), table.lower()],
    ).fetchall())


def columns_of(conn, schema: str, table: str) -> list[tuple[str, str]]:
    rows = conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE lower(table_schema) = ? AND lower(table_name) = ? ORDER BY ordinal_position",
        [schema.lower(), table.lower()],
    ).fetchall()
    return [(str(c), str(t)) for c, t in rows]


def widgets_as_text(conn) -> list[tuple]:
    """Every tile of every dashboard as one JSON text, to see what is named in them."""
    return conn.execute("SELECT to_json(w) FROM _havn.dashboard_widgets w").fetchall()


def source_columns(conn) -> dict[str, set[str]]:
    """``schema.table`` to column names, in lower case, for every bronze and landing relation."""
    rows = conn.execute(
        "SELECT lower(table_schema), lower(table_name), lower(column_name) FROM information_schema.columns "
        "WHERE lower(table_schema) IN ('bronze', 'landing')"
    ).fetchall()
    out: dict[str, set[str]] = {}
    for schema, table, column in rows:
        out.setdefault(f"{schema}.{table}", set()).add(column)
    return out


def columns_in(conn, schemas: tuple[str, ...]) -> dict[tuple[str, str], list[str]]:
    """``(schema, table)`` → column names, for every table and view in ``schemas``."""
    out: dict[tuple[str, str], list[str]] = {}
    marks = ", ".join("?" for _ in schemas)
    for schema, table, column in conn.execute(
        "SELECT table_schema, table_name, column_name FROM information_schema.columns "
        f"WHERE lower(table_schema) IN ({marks}) AND table_catalog = current_database() "
        "ORDER BY table_schema DESC, table_name, ordinal_position", list(schemas),
    ).fetchall():
        out.setdefault((str(schema), str(table)), []).append(str(column))
    return out


def every_column(conn) -> list[tuple[str, str, str, str]]:
    """``(schema, table, column, type)`` of every table and view, in the order the columns stand."""
    return conn.execute(
        "SELECT schema_name, table_name, column_name, data_type FROM duckdb_columns() WHERE NOT internal AND database_name = current_database() "
        "ORDER BY schema_name, table_name, column_index").fetchall()


def relations(conn) -> set[str]:
    """``schema.table`` of every table and view that holds the workspace's data: not havn's own, not the catalog."""
    return {f"{schema}.{table}" for schema, table in conn.execute(
        "SELECT lower(table_schema), lower(table_name) FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND lower(table_schema) NOT IN ('_havn', 'information_schema', 'pg_catalog')"
    ).fetchall()}


def row_count(conn, schema: str, table: str, where: str = "true") -> int:
    return int(conn.execute(f"SELECT count(*) FROM {quote_identifier(schema)}.{quote_identifier(table)} WHERE {where}").fetchall()[0][0])


def filled(conn, schema: str, table: str, columns: list[str]) -> set[str]:
    """Those of ``columns`` that have a value in some row."""
    counts = ", ".join(f"count({quote_identifier(c)})" for c in columns)
    found = conn.execute(f"SELECT {counts} FROM {quote_identifier(schema)}.{quote_identifier(table)}").fetchone()
    return {c for c, n in zip(columns, found) if n}


def drop_columns(conn, schema: str, table: str, columns: list[str]) -> None:
    for column in columns:
        conn.execute(f"ALTER TABLE {quote_identifier(schema)}.{quote_identifier(table)} DROP COLUMN IF EXISTS {quote_identifier(column)}")


def most_common(conn, schema: str, table: str, column: str, limit: int) -> list[tuple[str, int]]:
    """The values of a column as text with how many rows have each, the most common first."""
    return conn.execute(f"SELECT CAST({quote_identifier(column)} AS VARCHAR), count(*) FROM {quote_identifier(schema)}.{quote_identifier(table)} WHERE {quote_identifier(column)} IS NOT NULL "
                        f"GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {int(limit)}").fetchall()


def found_in(conn, column: tuple[str, str, str], reference: tuple[str, str, str]) -> tuple[int, int]:
    """How many of the different values of ``column`` are in ``reference``, and how many there are. Both are (schema, table, column)."""
    (s, t, c), (rs, rt, rc) = column, reference
    return conn.execute(f"SELECT count(*) FILTER (v IN (SELECT {quote_identifier(rc)} FROM {quote_identifier(rs)}.{quote_identifier(rt)})), count(*) "
                        f"FROM (SELECT DISTINCT {quote_identifier(c)} AS v FROM {quote_identifier(s)}.{quote_identifier(t)} WHERE {quote_identifier(c)} IS NOT NULL)").fetchone()


def is_unique(conn, schema: str, table: str, column: str) -> bool:
    """Whether ``column`` names each row of the table: every value once, and none missing."""
    row = conn.execute(f"SELECT COUNT(*) > 0 AND COUNT(*) = COUNT(DISTINCT {quote_identifier(column)}) FROM {quote_identifier(schema)}.{quote_identifier(table)}").fetchall()[0]
    return bool(row[0])


def match_counts(conn, column: tuple[str, str, str], reference: tuple[str, str, str], digits: bool) -> tuple[int, int]:
    """How many distinct values of ``column`` are in ``reference``, and how many there are.

    Names are compared without case and extra spaces, and with ``digits`` only the digits count.
    """
    def keys(schema: str, table: str, name: str) -> str:
        text = f"CAST({quote_identifier(name)} AS VARCHAR)"
        key = (f"regexp_replace({text}, '[^0-9]', '', 'g')" if digits
               else f"lower(trim(regexp_replace({text}, '[\\s\u00a0]+', ' ', 'g')))")
        return f"SELECT DISTINCT {key} AS k FROM {quote_identifier(schema)}.{quote_identifier(table)} WHERE {key} <> ''"

    found, total = conn.execute(
        f"SELECT count(r.k), count(*) FROM ({keys(*column)}) c LEFT JOIN ({keys(*reference)}) r USING (k)"
    ).fetchall()[0]
    return int(found), int(total)


def distinct_count(conn, relation: str, columns: list[str], where: str = "true") -> int:
    """How many different rows ``columns``, as SQL over ``t``, have in ``relation``, which is quoted already."""
    return int(conn.execute(
        f"SELECT count(*) FROM (SELECT DISTINCT {', '.join(columns)} FROM {relation} AS t WHERE {where})").fetchall()[0][0])


def paired_counts(conn, a: str, b: str, on: str, conditions: list[str]) -> list[int]:
    """How many pairs of rows of ``a`` and ``b`` belong together, and for how many of them each condition holds."""
    counted = ["count(*)", *(f"count(*) FILTER ({c})" for c in conditions)]
    return [int(n) for n in conn.execute(f"SELECT {', '.join(counted)} FROM {a} AS a JOIN {b} AS b ON {on}").fetchall()[0]]


def values_found(conn, a: str, column: str, b: str, other: str) -> tuple[int, int]:
    """How many of the different values of ``column`` in ``a`` are in ``other`` in ``b``, and how many there are."""
    found, total = conn.execute(
        f"SELECT count(*) FILTER (v IN (SELECT {other} FROM {b} AS b)), count(*) "
        f"FROM (SELECT DISTINCT {column} AS v FROM {a} AS a)").fetchall()[0]
    return int(found), int(total)


def relation_kind(conn, schema: str, table: str) -> str | None:
    """``table``, ``view`` or None."""
    rows = conn.execute(
        "SELECT table_type FROM information_schema.tables WHERE lower(table_schema) = ? AND lower(table_name) = ?",
        [schema.lower(), table.lower()],
    ).fetchall()
    if not rows:
        return None
    return "view" if "VIEW" in str(rows[0][0]).upper() else "table"


def drop_relation(conn, schema: str, table: str) -> bool:
    """Drop one table or view the wizard created. Names are validated first."""
    from havn.engine.utils import validate_identifier

    validate_identifier(schema, "schema")
    validate_identifier(table, "table")
    kind = relation_kind(conn, schema, table)
    if kind is None:
        return False
    conn.execute(f"DROP {'VIEW' if kind == 'view' else 'TABLE'} IF EXISTS {quote_identifier(schema)}.{quote_identifier(table)}")
    return True


@contextmanager
def _attached(conn, path, mode: str = "READ_ONLY"):
    alias = f"_havn_file_{uuid.uuid4().hex[:8]}"
    conn.execute(f"ATTACH '{str(path).replace(chr(39), chr(39) * 2)}' AS {alias} ({mode})")
    try:
        yield alias
    finally:
        conn.execute(f"DETACH {alias}")


def copy_out(conn, path, names: list[str]) -> list[str]:
    """Copy the ``schema.table`` in ``names`` that are there into the database file ``path``, as tables.

    Returns the names that were copied. A view that can no longer be read is left out.
    """
    there = [n for n in names if table_exists(conn, *n.split(".", 1))]
    done = []
    with _attached(conn, path, "READ_WRITE") as alias:
        for name in there:
            schema, table = name.split(".", 1)
            conn.execute(f"CREATE SCHEMA IF NOT EXISTS {alias}.{quote_identifier(schema)}")
            try:
                conn.execute(f"CREATE OR REPLACE TABLE {alias}.{quote_identifier(schema)}.{quote_identifier(table)} AS SELECT * FROM {quote_identifier(schema)}.{quote_identifier(table)}")
            except duckdb.Error:
                if relation_kind(conn, schema, table) != "view":
                    raise
                continue
            done.append(name)
    return done


def copy_in(conn, path, names: list[str]) -> None:
    """Replace the ``schema.table`` in ``names`` with those of the database file ``path``: all of them or none."""
    if not names:
        return
    views = [n for n in names if relation_kind(conn, *n.split(".", 1)) == "view"]
    with _attached(conn, path) as alias:
        conn.execute("BEGIN")
        try:
            for name in names:
                schema, table = name.split(".", 1)
                conn.execute(f"CREATE SCHEMA IF NOT EXISTS {quote_identifier(schema)}")
                if name in views:
                    conn.execute(f"DROP VIEW {quote_identifier(schema)}.{quote_identifier(table)}")
                conn.execute(f"CREATE OR REPLACE TABLE {quote_identifier(schema)}.{quote_identifier(table)} AS SELECT * FROM {alias}.{quote_identifier(schema)}.{quote_identifier(table)}")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


def start_over(conn, model: str) -> None:
    """Drop what an incremental or snapshot model holds, so that its next build starts from nothing."""
    drop_relation(conn, *model.split(".", 1))
    conn.execute("DELETE FROM _havn.batch_state WHERE model_path = ?", [model.lower()])


@dataclass
class Reads:
    """What a statement reads, by DuckDB's own parser."""

    #: Every table named in a FROM, as often as it is named: ``schema.table``, or ``table`` when no schema is given.
    tables: Counter = field(default_factory=Counter)
    #: Names without a schema that no CTE in scope defines, so the catalog or a file would answer for them.
    unbound: set[str] = field(default_factory=set)
    functions: set[str] = field(default_factory=set)
    table_functions: set[str] = field(default_factory=set)
    subqueries: int = 0
    #: DESCRIBE, SHOW or SUMMARIZE inside the statement.
    shows: bool = False


def parser_reads(sql: str) -> Reads | None:
    """What ``sql`` reads, by DuckDB's own parser; None when it does not take ``sql`` for one SELECT.

    sqlglot can read a statement differently from the engine that runs it, so
    what it finds is compared with this. Nothing is run and no warehouse is opened.
    """
    import json

    from havn.engine.sql_safety import _parser_conn

    try:
        tree = json.loads(_parser_conn().execute("SELECT json_serialize_sql(?)", [sql]).fetchall()[0][0])
    except Exception:  # noqa: BLE001 - a serializer that gives up on the statement
        return None
    if tree.get("error") or len(tree.get("statements") or []) != 1:
        return None
    out = Reads()
    # Each node with the CTE names that are in scope where it stands.
    stack: list[tuple[Any, frozenset[str]]] = [(tree["statements"][0], frozenset())]
    while stack:
        node, scope = stack.pop()
        if isinstance(node, list):
            stack += [(n, scope) for n in node]
            continue
        if not isinstance(node, dict):
            continue
        kind = node.get("type")
        if kind == "BASE_TABLE":
            name = str(node.get("table_name") or "").lower()
            parts = [str(node.get(k) or "").lower() for k in ("catalog_name", "schema_name")]
            out.tables[".".join([*(p for p in parts if p), name])] += 1
            if not any(parts) and name not in scope:
                out.unbound.add(name)
        elif kind == "SHOW_REF":
            out.shows = True
        elif kind == "TABLE_FUNCTION":
            out.table_functions.add(str((node.get("function") or {}).get("function_name") or "").lower())
        elif kind == "RECURSIVE_CTE_NODE":
            scope = scope | {str(node.get("cte_name") or node.get("ctename") or "").lower()}
        if node.get("class") == "SUBQUERY":
            out.subqueries += 1
        elif node.get("class") == "FUNCTION":
            out.functions.add(str(node.get("function_name") or "").lower())
        for cte in (node.get("cte_map") or {}).get("map") or []:
            # A CTE sees the ones before it, and itself only when it is recursive.
            stack.append((cte.get("value"), scope))
            scope = scope | {str(cte.get("key") or "").lower()}
        stack += [(v, scope) for k, v in node.items() if k != "cte_map"]
    return out


def last_built(conn, model: str) -> Any:
    try:
        rows = conn.execute(
            "SELECT last_run_at FROM _havn.model_state WHERE model_path = ?", [model.lower()]
        ).fetchall()
    except duckdb.Error:
        return None
    return rows[0][0] if rows else None


def last_sync(conn, script: str) -> tuple[Any, Any, str | None]:
    """When the ingest script last loaded data, when it last ran, and how that run ended."""
    name = script.rsplit("/", 1)[-1]
    try:
        return conn.execute(
            "SELECT max(coalesce(finished_at, started_at)) FILTER (WHERE status = 'success'), "
            "max(coalesce(finished_at, started_at)), arg_max(status, started_at) FROM _havn.run_log WHERE target IN (?, ?)",
            [script, name]).fetchall()[0]
    except duckdb.Error:  # no run log yet
        return None, None, None


def waits(conn, project_dir, answer: dict) -> bool:
    """Whether data has been loaded for ``answer`` after its tables were last built, so its numbers are of the data before.

    A view reads what is there now, and is never behind.
    """
    from havn.engine.ingest_sources import project_sources

    models = [str(m).lower() for m in answer.get("models") or []]
    sources = {str(s).lower() for s in answer.get("sources") or []}
    if not models or not sources:
        return False
    try:
        [(built,)] = conn.execute("SELECT max(last_run_at) FROM _havn.model_state WHERE model_path IN (SELECT unnest(?)) AND materialized_as = 'table'",
                                  [models]).fetchall()
    except duckdb.Error:
        return False
    if built is None:
        return False
    loads = [last_sync(conn, str(entry.get("script") or ""))[0] for entry in project_sources(project_dir).values()
             if any(f"landing.{t}".lower() in sources for t in entry.get("tables") or [])]
    return any(at is not None and at > built for at in loads)


def last_error(conn, script: str) -> str:
    """What the script's last run failed with. Empty when it did not."""
    name = script.rsplit("/", 1)[-1]
    try:
        row = conn.execute("SELECT arg_max(coalesce(error, ''), started_at) FROM _havn.run_log WHERE target IN (?, ?)", [script, name]).fetchone()
    except duckdb.Error:  # no run log yet
        return ""
    return str(row[0] or "") if row else ""


# ---------------------------------------------------------------------------
# Metering
# ---------------------------------------------------------------------------


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return datetime(now.year, now.month, 1)


def month_tokens(conn) -> int:
    """Input plus output tokens of wizard calls this calendar month (UTC)."""
    from havn.engine.ai.gate import ensure_ai_tables
    from havn.engine.ai.metering import NOT_ASK_SQL

    ensure_ai_tables(conn)
    rows = conn.execute(
        "SELECT coalesce(sum(coalesce(input_tokens, 0) + coalesce(output_tokens, 0)), 0) "
        f"FROM _havn.ai_calls WHERE called_at >= ? AND {NOT_ASK_SQL}",
        [month_start()],
    ).fetchall()
    return int(rows[0][0])


def record_call(conn, row: dict) -> str:
    from havn.engine.ai.gate import ensure_ai_tables

    ensure_ai_tables(conn)
    call_id = row.get("id") or uuid.uuid4().hex
    conn.execute(
        "INSERT INTO _havn.ai_calls (id, called_at, username, session_id, purpose, provider, model, "
        "input_tokens, output_tokens, estimated, prompt_sha256, columns_sent, ok, error) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            call_id, datetime.now(timezone.utc).replace(tzinfo=None), row.get("username"),
            row.get("session_id"), row["purpose"], row["provider"], row["model"],
            row.get("input_tokens"), row.get("output_tokens"), bool(row.get("estimated")),
            row["prompt_sha256"], row.get("columns_sent"), bool(row["ok"]), row.get("error"),
        ],
    )
    return call_id


def month_questions(conn) -> int:
    """How many questions the wizard has had an answer planned for this calendar month (UTC)."""
    from havn.engine.ai.gate import ensure_ai_tables

    ensure_ai_tables(conn)
    return int(conn.execute(
        "SELECT count(DISTINCT session_id) FROM _havn.ai_calls WHERE called_at >= ? AND purpose IN ('route_question', 'build_plan')",
        [month_start()]).fetchone()[0])


def usage_sql(month: str | None = None, *, by_day: bool = False) -> str:
    """Token use for a ``YYYY-MM`` month or this one.

    Of the wizard, grouped by model. With ``by_day``, of the wizard and of
    Ask, grouped by day, model and which of the two it was.
    """
    from havn.engine.ai.metering import NOT_ASK_SQL, USED_BY_SQL

    if month:
        start = datetime.strptime(month, "%Y-%m")
    else:
        start = month_start()
    end = datetime(start.year + (start.month // 12), start.month % 12 + 1, 1)
    day = "CAST(called_at AS DATE) AS day, " if by_day else ""
    used_by = f", {USED_BY_SQL} AS used_by" if by_day else ""
    only = "" if by_day else f" AND {NOT_ASK_SQL}"
    group = "1, 2, used_by" if by_day else "1"
    return (
        f"SELECT {day}model, count(*) AS calls, coalesce(sum(input_tokens), 0) AS input_tokens, "
        "coalesce(sum(output_tokens), 0) AS output_tokens, bool_or(estimated) AS estimated" + used_by + " FROM _havn.ai_calls "
        f"WHERE called_at >= TIMESTAMP '{start:%Y-%m-%d}' AND called_at < TIMESTAMP '{end:%Y-%m-%d}'{only} "
        f"GROUP BY {group} ORDER BY {group}"
    )


def usage_by(conn, month: str | None = None, *, by_day: bool = False) -> list[dict]:
    """The rows of :func:`usage_sql` as dicts."""
    from havn.engine.ai.gate import ensure_ai_tables

    ensure_ai_tables(conn)
    return usage_rows(conn.execute(usage_sql(month, by_day=by_day)).fetchall(), by_day=by_day)


def usage_rows(rows: list, *, by_day: bool = False) -> list[dict]:
    out = []
    for r in rows:
        if by_day:
            out.append({"day": str(r[0]), "model": r[1], "calls": r[2], "input_tokens": int(r[3]),
                        "output_tokens": int(r[4]), "estimated": bool(r[5]), "used_by": r[6]})
        else:
            out.append({"model": r[0], "calls": r[1], "input_tokens": int(r[2]),
                        "output_tokens": int(r[3]), "estimated": bool(r[4])})
    return out


@contextmanager
def aside(table: str, columns: list[dict]):
    """An empty ``main.table`` with ``columns`` in a database of its own, in memory and gone after the block."""
    db = duckdb.connect(":memory:")
    try:
        made = ", ".join(f'{quote_identifier(c["name"])} {c["sql"]}' for c in columns)
        db.execute(f'CREATE TABLE main."{table}" ({made})')
        yield db
    finally:
        db.close()


# --- Which numbers of an answer each person has seen (moved.py) -------------


def seen_numbers(conn, username: str, slug: str) -> tuple | None:
    """``(numbers, seen_at, before, before_at, moved_at)`` as they were kept, or None."""
    rows = conn.execute(
        "SELECT numbers, seen_at, before, before_at, moved_at FROM _havn.numbers_seen WHERE username = ? AND slug = ?",
        [username, slug]).fetchall()
    return rows[0] if rows else None


def keep_seen_numbers(conn, username: str, slug: str, kept: tuple) -> None:
    changed = conn.execute(
        "UPDATE _havn.numbers_seen SET numbers = ?, seen_at = ?, before = ?, before_at = ?, moved_at = ? "
        "WHERE username = ? AND slug = ? RETURNING 1", [*kept, username, slug]).fetchall()
    if not changed:
        conn.execute("INSERT INTO _havn.numbers_seen (username, slug, numbers, seen_at, before, before_at, moved_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", [username, slug, *kept])


def forget_seen_numbers(conn, slugs: list[str], *, but_keep: bool = False) -> None:
    """Forget what everybody has seen of ``slugs``, or with ``but_keep`` of every answer that is not one of them."""
    which = "NOT list_contains(?, slug)" if but_keep else "list_contains(?, slug)"
    if conn.execute(f"SELECT 1 FROM _havn.numbers_seen WHERE {which} LIMIT 1", [slugs]).fetchall():
        conn.execute(f"DELETE FROM _havn.numbers_seen WHERE {which}", [slugs])

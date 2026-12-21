"""Catalog reads and metering for the wizard: names, types and counts only.

With ``reconcile.py`` and ``answers.py`` this is one of three modules of the
wizard package that run SQL (a test enforces it). Nothing here returns a
value from a table: only names, types, row counts and token totals, so
nothing here can carry customer data into a prompt by accident.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any

import duckdb

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _q(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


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


def row_count(conn, schema: str, table: str) -> int:
    if not (_IDENT_RE.match(schema) and _IDENT_RE.match(table)):
        raise ValueError(f"invalid table name {schema}.{table}")
    return int(conn.execute(f"SELECT count(*) FROM {_q(schema)}.{_q(table)}").fetchall()[0][0])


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
    conn.execute(f"DROP {'VIEW' if kind == 'view' else 'TABLE'} IF EXISTS {_q(schema)}.{_q(table)}")
    return True


def parser_reads(sql: str) -> tuple[set[str], int]:
    """The tables ``sql`` reads and how many subqueries it has, by DuckDB's own parser.

    sqlglot can read a statement differently from the engine that runs it, so
    what it finds is compared with this. Nothing is run and no warehouse is opened.
    """
    import json

    from havn.engine.sql_safety import _parser_conn

    tree = json.loads(_parser_conn().execute("SELECT json_serialize_sql(?)", [sql]).fetchall()[0][0])
    tables: set[str] = set()
    subqueries = 0
    stack = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack += node
        elif isinstance(node, dict):
            if node.get("type") == "BASE_TABLE" or "BASE_TABLE" in str(node.get("class") or ""):
                name = str(node.get("table_name") or "").lower()
                schema = str(node.get("schema_name") or "").lower()
                tables.add(f"{schema}.{name}" if schema else name)
            if node.get("class") == "SUBQUERY":
                subqueries += 1
            stack += node.values()
    return tables, subqueries


def last_built(conn, model: str) -> Any:
    try:
        rows = conn.execute(
            "SELECT last_run_at FROM _havn.model_state WHERE model_path = ?", [model.lower()]
        ).fetchall()
    except duckdb.Error:
        return None
    return rows[0][0] if rows else None


# ---------------------------------------------------------------------------
# Metering
# ---------------------------------------------------------------------------


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return datetime(now.year, now.month, 1)


def month_tokens(conn) -> int:
    """Input plus output tokens of wizard calls this calendar month (UTC)."""
    from havn.engine.ai.gate import ensure_ai_tables

    ensure_ai_tables(conn)
    rows = conn.execute(
        "SELECT coalesce(sum(coalesce(input_tokens, 0) + coalesce(output_tokens, 0)), 0) "
        "FROM _havn.ai_calls WHERE called_at >= ?",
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


def usage_sql(month: str | None = None, *, by_day: bool = False) -> str:
    """Token use grouped by model (and day), for a ``YYYY-MM`` month or this one."""
    if month:
        start = datetime.strptime(month, "%Y-%m")
    else:
        start = month_start()
    end = datetime(start.year + (start.month // 12), start.month % 12 + 1, 1)
    day = "CAST(called_at AS DATE) AS day, " if by_day else ""
    group = "1, 2" if by_day else "1"
    return (
        f"SELECT {day}model, count(*) AS calls, coalesce(sum(input_tokens), 0) AS input_tokens, "
        "coalesce(sum(output_tokens), 0) AS output_tokens, bool_or(estimated) AS estimated FROM _havn.ai_calls "
        f"WHERE called_at >= TIMESTAMP '{start:%Y-%m-%d}' AND called_at < TIMESTAMP '{end:%Y-%m-%d}' "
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
                        "output_tokens": int(r[4]), "estimated": bool(r[5])})
        else:
            out.append({"model": r[0], "calls": r[1], "input_tokens": int(r[2]),
                        "output_tokens": int(r[3]), "estimated": bool(r[4])})
    return out

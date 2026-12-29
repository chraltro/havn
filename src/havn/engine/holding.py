"""New columns with pay, health or birth numbers are held back until somebody decides who may read them.

A load can bring a column nobody has thought about: a file with salaries, or a new column in an old source. Before
anybody but an administrator can read such a column it is masked, with the same mask that the simple view makes, and
the load says so. An administrator who takes the mask away on the Masking page has decided: it is not put back.

Only columns that were not there before the load are looked at. What people read yesterday they read today.
"""

from __future__ import annotations

import logging
from typing import Any

import duckdb

logger = logging.getLogger("havn.holding")

#: What the detectors must find. A name or an e-mail address is private too, and is what most lists are for.
HELD = frozenset({"name_pay", "name_health", "value_health", "value_national_id"})
_WORDS = {
    "name_pay": "looks like somebody's pay",
    "name_health": "looks like absence or health",
    "value_health": "looks like absence or health",
    "value_national_id": "looks like national identity or bank account numbers",
}


def _columns(conn: Any) -> set[tuple[str, str, str]]:
    return {(str(s), str(t), str(c)) for s, t, c in conn.execute(
        "SELECT table_schema, table_name, column_name FROM information_schema.columns WHERE table_catalog = current_database() "
        "AND table_schema NOT IN ('_havn', 'information_schema', 'pg_catalog')").fetchall()}


def _has_accounts(conn: Any) -> bool:
    """Without accounts everybody is the administrator, and there is nobody to hold anything back from."""
    try:
        return conn.execute("SELECT count(*) FROM _havn.users").fetchall()[0][0] > 0
    except duckdb.Error:
        return False


def columns_before(conn: Any) -> set[tuple[str, str, str]] | None:
    """What :func:`hold_new` compares with, taken before a load. None when there is nobody to hold anything back from."""
    try:
        return _columns(conn) if _has_accounts(conn) else None
    except duckdb.Error:
        logger.debug("The columns before a load could not be listed", exc_info=True)
        return None


def hold_new(conn: Any, before: set[tuple[str, str, str]] | None) -> list[dict]:
    """Mask the private ones among the columns that came since ``before``.

    Gives ``{"schema", "table", "column", "why", "policy", "open"}`` for each column held. ``open`` names the new columns
    beside it that were looked at and that everybody can read.
    """
    if before is None:
        return []
    try:
        return _hold(conn, _columns(conn) - before)
    except Exception:  # noqa: BLE001 - the rows are in place, and stay there
        logger.warning("New columns could not be checked for private values", exc_info=True)
        return []


def _hold(conn: Any, new: set[tuple[str, str, str]]) -> list[dict]:
    from havn.engine.ai.gate import detect_columns, ensure_ai_tables, set_visibility
    from havn.engine.masking import load_policies

    if not new:
        return []
    ensure_ai_tables(conn)

    tables: dict[tuple[str, str], set[str]] = {}
    for schema, table, column in new:
        tables.setdefault((schema, table), set()).add(column)
    held = []
    for (schema, table), columns in sorted(tables.items()):
        decided = {str(c) for c, in conn.execute(
            "SELECT column_name FROM _havn.ai_column_visibility WHERE schema_name = ? AND table_name = ?",
            [schema.lower(), table.lower()]).fetchall()}
        looked_at = detect_columns(conn, schema, table)
        found = {c["column"]: c["reason"] for c in looked_at
                 if c["column"] in columns and c["reason"] in HELD and c["column"].lower() not in decided}
        if not found:
            continue
        set_visibility(conn, schema, table, {c: False for c in found}, "havn", reasons=found, people=())
        ids = {p["column_name"].lower(): p["id"] for p in load_policies(conn)
               if (p["schema_name"].lower(), p["table_name"].lower()) == (schema.lower(), table.lower())}
        left = [c["column"] for c in looked_at if c["column"] in columns and c["column"] not in found]
        held += [{"schema": schema, "table": table, "column": c, "why": _WORDS[why], "policy": ids.get(c.lower()), "open": left}
                 for c, why in found.items()]
    return held


def told(held: list[dict]) -> str:
    """What was held back and what was not, for the log of a load."""
    lines = [f"Held back: {h['schema']}.{h['table']}.{h['column']} {h['why']}. Only administrators read it until "
             "somebody takes the mask away." for h in held]
    beside = {f"{h['schema']}.{h['table']}": h["open"] for h in held if h["open"]}
    return "\n".join(lines + [f"Not held back in {table}: {', '.join(columns)}" for table, columns in beside.items()])

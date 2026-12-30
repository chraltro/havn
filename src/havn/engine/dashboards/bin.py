"""Deleted dashboards, kept for a while so that somebody who deleted the wrong one gets it back.

A dashboard lies here whole, as JSON, with the ids it and its widgets had. Its
links and its reports were switched off when it was deleted, and stay so.
"""

from __future__ import annotations

import json

import duckdb

from havn.engine.dashboards import store

KEEP_DAYS = 30


def put(conn: duckdb.DuckDBPyConnection, d: dict, user: str, answers: dict[str, str] | None = None) -> None:
    """Keep ``d``, from ``load_dashboard``, which is about to be deleted, with the files of the ``answers`` that go too."""
    empty(conn)
    conn.execute("DELETE FROM _havn.dashboard_bin WHERE id = ?", [d["id"]])
    conn.execute("INSERT INTO _havn.dashboard_bin (id, name, content, deleted_by) VALUES (?, ?, ?, ?)",
                 [d["id"], d["name"], json.dumps({**d, "answers": answers or {}}, default=str), user])


def empty(conn: duckdb.DuckDBPyConnection) -> None:
    """Take out what has lain here longer than :data:`KEEP_DAYS`."""
    conn.execute(f"DELETE FROM _havn.dashboard_bin WHERE deleted_at < current_timestamp::TIMESTAMP - INTERVAL {KEEP_DAYS} DAY")
    conn.execute("DELETE FROM _havn.dashboard_steps WHERE dashboard_id NOT IN (SELECT id FROM _havn.dashboards) "
                 "AND dashboard_id NOT IN (SELECT id FROM _havn.dashboard_bin)")


def content(conn: duckdb.DuckDBPyConnection) -> list[dict]:
    """``{"id", "name", "deleted_by", "deleted_at", "dashboard"}`` for each, the last one deleted first."""
    rows = conn.execute(
        "SELECT id, name, deleted_by, deleted_at, content FROM _havn.dashboard_bin "
        f"WHERE deleted_at >= current_timestamp::TIMESTAMP - INTERVAL {KEEP_DAYS} DAY ORDER BY deleted_at DESC").fetchall()
    return [{"id": r[0], "name": r[1], "deleted_by": r[2], "deleted_at": r[3], "dashboard": json.loads(r[4])} for r in rows]


def take_out(conn: duckdb.DuckDBPyConnection, dashboard_id: str, user: str) -> dict[str, str]:
    """Put a deleted dashboard back as it was, under a free name; returns the files of the answers that went with it. KeyError when it is not here."""
    found = next((x for x in content(conn) if x["id"] == dashboard_id), None)
    if found is None:
        raise KeyError(dashboard_id)
    d = found["dashboard"]

    def write() -> None:
        settings = {**d["settings"], **store.NOT_ON_FRONT}
        store.create(conn, store.free_title(conn, d["name"]), user=d.get("created_by") or user, description=d["description"],
                     layout=d["layout"], filters=d["filters"], settings=settings, widgets=d["widgets"], as_id=dashboard_id)
        conn.execute("DELETE FROM _havn.dashboard_bin WHERE id = ?", [dashboard_id])

    store.all_or_nothing(conn, write)
    return d.get("answers") or {}

"""Metrics and observability endpoints: system health, model stats, and pipeline overview."""

from __future__ import annotations

import logging
import os
import time

import duckdb
from fastapi import APIRouter, Request

from havn.clock import stamp
from havn.engine.health import inspect_workspace, last_failure, summary
from havn.engine.people import has_permission
from havn.engine.transform.presence import tables_in
from havn.server.deps import (
    DbConnReadOnly,
    DbConnReadOnlyOptional,
    counts_withheld_from,
    ensure_meta_table,
    get_config,
    get_db_path,
    get_project_dir,
    require_permission,
)

logger = logging.getLogger("havn.server")
router = APIRouter()

_SERVER_START_TIME = time.time()


# --- Health ---


_SERVER_BOOT = time.time()


# Anyone may ask, so the part that reads files and history is kept this long.
_WORKSPACE_STATE_TTL = 5.0
_workspace_state: dict = {"at": 0.0, "key": None, "summary": None}


def _health_summary(conn) -> dict:
    project_dir, db_path = get_project_dir(), get_db_path()
    key = (str(project_dir), str(db_path), conn is not None)
    now = time.monotonic()
    if _workspace_state["key"] == key and now - _workspace_state["at"] < _WORKSPACE_STATE_TTL:
        return _workspace_state["summary"]
    got = summary(inspect_workspace(conn, project_dir, get_config(), db_path))
    _workspace_state.update(at=now, key=key, summary=got)
    return got


@router.get("/api/health")
def health_check(conn: DbConnReadOnlyOptional) -> dict:
    """Whether the server answers (``status``), and what a monitor should watch.

    ``status`` is ``ok`` whenever the server answers at all. ``healthy`` is
    false when the database cannot be read, a scheduled run failed or was
    missed, nothing runs the schedules, or the disk is nearly full. Counts and
    booleans only: this endpoint needs no login. See ``/api/health/details``.
    """
    db_ok = False
    if conn is not None:
        try:
            conn.execute("SELECT 1").fetchone()
            db_ok = True
        except duckdb.Error:
            pass
    out = {"status": "ok", "database": db_ok, "boot": _SERVER_BOOT}
    try:
        out.update(_health_summary(conn if db_ok else None))
    except Exception as e:
        logger.warning("Health check: %s", e)
        out["healthy"] = False
    return out


@router.get("/api/health/details")
def health_details(request: Request, conn: DbConnReadOnlyOptional) -> dict:
    """Every scheduled job, stream and report with its last success and failure, and free disk space.

    Reports are listed for those who may see them (write permission).
    """
    user = require_permission(request, "read")

    state = inspect_workspace(conn, get_project_dir(), get_config(), get_db_path())
    if state["schedules"] is not None and not has_permission(user["role"], "write"):
        state["schedules"] = [s for s in state["schedules"] if s["kind"] != "report"]
        state["last_failure"] = last_failure(state["schedules"])
    return state


# --- Aggregate metrics ---


@router.get("/api/metrics")
def get_metrics(request: Request, conn: DbConnReadOnly) -> dict:
    """Return aggregate metrics for the platform."""
    user = require_permission(request, "read")
    ensure_meta_table(conn)

    # --- Model counts by status from last run ---
    total_models = 0
    status_counts: dict[str, int] = {"built": 0, "skipped": 0, "error": 0}
    try:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt "
            "FROM _havn.run_log "
            "WHERE run_type = 'transform' "
            "AND started_at = ("
            "  SELECT MAX(started_at) FROM _havn.run_log WHERE run_type = 'transform'"
            ") "
            "GROUP BY status"
        ).fetchall()
        for r in rows:
            status_counts[r[0]] = r[1]
            total_models += r[1]
    except duckdb.Error:
        pass

    # --- Average build time from model_state ---
    avg_build_time_ms: float | None = None
    try:
        row = conn.execute(
            "SELECT AVG(run_duration_ms) FROM _havn.model_state "
            "WHERE run_duration_ms > 0"
        ).fetchone()
        if row and row[0] is not None:
            avg_build_time_ms = round(float(row[0]), 2)
    except duckdb.Error:
        logger.debug("The average build time could not be read", exc_info=True)

    # --- Total rows across all tables ---
    total_rows = 0
    there: set[str] = set()
    there: set[str] = set()
    try:
        there = tables_in(conn)
        withheld = counts_withheld_from(user, conn)
        total_rows = sum(
            int(count) for model, count in conn.execute(
                "SELECT model_path, row_count FROM _havn.model_state WHERE row_count IS NOT NULL"
            ).fetchall() if not withheld(model) and model.lower() in there
        )
    except duckdb.Error:
        logger.debug("The number of rows could not be read", exc_info=True)

    # --- Database file size ---
    db_size_bytes: int | None = None
    try:
        db_path = get_db_path()
        if db_path.exists():
            db_size_bytes = os.path.getsize(db_path)
    except OSError:
        pass

    # --- Uptime ---
    uptime_seconds = round(time.time() - _SERVER_START_TIME, 2)

    # --- Last pipeline run ---
    last_run: dict | None = None
    try:
        row = conn.execute(
            "SELECT run_type, target, status, started_at, finished_at, duration_ms, error "
            "FROM _havn.run_log ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        if row:
            last_run = {
                "run_type": row[0],
                "target": row[1],
                "status": row[2],
                "started_at": stamp(row[3]),
                "finished_at": stamp(row[4]),
                "duration_ms": row[5],
                "error": row[6],
            }
    except duckdb.Error:
        logger.debug("The last run could not be read", exc_info=True)

    # --- Top 10 slowest models ---
    slowest_models: list[dict] = []
    try:
        rows = conn.execute(
            "SELECT model_path, run_duration_ms, last_run_at "
            "FROM _havn.model_state "
            "WHERE run_duration_ms > 0 "
            "ORDER BY run_duration_ms DESC"
        ).fetchall()
        slowest_models = [
            {
                "model": r[0],
                "run_duration_ms": r[1],
                "last_run_at": stamp(r[2]),
            }
            for r in rows if r[0].lower() in there
        ][:10]
    except duckdb.Error:
        logger.debug("The slowest models could not be read", exc_info=True)

    return {
        "total_models": total_models,
        "status_counts": status_counts,
        "avg_build_time_ms": avg_build_time_ms,
        "total_rows": total_rows,
        "db_size_bytes": db_size_bytes,
        "uptime_seconds": uptime_seconds,
        "last_run": last_run,
        "slowest_models": slowest_models,
    }


# --- Per-model stats ---


@router.get("/api/metrics/models")
def get_model_metrics(request: Request, conn: DbConnReadOnly) -> list[dict]:
    """Return per-model stats from _havn.model_state."""
    user = require_permission(request, "read")
    ensure_meta_table(conn)

    rows = conn.execute(
        "SELECT model_path, materialized_as, last_run_at, run_duration_ms, "
        "row_count, content_hash "
        "FROM _havn.model_state ORDER BY model_path"
    ).fetchall()
    withheld = counts_withheld_from(user, conn)

    there = tables_in(conn)
    rows = [r for r in rows if r[0].lower() in there or r[1] == "ephemeral"]

    return [
        {
            "name": r[0],
            "materialized": r[1],
            "last_run_at": stamp(r[2]),
            "run_duration_ms": r[3],
            "row_count": None if withheld(r[0]) else r[4],
            "content_hash": r[5],
        }
        for r in rows
    ]

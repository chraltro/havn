"""Backup and restore API endpoints."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import duckdb
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from havn.clock import stamp
from havn.engine.backup import BackupError, cleanup_backups, list_backups, verify_backup
from havn.engine.database import log_run
from havn.engine.put_back import put_back
from havn.engine.run_gate import GateBusy, gate_for
from havn.engine.run_origin import started
from havn.server import backups
from havn.server.deps import (
    WarehouseBusy,
    cursor_for,
    get_backend,
    get_config,
    get_db_path,
    get_project_dir,
    get_read_pool,
    get_shared_conn,
    log_audit_shared,
    require_permission,
    warehouse_closed,
)

logger = logging.getLogger("havn.server")

router = APIRouter()

#: What the run, the alert and the line in the log are called.
RESTORE = "restore"


def _validate_backup_path(path_str: str, project_dir: Path) -> Path:
    """Validate that a backup path resolves within the project directory."""
    if not path_str.strip():
        raise HTTPException(400, "Which backup? The path is empty.")
    resolved = Path(path_str).resolve()
    project_resolved = project_dir.resolve()
    if not resolved.is_relative_to(project_resolved):
        raise HTTPException(403, "Backup path must be within the project directory")
    if resolved.is_dir():
        raise HTTPException(400, f"{path_str} is a folder, not a backup file")
    return resolved


class BackupRequest(BaseModel):
    note: str = ""
    verify: bool = True
    # The warehouse file the caller means. The CLI sends it, so a server that
    # is on another environment or branch refuses instead of backing up a
    # different warehouse than the one asked for.
    db_path: str | None = None


def _public_entry(entry: dict) -> dict:
    """A manifest entry without its per-table row counts.

    Those cover every table, also ones the caller has no access to.
    """
    out = {k: v for k, v in entry.items() if k != "row_counts"}
    counts = entry.get("row_counts")
    out["tables_counted"] = len(counts) if counts is not None else None
    return out


class RestoreRequest(BaseModel):
    backup_path: str
    verify: bool = True


@router.post("/api/backup")
def create_backup_endpoint(request: Request, req: BackupRequest) -> dict:
    """Create a verified backup of the warehouse database.

    Runs on a cursor of the server's own connection, so it includes
    everything committed up to the moment it is taken.
    """
    require_permission(request, "write")

    if not backups.supported():
        raise HTTPException(400, "Backups are only supported on the 'duckdb' backend")
    db_path = get_db_path()
    if req.db_path is not None and Path(req.db_path).resolve() != db_path.resolve():
        raise HTTPException(
            409, f"The running server has another warehouse open: {db_path}",
        )
    if not db_path.exists():
        raise HTTPException(400, f"Database not found: {db_path}")

    try:
        return _public_entry(backups.take(note=req.note, verify=req.verify))
    except BackupError as e:
        raise HTTPException(400, str(e))


@router.get("/api/backups")
def list_backups_endpoint(request: Request) -> list[dict]:
    """List all tracked backups."""
    require_permission(request, "read")

    project_dir = get_project_dir()
    return [_public_entry(e) for e in list_backups(project_dir)]


@router.post("/api/backup/verify")
def verify_backup_endpoint(request: Request, path: str) -> dict:
    """Verify a backup file's integrity."""
    require_permission(request, "read")

    project_dir = get_project_dir()
    safe_path = _validate_backup_path(path, project_dir)
    try:
        return verify_backup(safe_path, project_dir=project_dir)
    except BackupError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/api/backup/restore")
def restore_backup_endpoint(request: Request, req: RestoreRequest) -> dict:
    """Go back to a backup while the server runs. Administrators.

    The tables become what they were. Who may sign in, the masks and what
    people made since stay as they are (:mod:`havn.engine.put_back`). The
    warehouse as it is now is backed up first and named in ``kept``. Refused
    while something runs. Everybody is told: on every page, in the list of
    runs, in the audit log and on the project's alert channels.
    """
    user = require_permission(request, "manage_users")
    if user.get("agent"):
        raise HTTPException(403, "An administrator does this")

    if not backups.supported():
        raise HTTPException(400, "Backups are only supported on the 'duckdb' backend")
    project_dir, db_path = get_project_dir(), get_db_path()
    safe_path = _validate_backup_path(req.backup_path, project_dir)
    if safe_path == db_path.resolve():
        raise HTTPException(400, "That is the warehouse itself, not a backup of it")
    if not safe_path.exists():
        raise HTTPException(404, f"There is no backup at {req.backup_path}")
    problem = backups.room_problem(project_dir, db_path) if db_path.exists() else None
    if problem:
        raise HTTPException(400, f"{problem} The warehouse as it is now is kept first.")
    ticket = gate_for(project_dir).try_exclusive("going back to a backup")
    if isinstance(ticket, GateBusy):
        raise HTTPException(409, f"Wait until it is finished: {', '.join(ticket.labels) or 'a run'}")
    try:
        began = time.perf_counter()
        with warehouse_closed(ticket):
            done = put_back(project_dir, db_path, safe_path, note=f"before going back to {_when(safe_path) or safe_path.name}")
    except WarehouseBusy as e:
        raise HTTPException(409, f"Wait until it is finished: {e}") from e
    except BackupError as e:
        raise HTTPException(400, str(e)) from e
    finally:
        ticket.release()
    took = int((time.perf_counter() - began) * 1000)
    told = _tell(user["username"], safe_path, took, request.client.host if request.client else None)
    logger.info("%s went back to the backup %s", user["username"], safe_path.name)
    return {**done, "kept": _public_entry(done["kept"]) if done["kept"] else None, **told}


def _tell(username: str, backup: Path, took: int, ip: str | None) -> dict:
    """Say everywhere that the tables went back in time."""
    from havn.engine.alerts import Alert, delivery, send_alert

    taken = _when(backup)
    log_audit_shared(user=username, action="backup_restore", resource=backup.name,
                     detail=f"taken {taken}" if taken else None, ip_address=ip)
    message = f"{username} went back to the backup {backup.name}" + (f", taken {taken}" if taken else "") + ". Every table is as it was then."
    cur = cursor_for(get_shared_conn())
    try:
        with started(by=username, name="Back to a backup"):
            log_run(cur, RESTORE, backup.name, "success", took, None, None, message)
        sent = send_alert(Alert(RESTORE, backup.name, message), delivery(get_config().alerts), cur)
    finally:
        cur.close()
    return {"taken": taken, "alerted": [r["channel"] for r in sent if r["status"] == "sent"]}


def _when(backup: Path) -> str | None:
    """When it was taken, as people write it."""
    return (_taken(backup) or "").replace("T", " ")[:16] or None


def _taken(backup: Path) -> str | None:
    return next((e["timestamp"] for e in list_backups(get_project_dir()) if Path(e["path"]).name == backup.name), None)


@router.get("/api/backup/restored")
def last_restore(request: Request) -> dict:
    """The last time somebody went back to a backup, within three days: ``{at, by, backup, taken}``, or all None."""
    user = require_permission(request, "read")
    return went_back(agent=bool(user.get("agent"))) or {"at": None, "by": None, "backup": None, "taken": None}


def went_back(*, agent: bool = False) -> dict | None:
    if not get_backend().exists():
        return None
    with get_read_pool().connection() as cur:
        try:
            row = cur.execute(
                "SELECT l.started_at, r.started_by, l.target FROM _havn.run_log l LEFT JOIN _havn.runs r ON r.id = l.pipeline_run_id "
                "WHERE l.run_type = ? AND l.started_at > now() - INTERVAL 3 DAY ORDER BY l.started_at DESC LIMIT 1", [RESTORE],
            ).fetchone()
        except duckdb.Error:
            return None
    if row is None:
        return None
    taken = _taken(Path(row[2]))
    return {"at": stamp(row[0]), "by": None if agent else row[1], "backup": row[2], "taken": stamp(taken) if taken else None}


@router.post("/api/backup/cleanup")
def cleanup_backups_endpoint(request: Request, keep: int = 10) -> dict:
    """Remove old backups, keeping the N most recent."""
    require_permission(request, "write")
    if keep < 1:
        raise HTTPException(400, "keep must be at least 1")

    project_dir = get_project_dir()
    removed = cleanup_backups(project_dir, keep=keep)
    return {"removed": len(removed), "entries": [_public_entry(e) for e in removed]}

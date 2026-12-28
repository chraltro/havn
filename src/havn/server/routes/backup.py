"""Backup and restore API endpoints."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from havn.server.deps import _get_db_path, _get_project_dir, _require_permission

logger = logging.getLogger("havn.server")

router = APIRouter()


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
    _require_permission(request, "write")

    from havn.engine.backup import BackupError, create_backup
    from havn.server.deps import _get_config, _get_write_queue, background_write_cursor

    if _get_config().database.backend != "duckdb":
        raise HTTPException(400, "Backups are only supported on the 'duckdb' backend")
    project_dir = _get_project_dir()
    db_path = _get_db_path()
    if req.db_path is not None and Path(req.db_path).resolve() != db_path.resolve():
        raise HTTPException(
            409, f"The running server has another warehouse open: {db_path}",
        )
    if not db_path.exists():
        raise HTTPException(400, f"Database not found: {db_path}")

    _get_write_queue()
    try:
        # Holding this keeps the periodic FORCE CHECKPOINT out. It would wait
        # for the backup's transaction, and block every other write meanwhile.
        with background_write_cursor() as cur:
            if cur is None:
                raise HTTPException(503, "The warehouse connection was just closed. Try again.")
            entry = create_backup(
                project_dir, db_path,
                verify=req.verify,
                note=req.note,
                conn=cur,
            )
        return _public_entry(entry)
    except BackupError as e:
        raise HTTPException(400, str(e))


@router.get("/api/backups")
def list_backups_endpoint(request: Request) -> list[dict]:
    """List all tracked backups."""
    _require_permission(request, "read")

    from havn.engine.backup import list_backups

    project_dir = _get_project_dir()
    return [_public_entry(e) for e in list_backups(project_dir)]


@router.post("/api/backup/verify")
def verify_backup_endpoint(request: Request, path: str) -> dict:
    """Verify a backup file's integrity."""
    _require_permission(request, "read")

    from havn.engine.backup import BackupError, verify_backup

    project_dir = _get_project_dir()
    safe_path = _validate_backup_path(path, project_dir)
    try:
        return verify_backup(safe_path, project_dir=project_dir)
    except BackupError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/api/backup/restore")
def restore_backup_endpoint(request: Request, req: RestoreRequest) -> dict:
    """Restore the warehouse from a backup."""
    _require_permission(request, "write")

    from havn.engine.backup import BackupError, restore_backup
    from havn.server.deps import reset_shared_conn

    project_dir = _get_project_dir()
    db_path = _get_db_path()
    safe_path = _validate_backup_path(req.backup_path, project_dir)

    # Reset connections before restore
    reset_shared_conn()

    try:
        result = restore_backup(
            project_dir, db_path, safe_path,
            verify=req.verify,
        )
        return result
    except BackupError as e:
        raise HTTPException(400, str(e))


@router.post("/api/backup/cleanup")
def cleanup_backups_endpoint(request: Request, keep: int = 10) -> dict:
    """Remove old backups, keeping the N most recent."""
    _require_permission(request, "write")
    if keep < 1:
        raise HTTPException(400, "keep must be at least 1")

    from havn.engine.backup import cleanup_backups

    project_dir = _get_project_dir()
    removed = cleanup_backups(project_dir, keep=keep)
    return {"removed": len(removed), "entries": [_public_entry(e) for e in removed]}

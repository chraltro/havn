"""Backing up the warehouse a server has open."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from havn import parts
from havn.engine.backup import BACKUPS_DIR, BackupError, create_backup

#: Left free on the disk after a backup, at least.
SPARE_BYTES = 500 * 1024 * 1024


def take(*, note: str = "", verify: bool = True, nightly: bool = False) -> dict[str, Any]:
    """Back up the server's warehouse on a cursor of its own connection.

    Raises :class:`BackupError` when it cannot be done.
    """
    from havn.server.deps import background_write_cursor, get_db_path, get_project_dir, get_write_queue

    project_dir, db_path = get_project_dir(), get_db_path()
    if not db_path.exists():
        raise BackupError(f"Database not found: {db_path}")
    get_write_queue()
    # Holding this keeps the periodic checkpoint out: a checkpoint in the
    # middle of the copy would move data the copy has yet to read.
    with background_write_cursor() as cur:
        if cur is None:
            raise BackupError("The warehouse connection was just closed. Try again.")
        return create_backup(project_dir, db_path, verify=verify, note=note, conn=cur, nightly=nightly)


def supported() -> bool:
    """Whether the warehouse is one file that can be copied."""
    from havn.server.deps import get_config

    return get_config().database.backend == "duckdb"


def room_problem(project_dir: Path, db_path: Path) -> str | None:
    """Why the disk cannot hold one more backup, or None."""
    folder = project_dir / BACKUPS_DIR
    size = db_path.stat().st_size
    free = shutil.disk_usage(folder if folder.is_dir() else project_dir).free
    # As much again stays free, so that a backup never stops a build.
    needed = size + max(size, SPARE_BYTES)
    if free >= needed:
        return None
    return f"There is too little room for a backup: {_size(free)} free on the disk, and it needs {_size(needed)}."


def _size(n: float) -> str:
    return f"{n / 1024**3:.1f} GB" if n >= 1024**3 else f"{n / 1024**2:.0f} MB"


def nightly() -> dict[str, Any] | None:
    """How the backup every night stands. None when nothing takes one."""
    status = parts.the("nightly_backup")
    return status() if status else None

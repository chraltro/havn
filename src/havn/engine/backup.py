"""Verified backup and restore for the warehouse database.

Creates file-level backups with integrity verification, SHA-256
checksums, and a metadata registry for tracking backup history.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

from havn.engine.database import connect
from havn.engine.utils import quote_identifier

logger = logging.getLogger("havn.engine.backup")

BACKUPS_DIR = "_backups"
BACKUP_MANIFEST = "_backups/manifest.json"
#: Held while the manifest is read and written back: a nightly backup and one asked for can end together.
_manifest_lock = threading.RLock()


# ---------------------------------------------------------------------------
# Manifest (lightweight JSON registry, no DB dependency)
# ---------------------------------------------------------------------------


def _load_manifest(project_dir: Path) -> list[dict]:
    manifest_path = project_dir / BACKUP_MANIFEST
    if manifest_path.exists():
        try:
            return json.loads(manifest_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
    return []


def _save_manifest(project_dir: Path, entries: list[dict]) -> None:
    manifest_path = project_dir / BACKUP_MANIFEST
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(entries, indent=2, default=str),
        encoding="utf-8",
    )


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# (resolved path, size, mtime_ns) -> sha256. list_backups re-checks every
# file on each call (the dashboard calls it per page load); an unchanged file
# is not re-hashed.
_SHA_CACHE: dict[tuple[str, int, int], str] = {}


def _cached_sha256(path: Path) -> str:
    st = path.stat()
    key = (str(path.resolve()), st.st_size, st.st_mtime_ns)
    sha = _SHA_CACHE.get(key)
    if sha is None:
        sha = _compute_sha256(path)
        _SHA_CACHE[key] = sha
    return sha


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def _manifest_entry_for(backup_path: Path, project_dir: Path | None = None) -> dict | None:
    """The manifest entry recorded for ``backup_path``, if any.

    Looks in ``project_dir``'s manifest, then in a manifest beside the backup
    (the default ``_backups/`` layout keeps ``manifest.json`` there).
    """
    sources: list[tuple[Path, list[dict]]] = []
    if project_dir is not None:
        sources.append((project_dir, _load_manifest(project_dir)))
    beside = backup_path.parent / Path(BACKUP_MANIFEST).name
    if beside.exists():
        try:
            sources.append((backup_path.parent.parent, json.loads(beside.read_text(encoding="utf-8"))))
        except (json.JSONDecodeError, OSError):
            pass
    for base, entries in sources:
        for entry in reversed(entries):
            recorded = Path(entry.get("path", ""))
            if not recorded.is_absolute():
                recorded = base / recorded
            if _same_file(recorded, backup_path):
                return entry
    return None


_LOCKED_HINT = (
    "the warehouse file is in use by another process "
    "(is `havn serve` or another havn command running?). Stop it and retry."
)


# ---------------------------------------------------------------------------
# Core operations
# ---------------------------------------------------------------------------


class BackupError(Exception):
    """Raised when a backup or restore operation fails."""
    pass


class WarehouseLockedError(BackupError):
    """Another process has the warehouse open, so this one cannot back it up."""
    pass


# How long a backup waits for running write transactions to finish, so that
# it can checkpoint, before it gives up.
_CHECKPOINT_WAIT_S = 60.0
_CHECKPOINT_POLL_S = 0.1
# How often a copy is retried when the file changed underneath it.
_COPY_ATTEMPTS = 5

# Runs in a child process. On POSIX, closing any descriptor of a file drops
# every fcntl lock the process holds on it, so copying the warehouse from the
# process that has it open would release DuckDB's own lock and let a second
# process open the file for writing.
#
# The first 12 KiB are DuckDB's file header and its two database headers; each
# checkpoint writes a new database header, so an unchanged prefix means no
# checkpoint completed while the copy was running.
_COPY_SCRIPT = """
import os, shutil, sys
src, dst = sys.argv[1], sys.argv[2]
def head(path):
    with open(path, "rb") as f:
        return f.read(12288)
try:
    before = head(src)
    shutil.copyfile(src, dst)
    with open(dst, "rb+") as f:
        os.fsync(f.fileno())
    same = before == head(src) == head(dst)
except PermissionError as e:
    print(e, file=sys.stderr)
    sys.exit(3)
except OSError as e:
    print(e, file=sys.stderr)
    sys.exit(4)
sys.exit(0 if same else 5)
"""


def _is_lock_error(e: Exception) -> bool:
    text = str(e).lower()
    return (
        "could not set lock" in text
        or "conflicting lock" in text
        or "already open" in text
        or "being used by another process" in text
    )


def _wal_has_data(db_path: Path) -> bool:
    """Whether any write-ahead log beside ``db_path`` holds something.

    DuckDB keeps ``<file>.wal``, and newer versions a second one while a
    checkpoint is running. Only ``stat`` is used: see _COPY_SCRIPT.
    """
    prefix = db_path.name + "."
    for p in db_path.parent.iterdir():
        if p.name.startswith(prefix) and ".wal" in p.name:
            try:
                if p.stat().st_size > 0:
                    return True
            except FileNotFoundError:
                continue
    return False


def table_row_counts(conn: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Row count per base table of the connection's current database."""
    tables = conn.execute(
        "SELECT schema_name, table_name FROM duckdb_tables() "
        "WHERE database_name = current_database() AND NOT temporary "
        "ORDER BY schema_name, table_name"
    ).fetchall()
    counts: dict[str, int] = {}
    for schema, name in tables:
        quoted = ".".join(map(quote_identifier, (schema, name)))
        key = f"{schema}.{name}"
        counts[key] = conn.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0]
    return counts


def _row_count_problem(expected: dict[str, int], actual: dict[str, int]) -> str | None:
    """What differs between two row-count maps, or None when they agree."""
    problems = []
    for name in sorted(expected.keys() | actual.keys()):
        if name not in actual:
            problems.append(f"{name} is missing")
        elif name not in expected:
            problems.append(f"{name} was not in the warehouse")
        elif expected[name] != actual[name]:
            problems.append(f"{name} has {actual[name]:,} rows, expected {expected[name]:,}")
    if not problems:
        return None
    more = f" (and {len(problems) - 3} more)" if len(problems) > 3 else ""
    return "; ".join(problems[:3]) + more


def _checkpoint(conn: duckdb.DuckDBPyConnection, deadline: float) -> None:
    """CHECKPOINT, waiting for running write transactions until ``deadline``."""
    while True:
        try:
            conn.execute("CHECKPOINT")
            return
        except duckdb.TransactionException as e:
            if time.monotonic() >= deadline:
                raise BackupError(
                    "the warehouse is being written to and did not become idle within "
                    f"{_CHECKPOINT_WAIT_S:.0f} seconds. No backup was made; retry when the "
                    f"running job or build has finished ({e})"
                )
            time.sleep(_CHECKPOINT_POLL_S)
        except duckdb.Error as e:
            raise BackupError(f"Cannot checkpoint the warehouse: {e}")


def _copy_file(src: Path, dst: Path) -> bool:
    """Copy the database file; False when a checkpoint ran during the copy."""
    proc = subprocess.run(
        [sys.executable, "-I", "-c", _COPY_SCRIPT, str(src), str(dst)],
        capture_output=True, text=True, stdin=subprocess.DEVNULL,
    )
    if proc.returncode == 0:
        return True
    if proc.returncode == 5:
        return False
    detail = proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else f"exit code {proc.returncode}"
    if proc.returncode == 3:
        raise PermissionError(detail)
    raise BackupError(f"Cannot copy {src} to {dst}: {detail}")


def _consistent_copy(
    conn: duckdb.DuckDBPyConnection, db_path: Path, dst: Path, *, owns_conn: bool,
) -> dict[str, int]:
    """Copy the warehouse as of one moment; returns its row counts then.

    A DuckDB file on disk is the state at the last checkpoint. Transactions
    committed since are in the write-ahead log, and data blocks a checkpoint
    left behind may be reused by the next one, so a copy is only good if the
    log was empty when the counts were taken and no checkpoint ran until the
    copy was done. An open write transaction keeps checkpoints out; other
    sessions can go on reading and committing (their commits go to the log and
    are not part of this backup).
    """
    deadline = time.monotonic() + _CHECKPOINT_WAIT_S
    copies = 0
    while copies < _COPY_ATTEMPTS and (copies == 0 or time.monotonic() < deadline):
        _checkpoint(conn, deadline)
        conn.execute("BEGIN TRANSACTION")
        try:
            # Never committed: creating something is what makes this a write
            # transaction, which is what holds checkpoints back.
            conn.execute(f'CREATE TABLE main."__havn_backup_{uuid.uuid4().hex}" (i INTEGER)')
            guard_counts = table_row_counts(conn)
            counts = {k: v for k, v in guard_counts.items() if not k.startswith("main.__havn_backup_")}
            if _wal_has_data(db_path):
                # Something was committed after the checkpoint.
                if time.monotonic() >= deadline:
                    break
                continue
            copies += 1
            try:
                if _copy_file(db_path, dst):
                    return counts
            except PermissionError as e:
                if not owns_conn:
                    raise BackupError(
                        f"This system does not allow copying {db_path} while the server has it "
                        "open. Stop `havn serve` and run `havn backup` "
                        f"({e})"
                    )
                # Windows: an open database file cannot be read by anyone.
                conn.execute("ROLLBACK")
                conn.close()
                try:
                    if _copy_file(db_path, dst) and not _wal_has_data(db_path):
                        return counts
                except PermissionError as e2:
                    raise WarehouseLockedError(f"Cannot read {db_path}: {_LOCKED_HINT} ({e2})")
                raise BackupError(f"{db_path} was changed by another process during the backup")
        except duckdb.Error as e:
            raise BackupError(f"Cannot read the warehouse: {e}")
        finally:
            try:
                conn.execute("ROLLBACK")
            except duckdb.Error:
                pass
    raise BackupError(
        "the warehouse kept changing while it was being copied. No backup was "
        "made; retry when the running job or build has finished"
    )


def _open_for_backup(db_path: Path) -> duckdb.DuckDBPyConnection:
    try:
        # A backup is a copy of the warehouse as it is; taking one must not
        # upgrade the metadata schema first.
        return connect(db_path, migrate=False)
    except duckdb.Error as e:
        if _is_lock_error(e):
            raise WarehouseLockedError(f"Cannot open {db_path}: {_LOCKED_HINT} ({e})")
        raise BackupError(f"Cannot open {db_path}: {e}")


def create_backup(
    project_dir: Path,
    db_path: Path,
    output: Path | None = None,
    verify: bool = True,
    note: str = "",
    conn: duckdb.DuckDBPyConnection | None = None,
    nightly: bool = False,
    before_upgrade: bool = False,
) -> dict[str, Any]:
    """Create a consistent backup of the warehouse database.

    1. CHECKPOINT, and hold further checkpoints back (see _consistent_copy)
    2. Count the rows of every table and copy the .duckdb file
    3. Open the copy and compare its row counts with those (optional)
    4. Compute SHA-256 checksum
    5. Record in manifest, row counts included

    ``conn`` is a cursor of the connection this process already has on the
    warehouse (the server's); without it the file is opened here. A warehouse
    another process holds raises :class:`WarehouseLockedError`: copying the
    file from outside would miss what is still in its write-ahead log.

    ``nightly`` marks it as one :func:`prune_nightly` may remove later, and
    ``before_upgrade`` as one :func:`prune_before_upgrade` may.

    Returns backup metadata dict.
    """
    if not db_path.exists():
        raise BackupError(f"Database not found: {db_path}")

    # Default: _backups/warehouse-YYYYMMDD_HHMMSS_ffffff.duckdb
    if output is None:
        backups_dir = project_dir / BACKUPS_DIR
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        stem = db_path.stem
        output = backups_dir / f"{stem}-{ts}.duckdb"
    elif _same_file(output, db_path):
        raise BackupError("The backup cannot be written over the warehouse itself")
    # The manifest is read later from wherever the next command runs, so the
    # path it records must not depend on where this one ran.
    output = Path(os.path.abspath(output))

    made_dir = not output.parent.exists()
    output.parent.mkdir(parents=True, exist_ok=True)

    # Written under another name first, so a failed backup neither leaves a
    # file that looks like one nor destroys an older one at the same path.
    partial = output.with_name(f".{output.name}.{uuid.uuid4().hex[:8]}.partial")
    owns_conn = conn is None
    try:
        if conn is None:
            conn = _open_for_backup(db_path)
        try:
            row_counts = _consistent_copy(conn, db_path, partial, owns_conn=owns_conn)
        finally:
            if owns_conn:
                try:
                    conn.close()
                except Exception:
                    pass

        verified = False
        if verify:
            try:
                copy_conn = duckdb.connect(str(partial), read_only=True)
                try:
                    problem = _row_count_problem(row_counts, table_row_counts(copy_conn))
                finally:
                    copy_conn.close()
            except Exception as e:
                raise BackupError(f"Failed to verify backup: {e}")
            if problem:
                raise BackupError(f"Failed to verify backup: {problem}")
            verified = True

        try:
            shutil.copymode(str(db_path), str(partial))
            os.replace(partial, output)
        except OSError as e:
            raise BackupError(f"Cannot write {output}: {e}")
    finally:
        try:
            partial.unlink(missing_ok=True)
            if made_dir and not output.exists():
                output.parent.rmdir()
        except OSError:
            pass
    if output.parent == project_dir / BACKUPS_DIR:
        _keep_out_of_git(output.parent)

    # 4. Checksum
    sha256 = _compute_sha256(output)

    # 5. Record
    entry = {
        "path": str(output),
        "filename": output.name,
        "size_bytes": output.stat().st_size,
        "sha256": sha256,
        "timestamp": datetime.now().isoformat(),
        "verified": verified,
        "note": note,
        "row_counts": row_counts,
    }
    if nightly:
        entry["nightly"] = True
    if before_upgrade:
        entry["before_upgrade"] = True
    if nightly or before_upgrade:
        entry["warehouse"] = _warehouse_name(project_dir, db_path)

    with _manifest_lock:
        manifest = _load_manifest(project_dir)
        manifest.append(entry)
        _save_manifest(project_dir, manifest)

    return entry


def move_backup(project_dir: Path, entry: dict[str, Any], output: Path) -> dict[str, Any]:
    """Move a recorded backup to ``output`` and update its manifest entry."""
    source = Path(entry["path"])
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(output))
    except OSError as e:
        raise BackupError(f"The backup was made at {source} but could not be moved to {output}: {e}")
    with _manifest_lock:
        manifest = _load_manifest(project_dir)
        for recorded in manifest:
            if recorded.get("path") == entry["path"]:
                recorded["path"] = str(output)
                recorded["filename"] = output.name
        _save_manifest(project_dir, manifest)
    return {**entry, "path": str(output), "filename": output.name}


def restore_backup(
    project_dir: Path,
    db_path: Path,
    backup_path: Path,
    verify: bool = True,
    prepare: Callable[[Path], None] | None = None,
) -> dict[str, Any]:
    """Restore the warehouse from a backup file.

    1. Optionally verify the backup (it opens as DuckDB, and its SHA-256
       matches the manifest when the backup is tracked)
    2. Copy the backup to a temp file beside the warehouse
    3. Move the old WAL aside, then atomically replace the warehouse
    4. Drop the old WAL: it belongs to the old database, and replaying it
       onto the restored file would corrupt it

    ``prepare`` gets the temp file before it takes the warehouse's place, to
    change something in it first (:mod:`havn.engine.put_back`).

    Any failure leaves the original warehouse and its WAL as they were, so a
    crash or a locked file mid-restore never leaves a half-copied warehouse.
    Returns restore metadata dict.
    """
    if not backup_path.exists():
        raise BackupError(f"Backup file not found: {backup_path}")

    if verify:
        result = verify_backup(backup_path, project_dir=project_dir)
        if not result.get("valid"):
            raise BackupError(
                f"Backup failed verification: {result.get('error', 'unknown error')}"
            )

    if db_path.exists():
        # Replacing the file under a process that has it open (on POSIX the
        # rename succeeds) would leave that process writing to a deleted file
        # and its log beside the restored one.
        try:
            duckdb.connect(str(db_path), read_only=True).close()
        except duckdb.Error as e:
            if _is_lock_error(e):
                raise WarehouseLockedError(f"Cannot replace {db_path}: {_LOCKED_HINT}")
            # A damaged warehouse is a reason to restore, not to refuse.

    db_path.parent.mkdir(parents=True, exist_ok=True)
    # Same directory as the target, so os.replace is a rename and not a copy.
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{db_path.name}.restore-", suffix=".tmp", dir=str(db_path.parent)
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    wal_path = Path(str(db_path) + ".wal")
    wal_aside = Path(tmp_name + ".wal")
    try:
        try:
            shutil.copyfile(str(backup_path), str(tmp_path))
            with open(tmp_path, "rb+") as f:
                os.fsync(f.fileno())
            # mkstemp creates the file 0600; without this the restored
            # warehouse would silently lose group/other access on POSIX.
            if db_path.exists():
                shutil.copymode(str(db_path), str(tmp_path))
            else:
                # Not reading the umask: os.umask() is process-wide and
                # racy under the server's threads.
                os.chmod(tmp_path, 0o644)
        except OSError as e:
            raise BackupError(f"Cannot copy {backup_path}: {e}")
        if prepare is not None:
            try:
                prepare(tmp_path)
            except (duckdb.Error, OSError) as e:
                raise BackupError(f"{backup_path.name} could not be made ready, and nothing was changed: {e}")

        moved_wal = False
        try:
            if wal_path.exists():
                os.replace(wal_path, wal_aside)
                moved_wal = True
            os.replace(tmp_path, db_path)
        except OSError as e:
            if moved_wal:
                os.replace(wal_aside, wal_path)
            hint = _LOCKED_HINT if isinstance(e, PermissionError) else str(e)
            raise BackupError(f"Cannot replace {db_path}: {hint}")
    finally:
        tmp_path.unlink(missing_ok=True)
    try:
        wal_aside.unlink(missing_ok=True)
    except OSError as e:
        logger.warning("Could not remove the pre-restore WAL %s: %s", wal_aside, e)

    return {
        "restored_from": str(backup_path),
        "restored_to": str(db_path),
        "size_bytes": db_path.stat().st_size,
        "timestamp": datetime.now().isoformat(),
        "verified_before_restore": verify,
    }


def verify_backup(backup_path: Path, project_dir: Path | None = None) -> dict[str, Any]:
    """Verify a backup file's integrity and compute its checksum.

    A tracked backup whose SHA-256 no longer matches the manifest is invalid
    even when DuckDB can still open it (bit rot, a partial overwrite, an
    edit). The file is then opened read-only, and the rows of every table are
    compared with the counts recorded when the backup was taken. A backup from
    before havn recorded them is checked without. ``project_dir`` locates the manifest; without it the manifest
    beside the backup (the default ``_backups/`` layout) is used.
    """
    if not backup_path.exists():
        raise BackupError(f"Backup file not found: {backup_path}")
    if not backup_path.is_file():
        raise BackupError(f"{backup_path} is a folder. Name the backup file in it.")

    sha256 = _compute_sha256(backup_path)
    entry = _manifest_entry_for(backup_path, project_dir)
    expected = entry.get("sha256") if entry else None
    if expected and expected != sha256:
        return {
            "path": str(backup_path),
            "valid": False,
            "sha256": sha256,
            "expected_sha256": expected,
            "checksum_match": False,
            "error": (
                f"SHA-256 mismatch: the manifest records {expected[:16]}..., "
                f"the file is {sha256[:16]}... (it changed after the backup was taken)"
            ),
        }

    try:
        conn = duckdb.connect(str(backup_path), read_only=True)
    except duckdb.Error as e:
        return {
            "path": str(backup_path),
            "valid": False,
            "error": f"Cannot open: {e}",
        }

    try:
        # Count objects
        schemas = conn.execute(
            "SELECT DISTINCT table_schema FROM information_schema.tables "
            "WHERE table_catalog = current_database() "
            "AND table_schema NOT IN ('information_schema', 'pg_catalog')"
        ).fetchall()
        table_count = conn.execute(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_catalog = current_database() "
            "AND table_schema NOT IN ('information_schema', 'pg_catalog')"
        ).fetchone()[0]
        recorded = entry.get("row_counts") if entry else None
        problem = _row_count_problem(recorded, table_row_counts(conn)) if recorded is not None else None

        conn.close()

        if problem:
            return {
                "path": str(backup_path),
                "valid": False,
                "sha256": sha256,
                "expected_sha256": expected,
                "checksum_match": True if expected else None,
                "rows_match": False,
                "error": f"the rows do not match what was recorded with the backup: {problem}",
            }

        return {
            "path": str(backup_path),
            "valid": True,
            "sha256": sha256,
            "expected_sha256": expected,
            # None: untracked backup, nothing to compare against.
            "checksum_match": True if expected else None,
            # None: a backup without recorded row counts.
            "rows_match": True if recorded is not None else None,
            "size_bytes": backup_path.stat().st_size,
            "schemas": [s[0] for s in schemas],
            "table_count": table_count,
        }
    except Exception as e:
        conn.close()
        return {
            "path": str(backup_path),
            "valid": False,
            "error": str(e),
        }


def list_backups(project_dir: Path) -> list[dict]:
    """List all tracked backups from the manifest.

    Also checks which backup files still exist on disk.
    """
    entries = _load_manifest(project_dir)
    for entry in entries:
        path = Path(entry["path"])
        if not path.is_absolute():
            path = project_dir / path
        entry["exists"] = path.exists()
        # "verified" was recorded when the backup was taken; a file that has
        # changed on disk since is no longer verified.
        entry["checksum_match"] = None
        if entry["exists"] and entry.get("sha256"):
            try:
                entry["checksum_match"] = _cached_sha256(path) == entry["sha256"]
            except OSError:
                entry["checksum_match"] = False
            if not entry["checksum_match"]:
                entry["verified"] = False
    return entries


def cleanup_backups(
    project_dir: Path,
    keep: int = 10,
) -> list[dict]:
    """Remove old backups, keeping the N most recent.

    Returns list of removed entries.
    """
    # keep=0 used to remove nothing (manifest[:-0] is empty) and a negative
    # keep removed from the oldest end by count; neither is a retention policy.
    if keep < 1:
        raise ValueError(f"keep must be at least 1, got {keep}")
    with _manifest_lock:
        manifest = sorted(_load_manifest(project_dir), key=lambda e: e.get("timestamp", ""))
        return _remove(project_dir, manifest, manifest[:-keep])


def _warehouse_name(project_dir: Path, db_path: Path) -> str:
    """The warehouse a nightly backup is of: each branch has its own, and its own nights."""
    try:
        return db_path.resolve().relative_to(project_dir.resolve()).as_posix()
    except ValueError:
        return str(db_path.resolve())


def _keep_out_of_git(backups_dir: Path) -> None:
    """Backups are copies of the data, and one more each night: never something to commit."""
    ignore = backups_dir / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")


def list_nightly(project_dir: Path, db_path: Path) -> list[dict]:
    """The nightly backups of the warehouse at ``db_path`` that are still there, oldest first."""
    name = _warehouse_name(project_dir, db_path)
    return sorted(
        (e for e in _load_manifest(project_dir)
         if e.get("nightly") and e.get("warehouse") == name and Path(e["path"]).exists()),
        key=lambda e: e["timestamp"],
    )


def prune_nightly(project_dir: Path, db_path: Path, keep: int) -> list[dict]:
    """Remove the oldest nightly backups of one warehouse beyond ``keep``. Others are left alone."""
    if keep < 1:
        raise ValueError(f"keep must be at least 1, got {keep}")
    with _manifest_lock:
        return _remove(project_dir, _load_manifest(project_dir), list_nightly(project_dir, db_path)[:-keep])


def prune_before_upgrade(project_dir: Path, newest: dict, keep: int = 2) -> list[dict]:
    """Remove the oldest copies made before an upgrade of the warehouse ``newest`` is of, beyond ``keep``."""
    with _manifest_lock:
        manifest = _load_manifest(project_dir)
        made = [e for e in manifest if e.get("before_upgrade") and e.get("warehouse") == newest.get("warehouse")]
        return _remove(project_dir, manifest, sorted(made, key=lambda e: e["timestamp"])[:-keep])


def _remove(project_dir: Path, manifest: list[dict], to_remove: list[dict]) -> list[dict]:
    """Delete the files of ``to_remove`` and write the manifest without them. Returns what was removed."""
    if not to_remove:
        return []
    to_keep = [e for e in manifest if e not in to_remove]
    removed = []
    for entry in to_remove:
        path = Path(entry["path"])
        if path.exists():
            try:
                path.unlink()
                removed.append(entry)
            except OSError as e:
                logger.warning("Failed to remove old backup %s: %s", path, e)
                to_keep.insert(0, entry)  # keep in manifest if can't delete
        else:
            removed.append(entry)

    _save_manifest(project_dir, to_keep)
    return removed

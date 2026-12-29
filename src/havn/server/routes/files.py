"""File browsing and editing endpoints."""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from havn.engine.governance.raw_files import SOURCE_SUFFIXES
from havn.engine.packages import PACKAGES_DIRNAME
from havn.server.deps import (
    DbConnReadOnlyOptional,
    _detect_language,
    _get_project_dir,
    _require_permission,
)

import logging

logger = logging.getLogger("havn.server")


def _audit_file_action(request: Request, user: dict, action: str, resource: str, detail: str | None = None) -> None:
    """Helper to log a file audit entry without failing the main operation."""
    try:
        from havn.server.deps import log_audit_shared

        client_ip = request.client.host if request.client else None
        log_audit_shared(
            user=user.get("username", "anonymous"),
            action=action,
            resource=resource,
            detail=detail,
            ip_address=client_ip,
        )
    except Exception:
        logger.debug("Failed to write audit log for %s", action, exc_info=True)

router = APIRouter()


# --- Pydantic models ---


class FileInfo(BaseModel):
    name: str
    path: str
    type: str  # "file" or "dir"
    children: list[FileInfo] | None = None
    # Name of the havn package this path belongs to, or None for the
    # project's own files. Set for everything under havn_packages/, which
    # the UI marks so nobody edits a file the next install will overwrite.
    package: str | None = None


class SaveFileRequest(BaseModel):
    content: str = Field(..., max_length=5_000_000)
    expected_hash: str | None = None
    # Refuse (409) when the file exists. "New file" sends it: a PUT alone
    # creates *or overwrites*, so naming a new file after an existing one
    # replaced that file's content with the template.
    create_only: bool = False


class MoveFileRequest(BaseModel):
    destination: str


class BatchFileWrite(BaseModel):
    path: str = Field(..., max_length=1000)
    content: str = Field(..., max_length=5_000_000)
    expected_hash: str | None = None


class BatchSaveRequest(BaseModel):
    files: list[BatchFileWrite] = Field(..., max_length=500)


# --- Helpers ---


_SKIP_DIRS = {
    "__pycache__", "node_modules", ".venv", ".pytest_cache",
    ".havn", "dist", "build",
    # Copies of the warehouse. They are in Settings, Backups.
    "_backups",
}


def _file_hash(content: str) -> str:
    """Return a short SHA256 hash (16 hex chars) of file content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


def _safe_project_path(project_dir: Path, rel_path: str) -> Path:
    """Resolve rel_path under project_dir and reject any traversal.

    Uses Path.is_relative_to (Python 3.9+) which compares path parts, avoiding
    Windows string-prefix bypass where C:\\proj-evil starts with C:\\proj.
    """
    if not rel_path or rel_path.strip() in ("", ".", ".."):
        raise HTTPException(400, "Invalid file path")
    if "\x00" in rel_path:
        raise HTTPException(400, "Invalid file path")
    project_root = project_dir.resolve()
    full = (project_dir / rel_path).resolve()
    try:
        full.relative_to(project_root)
    except ValueError:
        raise HTTPException(400, "Invalid file path")
    rel_parts = Path(rel_path).parts
    if any(part.startswith(".") for part in rel_parts):
        raise HTTPException(403, "Access to dotfiles is not allowed")
    return full


def _refuse_broken_project_file(project_dir: Path, full_path: Path, content: str) -> None:
    """400 for a project.yml havn could not start with, saying what is wrong in it."""
    from havn.config import ProjectConfigError, check_project_text

    if full_path != project_dir.resolve() / "project.yml":
        return
    try:
        check_project_text(project_dir, content)
    except ProjectConfigError as e:
        raise HTTPException(400, f"Not saved. {e}") from e


# A DuckDB database or its WAL by name: warehouse.duckdb, x.duckdb.wal,
# x.duckdb.tmp, x.ddb, x.wal.
_DATABASE_NAME_RE = re.compile(r"\.(?:duckdb|ddb)(?:\.|$)|\.wal$", re.IGNORECASE)
# Every DuckDB database file carries this magic at bytes 8..12, whatever it is
# named, so a renamed copy is still recognised.
_DUCKDB_MAGIC = b"DUCK"


def _configured_database_paths(project_dir: Path) -> set[Path]:
    """The warehouse path of the active config and of every environment."""
    from havn.server.deps import _get_config

    paths: set[Path] = set()
    try:
        config = _get_config()
    except Exception:
        return paths
    raw = [config.database.path]
    for env in (getattr(config, "environments", None) or {}).values():
        env_path = (env.database or {}).get("path")
        if env_path:
            raw.append(env_path)
    for value in raw:
        try:
            db = (project_dir / str(value)).resolve()
        except (OSError, ValueError):
            continue
        paths.add(db)
        paths.add(db.with_name(db.name + ".wal"))
    return paths


def _is_database_file(project_dir: Path, full_path: Path) -> bool:
    """Whether ``full_path`` is a warehouse, backup or WAL file.

    The file API serves raw bytes. A database file holds every table unmasked,
    so serving one to a reader would bypass masking and the table-level checks
    that guard /api/query. Backups are the same data.
    """
    from havn.engine.backup import BACKUPS_DIR

    if _DATABASE_NAME_RE.search(full_path.name):
        return True
    try:
        rel_parts = full_path.relative_to(project_dir.resolve()).parts
    except ValueError:
        rel_parts = ()
    if rel_parts and rel_parts[0].lower() == BACKUPS_DIR.lower():
        return True
    if full_path in _configured_database_paths(project_dir):
        return True
    try:
        with open(full_path, "rb") as fh:
            head = fh.read(12)
    except OSError:
        return False
    return head[8:12] == _DUCKDB_MAGIC


def _package_of(rel_path: str) -> str | None:
    """The package a project-relative path belongs to, or None.

    ``havn_packages/crm/transform/x.sql`` -> ``crm``; ``havn_packages`` itself
    -> ``""``, which is falsy but still marks the directory as not the
    project's own.
    """
    parts = Path(rel_path).parts
    if not parts or parts[0] != PACKAGES_DIRNAME:
        return None
    return parts[1] if len(parts) > 1 else ""


def _scan_dir(base: Path, rel: Path | None = None) -> list[FileInfo]:
    """Scan a directory and return file tree."""
    target = base / rel if rel else base
    if not target.exists():
        return []
    items = []
    for entry in sorted(target.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower())):
        if entry.name.startswith(".") or entry.name in _SKIP_DIRS:
            continue
        # Skip DuckDB temp/WAL dirs and binary artifacts
        if ".duckdb" in entry.name:
            continue
        rel_path = entry.relative_to(base).as_posix()
        package = _package_of(rel_path)
        if entry.is_dir():
            items.append(
                FileInfo(
                    name=entry.name,
                    path=rel_path,
                    type="dir",
                    children=_scan_dir(base, entry.relative_to(base)),
                    package=package,
                )
            )
        elif entry.suffix in (".sql", ".py", ".yml", ".yaml", ".dpnb", ".csv"):
            items.append(
                FileInfo(name=entry.name, path=rel_path, type="file", package=package)
            )
    return items


# --- File endpoints ---


@router.get("/api/files")
def list_files(request: Request) -> list[FileInfo]:
    """List project files."""
    _require_permission(request, "read")
    project_dir = _get_project_dir()
    return _scan_dir(project_dir)


def _holds_data(project_dir: Path, path: Path) -> bool:
    """Whether ``path`` may hold rows of the warehouse: what an export wrote, a seed, an upload."""
    try:
        top = path.resolve().relative_to(project_dir.resolve()).parts[0].lower()
    except (ValueError, IndexError):
        return True
    return top == "output" or path.suffix.lower() not in SOURCE_SUFFIXES


@contextmanager
def _reading() -> Iterator[Any]:
    """A read cursor on the warehouse, None when there is none yet."""
    from havn.server.deps import _get_backend, _get_read_pool

    if not _get_backend().exists():
        yield None
        return
    with _get_read_pool().connection() as conn:
        yield conn


def _refuse_raw_file(user: dict, project_dir: Path, path: Path) -> None:
    """A file a masked table was loaded from stays where it is: the scripts that name it say what it is."""
    from havn.engine.governance import viewer_policies
    from havn.engine.governance.raw_files import CODE_SUFFIXES, raw_files

    if user.get("role") == "admin" or path.suffix.lower() in CODE_SUFFIXES:
        return
    with _reading() as conn:
        if conn is not None and path.resolve() in raw_files(viewer_policies(conn, user, project_dir), project_dir):
            raise HTTPException(403, "A table with a column masked for you was loaded from this file, and the file "
                                     "holds the real values. Ask an administrator.")


def kept_from(user: dict, project_dir: Path) -> Callable[[Path], bool] | None:
    """Which files ``user`` may not read the lines of, also when it is Git that shows them; None when there are none."""
    from havn.engine.governance import viewer_policies
    from havn.engine.governance.raw_files import CODE_SUFFIXES, raw_files

    if user.get("role") == "admin":
        return None
    with _reading() as conn:
        raw = set(raw_files(viewer_policies(conn, user, project_dir), project_dir)) if conn is not None else set()
    return (lambda path: path.suffix.lower() not in CODE_SUFFIXES and path.resolve() in raw) if raw else None


def check_files_open(user: dict, files: Iterable[Path]) -> None:
    """Refuse somebody who may not run Python the files that are Python, or that say what the server runs."""
    from havn.engine import no_python

    if not no_python.is_no_python(user):
        return
    root = _get_project_dir().resolve()
    if not all(f.is_relative_to(root) and no_python.may_write_file(f.relative_to(root).as_posix()) for f in files):
        raise HTTPException(403, no_python.REFUSED)


def check_authoring(user: dict, changes: dict[Path, str | None]) -> None:
    """Refuse a model that would tell its author of a column masked for them (governance.authoring)."""
    from havn.engine.governance import GovernanceError
    from havn.engine.governance.authoring import check_models

    # An administrator decides what is masked, also for himself.
    if user.get("role") == "admin":
        return
    check_files_open(user, changes)
    if not any(f.suffix in (".sql", ".yml", ".yaml") for f in changes):
        return
    with _reading() as conn:
        if conn is None:
            return
        try:
            check_models(conn, user, _get_project_dir(), changes)
        except GovernanceError as e:
            raise HTTPException(403, str(e))


@contextmanager
def keeping_versions(user: dict, files: Iterable[Path], *, how: str = "saved") -> Iterator[None]:
    """Keep the text of ``files`` from before and after what is done to them inside (engine/file_history.py)."""
    from havn.engine import file_history

    project_dir = _get_project_dir()
    root = project_dir.resolve()
    paths = [f.resolve().relative_to(root).as_posix() for f in files if f.resolve().is_relative_to(root)]
    was = {p: file_history.before(project_dir, p) for p in paths if Path(p).suffix in WRITABLE_SUFFIXES}
    yield
    for path, earlier in was.items():
        file_history.keep(project_dir, path, earlier, user.get("username"), how=how)


WRITABLE_SUFFIXES = (
    ".sql", ".py", ".yml", ".yaml", ".dpnb", ".sqlfluff", ".csv", ".md",
)


def check_write_conflicts(
    project_dir: Path, items: list[BatchFileWrite]
) -> tuple[list[Path], dict[str, str]]:
    """Resolve and vet a batch of writes before any of them happens.

    Returns the resolved paths and, when a file on disk no longer hashes to
    what the caller last saw, the current hashes keyed by path. A caller that
    gets a non-empty conflict map must not write.
    """
    resolved: list[Path] = []
    conflicts: dict[str, str] = {}
    for item in items:
        full = _safe_project_path(project_dir, item.path)
        if full.suffix not in WRITABLE_SUFFIXES:
            raise HTTPException(400, f"Unsupported file type: {full.suffix}")
        resolved.append(full)
        if not item.expected_hash or not full.exists():
            continue
        try:
            current = full.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            current = full.read_text(encoding="latin-1")
        current_hash = _file_hash(current)
        if current_hash != item.expected_hash:
            conflicts[item.path] = current_hash
    return resolved, conflicts


@router.put("/api/files")
def save_files(request: Request, req: BatchSaveRequest) -> dict:
    """Save several files as one unit: all of them land, or none do.

    A refactor that spans files (a column rename, say) leaves a project that
    does not build if half its edits reach disk. Every file is hash-checked
    first, then written through a temporary neighbour, and anything already
    written is put back if a later write fails.
    """
    user = _require_permission(request, "write")
    project_dir = _get_project_dir()
    if not req.files:
        return {"status": "saved", "files": []}

    # Two spellings of one file are still one file: `a/b.sql` and `a/./b.sql`
    # both passed a raw-string check, and the batch then wrote the same path
    # twice, so whichever landed last silently won and its hash check was made
    # against content the other write had already replaced.
    seen: dict[Path, str] = {}
    for item in req.files:
        resolved = _safe_project_path(project_dir, item.path)
        first = seen.get(resolved)
        if first is not None:
            detail = f"Duplicate path in batch: {item.path}"
            if first != item.path:
                detail += f" (same file as {first})"
            raise HTTPException(400, detail)
        seen[resolved] = item.path

    _resolved, conflicts = check_write_conflicts(project_dir, req.files)
    if conflicts:
        return JSONResponse(
            status_code=409,
            content={
                "conflict": True,
                "message": "Files were modified by another user or process",
                "stale": sorted(conflicts),
                "current_hashes": conflicts,
            },
        )

    for resolved, path in seen.items():
        _refuse_broken_project_file(project_dir, resolved, next(i.content for i in req.files if i.path == path))

    check_authoring(user, {f: next(i.content for i in req.files if i.path == path) for f, path in seen.items()})

    from havn.engine.rename import RenameError, write_files_atomically

    contents = {item.path: item.content for item in req.files}
    try:
        with keeping_versions(user, seen):
            write_files_atomically(project_dir, contents)
    except RenameError as e:
        raise HTTPException(500, str(e))

    written = []
    for item in req.files:
        _audit_file_action(request, user, "file_edit", item.path)
        written.append({"path": item.path, "file_hash": _file_hash(item.content)})
    return {"status": "saved", "files": written}


def _open_to(user: dict, project_dir: Path, file_path: str) -> None:
    """Refuse an earlier version of a file ``user`` may not read as it is now, or whose saved outputs were left out."""
    full = _safe_project_path(project_dir, file_path)
    if full.suffix not in WRITABLE_SUFFIXES:
        raise HTTPException(400, f"Unsupported file type: {full.suffix}")
    if _holds_data(project_dir, full) or full.suffix == ".dpnb":
        from havn.server.deps import _is_governed

        with _reading() as conn:
            if conn is not None and _is_governed(user, conn):
                raise HTTPException(403, "Masking or row policies apply to you, and earlier versions of this file can hold "
                                         "values as they were written.")
    _refuse_raw_file(user, project_dir, full)


@router.get("/api/file-versions")
def list_file_versions(request: Request, path: str = Query(max_length=1000)) -> dict:
    """Earlier versions of a file: each save from the page, and the commits that changed it."""
    from havn.engine import file_history

    user = _require_permission(request, "read")
    project_dir = _get_project_dir()
    _open_to(user, project_dir, path)
    return {"path": path, "versions": file_history.versions(project_dir, path), "keeps": file_history.KEEP}


@router.get("/api/file-versions/{version}")
def read_file_version(request: Request, version: str, path: str = Query(max_length=1000)) -> dict:
    """The text of one earlier version. It is put back by saving it, which keeps the text of today as well."""
    from havn.engine import file_history

    user = _require_permission(request, "read")
    project_dir = _get_project_dir()
    _open_to(user, project_dir, path)
    text = file_history.content(project_dir, path, version)
    if text is None:
        raise HTTPException(404, "That version is not kept")
    return {"path": path, "id": version, "content": text, "language": _detect_language(Path(path))}


@router.get("/api/files/{file_path:path}")
def read_file(request: Request, file_path: str, conn: DbConnReadOnlyOptional = None) -> dict:
    """Read a file's content.

    A notebook's saved outputs are what the last person to run it could see,
    so a user that masking or row policies apply to gets the notebook
    without them (the hash stays the file's own, so a save still works).
    """
    user = _require_permission(request, "read")
    project_dir = _get_project_dir()
    full_path = _safe_project_path(project_dir, file_path)
    if not full_path.exists():
        raise HTTPException(404, f"File not found: {file_path}")
    if not full_path.is_file():
        raise HTTPException(400, "Not a file")
    if _is_database_file(project_dir, full_path):
        raise HTTPException(
            403,
            "Database and backup files cannot be read through the file API; "
            "query the warehouse instead.",
        )
    if _holds_data(project_dir, full_path):
        from havn.server.deps import _is_governed

        if _is_governed(user, conn):
            raise HTTPException(
                403,
                "Masking or row policies apply to you, and this file holds values as they were "
                "written. Query the warehouse to see what it holds for you.",
            )
    else:
        _refuse_raw_file(user, project_dir, full_path)
    try:
        content = full_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        try:
            content = full_path.read_text(encoding="latin-1")
        except Exception:
            raise HTTPException(422, "Cannot read file: unsupported encoding")
    except OSError as e:
        # Typically a file another process holds an exclusive lock on (Windows).
        raise HTTPException(409, f"Cannot read file: {e.strerror or e}")
    fh = _file_hash(content)
    if full_path.suffix == ".dpnb" and conn is not None:
        from havn.server.deps import _is_governed

        if _is_governed(user, conn):
            import json as _json

            from havn.server.routes.notebooks import strip_notebook_outputs

            try:
                content = _json.dumps(strip_notebook_outputs(_json.loads(content)), indent=2)
            except (ValueError, TypeError, AttributeError):
                content = "{}"
    return JSONResponse(
        content={
            "path": file_path,
            "content": content,
            "language": _detect_language(full_path),
            "file_hash": fh,
        },
        headers={"ETag": f'"{fh}"'},
    )


@router.put("/api/files/{file_path:path}")
def save_file(request: Request, file_path: str, req: SaveFileRequest) -> dict:
    """Save a file (creates it if it doesn't exist)."""
    user = _require_permission(request, "write")
    project_dir = _get_project_dir()
    full_path = _safe_project_path(project_dir, file_path)
    if full_path.suffix not in (".sql", ".py", ".yml", ".yaml", ".dpnb", ".sqlfluff", ".csv", ".md"):
        raise HTTPException(400, f"Unsupported file type: {full_path.suffix}")
    if req.create_only and full_path.exists():
        raise HTTPException(409, f"{file_path} already exists")
    # Conflict detection: if expected_hash is provided and file exists, compare
    if req.expected_hash and full_path.exists():
        try:
            current_content = full_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            current_content = full_path.read_text(encoding="latin-1")
        current_hash = _file_hash(current_content)
        if current_hash != req.expected_hash:
            return JSONResponse(
                status_code=409,
                content={
                    "conflict": True,
                    "message": "File was modified by another user or process",
                    "current_hash": current_hash,
                },
            )
    _refuse_broken_project_file(project_dir, full_path, req.content)
    check_authoring(user, {full_path: req.content})
    with keeping_versions(user, [full_path]):
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(req.content, encoding="utf-8")
    _audit_file_action(request, user, "file_edit", file_path)
    new_hash = _file_hash(req.content)
    return JSONResponse(
        content={"path": file_path, "status": "saved", "file_hash": new_hash},
        headers={"ETag": f'"{new_hash}"'},
    )


@router.post("/api/files/{file_path:path}/move")
def move_file(request: Request, file_path: str, req: MoveFileRequest) -> dict:
    """Move/rename a file within the project."""
    user = _require_permission(request, "write")
    project_dir = _get_project_dir()
    src = _safe_project_path(project_dir, file_path)
    dst = _safe_project_path(project_dir, req.destination)
    if not src.exists():
        raise HTTPException(404, f"File not found: {file_path}")
    if not src.is_file():
        raise HTTPException(400, "Not a file")
    if src == project_dir.resolve() / "project.yml":
        raise HTTPException(400, "project.yml has to stay where it is: it is what makes this folder a project")
    if dst.exists():
        raise HTTPException(409, f"Destination already exists: {req.destination}")
    # Moving the warehouse or a backup away loses data as surely as deleting
    # it, and moving a file onto a database path would shadow one.
    if _is_database_file(project_dir, src) or _is_database_file(project_dir, dst):
        raise HTTPException(403, "Database and backup files cannot be moved through the file API.")
    _refuse_raw_file(user, project_dir, src)
    if _holds_data(project_dir, src) and not _holds_data(project_dir, dst):
        # Under its new name the file could be read as if it held code.
        from havn.server.deps import _is_governed

        with _reading() as conn:
            if conn is not None and _is_governed(user, conn):
                raise HTTPException(403, "Masking or row policies apply to you, and this file holds values as they "
                                         "were written. It can only be moved as the kind of file it is.")
    # A text becomes a model, or a check, by where it is.
    check_authoring(user, {src: None, dst: src.read_text(encoding="utf-8", errors="replace")})
    dst.parent.mkdir(parents=True, exist_ok=True)
    src.rename(dst)
    from havn.engine import file_history

    root = project_dir.resolve()
    file_history.moved(project_dir, src.relative_to(root).as_posix(), dst.relative_to(root).as_posix())
    # Remove empty parent directories up to project root
    parent = src.parent
    while parent != project_dir.resolve() and parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent
    return {"source": file_path, "destination": req.destination, "status": "moved"}


@router.delete("/api/files/{file_path:path}")
def delete_file(
    request: Request,
    file_path: str,
    drop_object: bool = Query(False),
) -> dict:
    """Delete a file, optionally dropping the corresponding database object."""
    user = _require_permission(request, "write")
    project_dir = _get_project_dir()
    full_path = _safe_project_path(project_dir, file_path)
    if not full_path.exists():
        raise HTTPException(404, f"File not found: {file_path}")
    if not full_path.is_file():
        raise HTTPException(400, "Not a file")
    # Prevent deleting critical files
    if full_path.name in ("project.yml", ".env", ".gitignore"):
        raise HTTPException(400, f"Cannot delete {full_path.name}")
    if _is_database_file(project_dir, full_path):
        raise HTTPException(403, "Database and backup files cannot be deleted through the file API.")

    dropped = None
    if drop_object:
        dropped = _drop_db_object(full_path, file_path)

    with keeping_versions(user, [full_path], how="deleted"):
        full_path.unlink()
    # Remove empty parent directories up to project root
    parent = full_path.parent
    while (
        parent != project_dir.resolve()
        and parent.is_dir()
        and not any(parent.iterdir())
    ):
        parent.rmdir()
        parent = parent.parent
    _audit_file_action(request, user, "file_delete", file_path)
    result: dict = {"path": file_path, "status": "deleted"}
    if dropped:
        result["dropped"] = dropped
    return result


def _drop_db_object(full_path: Path, file_path: str) -> str | None:
    """Drop the DuckDB object corresponding to a transform SQL or seed CSV file."""
    from havn.engine.database import connect
    from havn.engine.utils import validate_identifier
    from havn.server.deps import _get_db_path

    normalized = file_path.replace("\\", "/")

    if full_path.suffix == ".sql" and normalized.startswith("transform/"):
        # Derive schema and name from file path / content
        name = full_path.stem
        # Default schema from folder: transform/<schema>/<name>.sql
        parts = normalized.split("/")
        schema = parts[1] if len(parts) >= 3 else "bronze"
        # Check for -- config: schema=<override> in file content
        try:
            content = full_path.read_text(encoding="utf-8")
            m = re.search(r"--\s*config:.*schema\s*=\s*(\w+)", content)
            if m:
                schema = m.group(1)
        except Exception:
            pass
    elif full_path.suffix == ".py" and normalized.startswith("transform/"):
        # A Python model: its schema comes from @model(schema=...) or the
        # folder, exactly as discovery reads it. A helper module is no model
        # and drops nothing.
        try:
            from havn.engine.transform.python_models import build_python_model
            from havn.textio import read_project_text

            py_model = build_python_model(
                full_path, read_project_text(full_path), full_path.parents[len(normalized.split("/")) - 2]
            )
        except Exception:
            py_model = None
        if py_model is None or full_path.name.startswith("_"):
            return None
        schema, name = py_model.schema, py_model.name
    elif full_path.suffix == ".csv" and normalized.startswith("seeds/"):
        schema = "seeds"
        name = full_path.stem
    else:
        return None

    try:
        validate_identifier(schema, "schema")
        validate_identifier(name, "table name")
    except ValueError:
        return None

    db_path = _get_db_path()
    if not db_path.exists():
        return None

    conn = connect(db_path)
    try:
        # Look up the object type in information_schema
        rows = conn.execute(
            "SELECT table_type FROM information_schema.tables "
            "WHERE table_catalog = current_database() "
            "AND table_schema = ? AND table_name = ?",
            [schema, name],
        ).fetchall()

        if not rows:
            return None

        table_type = rows[0][0]
        obj_kind = "VIEW" if "VIEW" in table_type.upper() else "TABLE"
        conn.execute(f'DROP {obj_kind} IF EXISTS "{schema}"."{name}"')

        # Clean up model_state metadata. The PK column is model_path, keyed by
        # the model's full_name ("schema.name") — same value discovery writes.
        try:
            conn.execute(
                "DELETE FROM _havn.model_state WHERE model_path = ?",
                [f"{schema}.{name}"],
            )
        except Exception:
            pass  # table may not exist yet (fresh project, never transformed)

        return f"{schema}.{name}"
    finally:
        conn.close()

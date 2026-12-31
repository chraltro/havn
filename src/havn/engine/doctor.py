"""What is wrong with a project and its warehouse, and what to do about it. Nothing is changed.

An upgrade that waits is tried on a copy first, so what stops it is known while the warehouse is as it was.
"""

from __future__ import annotations

import datetime
import platform
import re
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from havn import __version__
from havn.config import ProjectConfig, ProjectConfigError, load_project
from havn.engine import backup, health, migrations, project_check
from havn.engine.backends import create_backend
from havn.engine.database import is_ducklake_connection, open_warehouse
from havn.engine.utils import quote_path

OK, WARN, ERROR = "ok", "warn", "error"
#: A backup older than this many days is said.
OLD_BACKUP = 7
_HELD = re.compile(r"set lock on file|being used by another process|already open")
_NEWER_FILE = re.compile(r"database file with version number|newer version of DuckDB", re.I)


@dataclass(frozen=True)
class Finding:
    """``said`` is what was found, and ``do`` what to do about it."""

    level: str
    about: str
    said: str
    do: str = ""


def examine(project_dir: Path) -> Iterator[Finding]:
    """Every finding, in the order they are looked for."""
    yield Finding(OK, "versions",
                  f"havn {__version__}, DuckDB {duckdb.__version__}, Python {platform.python_version()}")
    try:
        config = load_project(project_dir)
    except ProjectConfigError as e:
        yield Finding(ERROR, "project.yml", str(e), "Correct it, and run havn doctor again.")
        return
    yield from _settings(project_dir)
    if not create_backend(config.database, project_dir=project_dir).exists():
        yield Finding(OK, "warehouse", "Not made yet. The first load makes it.")
        return
    path = Path(config.database.path)
    path = path if path.is_absolute() else project_dir / path
    yield from _warehouse(project_dir, config, path)
    yield from _backups(project_dir)
    disk = health.disk_state(path)
    if disk and disk["low"]:
        yield Finding(WARN, "disk", f"{_size(disk['free_bytes'])} free, and a backup takes "
                      f"{_size(path.stat().st_size)}.", "Make room on the disk.")
    elif disk:
        yield Finding(OK, "disk", f"{_size(disk['free_bytes'])} free")


def _settings(project_dir: Path) -> Iterator[Finding]:
    wrong = [f"Line {u.line}: {u.message}" for u in project_check.of_project(project_dir)]
    wrong += [f"${{{name}}} is used, and is not set." for name in project_check.unset_variables(project_dir)]
    if not wrong:
        yield Finding(OK, "project.yml", "Every setting is one havn knows")
    for said in wrong:
        yield Finding(WARN, "project.yml", said)


def _warehouse(project_dir: Path, config: ProjectConfig, path: Path) -> Iterator[Finding]:
    try:
        conn = open_warehouse(config, project_dir, read_only=True)
    except duckdb.Error as e:
        yield _not_opened(str(e))
        return
    try:
        state = migrations.migration_status(conn)
        yield from _upgrade(conn, path, state)
        if not state.newer_than_code:
            yield from _schedules(conn, project_dir, config, path)
    finally:
        conn.close()


def _not_opened(said: str) -> Finding:
    if _HELD.search(said):
        return Finding(ERROR, "warehouse", "Another program has it open, and only one can.",
                       "Stop that program, and run havn doctor again.")
    if _NEWER_FILE.search(said):
        return Finding(ERROR, "warehouse",
                       f"The file was written by a newer DuckDB than {duckdb.__version__}. {said}",
                       "Upgrade havn: pip install --upgrade havn")
    return Finding(ERROR, "warehouse", f"The file cannot be opened. {said}",
                   "havn backup-list shows the backups, and havn backup-restore puts one back.")


def _upgrade(conn: Any, path: Path, state: migrations.MigrationStatus) -> Iterator[Finding]:
    if state.newer_than_code:
        yield Finding(WARN, "warehouse", "A newer havn has opened it. Its tables are at version "
                      f"{state.version}, and this havn knows {state.latest}.",
                      "Upgrade havn: pip install --upgrade havn")
    elif not state.pending:
        yield Finding(OK, "warehouse", f"Opens, and is up to date (version {state.version})")
    elif is_ducklake_connection(conn):
        yield Finding(WARN, "upgrade", f"{_waits(state)} A DuckLake warehouse is not tried on a copy.",
                      "Take a backup first: havn backup")
    else:
        yield rehearse(conn, path, state)


def _waits(state: migrations.MigrationStatus) -> str:
    return (f"The tables havn keeps for itself go from version {state.version} to {state.latest} "
            "the next time it writes.")


def rehearse(conn: Any, path: Path, state: migrations.MigrationStatus) -> Finding:
    """Upgrade a copy of the warehouse ``conn`` has open for reading, and throw the copy away.

    While ``conn`` is open no other program can write to the file, so the copy is whole.
    """
    size = sum(p.stat().st_size for p in _files(path))
    places = (path.parent, Path(tempfile.gettempdir()))
    place = next((d for d in places if shutil.disk_usage(d).free > 2 * size), None)
    if place is None:
        return Finding(WARN, "upgrade", f"{_waits(state)} There is no room to try it on a copy, which takes {_size(size)}.",
                       "Make room, and take a backup: havn backup")
    before = _rows(conn)
    try:
        with tempfile.TemporaryDirectory(prefix=".havn-doctor-", dir=place) as folder:
            for file in _files(path):
                shutil.copyfile(file, Path(folder) / file.name)
            with duckdb.connect(str(Path(folder) / path.name)) as copy:
                migrations.apply_migrations(copy, copy_first=False)
                after = _rows(copy)
    except (migrations.MigrationError, duckdb.Error, OSError) as e:
        last = _last_used(conn)
        return Finding(ERROR, "upgrade",
                       f"{_waits(state)} On a copy it failed: {getattr(e, 'cause', e)}. The warehouse is as it was.",
                       f"Go on with the havn you had{f': pip install havn=={last}' if last else ''}, and report this.")
    changed = sorted(name for name in before.keys() | after.keys() if before.get(name) != after.get(name))
    if changed:
        return Finding(ERROR, "upgrade", f"{_waits(state)} On a copy it changed the rows of {', '.join(changed)}. "
                       "The warehouse is as it was.", "Do not upgrade, and report this.")
    return Finding(OK, "upgrade", f"{_waits(state)} It works on a copy, and your own tables have the same rows.")


def _files(path: Path) -> list[Path]:
    """The warehouse and what has not been written into it yet."""
    return [p for p in (path, path.with_name(f"{path.name}.wal")) if p.is_file()]


def _rows(conn: Any) -> dict[str, int]:
    names = conn.execute(
        "SELECT schema_name, table_name FROM duckdb_tables() WHERE database_name = current_database() "
        "AND NOT internal AND NOT temporary AND schema_name <> '_havn'").fetchall()
    return {f"{schema}.{table}": conn.execute(f"SELECT count(*) FROM {quote_path(schema, table)}").fetchall()[0][0]
            for schema, table in names}


def _last_used(conn: Any) -> str | None:
    """The release that last changed the tables havn keeps for itself."""
    try:
        found = conn.execute(
            "SELECT havn_version FROM _havn.schema_migrations ORDER BY version DESC LIMIT 1").fetchall()
    except duckdb.Error:
        return None
    return found[0][0] if found else None


def _schedules(conn: Any, project_dir: Path, config: ProjectConfig, path: Path) -> Iterator[Finding]:
    state = health.inspect_workspace(conn, project_dir, config, path)
    schedules = state["schedules"] or []
    for one in schedules:
        if one["failing"]:
            yield Finding(WARN, "schedules", f"{one['name']} did not finish the last time ({one['last_status']}).",
                          "havn history shows why.")
    if schedules and not state["scheduler"]["running"]:
        yield Finding(WARN, "schedules", f"{len(schedules)} on a schedule, and nothing runs them now.",
                      "Start havn serve.")
    elif schedules and not any(s["failing"] for s in schedules):
        yield Finding(OK, "schedules", f"{len(schedules)}, and the last run of each finished")


def _backups(project_dir: Path) -> Iterator[Finding]:
    good = [b for b in backup.list_backups(project_dir) if b["exists"] and b.get("verified")]
    if not good:
        yield Finding(WARN, "backup", "There is none.", "Take one: havn backup")
        return
    at = max(datetime.datetime.fromisoformat(b["timestamp"]) for b in good)
    days = (datetime.datetime.now(at.tzinfo) - at).days
    said = f"The newest is from {at:%Y-%m-%d}, and its checksum is right"
    if days > OLD_BACKUP:
        yield Finding(WARN, "backup", f"{said}. It is {days} days old.", "Take one: havn backup")
    else:
        yield Finding(OK, "backup", said)


def _size(count: float) -> str:
    for unit in ("bytes", "KB", "MB"):
        if count < 1024:
            return f"{count:.0f} {unit}"
        count /= 1024
    return f"{count:,.1f} GB"

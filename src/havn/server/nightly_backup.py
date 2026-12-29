"""The backup ``havn serve`` takes every night, and the one somebody asks for.

Each night at ``backup.at`` a copy of the warehouse goes to ``_backups/``, and
the oldest nightly ones beyond ``backup.keep`` are removed. Backups somebody
took themselves are never removed by it. A night the server was not running is
made up for shortly after it starts. When the disk has too little room, or the
copy fails, nothing is removed, the reason is shown on Home and in Settings,
and it is tried again.
"""

from __future__ import annotations

import datetime
import logging
import shutil
import threading
from pathlib import Path
from typing import Any

from havn.clock import stamp
from havn.engine.backup import BACKUPS_DIR, BackupError, create_backup, list_nightly, prune_nightly

logger = logging.getLogger("havn.server.backup")

#: Left free on the disk after a backup, at least.
SPARE_BYTES = 500 * 1024 * 1024
#: How long after the start a missed night is made up for, and how long after a failure it is tried again.
SETTLE = datetime.timedelta(minutes=10)
RETRY = datetime.timedelta(minutes=30)


def take(*, note: str = "", verify: bool = True, nightly: bool = False) -> dict[str, Any]:
    """Back up the server's warehouse on a cursor of its own connection.

    Raises :class:`BackupError` when it cannot be done.
    """
    from havn.server.deps import _get_db_path, _get_project_dir, _get_write_queue, background_write_cursor

    project_dir, db_path = _get_project_dir(), _get_db_path()
    if not db_path.exists():
        raise BackupError(f"Database not found: {db_path}")
    _get_write_queue()
    # Holding this keeps the periodic checkpoint out: a checkpoint in the
    # middle of the copy would move data the copy has yet to read.
    with background_write_cursor() as cur:
        if cur is None:
            raise BackupError("The warehouse connection was just closed. Try again.")
        return create_backup(project_dir, db_path, verify=verify, note=note, conn=cur, nightly=nightly)


def supported() -> bool:
    """Whether the warehouse is one file that can be copied."""
    from havn.server.deps import _get_config

    return _get_config().database.backend == "duckdb"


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


def _zone():
    from havn.engine.schedule_time import ScheduleTimezoneError, load_zone
    from havn.server.deps import _get_config

    try:
        return load_zone(_get_config().scheduler.timezone)
    except ScheduleTimezoneError:
        return load_zone(None)


def _now() -> datetime.datetime:
    """Now, aware: on the project's clock when it has one, else on the server's."""
    zone = _zone()
    return datetime.datetime.now(zone) if zone is not None else datetime.datetime.now().astimezone()


def nights(at: str, now: datetime.datetime) -> tuple[datetime.datetime, datetime.datetime]:
    """The last and the next time ``at`` passes, around ``now`` (aware)."""
    hour, minute = (int(part) for part in at.split(":"))
    today = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    day = datetime.timedelta(days=1)
    return (today, today + day) if today <= now else (today - day, today)


class NightlyBackup(threading.Thread):
    """Looks once a minute whether tonight's backup is due."""

    POLL_SECONDS = 60.0

    def __init__(self, clock=None) -> None:
        super().__init__(daemon=True, name="havn-nightly-backup")
        self._clock = clock or _now
        self._stop_event = threading.Event()
        self._since = self._clock()
        self._tried: datetime.datetime | None = None
        #: Why the last attempt gave no backup, until one succeeds.
        self.problem: str | None = None

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        while not self._stop_event.wait(self.POLL_SECONDS):
            try:
                self.tick()
            except Exception:
                logger.exception("The nightly backup could not be looked at")

    def _last(self, project_dir: Path, db_path: Path) -> datetime.datetime | None:
        made = [e["timestamp"] for e in list_nightly(project_dir, db_path)]
        # The manifest holds the server's local time.
        return datetime.datetime.fromisoformat(max(made)).astimezone() if made else None

    def due(self) -> bool:
        from havn.server.deps import _get_config, _get_db_path, _get_project_dir

        config = _get_config()
        if not config.backup.nightly or not supported() or not _get_db_path().exists():
            self.problem = None
            return False
        now = self._clock()
        night, _ = nights(config.backup.at, now)
        last = self._last(_get_project_dir(), _get_db_path())
        if last is not None and last >= night:
            self.problem = None
            return False
        if self._tried is not None and now - self._tried < RETRY:
            return False
        return night > self._since or now - self._since >= SETTLE

    def tick(self) -> bool:
        """Take the backup if it is due. True when one was made."""
        from havn.server.deps import _get_config, _get_db_path, _get_project_dir

        if not self.due():
            return False
        from havn.engine.run_gate import gate_for

        project_dir, db_path = _get_project_dir(), _get_db_path()
        ticket = gate_for(project_dir).acquire_shared("nightly backup", should_stop=self._stop_event.is_set)
        if ticket is None:
            return False
        try:
            self._tried = self._clock()
            problem = room_problem(project_dir, db_path)
            if problem is None:
                # Which night it stands in for, when the server was not running then.
                night, _ = nights(_get_config().backup.at, self._clock())
                late = self._clock() - night > RETRY
                entry = take(note=f"nightly, for {night:%Y-%m-%d %H:%M}" if late else "nightly", nightly=True)
                logger.info("Nightly backup: %s", entry["filename"])
                prune_nightly(project_dir, db_path, _get_config().backup.keep)
        except (BackupError, OSError) as e:
            problem = str(e)
        finally:
            ticket.release()
        self.problem = problem
        if problem:
            logger.warning("Nightly backup skipped: %s", problem)
        return problem is None


_running: NightlyBackup | None = None


def start_for_serve() -> NightlyBackup:
    global _running
    _running = NightlyBackup()
    _running.start()
    return _running


def stop_for_serve() -> None:
    global _running
    if _running is not None:
        _running.stop()
        _running = None


def last_made() -> str | None:
    """When the newest nightly backup was made."""
    from havn.server.deps import _get_db_path, _get_project_dir

    made = [e["timestamp"] for e in list_nightly(_get_project_dir(), _get_db_path())]
    return stamp(max(made)) if made else None


def status() -> dict[str, Any]:
    """What Home and Settings say about the nightly backup."""
    from havn.server.deps import _get_config

    settings, can = _get_config().backup, supported()
    on = settings.nightly and can and _running is not None
    return {
        "supported": can,
        "nightly": settings.nightly,
        "at": settings.at,
        "keep": settings.keep,
        # Only the server started with `havn serve` takes them.
        "running": on,
        "next": nights(settings.at, datetime.datetime.now(_zone()))[1].isoformat() if on else None,
        "problem": _running.problem if on else None,
        "last": last_made(),
    }

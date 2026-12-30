"""The backup ``havn serve`` takes every night.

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
import threading
from pathlib import Path
from typing import Any

from havn.clock import stamp
from havn.engine.backup import BackupError, list_nightly, prune_nightly
from havn.engine.run_gate import gate_for
from havn.engine.schedule_time import ScheduleTimezoneError, load_zone
from havn.server.backups import room_problem, supported, take

logger = logging.getLogger("havn.server.backup")

#: How long after the start a missed night is made up for, and how long after a failure it is tried again.
SETTLE = datetime.timedelta(minutes=10)
RETRY = datetime.timedelta(minutes=30)


def _zone():
    from havn.server.deps import get_config

    try:
        return load_zone(get_config().scheduler.timezone)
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
        from havn.server.deps import get_config, get_db_path, get_project_dir

        config = get_config()
        if not config.backup.nightly or not supported() or not get_db_path().exists():
            self.problem = None
            return False
        now = self._clock()
        night, _ = nights(config.backup.at, now)
        last = self._last(get_project_dir(), get_db_path())
        if last is not None and last >= night:
            self.problem = None
            return False
        if self._tried is not None and now - self._tried < RETRY:
            return False
        return night > self._since or now - self._since >= SETTLE

    def tick(self) -> bool:
        """Take the backup if it is due. True when one was made."""
        from havn.server.deps import get_config, get_db_path, get_project_dir

        if not self.due():
            return False

        project_dir, db_path = get_project_dir(), get_db_path()
        ticket = gate_for(project_dir).acquire_shared("nightly backup", should_stop=self._stop_event.is_set)
        if ticket is None:
            return False
        try:
            self._tried = self._clock()
            problem = room_problem(project_dir, db_path)
            if problem is None:
                # Which night it stands in for, when the server was not running then.
                night, _ = nights(get_config().backup.at, self._clock())
                late = self._clock() - night > RETRY
                entry = take(note=f"nightly, for {night:%Y-%m-%d %H:%M}" if late else "nightly", nightly=True)
                logger.info("Nightly backup: %s", entry["filename"])
                prune_nightly(project_dir, db_path, get_config().backup.keep)
        except (BackupError, OSError) as e:
            problem = str(e)
        finally:
            ticket.release()
        self.problem = problem
        if problem:
            logger.warning("Nightly backup skipped: %s", problem)
        return problem is None


_running: NightlyBackup | None = None


class Service:
    """The backup every night, for as long as ``havn serve`` runs."""

    def start(self, serving: Any = None) -> NightlyBackup:
        global _running
        _running = NightlyBackup()
        _running.start()
        return _running

    def stop(self) -> None:
        global _running
        if _running is not None:
            _running.stop()
            _running = None


def last_made() -> str | None:
    """When the newest nightly backup was made."""
    from havn.server.deps import get_db_path, get_project_dir

    made = [e["timestamp"] for e in list_nightly(get_project_dir(), get_db_path())]
    return stamp(max(made)) if made else None


def status() -> dict[str, Any]:
    """What Home and Settings say about the nightly backup."""
    from havn.server.deps import get_config

    settings, can = get_config().backup, supported()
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

"""Wizard sessions: one run of one flow, stored as JSON next to change sets.

``.havn/wizard/sessions/<id>.json``, written atomically (a temp file, then
``os.replace``) and guarded by one re-entrant lock per session id, so an
answer, a poll and the session's background job never interleave a
read-modify-write. ``data`` holds what the flow collected; it never holds a
secret value, only the ``${ENV_KEY}`` reference to one.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from havn.clock import now_utc

logger = logging.getLogger("havn.engine.wizard")

MAX_SESSIONS = 200
KEEP_FINISHED_DAYS = 7
#: An answer nobody has said is right waits this long for someone to come back to it.
KEEP_UNCONFIRMED_DAYS = 14
#: How long a session on its first step is left alone when its user starts something else somewhere else.
#: It may be open in another tab, where the user is about to answer it.
KEEP_UNUSED_HOURS = 12

_ID_RE = re.compile(r"^ws_[0-9a-f]{12}$")
_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


class SessionNotFound(LookupError):
    pass


@dataclass
class Session:
    id: str
    kind: str
    user: str
    locale: str
    state: str = ""
    revision: int = 0
    created_at: str = field(default_factory=now_utc)
    updated_at: str = field(default_factory=now_utc)
    data: dict = field(default_factory=dict)
    step: dict = field(default_factory=dict)
    job: dict | None = None
    history: list[dict] = field(default_factory=list)
    finished: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    def public(self) -> dict:
        """What the client gets: never ``data`` (plans, SQL, references)."""
        return {
            "id": self.id,
            "kind": self.kind,
            "user": self.user,
            "locale": self.locale,
            "state": self.state,
            "revision": self.revision,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "finished": self.finished,
            # Their own words, back to the one who wrote them.
            "asked": next((x.strip()[:600] for x in self._asked() if isinstance(x, str) and x.strip()), None),
            "job": {"status": self.job.get("status")} if self.job else None,
        }

    def _asked(self) -> list:
        """What was asked, the last first: a change stands among the others once its answer is being built."""
        said = self.data.get
        return [said("asks"), said("change"), said("objection"), *(said("feedback") or [])[-1:], said("typed"), said("goal")]

    @classmethod
    def from_dict(cls, raw: dict) -> Session:
        known = {k: raw[k] for k in cls.__dataclass_fields__ if k in raw}
        return cls(**known)


def store_dir(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "wizard" / "sessions"


def private_dir(path: Path) -> Path:
    """``path``, made when it is not there, with its contents kept out of git: they hold rows of the user's data."""
    ignore = path / ".gitignore"
    if not ignore.exists():
        path.mkdir(parents=True, exist_ok=True)
        ignore.write_text("*\n", encoding="utf-8")
    return path


def new_id() -> str:
    return "ws_" + secrets.token_hex(6)


def valid_id(session_id: str) -> bool:
    return bool(_ID_RE.match(session_id or ""))


def lock_for(session_id: str) -> threading.RLock:
    with _locks_guard:
        lock = _locks.get(session_id)
        if lock is None:
            lock = _locks[session_id] = threading.RLock()
        return lock


def _path(project_dir: Path, session_id: str) -> Path:
    if not valid_id(session_id):
        raise SessionNotFound(session_id)
    return store_dir(project_dir) / f"{session_id}.json"


def load(project_dir: Path, session_id: str) -> Session:
    path = _path(project_dir, session_id)
    if not path.is_file():
        raise SessionNotFound(session_id)
    return Session.from_dict(json.loads(path.read_text(encoding="utf-8")))


def save(project_dir: Path, session: Session) -> Session:
    session.updated_at = now_utc()
    path = _path(project_dir, session.id)
    private_dir(path.parent)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(session.to_dict(), indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)
    return session


def all_sessions(project_dir: Path) -> list[Session]:
    d = store_dir(project_dir)
    if not d.is_dir():
        return []
    out = []
    for path in d.glob("ws_*.json"):
        try:
            out.append(Session.from_dict(json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError, KeyError, TypeError):
            logger.debug("A stored session could not be read", exc_info=True)
            continue
    return out


def list_open(project_dir: Path, user: str) -> list[Session]:
    sessions = [s for s in all_sessions(project_dir) if not s.finished and s.user == user]
    sessions.sort(key=lambda s: s.updated_at, reverse=True)
    return sessions


def prune(project_dir: Path) -> int:
    """Delete finished sessions older than a week, then keep at most 200 files."""
    removed = 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=KEEP_FINISHED_DAYS)
    sessions = all_sessions(project_dir)

    def drop(s: Session) -> None:
        nonlocal removed
        try:
            _path(project_dir, s.id).unlink()
            removed += 1
        except OSError:
            pass

    keep = []
    for s in sessions:
        try:
            updated = datetime.fromisoformat(s.updated_at)
        except ValueError:
            updated = cutoff
        if s.finished and updated <= cutoff:
            drop(s)
        else:
            keep.append(s)
    if len(keep) >= MAX_SESSIONS:
        # Finished ones go first, oldest first; a running session is never dropped.
        keep.sort(key=lambda s: (not s.finished, s.updated_at))
        for s in keep[: len(keep) - MAX_SESSIONS + 1]:
            if (s.job and s.job.get("status") == "running") or builds(s.data) or s.data.get("kept"):
                # A build is removed through its session; see ``Flow.abandon``. An answer in words is saved in its own.
                continue
            drop(s)
    return removed


def builds(data: dict) -> list[dict]:
    """What a session has built and nobody confirmed: the version being worked on, and the one that stands behind it."""
    return [v["build"] for v in (data, data.get("before") or {}) if v.get("build")]


def in_use(session: Session) -> bool:
    """Whether ``session`` has a job running or was touched in the last :data:`KEEP_UNUSED_HOURS`."""
    if (session.job or {}).get("status") == "running":
        return True
    before = (datetime.now(timezone.utc) - timedelta(hours=KEEP_UNUSED_HOURS)).isoformat(timespec="seconds")
    return session.updated_at > before


def left_behind(project_dir: Path) -> list[Session]:
    """The sessions that hold something built and have waited for their user for :data:`KEEP_UNCONFIRMED_DAYS`."""
    before = (datetime.now(timezone.utc) - timedelta(days=KEEP_UNCONFIRMED_DAYS)).isoformat(timespec="seconds")
    return [s for s in all_sessions(project_dir) if not s.finished and builds(s.data) and s.updated_at <= before
            and (s.job or {}).get("status") != "running"]


_scanned: set[str] = set()
_scan_lock = threading.RLock()


def interrupted_once(project_dir: Path, mark, abandoned) -> None:
    """Run ``mark(session)`` once per process for each session left running,
    and ``abandoned(session)`` for each one that was cancelled before its build was removed.

    A job thread dies with the process, so a session whose job says
    ``running`` on disk at the first wizard request of a process was cut
    off by a restart (as ``mark_stale_runs_failed`` handles job runs).
    Requests that come meanwhile wait: a session one of them starts would
    look the same.
    """
    key = str(Path(project_dir).resolve())
    with _scan_lock:
        if key in _scanned:
            return
        try:
            for s in all_sessions(project_dir):
                if s.job and s.job.get("status") == "running":
                    with lock_for(s.id):
                        fresh = load(project_dir, s.id)
                        if fresh.job and fresh.job.get("status") == "running":
                            mark(fresh)
                elif s.state == "cancelled" and builds(s.data):
                    abandoned(s)
        finally:
            _scanned.add(key)


def forget_scan(project_dir: Path | None = None) -> None:
    """Tests: let the next request scan again."""
    with _scan_lock:
        if project_dir is None:
            _scanned.clear()
        else:
            _scanned.discard(str(Path(project_dir).resolve()))


def jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))

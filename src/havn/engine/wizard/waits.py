"""How long a kind of work usually takes in this workspace, for the page of somebody who waits for it."""

from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path
from statistics import median

from havn.engine.wizard import sessions

logger = logging.getLogger("havn.wizard")

KEPT = 9
#: The latest times count: a workspace grows, and a language model gets faster. Of three, one odd one does not.
LATEST = 3

_guard = threading.Lock()


def _path(project_dir: Path) -> Path:
    return sessions.store_dir(project_dir).parent / "times.json"


def _read(project_dir: Path) -> dict[str, list[float]]:
    try:
        found = json.loads(_path(project_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def key(kind: str, state: str, source: str | None) -> str:
    """A ready question is quicker than one the language model writes, so the two are counted apart."""
    return "/".join([kind, state, source or "any"])


def usual(project_dir: Path, name: str) -> int | None:
    """The seconds in the middle of the latest times, or None before there are any."""
    times = _read(project_dir).get(name)
    return round(median(times[-LATEST:])) if times else None


def note(project_dir: Path, name: str, started_at: str, finished_at: str) -> None:
    """Remember how long a piece of work that ended well took. The work itself never fails over it."""
    try:
        seconds = (datetime.fromisoformat(finished_at) - datetime.fromisoformat(started_at)).total_seconds()
        with _guard:
            all_times = _read(project_dir)
            all_times[name] = [*all_times.get(name, []), round(seconds, 1)][-KEPT:]
            path = _path(project_dir)
            sessions.private_dir(path.parent)
            tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
            tmp.write_text(json.dumps(all_times), encoding="utf-8")
            os.replace(tmp, path)
    except (OSError, TypeError, ValueError):
        logger.warning("The time a piece of work took was not kept", exc_info=True)

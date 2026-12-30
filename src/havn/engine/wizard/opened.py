"""Who has opened which answers, dashboards and reports in the simple view, and when last.

For an administrator who wonders whether anybody looks at what is made. Kept
for a week, and told on the page about what happens to the data.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger("havn.simple")

DAYS = 7
#: A page that is read again within this long, as an open one is, is the same visit.
VISIT = timedelta(minutes=10)
_lock = threading.Lock()


def _file(project_dir: Path) -> Path:
    from havn.engine.wizard import sessions

    return sessions.private_dir(Path(project_dir) / ".havn" / "wizard" / "opened") / "lately.json"


def _read(path: Path) -> dict[str, str]:
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in found.items() if isinstance(v, str)} if isinstance(found, dict) else {}


def note(project_dir: Path, user: dict, kind: str, about: str) -> None:
    """``user`` has the page open. Never in the way of the page itself. One who looks as somebody else is nobody."""
    if user.get("viewed_by") or not user.get("username"):
        return
    now = datetime.now(timezone.utc)
    key = json.dumps([str(user["username"]), kind, about], ensure_ascii=False)
    try:
        with _lock:
            path = _file(project_dir)
            seen = _read(path)
            if key in seen and now - datetime.fromisoformat(seen[key]) < VISIT:
                return
            kept = {k: at for k, at in seen.items() if now - datetime.fromisoformat(at) < timedelta(days=DAYS)}
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({**kept, key: now.isoformat(timespec="seconds")}, ensure_ascii=False), encoding="utf-8")
            tmp.replace(path)
    except (OSError, ValueError, TypeError):
        logger.warning("That a page was opened could not be noted", exc_info=True)


def lately(project_dir: Path) -> list[dict]:
    """``[{"kind", "about", "people": [{"username", "at"}]}]``, the last opened first."""
    since, pages = datetime.now(timezone.utc) - timedelta(days=DAYS), {}
    for key, at in sorted(_read(_file(project_dir)).items(), key=lambda x: x[1], reverse=True):
        try:
            username, kind, about = json.loads(key)
            if datetime.fromisoformat(at) < since:
                continue
        except (ValueError, TypeError):
            continue
        pages.setdefault((kind, about), []).append({"username": username, "at": at})
    return [{"kind": kind, "about": about, "people": people} for (kind, about), people in pages.items()]

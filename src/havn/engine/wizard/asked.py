"""What people have asked an administrator for: a system to connect, or a link to something they made.

Kept in the project, one line of the asker's own words each, until an
administrator takes it away. It is shown to administrators on the front page.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path

MOST, LONGEST = 50, 120
_lock = threading.Lock()


def _path(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "wizard" / "asked.json"


def waiting(project_dir: Path) -> list[dict]:
    """``{"id", "at", "user", "name", "what"}`` for each request, the oldest first. One for a link has ``share`` too,
    ``{"kind", "about"}``."""
    try:
        data = json.loads(_path(project_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _keep(project_dir: Path, rows: list[dict]) -> None:
    from havn.engine.wizard.flows.new_source import _write_json

    _write_json(_path(project_dir), rows)


def add(project_dir: Path, user: dict, what: str, share: dict | None = None) -> str:
    """Ask for ``what``, once for each who asks. Returns it as it was kept."""
    what = re.sub(r"[\s\x00-\x1f\x7f]+", " ", str(what or "")).strip()[:LONGEST]
    who = str(user.get("username") or "local")
    with _lock:
        rows = [r for r in waiting(project_dir)
                if (r["user"], r["what"].lower(), r.get("share")) != (who, what.lower(), share)]
        rows.append({"id": secrets.token_hex(6), "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "user": who,
                     "name": str(user.get("display_name") or who), "what": what, **({"share": share} if share else {})})
        _keep(project_dir, rows[-MOST:])
    return what


def take_away(project_dir: Path, ask_id: str) -> bool:
    with _lock:
        rows = waiting(project_dir)
        left = [r for r in rows if r["id"] != ask_id]
        if len(left) == len(rows):
            return False
        _keep(project_dir, left)
    return True


def administrators(rt, most: int = 3) -> str:
    """The names of those who may connect a system, "Kari Nordmann and Ola Nordmann". Empty when nobody is known."""
    from havn.engine.auth import list_users
    from havn.engine.wizard.access import may_connect

    with rt.read_cursor() as cur:
        try:
            people = list_users(cur) if cur is not None else []
        except Exception:  # noqa: BLE001 - a project without accounts has no such table
            people = []
    return ", ".join(str(u.get("display_name") or u["username"]) for u in people if may_connect(u)) if len(
        [u for u in people if may_connect(u)]) <= most else ""

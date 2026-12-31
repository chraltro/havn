"""Groups somebody has said are meant to be apart. One comes back when another model joins it."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from havn.clock import now_utc
from havn.yamlio import atomic_write_text

_lock = threading.Lock()


def _file(project_dir: Path) -> Path:
    return project_dir / ".havn" / "metadata" / "kept_apart.json"


def listed(project_dir: Path) -> dict[str, dict]:
    """``{group id: {by, at}}``."""
    try:
        kept = json.loads(_file(project_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return kept if isinstance(kept, dict) else {}


def put(project_dir: Path, group: str, by: str | None, away: bool) -> None:
    with _lock:
        kept = {k: v for k, v in listed(project_dir).items() if k != group}
        if away:
            kept[group] = {"by": by, "at": now_utc()}
        _file(project_dir).parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(_file(project_dir), json.dumps(kept, indent=1))

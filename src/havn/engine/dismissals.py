"""What somebody has looked at on Home and put away.

An entry comes back when the same thing goes wrong again: it is known by what
failed and when, or, for a saved answer, by which of its checks do not hold.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any


KINDS = ("build", "assertion", "contract", "freshness", "anomaly", "answer")
_lock = threading.Lock()


def _file(project_dir: Path) -> Path:
    return project_dir / ".havn" / "metadata" / "dismissed.json"


def key(entry: dict[str, Any], since: Any) -> str | None:
    """What an entry is known by, or None for one that nobody can put away."""
    if entry["kind"] not in KINDS:
        return None
    text = json.dumps([entry["kind"], entry["title"], entry["subject"], entry["severity"], since], default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def dismissed(project_dir: Path) -> dict[str, dict[str, Any]]:
    """``{key: {by, at}}``."""
    try:
        kept = json.loads(_file(project_dir).read_text(encoding="utf-8"))
        return kept if isinstance(kept, dict) else {}
    except (OSError, ValueError):
        return {}


def set_dismissed(project_dir: Path, which: str, by: str | None, away: bool, current: set[str]) -> None:
    """Put ``which`` away, or bring it back. Entries that are no longer in ``current`` are forgotten."""
    with _lock:
        kept = {k: v for k, v in dismissed(project_dir).items() if k in current and k != which}
        if away:
            kept[which] = {"by": by, "at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")}
        path = _file(project_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f".{path.name}.{os.getpid()}.partial")
        partial.write_text(json.dumps(kept), encoding="utf-8")
        os.replace(partial, path)

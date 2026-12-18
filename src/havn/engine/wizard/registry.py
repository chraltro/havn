"""The registry: what the wizard has learned, shared between workspaces.

``HAVN_REGISTRY_DIR`` points at it, by default ``<project>/.havn/registry``.
On a host with many workspaces the variable points every workspace at one
shared directory, so nothing here may carry a workspace's data or names.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

_append_lock = threading.Lock()
MAX_REQUEST_TEXT = 500


def registry_dir(project_dir: Path) -> Path:
    raw = os.environ.get("HAVN_REGISTRY_DIR", "").strip()
    return Path(raw) if raw else Path(project_dir) / ".havn" / "registry"


def requests_path(project_dir: Path) -> Path:
    return registry_dir(project_dir) / "inbox" / "requests.jsonl"


def append_request(project_dir: Path, kind: str, text: str | None) -> None:
    """One line in ``inbox/requests.jsonl``: what someone asked for that we could not do."""
    from havn.engine.ai.gate import scrub_text

    line = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": kind,
        "text": scrub_text(text or "", [])[:MAX_REQUEST_TEXT],
    }
    path = requests_path(project_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _append_lock, path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")

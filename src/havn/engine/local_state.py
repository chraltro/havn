"""What havn keeps under ``.havn/`` that must stay out of git.

Most of ``.havn/`` is local: copies of warehouse data (Pipeline Rewind
snapshots, branch warehouses, uploaded spreadsheets), and runtime state. The
pull request records in ``.havn/prs/`` are meant to be committed, and so may
the simple view's list of sources and its registry be: they hold no data.
So the entries are listed one by one instead of ignoring the whole directory.

``havn init`` puts the list in the project's ``.gitignore``. A project made
before an entry was added gets it in ``.havn/.gitignore`` when the server
starts; the project's own ``.gitignore`` is the user's file.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger("havn.local_state")

#: Relative to ``.havn/``.
IGNORED = (
    # Warehouses and warehouse data.
    "*.duckdb", "*.duckdb.wal",
    "catalog.ducklake", "catalog.ducklake.wal", "data/",
    "branches/", "pr-build/", "deploy/", "ci-base/",
    "snapshots/", "metadata/",
    "wizard/files/", "wizard/uploads/", "wizard/sessions/", "wizard/checks/", "wizard/removed/",
    # Files kept from an export preview, and pictures of PDF pages.
    "export-previews/",
    # Agent change sets and `havn ask --continue` history.
    "changesets/", "ask/",
    # Lock and pid files.
    "serve.json", "live.json", "scheduler/", "streaming/",
)


def root_gitignore_lines() -> list[str]:
    """The entries as ``havn init`` writes them in the project's ``.gitignore``."""
    # Its own *.duckdb lines cover every directory already.
    return [f".havn/{entry}" for entry in IGNORED if not entry.startswith("*")]


def ensure_ignored(project_dir: Path) -> list[str]:
    """Add what is missing to ``.havn/.gitignore``. Returns the added lines.

    Lines already there stay as they are, and a negated one (``!snapshots/``)
    is respected. A file havn creates ignores itself, so that starting the
    server does not leave an uncommitted file in the project.
    """
    project_dir = Path(project_dir)
    if not (project_dir / "project.yml").is_file():
        return []
    path = project_dir / ".havn" / ".gitignore"
    try:
        existing = path.read_text(encoding="utf-8") if path.exists() else None
        present = {line.strip().lstrip("!").strip("/") for line in (existing or "").splitlines()}
        if present & {"*", "**"}:
            return []
        wanted = IGNORED if existing is not None else (".gitignore", *IGNORED)
        missing = ["/" + e if not e.startswith("*") else e for e in wanted if e.strip("/") not in present]
        if not missing:
            return []
        path.parent.mkdir(parents=True, exist_ok=True)
        head = "# Written by havn: warehouse data and local state.\n"
        if existing:
            head = existing + ("" if existing.endswith("\n") else "\n") + head
        tmp = path.with_name(f".gitignore.{os.getpid()}.tmp")
        tmp.write_text(head + "\n".join(missing) + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    except (OSError, UnicodeDecodeError) as e:
        # A read-only project still has to be served.
        logger.warning("Could not update %s: %s", path, e)
        return []
    return missing

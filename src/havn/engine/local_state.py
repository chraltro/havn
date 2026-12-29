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

from havn.textio import read_project_text

logger = logging.getLogger("havn.local_state")

#: Relative to ``.havn/``.
IGNORED = (
    # Warehouses and warehouse data.
    "*.duckdb", "*.duckdb.wal",
    "catalog.ducklake", "catalog.ducklake.wal", "data/",
    "branches/", "pr-build/", "deploy/", "main/", "ci-base/",
    "snapshots/", "metadata/",
    "wizard/files/", "wizard/uploads/", "wizard/sessions/", "wizard/checks/", "wizard/removed/",
    # Files kept from an export preview, and pictures of PDF pages.
    "export-previews/",
    # Agent change sets and `havn ask --continue` history.
    "changesets/", "ask/",
    # What each person ran and saved on the query page.
    "queries/",
    # Earlier versions of files, kept from each save.
    "versions/",
    # Lock and pid files.
    "serve.json", "serve.key", "live.json", "scheduler/", "streaming/",
)


def root_gitignore_lines() -> list[str]:
    """The entries as ``havn init`` writes them in the project's ``.gitignore``."""
    # Its own *.duckdb lines cover every directory already.
    return [f".havn/{entry}" for entry in IGNORED if not entry.startswith("*")]


def gitignore_lines() -> list[str]:
    """Everything a project's ``.gitignore`` has to hold: secrets, warehouses and local state."""
    return [
        # Every environment's warehouse (warehouse.duckdb, prod.duckdb, ...).
        "*.duckdb", "*.duckdb.wal",
        "__pycache__/", "*.pyc", ".venv/", ".env", ".havn-env", "output/", "_snapshots/",
        *root_gitignore_lines(),
        # Installed package sources are reproducible from havn_packages.lock,
        # which IS committed. Only the checkout is ignored.
        "havn_packages/",
    ]


def complete_gitignore(project_dir: Path) -> int:
    """Write the project's ``.gitignore``, or add the lines it lacks. Returns how many were added to one there.

    An existing one without ``.env`` or ``*.duckdb`` would let secrets and the
    warehouse be committed.
    """
    path = Path(project_dir) / ".gitignore"
    lines = gitignore_lines()
    if not path.exists():
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return 0
    text = read_project_text(path)
    present = {line.strip() for line in text.splitlines()}
    missing = [line for line in lines if line not in present]
    if missing:
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(("\n" if text and not text.endswith("\n") else "") + "# Added by havn\n" + "\n".join(missing) + "\n")
    return len(missing)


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

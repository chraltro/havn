"""The code that a run which starts by itself is made from.

On a server with sign-in there is one warehouse for every branch, and the
project's folder stands on whatever branch somebody checked out last. A job, a
stream or a live model that starts by itself would then write a branch nobody
has reviewed into the tables everybody reads. So while the folder stands on
another branch than main, those runs use main as it is committed, checked out
beside the project in ``.havn/main/<commit>``. On main they use the folder as
it is, and say how many files in it were not committed.

``scheduler.branch`` in project.yml chooses otherwise: ``folder`` always uses
the folder, and a branch name uses that branch in place of main.

Only the code comes from there. What is not in git (``.env``, ``.havn``, files
to load) is linked in from the project, and a script still runs with the
server's working directory, so ``data/orders.csv`` is the project's own file.
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from havn.engine.git import project_prefix, run_git

logger = logging.getLogger("havn.scheduler")

FOLDER = "folder"
_ROOT = (".havn", "main")
#: Folders where a file git does not know is somebody's unfinished work and not data.
_CODE = ("transform", "ingest", "export", "macros", "orchestration", "tests", "seeds", "contracts", "metrics", "simple")
_NOT_LINKED = {"main", "deploy", "pr-build", "ci-base"}
_KEEP_S = 24 * 3600.0
#: How long the links in a checkout are taken as complete.
_LINKS_S = 20.0
_lock = threading.Lock()


class NoMainCode(RuntimeError):
    """The main branch cannot be checked out beside the project."""


@dataclass(frozen=True)
class Code:
    """Where to read the project from. ``commit`` is None for the folder as it is."""

    path: Path
    home: Path
    branch: str | None = None
    commit: str | None = None
    #: The branch the folder stands on, when it is not the one that is run.
    beside: str | None = None
    warehouse: Any = field(default=None, compare=False)

    @property
    def from_main(self) -> bool:
        return self.commit is not None

    def said(self) -> str | None:
        """What the run says about its code, or None when there is nothing to know."""
        if self.commit:
            return f"{self.branch} as committed ({self.commit[:7]}), since the project's folder is on {self.beside}"
        changed = uncommitted(self.home)
        if not changed:
            return None
        files = "1 file that is" if changed == 1 else f"{changed} files that are"
        return f"the project's folder, with {files} not committed"

    def config(self) -> Any:
        """The project's settings from this code, for the warehouse the host has."""
        from havn.config import load_project

        host = self.warehouse
        if not self.commit:
            return host if host is not None else load_project(self.home)
        config = load_project(self.path, env=getattr(host, "active_environment", None), use_branches=False)
        if host is not None:
            config.database = host.database
        return config


def home_of(project_dir: Path) -> Path:
    """The project a checkout under ``.havn/main`` belongs to, and any other folder itself."""
    parts = Path(project_dir).parts
    for i in range(len(parts) - 2, 0, -1):
        if parts[i:i + 2] == _ROOT:
            return Path(*parts[:i])
    return Path(project_dir)


def uncommitted(project_dir: Path) -> int | None:
    """How many files with code are changed or new since the last commit, or None outside git."""
    found = run_git(project_dir, "status", "--porcelain", "--untracked-files=all", "--", *_CODE, "project.yml",
                    here=True)
    return len(found.stdout.splitlines()) if found.returncode == 0 else None


def code_for(project_dir: Path, config: Any, *, sign_in: bool) -> Code:
    """What a run that starts by itself reads.

    Raises:
        NoMainCode: it should be the main branch, and that cannot be checked out.
    """
    from havn.engine.branches.origin import commit_of

    home = Path(project_dir)
    folder = Code(home, home, warehouse=config)
    wanted = config.scheduler.branch or ("" if sign_in else FOLDER)
    state = config.branch
    if wanted == FOLDER or state.active or not state.in_repo or state.detached or not state.git_branch:
        return folder
    names = [wanted] if wanted else state.main_branches
    if state.git_branch in names:
        return folder
    branch, commit = next(((n, c) for n in names if (c := commit_of(home, n))), (None, None))
    if commit is None:
        if wanted:
            raise NoMainCode(f"scheduler.branch in project.yml is '{wanted}', and git has no such branch")
        return folder
    return Code(_checkout(home, branch, commit), home, branch, commit, beside=state.git_branch, warehouse=config)


def _checkout(home: Path, branch: str, commit: str) -> Path:
    """``commit`` beside the project, made the first time it is asked for."""
    top = home.joinpath(*_ROOT)
    root, ready = top / commit[:12], top / f"{commit[:12]}.ready"
    with _lock:
        path = root / project_prefix(home)
        if not (ready.exists() and path.is_dir()):
            _remove(home, root)
            top.mkdir(parents=True, exist_ok=True)
            made = run_git(home, "worktree", "add", "--detach", "--force", str(root), commit, timeout=60)
            if made.returncode != 0:
                raise NoMainCode(f"{branch} could not be checked out beside the project: "
                                 f"{made.stderr.strip() or made.stdout.strip()}")
            if not (path / "project.yml").is_file():
                _remove(home, root)
                raise NoMainCode(f"{branch} does not have this project. Commit project.yml there, "
                                 "or set scheduler.branch in project.yml")
            ready.touch()
            os.utime(ready, (0, 0))
        if time.time() - ready.stat().st_mtime > _LINKS_S:
            _link_what_git_lacks(home, path)
            os.utime(ready)
        for old in top.glob("*.ready"):
            if old != ready and time.time() - old.stat().st_mtime > _KEEP_S:
                _remove(home, old.with_suffix(""))
        return path


def _remove(home: Path, root: Path) -> None:
    from havn.engine.git import worktree_cleanup

    if root.exists():
        # Links first: nothing may follow one into the project.
        for folder in (root / project_prefix(home), root / project_prefix(home) / ".havn"):
            for entry in folder.iterdir() if folder.is_dir() else ():
                _unlink(entry)
        worktree_cleanup(home, root)
    root.with_name(root.name + ".ready").unlink(missing_ok=True)


def _unlink(entry: Path) -> None:
    if entry.is_symlink():
        entry.unlink()
    elif os.name == "nt" and entry.is_dir() and os.path.realpath(entry) != os.path.abspath(entry):
        os.rmdir(entry)     # a junction


def _link_what_git_lacks(home: Path, path: Path) -> None:
    names = {".env", ".havn-env"}
    for ignored in (True, False):
        listed = run_git(home, "ls-files", "-z", "--others", "--directory", "--exclude-standard",
                          *(["--ignored"] if ignored else []), "--", ".", here=True)
        for name in listed.stdout.split("\0"):
            top = name.rstrip("/")
            if not top or top.endswith((".duckdb", ".duckdb.wal", "__pycache__", ".pyc")) or top.split("/")[0] == ".havn":
                continue
            if ignored or top.split("/")[0] not in _CODE:
                names.add(top)
    havn = home / ".havn"
    if havn.is_dir():
        names |= {f".havn/{e.name}" for e in havn.iterdir() if e.name not in _NOT_LINKED}
    for name in sorted(names):
        source, target = home / name, path / name
        if not source.exists() or os.path.lexists(target) or not target.parent.is_dir() and not name.startswith(".havn/"):
            continue
        target.parent.mkdir(exist_ok=True)
        try:
            _link(source, target)
        except OSError as e:
            logger.warning("%s is not in the checkout of the main branch: %s", name, e)


def _link(source: Path, target: Path) -> None:
    try:
        target.symlink_to(source, target_is_directory=source.is_dir())
    except OSError:
        if os.name != "nt":
            raise
        # Links need a right that few accounts on Windows have.
        if source.is_dir():
            import _winapi

            _winapi.CreateJunction(str(source), str(target))
        else:
            shutil.copy2(source, target)

"""Listing branch warehouses, and removing the ones no branch uses."""

from __future__ import annotations

import datetime
import os
import re
from pathlib import Path
from typing import Any

from .git_head import detect_main_branches, read_git_head
from .paths import (
    BranchError,
    _abs,
    _protected_paths,
    _read_record,
    _record_path,
    branch_slug,
)


# ---------------------------------------------------------------------------
# List / remove / clean
# ---------------------------------------------------------------------------


def _template(config: Any) -> str:
    return (config.branches.path or ".havn/branches/{branch}.duckdb").replace("\\", "/")


def _template_regex(template: str) -> re.Pattern:
    escaped = re.escape(template).replace(re.escape("{branch}"), r"(?P<slug>[^/]+)")
    return re.compile(rf"^{escaped}$", re.IGNORECASE if os.name == "nt" else 0)


def _git_branches(project_dir: Path) -> tuple[set[str], set[str], bool]:
    """``(local branches, branches merged into a main branch, ok)``."""
    from havn.engine.git import _run_git, is_git_repo

    if not is_git_repo(project_dir):
        return set(), set(), False
    res = _run_git(project_dir, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    if res.returncode != 0:
        return set(), set(), False
    local = {line.strip() for line in res.stdout.splitlines() if line.strip()}
    merged: set[str] = set()
    head = read_git_head(project_dir)
    for main in detect_main_branches(head):
        if main not in local:
            continue
        m = _run_git(project_dir, "branch", "--merged", main, "--format=%(refname:short)")
        if m.returncode == 0:
            merged |= {line.strip() for line in m.stdout.splitlines() if line.strip()}
    return local, merged, True


def list_branch_warehouses(config: Any) -> list[dict]:
    """Every branch warehouse on disk, with the git state of its branch.

    ``git`` is ``"current"``, ``"exists"``, ``"merged"`` (merged into the main
    branch), ``"gone"`` (no such local branch any more) or ``"unknown"`` (not
    a git repository, or a file whose branch cannot be named).
    """
    project_dir = Path(config.project_dir)
    template = _template(config)
    pattern = _template_regex(template)
    glob = template.replace("{branch}", "*")
    tpl_path = Path(glob)
    if tpl_path.is_absolute():
        root = Path(tpl_path.anchor)
        candidates = root.glob(str(tpl_path.relative_to(root)).replace("\\", "/"))
    else:
        root = project_dir
        candidates = project_dir.glob(glob)

    local, merged, ok = _git_branches(project_dir)
    slug_to_branch = {branch_slug(b): b for b in local}
    main = set(config.branch.main_branches or [])
    current = config.branch.slug if config.branch.active else None

    out = []
    for path in sorted(candidates):
        if not path.is_file():
            continue
        try:
            rel = path.relative_to(root).as_posix() if not tpl_path.is_absolute() else path.as_posix()
        except ValueError:
            continue
        match = pattern.match(rel if not tpl_path.is_absolute() else path.as_posix())
        if not match:
            continue
        slug = match.group("slug")
        record = _read_record(path)
        name = record.get("branch") or slug_to_branch.get(slug)
        if slug == current:
            git = "current"
        elif not ok or not name:
            git = "unknown"
        elif name not in local:
            git = "gone"
        elif name in merged and name not in main:
            git = "merged"
        else:
            git = "exists"
        stat = path.stat()
        out.append({
            "slug": slug,
            "branch": name,
            "path": rel,
            "size_bytes": stat.st_size,
            "modified_at": datetime.datetime.fromtimestamp(
                stat.st_mtime, datetime.timezone.utc
            ).isoformat(timespec="seconds"),
            "created_at": record.get("created_at"),
            "git": git,
            "current": slug == current,
        })
    return out


def remove_branch_warehouse(config: Any, path: Path | str) -> None:
    """Delete one branch warehouse (with its WAL and record).

    Refuses anything that is not a branch warehouse by the configured
    template, and anything that is the base or an environment's warehouse,
    whatever the template says. Raises OSError when the file is in use (an
    open ``havn serve`` on Windows).
    """
    project_dir = Path(config.project_dir)
    target = _abs(project_dir, path).resolve()
    if target in _protected_paths(config):
        raise BranchError(f"Refusing to delete {target}: it is not a branch warehouse")
    template = _template(config)
    pattern = _template_regex(template)
    try:
        rel = target.relative_to(project_dir.resolve()).as_posix()
    except ValueError:
        rel = target.as_posix()
    if not pattern.match(rel) and not pattern.match(target.as_posix()):
        raise BranchError(f"Refusing to delete {target}: it does not match branches.path ({template})")
    for p in (target, Path(str(target) + ".wal")):
        if p.exists():
            p.unlink()
    record = _record_path(target)
    if record.exists():
        record.unlink()


def clean_branches(config: Any, *, dry_run: bool = False, include_unknown: bool = False) -> dict:
    """Delete branch warehouses whose branch was merged or deleted.

    The current branch's warehouse is never removed. ``include_unknown`` also
    removes files whose branch cannot be named.
    """
    removed, kept, errors = [], [], {}
    for entry in list_branch_warehouses(config):
        doomed = entry["git"] in ("merged", "gone") or (include_unknown and entry["git"] == "unknown")
        if entry["current"] or not doomed:
            kept.append(entry)
            continue
        if dry_run:
            removed.append(entry)
            continue
        try:
            remove_branch_warehouse(config, entry["path"])
            removed.append(entry)
        except (OSError, BranchError) as e:
            errors[entry["path"]] = str(e)
    return {"removed": removed, "kept": kept, "errors": errors, "dry_run": dry_run}

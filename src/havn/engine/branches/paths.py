"""Which warehouse a branch uses: names, locations, and the record kept beside it."""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import Any

from havn.textio import read_project_text

from .git_head import GitHead, detect_main_branches, read_git_head

logger = logging.getLogger("havn.branches")


ENV_VAR = "HAVN_BRANCH"


class BranchError(Exception):
    """A branch operation cannot run, with a message saying why."""


# ---------------------------------------------------------------------------
# Names and paths
# ---------------------------------------------------------------------------

_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
_PLAIN_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,59}$")


def branch_slug(name: str) -> str:
    """A filename-safe, collision-resistant form of a git branch name.

    A plain lowercase name (``fix-orders``) is used as it is. Anything else --
    slashes, uppercase, dots, a Windows device name, more than 60 characters --
    is flattened to ``[a-z0-9_-]`` and gets 8 hex characters of the full
    name's hash, so ``feature/x`` and ``feature-x`` (or ``Fix`` and ``fix`` on
    a case-insensitive filesystem) never share a warehouse.
    """
    name = (name or "").strip()
    if _PLAIN_SLUG.match(name) and name not in _WINDOWS_RESERVED:
        return name
    flat = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-_")[:48] or "branch"
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:8]
    return f"{flat}-{digest}"


def absolute(project_dir: Path, path: str | Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else Path(project_dir) / p


def _base_location(
    base: str | None,
    environments: dict[str, Any],
    db_raw: dict[str, Any],
) -> tuple[str, str]:
    """``(label, path)`` of the base warehouse as project.yml has it."""
    top = (db_raw or {}).get("path") or "warehouse.duckdb"
    if base:
        env_cfg = environments.get(base)
        env_db = (getattr(env_cfg, "database", None) or {}) if env_cfg is not None else {}
        return base, str(env_db.get("path") or top)
    return "base", str(top)


def resolve_branch(
    project_dir: Path,
    branches: Any,
    *,
    environments: dict[str, Any],
    db_raw: dict[str, Any],
    backend: str = "duckdb",
    env_source: str = "none",
    active_env: str | None = None,
    forced_branch: str | None = None,
    base_override: str | None = None,
    use_branches: bool = True,
    git_head: GitHead | None = None,
):
    """Decide whether this config load uses a branch warehouse.

    Returns a :class:`havn.config.BranchState`. ``load_project`` is the only
    caller that acts on it, so the CLI, the server and the scheduler agree.

    Order, first match wins:

    1. ``use_branches=False`` (``havn deploy``): never a branch warehouse.
    2. ``forced_branch`` (a command's ``--name``) or ``HAVN_BRANCH``: that
       branch, whatever is checked out and whatever ``.havn-env`` says.
    3. Branches not enabled: off.
    4. ``--env`` or ``.havn-env``: the environment asked for.
    5. No repository, or a detached HEAD: off.
    6. One of the main branches: off.
    7. Otherwise the checked-out branch.
    """
    from havn.config import BranchState

    base_label, base_path = _base_location(branches.base, environments, db_raw)
    if base_override:
        base_label, base_path = "base", str(base_override)
    head = git_head if git_head is not None else read_git_head(project_dir)
    main = list(branches.main or []) or detect_main_branches(head)

    state = BranchState(
        in_repo=head.in_repo,
        detached=head.detached,
        git_branch=head.branch,
        main_branches=main,
        base=None if base_override else branches.base,
        base_label=base_label,
        base_path=base_path,
        base_overridden=bool(base_override),
        source="git" if head.in_repo else "none",
    )

    def off(reason: str):
        state.reason = reason
        return state

    if not use_branches:
        return off(
            "branch warehouses are off here (havn deploy and havn serve --auth "
            "always use the base resolution)"
        )

    forced = forced_branch
    source = "--branch"
    if not forced:
        env_value = (os.environ.get(ENV_VAR) or "").strip()
        if env_value:
            forced, source = env_value, ENV_VAR

    if not branches.enabled and not forced:
        return off("branches are not enabled (set branches.enabled: true in project.yml)")
    if backend != "duckdb":
        return off(
            f"branch warehouses need the duckdb backend; this project uses {backend}"
        )

    if forced:
        name = forced
        state.git_branch = forced
        state.source = source
    else:
        if env_source in ("--env", ".havn-env"):
            return off(
                f"environment '{active_env}' was chosen explicitly ({env_source}); "
                "explicit environments win over branch warehouses"
                + (". Run `havn env reset` to follow git branches." if env_source == ".havn-env" else "")
            )
        if not head.in_repo:
            return off("not a git repository")
        if head.detached or not head.branch:
            return off("detached HEAD: no branch is checked out")
        name = head.branch

    if name in main:
        return off(f"'{name}' is a main branch; it uses the base warehouse resolution")

    slug = branch_slug(name)
    template = branches.path or ".havn/branches/{branch}.duckdb"
    path = template.replace("{branch}", slug)
    if absolute(project_dir, path).resolve() == absolute(project_dir, base_path).resolve():
        raise ValueError(
            f"branches.path resolves to the base warehouse ({base_path}) for branch "
            f"'{name}'; a branch must never write to its base"
        )
    state.active = True
    state.slug = slug
    state.path = path
    state.reason = f"on branch '{name}'"
    return state


def branch_warehouse_path(config: Any) -> Path | None:
    """Absolute path of the active branch warehouse, or None when off."""
    state = getattr(config, "branch", None)
    if state is None or not state.active or not state.path:
        return None
    return absolute(config.project_dir, state.path)


def base_warehouse_path(config: Any) -> Path:
    """Absolute path of the base warehouse a branch defers to."""
    state = config.branch
    if state.base_path:
        return absolute(config.project_dir, state.base_path)
    label, path = _base_location(
        config.branches.base, config.environments, (getattr(config, "_raw", {}) or {}).get("database", {})
    )
    return absolute(config.project_dir, path)


def protected_paths(config: Any) -> set[Path]:
    """Warehouses no branch operation may ever delete."""
    raw_db = (getattr(config, "_raw", {}) or {}).get("database", {}) or {}
    out = {absolute(config.project_dir, raw_db.get("path") or "warehouse.duckdb").resolve()}
    for env_cfg in (config.environments or {}).values():
        p = (env_cfg.database or {}).get("path")
        if p:
            out.add(absolute(config.project_dir, p).resolve())
    try:
        out.add(base_warehouse_path(config).resolve())
    except Exception:
        pass
    return out


def record_path(warehouse: Path) -> Path:
    return warehouse.with_suffix(".branch.json")


def write_branch_record(config: Any) -> None:
    """Note which git branch a branch warehouse belongs to, beside the file.

    The filename is a slug and slugs are lossy (``feature/x`` is
    ``feature-x-1a2b3c4d``), so ``havn branch list`` and ``clean`` read the
    real name from here. Written once, when the warehouse is first opened.
    Never raises: a missing record only costs ``list`` the pretty name.
    """
    path = branch_warehouse_path(config)
    if path is None:
        return
    record = record_path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if record.exists():
            return
        state = config.branch
        record.write_text(json.dumps({
            "branch": state.git_branch,
            "slug": state.slug,
            "base": state.base,
            "base_path": state.base_path,
            "created_at": now_utc(),
        }, indent=2) + "\n", encoding="utf-8")
    except OSError as e:
        logger.debug("Could not write the branch record %s: %s", record, e)


def read_record(warehouse: Path) -> dict:
    record = record_path(warehouse)
    try:
        return json.loads(read_project_text(record)) or {}
    except (OSError, ValueError):
        return {}


def now_utc() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# The base, attached read-only
# ---------------------------------------------------------------------------


def require_active(config: Any) -> None:
    state = getattr(config, "branch", None)
    if state is None or not state.active:
        reason = state.reason if state is not None else "branches are not configured"
        raise BranchError(f"Not on a branch warehouse: {reason}.")


def require_base(config: Any) -> Path:
    """The base warehouse path, or a BranchError saying how to get one."""
    path = base_warehouse_path(config)
    if not path.exists():
        state = config.branch
        how = (
            f"Build it first (`havn transform --env {state.base}`)"
            if state.base else "Build it on the main branch first (`havn transform`)"
        )
        raise BranchError(
            f"The base warehouse '{state.base_label}' does not exist at {path}. "
            f"{how}, or pass --base PATH to use a copy (the CI artifact, a backup)."
        )
    return path

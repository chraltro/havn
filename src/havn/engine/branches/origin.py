"""Which code the tables in a warehouse were built from.

Without a warehouse for each branch, every branch builds into the same one, so
its tables can come from work nobody has reviewed. Here the build state is held
against the models of another commit, usually the tip of the main branch.
"""

from __future__ import annotations

import io
import logging
import tempfile
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import Any

import duckdb

from havn.clock import stamp
from havn.engine.git import run_git
from havn.engine.packages import package_roots
from havn.engine.run_origin import origins

logger = logging.getLogger("havn.branches")

# The models of a commit never change, so they are read once.
_at_commit: OrderedDict[tuple[str, str], dict[str, str]] = OrderedDict()
_KEEP_COMMITS = 20
_CODE = ("transform", "macros")


def commit_of(project_dir: Path, ref: str) -> str | None:
    found = run_git(project_dir, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    return found.stdout.strip() or None if found.returncode == 0 else None


def models_at(project_dir: Path, ref: str) -> dict[str, str]:
    """``{model: content hash}`` for the project's own models at ``ref``.

    Raises:
        ValueError: ``ref`` is unknown, or its models cannot be read.
    """
    from havn.engine.transform.discovery import apply_macro_hashes, discover_models

    commit = commit_of(project_dir, ref)
    if commit is None:
        raise ValueError(f"git does not know '{ref}'")
    key = (str(Path(project_dir).resolve()), commit)
    if key in _at_commit:
        _at_commit.move_to_end(key)
        return _at_commit[key]
    with tempfile.TemporaryDirectory(prefix="havn-ref-") as folder:
        root = Path(folder)
        names = [d for d in _CODE if run_git(project_dir, "ls-tree", commit, "--", d).stdout.strip()]
        if names:
            packed = root / "code.zip"
            made = run_git(project_dir, "archive", "--format=zip", f"--output={packed}", commit, "--", *names,
                           timeout=60)
            if made.returncode != 0:
                raise ValueError(made.stderr.strip() or f"git could not read '{ref}'")
            with zipfile.ZipFile(io.BytesIO(packed.read_bytes())) as z:
                z.extractall(root)
        models = discover_models(root / "transform")
        apply_macro_hashes(models, [root / "macros"])
        found = {m.full_name.lower(): m.content_hash for m in models}
    _at_commit[key] = found
    while len(_at_commit) > _KEEP_COMMITS:
        _at_commit.popitem(last=False)
    return found


def built_unlike(conn: duckdb.DuckDBPyConnection, project_dir: Path, ref: str) -> dict[str, list[str]]:
    """How the models built in ``conn`` differ from the models at ``ref``.

    ``changed``: built from other code. ``extra``: built, and unknown at
    ``ref``. ``missing``: at ``ref``, and not built.
    """
    wanted = models_at(project_dir, ref)
    built = {
        name.lower(): digest
        for name, digest, kind in conn.execute(
            "SELECT model_path, content_hash, materialized_as FROM _havn.model_state"
        ).fetchall()
        if kind != "seed" and name.lower() not in _package_models(project_dir)
    }
    exists = {
        f"{s}.{n}".lower()
        for s, n in conn.execute(
            "SELECT table_schema, table_name FROM information_schema.tables WHERE table_catalog = current_database()"
        ).fetchall()
    }
    return {
        "changed": sorted(n for n, digest in built.items() if n in wanted and n in exists and wanted[n] != digest),
        "extra": sorted(n for n in built if n not in wanted and n in exists),
        "missing": sorted(n for n in wanted if n not in built or n not in exists),
    }


def _package_models(project_dir: Path) -> set[str]:
    """Models of installed packages: never in the project's git, so no commit can be compared with them."""
    from havn.engine.transform.discovery import add_package_models

    try:
        roots = package_roots(project_dir)
        return {m.full_name.lower() for m in add_package_models(None, [], roots)} if roots else set()
    except Exception:
        logger.debug("package models could not be read", exc_info=True)
        return set()


def numbers_from(config: Any, conn: duckdb.DuckDBPyConnection | None = None) -> dict:
    """Which branch the numbers in the warehouse come from.

    ``shared`` says that the checked-out branch builds into the same warehouse
    as the main branch. ``undecided`` that project.yml does not say whether
    each branch should have its own. ``unlike`` lists the models in the
    warehouse that the main branch would have built otherwise, or None when
    that cannot be told, and ``unlike_built`` who built each of them last.
    """
    state = config.branch
    project_dir = Path(config.project_dir)
    raw = (getattr(config, "_raw", {}) or {}).get("branches")
    main = next((m for m in state.main_branches if commit_of(project_dir, m)), None) if state.in_repo else None
    out: dict[str, Any] = {
        "in_repo": state.in_repo,
        "branch": state.git_branch,
        "main": main,
        "shared": bool(state.in_repo and not state.active and main and state.git_branch != main),
        "undecided": bool(
            state.in_repo and config.database.backend == "duckdb"
            and not (isinstance(raw, bool) or (isinstance(raw, dict) and "enabled" in raw))
        ),
        "ahead": None, "behind": None, "uncommitted": None, "unlike": None, "unlike_built": [],
    }
    if not main:
        return out
    count = run_git(project_dir, "rev-list", "--left-right", "--count", f"{main}...HEAD")
    if count.returncode == 0 and len(count.stdout.split()) == 2:
        out["behind"], out["ahead"] = (int(n) for n in count.stdout.split())
    changed = run_git(project_dir, "status", "--porcelain", "--untracked-files=all", "--", "transform", "macros",
                      "ingest", "orchestration", here=True)
    out["uncommitted"] = len(changed.stdout.splitlines()) if changed.returncode == 0 else None
    if conn is not None and not state.active:
        try:
            unlike = built_unlike(conn, project_dir, main)
            out["unlike"] = sorted(unlike["changed"] + unlike["extra"])
            out["unlike_built"] = who_built(conn, project_dir, main, out["unlike"]) if out["unlike"] else []
        except (duckdb.Error, ValueError) as e:
            logger.debug("tables could not be compared with %s: %s", main, e)
    return out


def who_built(conn: duckdb.DuckDBPyConnection, project_dir: Path, ref: str, names: list[str]) -> list[dict]:
    """The last build of each table that is not what ``ref`` gives: ``{name, known, by, run, at}``.

    ``known`` says that ``ref`` has a model of that name, built from other code.
    """
    wanted = models_at(project_dir, ref)
    last = {name.lower(): (run, at) for name, run, at in conn.execute(
        "SELECT target, arg_max(pipeline_run_id, started_at), max(started_at) FROM _havn.run_log "
        "WHERE status = 'success' AND lower(target) IN (SELECT unnest(?)) GROUP BY target", [names]).fetchall()}
    runs = origins(conn, [run for run, _ in last.values() if run])
    out = []
    for name in names:
        run, at = last.get(name, (None, None))
        about = runs.get(run) or {}
        out.append({"name": name, "known": name in wanted, "by": about.get("started_by"), "run": about.get("name"),
                    "at": stamp(at) if at else None})
    return out


def on_its_own(config: Any, *, unless_said: bool = False) -> Any:
    """``config`` with the checked-out branch's own warehouse, where the branch should have one.

    That is where project.yml has ``branches.enabled: true``, and with
    ``unless_said`` also where it says nothing. Otherwise ``config`` as it is.
    """
    from havn.config import load_project

    info = numbers_from(config)
    wanted = config.branches.enabled or (unless_said and info["undecided"])
    if not (info["shared"] and info["branch"] and wanted) or config.active_environment:
        return config
    own = load_project(Path(config.project_dir), branch=info["branch"])
    return own if own.branch.active else config


def shared_sentence(info: dict, warehouse: str) -> str | None:
    """What somebody on a branch that shares the warehouse should know, or None."""
    if not info.get("shared"):
        return None
    where = f"On branch {info['branch']}" if info.get("branch") else "On no branch"
    return f"{where}. It builds into {warehouse}, which {info['main']} and every other branch use too."


def choose(project_dir: Path, enabled: bool) -> None:
    """Write whether each branch gets a warehouse of its own in project.yml."""
    from havn.yamlio import edit_yaml, ensure_map, set_value

    with edit_yaml(Path(project_dir) / "project.yml") as doc:
        if not isinstance(doc.get("branches"), dict):
            set_value(doc, "branches", {"enabled": enabled})
        else:
            set_value(ensure_map(doc, "branches"), "enabled", enabled)

"""What a branch changed, which of its models are stale, and building them."""

from __future__ import annotations

import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

import duckdb

from havn.clock import stamp
from havn.engine.selectors import select_models
from havn.engine.utils import quote_path, validate_identifier

from .paths import (
    BranchError,
    base_warehouse_path,
    branch_warehouse_path,
    require_active,
    require_base,
)

logger = logging.getLogger("havn.branches")


@contextmanager
def base_attached(conn, config: Any, *, snapshot: bool = False) -> Iterator[str]:
    """Attach the base read-only on ``conn`` for the block; yields its alias.

    Shares the refcounted attach of :func:`havn.engine.defer.defer_attachment`
    (same alias, derived from the path), so it nests with a transform run's own
    defer session instead of detaching the base out from under it. ``snapshot``
    reads a copy, for when something holds the base open.
    """
    from havn.engine.defer import alias_for_path, defer_attachment, readable_target

    with readable_target(require_base(config), project_dir=config.project_dir, snapshot=snapshot) as found:
        alias = alias_for_path(found.path)
        with defer_attachment(conn, found.path, alias=alias):
            yield alias


def _catalog_has(conn, catalog: str, schema: str, table: str) -> bool:
    row = conn.execute(
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE lower(table_catalog) = lower(?) AND table_schema = ? AND table_name = ?",
        [catalog, schema, table],
    ).fetchone()
    return bool(row and row[0])


def state_of_model(conn, catalog: str | None = None) -> dict[str, dict]:
    """``{model: {built_at, row_count, materialized_as}}`` from one catalog."""
    prefix = f"{catalog}." if catalog else ""
    try:
        if catalog and not _catalog_has(conn, catalog, "_havn", "model_state"):
            return {}
        rows = conn.execute(
            f"SELECT model_path, last_run_at, row_count, materialized_as "
            f"FROM {prefix}_havn.model_state"
        ).fetchall()
    except Exception as e:
        logger.debug("model_state unreadable (%s): %s", catalog or "local", e)
        return {}
    return {
        str(r[0]).lower(): {"built_at": r[1], "row_count": r[2], "materialized_as": r[3]}
        for r in rows
    }


def _last_source_load(conn, catalog: str) -> Any:
    from havn.engine.transform.discovery import SOURCE_LOAD_RUN_TYPES

    try:
        if not _catalog_has(conn, catalog, "_havn", "run_log"):
            return None
        placeholders = ", ".join("?" for _ in SOURCE_LOAD_RUN_TYPES)
        row = conn.execute(
            f"SELECT max(coalesce(finished_at, started_at)) FROM {catalog}._havn.run_log "
            f"WHERE status = 'success' AND run_type IN ({placeholders})",
            list(SOURCE_LOAD_RUN_TYPES),
        ).fetchone()
        return row[0] if row else None
    except Exception as e:
        logger.debug("run_log unreadable in %s: %s", catalog, e)
        return None


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------


def plan_branch(conn, config: Any, alias: str, models: list | None = None) -> list[str]:
    """Models that differ from what the base last built, plus downstream.

    ``state:modified+`` evaluated against the *base* warehouse's
    ``_havn.model_state``, through a cursor whose default catalog is the
    attached base. A base that has never been built has no build state, and
    then every model counts as modified. Returned in DAG order.
    """
    from havn.engine.transform import build_dag, discover_all_models

    if models is None:
        models = discover_all_models(config.project_dir, config)
    if not models:
        return []
    ordered = [m.full_name for m in build_dag(models)]
    cur = conn.cursor()
    try:
        cur.execute(f"USE {alias}")
        selection = select_models(
            ["state:modified+"], models, conn=cur, project_dir=config.project_dir,
        )
    finally:
        cur.close()
    chosen = set(selection.selected)
    return [name for name in ordered if name in chosen]


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------


def branch_summary(config: Any) -> dict:
    """Resolution facts only: no database is opened. Cheap enough to poll."""
    state = config.branch
    warehouse = branch_warehouse_path(config)
    try:
        base_path = base_warehouse_path(config)
    except Exception:
        base_path = None
    return {
        "enabled": bool(config.branches.enabled),
        "active": bool(state.active),
        "reason": state.reason,
        "branch": state.git_branch,
        "detached": state.detached,
        "in_repo": state.in_repo,
        # On a branch of its own, and building into the warehouse of every branch.
        "shared": bool(state.in_repo and not state.active and state.git_branch not in state.main_branches),
        "source": state.source,
        "main_branches": list(state.main_branches),
        "slug": state.slug,
        "warehouse": {
            "path": state.path,
            "exists": bool(warehouse and warehouse.exists()),
            "size_bytes": warehouse.stat().st_size if warehouse and warehouse.exists() else 0,
        } if state.active else None,
        "base": {
            "name": state.base,
            "label": state.base_label,
            "path": state.base_path,
            "exists": bool(base_path and base_path.exists()),
        },
    }


def branch_status(conn, config: Any) -> dict:
    """What the branch warehouse holds, what it defers, and what is stale.

    ``conn`` is a connection whose current database is the branch warehouse
    (read-only is fine), or any empty connection when the warehouse does not
    exist yet. The base is attached read-only for the duration of the call.
    """
    from havn.engine.defer import DeferError, catalog_objects, target_lockable
    from havn.engine.transform import discover_all_models

    out = branch_summary(config)
    if not config.branch.active:
        return out

    models = discover_all_models(config.project_dir, config)
    by_name = {m.full_name: m for m in models}
    local_catalog = catalog_objects(conn)
    local_state = {k: v for k, v in state_of_model(conn).items() if k in by_name}
    materialized = sorted(
        n for n in local_state
        if n in local_catalog or local_state[n].get("materialized_as") == "ephemeral"
    )

    base_info = out["base"]
    plan: list[str] | None = None
    stale: dict[str, list[str]] = {}
    base_built_at = None
    if base_info["exists"]:
        ok, why = target_lockable(base_warehouse_path(config))
        base_info["readable"] = ok
        base_info["reason"] = why
        try:
            with base_attached(conn, config) as alias:
                plan = plan_branch(conn, config, alias, models)
                base_state = state_of_model(conn, alias)
                base_built_at = max(
                    (v["built_at"] for v in base_state.values() if v.get("built_at")),
                    default=None,
                )
                last_load = _last_source_load(conn, alias)
                stale = _stale_models(
                    materialized, local_state, base_state, by_name, last_load,
                )
                base_info["readable"] = True
                base_info["reason"] = None
        except (DeferError, BranchError) as e:
            base_info["readable"] = False
            base_info["reason"] = str(e)
    else:
        base_info["readable"] = False
        base_info["reason"] = "the base warehouse does not exist"

    plan_set = set(plan or [])
    from havn.engine.transform.discovery import build_dag, compute_upstream_hash, has_changed

    # Planned models whose branch build is missing or behind the branch's SQL.
    needs_build: list[str] = []
    if plan is not None:
        ordered = build_dag(models)
        model_map = {m.full_name: m for m in ordered}
        for m in ordered:
            m.upstream_hash = compute_upstream_hash(m, model_map)
        for name in plan:
            try:
                changed = has_changed(conn, model_map[name])
            except Exception:
                changed = True
            if changed or (name not in local_catalog and by_name[name].materialized != "ephemeral"):
                needs_build.append(name)

    out["models"] = {
        "local": [
            {
                "name": n,
                "built_at": stamp(local_state[n]["built_at"]),
                "row_count": local_state[n].get("row_count"),
                "materialized_as": local_state[n].get("materialized_as"),
                "stale": n in stale,
                "stale_reasons": stale.get(n, []),
            }
            for n in materialized
        ],
        "modified": plan,
        "needs_build": needs_build if plan is not None else None,
        "prunable": sorted(n for n in materialized if plan is not None and n not in plan_set),
        "deferred": sorted(n for n in by_name if n not in set(materialized)),
        "total": len(models),
    }
    out["stale"] = bool(stale)
    out["base"]["built_at"] = stamp(base_built_at)
    out["up_to_date"] = plan is not None and not needs_build and not stale and not out["models"]["prunable"]
    return out


def _stale_models(
    local: list[str],
    local_state: dict[str, dict],
    base_state: dict[str, dict],
    by_name: dict[str, Any],
    last_source_load: Any,
) -> dict[str, list[str]]:
    """Local models the base has moved under since they were built.

    A local model is stale when one of its upstreams that it reads from the
    base -- found by walking ``depends_on`` until a local model stops the walk
    -- was rebuilt in the base after the local model was built, or when it
    reads a raw source and the base loaded new source data after it.
    """
    local_set = set(local)
    out: dict[str, list[str]] = {}
    for name in local:
        built = local_state.get(name, {}).get("built_at")
        if built is None:
            continue
        reasons: list[str] = []
        seen: set[str] = set()
        work = list(getattr(by_name.get(name), "depends_on", None) or [])
        reads_source = False
        while work:
            dep = work.pop().lower()
            if dep in seen:
                continue
            seen.add(dep)
            if dep in local_set:
                continue
            if dep in by_name:
                base_built = base_state.get(dep, {}).get("built_at")
                if base_built is not None and _later(base_built, built):
                    reasons.append(f"{dep} was rebuilt in the base at {base_built}")
                work.extend(getattr(by_name[dep], "depends_on", None) or [])
            else:
                reads_source = True
        if reads_source and last_source_load is not None and _later(last_source_load, built):
            reasons.append(f"the base loaded new source data at {last_source_load}")
        if reasons:
            out[name] = sorted(reasons)
    return out


def _later(a: Any, b: Any) -> bool:
    try:
        return a > b
    except TypeError:
        return str(a) > str(b)


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


def _drop_local(conn, name: str) -> None:
    schema, _, table = name.partition(".")
    validate_identifier(schema, "schema")
    validate_identifier(table, "table")
    row = conn.execute(
        "SELECT table_type FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND table_schema = ? AND table_name = ?",
        [schema, table],
    ).fetchone()
    if row:
        kind = "VIEW" if row[0] == "VIEW" else "TABLE"
        conn.execute(f'DROP {kind} IF EXISTS {quote_path(schema, table)}')
    for meta in ("model_state", "model_columns", "batch_state", "model_blocked"):
        try:
            conn.execute(f"DELETE FROM _havn.{meta} WHERE model_path = ?", [name])
        except duckdb.Error as e:
            logger.debug("prune %s: %s skipped: %s", name, meta, e)


def build_branch(
    conn,
    config: Any,
    *,
    force: bool = False,
    prune: bool = True,
    dry_run: bool = False,
    snapshot: bool = False,
    on_message: Callable[[str], None] | None = None,
) -> dict:
    """Build what the branch changed into the branch warehouse.

    ``conn`` must be a read-write connection to the branch warehouse. The
    plan is ``state:modified+`` against the base; those models are built
    with defer to the base, so every upstream the branch did not touch is
    read from there. With ``prune`` (the default), branch copies of models
    that no longer differ from the base -- a change that was reverted -- are
    dropped first, so they read through to the base again instead of
    shadowing it with old data.

    Returns ``{branch, base, plan, pruned, results, built, failed}``.
    """
    from havn.engine.database import ensure_meta_table
    from havn.engine.defer import DeferSpec, catalog_objects
    from havn.engine.snapshots import rewind_run
    from havn.engine.transform import discover_all_models, run_transform

    require_active(config)
    base_path = require_base(config)
    project_dir = Path(config.project_dir)
    say = on_message or (lambda _m: None)

    if not dry_run:
        ensure_meta_table(conn)
    models = discover_all_models(project_dir, config)
    by_name = {m.full_name for m in models}

    with base_attached(conn, config, snapshot=snapshot) as alias:
        plan = plan_branch(conn, config, alias, models)
        local_state = state_of_model(conn)
        local_catalog = catalog_objects(conn)
        prunable = sorted(
            n for n in local_state
            if n in by_name and n not in set(plan)
            and (n in local_catalog or local_state[n].get("materialized_as") == "ephemeral")
        )
        result: dict[str, Any] = {
            "branch": config.branch.git_branch,
            "base": config.branch.base_label,
            "base_path": str(base_path),
            "plan": plan,
            "pruned": [],
            "results": {},
            "built": [],
            "failed": {},
            "dry_run": dry_run,
        }
        if dry_run:
            result["prunable"] = prunable
            return result

        if prune and prunable:
            for name in prunable:
                _drop_local(conn, name)
            result["pruned"] = prunable
            say(f"pruned {len(prunable)} model(s) that match the base again: {', '.join(prunable)}")

        if not plan:
            say(f"nothing differs from '{config.branch.base_label}'; the branch reads everything from it")
            return result

        say(f"building {len(plan)} model(s) that differ from '{config.branch.base_label}'")
        spec = DeferSpec(
            target=config.branch.base_label,
            path=base_path,
            snapshot=snapshot,
            project_dir=project_dir,
        )
        with rewind_run(project_dir, config.rewind, "branch") as rewind:
            results = run_transform(
                conn, project_dir / "transform", targets=plan, force=force,
                project_dir=project_dir, db_config=config.database, defer=spec,
                rewind_config=rewind.config, run_id=rewind.run_id,
                assertion_alerts=False,
            ) or {}
            rewind.results.update(results)

    from havn.engine.deploy import OK_STATUSES

    result["results"] = {n: results.get(n) for n in plan}
    result["built"] = [n for n, s in result["results"].items() if s == "built"]
    result["failed"] = {
        n: s for n, s in result["results"].items() if s not in OK_STATUSES
    }
    return result

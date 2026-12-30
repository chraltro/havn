"""The data diff of a branch against its base."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

from havn.clock import now_utc
from havn.engine.utils import quote_path

from .git_head import read_git_head
from .paths import BranchError, require_active
from .status import base_attached, plan_branch, state_of_model

# ---------------------------------------------------------------------------
# Diff
# ---------------------------------------------------------------------------


def _count(conn, ref: str) -> int:
    try:
        return int(conn.execute(f"SELECT COUNT(*) FROM {ref}").fetchone()[0])
    except duckdb.Error:
        return 0


def diff_branch(
    conn,
    config: Any,
    *,
    models: list[str] | None = None,
    full: bool = False,
) -> dict:
    """Schema and row-level diff of the branch's models against the base.

    Every model the branch differs in (the plan) or has built is compared,
    branch copy against base copy, with :func:`havn.engine.diff.diff_model`.
    Status per model: ``added`` (no base copy), ``changed``, ``unchanged``,
    ``removed`` (the base has it, the branch no longer defines it) or
    ``not_built`` (planned but not in the branch warehouse yet: run
    ``havn branch build``). Models that are neither planned nor built read
    from the base and are identical by construction, so they are not listed.

    ``models`` narrows the report to those names.
    """
    from havn.engine.defer import catalog_objects
    from havn.engine.diff import diff_model, model_key
    from havn.engine.transform import build_dag, discover_all_models

    require_active(config)
    project_dir = Path(config.project_dir)
    all_models = discover_all_models(project_dir, config)
    by_name = {m.full_name: m for m in all_models}
    head = read_git_head(project_dir)

    entries: list[dict] = []
    with base_attached(conn, config) as alias:
        plan = plan_branch(conn, config, alias, all_models)
        local_catalog = catalog_objects(conn)
        base_catalog = catalog_objects(conn, alias)
        local_state = state_of_model(conn)
        base_state = state_of_model(conn, alias)
        current_db = conn.execute("SELECT current_database()").fetchone()[0]

        wanted = set(plan) | {n for n in local_state if n in by_name and n in local_catalog}
        if models:
            asked = {m.lower() for m in models}
            unknown = sorted(asked - set(by_name) - set(base_state))
            if unknown:
                raise BranchError(f"Unknown model(s): {', '.join(unknown)}")
            wanted = asked

        for model in build_dag([by_name[n] for n in wanted if n in by_name]):
            name = model.full_name
            if model.materialized == "ephemeral":
                continue
            entry: dict[str, Any] = {
                "model": name,
                "status": "unchanged",
                "planned": name in plan,
                "materialized": model.materialized,
                "primary_key": None,
                "before": None,
                "after": None,
                "added": 0,
                "removed": 0,
                "modified": 0,
                "schema_changes": [],
                "sample_added": [],
                "sample_removed": [],
                "sample_modified": [],
                "sample_before": [],
                "changed_columns": [],
                "key_problem": None,
                "error": None,
            }
            if name not in local_catalog:
                entry["status"] = "not_built"
                entry["before"] = _count(conn, f'{alias}.{quote_path(model.schema, model.name)}') if name in base_catalog else None
                entries.append(entry)
                continue
            pk = model_key(model, config)
            entry["primary_key"] = pk
            res = diff_model(
                conn,
                f'SELECT * FROM {quote_path(current_db, model.schema, model.name)}',
                model.schema,
                model.name,
                primary_key=pk,
                full=full,
                target_catalog=alias,
            )
            if res.error:
                entry["status"] = "error"
                entry["error"] = res.error
                entries.append(entry)
                continue
            entry.update({
                "before": None if res.is_new else res.total_before,
                "after": res.total_after,
                "added": res.added,
                "removed": res.removed,
                "modified": res.modified,
                "schema_changes": [
                    {
                        "column": sc.column,
                        "change": sc.change_type,
                        "old_type": sc.old_type,
                        "new_type": sc.new_type,
                    }
                    for sc in res.schema_changes
                ],
                "sample_added": res.sample_added,
                "sample_removed": res.sample_removed,
                "sample_modified": res.sample_modified,
                "sample_before": res.sample_before,
                "changed_columns": res.changed_columns,
                "key_problem": res.key_problem,
            })
            if res.is_new:
                entry["status"] = "added"
            elif res.added or res.removed or res.modified or res.schema_changes:
                entry["status"] = "changed"
            entries.append(entry)

        # Models the base built that this branch no longer defines.
        for name in sorted(base_state):
            if name in by_name or name not in base_catalog or name in local_catalog:
                continue
            if models and name not in {m.lower() for m in models}:
                continue
            schema, _, table = name.partition(".")
            entries.append({
                "model": name,
                "status": "removed",
                "planned": False,
                "materialized": base_state[name].get("materialized_as"),
                "primary_key": None,
                "before": _count(conn, f'{alias}.{quote_path(schema, table)}'),
                "after": None,
                "added": 0,
                "removed": 0,
                "modified": 0,
                "schema_changes": [],
                "sample_added": [],
                "sample_removed": [],
                "sample_modified": [],
                "sample_before": [],
                "changed_columns": [],
                "key_problem": None,
                "error": None,
            })

    counts: dict[str, int] = {}
    for e in entries:
        counts[e["status"]] = counts.get(e["status"], 0) + 1
    return {
        "branch": config.branch.git_branch,
        "base": config.branch.base_label,
        "base_path": config.branch.base_path,
        "commit": head.sha,
        "generated_at": now_utc(),
        "models": entries,
        "summary": {
            "added": counts.get("added", 0),
            "changed": counts.get("changed", 0),
            "unchanged": counts.get("unchanged", 0),
            "removed": counts.get("removed", 0),
            "not_built": counts.get("not_built", 0),
            "error": counts.get("error", 0),
        },
    }


def diff_has_changes(report: dict) -> bool:
    """Whether a diff report shows any data or schema change (or a problem)."""
    s = report.get("summary", {})
    return any(s.get(k) for k in ("added", "changed", "removed", "not_built", "error"))

"""Home page: pipeline health in one call.

Aggregates what the Overview, Quality, Sentinel and History panels each show
separately into the four things the Home page needs: health tiles, a ranked
"needs attention" queue (:mod:`havn.server.attention`), the last 24 hours of
runs, and the models per layer with their status. Read-only throughout.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from havn.clock import stamp
from havn.engine import dismissals, people
from havn.engine.backup import list_backups
from havn.engine.run_origin import RUN_KEY, with_origins
from havn.engine.runner import scripts_in
from havn.engine.selectors import changed_models
from havn.server import backups
from havn.server.attention import Attention, metadata_rows, relative_path, unreadable_config
from havn.server.deps import (
    DbConnReadOnlyOptional,
    config_problem,
    counts_withheld_from,
    discover_models_cached,
    ensure_meta_table,
    get_config,
    get_db_path,
    get_project_dir,
    require_permission,
)
from havn.templates import files_beside_the_sample

logger = logging.getLogger("havn.server")

router = APIRouter()

_META_SCHEMAS = ("_havn", "information_schema", "main", "pg_catalog")
_LAYER_ORDER = {"landing": 0, "bronze": 1, "silver": 2, "gold": 3}
ATTENTION_LIMIT = 25


class Dismissal(BaseModel):
    key: str
    dismissed: bool = True


@router.get("/api/home")
def get_home(request: Request, conn: DbConnReadOnlyOptional = None) -> dict:
    """Health tiles, attention queue, last-24h runs and layer status."""
    user = require_permission(request, "read")
    return _home(user, conn)


@router.post("/api/home/dismiss")
def dismiss(request: Request, req: Dismissal, conn: DbConnReadOnlyOptional = None) -> dict:
    """Put an entry of the attention queue away until it happens again, or bring it back."""
    user = require_permission(request, "write")
    now = _home(user, conn, limit=None)
    current = {a["key"] for a in [*now["attention"], *now["dismissed"]] if a["key"]}
    if req.key not in current:
        raise HTTPException(404, "This is no longer on the list")
    dismissals.set_dismissed(get_project_dir(), req.key, user.get("username"), req.dismissed, current)
    return _home(user, conn)


def _home(user: dict, conn, limit: int | None = ATTENTION_LIMIT) -> dict:
    config = get_config()
    project_dir = get_project_dir()
    models = list(discover_models_cached(project_dir / "transform"))
    # On a branch warehouse a model the branch has not built is not missing:
    # it is read from the base. Say so instead of "not built".
    unbuilt = "deferred" if config.branch.active else "never_built"
    result = _nothing_yet(conn, config, project_dir, models)
    tiles = result["tiles"]
    tiles["warehouse"] = _warehouse(project_dir)
    if problem := config_problem():
        result.update(attention=[unreadable_config(problem)], attention_total=1)
    if conn is None:
        # No warehouse yet: every model is unbuilt, nothing else to report.
        tiles["models"][unbuilt] = len(models)
        result["layers"] = _layers(models, {}, {}, set(), project_dir, unbuilt=unbuilt)
        return result

    ensure_meta_table(conn)
    result["has_data"] = _has_data(conn)
    withheld = counts_withheld_from(user, conn)
    state = {
        name: {"last_run_at": stamp(last_run_at), "row_count": None if withheld(name) else rows}
        for name, last_run_at, rows in metadata_rows(
            conn, "SELECT model_path, last_run_at, row_count FROM _havn.model_state")
    }
    try:
        changed = changed_models(conn, models)
    except Exception as e:
        logger.debug("home: change detection skipped: %s", e)
        changed = {}

    queue = Attention(conn, project_dir, models, user, config)
    queue.collect((tiles["warehouse"].get("backup") or {}).get("problem"))
    tiles["checks"].update(queue.checks)
    result.update(queue.shown(result["attention"], limit))

    failing, blocked = queue.failing_models, _blocked(conn)
    for name in (m.full_name for m in models):
        tiles["models"]["failing" if name in failing else "skipped" if name in blocked else unbuilt if name not in state
                        else "changed" if changed.get(name) else "up_to_date"] += 1

    last_day = _runs(conn, withheld, "HAVING MIN(started_at) >= now() - INTERVAL 24 HOUR", 48)
    result["runs"] = with_origins(conn, last_day, user)[::-1]
    tiles["last_run"] = next(iter(with_origins(conn, _runs(conn, withheld, "", 1), user)), None)
    result["layers"] = _layers(models, state, changed, failing, project_dir, _landing_tables(conn), blocked,
                               unbuilt=unbuilt)
    return result


def _nothing_yet(conn, config, project_dir: Path, models: list) -> dict[str, Any]:
    """The page before anything is read from the warehouse."""
    is_sample = config.sample and not files_beside_the_sample(project_dir)
    counts = {"total": len(models), "changed": 0, "never_built": 0, "up_to_date": 0, "failing": 0, "skipped": 0}
    result: dict[str, Any] = {
        "project_name": config.name,
        "is_sample": is_sample,
        "can_start_fresh": is_sample and not people.any_in(conn),
        "has_data": False,
        # What a run of everything starts.
        "steps": {"ingest": len(scripts_in(project_dir / "ingest")), "transform": len(models),
                  "export": len(scripts_in(project_dir / "export"))},
        "tiles": {
            "models": counts,
            "checks": {"passed": 0, "failed": 0, "warned": 0, "not_run": 0, "contracts_failed": 0},
            "last_run": None,
        },
        "attention": [],
        "dismissed": [],
        "failing": [],
        "runs": [],
        "layers": [],
    }
    if config.branch.active:
        result["branch"] = {"name": config.branch.git_branch, "base": config.branch.base_label}
        counts["deferred"] = 0
    return result


def _warehouse(project_dir: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"size_bytes": None, "last_backup": None}
    try:
        db_path = get_db_path()
        if db_path.exists():
            out["size_bytes"] = os.path.getsize(db_path)
    except Exception:
        pass
    try:
        there = [b for b in list_backups(project_dir) if b.get("exists")]
        if there:
            last = max(there, key=lambda b: b.get("timestamp") or "")
            out["last_backup"] = {"timestamp": stamp(last.get("timestamp")), "verified": bool(last.get("verified"))}
        out["backup"] = backups.nightly()
    except Exception as e:
        logger.debug("home: backups skipped: %s", e)
    return out


def _has_data(conn) -> bool:
    return bool(metadata_rows(
        conn,
        "SELECT 1 FROM information_schema.tables "
        "WHERE table_catalog = current_database() "
        f"AND table_schema NOT IN {_META_SCHEMAS} AND NOT starts_with(table_schema, '__') "
        "LIMIT 1",
    ))


def _landing_tables(conn) -> list[str]:
    return [r[0] for r in metadata_rows(
        conn,
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND table_schema = 'landing' "
        "ORDER BY table_name",
    )]


def _blocked(conn) -> set[str]:
    """Models whose latest run was skipped because an upstream failed."""
    return {r[0] for r in metadata_rows(
        conn,
        """
        SELECT target FROM (
            SELECT target, status, error,
                   row_number() OVER (PARTITION BY target ORDER BY started_at DESC) AS rn
            FROM _havn.run_log WHERE run_type = 'transform'
        ) WHERE rn = 1 AND status = 'skipped' AND starts_with(error, 'upstream blocked')
        """,
    )}


def _runs(conn, withheld, having: str, limit: int) -> list[dict]:
    """The latest pipeline runs, newest first."""
    return [
        {
            "pipeline_run_id": r[0],
            "target": r[1],
            "started_at": stamp(r[2]),
            "status": r[3],
            "duration_ms": r[4],
            "model_count": r[5],
            "error_count": r[6],
            "rows": None if withheld() else r[7],
        }
        for r in metadata_rows(
            conn,
            f"""
            SELECT
                {RUN_KEY} AS run_key,
                arg_min(target, started_at),
                MIN(started_at) AS started,
                CASE WHEN SUM(CASE WHEN status IN ('error', 'failed') THEN 1 ELSE 0 END) > 0 THEN 'failed'
                     WHEN SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) > 0 THEN 'cancelled'
                     ELSE 'success' END,
                (MAX(epoch_ms(started_at) + COALESCE(duration_ms, 0)) - MIN(epoch_ms(started_at))),
                COUNT(*),
                SUM(CASE WHEN status IN ('error', 'failed') THEN 1 ELSE 0 END),
                SUM(rows_affected)
            FROM _havn.run_log
            WHERE run_key IS NOT NULL
            GROUP BY run_key
            {having}
            ORDER BY started DESC
            LIMIT {limit}
            """,
        )
    ]


def _layers(models, state, changed, failing, project_dir: Path, landing: list[str] | None = None,
            blocked: set[str] | None = None, unbuilt: str = "never_built") -> list[dict]:
    layers: dict[str, list[dict]] = {}
    if landing:
        layers["landing"] = [
            {"name": t, "full_name": f"landing.{t}", "path": None, "status": "source",
             "materialized": "source", "last_run_at": None, "row_count": None}
            for t in landing
        ]
    for m in models:
        st = state.get(m.full_name)
        if m.full_name in failing:
            status = "failing"
        elif blocked and m.full_name in blocked:
            status = "blocked"
        elif st is None:
            status = unbuilt
        elif changed.get(m.full_name):
            status = "changed"
        else:
            status = "fresh"
        layers.setdefault(m.schema, []).append({
            "name": m.name,
            "full_name": m.full_name,
            "path": relative_path(m, project_dir),
            "status": status,
            "materialized": m.materialized,
            "language": getattr(m, "language", "sql"),
            "last_run_at": st["last_run_at"] if st else None,
            "row_count": st["row_count"] if st else None,
        })
    rank = {"failing": 0, "blocked": 1, "changed": 2, "never_built": 3, "fresh": 4, "deferred": 5, "source": 6}
    return [
        {"schema": schema, "models": sorted(items, key=lambda i: (rank[i["status"]], i["name"]))}
        for schema, items in sorted(
            layers.items(), key=lambda kv: (_LAYER_ORDER.get(kv[0], 99), kv[0])
        )
    ]

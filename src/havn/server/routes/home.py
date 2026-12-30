"""Home page: pipeline health in one call.

Aggregates what the Overview, Quality, Sentinel and History panels each show
separately into the four things the Home page needs: health tiles, a ranked
"needs attention" queue, the last 24 hours of runs, and the models per layer
with their status. Read-only throughout.
"""

from __future__ import annotations

import duckdb

import logging
import os
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from havn.clock import stamp
from havn.engine import dismissals
from havn.engine.run_origin import RUN_KEY, with_origins
from havn.engine.transform.presence import tables_in
from havn.engine.transform.quality import checks_not_run, current_assertion_results
from havn.server.deps import (
    DbConnReadOnlyOptional,
    DETAILS_KEPT_BACK,
    _counts_withheld,
    _details_withheld,
    _discover_models_cached,
    _get_config,
    _get_db_path,
    _get_project_dir,
    _holds_accounts,
    config_problem,
    _require_permission,
    ensure_meta_table,
)
from havn.templates import files_beside_the_sample

logger = logging.getLogger("havn.server")

# The line a failed build named, as in "pre-build validation (line 26): ...".
_NAMED_LINE = re.compile(r"\(line (\d+)\)")

router = APIRouter()

_META_SCHEMAS = ("_havn", "information_schema", "main", "pg_catalog")
_LAYER_ORDER = {"landing": 0, "bronze": 1, "silver": 2, "gold": 3}
# Ranking for the attention queue: errors first, then by kind, newest first.
_KIND_ORDER = {"config": -1, "deploy": 0, "answer": 0, "build": 1, "assertion": 2, "contract": 3, "freshness": 4, "anomaly": 5, "held": 6, "unscheduled": 7}
ATTENTION_LIMIT = 25


def _rows(conn, sql: str, params: list | None = None) -> list[tuple]:
    """Run a metadata query; a missing table (older warehouse) reads as empty."""
    try:
        return conn.execute(sql, params or []).fetchall()
    except Exception as e:
        logger.debug("home: query skipped: %s", e)
        return []


def _standing_still(conn, project_dir: Path, config) -> list[dict]:
    """One entry for the tables behind the dashboards that no schedule refreshes, as the dashboards themselves say it."""
    from havn.engine.dashboards.store import list_dashboards
    from havn.engine.dashboards.tiles import models_behind
    from havn.engine.schedule_cover import standing_still
    from havn.engine.semantic import load_metrics

    widgets = [w for d in list_dashboards(conn) for w in d.get("widgets") or []]
    found = standing_still(project_dir, config, conn, models_behind(widgets, project_dir, load_metrics(project_dir)[0])) if widgets else []
    if not found:
        return []
    names = [t["name"] for t in found]
    return [{
        "kind": "unscheduled", "severity": "warn",
        "title": f"{len(names)} table{'' if len(names) == 1 else 's'} behind the dashboards {'has' if len(names) == 1 else 'have'} no schedule",
        "subject": ", ".join(names),
        "detail": f"{', '.join(names[:3])}{f' and {len(names) - 3} more' if len(names) > 3 else ''}. Their numbers change only when somebody runs it.",
        "at": None, "path": None, "sql": None,
    }]


class Dismissal(BaseModel):
    key: str
    dismissed: bool = True


@router.get("/api/home")
def get_home(request: Request, conn: DbConnReadOnlyOptional = None) -> dict:
    """Health tiles, attention queue, last-24h runs and layer status."""
    user = _require_permission(request, "read")
    return _home(user, conn)


@router.post("/api/home/dismiss")
def dismiss(request: Request, req: Dismissal, conn: DbConnReadOnlyOptional = None) -> dict:
    """Put an entry of the attention queue away until it happens again, or bring it back."""
    user = _require_permission(request, "write")
    now = _home(user, conn, limit=None)
    current = {a["key"] for a in [*now["attention"], *now["dismissed"]] if a["key"]}
    if req.key not in current:
        raise HTTPException(404, "This is no longer on the list")
    dismissals.set_dismissed(_get_project_dir(), req.key, user.get("username"), req.dismissed, current)
    return _home(user, conn)


def _source_file(project_dir, target: str, run_type: str | None) -> str | None:
    """The file behind a run of a script or a model, or None when it is no longer there."""
    folder = {"transform": "transform", "ingest": "ingest", "export": "export"}.get(run_type or "")
    if folder is None or not target:
        return None
    if run_type == "transform":
        schema, _, name = target.rpartition(".")
        found = [p for p in (project_dir / folder).rglob("*") if p.stem.lower() == name.lower() and p.suffix in (".sql", ".py")]
        found = [p for p in found if p.parent.name.lower() == schema.lower()] or found
    else:
        found = [p for p in (project_dir / folder / target,) if p.is_file()]
    return found[0].relative_to(project_dir).as_posix() if found else None


def _off(check: dict) -> str:
    """A check that does not hold. Its label says what should be, so that is not what to begin with."""
    label, detail = str(check.get("label") or ""), str(check.get("detail") or "")
    if check["status"] == "warn" and detail:
        return detail[0].upper() + detail[1:]
    return f"Does not hold: {label}" + (f" ({detail})" if detail else "")


def _answer_warnings(conn, project_dir, user: dict) -> list[dict]:
    """What the simple view says with a warning beside a saved answer."""
    from havn.engine.wizard import answers
    from havn.engine.wizard.copy import pick

    out = []
    for a in answers.list_answers(project_dir):
        stored = answers.load_checks(project_dir, a["slug"])
        checks = answers.shown_checks(conn, project_dir, stored.get("checks") or [], a, user, "en")
        off = [c for c in checks if c.get("status") in ("fail", "warn")]
        if not off:
            continue
        failed = any(c["status"] == "fail" for c in off)
        off.sort(key=lambda c: c["status"] != "fail")
        out.append({
            "kind": "answer",
            "severity": "error" if failed else "warn",
            "title": f"Answer: {pick(a.get('title'), 'en')}",
            "subject": a["slug"],
            "detail": " · ".join(_off(c) for c in off),
            "at": stamp(stored.get("checked_at")),
            "path": None,
            "sql": None,
            # Not the text: it is shorter for those a policy limits.
            "since": sorted([str(c.get("id")), c["status"]] for c in off),
        })
    return out


def _home(user: dict, conn, limit: int | None = ATTENTION_LIMIT) -> dict:
    from havn.engine.backup import list_backups
    from havn.server import nightly_backup
    from havn.engine.runner import scripts_in
    from havn.engine.selectors import _changed_models
    from havn.engine.transform import failing_rows_sql

    config = _get_config()
    project_dir = _get_project_dir()
    models = _discover_models_cached(project_dir / "transform")
    by_name = {m.full_name: m for m in models}

    def rel(m) -> str | None:
        try:
            # as_posix: the editor addresses files with forward slashes on
            # every platform, and these paths are matched against those.
            return m.path.relative_to(project_dir).as_posix()
        except ValueError:
            return None

    is_sample = config.sample and not files_beside_the_sample(project_dir)
    result: dict[str, Any] = {
        "project_name": config.name,
        "is_sample": is_sample,
        "can_start_fresh": is_sample and not _holds_accounts(conn),
        "has_data": False,
        # What a run of everything starts.
        "steps": {"ingest": len(scripts_in(project_dir / "ingest")), "transform": len(models),
                  "export": len(scripts_in(project_dir / "export"))},
        "tiles": {
            "models": {"total": len(models), "changed": 0, "never_built": 0, "up_to_date": 0,
                       "failing": 0, "skipped": 0},
            "checks": {"passed": 0, "failed": 0, "warned": 0, "not_run": 0, "contracts_failed": 0},
            "last_run": None,
            "warehouse": {"size_bytes": None, "last_backup": None},
        },
        "attention": [],
        "dismissed": [],
        "failing": [],
        "runs": [],
        "layers": [],
    }
    problem = config_problem()
    if problem:
        result["attention"] = [{
            "kind": "config",
            "severity": "error",
            "title": "project.yml cannot be read",
            "subject": "project.yml",
            "detail": f"{problem.rstrip('.')}. The settings from before the change are in use, "
                      "and havn does not start again until it is corrected.",
            "at": None,
            "path": "project.yml",
            "sql": None,
            "key": None,
        }]
        result["attention_total"] = 1
    tiles = result["tiles"]
    # On a branch warehouse a model the branch has not built is not missing:
    # it is read from the base. Say so instead of "not built".
    unbuilt = "deferred" if config.branch.active else "never_built"
    if config.branch.active:
        result["branch"] = {"name": config.branch.git_branch, "base": config.branch.base_label}
        tiles["models"]["deferred"] = 0

    try:
        db_path = _get_db_path()
        if db_path.exists():
            tiles["warehouse"]["size_bytes"] = os.path.getsize(db_path)
    except Exception:
        pass
    try:
        backups = [b for b in list_backups(project_dir) if b.get("exists")]
        if backups:
            last = max(backups, key=lambda b: b.get("timestamp") or "")
            tiles["warehouse"]["last_backup"] = {
                "timestamp": stamp(last.get("timestamp")),
                "verified": bool(last.get("verified")),
            }
        tiles["warehouse"]["backup"] = nightly_backup.status()
    except Exception as e:
        logger.debug("home: backups skipped: %s", e)

    if conn is None:
        # No warehouse yet: every model is unbuilt, nothing else to report.
        tiles["models"][unbuilt] = len(models)
        result["layers"] = _layers(models, {}, {}, set(), rel, unbuilt=unbuilt)
        return result

    ensure_meta_table(conn)

    result["has_data"] = bool(_rows(
        conn,
        "SELECT 1 FROM information_schema.tables "
        "WHERE table_catalog = current_database() "
        f"AND table_schema NOT IN {_META_SCHEMAS} AND NOT starts_with(table_schema, '__') "
        "LIMIT 1",
    ))

    # --- Model state -------------------------------------------------------
    withheld = _counts_withheld(user, conn) if conn is not None else (lambda _name=None: False)
    state = {
        r[0]: {"last_run_at": stamp(r[1]), "row_count": None if withheld(r[0]) else r[2]}
        for r in _rows(conn, "SELECT model_path, last_run_at, row_count FROM _havn.model_state")
    }
    try:
        changed = _changed_models(conn, list(models))
    except Exception as e:
        logger.debug("home: change detection skipped: %s", e)
        changed = {}
    attention: list[dict] = list(result["attention"])
    noted = _details_withheld(user, conn)

    # --- Assertions: latest result per (model, expression) -----------------
    failing_models: set[str] = set()
    try:
        current_checks = current_assertion_results(conn, list(models))
    except duckdb.Error:
        current_checks = []  # no metadata yet
    try:
        not_run = checks_not_run(conn, list(models))
    except duckdb.Error:
        not_run = {}
    tiles["checks"]["not_run"] = len(not_run)
    for model_path, expr, passed, detail, severity, checked_at in current_checks:
        if passed:
            # One that passed before a build that failed says nothing about today's model.
            tiles["checks"]["passed"] += (model_path, expr) not in not_run
            continue
        sev = "warn" if severity == "warn" else "error"
        tiles["checks"]["warned" if sev == "warn" else "failed"] += 1
        if sev == "error":
            failing_models.add(model_path)
        model = by_name[model_path]
        attention.append({
            "kind": "assertion",
            "severity": sev,
            "title": f"Check failed in {model_path}",
            "subject": model_path,
            "detail": f"{expr} · {detail}" if detail else expr,
            "at": stamp(checked_at),
            "path": rel(model),
            "sql": failing_rows_sql(model, expr),
        })

    # --- Builds and scripts: latest run per target that errored -------------
    for target, run_type, error, started_at in _rows(
        conn,
        """
        SELECT target, run_type, error, started_at FROM (
            SELECT target, run_type, status, error, started_at,
                   row_number() OVER (PARTITION BY target ORDER BY started_at DESC) AS rn
            FROM _havn.run_log
        ) WHERE rn = 1 AND status IN ('error', 'failed')
        """,
    ):
        # A failed check already has its own, more specific entry.
        if (error or "").startswith("assertion failed:"):
            continue
        model = by_name.get(target)
        if model is not None:
            failing_models.add(target)
        file = rel(model) if model is not None else _source_file(project_dir, target, run_type)
        if file is None and run_type in ("transform", "ingest", "export"):
            continue  # it was deleted or renamed, so there is nothing left to put right
        at_line = _NAMED_LINE.search((error or "").splitlines()[0]) if error else None
        attention.append({
            "kind": "build",
            "line": int(at_line.group(1)) if at_line else None,
            "severity": "error",
            "title": f"{'Build' if run_type == 'transform' else (run_type or 'Run').capitalize()} failed: {target}",
            "subject": target,
            "detail": (error or "").splitlines()[0][:300] if error else "",
            "at": stamp(started_at),
            "path": file or (target if "/" in (target or "") else None),
            "sql": None,
        })

    # Models whose latest run was skipped because an upstream failed.
    blocked = {
        r[0] for r in _rows(
            conn,
            """
            SELECT target FROM (
                SELECT target, status, error,
                       row_number() OVER (PARTITION BY target ORDER BY started_at DESC) AS rn
                FROM _havn.run_log WHERE run_type = 'transform'
            ) WHERE rn = 1 AND status = 'skipped' AND starts_with(error, 'upstream blocked')
            """,
        )
    }

    for m in models:
        name = m.full_name
        tiles["models"]["failing" if name in failing_models else "skipped" if name in blocked else unbuilt if name not in state
                        else "changed" if changed.get(name) else "up_to_date"] += 1

    # --- Contracts: latest result per contract ------------------------------
    from havn.engine.contracts import discover_contracts

    known_contracts = {c.name for c in discover_contracts(project_dir / "contracts")}
    for name, model_name, passed, severity, detail, checked_at in _rows(
        conn,
        """
        SELECT contract_name, model, passed, severity, detail, checked_at
        FROM _havn.contract_results
        QUALIFY row_number() OVER (PARTITION BY contract_name ORDER BY checked_at DESC) = 1
        """,
    ):
        if passed or name not in known_contracts:
            continue
        sev = "warn" if severity == "warn" else "error"
        tiles["checks"]["contracts_failed"] += 1
        model = by_name.get(model_name)
        attention.append({
            "kind": "contract",
            "severity": sev,
            "title": f"Contract broken: {name}",
            "subject": model_name,
            "detail": _contract_detail(detail),
            "at": stamp(checked_at),
            "path": rel(model) if model is not None else None,
            "sql": None,
        })

    # --- Source freshness: latest check per (model, source) that was stale --
    for model_path, table, age, max_age, severity, error, checked_at in _rows(
        conn,
        """
        SELECT model_path, source_table, age_seconds, max_age_seconds, severity, error, checked_at FROM (
            SELECT *, row_number() OVER (
                PARTITION BY model_path, source_table ORDER BY checked_at DESC
            ) AS rn
            FROM _havn.source_freshness
        ) WHERE rn = 1 AND is_stale
        """,
    ):
        model = by_name.get(model_path)
        if model is None or table not in {f["table"] for f in model.source_freshness}:
            continue
        if error:
            detail = error
        elif age is not None and max_age:
            detail = f"last load {_hours(age)} ago, expected within {_hours(max_age)} · read by {model_path}"
        else:
            detail = f"read by {model_path}"
        attention.append({
            "kind": "freshness",
            "severity": "warn" if severity == "warn" else "error",
            "title": f"Source late: {table}",
            "subject": table,
            "detail": detail,
            "at": stamp(checked_at),
            "path": rel(model) if model is not None else None,
            "sql": None,
        })

    # --- Anomalies: latest per (model, metric) in the last 7 days ----------
    from havn.engine.anomaly import back_to_usual

    tables = tables_in(conn)
    strange = _rows(
        conn,
        """
        SELECT model_name, metric, message, z_score, detected_at, mean_value, stddev_value FROM (
            SELECT *, row_number() OVER (
                PARTITION BY model_name, metric ORDER BY detected_at DESC
            ) AS rn
            FROM _havn.anomaly_log
            WHERE detected_at >= now() - INTERVAL 7 DAY
        ) WHERE rn = 1
        """,
    )
    settled = back_to_usual(conn, [(r[0], r[1], r[5], r[6], r[4]) for r in strange], config.quality.anomaly_detection.threshold)
    for (model_name, metric, message, z, detected_at, *_), over in zip(strange, settled):
        if over is not None:
            continue
        model = by_name.get(model_name)
        if model is None and (model_name or "").lower() not in tables:
            continue
        attention.append({
            "kind": "anomaly",
            "severity": "warn",
            "title": (f"{metric[len('empty('):-1]} lost its values in {model_name}" if metric.startswith("empty(") and not noted(model_name)
                      else f"Unusual {metric.replace('_', ' ')} in {model_name}"),
            "subject": model_name,
            "detail": f"{message} (z={z:.1f})" if z is not None else message,
            "at": stamp(detected_at),
            "path": rel(model) if model is not None else None,
            "sql": None,
        })

    try:
        attention += _answer_warnings(conn, project_dir, user)
    except Exception:
        logger.exception("home: the checks of the saved answers could not be read")

    # --- Tables that were restored and are held as they are ----------------
    from havn.engine.holds import held_models

    for model_path, h in held_models(conn).items():
        model = by_name.get(model_path)
        why = DETAILS_KEPT_BACK.rstrip(".") if noted(model_path) else h["reason"]
        attention.append({
            "kind": "held",
            "severity": "warn",
            "title": f"{model_path} is held",
            "subject": model_path,
            "detail": f"{why}{' by ' + h['held_by'] if h['held_by'] and why == h['reason'] else ''}. Builds leave it alone until it is released.",
            "at": h["held_at"],
            "path": rel(model) if model is not None else None,
            "sql": None,
        })

    # --- Deploys a server restart cut short, with a snapshot to go back to --
    from havn.engine.deploy import list_deploys

    for d in list_deploys(conn, limit=50):
        if not d.get("restorable"):
            continue
        attention.append({
            "kind": "deploy",
            "severity": "error",
            "title": f"Deploy of {d['ref']} to {d['env']} was interrupted",
            "subject": d["env"],
            "detail": (
                f"{len(d.get('models') or [])} model(s) may be half deployed. "
                "Restore puts them back as they were before this deploy."
            ),
            "at": d.get("finished_at") or d.get("started_at"),
            "path": None,
            "sql": None,
            "deploy_id": d["id"],
        })

    try:
        attention += _standing_still(conn, project_dir, config)
    except Exception:
        logger.exception("home: what no schedule refreshes could not be found")

    skipped = (tiles["warehouse"].get("backup") or {}).get("problem")
    if skipped:
        attention.append({
            "kind": "backup", "severity": "warn", "title": "The nightly backup was skipped",
            "subject": "backup", "detail": skipped, "at": None, "path": None, "sql": None,
        })

    attention.sort(key=lambda a: a["at"] or "", reverse=True)
    attention.sort(key=lambda a: (a["severity"] != "error", _KIND_ORDER.get(a["kind"], 9)))
    for entry in attention:
        if entry["kind"] in ("assertion", "build", "contract", "anomaly") and noted(entry["subject"]):
            entry["detail"] = DETAILS_KEPT_BACK
            entry["sql"] = None
    # What fails now, by the name a run gives it: put away or not, and never cut short.
    broken = [a for a in attention if a["severity"] == "error" and a["kind"] in ("assertion", "build", "contract")]
    result["failing"] = sorted({str(a["title"]).removeprefix("Contract broken: ") if a["kind"] == "contract" else a["subject"]
                                for a in broken})
    away = dismissals.dismissed(project_dir)
    for entry in attention:
        entry["key"] = dismissals.key(entry, entry.pop("since", entry["at"]))
    result["dismissed"] = [{**a, "dismissed_by": away[a["key"]].get("by")} for a in attention if a["key"] in away]
    attention = [a for a in attention if a["key"] not in away]
    result["attention"] = attention[:limit]
    result["attention_total"] = len(attention)

    # --- Runs: pipeline runs in the last 24 hours, oldest first ------------
    runs = [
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
        for r in _rows(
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
            HAVING MIN(started_at) >= now() - INTERVAL 24 HOUR
            ORDER BY started DESC
            LIMIT 48
            """,
        )
    ]
    result["runs"] = list(reversed(with_origins(conn, runs, user) if conn is not None else runs))
    last = _rows(
        conn,
        f"""
        SELECT
            {RUN_KEY} AS run_key, arg_min(target, started_at), MIN(started_at) AS started,
            CASE WHEN SUM(CASE WHEN status IN ('error', 'failed') THEN 1 ELSE 0 END) > 0
                 THEN 'failed' ELSE 'success' END,
            (MAX(epoch_ms(started_at) + COALESCE(duration_ms, 0)) - MIN(epoch_ms(started_at))), COUNT(*),
            SUM(CASE WHEN status IN ('error', 'failed') THEN 1 ELSE 0 END),
            SUM(rows_affected)
        FROM _havn.run_log
        WHERE run_key IS NOT NULL
        GROUP BY run_key
        ORDER BY started DESC
        LIMIT 1
        """,
    )
    if last:
        r = last[0]
        tiles["last_run"] = {
            "pipeline_run_id": r[0], "target": r[1], "started_at": stamp(r[2]),
            "status": r[3], "duration_ms": r[4], "model_count": r[5],
            "error_count": r[6], "rows": None if withheld() else r[7],
        }
        with_origins(conn, [tiles["last_run"]], user)

    # --- Layers ------------------------------------------------------------
    landing = [
        r[0] for r in _rows(
            conn,
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_catalog = current_database() AND table_schema = 'landing' "
            "ORDER BY table_name",
        )
    ]
    result["layers"] = _layers(models, state, changed, failing_models, rel, landing, blocked, unbuilt=unbuilt)
    return result


def _layers(models, state, changed, failing, rel, landing: list[str] | None = None,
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
            "path": rel(m),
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


def _hours(seconds: float) -> str:
    h = seconds / 3600
    if h < 1:
        return f"{max(1, round(seconds / 60))}m"
    if h < 48:
        return f"{h:.0f}h"
    return f"{h / 24:.0f}d"


def _contract_detail(detail: Any) -> str:
    """One line from a contract result's JSON detail."""
    import json

    if detail is None:
        return ""
    try:
        parsed = json.loads(detail) if isinstance(detail, str) else detail
    except Exception:
        return str(detail)[:300]
    if isinstance(parsed, list):
        failed = [
            d for d in parsed
            if isinstance(d, dict) and d.get("passed") is False
        ]
        if failed:
            return "; ".join(
                f"{d.get('assertion') or d.get('expression') or d.get('name', '')} {d.get('detail', '')}".strip()
                for d in failed[:3]
            )[:300]
    if isinstance(parsed, dict):
        return str(parsed.get("detail") or parsed.get("message") or "")[:300]
    return str(parsed)[:300]

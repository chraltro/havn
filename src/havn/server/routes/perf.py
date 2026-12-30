"""Performance advisor endpoints: slow models, regressions, advice, plans, critical path."""

from __future__ import annotations

import copy
import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.engine.explain import enrich_plan_dict
from havn.engine.perf import (
    compute_advice,
    critical_path,
    diff_plans,
    get_build,
    list_regressions,
    model_history,
    recent_runs,
    run_builds,
    set_advice_state,
    slowest_models,
    trend,
)
from havn.server.deps import (
    DETAILS_KEPT_BACK,
    DbConn,
    DbConnReadOnlyOptional,
    PageLimit,
    counts_withheld_from,
    details_withheld_from,
    discover_models_cached,
    get_config,
    get_project_dir,
    require_permission,
    without_withheld_counts,
)

logger = logging.getLogger("havn.server")

router = APIRouter()


class AdviceStateRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=300)
    rule: str = Field(..., min_length=1, max_length=64)
    status: str = Field(..., pattern=r"^(dismissed|snoozed|open)$")
    days: float | None = Field(None, gt=0, le=3650)
    note: str | None = Field(None, max_length=1000)


def _perf_shown_to(user: dict, conn, *, slowest: list | None = None, regressions: list | None = None,
                   advice: list | None = None) -> None:
    """Leave out what says how large a table is, or quotes the values of a query plan, where a policy applies."""
    without_withheld_counts(user, conn, slowest or [], name="model_path", counts=("last_rows",), details=())
    noted = details_withheld_from(user, conn)
    for found in regressions or []:
        if noted(found["model_path"]):
            found.update(message=DETAILS_KEPT_BACK, plan_diff=None)
    if advice:
        advice[:] = [item for item in advice if not noted(item["model"])]


def _trend_shown_to(user: dict, conn, points: dict) -> dict:
    withheld = counts_withheld_from(user, conn)
    for model, builds in points.items():
        if withheld(model):
            for build in builds:
                build.update({k: None for k in ("rows", "rows_out") if k in build})
    return points


def _perf_config():
    try:
        return get_config().performance
    except Exception:
        from havn.config import PerformanceConfig

        return PerformanceConfig()


def _models():
    try:
        return list(discover_models_cached(get_project_dir() / "transform"))
    except Exception as e:
        logger.debug("Model discovery for perf failed: %s", e)
        return []


def _all_models():
    """Every model in the project, packages included (advice needs consumers)."""
    try:
        from havn.engine.transform.discovery import discover_all_models

        return discover_all_models(get_project_dir())
    except Exception as e:
        logger.debug("Model discovery for perf failed: %s", e)
        return _models()


def _exposures():
    try:
        return list(get_config().exposures)
    except Exception:
        return []


def _settings_summary(cfg) -> dict:
    return {
        "enabled": cfg.enabled,
        "capture_plans": cfg.capture_plans,
        "sample_rate": cfg.sample_rate,
        "retention_days": cfg.retention_days,
        "plan_retention": cfg.plan_retention,
        "regression_threshold": cfg.regression_threshold,
        "regression_min_ratio": cfg.regression_min_ratio,
    }


def _enriched(plan: dict | None) -> dict | None:
    if not plan:
        return None

    return enrich_plan_dict(copy.deepcopy(plan))


@router.get("/api/perf/summary")
def perf_summary(request: Request, conn: DbConnReadOnlyOptional, days: PageLimit = 7) -> dict:
    """Everything the Performance page opens with."""
    user = require_permission(request, "read")
    cfg = _perf_config()
    empty = {
        "slowest": [], "regressions": [], "advice": [], "runs": [], "trend": {},
        "settings": _settings_summary(cfg),
    }
    if conn is None:
        return empty

    days = max(1, min(int(days), 365))
    slowest = slowest_models(conn, days=days, limit=15)
    top = [s["model_path"] for s in slowest[:6]]
    advice = []
    try:
        advice = [a.to_dict() for a in compute_advice(
            conn, get_project_dir(), cfg.advice, models=_all_models(), exposures=_exposures(),
        )]
    except Exception as e:
        logger.debug("Advice failed: %s", e)
    regressions = list_regressions(conn, days=days, limit=30)
    there = {m.full_name for m in _all_models()}
    for found in [*slowest, *regressions]:
        found["removed"] = bool(there) and found["model_path"] not in there
    _perf_shown_to(user, conn, slowest=slowest, regressions=regressions, advice=advice)
    return {
        "slowest": slowest,
        "regressions": regressions,
        "advice": advice,
        "runs": recent_runs(conn, limit=15),
        "trend": _trend_shown_to(user, conn, trend(conn, top, days=max(days, 30))),
        "settings": _settings_summary(cfg),
    }


@router.get("/api/perf/slowest")
def perf_slowest(request: Request, conn: DbConnReadOnlyOptional, days: PageLimit = 7, limit: PageLimit = 20) -> list[dict]:
    user = require_permission(request, "read")
    if conn is None:
        return []

    slowest = slowest_models(conn, days=max(1, min(days, 365)), limit=max(1, min(limit, 500)))
    _perf_shown_to(user, conn, slowest=slowest)
    return slowest


@router.get("/api/perf/trend")
def perf_trend(request: Request, conn: DbConnReadOnlyOptional, models: str = "", days: PageLimit = 30) -> dict:
    user = require_permission(request, "read")
    if conn is None:
        return {}

    names = [m.strip() for m in models.split(",") if m.strip()][:20]
    return _trend_shown_to(user, conn, trend(conn, names, days=max(1, min(days, 365))))


@router.get("/api/perf/regressions")
def perf_regressions(
    request: Request, conn: DbConnReadOnlyOptional, days: PageLimit = 7, model: str | None = None,
) -> list[dict]:
    user = require_permission(request, "read")
    if conn is None:
        return []

    regressions = list_regressions(conn, days=max(1, min(days, 365)), model=model)
    _perf_shown_to(user, conn, regressions=regressions)
    return regressions


@router.get("/api/perf/advice")
def perf_advice(
    request: Request,
    conn: DbConnReadOnlyOptional,
    model: str | None = None,
    include_dismissed: bool = False,
) -> list[dict]:
    """Advice items, most severe first. Dismissed / snoozed ones only on request."""
    user = require_permission(request, "read")
    if conn is None:
        return []

    items = compute_advice(
        conn, get_project_dir(), _perf_config().advice,
        model=model, include_dismissed=include_dismissed,
        models=_all_models(), exposures=_exposures(),
    )
    advice = [a.to_dict() for a in items]
    _perf_shown_to(user, conn, advice=advice)
    return advice


@router.post("/api/perf/advice/state")
def perf_advice_state(request: Request, req: AdviceStateRequest, conn: DbConn) -> dict:
    """Dismiss, snooze (``days``) or reopen one advice item."""
    user = require_permission(request, "write")

    try:
        return set_advice_state(
            conn, req.model, req.rule, req.status,
            days=req.days, note=req.note, user=user.get("username"),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/perf/models/{model}")
def perf_model(request: Request, model: str, conn: DbConnReadOnlyOptional, limit: PageLimit = 60) -> dict:
    """One model: build history, its latest captured plan, regressions and advice."""
    require_permission(request, "write")  # plans and build errors carry literal values
    model = model.lower()
    out: dict = {"model": model, "history": [], "plan": None, "plan_build": None,
                 "regressions": [], "advice": []}
    if conn is None:
        return out

    history = model_history(conn, model, limit=max(1, min(limit, 500)), status=None)
    out["history"] = history
    with_plan = next((h for h in history if h.get("plan_captured") and h.get("status") == "success"), None)
    if with_plan is not None:
        full = get_build(conn, with_plan["id"]) or {}
        out["plan"] = _enriched(full.get("plan"))
        out["plan_build"] = {k: v for k, v in full.items() if k != "plan"}
    out["regressions"] = list_regressions(conn, days=365, model=model, limit=20)
    try:
        out["advice"] = [a.to_dict() for a in compute_advice(
            conn, get_project_dir(), _perf_config().advice, model=model, include_dismissed=True,
            models=_all_models(), exposures=_exposures(),
        )]
    except Exception as e:
        logger.debug("Advice for %s failed: %s", model, e)
    return out


@router.get("/api/perf/builds/{build_id}")
def perf_build(request: Request, build_id: str, conn: DbConnReadOnlyOptional) -> dict:
    """One recorded build with its plan (enriched with per-operator time shares)."""
    require_permission(request, "write")  # plans and build errors carry literal values
    if conn is None:
        raise HTTPException(404, "No warehouse")

    build = get_build(conn, build_id)
    if build is None:
        raise HTTPException(404, f"No build {build_id}")
    build["plan"] = _enriched(build.get("plan"))
    return build


@router.get("/api/perf/diff")
def perf_diff(request: Request, fast: str, slow: str, conn: DbConnReadOnlyOptional) -> dict:
    """Plan diff between two recorded builds of the same model."""
    require_permission(request, "write")  # plans and build errors carry literal values
    if conn is None:
        raise HTTPException(404, "No warehouse")

    a, b = get_build(conn, fast), get_build(conn, slow)
    if a is None or b is None:
        raise HTTPException(404, "Build not found")
    if not a.get("plan") or not b.get("plan"):
        raise HTTPException(409, "Both builds need a captured plan to diff")
    return {
        "fast": {k: v for k, v in a.items() if k != "plan"},
        "slow": {k: v for k, v in b.items() if k != "plan"},
        "diff": diff_plans(a["plan"], b["plan"]),
    }


@router.get("/api/perf/runs")
def perf_runs(request: Request, conn: DbConnReadOnlyOptional, limit: PageLimit = 20) -> list[dict]:
    require_permission(request, "write")  # plans and build errors carry literal values
    if conn is None:
        return []

    return recent_runs(conn, limit=max(1, min(limit, 200)))


@router.get("/api/perf/runs/{run_id}/critical-path")
def perf_critical_path(request: Request, run_id: str, conn: DbConnReadOnlyOptional) -> dict:
    """Which chain of models set this run's length, and the floor more workers cannot beat."""
    require_permission(request, "read")
    if conn is None:
        raise HTTPException(404, "No warehouse")

    builds = run_builds(conn, run_id)
    if not builds:
        raise HTTPException(404, f"No builds recorded for run {run_id}")
    deps = {m.full_name: list(m.depends_on) for m in _all_models()}
    result = critical_path(builds, deps)
    result["pipeline_run_id"] = run_id
    return result

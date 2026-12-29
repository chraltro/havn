"""Orchestration jobs API routes."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from havn.clock import stamp
from havn.engine.holds import HELD
from havn.engine.utils import serialize_value
from havn.server.deps import (
    PageLimit,
    DbConn,
    DbConnReadOnly,
    DETAILS_KEPT_BACK,
    _get_config,
    _get_project_dir,
    _is_governed,
    _require_permission,
    _without_withheld_counts,
)
from havn.engine.write_queue import cursor_for

logger = logging.getLogger("havn.server")
router = APIRouter(tags=["jobs"])


# --- Pydantic models ---


def _reject_traversal(value: str) -> str:
    """Reject target strings that contain path traversal sequences."""
    if ".." in value:
        raise ValueError("target must not contain '..'")
    if value.startswith("/") or value.startswith("\\"):
        raise ValueError("target must not be absolute")
    return value


def _validate_target_list(v: list[str] | None) -> list[str] | None:
    if v is None:
        return None
    if not isinstance(v, list):
        raise ValueError("targets must be a list of strings")
    for t in v:
        if not isinstance(t, str) or not t.strip():
            raise ValueError("each target must be a non-empty string")
        # Allow +downstream: prefix — strip for validation
        raw = t[len("+downstream:") :] if t.startswith("+downstream:") else t
        _reject_traversal(raw)
    return v


class CreateJobRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    # Either `target` (legacy single) or `targets` (preferred list). At least
    # one must be provided; both are supported for backward compatibility.
    target: str | None = Field(default=None, min_length=1, max_length=500)
    targets: list[str] | None = Field(default=None, max_length=200)
    # Selectors subtracted from `targets`; same grammar.
    exclude: list[str] | None = Field(default=None, max_length=200)
    resolve: str = Field(default="upstream", pattern="^(upstream|none)$")
    # Either `cron` (legacy single) or `schedules` (preferred list). Either
    # can be omitted for on-demand-only jobs.
    cron: str = Field(default="")
    schedules: list[str] | None = Field(default=None, max_length=50)
    tags: list[str] = Field(default_factory=list, max_length=20)
    enabled: bool = True
    # Alert channels (slack, webhook, log), or none. Empty: the project's.
    notify: list[str] = Field(default_factory=list, max_length=10)
    # None: a load that fails in a scheduled run is tried twice more.
    retry: int | None = Field(default=None, ge=0, le=10)
    retry_delay: int = Field(default=10, ge=0, le=3600)
    timeout_minutes: int = Field(default=60, ge=1, le=1440)
    description: str = ""
    full_refresh: bool = True
    # None follows the project's `quality.unit_tests_before_build`.
    unit_tests: bool | None = None
    # An IANA name, or "local". Empty: the project's.
    timezone: str | None = Field(default=None, max_length=100)

    @field_validator("target")
    @classmethod
    def _validate_target(cls, v: str | None) -> str | None:
        if v is None:
            return v
        return _reject_traversal(v)

    @field_validator("targets", "exclude")
    @classmethod
    def _validate_targets(cls, v: list[str] | None) -> list[str] | None:
        return _validate_target_list(v)


class UpdateJobRequest(BaseModel):
    name: str | None = None
    target: str | None = None
    targets: list[str] | None = None
    exclude: list[str] | None = None
    resolve: str | None = None
    cron: str | None = None
    schedules: list[str] | None = None
    tags: list[str] | None = None
    enabled: bool | None = None
    notify: list[str] | None = None
    retry: int | None = None
    retry_delay: int | None = None
    timeout_minutes: int | None = None
    description: str | None = None
    full_refresh: bool | None = None
    unit_tests: bool | None = None
    timezone: str | None = Field(default=None, max_length=100)

    @field_validator("target")
    @classmethod
    def _validate_target(cls, v: str | None) -> str | None:
        if v is None:
            return v
        return _reject_traversal(v)

    @field_validator("targets", "exclude")
    @classmethod
    def _validate_targets(cls, v: list[str] | None) -> list[str] | None:
        return _validate_target_list(v)


class JobPlanRequest(BaseModel):
    targets: list[str] = Field(default_factory=list, max_length=200)
    exclude: list[str] | None = Field(default=None, max_length=200)
    resolve: str = Field(default="none", pattern="^(upstream|none)$")

    @field_validator("targets", "exclude")
    @classmethod
    def _validate_targets(cls, v: list[str] | None) -> list[str] | None:
        return _validate_target_list(v)


# --- Helpers ---


def _check_settings(data: dict) -> None:
    from havn.engine.orchestration.jobs import setting_problem

    problem = setting_problem(data)
    if problem:
        raise HTTPException(400, f"The job cannot be saved: {problem}")


def _runs_in(job, config) -> str:
    """The time zone the job's schedules are read in, as the scheduler reads them."""
    from havn.engine.starts import zone_text

    zone = str(job.timezone if job.timezone is not None else config.scheduler.timezone or "").strip()
    return zone_text(None if zone.lower() == "local" else zone)


def _get_dag(project_dir):
    from havn.engine.transform.discovery import build_dag, discover_all_models

    models = discover_all_models(project_dir)
    return build_dag(models)


def _run_row_to_dict(row) -> dict:
    step_details = row[12]
    if isinstance(step_details, str):
        try:
            step_details = json.loads(step_details)
        except Exception:
            step_details = []
    return {
        "id": row[0],
        "job_name": row[1],
        "status": row[2],
        "steps_total": row[3],
        "steps_completed": row[4],
        "steps_failed": row[5],
        "steps_skipped": row[6] or 0,
        "duration_ms": row[7],
        "trigger": row[8],
        "started_at": stamp(row[9]),
        "finished_at": stamp(row[10]),
        "error": row[11],
        "step_details": step_details or [],
        # Tables a build left as they are because somebody holds them. The run is good, and they are not new.
        "held": sum(s.get("status") == "skipped" and str(s.get("log_output") or s.get("error") or "").startswith(HELD)
                    for s in step_details or [] if isinstance(s, dict)),
    }


def _runs_shown_to(user: dict, conn, runs: list[dict]) -> list[dict]:
    """Job runs by the rules the run history follows: a step has a table's row count, and its error can quote a value."""
    governed = _is_governed(user, conn)
    for run in runs:
        _without_withheld_counts(user, conn, run["step_details"], counts=("rows_affected", "previous_row_count"),
                                 details=("error", "log_output"))
        if run["error"] and governed:
            run["error"] = DETAILS_KEPT_BACK
    return runs


# --- Jobs endpoints ---


def _next_runs(jobs: list, last_started: dict[str, str | None]) -> dict[str, str | None]:
    """When each job starts next by the clock, in the time zone it runs in."""
    import datetime

    from havn.engine.scheduler import collect_schedules
    from havn.engine.starts import job_next_run

    specs, _, _ = collect_schedules(_get_project_dir(), _get_config(), jobs=jobs)
    out = {}
    for spec in specs:
        if spec.kind == "job":
            began = last_started.get(spec.name)
            out[spec.name] = stamp(job_next_run(spec, datetime.datetime.fromisoformat(began) if began else None))
    return out


@router.get("/api/jobs")
def list_jobs(request: Request, conn: DbConnReadOnly, streams: bool = False):
    """The jobs in ``orchestration/``; with ``streams=true`` the streams of ``project.yml`` after them, as ``kind: stream``."""
    _require_permission(request, "read")
    from havn.engine.orchestration import (
        discover_jobs,
        ensure_job_runs_table,
    )

    project_dir = _get_project_dir()
    ensure_job_runs_table(conn)
    jobs = discover_jobs(project_dir)
    # Get last run per job + last 10 runs per job for sparkline
    last_runs: dict[str, dict] = {}
    sparklines: dict[str, list[dict]] = {}
    try:
        rows = conn.execute(
            "SELECT job_name, status, started_at, duration_ms, steps_completed, "
            "steps_total, steps_skipped, steps_failed "
            "FROM _havn.job_runs WHERE (job_name, started_at) IN "
            "(SELECT job_name, MAX(started_at) FROM _havn.job_runs GROUP BY job_name)"
        ).fetchall()
        for r in rows:
            last_runs[r[0]] = {
                "status": r[1],
                "started_at": stamp(r[2]),
                "duration_ms": r[3],
                "steps_completed": r[4],
                "steps_total": r[5],
                "steps_skipped": r[6] or 0,
                "steps_failed": r[7] or 0,
            }
        # Last 10 runs per job (ordered oldest to newest for sparkline rendering)
        spark_rows = conn.execute(
            "SELECT job_name, status, duration_ms, started_at FROM ("
            "  SELECT job_name, status, duration_ms, started_at, "
            "    ROW_NUMBER() OVER (PARTITION BY job_name ORDER BY started_at DESC) AS rn "
            "  FROM _havn.job_runs"
            ") WHERE rn <= 10 ORDER BY job_name, started_at"
        ).fetchall()
        for row in spark_rows:
            sparklines.setdefault(row[0], []).append({
                "status": row[1],
                "duration_ms": row[2],
                "started_at": stamp(row[3]),
            })
    except Exception:
        pass
    from havn.engine.pipeline_alerts import alerts_of, who_is_told

    config = _get_config()
    tested = config.quality.unit_tests_before_build
    next_runs = _next_runs(jobs, {name: run["started_at"] for name, run in last_runs.items()})
    result = []
    for job in jobs:
        schedules = job.schedules or ([job.cron] if job.cron else [])
        result.append({
            "name": job.name,
            "target": job.target,
            "targets": job.targets or [job.target],
            "exclude": job.exclude,
            "resolve": job.resolve,
            "cron": job.cron,
            "schedules": schedules,
            "tags": job.tags,
            "enabled": job.enabled,
            "notify": job.notify,
            "told": who_is_told(alerts_of(config.alerts, job.notify)),
            "timezone": job.timezone,
            "runs_in": _runs_in(job, config),
            "retry": job.retry,
            "retry_delay": job.retry_delay,
            "timeout_minutes": job.timeout_minutes,
            "full_refresh": job.full_refresh,
            "unit_tests": tested if job.unit_tests is None else job.unit_tests,
            "description": job.description,
            "file": job.file_path.name,
            "sparkline": sparklines.get(job.name, []),
            "last_run": last_runs.get(job.name),
            "next_run": next_runs.get(job.name),
        })
    if streams:
        from havn.engine.scheduler import get_scheduled_streams

        planned = {s["name"]: s for s in get_scheduled_streams(project_dir)}
        for name, stream in config.streams.items():
            kept_as = f"stream ({name})"
            result.append({
                "kind": "stream", "name": name, "description": stream.description, "enabled": True, "tags": [],
                "targets": [f"{step.action}: {', '.join(step.targets) or 'all'}" for step in stream.steps],
                "schedules": [stream.schedule] if stream.schedule else [],
                "runs_in": _runs_in(stream, config), "file": "project.yml",
                "sparkline": sparklines.get(kept_as, []), "last_run": last_runs.get(kept_as),
                "next_run": planned.get(name, {}).get("next_run"),
            })
    return result


@router.post("/api/jobs/plan")
def plan_of(req: JobPlanRequest, request: Request, conn: DbConnReadOnly):
    """What a job with these targets would run now, before it is saved."""
    _require_permission(request, "read")
    from havn.engine.orchestration import preview_plan

    project_dir = _get_project_dir()
    if not req.targets:
        raise HTTPException(400, "Must provide 'targets'")
    return preview_plan(req.targets, _get_dag(project_dir), project_dir, conn=conn,
                        resolve=req.resolve, exclude=req.exclude or None)


@router.get("/api/jobs/{name}")
def get_job(name: str, request: Request, conn: DbConnReadOnly):
    _require_permission(request, "read")
    from havn.engine.orchestration import (
        _find_job,
        discover_jobs,
        ensure_job_runs_table,
        preview_plan,
    )

    project_dir = _get_project_dir()
    ensure_job_runs_table(conn)
    job = _find_job(project_dir, name)
    if not job:
        raise HTTPException(404, f"Job '{name}' not found")
    dag = _get_dag(project_dir)
    plan = preview_plan(
        job.targets or [job.target], dag, project_dir, conn=conn,
        resolve=job.resolve, exclude=job.exclude or None,
    )
    schedules = job.schedules or ([job.cron] if job.cron else [])
    # Fetch last successful fire for interval-schedule next-run computation
    last_fire_iso = None
    try:
        row = conn.execute(
            "SELECT started_at FROM _havn.job_runs WHERE job_name = ? "
            "ORDER BY started_at DESC LIMIT 1",
            [job.name],
        ).fetchone()
        if row and row[0]:
            last_fire_iso = stamp(row[0])
    except Exception:
        pass
    return {
        "name": job.name,
        "target": job.target,
        "targets": job.targets,
        "resolve": job.resolve,
        "cron": job.cron,
        "schedules": schedules,
        "tags": job.tags,
        "enabled": job.enabled,
        "description": job.description,
        "retry": job.retry,
        "retry_delay": job.retry_delay,
        "timeout_minutes": job.timeout_minutes,
        "full_refresh": job.full_refresh,
        "unit_tests": _get_config().quality.unit_tests_before_build if job.unit_tests is None else job.unit_tests,
        "notify": job.notify,
        "timezone": job.timezone,
        "runs_in": _runs_in(job, _get_config()),
        "file": job.file_path.name,
        "next_run": _next_runs(discover_jobs(project_dir, problems=[]), {job.name: last_fire_iso}).get(job.name),
        "plan": plan,
    }


@router.get("/api/jobs/{name}/plan")
def get_job_plan(name: str, request: Request, conn: DbConnReadOnly):
    _require_permission(request, "read")
    from havn.engine.orchestration import _find_job, preview_plan

    project_dir = _get_project_dir()
    job = _find_job(project_dir, name)
    if not job:
        raise HTTPException(404, f"Job '{name}' not found")
    dag = _get_dag(project_dir)
    return preview_plan(
        job.targets or [job.target], dag, project_dir, conn=conn,
        resolve=job.resolve, exclude=job.exclude or None,
    )


@router.post("/api/jobs/{name}/run")
def run_job(name: str, request: Request, conn: DbConn, force: bool = False):
    """Start a job. Unchanged models are skipped unless ``force``.

    The job's script steps run for the requesting user (governed if masking
    or row policies apply to them).
    """
    user = _require_permission(request, "execute")
    from havn.engine.orchestration import (
        _find_job,
        ensure_job_runs_table,
        execute_job,
        resolve_execution_plan,
    )

    project_dir = _get_project_dir()
    ensure_job_runs_table(conn)
    job = _find_job(project_dir, name)
    if not job:
        raise HTTPException(404, f"Job '{name}' not found")
    dag = _get_dag(project_dir)
    plan = resolve_execution_plan(
        job.targets or [job.target], dag, project_dir, conn=conn,
        resolve=job.resolve, exclude=job.exclude or None,
    )

    # Through the pipeline SSE infrastructure, so the UI sees live output and
    # the job holds the run gate: it never overlaps another UI run or a
    # scheduled one (it used to start anyway, without output, when busy).
    from havn.server.routes.pipeline import _start_operation, _emit, _finish_operation

    def _run_with_sse():
        from havn.server.deps import _get_shared_conn

        cursor = None
        try:
            cursor = cursor_for(_get_shared_conn())
            execute_job(job, plan, cursor, project_dir, trigger="manual", emit=_emit, force=force,
                        run_as=user)
        except Exception as e:
            logger.error("Job '%s' failed: %s", name, e)
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                except Exception:
                    pass
            _finish_operation()

    result = _start_operation("job", f"Job: {name}", _run_with_sse, ())
    if result.get("status") == "already_running":
        raise HTTPException(409, result.get("message") or "An operation is already running.")
    return {"status": "started", "job": name, "steps": len(plan.steps)}

@router.post("/api/jobs")
def create_job(req: CreateJobRequest, request: Request):
    _require_permission(request, "write")
    from havn.engine.orchestration import save_job

    project_dir = _get_project_dir()
    data = req.model_dump(exclude_none=True)
    _check_settings(data)
    if not (data.get("timezone") or "").strip():
        data.pop("timezone", None)
    # Must have at least one of target/targets
    if not data.get("targets") and not data.get("target"):
        raise HTTPException(400, "Must provide 'targets' (list) or 'target' (string)")
    try:
        path = save_job(project_dir, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"status": "created", "file": path.name}


@router.patch("/api/jobs/{name}")
def update_job(name: str, req: UpdateJobRequest, request: Request):
    _require_permission(request, "write")
    from havn import yamlio
    from havn.engine.orchestration import _find_job
    from havn.engine.orchestration.jobs import leave_out_defaults, one_key_each

    project_dir = _get_project_dir()
    job = _find_job(project_dir, name)
    if not job:
        raise HTTPException(404, f"Job '{name}' not found")
    # Edited in place: comments and formatting in the job file survive. An
    # exception inside the block (a bad schedule) leaves the file untouched.
    try:
        with yamlio.edit_yaml(job.file_path) as data:
            updates = req.model_dump(exclude_none=True)
            _check_settings(updates)
            # Sent empty, these two go back to what holds when the file does not say.
            for key in ("retry", "timezone"):
                if key in req.model_fields_set and updates.get(key) in (None, ""):
                    updates.pop(key, None)
                    yamlio.delete_key(data, key)
            if updates.get("targets") == []:
                raise HTTPException(400, "A job must have at least one target")
            if "schedules" in updates or "cron" in updates:
                new_schedules = updates["schedules"] if "schedules" in updates else [c for c in [updates["cron"]] if c]
                from havn.engine.orchestration import after_problem, discover_jobs, is_valid_schedule
                from havn.engine.orchestration.schedules import schedule_problem

                for sched in new_schedules:
                    # The shared validator: checks every cron field and accepts
                    # "every N unit" intervals, which a 5-token count rejected.
                    if not is_valid_schedule(sched):
                        raise HTTPException(400, f"The schedule {sched!r} cannot be used: {schedule_problem(sched)}")
                problem = after_problem(job.name, new_schedules, discover_jobs(project_dir, problems=[]))
                if problem:
                    raise HTTPException(400, f"The job cannot be saved: {problem}")
            for one, many in (("target", "targets"), ("cron", "schedules")):
                # The one of the pair that is sent is the one that holds.
                if one in updates and many not in updates and many in data:
                    updates[many] = [updates.pop(one)] if updates[one] else []
            leave_out_defaults(data, updates, unit_tests=_get_config().quality.unit_tests_before_build)
            for key, value in updates.items():
                yamlio.set_value(data, key, value)
            one_key_each(data)
    except yamlio.YamlLoadError as e:
        raise HTTPException(400, str(e))
    return {"status": "updated", "file": job.file_path.name}


@router.delete("/api/jobs/{name}")
def delete_job_endpoint(name: str, request: Request):
    _require_permission(request, "write")
    from havn.engine.orchestration import delete_job

    project_dir = _get_project_dir()
    if not delete_job(project_dir, name):
        raise HTTPException(404, f"Job '{name}' not found")
    return {"status": "deleted"}


@router.get("/api/jobs/{name}/history")
def get_job_history(name: str, request: Request, conn: DbConnReadOnly, limit: PageLimit = 50):
    user = _require_permission(request, "read")
    from havn.engine.orchestration import ensure_job_runs_table

    ensure_job_runs_table(conn)
    rows = conn.execute(
        "SELECT id, job_name, status, steps_total, steps_completed, steps_failed, "
        "steps_skipped, duration_ms, trigger, started_at, finished_at, error, step_details "
        "FROM _havn.job_runs WHERE job_name = ? ORDER BY started_at DESC LIMIT ?",
        [name, limit],
    ).fetchall()
    return _runs_shown_to(user, conn, [_run_row_to_dict(r) for r in rows])


# --- Job Runs endpoints ---


@router.get("/api/job-runs")
def list_job_runs(
    request: Request,
    conn: DbConnReadOnly,
    limit: PageLimit = 50,
    job: str | None = None,
):
    user = _require_permission(request, "read")
    from havn.engine.orchestration import ensure_job_runs_table

    ensure_job_runs_table(conn)
    query = (
        "SELECT id, job_name, status, steps_total, steps_completed, steps_failed, "
        "steps_skipped, duration_ms, trigger, started_at, finished_at, error, step_details "
        "FROM _havn.job_runs"
    )
    params: list = []
    if job:
        query += " WHERE job_name = ?"
        params.append(job)
    query += " ORDER BY started_at DESC LIMIT ?"
    params.append(limit)
    rows = conn.execute(query, params).fetchall()
    return _runs_shown_to(user, conn, [_run_row_to_dict(r) for r in rows])


@router.get("/api/job-runs/{run_id}")
def get_job_run(run_id: str, request: Request, conn: DbConnReadOnly):
    user = _require_permission(request, "read")
    from havn.engine.orchestration import ensure_job_runs_table

    ensure_job_runs_table(conn)
    rows = conn.execute(
        "SELECT id, job_name, status, steps_total, steps_completed, steps_failed, "
        "steps_skipped, duration_ms, trigger, started_at, finished_at, error, step_details "
        "FROM _havn.job_runs WHERE id = ?",
        [run_id],
    ).fetchall()
    if not rows:
        raise HTTPException(404, "Run not found")
    from havn.engine.run_origin import origins

    run = _runs_shown_to(user, conn, [_run_row_to_dict(rows[0])])[0]
    return {**run, "code": origins(conn, [run_id]).get(run_id, {}).get("code")}


@router.get("/api/step-preview/{schema_name}/{table_name}")
def get_step_preview(
    schema_name: str, table_name: str, request: Request, conn: DbConnReadOnly, limit: PageLimit = 10
):
    """Return a small sample of rows from a model table for inline preview.

    Masking policies are applied so non-exempt users never see raw PII.
    """
    user = _require_permission(request, "read")
    import re

    from havn.server.deps import _govern

    # Validate identifiers to prevent injection
    ident_re = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
    if not ident_re.match(schema_name) or not ident_re.match(table_name):
        raise HTTPException(400, "Invalid schema or table name")
    limit = min(max(limit, 1), 50)
    fqn = f"{schema_name}.{table_name}"
    governed = _govern(f"SELECT * FROM {fqn} LIMIT {limit}", user, conn)
    try:
        result = conn.execute(governed.sql)
        columns = [desc[0] for desc in result.description]
        rows = [[serialize_value(v) for v in row] for row in result.fetchall()]
        rows = governed.post_mask(columns, rows, conn)
        return {"columns": columns, "rows": rows, "table": fqn}
    except Exception as e:
        raise HTTPException(404, f"Table not found: {fqn} ({e})")


@router.post("/api/job-runs/{run_id}/cancel")
def cancel_job_run_endpoint(run_id: str, request: Request, conn: DbConn):
    _require_permission(request, "execute")
    from havn.engine.orchestration import cancel_job_run

    if not cancel_job_run(run_id):
        raise HTTPException(404, "Run not found or not running")
    conn.execute(
        "UPDATE _havn.job_runs SET status = 'cancelled' WHERE id = ? AND status = 'running'",
        [run_id],
    )
    return {"status": "cancelled"}

"""Running a job: its steps, retries, timeout, cancellation, alerts and what follows it."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .jobs import Job, JobResult, ensure_job_runs_table, tries_again
from .plan import ExecutionPlan

logger = logging.getLogger("havn.orchestration")


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


# What stops each running job
_cancel_flags: dict[str, threading.Event] = {}


def _cancelled(run_id: str) -> bool:
    flag = _cancel_flags.get(run_id)
    return flag is not None and flag.is_set()


def _interruptible_sleep(seconds: float, run_id: str, start: float, timeout_ms: int) -> str:
    """Sleep in small increments, returning early on cancel or timeout.

    Returns:
        "cancelled" if the cancel flag fires,
        "timeout" if the job timeout is reached,
        "ok" if the sleep completed normally.
    """
    end = time.perf_counter() + seconds
    while True:
        if _cancelled(run_id):
            return "cancelled"
        if int((time.perf_counter() - start) * 1000) > timeout_ms:
            return "timeout"
        remaining = end - time.perf_counter()
        if remaining <= 0:
            return "ok"
        time.sleep(min(0.5, remaining))


# build_one_model statuses as job step statuses. Skipped steps do not fail
# the job; a model blocked by a failed upstream is skipped, as it is when
# an earlier step errors.
_JOB_STEP_STATUS = {
    "built": "success",
    "inlined": "success",
    "skipped": "skipped",
    "skipped_upstream_blocked": "skipped",
    "source_stale": "skipped",
    "error": "error",
    "assertion_failed": "error",
    "policy_denied": "error",
    "cancelled": "cancelled",
}


def _tests_step(tested: list, duration_ms: int) -> dict:
    """The unit tests as the step before the first one. They count in no total: a test that fails holds its model back."""
    failed = [r for r in tested if r.status != "pass"]
    step = {"step": 0, "type": "test", "target": "unit tests", "status": "error" if failed else "success", "duration_ms": duration_ms,
            "log_output": "\n".join(f"{'passed' if r.status == 'pass' else 'failed'}  {r.model}: {r.name}" for r in tested)}
    if failed:
        step["error"] = "; ".join(f"{r.model}, {r.name}: {r.message}" for r in failed)
    return step


def execute_job(
    job: Job,
    plan: ExecutionPlan,
    conn,
    project_dir: Path,
    trigger: str = "manual",
    emit: Callable | None = None,
    force: bool = False,
    run_as=None,
) -> JobResult:
    """Execute a job's plan step by step, logging to _havn.job_runs.

    ``run_as`` is the user who started the job from the UI or API: its
    script steps run governed for them if masking or row policies apply
    (see ``runner.run_script``). Scheduled runs pass None and run as the
    system. The job stops when the operation it is part of is cancelled
    (:mod:`havn.engine.run_origin`): what runs then is broken off, script or model.

    Transform steps are built by ``build_one_model``, as ``havn transform``
    builds them: every model is rebuilt when ``force`` or the job's
    ``full_refresh`` (the default) is set, otherwise an unchanged model is
    skipped unless a parent was rebuilt earlier in the job; assertions run and a failed error
    assertion blocks everything downstream, and tables are profiled for
    anomaly detection. Jobs used to call ``execute_model`` directly, so a
    scheduled job rebuilt every model and never ran a single ``@assert``.
    """
    from havn.engine.database import log_run
    from havn.engine.run_origin import current
    from havn.engine.runner import run_script
    from havn.engine.transform.discovery import (
        _compute_upstream_hash,
        blocked_models,
        build_dag,
        discover_all_models,
    )
    from havn.engine.transform.orchestration import (
        build_one_model,
        console,
        detect_run_anomalies,
        refused_models,
    )

    def _print_failure(target: str, error: str) -> None:
        # Scripts and models that fail while running print their own "fail"
        # line; these are the failures that never got to run.
        from rich.markup import escape

        console.print(f"  [red]fail[/red]  [bold]{escape(target)}[/bold]: {escape(error)}")

    ensure_job_runs_table(conn)
    force = force or job.full_refresh

    # Insert initial run row
    run_id = conn.execute("SELECT gen_random_uuid()::VARCHAR").fetchone()[0]
    try:
        rel_path = job.file_path.relative_to(project_dir).as_posix()
    except (ValueError, AttributeError):
        rel_path = str(job.file_path)
    conn.execute(
        "INSERT INTO _havn.job_runs (id, job_name, job_file, target, status, steps_total, trigger) "
        "VALUES (?, ?, ?, ?, 'running', ?, ?)",
        [run_id, job.name, rel_path, job.target, len(plan.steps), trigger],
    )

    result = JobResult(job_name=job.name, steps_total=len(plan.steps), run_id=run_id)
    origin = current()
    cancel = _cancel_flags[run_id] = origin.cancel if origin is not None else threading.Event()
    start = time.perf_counter()
    timeout_ms = job.timeout_minutes * 60 * 1000
    failed_targets: set[str] = set()

    def _remaining_s() -> float:
        # A script step gets what is left of the job budget as its own
        # timeout; the job timeout used to be checked only between steps,
        # so one hung script ran for run_script's 2-hour default.
        return max(1.0, (timeout_ms - (time.perf_counter() - start) * 1000) / 1000)

    def _emit(event_type: str, data: dict) -> None:
        if emit is not None:
            try:
                emit(event_type, data)
            except Exception:
                pass

    _emit("start", {
        "operation": "job",
        "label": f"Job: {job.name}",
        "total": len(plan.steps),
        "pipeline_run_id": run_id,
    })

    # Run span, per-step spans and the end-of-run perf checks (regressions,
    # retention). Entered by hand so the long body below keeps its shape;
    # closed in the finally with whatever exception is in flight.
    import contextlib
    import sys

    from havn.config import load_project
    from havn.engine.instrumentation import instrument_run, instrument_step
    from havn.engine.main_code import home_of
    from havn.engine.resource_manager import noted_waits, said_wait
    from havn.engine.snapshots import rewind_run

    instr = contextlib.ExitStack()
    instr.enter_context(instrument_run(
        conn, project_dir=project_dir, pipeline_run_id=run_id, kind="job", name=job.name,
        attributes={"havn.job.trigger": trigger, "havn.job.steps": len(plan.steps)}, trigger=trigger,
    ))

    rewind = instr.enter_context(rewind_run(
        home_of(project_dir), load_project(project_dir).rewind,
        f"scheduled:{job.name}" if trigger == "scheduled" else f"job:{job.name}",
    ))

    for problem in plan.problems:
        _print_failure(job.name, problem)

    try:
        # Build model map for transform steps
        models = discover_all_models(project_dir)
        dag_sorted = build_dag(models)
        model_map = {m.full_name: m for m in dag_sorted}
        # Compute upstream hashes
        for m in dag_sorted:
            m.upstream_hash = _compute_upstream_hash(m, model_map)

        # Transform bookkeeping shared across steps, as in a transform run:
        # statuses so far, models whose descendants must not build, and the
        # profiles anomaly detection compares at the end.
        transform_targets = [s.target for s in plan.steps if s.type == "transform"]
        model_results: dict[str, str] = rewind.results
        blocked: set[str] = blocked_models(conn) - set(transform_targets)
        run_profiles: dict[str, object] = {}
        tested: list = []
        testing = time.perf_counter()
        refused = refused_models(
            conn, [model_map[t] for t in transform_targets if t in model_map], project_dir,
            unit_tests=job.unit_tests, ran=tested,
        )
        if tested:
            result.step_details.append(_tests_step(tested, int((time.perf_counter() - testing) * 1000)))
        for full_name, (status, reason) in refused.items():
            model_results[full_name] = status
            blocked.add(full_name)
            _print_failure(full_name, reason)
            log_run(conn, "transform", full_name, "error", error=reason, pipeline_run_id=run_id)

        def _build(model) -> dict:
            with noted_waits() as waits:
                outcome = build_one_model(
                    conn, model, model_map, model_results, blocked,
                    force=force, project_dir=project_dir, pipeline_run_id=run_id,
                    rewind_config=rewind.config, run_id=rewind.run_id, run_profiles=run_profiles,
                )
            status = _JOB_STEP_STATUS.get(outcome.status, "error")
            if model.full_name in refused:
                outcome.error = refused[model.full_name][1]
            out = {
                "status": status,
                "duration_ms": outcome.duration_ms,
                "rows_affected": outcome.row_count,
                "checks": outcome.checks(),
            }
            if outcome.error:
                out["error"] = outcome.error
            if status == "success" and outcome.status == "built":
                rows = "view" if outcome.row_count is None else f"{outcome.row_count:,} rows"
                out["log_output"] = f"Built {model.full_name}: {rows} ({outcome.duration_ms}ms)"
            elif status == "skipped" and not outcome.error:
                out["log_output"] = f"Unchanged: {model.full_name}"
            else:
                out["log_output"] = outcome.error or outcome.status
            if waits:
                out["log_output"] += "\n" + said_wait(sum(t.waited_s for t in waits), waits[0].waited_for)
            return out

        for step in plan.steps:
            # Check cancellation
            if _cancelled(run_id):
                result.status = "cancelled"
                break

            # Check timeout
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            if elapsed_ms > timeout_ms:
                result.status = "timeout"
                result.error = f"Job exceeded timeout of {job.timeout_minutes} minutes"
                break

            # Skip if upstream failed (for transform steps)
            if step.type == "transform" and step.target in model_map:
                model = model_map[step.target]
                upstream_failed = any(d in failed_targets for d in model.depends_on)
                if upstream_failed:
                    result.step_details.append({
                        "step": step.step,
                        "type": step.type,
                        "target": step.target,
                        "status": "skipped",
                        "duration_ms": 0,
                        "rows_affected": 0,
                        "error": "Upstream dependency failed",
                        "log_output": "Skipped: upstream dependency failed",
                    })
                    result.steps_skipped += 1
                    failed_targets.add(step.target)  # propagate to further downstream
                    continue

            step_start = time.perf_counter()
            step_result: dict = {"step": step.step, "type": step.type, "target": step.target}
            step_span = instrument_step(run_id, step.target, step.type, {"havn.step.number": step.step})
            step_outcome = step_span.__enter__()

            # Capture previous row count for delta display
            prev_rows = None
            if step.type == "transform" and step.target in model_map:
                try:
                    pr = conn.execute(
                        "SELECT row_count FROM _havn.model_state WHERE model_path = ?",
                        [step.target],
                    ).fetchone()
                    if pr and pr[0] is not None:
                        prev_rows = pr[0]
                except Exception:
                    pass

            _emit("model_start", {
                "name": step.target,
                "action": step.type,
                "num": step.step,
            })

            try:
                if step.type in ("ingest", "export"):
                    script_path = project_dir / step.target
                    r = run_script(
                        conn,
                        script_path,
                        step.type,
                        timeout=_remaining_s(),
                        use_circuit_breaker=False,
                        pipeline_run_id=run_id,
                        run_as=run_as,
                        cancel=cancel,
                    )
                    if r.get("orphaned"):
                        step_result["orphaned"] = True
                    if r.get("timeout_reason") == "timeout":
                        step_result["budget_exhausted"] = True
                    step_result["status"] = r.get("status", "error")
                    step_result["duration_ms"] = r.get("duration_ms", 0)
                    step_result["rows_affected"] = r.get("rows_affected", 0)
                    step_result["log_output"] = r.get("log_output", "")
                    if r.get("error"):
                        step_result["error"] = r["error"]
                elif step.type == "transform":
                    model = model_map.get(step.target)
                    if model is None:
                        step_result["status"] = "error"
                        step_result["error"] = f"Model not found: {step.target}"
                        _print_failure(step.target, step_result["error"])
                        step_result["log_output"] = f"Model not found: {step.target}"
                        step_result["duration_ms"] = int((time.perf_counter() - step_start) * 1000)
                        log_run(
                            conn, "transform", step.target, "error",
                            error=step_result["error"], pipeline_run_id=run_id,
                        )
                    else:
                        step_result.update(_build(model))
                        if prev_rows is not None and step_result["status"] == "success":
                            step_result["previous_row_count"] = prev_rows
            except Exception as e:
                step_result["status"] = "error"
                step_result["error"] = str(e)
                step_result["log_output"] = str(e)
                _print_failure(step.target, str(e))
                step_result["duration_ms"] = int((time.perf_counter() - step_start) * 1000)
                if step.type == "transform":
                    try:
                        log_run(
                            conn, "transform", step.target, "error",
                            error=str(e), pipeline_run_id=run_id,
                        )
                    except Exception:
                        pass

            # Handle retries for failed steps. A model that built but failed
            # an assertion (or was denied by policy) is not retried: the
            # same inputs give the same result.
            retryable = step.type != "transform" or (
                model_results.get(step.target) == "error" and step.target not in refused)
            # A script still running after its timeout holds the connection:
            # retrying (or any later step) would race it.
            if step_result.get("orphaned"):
                retryable = False
            tries, wait = tries_again(job, step.type, trigger)
            if step_result.get("status") == "error" and retryable:
                for _attempt in range(tries):
                    sleep_outcome = _interruptible_sleep(
                        wait, run_id, start, timeout_ms
                    )
                    if sleep_outcome != "ok":
                        # Cancellation or timeout during retry wait — stop retrying
                        break
                    try:
                        if step.type in ("ingest", "export"):
                            r = run_script(
                                conn,
                                project_dir / step.target,
                                step.type,
                                timeout=_remaining_s(),
                                use_circuit_breaker=False,
                                pipeline_run_id=run_id,
                                run_as=run_as,
                                cancel=cancel,
                            )
                            if r.get("orphaned"):
                                step_result["orphaned"] = True
                                break
                            if r.get("timeout_reason") == "timeout":
                                step_result["budget_exhausted"] = True
                                break
                            if r.get("status") == "success":
                                step_result["status"] = "success"
                                step_result["duration_ms"] = r.get("duration_ms", 0)
                                step_result["rows_affected"] = r.get("rows_affected", 0)
                                step_result["log_output"] = r.get("log_output", "")
                                step_result.pop("error", None)
                                break
                        elif step.type == "transform" and step.target in model_map:
                            # A retry is a fresh attempt: forget the failure
                            # so build_one_model does not report it again.
                            model_results.pop(step.target, None)
                            blocked.discard(step.target)
                            retried = _build(model_map[step.target])
                            if retried["status"] == "success":
                                step_result.pop("error", None)
                                step_result.update(retried)
                                break
                    except Exception:
                        pass

            result.step_details.append(step_result)
            if step_result.get("status") == "error":
                step_outcome["error"] = str(step_result.get("error") or "step failed")
            step_outcome["attributes"] = {
                "havn.step.status": step_result.get("status"),
                "havn.step.rows": step_result.get("rows_affected"),
            }
            step_span.__exit__(None, None, None)

            _emit("model_end", {
                "name": step.target,
                "action": step.type,
                "status": step_result.get("status", "error"),
                "duration_ms": step_result.get("duration_ms", 0),
                "row_count": step_result.get("rows_affected", 0),
                "error": step_result.get("error"),
                "checks": step_result.get("checks"),
                "num": step.step,
            })

            if step_result.get("orphaned"):
                # The orphaned script still uses `conn`; write the job's own
                # bookkeeping through a cursor (a separate connection to the
                # same database) so it does not race it.
                conn = conn.cursor()

            status = step_result.get("status")
            if status == "success":
                result.steps_completed += 1
            elif status == "error":
                result.steps_failed += 1
                failed_targets.add(step.target)
            elif status in ("skipped", "cancelled"):
                result.steps_skipped += 1
            else:
                # Unknown status — treat as a failure so totals stay consistent
                result.steps_failed += 1
                failed_targets.add(step.target)

            # Update progress in DB
            try:
                conn.execute(
                    "UPDATE _havn.job_runs SET steps_completed = ?, steps_failed = ?, "
                    "steps_skipped = ?, step_details = ? WHERE id = ?",
                    [
                        result.steps_completed,
                        result.steps_failed,
                        result.steps_skipped,
                        json.dumps(result.step_details),
                        run_id,
                    ],
                )
            except Exception as e:
                logger.debug("Progress update failed: %s", e)

            # Out of budget, or a script that cannot be stopped still owns
            # the connection: no later step may start.
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            if step_result.get("status") == "error" and (
                step_result.get("orphaned")
                or step_result.get("budget_exhausted")
                or elapsed_ms > timeout_ms
            ):
                result.status = "timeout"
                result.error = f"Job exceeded timeout of {job.timeout_minutes} minutes"
                if step_result.get("orphaned"):
                    result.error = (
                        f"{step.target} timed out and is still running; "
                        "the remaining steps were not started"
                    )
                break

        if result.status == "running" and any(d.get("status") == "cancelled" for d in result.step_details):
            result.status = "cancelled"
        detect_run_anomalies(conn, run_profiles, project_dir)

        # Final status
        rewind.cut_short = result.status in ("cancelled", "timeout")
        if result.status == "running":
            result.status = "failure" if result.steps_failed > 0 or plan.problems else "success"
        if plan.problems:
            result.error = "; ".join(x for x in (result.error, *plan.problems) if x)
        run_after_job(job, result, conn, home_of(project_dir))
        _send_morning_mail(job, trigger, result, conn, home_of(project_dir))
        result.duration_ms = int((time.perf_counter() - start) * 1000)

        # The run says itself why it failed, and not only one of its steps.
        # The alert below names the steps only: an error can quote a value.
        why = result.error
        if not why and result.status == "failure":
            why = next((f"{d['target']}: {d['error']}" for d in result.step_details
                        if d.get("status") == "error" and d.get("error") and d["type"] != "test"), None)

        # Update final run row.
        # WHERE clause ensures we don't overwrite a row that was cancelled out-of-band
        # by cancel_job_run_endpoint between the cancel flag set and this write.
        try:
            conn.execute(
                "UPDATE _havn.job_runs SET status = ?, finished_at = current_timestamp, "
                "duration_ms = ?, error = ?, step_details = ?, "
                "steps_completed = ?, steps_failed = ?, steps_skipped = ? "
                "WHERE id = ? AND (status != 'cancelled' OR ? = 'cancelled')",
                [
                    result.status,
                    result.duration_ms,
                    why,
                    json.dumps(result.step_details),
                    result.steps_completed,
                    result.steps_failed,
                    result.steps_skipped,
                    run_id, result.status,
                ],
            )
        except Exception as e:
            logger.debug("Final run update failed: %s", e)

        _alert_job_result(job, result, conn, project_dir)

        _emit("complete", {
            "stream": f"job:{job.name}",
            "status": result.status,
            "duration_seconds": round(result.duration_ms / 1000, 1),
            "pipeline_run_id": run_id,
        })
    finally:
        _cancel_flags.pop(run_id, None)
        try:
            instr.__exit__(*sys.exc_info())
        except Exception as e:
            logger.debug("Job instrumentation failed to close: %s", e)

    return result


#: What an ``after:`` entry of a job file can start, by the part before the
#: colon: ``module:function``, called as ``(conn, project_dir, id, result)``.
#: Job files name entries of this table and never code of their own.
AFTER_JOB = {
    "meeting_report": "havn.engine.wizard.meeting_schedule:after_job",
}


def run_after_job(job: Job, result: JobResult, conn, project_dir: Path) -> None:
    """Run the job's ``after:`` entries. One that fails makes the job a failure, and the others still run."""
    from importlib import import_module

    for entry in job.after:
        kind, _, arg = entry.partition(":")
        try:
            module, _, name = AFTER_JOB[kind].partition(":")
            getattr(import_module(module), name)(conn, project_dir, arg, result)
        except Exception as e:  # noqa: BLE001 - recorded on the run
            logger.warning("After job %s: %s failed", job.name, entry, exc_info=True)
            why = "not something havn can do" if isinstance(e, KeyError) and kind not in AFTER_JOB else str(e)
            if result.status == "success":
                result.status = "failure"
            result.error = "; ".join(x for x in (result.error, f"after: {entry}: {why}") if x)


def _send_morning_mail(job: Job, trigger: str, result: JobResult, conn, project_dir: Path) -> None:
    from havn.engine.wizard import morning

    morning.after_job(job, trigger, result, conn, project_dir)


def _alert_job_result(job: Job, result: JobResult, conn, project_dir: Path) -> None:
    """Send the pipeline success/failure alert for a finished job, to the channels it has in ``notify`` or the project's.

    Every job run (scheduled, CLI, web UI) ends in ``execute_job``, so this
    is the one place they all alert from. ``alerts.on_failure`` covers
    ``failure`` and ``timeout``; a cancelled run was stopped by a person and
    sends nothing. Never raises.
    """
    if result.status == "cancelled":
        return
    try:
        from havn.config import load_project
        from havn.engine.pipeline_alerts import alerts_of, send_pipeline_alert

        alerts = alerts_of(load_project(project_dir).alerts, job.notify)
        ok = result.status == "success"
        error = result.error
        if not ok and not error:
            failed = [d.get("target") for d in result.step_details if d.get("status") == "error" and d.get("type") != "test"]
            error = f"{result.steps_failed} step(s) failed" + (f": {', '.join(failed[:5])}" if failed else "")
        send_pipeline_alert(
            alerts, f"job:{job.name}", ok=ok,
            duration_s=round(result.duration_ms / 1000, 1), conn=conn, error=error,
            models_built=sum(
                1 for d in result.step_details
                if d.get("type") == "transform" and d.get("status") == "success"
            ),
        )
    except Exception as exc:
        logger.warning("Job alert for %s could not be sent: %s", job.name, exc)


def cancel_job_run(run_id: str) -> bool:
    """Signal a running job to cancel."""
    if run_id in _cancel_flags:
        _cancel_flags[run_id].set()
        return True
    return False

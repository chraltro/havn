"""Running a job: its steps, retries, timeout, cancellation, alerts and what follows it."""

from __future__ import annotations

import contextlib
import json
import logging
import sys
import threading
import time
from collections.abc import Callable
from importlib import import_module
from pathlib import Path

import duckdb

from havn.engine.database import ensure_meta_table
from havn.engine.instrumentation import instrument_run, instrument_step
from havn.engine.main_code import home_of
from havn.engine.run_origin import current

from .jobs import Job, JobResult, tries_again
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


def _ms_since(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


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
        if _ms_since(start) > timeout_ms:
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
    return _JobRun(job, plan, conn, project_dir, trigger, emit, force or job.full_refresh, run_as).execute()


def _print_failure(target: str, error: str) -> None:
    """Scripts and models that fail while running print their own "fail"
    line; these are the failures that never got to run."""
    from rich.markup import escape

    from havn.engine.transform.orchestration import console

    console.print(f"  [red]fail[/red]  [bold]{escape(target)}[/bold]: {escape(error)}")


class _JobRun:
    """One run of a job, from its first row in the log to the alert at the end."""

    def __init__(self, job: Job, plan: ExecutionPlan, conn, project_dir: Path, trigger: str, emit: Callable | None,
                 force: bool, run_as) -> None:
        self.job, self.plan, self.conn, self.project_dir = job, plan, conn, project_dir
        self.trigger, self.listener, self.force, self.run_as = trigger, emit, force, run_as
        self.failed_targets: set[str] = set()

        # Transform bookkeeping shared across steps, as in a transform run:
        # models whose descendants must not build, those that may not build
        # at all, and the profiles anomaly detection compares at the end.
        self.model_map: dict = {}
        self.blocked: set[str] = set()
        self.refused: dict[str, tuple[str, str]] = {}
        self.run_profiles: dict[str, object] = {}

    def execute(self) -> JobResult:
        from havn.config import load_project
        from havn.engine.snapshots import rewind_run

        job = self.job
        self.run_id = self._log_start()
        self.result = JobResult(job_name=job.name, steps_total=len(self.plan.steps), run_id=self.run_id)
        origin = current()
        self.cancel = _cancel_flags[self.run_id] = origin.cancel if origin is not None else threading.Event()
        self.start = time.perf_counter()
        self.timeout_ms = job.timeout_minutes * 60 * 1000
        self._emit("start", operation="job", label=f"Job: {job.name}", total=len(self.plan.steps),
                   pipeline_run_id=self.run_id)

        # Run span, per-step spans and the end-of-run perf checks (regressions,
        # retention). Closed in the finally with whatever exception is in flight.
        instr = contextlib.ExitStack()
        instr.enter_context(instrument_run(
            self.conn, project_dir=self.project_dir, pipeline_run_id=self.run_id, kind="job", name=job.name,
            attributes={"havn.job.trigger": self.trigger, "havn.job.steps": len(self.plan.steps)}, trigger=self.trigger,
        ))
        self.rewind = instr.enter_context(rewind_run(
            home_of(self.project_dir), load_project(self.project_dir).rewind,
            f"scheduled:{job.name}" if self.trigger == "scheduled" else f"job:{job.name}",
        ))
        for problem in self.plan.problems:
            _print_failure(job.name, problem)

        try:
            self._prepare_models()
            self._run_steps()
            self._finish()
        finally:
            _cancel_flags.pop(self.run_id, None)
            try:
                instr.__exit__(*sys.exc_info())
            except Exception as e:
                logger.debug("Job instrumentation failed to close: %s", e)
        return self.result

    # -- before the first step ----------------------------------------------

    def _log_start(self) -> str:
        job = self.job
        ensure_meta_table(self.conn)
        run_id = self.conn.execute("SELECT gen_random_uuid()::VARCHAR").fetchone()[0]
        try:
            rel_path = job.file_path.relative_to(self.project_dir).as_posix()
        except (ValueError, AttributeError):
            rel_path = str(job.file_path)
        self.conn.execute(
            "INSERT INTO _havn.job_runs (id, job_name, job_file, target, status, steps_total, trigger) "
            "VALUES (?, ?, ?, ?, 'running', ?, ?)",
            [run_id, job.name, rel_path, job.target, len(self.plan.steps), self.trigger],
        )
        return run_id

    def _prepare_models(self) -> None:
        """Find the models, run the unit tests of those to build, and hold back the ones that may not be."""
        from havn.engine.database import log_run
        from havn.engine.transform.discovery import (
            blocked_models,
            build_dag,
            compute_upstream_hash,
            discover_all_models,
        )
        from havn.engine.transform.orchestration import refused_models

        dag_sorted = build_dag(discover_all_models(self.project_dir))
        self.model_map = {m.full_name: m for m in dag_sorted}
        for m in dag_sorted:
            m.upstream_hash = compute_upstream_hash(m, self.model_map)

        targets = [s.target for s in self.plan.steps if s.type == "transform"]
        self.blocked = blocked_models(self.conn) - set(targets)
        tested: list = []
        testing = time.perf_counter()
        self.refused = refused_models(
            self.conn, [self.model_map[t] for t in targets if t in self.model_map], self.project_dir,
            unit_tests=self.job.unit_tests, ran=tested,
        )
        if tested:
            self.result.step_details.append(_tests_step(tested, _ms_since(testing)))
        for full_name, (status, reason) in self.refused.items():
            self.rewind.results[full_name] = status
            self.blocked.add(full_name)
            _print_failure(full_name, reason)
            log_run(self.conn, "transform", full_name, "error", error=reason, pipeline_run_id=self.run_id)

    # -- the steps ----------------------------------------------------------

    def _run_steps(self) -> None:
        for step in self.plan.steps:
            if self.cancel.is_set():
                self.result.status = "cancelled"
                return
            if self._out_of_time():
                self._timed_out()
                return
            if self._waits_for_a_failure(step):
                continue
            done = self._run_step(step)
            if done.get("orphaned"):
                # The orphaned script still uses the connection; write the job's own
                # bookkeeping through a cursor (a separate connection to the
                # same database) so it does not race it.
                self.conn = self.conn.cursor()
            self._count(step, done.get("status"))
            self._save_progress()

            # Out of budget, or a script that cannot be stopped still owns
            # the connection: no later step may start.
            if done.get("status") == "error" and (
                    done.get("orphaned") or done.get("budget_exhausted") or self._out_of_time()):
                self._timed_out()
                if done.get("orphaned"):
                    self.result.error = (
                        f"{step.target} timed out and is still running; the remaining steps were not started")
                return

    def _waits_for_a_failure(self, step) -> bool:
        """Skip a model that reads one that failed."""
        model = self.model_map.get(step.target) if step.type == "transform" else None
        if model is None or not any(d in self.failed_targets for d in model.depends_on):
            return False
        self.result.step_details.append({
            "step": step.step,
            "type": step.type,
            "target": step.target,
            "status": "skipped",
            "duration_ms": 0,
            "rows_affected": 0,
            "error": "Upstream dependency failed",
            "log_output": "Skipped: upstream dependency failed",
        })
        self.result.steps_skipped += 1
        self.failed_targets.add(step.target)  # propagate to further downstream
        return True

    def _run_step(self, step) -> dict:
        done: dict = {"step": step.step, "type": step.type, "target": step.target}
        with instrument_step(self.run_id, step.target, step.type, {"havn.step.number": step.step}) as span:
            self._emit("model_start", name=step.target, action=step.type, num=step.step)
            self._first_try(step, done)
            if done.get("status") == "error" and self._may_try_again(step, done):
                self._try_again(step, done)
            self.result.step_details.append(done)
            if done.get("status") == "error":
                span["error"] = str(done.get("error") or "step failed")
            span["attributes"] = {
                "havn.step.status": done.get("status"),
                "havn.step.rows": done.get("rows_affected"),
            }
        self._emit(
            "model_end", name=step.target, action=step.type, status=done.get("status", "error"),
            duration_ms=done.get("duration_ms", 0), row_count=done.get("rows_affected", 0),
            error=done.get("error"), checks=done.get("checks"), num=step.step,
        )
        return done

    def _first_try(self, step, done: dict) -> None:
        from havn.engine.database import try_log_run

        started = time.perf_counter()
        rows_before = self._rows_before(step)
        try:
            done.update(self._attempt(step))
            if rows_before is not None and done["status"] == "success":
                done["previous_row_count"] = rows_before
        except Exception as e:
            done.update(status="error", error=str(e), log_output=str(e), duration_ms=_ms_since(started))
            _print_failure(step.target, str(e))
            if step.type == "transform":
                try_log_run(self.conn, "transform", step.target, "error", error=str(e), pipeline_run_id=self.run_id)

    def _rows_before(self, step) -> int | None:
        if step.type != "transform" or step.target not in self.model_map:
            return None
        try:
            found = self.conn.execute(
                "SELECT row_count FROM _havn.model_state WHERE model_path = ?", [step.target]).fetchone()
            return found[0] if found else None
        except duckdb.Error:
            return None

    def _attempt(self, step) -> dict:
        if step.type in ("ingest", "export"):
            return self._run_script(step)
        if step.type != "transform":
            return {}
        if step.target not in self.model_map:
            raise LookupError(f"Model not found: {step.target}")
        return self._build(self.model_map[step.target])

    def _run_script(self, step) -> dict:
        from havn.engine.runner import run_script

        # A script step gets what is left of the job budget as its own
        # timeout; the job timeout used to be checked only between steps,
        # so one hung script ran for run_script's 2-hour default.
        remaining_s = max(1.0, (self.timeout_ms - (time.perf_counter() - self.start) * 1000) / 1000)
        r = run_script(
            self.conn, self.project_dir / step.target, step.type,
            timeout=remaining_s, use_circuit_breaker=False,
            pipeline_run_id=self.run_id, run_as=self.run_as, cancel=self.cancel,
        )
        out = {
            "status": r.get("status", "error"),
            "duration_ms": r.get("duration_ms", 0),
            "rows_affected": r.get("rows_affected", 0),
            "log_output": r.get("log_output", ""),
        }
        if r.get("error"):
            out["error"] = r["error"]
        if r.get("orphaned"):
            out["orphaned"] = True
        if r.get("timeout_reason") == "timeout":
            out["budget_exhausted"] = True
        return out

    def _build(self, model) -> dict:
        from havn.engine.resource_manager import noted_waits, said_wait
        from havn.engine.transform.orchestration import build_one_model

        with noted_waits() as waits:
            outcome = build_one_model(
                self.conn, model, self.model_map, self.rewind.results, self.blocked,
                force=self.force, project_dir=self.project_dir, pipeline_run_id=self.run_id,
                rewind_config=self.rewind.config, run_id=self.rewind.run_id, run_profiles=self.run_profiles,
            )
        status = _JOB_STEP_STATUS.get(outcome.status, "error")
        if model.full_name in self.refused:
            outcome.error = self.refused[model.full_name][1]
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
        if outcome.reason and not outcome.error:
            out["log_output"] += f". {outcome.reason}"
        if waits:
            out["log_output"] += "\n" + said_wait(sum(t.waited_s for t in waits), waits[0].waited_for)
        return out

    def _may_try_again(self, step, done: dict) -> bool:
        if done.get("orphaned"):
            # A script still running after its timeout holds the connection:
            # retrying (or any later step) would race it.
            return False
        # A model that built but failed an assertion (or was denied by policy)
        # is not retried: the same inputs give the same result.
        return step.type != "transform" or (
            self.rewind.results.get(step.target) == "error" and step.target not in self.refused)

    def _try_again(self, step, done: dict) -> None:
        """Run a failed step again, as often as the job says. ``done`` changes only when a later try succeeds."""
        tries, wait = tries_again(self.job, step.type, self.trigger)
        for _ in range(tries):
            if _interruptible_sleep(wait, self.run_id, self.start, self.timeout_ms) != "ok":
                return  # stopped, or out of time, during the wait
            if step.type == "transform":
                # A retry is a fresh attempt: forget the failure
                # so build_one_model does not report it again.
                self.rewind.results.pop(step.target, None)
                self.blocked.discard(step.target)
            try:
                again = self._attempt(step)
            except Exception:
                continue
            for flag in ("orphaned", "budget_exhausted"):
                if again.get(flag):
                    done[flag] = True
                    return
            if again.get("status") == "success":
                done.pop("error", None)
                done.update(again)
                return

    def _count(self, step, status: str | None) -> None:
        if status == "success":
            self.result.steps_completed += 1
        elif status in ("skipped", "cancelled"):
            self.result.steps_skipped += 1
        else:
            # An unknown status counts as a failure so totals stay consistent
            self.result.steps_failed += 1
            self.failed_targets.add(step.target)

    # -- the end ------------------------------------------------------------

    def _finish(self) -> None:
        from havn.engine.transform.orchestration import detect_run_anomalies

        result, problems, home = self.result, self.plan.problems, home_of(self.project_dir)
        if result.status == "running" and any(d.get("status") == "cancelled" for d in result.step_details):
            result.status = "cancelled"
        detect_run_anomalies(self.conn, self.run_profiles, self.project_dir)

        self.rewind.cut_short = result.status in ("cancelled", "timeout")
        if result.status == "running":
            result.status = "failure" if result.steps_failed > 0 or problems else "success"
        if problems:
            result.error = "; ".join(x for x in (result.error, *problems) if x)
        run_after_job(self.job, result, self.conn, home)
        _look_into_new_rows(self.trigger, result, self.conn, home)
        _send_morning_mail(self.job, self.trigger, result, self.conn, home)
        result.duration_ms = _ms_since(self.start)
        self._log_end()
        _alert_job_result(self.job, result, self.conn, self.project_dir)
        self._emit("complete", stream=f"job:{self.job.name}", status=result.status,
                   duration_seconds=round(result.duration_ms / 1000, 1), pipeline_run_id=self.run_id)

    def _why(self) -> str | None:
        """The run says itself why it failed, and not only one of its steps.

        The alert names the steps only: an error can quote a value.
        """
        if self.result.error or self.result.status != "failure":
            return self.result.error
        return next((f"{d['target']}: {d['error']}" for d in self.result.step_details
                     if d.get("status") == "error" and d.get("error") and d["type"] != "test"), None)

    def _save_progress(self) -> None:
        r = self.result
        try:
            self.conn.execute(
                "UPDATE _havn.job_runs SET steps_completed = ?, steps_failed = ?, "
                "steps_skipped = ?, step_details = ? WHERE id = ?",
                [r.steps_completed, r.steps_failed, r.steps_skipped, json.dumps(r.step_details), self.run_id],
            )
        except Exception as e:
            logger.debug("Progress update failed: %s", e)

    def _log_end(self) -> None:
        # WHERE clause ensures we don't overwrite a row that was cancelled out-of-band
        # by cancel_job_run_endpoint between the cancel flag set and this write.
        r = self.result
        try:
            self.conn.execute(
                "UPDATE _havn.job_runs SET status = ?, finished_at = current_timestamp, "
                "duration_ms = ?, error = ?, step_details = ?, "
                "steps_completed = ?, steps_failed = ?, steps_skipped = ? "
                "WHERE id = ? AND (status != 'cancelled' OR ? = 'cancelled')",
                [r.status, r.duration_ms, self._why(), json.dumps(r.step_details),
                 r.steps_completed, r.steps_failed, r.steps_skipped, self.run_id, r.status],
            )
        except Exception as e:
            logger.debug("Final run update failed: %s", e)

    # -- on the way ---------------------------------------------------------

    def _emit(self, event_type: str, **data) -> None:
        if self.listener is not None:
            try:
                self.listener(event_type, data)
            except Exception:
                pass

    def _out_of_time(self) -> bool:
        return _ms_since(self.start) > self.timeout_ms

    def _timed_out(self) -> None:
        self.result.status = "timeout"
        self.result.error = f"Job exceeded timeout of {self.job.timeout_minutes} minutes"


#: What an ``after:`` entry of a job file can start, by the part before the
#: colon: ``module:function``, called as ``(conn, project_dir, id, result)``.
#: Job files name entries of this table and never code of their own.
AFTER_JOB = {
    "meeting_report": "havn.engine.wizard.meetings.meeting_schedule:after_job",
}


def run_after_job(job: Job, result: JobResult, conn, project_dir: Path) -> None:
    """Run the job's ``after:`` entries. One that fails makes the job a failure, and the others still run."""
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


def _look_into_new_rows(trigger: str, result: JobResult, conn, project_dir: Path) -> None:
    from havn.engine.wizard import row_advice

    row_advice.after_job(trigger, result, conn, project_dir)


def _send_morning_mail(job: Job, trigger: str, result: JobResult, conn, project_dir: Path) -> None:
    from havn.engine.wizard.meetings import morning_mail

    morning_mail.after_job(job, trigger, result, conn, project_dir)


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

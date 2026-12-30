"""The pipeline engine: the one executor behind every stream, pipeline and transform run.

Callers describe a run as a :class:`RunSpec` and hand it to
:func:`run_pipeline` with a warehouse connection and an event sink:

- ``havn stream`` and scheduled streams, through ``engine.stream_runner``
  (their own connection; the CLI renders the events with Rich);
- the web UI's stream, pipeline and transform runs and the blocking
  ``POST /api/stream/{name}``, through ``server.pipeline_runner`` (the
  server's shared connection; the events become the browser's SSE events).

So every entry point gets the same planning, the same model builds
(``build_one_model``, as ``havn transform``: change detection, the
``@source_freshness`` gate, assertions and blocking, profiling, perf
capture, lineage, Pipeline Rewind snapshots), the same pre-build validation
gate, retries, failure propagation, ``run_log`` / ``job_runs`` rows,
anomaly detection, webhook and alerts.

How a run is shaped:

- A stream's steps run in their listed order (``RunSpec.ordered``). Each
  step is a phase; a phase starts when the one before it has finished, and
  a failed phase stops the stream: every node of the later steps is
  reported as skipped with the failure as its reason, as ``havn stream``
  stops before its export step after a failed load or a rejected model.
  Inside a transform step the models build in parallel as soon as their own
  parents are done; the scripts and seeds of one step run one at a time, in
  name order, and a failed ingest script stops the rest of its step (data
  integrity).
- A selective pipeline (``RunSpec.ordered=False``) puts every selected seed,
  ingest script, model and export into one DAG and starts each node as soon
  as what it reads has loaded, so a failed load holds back only the models
  that read it (plus every export).

Progress goes to ``sink(event, data)``; see :func:`run_pipeline` for the
events. Nothing here imports from ``havn.server``.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from havn.engine.catalog_ddl import catalog_ddl
from havn.engine.instrumentation import instrument_run
from havn.engine.pipeline_phase import GATE_REFUSED, PhaseRun
from havn.engine.pipeline_plan import (
    STEP_ACTIONS as STEP_ACTIONS,
)
from havn.engine.pipeline_plan import (
    Phase,
    RunSpec,
    RunSpecError,
    default_workers,
    plan_run,
)
from havn.engine.pipeline_plan import (
    Step as Step,
)
from havn.engine.pipeline_plan import (
    stream_spec as stream_spec,
)
from havn.engine.write_queue import cursor_for

logger = logging.getLogger("havn.pipeline")

EventSink = Callable[[str, dict], None]

# --- results ----------------------------------------------------------------


@dataclass
class StepResult:
    """How one step of an ordered run went."""

    index: int
    action: str
    targets: list[str]
    ran: bool = False                   # False: not reached (an earlier step failed)
    ok: bool = True
    attempts: int = 1
    results: Any = None                 # transform/seed: {name: status}; scripts: [status]
    error: str | None = None


@dataclass
class RunResult:
    run_id: str
    status: str = "failed"              # "success", "failed" or "cancelled"
    duration_s: float = 0.0
    error: str | None = None
    crashed: bool = False               # the run itself broke off (not a node failure)
    steps: list[StepResult] = field(default_factory=list)
    nodes: list[dict] = field(default_factory=list)
    models_run: list[str] = field(default_factory=list)
    models_built: int = 0

    @property
    def ok(self) -> bool:
        return self.status == "success"


def send_stream_webhook(url: str, stream_name: str, status: str, duration_s: float) -> str | None:
    """POST the stream's completion to ``url``. Returns an error string, or None."""
    from urllib.request import Request, urlopen

    payload = json.dumps({
        "stream": stream_name,
        "status": status,
        "duration_seconds": duration_s,
        "timestamp": datetime.now().isoformat(),
    }).encode()
    try:
        req = Request(url, data=payload, headers={"Content-Type": "application/json"})
        urlopen(req, timeout=10)  # noqa: S310 - user-configured endpoint
        return None
    except Exception as e:
        return str(e)


# --- the run ----------------------------------------------------------------


@dataclass
class _Tally:
    has_error: bool = False
    cancelled: bool = False         # the run was stopped
    stopped: bool = False           # one of its steps was
    gate_failed: bool = False
    completed: int = 0
    failed: int = 0
    skipped: int = 0
    assertion_failed: int = 0
    built: int = 0
    models_run: list[str] = field(default_factory=list)


def run_pipeline(
    spec: RunSpec,
    project_dir: Path,
    config: Any,
    conn: Any,
    sink: EventSink | None = None,
    *,
    run_id: str | None = None,
    cancel: threading.Event | None = None,
    sleep: Callable[[float], Any] | None = None,
    max_workers: int | None = None,
) -> RunResult:
    """Run ``spec`` to completion against ``conn`` and return how it went.

    ``conn`` is the warehouse connection; every worker builds on its own
    cursor of it (``cursor_for``), so the server passes its shared
    connection and no second connection is opened. ``cancel`` stops the run,
    also in the middle of a node; ``sleep(delay)`` waits between retries (default: wait on
    ``cancel``). ``max_workers`` overrides :func:`default_workers`.

    Events, in order (``data`` fields in brackets):

    - ``run_start`` [run_id, total] once planned (not sent when planning failed);
    - ``step_start`` / ``step_end`` [index, action, targets / ok, error,
      attempts] around each step of an ordered run that is reached;
    - ``node_start`` [id, kind, name, num, materialized];
    - ``retry`` [kind, name, action, attempt, retries, delay];
    - ``validation`` [model, severity, message, line?] per gate finding;
    - ``node_end`` [id, kind, name, num, materialized, status, duration_ms,
      row_count, rows_affected, error, held]; ``status`` is the raw
      build_one_model / run_script / load_seed status, and ``held`` marks a
      node not run because of a failure above it;
    - ``gc`` [deleted] after Rewind garbage collection;
    - ``run_end`` [run_id, status, duration_s, error, crashed], exactly once;
    - ``webhook`` [url, error] and ``alert`` [results] after it.

    Never raises for a failing run; the result says how it ended.
    """
    run = PipelineRun(
        spec, Path(project_dir), config, conn, sink,
        run_id or str(uuid.uuid4()), cancel or threading.Event(), sleep,
        max_workers or default_workers(config),
    )
    return run.run()


class PipelineRun:
    """One run, from its plan to the alert after it. Each phase is a :class:`~havn.engine.pipeline_phase.PhaseRun`."""

    def __init__(self, spec, project_dir, config, conn, sink, run_id, cancel, sleep, max_workers):
        self.spec: RunSpec = spec
        self.project_dir: Path = project_dir
        self.config = config
        self.conn = conn
        self.sink = sink
        self.run_id: str = run_id
        self.cancel: threading.Event = cancel
        self.sleep = sleep
        self.max_workers: int = max(1, int(max_workers))
        self.tally = _Tally()
        self.result = RunResult(run_id=run_id)
        self.started = time.perf_counter()
        self.numbers: dict[str, int] = {}
        self.next_num = 1
        self.run_profiles: dict[str, object] = {}
        self.rewind_id: str | None = None
        self.ended = False
        self.notified = False

    # -- events --------------------------------------------------------------

    def emit(self, event: str, **data) -> None:
        if self.sink is None:
            return
        try:
            self.sink(event, data)
        except Exception as exc:
            logger.debug("Pipeline event handler failed on %s: %s", event, exc)

    def _end(self, status: str, error: str | None = None, *, crashed: bool = False) -> None:
        if self.ended:
            return
        self.ended = True
        r = self.result
        r.status = status
        r.error = error
        r.crashed = crashed
        r.duration_s = round(time.perf_counter() - self.started, 1)
        r.models_run = list(dict.fromkeys(self.tally.models_run))
        r.models_built = self.tally.built
        self.emit("run_end", run_id=self.run_id, status=status, duration_s=r.duration_s,
                  error=error, crashed=crashed)

    def wait(self, delay: float) -> bool:
        """Wait ``delay`` seconds between retries; True when cancelled meanwhile."""
        if self.sleep is not None:
            self.sleep(delay)
            return self.cancel.is_set()
        return self.cancel.wait(delay)

    def number(self, nid: str) -> int:
        if nid not in self.numbers:
            self.numbers[nid] = self.next_num
            self.next_num += 1
        return self.numbers[nid]

    # -- the run -------------------------------------------------------------

    def run(self) -> RunResult:
        main = cursor_for(self.conn)
        job_recorded = False
        try:
            try:
                phases = plan_run(self.spec, self.project_dir, self.config, main)
            except Exception as e:
                if not isinstance(e, RunSpecError):
                    logger.error("Pipeline run could not be planned: %s", e, exc_info=True)
                else:
                    logger.error("%s", e)
                self.tally.has_error = True
                self._end("failed", str(e), crashed=True)
                self._notify_once(main)
                return self.result
            if self.spec.ordered:
                self.result.steps = [StepResult(p.index, p.action, p.targets) for p in phases]
            total = sum(len(p.nodes) for p in phases)
            job_recorded = self._record_job_run(main, total)
            self.emit("run_start", run_id=self.run_id, total=total)
            if not total:
                self._end("success")
                return self.result
            self._execute(phases, main)
        except Exception as e:
            logger.error("Pipeline run failed: %s", e, exc_info=True)
            self.tally.has_error = True
            self._end("failed", str(e), crashed=True)
            # A run that broke off still tells the webhook and the alert
            # channels (once: it may have broken off after notifying).
            self._notify_once(main)
        finally:
            if job_recorded:
                self._finish_job_run()
            try:
                main.close()
            except Exception:
                pass
        return self.result

    def _execute(self, phases: list[Phase], main: Any) -> None:
        from havn.engine.database import ensure_meta_table

        spec = self.spec
        tally = self.tally
        # _havn tables come from the migrations, under their own lock.
        ensure_meta_table(main)

        # Every schema a worker writes to exists before the first worker
        # starts: two workers racing CREATE SCHEMA IF NOT EXISTS hit DuckDB's
        # catalog write-write conflict.
        models = [m for p in phases for m in p.models]
        kinds = {n.kind for p in phases for n in p.nodes.values()}
        schemas = {"landing", "bronze", "silver", "gold"} if kinds - {"transform"} else set()
        schemas |= {m.schema for m in models if m.schema}
        if "seed" in kinds:
            schemas.add("seeds")

        def create_schemas() -> None:
            for schema in sorted(schemas):
                main.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")

        # Through catalog_ddl: two runs of this process (scheduler
        # max_concurrent > 1) start together and create the same schemas.
        catalog_ddl(create_schemas)
        # The same race on the one _havn table a build creates lazily (every
        # other one it writes comes from ensure_meta_table above, and the perf
        # tables from instrument_run below, both before any worker starts):
        # save_model_lineage swallows the conflict, so a model lost its row.
        if models:
            from havn.engine.database import ensure_meta_table

            ensure_meta_table(main)
            self.rewind_id = self._start_rewind()

        crashed = True
        try:
            with instrument_run(
                main, project_dir=self.project_dir, pipeline_run_id=self.run_id,
                kind=spec.operation, name=spec.name or None, trigger=spec.job_trigger,
            ):
                carry = ""  # the failures of an earlier step, which stop the later ones
                first_error: str | None = None
                for phase in phases:
                    if self.cancel.is_set():
                        tally.cancelled = True
                        break
                    failures, step_error = PhaseRun(self, phase, main, carry).execute()
                    if tally.gate_failed or tally.cancelled:
                        break
                    if failures and not carry:
                        carry = ", ".join(sorted(set(failures)))
                        first_error = step_error
                if not tally.cancelled:
                    # Workers are done; nothing writes run_profiles any more.
                    from havn.engine.transform.orchestration import detect_run_anomalies

                    detect_run_anomalies(main, self.run_profiles, self.project_dir)
            crashed = False

            status = ("cancelled" if tally.cancelled else "failed" if tally.has_error
                      else "cancelled" if tally.stopped else "success")
            error = None
            if status == "failed":
                if tally.gate_failed:
                    error = GATE_REFUSED
                else:
                    error = first_error or f"{tally.failed} step(s) failed"

            if self.rewind_id:
                self._finish_rewind()
                self.rewind_id = None

            if spec.audit_resource:
                try:
                    from havn.engine.audit import log_audit

                    duration_s = round(time.perf_counter() - self.started, 1)
                    log_audit(main, user=(spec.user or {}).get("username", "anonymous"),
                              action="transform", resource=spec.audit_resource,
                              detail=f"{spec.audit_detail}: {status} in {duration_s}s")
                except Exception:
                    pass

            self._end(status, error)
            self._notify_once(main)
        finally:
            if self.rewind_id:
                self._finish_rewind(crashed=crashed)
                self.rewind_id = None

    # -- bookkeeping ---------------------------------------------------------

    def _record_job_run(self, main: Any, total: int) -> bool:
        """A job_runs row, so the run appears in Job Results."""
        if self.spec.job is None:
            return False
        try:
            from havn.engine.database import ensure_meta_table

            ensure_meta_table(main)
            job_name, job_file, target = self.spec.job
            main.execute(
                "INSERT INTO _havn.job_runs (id, job_name, job_file, target, status, steps_total, trigger) "
                "VALUES (?, ?, ?, ?, 'running', ?, ?)",
                [self.run_id, job_name, job_file, target, total, self.spec.job_trigger],
            )
            return True
        except Exception:
            logger.debug("Failed to insert job_run for %s", self.spec.label, exc_info=True)
            return False

    def _finish_job_run(self) -> None:
        tally = self.tally
        try:
            from havn.engine.database import ensure_meta_table

            cur = cursor_for(self.conn)
            try:
                ensure_meta_table(cur)
                status = "failure" if tally.has_error else (
                    "cancelled" if tally.cancelled or tally.stopped else "success")
                cur.execute(
                    "UPDATE _havn.job_runs SET status = ?, finished_at = current_timestamp, "
                    "duration_ms = ?, steps_completed = ?, steps_failed = ?, steps_skipped = ?, "
                    "error = ? WHERE id = ?",
                    [status, int((time.perf_counter() - self.started) * 1000),
                     tally.completed, tally.failed, tally.skipped, self.result.error, self.run_id],
                )
            finally:
                cur.close()
        except Exception:
            logger.debug("Failed to update job_run for %s", self.spec.label, exc_info=True)

    def _start_rewind(self) -> str | None:
        """A Pipeline Rewind run for this run's snapshots."""
        if not self.config.rewind.enabled:
            return None
        try:
            from havn.engine.snapshots import start_run

            with rewind_lock():
                return start_run(self.project_dir, trigger=self.spec.rewind_trigger)
        except Exception as e:
            logger.warning("Could not start a Rewind run: %s", e)
            return None

    def _finish_rewind(self, *, crashed: bool = False) -> None:
        tally = self.tally
        try:
            from havn.engine.snapshots import RewindConfig, finish_run, run_gc

            # As `havn transform`: failed on an error (or when the run itself
            # broke off or the gate refused it), partial when only assertions
            # failed or the run was cancelled, else success.
            hard = tally.failed - tally.assertion_failed
            status = (
                "failed" if (hard or crashed or tally.gate_failed)
                else "partial" if (tally.assertion_failed or tally.cancelled or tally.stopped)
                else "success"
            )
            rw = self.config.rewind
            with rewind_lock():
                finish_run(self.project_dir, self.rewind_id, status,
                           list(dict.fromkeys(tally.models_run)))
                deleted = run_gc(self.project_dir, RewindConfig(
                    enabled=rw.enabled, retention=rw.retention, max_storage=rw.max_storage,
                    dedup=rw.dedup, exclude=rw.exclude,
                ))
            if deleted:
                self.emit("gc", deleted=deleted)
        except Exception as e:
            logger.warning("Rewind bookkeeping failed: %s", e)

    def _notify_once(self, main: Any) -> None:
        """:meth:`_notify`, at most once per run, never raising."""
        if self.notified:
            return
        self.notified = True
        try:
            self._notify(main)
        except Exception as e:
            logger.warning("Pipeline notifications failed: %s", e)

    def _notify(self, main: Any) -> None:
        """The stream's webhook and the project's pipeline alert."""
        spec = self.spec
        r = self.result
        tally = self.tally
        if r.status == "cancelled":
            return
        ok = r.ok
        if spec.webhook_url:
            err = send_stream_webhook(spec.webhook_url, spec.name, "success" if ok else "failed",
                                      r.duration_s)
            if err:
                logger.warning("Webhook failed for stream %s: %s", spec.name, err)
            self.emit("webhook", url=spec.webhook_url, error=err)
        if spec.alert is None:
            return
        if spec.alert == "when_built":
            # `havn transform`: a failure alert when it failed, a success
            # alert only when it built something.
            if ok and not tally.built:
                return
            errors = tally.failed - tally.assertion_failed
            error = (r.error if r.crashed and r.error
                     else f"{errors} errors, {tally.assertion_failed} assertion failures")
        else:
            error = r.error or f"{tally.failed} step(s) failed"
        try:
            from havn.engine.pipeline_alerts import send_pipeline_alert

            sent = send_pipeline_alert(
                self.config.alerts, spec.alert_target or spec.name, ok=ok, duration_s=r.duration_s,
                conn=main, error=None if ok else error, models_built=tally.built,
            )
            if sent:
                self.emit("alert", results=sent)
        except Exception as e:
            logger.debug("Pipeline alert failed: %s", e)


def rewind_lock():
    """The lock around Pipeline Rewind's run bookkeeping and snapshot capture.

    ``build_one_model`` takes it around every snapshot capture; the engine
    takes it around starting, finishing and garbage-collecting a Rewind run,
    for every caller (CLI, scheduler, web UI). Rewind's metadata database is
    reached through per-call cursors (``snapshots._ensure_meta_db``), so the
    lock is not what keeps the connection safe across threads; it keeps GC
    from deleting files a capture is writing.
    """
    from havn.engine.transform.orchestration import SNAPSHOT_CAPTURE_LOCK

    return SNAPSHOT_CAPTURE_LOCK

"""Pipeline execution, streams, history, and scheduler endpoints."""

from __future__ import annotations

import logging
import time
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.clock import stamp
from havn.server.deps import (
    PageLimit,
    DbConn,
    DETAILS_KEPT_BACK,
    _checks_without_details,
    _counts_withheld,
    _details_withheld,
    DbConnReadOnlyOptional,
    _get_config,
    _get_project_dir,
    _is_governed,
    _require_permission,
    _without_withheld_counts,
    ensure_meta_table,
)
from havn.engine.run_origin import RUN_KEY, with_origins
from havn.engine.write_queue import cursor_for

logger = logging.getLogger("havn.server")

router = APIRouter()


# --- Pydantic models ---


class RunScriptRequest(BaseModel):
    script_path: str = Field(..., min_length=1, max_length=500)
    force: bool = False


class PreviewExportRequest(BaseModel):
    script_path: str = Field(..., min_length=1, max_length=500)
    #: The script as it stands in the editor, when that is not what is saved.
    source: str | None = Field(default=None, max_length=200_000)


class PipelineStartRequest(BaseModel):
    steps: list[str] = Field(default=["ingest", "transform", "export"])
    force: bool = False


# --- The run gate ---
#
# Every operation that writes to the warehouse holds the project's run gate
# (engine/run_gate.py) while it runs, exclusively: the scheduler's worker
# pool takes the same gate (shared) for its runs under `havn serve
# --schedule`, so a UI run and a scheduled run never overlap.


@contextmanager
def exclusive_run(label: str, *, stoppable: bool = False):
    """Hold the run gate for a blocking endpoint's run; HTTP 409 when busy.

    ``stoppable`` for a run that looks at its operation's ``cancel``
    (:mod:`havn.engine.run_origin`), as a script does.
    """
    from havn.engine.run_gate import GateBusy, gate_for
    from havn.engine.run_origin import started

    with started() as origin:
        taken = gate_for(_get_project_dir()).try_exclusive(label, origin=origin, stoppable=stoppable)
        if isinstance(taken, GateBusy):
            raise HTTPException(409, taken.message)
        try:
            yield
        finally:
            taken.release()


def _busy_response(busy) -> dict:
    """The "already running" answer, saying what holds the gate."""
    from havn.engine.run_gate import SHARED

    scheduled = busy.kind == SHARED
    return {
        "status": "already_running",
        # Held here by a blocking endpoint (a background UI operation is
        # caught earlier, by the "running" flag): name what holds it.
        "operation": "scheduled" if scheduled else "run",
        "operation_label": ", ".join(busy.labels),
        "scheduled": scheduled,
        "message": busy.message,
    }


# --- Script execution ---


@router.post("/api/run")
def run_script_endpoint(
    request: Request, req: RunScriptRequest, conn: DbConn
) -> dict:
    """Run an ingest or export script.

    Runs for the requesting user: if masking or row policies apply to them,
    the script runs in a governed child process (see engine/governance).
    """
    user = _require_permission(request, "execute")
    from havn.engine.runner import run_script

    logger.info("Script run requested: %s", req.script_path)
    project_dir = _get_project_dir()
    script_path = (project_dir / req.script_path).resolve()
    # Path traversal protection
    if not script_path.is_relative_to(project_dir.resolve()):
        raise HTTPException(400, "Invalid script path")
    if not script_path.exists():
        raise HTTPException(404, f"Script not found: {req.script_path}")
    script_type = "ingest" if "ingest" in req.script_path else "export"
    with exclusive_run(f"script '{req.script_path}'", stoppable=True):
        result = run_script(conn, script_path, script_type, force=req.force, run_as=user)
    from havn.engine.secrets import mask_output

    if result.get("log_output"):
        result["log_output"] = mask_output(result["log_output"], _get_project_dir())
    return result


@router.post("/api/exports/preview")
def preview_export_endpoint(request: Request, req: PreviewExportRequest, conn: DbConn) -> dict:
    """What an export script would produce, without producing it.

    The script runs for the requesting user in a process of its own that opens no connection. Its
    files are kept in a scratch folder and returned with their first rows, and what it does to the
    warehouse is rolled back.
    """
    user = _require_permission(request, "execute")
    from havn.engine import exports

    project_dir = _get_project_dir().resolve()
    script_path = (project_dir / req.script_path).resolve()
    if not script_path.is_relative_to(project_dir / "export") or script_path.suffix != ".py":
        raise HTTPException(400, "Only a Python script in export/ can be previewed")
    if req.source is None and not script_path.exists():
        raise HTTPException(404, f"Script not found: {req.script_path}")
    try:
        return exports.preview(conn, script_path, req.source, run_as=user, project_dir=project_dir)
    except exports.ExportError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/api/exports/previews/{token}/{file}")
def kept_preview_file(token: str, file: str, request: Request):
    """A PDF, picture or web page a preview made, for the person who made the preview."""
    user = _require_permission(request, "execute")
    from havn.engine import exports
    from havn.server.routes.simple_exports import shown

    try:
        return shown(exports.kept_file(_get_project_dir(), token, file, str(user.get("username") or "local")))
    except KeyError:
        raise HTTPException(404, "The preview is no longer kept") from None


# --- Pipeline state (module-level, independent of SSE connections) ---

import threading

_cancel_flag = threading.Event()

_pipeline_state = {
    "running": False,
    "operation": None,        # "stream", "transform", "lint", "script", "contracts"
    "operation_label": None,  # Human-readable label
    "stream_name": None,      # backward compat
    "started_at": None,
    "events": [],       # list of {"event": str, "data": dict}
    "finished": False,   # True when pipeline completes (events still available)
    "gate_ticket": None,  # the run gate, held while a warehouse operation runs
}
_pipeline_lock = threading.Lock()
_pipeline_cond = threading.Condition(_pipeline_lock)

_STALE_TIMEOUT = 600  # 10 minutes

#: Operations that look at the cancel flag while they run.
_STOPPABLE = {"job", "script", "transform", "pipeline", "stream"}


def _start_operation(operation: str, label: str, target_fn, args: tuple, *, gated: bool = True) -> dict:
    """Start a background operation. Returns status dict.

    Atomic check-and-set under a single lock acquisition: returns
    'already_running' if a UI operation is in progress, or if the project's
    run gate is held by scheduled runs (``"scheduled": true`` and a
    ``message`` saying which); otherwise reserves the slot, takes the gate
    (``gated``: every operation that writes to the warehouse) and starts
    the worker thread. ``_finish_operation`` gives the gate back.
    """
    from havn.engine.run_gate import GateBusy, gate_for
    from havn.engine.run_origin import Origin, started, who

    origin = Origin(by=who(), cancel=_cancel_flag)
    with _pipeline_cond:
        if _pipeline_state["running"]:
            return {
                "status": "already_running",
                "operation": _pipeline_state["operation"],
                "operation_label": _pipeline_state["operation_label"],
                "scheduled": False,
                "message": f"An operation is already running ({_pipeline_state['operation_label']}).",
            }
        ticket = None
        if gated:
            taken = gate_for(_get_project_dir()).try_exclusive(
                f"{operation} '{label.removeprefix('Job: ')}'", origin=origin, stoppable=operation in _STOPPABLE)
            if isinstance(taken, GateBusy):
                return _busy_response(taken)
            ticket = taken
        _pipeline_state["gate_ticket"] = ticket
        _cancel_flag.clear()
        _pipeline_state["running"] = True
        _pipeline_state["operation"] = operation
        _pipeline_state["operation_label"] = label
        _pipeline_state["stream_name"] = label
        _pipeline_state["started_at"] = time.time()
        _pipeline_state["events"] = []
        _pipeline_state["finished"] = False
        _pipeline_cond.notify_all()

    def run() -> None:
        with started(origin):
            target_fn(*args)

    t = threading.Thread(target=run, daemon=True)
    try:
        t.start()
    except BaseException:
        _finish_operation()
        raise
    return {"status": "started", "operation": operation, "operation_label": label}


def _emit(event_type: str, data: dict):
    """Append an event to the pipeline event buffer and wake SSE listeners."""
    data["ts"] = time.time()
    with _pipeline_cond:
        _pipeline_state["events"].append({"event": event_type, "data": data})
        _pipeline_cond.notify_all()


def _finish_operation():
    """Mark the current operation as finished.

    An operation that held the run gate wrote to the warehouse: it is
    checkpointed while the gate is still held, so no scheduled run can be
    mid-transaction. One that did not (lint) is not. DuckDB refuses the
    checkpoint while anything else runs, and the periodic one (app.py) does
    it later. FORCE CHECKPOINT would wait for the longest query of anybody,
    and nothing else could start meanwhile (measured on DuckDB 1.5 and 2.0).
    """
    with _pipeline_cond:
        held = _pipeline_state.get("gate_ticket") is not None
    if held:
        try:
            from havn.engine.write_queue import cursor_for
            from havn.server.deps import _get_shared_conn

            # A cursor, never the shared connection itself: on DuckDB 2.0 a
            # connection another thread is using refuses the call instead of
            # waiting for it.
            cur = cursor_for(_get_shared_conn())
            try:
                cur.execute("CHECKPOINT")
            finally:
                cur.close()
        except Exception:
            pass
    with _pipeline_cond:
        ticket = _pipeline_state.get("gate_ticket")
        _pipeline_state["gate_ticket"] = None
        _pipeline_state["running"] = False
        _pipeline_state["finished"] = True
        _pipeline_cond.notify_all()
    if ticket is not None:
        ticket.release()


# --- Background thread: Lint ---


def _run_lint_thread(fix, project_dir, config):
    """Run SQLFluff lint in background thread."""
    import time as _time

    start = _time.perf_counter()
    _emit("start", {"operation": "lint", "label": f"Lint{' --fix' if fix else ''}"})
    try:
        from havn.lint.linter import lint

        count, violations, fixed = lint(
            project_dir / "transform",
            fix=fix,
            dialect=config.lint.dialect,
            rules=config.lint.rules or None,
        )

        for v in violations:
            _emit("lint_violation", {
                "file": v["file"], "line": v["line"], "col": v["col"],
                "code": v["code"], "description": v["description"],
                "fixable": v.get("fixable", False),
            })

        duration_s = round(_time.perf_counter() - start, 1)
        _emit("complete", {
            "operation": "lint", "status": "success",
            "duration_seconds": duration_s,
            "count": count, "fixed": fixed, "fix": fix,
        })
    except Exception as e:
        duration_s = round(_time.perf_counter() - start, 1)
        _emit("complete", {
            "operation": "lint", "status": "failed",
            "duration_seconds": duration_s, "error": str(e),
        })
    finally:
        _finish_operation()


# --- Background thread: Contracts ---


def _run_contracts_thread(project_dir):
    """Run data contracts in background thread."""
    import time as _time
    from havn.server.deps import _get_shared_conn

    start = _time.perf_counter()
    _emit("start", {"operation": "contracts", "label": "Contracts"})
    try:
        from havn.engine.contracts import run_contracts

        from havn.engine.write_queue import cursor_for

        conn = cursor_for(_get_shared_conn())
        contracts_dir = project_dir / "contracts"
        try:
            results = run_contracts(conn, contracts_dir, alert_config=_get_config().alerts)
        finally:
            conn.close()

        for r in results:
            _emit("contract_result", {
                "contract_name": r.contract_name,
                "model": r.model,
                "passed": r.passed,
                "severity": r.severity,
                "duration_ms": r.duration_ms,
                "error": r.error,
                "assertions": r.results,
                "consecutive_failures": r.consecutive_failures,
            })

        duration_s = round(_time.perf_counter() - start, 1)
        _emit("complete", {
            "operation": "contracts", "status": "success",
            "duration_seconds": duration_s,
            "total": len(results),
            "passed": sum(1 for r in results if r.passed),
            "failed": sum(1 for r in results if not r.passed),
        })
    except Exception as e:
        duration_s = round(_time.perf_counter() - start, 1)
        _emit("complete", {
            "operation": "contracts", "status": "failed",
            "duration_seconds": duration_s, "error": str(e),
        })
    finally:
        _finish_operation()


# --- Background thread: Script ---


def _run_script_thread(script_path_str, project_dir, force=False, user=None):
    """Run a single script in background thread."""
    import time as _time
    from havn.server.deps import _get_shared_conn

    start = _time.perf_counter()
    _emit("start", {"operation": "script", "label": script_path_str})
    try:
        from havn.engine.runner import run_script

        from havn.engine.write_queue import cursor_for

        conn = cursor_for(_get_shared_conn())
        script_path = project_dir / script_path_str
        script_type = "ingest" if "ingest" in script_path_str else "export"
        result = run_script(conn, script_path, script_type, force=force, run_as=user)
        if not result.get("orphaned"):
            # A script that timed out and is still running owns the cursor;
            # closing it under a running query is not safe, so it is left
            # for the garbage collector.
            conn.close()

        from havn.engine.secrets import mask_output
        log_output = result.get("log_output", "")
        if log_output:
            log_output = mask_output(log_output, project_dir)
            for line in log_output.split("\n"):
                if line.strip():
                    _emit("script_output", {"line": line})

        duration_s = round(_time.perf_counter() - start, 1)
        _emit("complete", {
            "operation": "script", "status": result.get("status", "success"),
            "duration_seconds": duration_s,
            "duration_ms": result.get("duration_ms", 0),
            "rows_affected": result.get("rows_affected", 0),
            "error": result.get("error"),
            "script_path": script_path_str,
        })
    except Exception as e:
        duration_s = round(_time.perf_counter() - start, 1)
        _emit("complete", {
            "operation": "script", "status": "error",
            "duration_seconds": duration_s, "error": str(e),
            "script_path": script_path_str,
        })
    finally:
        _finish_operation()


# --- Background threads: transform, stream, selective pipeline ---
#
# All three describe their run as a RunSpec and hand it to the pipeline
# engine (havn.engine.pipeline_engine) through havn.server.pipeline_runner,
# which turns the engine's events into the browser's. `havn stream` and
# scheduled streams run through the same engine.


def _run_spec_thread(spec, project_dir):
    from havn.server.pipeline_runner import run_pipeline

    try:
        run_pipeline(spec, project_dir, _emit, _cancel_flag)
    finally:
        _finish_operation()


def _run_transform_thread(targets, force, project_dir):
    """Run SQL transforms in background thread."""
    from havn.engine.pipeline_engine import RunSpec, Step

    label = "Transform"
    if targets:
        label += f" ({', '.join(targets)})"
    if force:
        label += " --force"
    spec = RunSpec(
        operation="transform", label=label, force=force,
        steps=[Step("transform", list(targets) if targets else ["all"])],
        ordered=False,
        # This endpoint never ran the pre-build gate; it builds what it is
        # asked to and reports each model's result.
        gate=False,
        rewind_trigger="ui",
        # Alerts as `havn transform` does, under the same target name.
        alert="when_built",
        alert_target="transform",
    )
    _run_spec_thread(spec, project_dir)


def _stream_spec(stream_name, stream_config, force, user):
    """The RunSpec for a stream run from the UI: the engine's, plus audit."""
    from havn.engine.pipeline_engine import stream_spec

    spec = stream_spec(stream_name, stream_config, force=force, user=user, trigger="ui")
    spec.audit_resource = stream_name
    spec.audit_detail = "stream completed"
    return spec


def _run_pipeline_thread(stream_name, stream_config, project_dir, db_path_str, force, user):
    """Run a stream from project.yml in the background, as `havn stream` would."""
    _run_spec_thread(_stream_spec(stream_name, stream_config, force, user), project_dir)


def _run_selective_pipeline_thread(steps, force, project_dir, user):
    """Run the chosen steps (ingest / transform / export) over everything.

    Not a stream: the chosen steps go into one DAG (``ordered=False``), so a
    failed load holds back only the models that read it, plus the exports.
    """
    from havn.engine.pipeline_engine import RunSpec, Step

    step_label = "+".join(steps)
    if force:
        step_label += " --force"
    spec = RunSpec(
        operation="pipeline",
        label=f"Pipeline ({step_label})",
        name="pipeline",
        steps=[Step(s, ["all"]) for s in steps],
        ordered=False,
        force=force,
        user=user,
        job=(f"pipeline ({step_label})", "pipeline", step_label),
        job_trigger="pipeline",
        audit_resource=f"pipeline({step_label})",
        audit_detail="selective pipeline completed",
        rewind_trigger="ui",
        alert="when_built",
        alert_target="pipeline",
    )
    _run_spec_thread(spec, project_dir)


# --- Pipeline start (selective steps) ---


_VALID_PIPELINE_STEPS = {"ingest", "transform", "export"}


@router.post("/api/pipeline/start")
def start_pipeline(request: Request, req: PipelineStartRequest) -> dict:
    """Start a pipeline with selective steps. Returns immediately."""
    user = _require_permission(request, "execute")

    # Validate steps
    invalid = set(req.steps) - _VALID_PIPELINE_STEPS
    if invalid:
        raise HTTPException(400, f"Invalid pipeline steps: {', '.join(sorted(invalid))}. Valid steps: ingest, transform, export")
    if not req.steps:
        raise HTTPException(400, "At least one step must be specified")

    step_label = "+".join(req.steps)
    if req.force:
        step_label += " --force"

    logger.info("Selective pipeline start requested: steps=%s force=%s", req.steps, req.force)

    # Audit pipeline start
    try:
        from havn.engine.audit import log_audit
        from havn.server.deps import _get_shared_conn

        shared = _get_shared_conn()
        audit_cur = cursor_for(shared)
        client_ip = request.client.host if request.client else None
        log_audit(
            audit_cur,
            user=user.get("username", "anonymous"),
            action="transform",
            resource=f"pipeline({step_label})",
            detail=f"selective pipeline started (steps={req.steps}, force={req.force})",
            ip_address=client_ip,
        )
        audit_cur.close()
    except Exception:
        logger.debug("Failed to write audit log for pipeline start", exc_info=True)

    project_dir = _get_project_dir()

    return _start_operation(
        "pipeline",
        f"Pipeline ({step_label})",
        _run_selective_pipeline_thread,
        (req.steps, req.force, project_dir, user),
    )


# --- Stream start ---


@router.post("/api/stream/{stream_name}/start")
def start_stream(request: Request, stream_name: str, force: bool = False) -> dict:
    """Start a pipeline in a background thread. Returns immediately."""
    user = _require_permission(request, "execute")

    logger.info("Stream start requested: %s (force=%s)", stream_name, force)

    config = _get_config()
    if stream_name not in config.streams:
        raise HTTPException(404, f"Stream '{stream_name}' not found")
    stream_config = config.streams[stream_name]

    from havn.server.deps import _get_db_path
    db_path_str = str(_get_db_path())
    project_dir = _get_project_dir()

    try:
        from havn.engine.audit import log_audit
        from havn.server.deps import _get_shared_conn

        shared = _get_shared_conn()
        audit_cur = cursor_for(shared)
        client_ip = request.client.host if request.client else None
        try:
            log_audit(
                audit_cur,
                user=user.get("username", "anonymous"),
                action="transform",
                resource=stream_name,
                detail=f"stream started (force={force})",
                ip_address=client_ip,
            )
        finally:
            audit_cur.close()
    except Exception:
        logger.debug("Failed to write audit log for stream start", exc_info=True)

    result = _start_operation(
        "stream",
        stream_name,
        _run_pipeline_thread,
        (stream_name, stream_config, project_dir, db_path_str, force, user),
    )
    if result.get("status") == "already_running":
        return {
            "status": "already_running",
            "stream_name": result["operation_label"] if result.get("scheduled") else _pipeline_state["stream_name"],
            "scheduled": result.get("scheduled", False),
            "message": result.get("message"),
        }
    return {"status": "started", "operation": "stream", "stream_name": stream_name}


# --- Start endpoints for non-stream operations ---


class TransformStartRequest(BaseModel):
    targets: list[str] | None = None
    force: bool = False


@router.post("/api/lint/start")
def start_lint(request: Request, fix: bool = False) -> dict:
    """Start lint in background thread. Returns immediately."""
    _require_permission(request, "execute")
    config = _get_config()
    project_dir = _get_project_dir()
    # Lint reads and fixes SQL files, never the warehouse: no run gate.
    return _start_operation("lint", f"Lint{' --fix' if fix else ''}", _run_lint_thread,
                            (fix, project_dir, config), gated=False)


@router.post("/api/contracts/run/start")
def start_contracts(request: Request) -> dict:
    """Start contracts in background thread. Returns immediately."""
    _require_permission(request, "execute")
    project_dir = _get_project_dir()
    return _start_operation("contracts", "Contracts", _run_contracts_thread, (project_dir,))


@router.post("/api/run/start")
def start_script(request: Request, req: RunScriptRequest) -> dict:
    """Start a script in background thread. Returns immediately."""
    user = _require_permission(request, "execute")
    project_dir = _get_project_dir()
    script_path = (project_dir / req.script_path).resolve()
    # Path traversal protection
    if not script_path.is_relative_to(project_dir.resolve()):
        raise HTTPException(400, "Invalid script path")
    if not script_path.exists():
        raise HTTPException(404, f"Script not found: {req.script_path}")
    return _start_operation("script", req.script_path, _run_script_thread, (req.script_path, project_dir, req.force, user))


@router.post("/api/transform/start")
def start_transform(request: Request, req: TransformStartRequest) -> dict:
    """Start transform in background thread. Returns immediately."""
    _require_permission(request, "execute")
    project_dir = _get_project_dir()
    label = "Transform"
    if req.targets:
        label += f" ({', '.join(req.targets)})"
    return _start_operation("transform", label, _run_transform_thread, (req.targets, req.force, project_dir))


# --- Stream events (SSE) ---


def _shown_to(user: dict, events: list[dict]) -> list[dict]:
    """``events`` as ``user`` may see them, by the rules the run history follows.

    An error text can quote a value and a row count is of every row, so both
    are kept back for a table a mask or a row policy applies to. The events
    are shared by everybody who follows the run, so they are never changed.
    """
    if not any(e["event"] in ("model_end", "validation", "contract_result", "complete") for e in events):
        return events
    from havn.server.deps import _get_backend, _get_read_pool

    if not _get_backend().exists():
        return events
    # Looked up for each batch: a table the run just made has rules of its own.
    with _get_read_pool().connection() as conn:
        withheld = _counts_withheld(user, conn)
        noted = _details_withheld(user, conn)
        governed = _is_governed(user, conn)

    shown = []
    for e in events:
        kind, data = e["event"], dict(e["data"])
        if kind == "model_end":
            if withheld(data.get("name")):
                data.update({k: None for k in ("row_count", "rows_affected") if k in data})
            if data.get("error") and noted(data.get("name")):
                data["error"] = DETAILS_KEPT_BACK
        elif kind == "validation" and data.get("message") and noted(data.get("model")):
            data["message"] = DETAILS_KEPT_BACK
        elif kind == "contract_result":
            data = _checks_without_details(noted, [data])[0]
        elif kind == "complete":
            if data.get("rows_affected") and withheld(data.get("script_path")):
                data["rows_affected"] = None
            # A run that broke off names no table, and a script's own words are shown as in the history.
            if data.get("error") and governed and data.get("operation") != "script":
                data["error"] = DETAILS_KEPT_BACK
        shown.append({"event": kind, "data": data})
    return shown


def _follow_events(user: dict, from_event: int = 0):
    """The events of the current run from ``from_event`` on, as server-sent events, until it ends."""
    import json as _json

    last_sent = from_event

    while True:
        with _pipeline_cond:
            # Block until there are new events or the pipeline finishes.
            while (
                last_sent >= len(_pipeline_state["events"])
                and _pipeline_state["running"]
                and not _pipeline_state["finished"]
            ):
                notified = _pipeline_cond.wait(timeout=15.0)
                if not notified:
                    break
            events = list(_pipeline_state["events"])
            finished = _pipeline_state["finished"]
            running = _pipeline_state["running"]

        if last_sent < len(events):
            batch = events[last_sent:]
            last_sent = len(events)
            for evt in _shown_to(user, batch):
                payload = _json.dumps(evt["data"])
                yield f"event: {evt['event']}\ndata: {payload}\n\n"

        if finished and last_sent >= len(events):
            break

        if not running and not finished and len(events) == 0:
            break

        yield ": keepalive\n\n"


@router.get("/api/stream/events")
async def stream_events_sse(request: Request, from_event: int = 0):
    """SSE endpoint that reads from the pipeline event buffer.

    Replays all events from index `from_event`, then follows live.
    Stops when pipeline is finished and all events have been sent.
    """
    from fastapi.responses import StreamingResponse

    user = _require_permission(request, "read")

    return StreamingResponse(
        _follow_events(user, from_event),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --- Stream cancellation ---


@router.post("/api/stream/cancel")
def cancel_stream(request: Request) -> dict:
    """Cancel the currently running stream."""
    user = _require_permission(request, "execute")
    with _pipeline_cond:
        ticket = _pipeline_state["gate_ticket"]
    if ticket is not None:
        ticket.origin.stopped_by = user["username"]
    _cancel_flag.set()
    logger.info("Stream cancellation requested")
    return {"status": "cancelling"}


# --- Active stream status ---


@router.get("/api/stream/active")
def get_active_stream(request: Request) -> dict:
    """Check if a pipeline is currently running or has finished events."""
    _require_permission(request, "read")
    with _pipeline_cond:
        running = _pipeline_state["running"]
        operation = _pipeline_state["operation"]
        operation_label = _pipeline_state["operation_label"]
        stream_name = _pipeline_state["stream_name"]
        started_at = _pipeline_state["started_at"]
        total_events = len(_pipeline_state["events"])
        finished = _pipeline_state["finished"]
        # Extract status and duration from the last complete event if available
        last_status = None
        last_duration = None
        for evt in reversed(_pipeline_state["events"]):
            if evt["event"] == "complete":
                last_status = evt["data"].get("status")
                last_duration = evt["data"].get("duration_seconds")
                break

    # Check for stale pipeline
    if running and started_at:
        elapsed = time.time() - started_at
        if elapsed > _STALE_TIMEOUT:
            logger.warning("Clearing stale active stream (%.0fs old)", elapsed)
            with _pipeline_cond:
                _pipeline_state["running"] = False
                _pipeline_state["finished"] = True
                _pipeline_cond.notify_all()
            return {"running": False, "operation": operation, "operation_label": operation_label,
                    "stream_name": stream_name, "started_at": started_at,
                    "total_events": total_events, "finished": True,
                    "status": last_status, "duration_seconds": last_duration}

    return {
        "running": running,
        "operation": operation,
        "operation_label": operation_label,
        "stream_name": stream_name,
        "started_at": started_at,
        "total_events": total_events,
        "finished": finished,
        "status": last_status,
        "duration_seconds": last_duration,
    }


# --- Stream execution (SSE) --- LEGACY: kept for backward compat, now redirects to start+events ---


@router.get("/api/stream/{stream_name}/events")
async def run_stream_sse(
    request: Request, stream_name: str, force: bool = False
):
    """Run a stream with Server-Sent Events for real-time progress.

    Legacy endpoint: starts the pipeline via the new background thread mechanism,
    then streams events via the unified SSE endpoint logic.
    """
    from fastapi.responses import StreamingResponse
    from havn.server.deps import _get_db_path

    user = _require_permission(request, "execute")
    # The cancel flag is cleared by _start_operation, and only when this
    # run actually starts: clearing it here dropped a cancel aimed at the
    # run already in progress.
    logger.info("Stream SSE requested (legacy): %s (force=%s)", stream_name, force)

    # Audit pipeline start
    try:
        from havn.engine.audit import log_audit
        from havn.server.deps import _get_shared_conn

        shared = _get_shared_conn()
        audit_cur = cursor_for(shared)
        client_ip = request.client.host if request.client else None
        log_audit(
            audit_cur,
            user=user.get("username", "anonymous"),
            action="transform",
            resource=stream_name,
            detail=f"stream started (force={force})",
            ip_address=client_ip,
        )
        audit_cur.close()
    except Exception:
        logger.debug("Failed to write audit log for stream start", exc_info=True)

    config = _get_config()
    if stream_name not in config.streams:
        raise HTTPException(404, f"Stream '{stream_name}' not found")
    stream_config = config.streams[stream_name]

    db_path_str = str(_get_db_path())
    project_dir = _get_project_dir()

    started = _start_operation(
        "stream",
        stream_name,
        _run_pipeline_thread,
        (stream_name, stream_config, project_dir, db_path_str, force, user),
    )
    if started.get("status") != "started":
        # Something else is running: do not stream its events as this run's.
        raise HTTPException(409, started.get("message") or "An operation is already running.")

    return StreamingResponse(
        _follow_events(user),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --- Stream execution (legacy) ---


@router.post("/api/stream/{stream_name}")
def run_stream_endpoint(
    request: Request, stream_name: str, conn: DbConn, force: bool = False
) -> dict:
    """Run a full stream and wait for it; 409 while another run holds the gate.

    Runs through the pipeline engine like every other stream run (steps in
    listed order, retries, Rewind, webhook, alerts), on the server's shared
    connection.
    """
    user = _require_permission(request, "execute")
    logger.info("Stream run requested: %s (force=%s)", stream_name, force)

    # Audit pipeline start
    try:
        from havn.engine.audit import log_audit

        client_ip = request.client.host if request.client else None
        log_audit(
            conn,
            user=user.get("username", "anonymous"),
            action="transform",
            resource=stream_name,
            detail=f"stream started (force={force})",
            ip_address=client_ip,
        )
    except Exception:
        logger.debug("Failed to write audit log for stream start", exc_info=True)
    config = _get_config()
    if stream_name not in config.streams:
        raise HTTPException(404, f"Stream '{stream_name}' not found")

    from havn.engine.stream_runner import run_stream
    from havn.server.deps import _get_shared_conn

    with exclusive_run(f"stream '{stream_name}'", stoppable=True):
        result = run_stream(
            config, _get_project_dir(), stream_name, force=force, trigger="ui",
            conn=_get_shared_conn(), user=user,
        )

    return {
        "stream": stream_name,
        "steps": [{"action": s.action, "results": s.results} for s in result.steps],
        "status": "success" if result.ok else "failed",
        "duration_seconds": result.duration_s,
    }

# --- Streams config ---


@router.get("/api/streams")
def list_streams(request: Request) -> dict:
    """List configured streams."""
    _require_permission(request, "read")
    config = _get_config()
    return {
        name: {
            "description": s.description,
            "schedule": s.schedule,
            "steps": [
                {"action": step.action, "targets": step.targets}
                for step in s.steps
            ],
        }
        for name, s in config.streams.items()
    }


# --- Run history ---


@router.get("/api/history")
def get_history(request: Request, conn: DbConn, limit: PageLimit = 50, skipped: bool = True) -> list[dict]:
    """Get run history. ``skipped=false`` leaves out models that were found unchanged."""
    user = _require_permission(request, "read")
    ensure_meta_table(conn)
    rows = conn.execute(
        """
        SELECT run_id, run_type, target, status, started_at, duration_ms, rows_affected, error
        FROM _havn.run_log
        WHERE ? OR status IS DISTINCT FROM 'skipped'
        ORDER BY started_at DESC
        LIMIT ?
        """,
        [skipped, limit],
    ).fetchall()
    return _without_withheld_counts(user, conn, [
        {
            "run_id": r[0],
            "run_type": r[1],
            "target": r[2],
            "status": r[3],
            "started_at": stamp(r[4]),
            "duration_ms": r[5],
            "rows_affected": r[6],
            "error": r[7],
        }
        for r in rows
    ])


# --- Pipeline run grouping ---


def _run_label(first: str | None, targets: list[str] | None) -> str | None:
    """What a run touched, in one line: its target, or the first plus a count."""
    distinct = [t for t in (targets or []) if t]
    if len(distinct) <= 1:
        return first
    return f"{first} + {len(distinct) - 1} more"


@router.get("/api/history/runs")
def get_pipeline_runs(request: Request, conn: DbConn, limit: PageLimit = 50) -> list[dict]:
    """The runs, each with what started it, who, and when it was planned (:mod:`havn.engine.run_origin`)."""
    user = _require_permission(request, "read")
    ensure_meta_table(conn)
    rows = conn.execute(
        f"""
        SELECT
            {RUN_KEY} AS run_key,
            -- A run of more than one kind of step is a pipeline run: MIN() over
            -- the names called it "export", the first in the alphabet.
            CASE WHEN COUNT(DISTINCT run_type) > 1 THEN 'pipeline' ELSE MIN(run_type) END AS run_type,
            -- The first thing the run built, not MIN(target): that is just
            -- the alphabetically first model, so every whole-DAG run was
            -- labelled "bronze.accounts" or similar.
            arg_min(target, started_at) AS first_target,
            MIN(started_at) AS started_at,
            -- Roll up to "failed" if ANY step failed. This has to be a numeric
            -- aggregate: MAX() over the status strings sorts alphabetically, and
            -- 'success' > 'failed' > 'error', so a run with one successful step
            -- reported "success" no matter how many steps errored.
            CASE
                WHEN SUM(CASE WHEN status IN ('error', 'failed') THEN 1 ELSE 0 END) > 0
                THEN 'failed'
                WHEN SUM(CASE WHEN status = 'cancelled' THEN 1 ELSE 0 END) > 0
                THEN 'cancelled'
                ELSE 'success'
            END AS status,
            -- Wall-clock time, not the sum of each model's time. The sum was
            -- wrong both ways: models in a tier run in parallel (overstated),
            -- and per-model time leaves out assertions, profiling and
            -- snapshots between models (understated, often by half).
            (MAX(epoch_ms(started_at) + COALESCE(duration_ms, 0)) - MIN(epoch_ms(started_at))) AS total_duration_ms,
            COUNT(*) AS model_count,
            SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END) AS success_count,
            SUM(CASE WHEN status IN ('error', 'failed') THEN 1 ELSE 0 END) AS error_count,
            SUM(CASE WHEN status = 'skipped' THEN 1 ELSE 0 END) AS skipped_count,
            SUM(rows_affected) AS total_rows,
            list(DISTINCT target ORDER BY target) AS targets
        FROM _havn.run_log
        WHERE run_key IS NOT NULL
        GROUP BY run_key
        ORDER BY MIN(started_at) DESC
        LIMIT ?
        """,
        [limit],
    ).fetchall()

    return _without_withheld_counts(user, conn, with_origins(conn, [
        {
            "pipeline_run_id": r[0],
            "run_type": r[1],
            "target": _run_label(r[2], r[11]),
            "targets": list(r[11] or []),
            "started_at": stamp(r[3]),
            "status": r[4],
            "total_duration_ms": r[5],
            "model_count": r[6],
            "success_count": r[7],
            "error_count": r[8],
            "skipped_count": r[9],
            "total_rows": r[10],
        }
        for r in rows
    ], user), name=None, counts=("total_rows",))


@router.get("/api/history/runs/{pipeline_run_id}")
def get_pipeline_run_detail(request: Request, pipeline_run_id: str, conn: DbConn) -> list[dict]:
    """Get individual model entries for a pipeline run."""
    user = _require_permission(request, "read")
    ensure_meta_table(conn)
    rows = conn.execute(
        f"""
        SELECT run_id, run_type, target, status, started_at, duration_ms, rows_affected, error
        FROM _havn.run_log
        WHERE {RUN_KEY} = ?
        ORDER BY started_at ASC
        """,
        [pipeline_run_id],
    ).fetchall()

    return _without_withheld_counts(user, conn, [
        {
            "run_id": r[0],
            "run_type": r[1],
            "target": r[2],
            "status": r[3],
            "started_at": stamp(r[4]),
            "duration_ms": r[5],
            "rows_affected": r[6],
            "error": r[7],
        }
        for r in rows
    ])


@router.get("/api/history/runs/{pipeline_run_id}/comparison")
def get_run_comparison(request: Request, pipeline_run_id: str, conn: DbConn) -> dict:
    """Compare each target of a run with the last time it was built, whichever run that was.

    Comparing with the run just before called a table new, or grown from
    nothing, when that run had failed or had not built it.
    """
    user = _require_permission(request, "read")
    ensure_meta_table(conn)

    # A job loads and builds in one run, so a run has more than one kind of row.
    [started] = conn.execute("SELECT MIN(started_at) FROM _havn.run_log WHERE pipeline_run_id = ?", [pipeline_run_id]).fetchone()
    if started is None:
        return {"models": [], "previous_run_id": None}

    # Find previous pipeline run of the same type
    prev = conn.execute(
        """
        SELECT pipeline_run_id
        FROM _havn.run_log
        WHERE pipeline_run_id IS NOT NULL
          AND pipeline_run_id != ?
          AND run_type IN (SELECT run_type FROM _havn.run_log WHERE pipeline_run_id = ?)
          AND started_at < ?
        GROUP BY pipeline_run_id
        ORDER BY MIN(started_at) DESC
        LIMIT 1
        """,
        [pipeline_run_id, pipeline_run_id, started],
    ).fetchone()

    if not prev:
        return {"models": [], "previous_run_id": None}

    prev_run_id = prev[0]

    # Get current run models
    current_models = conn.execute(
        """
        SELECT target, duration_ms, rows_affected, status
        FROM _havn.run_log
        WHERE pipeline_run_id = ?
        """,
        [pipeline_run_id],
    ).fetchall()

    # Get previous run models
    prev_models = conn.execute(
        """
        SELECT target, duration_ms, rows_affected, status
        FROM _havn.run_log
        WHERE pipeline_run_id = ?
        """,
        [prev_run_id],
    ).fetchall()

    prev_map = {
        r[0]: {"duration_ms": r[1], "rows_affected": r[2], "status": r[3]}
        for r in prev_models
    }
    last_built = {
        r[0]: {"duration_ms": r[1], "rows_affected": r[2], "status": "success"}
        for r in conn.execute(
            """
            SELECT target, arg_max(duration_ms, started_at),
                   -- arg_max skips NULL, and the count of a view is NULL.
                   arg_max({'rows': rows_affected}, started_at)['rows']
            FROM _havn.run_log
            WHERE status = 'success' AND started_at < ?
              AND pipeline_run_id IS DISTINCT FROM ?
              AND (target, run_type) IN (SELECT (target, run_type) FROM _havn.run_log WHERE pipeline_run_id = ?)
            GROUP BY target
            """,
            [started, pipeline_run_id, pipeline_run_id],
        ).fetchall()
    }

    comparisons = []
    for m in current_models:
        target = m[0]
        prev_data = last_built.get(target)
        comparisons.append({
            "target": target,
            "duration_ms": m[1],
            "rows_affected": m[2],
            "status": m[3],
            "prev_duration_ms": prev_data["duration_ms"] if prev_data else None,
            "prev_rows_affected": prev_data["rows_affected"] if prev_data else None,
            "prev_status": prev_data["status"] if prev_data else None,
            "is_new": prev_data is None and m[3] == "success",
        })

    # Check for removed models (in prev but not in current)
    current_targets = {m[0] for m in current_models}
    for target, data in prev_map.items():
        if target not in current_targets:
            comparisons.append({
                "target": target,
                "duration_ms": None,
                "rows_affected": None,
                "status": "removed",
                "prev_duration_ms": data["duration_ms"],
                "prev_rows_affected": data["rows_affected"],
                "prev_status": data["status"],
                "is_new": False,
            })

    _without_withheld_counts(user, conn, comparisons, counts=("rows_affected", "prev_rows_affected"))
    return {"models": comparisons, "previous_run_id": prev_run_id}


# --- Scheduler status ---


@router.get("/api/scheduler")
def get_scheduler_status(request: Request) -> dict:
    """Get scheduler status and scheduled streams."""
    _require_permission(request, "read")
    from havn.engine.scheduler import get_scheduled_streams
    from havn.engine.starts import zone_text

    streams = get_scheduled_streams(_get_project_dir())
    return {"scheduled_streams": streams, "timezone": zone_text(_get_config().scheduler.timezone)}


@router.get("/api/scheduler/starts")
def get_everything_that_starts(request: Request, conn: DbConnReadOnlyOptional) -> dict:
    """Everything in the project that starts by itself: streams, jobs, reports, backup, live models."""
    user = _require_permission(request, "read")
    from havn.engine.auth import has_permission
    from havn.engine.schedule_cover import standing_still

    found = all_starts(conn, reports=has_permission(user["role"], "write"))
    found.pop("last_runs")
    return {**found, "standing_still": standing_still(_get_project_dir(), _get_config(), conn)}


def all_starts(conn, *, reports: bool, always_next: bool = False) -> dict:
    """``everything_that_starts`` for the code this server's scheduler runs, with what only the server knows."""
    from havn.engine.starts import everything_that_starts
    from havn.server import nightly_backup
    from havn.server.routes import live

    from havn.server.deps import code_that_starts
    from havn.server.routes.branch import what_starts

    runner = live._runner
    runs = what_starts()
    code = code_that_starts() if runs["branch"] else None
    found = everything_that_starts(
        code.path if code else _get_project_dir(), code.config() if code else _get_config(), conn,
        reports=reports,
        backup=nightly_backup.status(),
        live=sorted(m.full_name for m in live._models() if m.live),
        live_running=runner is not None and runner.running,
        always_next=always_next,
    )
    return {**found, "runs": runs}


@router.get("/api/scheduler/history")
def get_scheduler_history(
    request: Request,
    conn: DbConn,
    limit: PageLimit = 50,
    name: str | None = None,
    status: str | None = None,
    not_run: bool = False,
) -> dict:
    """Recorded schedule fires, newest first (``_havn.schedule_history``).

    One row per fire: when it was due (UTC), when it started and finished,
    how late it started, and its status (success, failed, skipped_overlap,
    missed, interrupted, cancelled, queued, running), with the reason in
    ``error``. ``not_run`` gives only those no run came of, or not yet:
    waiting, skipped, missed or stopped before they started. Reports are included
    for those who may see them (write permission).
    """
    user = _require_permission(request, "read")
    from havn.engine.auth import has_permission
    from havn.engine.schedule_history import NOT_RUN, read_history

    reports = has_permission(user["role"], "write")
    history = read_history(conn, limit=limit, name=name, status=status, reports=reports, not_run=not_run)
    if _is_governed(user, conn):
        for fire in history:
            if fire.get("error") and fire["status"] not in NOT_RUN:
                fire["error"] = DETAILS_KEPT_BACK
    return {"history": history}

"""Live models HTTP surface, and the live runner's lifetime inside ``havn serve``.

- ``GET  /api/live/status``                    — live models, lag, sources, runner state.
- ``GET  /api/live/events``                    — SSE: advances, refreshes, state changes.
- ``POST /api/live/start`` / ``/api/live/stop`` — start or stop the runner.
- ``POST /api/live/models/{model}/pause``      — stop refreshing one model.
- ``POST /api/live/models/{model}/resume``     — start again (clears backoff).
- ``POST /api/live/models/{model}/refresh``    — retry now instead of waiting out backoff.
- ``POST /api/live/sources/{source}/advance``  — stamp + announce rows an external
  writer committed to a landing table (the HTTP form of ``advance_source``).

The runner is started by the server's lifespan when the project has live
models and ``live.enabled`` is not false. Its refreshes go through the
server's write queue, like every other write.
"""

from __future__ import annotations

import json
import logging
import threading
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from havn.engine.live.graph import LiveGraph
from havn.engine.live.runner import LiveRunner
from havn.engine.live.settings import LiveSettings
from havn.engine.live.sources import advance_source, split_source
from havn.engine.live.state import set_paused
from havn.engine.live.status import live_status
from havn.engine.transform.discovery import discover_all_models
from havn.engine.write_queue import cursor_for
from havn.server.deps import (
    DbConnReadOnlyOptional,
    code_that_starts,
    get_backend,
    get_config,
    get_project_dir,
    get_read_pool,
    get_write_queue,
    require_permission,
    without_withheld_counts,
)

logger = logging.getLogger("havn.server")

router = APIRouter()

live_runner = None
_runner_lock = threading.Lock()


def _settings():
    try:
        return LiveSettings.from_raw(getattr(get_config(), "live", {}) or {})
    except ValueError as e:
        logger.warning("live: bad live: settings in project.yml, using defaults: %s", e)
        return LiveSettings()


def _code_dir():
    return code_that_starts().path


def live_models():
    runner = live_runner
    if runner is not None and runner.running and runner.models:
        return runner.models
    try:
        return discover_all_models(_code_dir())
    except Exception as e:
        logger.debug("live: discovery failed: %s", e)
        return []


def start_live_runner(*, only_if_live: bool = True):
    """Start the runner (once). Returns it, or None when there is nothing to run."""
    global live_runner
    with _runner_lock:
        if live_runner is not None and live_runner.running:
            return live_runner
        settings = _settings()
        if only_if_live and not settings.enabled:
            return None
        models = live_models()
        if only_if_live and not any(m.live for m in models):
            return None

        runner = LiveRunner(
            get_project_dir(), get_write_queue(),
            settings=settings, alerts=get_config().alerts, code=_code_dir,
        )
        runner.start()
        live_runner = runner
        logger.info("Live runner started (%d live models)", len(runner.graph.order))
        return runner


def stop_live_runner() -> None:
    global live_runner
    with _runner_lock:
        runner, live_runner = live_runner, None
    if runner is not None:
        try:
            runner.stop()
        except Exception as e:
            logger.debug("live runner stop failed: %s", e)


@router.get("/api/live/status")
def live_status_endpoint(request: Request, conn: DbConnReadOnlyOptional) -> dict:
    user = require_permission(request, "read")

    runner = live_runner
    snap = runner.snapshot() if runner is not None else {"running": False}
    models = live_models()
    if conn is None:
        graph = LiveGraph.build(models)
        return {
            "runner": {k: v for k, v in snap.items() if k != "models"},
            "settings": _settings().to_dict(),
            "models": [{"model": n, "materialized": graph.models[n].materialized,
                        "status": "live", "lag_seconds": 0, "inputs": []} for n in graph.order],
            "sources": [],
            "max_lag_seconds": 0,
        }
    status = live_status(conn, models, runner=snap, settings=runner.settings if runner else _settings())
    without_withheld_counts(user, conn, status["models"], name="model", counts=("rows_total",),
                             details=("last_error",))
    for entries in (status["sources"], *(m["inputs"] for m in status["models"])):
        without_withheld_counts(user, conn, entries, name="source",
                                 counts=("rows_total", "watermark", "consumed", "behind"), details=())
    return status


def _events_shown_to(user: dict, batch: list[dict]) -> list[dict]:
    """The runner's events by the rules of the status page. The events themselves are shared, so a copy is changed."""
    if not get_backend().exists() or all(evt["type"] not in ("advance", "refresh") for evt in batch):
        return batch
    batch = [{**evt, "data": dict(evt["data"])} for evt in batch]
    with get_read_pool().connection() as conn:
        without_withheld_counts(user, conn, [e["data"] for e in batch if e["type"] == "advance"], name="source",
                                 counts=("rows", "watermark"), details=())
        without_withheld_counts(user, conn, [e["data"] for e in batch if e["type"] == "refresh"], name="model",
                                 counts=("events",), details=("error", "reason"))
    return batch


@router.get("/api/live/events")
def live_events(request: Request, after: int = 0, max_idle: float = 0.0):
    """Server-sent events from the runner. ``max_idle`` > 0 closes after that long quiet."""
    user = require_permission(request, "read")

    def _generate():
        last = after
        idle_since = time.monotonic()
        yield f"event: hello\ndata: {json.dumps({'running': bool(live_runner and live_runner.running)})}\n\n"
        while True:
            runner = live_runner
            if runner is None:
                time.sleep(min(1.0, max_idle or 1.0))
                batch = []
            else:
                if last > runner.last_event_id:
                    last = 0  # the runner restarted; its ids did too
                batch = runner.events_since(last, timeout=min(15.0, max_idle or 15.0))
            for evt in _events_shown_to(user, batch) if batch else ():
                last = evt["id"]
                yield f"id: {evt['id']}\nevent: {evt['type']}\ndata: {json.dumps(evt['data'], default=str)}\n\n"
            if batch:
                idle_since = time.monotonic()
            elif max_idle and time.monotonic() - idle_since >= max_idle:
                break
            else:
                yield ": keepalive\n\n"

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/api/live/start")
def live_start(request: Request) -> dict:
    require_permission(request, "execute")
    runner = start_live_runner(only_if_live=False)
    return {"running": bool(runner and runner.running)}


@router.post("/api/live/stop")
def live_stop(request: Request) -> dict:
    require_permission(request, "execute")
    stop_live_runner()
    return {"running": False}


def _submit(func):
    def _job(conn):
        cur = cursor_for(conn)
        try:
            return func(cur)
        finally:
            cur.close()

    return get_write_queue().submit(_job).result(timeout=60)


def _set_paused(model: str, paused: bool) -> dict:
    model = model.lower()
    runner = live_runner
    if runner is not None and runner.running:
        try:
            return runner.pause(model) if paused else runner.resume(model)
        except KeyError as e:
            raise HTTPException(404, str(e))

    if model not in LiveGraph.build(live_models()).order:
        raise HTTPException(404, f"{model} is not a live model")
    return _submit(lambda cur: set_paused(cur, model, paused)).to_dict()


@router.post("/api/live/models/{model}/pause")
def live_pause(request: Request, model: str) -> dict:
    require_permission(request, "execute")
    return _set_paused(model, True)


@router.post("/api/live/models/{model}/resume")
def live_resume(request: Request, model: str) -> dict:
    require_permission(request, "execute")
    return _set_paused(model, False)


@router.post("/api/live/models/{model}/refresh")
def live_refresh(request: Request, model: str) -> dict:
    require_permission(request, "execute")
    runner = live_runner
    if runner is None or not runner.running:
        raise HTTPException(409, "the live runner is not running")
    try:
        runner.refresh_now(model)
    except KeyError as e:
        raise HTTPException(404, str(e))
    return {"status": "scheduled", "model": model.lower()}


@router.post("/api/live/sources/{source}/advance")
def live_advance(request: Request, source: str) -> dict:
    require_permission(request, "execute")

    try:
        split_source(source)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        adv = _submit(lambda cur: advance_source(cur, source))
    except ValueError as e:
        raise HTTPException(404, str(e))
    if adv is None:
        return {"source": source.lower(), "rows": 0, "advanced": False}
    return {
        "source": adv.source, "rows": adv.rows, "advanced": True,
        "watermark_from": adv.wm_from, "watermark": adv.wm_to,
    }

"""Resource Manager HTTP surface.

- ``GET /api/resources`` — one-shot snapshot (categories, active, recent).
- ``GET /api/resources/stream`` — SSE, pushes a snapshot every 2 seconds.
- ``POST /api/resources/cancel/{task_id}`` — cancel a running task.
- ``PUT /api/resources/allocation`` — persist dial changes to project.yml.
- ``GET /api/running`` — the runs and queries of this moment, who started each, and since when.
- ``POST /api/running/{id}/stop`` — stop one of them.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from havn.engine.resource_manager import (
    CategoryBudget,
    get_resource_manager,
)
from havn.clock import stamp
from havn.engine.auth import has_permission
from havn.engine.run_gate import gate_for
from havn.server.deps import _get_project_dir, _require_permission, log_audit_shared

router = APIRouter()


def _shown_to(user: dict, task: dict) -> dict:
    """A task as ``user`` may see it: the text of a query can hold a value, so it is for whoever ran it and administrators."""
    if task["category"] != "query" or task["by"] == user["username"] or has_permission(user["role"], "manage_users"):
        return task
    kind = task["label"].partition(":")[0]
    return {**task, "label": kind if kind in ("sql", "postgres", "flight", "widget", "share") else "query", "error": None}


def _snapshot(user: dict) -> dict:
    snap = get_resource_manager().snapshot()
    return {**snap, **{k: [_shown_to(user, t) for t in snap[k]] for k in ("active", "recent")}}


@router.get("/api/resources")
def get_resources(request: Request) -> dict:
    return _snapshot(_require_permission(request, "read"))


@router.get("/api/running")
def get_running(request: Request) -> list[dict]:
    """What runs now, the oldest first: runs that hold the project, those that wait for it, and queries."""
    user = _require_permission(request, "read")
    may_stop = has_permission(user["role"], "execute")
    now = time.time()
    found = [
        {"id": t.id, "kind": "run", "label": t.label, "trigger": t.origin.trigger, "started_by": t.origin.by,
         "planned_for": stamp(t.origin.planned_for), "seconds": round(now - t.since, 1),
         "can_stop": may_stop and t.stoppable, "stopping": t.origin.cancel.is_set() and t.stoppable}
        for t in gate_for(_get_project_dir()).holders()
    ]
    found += [
        {"id": t.id, "kind": "run", "label": t.label, "trigger": t.origin.trigger, "started_by": t.origin.by,
         "planned_for": stamp(t.origin.planned_for), "seconds": round(now - t.since, 1),
         "can_stop": may_stop and t.stoppable, "stopping": t.origin.cancel.is_set() and t.stoppable, "waiting": True}
        for t in gate_for(_get_project_dir()).waiting()
    ]
    for task in _snapshot(user)["active"]:
        if task["category"] != "query":
            continue
        found.append({
            "id": task["task_id"], "kind": "query", "label": task["label"].removeprefix("sql:"), "trigger": "manual",
            "started_by": task["by"], "planned_for": None, "seconds": round(now - task["started_at"], 1),
            "can_stop": may_stop or task["by"] == user["username"], "stopping": task["status"] == "cancelling",
        })
    return sorted(found, key=lambda r: -r["seconds"])


@router.post("/api/running/{run_id}/stop")
def stop_running(request: Request, run_id: str) -> dict:
    """Stop a run or a query. Whoever ran a query may stop it; anything else takes the right to run things."""
    user = _require_permission(request, "read")
    task = next((t for t in get_resource_manager().active_tasks() if t.task_id == run_id and t.category == "query"), None)
    if task is None or task.by != user["username"]:
        _require_permission(request, "execute")
    if task is not None:
        get_resource_manager().cancel(run_id, by=user["username"])
        log_audit_shared(user["username"], "stop", "query", f"started by {task.by or 'havn'}")
        return {"status": "stopping"}
    gate = gate_for(_get_project_dir())
    ticket = next((t for t in [*gate.waiting(), *gate.holders()] if t.id == run_id), None)
    if ticket is None:
        raise HTTPException(404, "It has ended")
    if not ticket.stoppable:
        raise HTTPException(409, "This one cannot be stopped. It ends by itself.")
    ticket.origin.stopped_by = user["username"]
    ticket.origin.cancel.set()
    log_audit_shared(user["username"], "stop", ticket.label, f"started by {ticket.origin.by or ticket.origin.trigger}")
    return {"status": "stopping"}


@router.get("/api/resources/stream")
async def stream_resources(request: Request) -> StreamingResponse:
    user = _require_permission(request, "read")

    async def generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                payload = json.dumps(_snapshot(user))
                yield f"data: {payload}\n\n"
                await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            return

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/resources/cancel/{task_id}")
def cancel_task(task_id: str, request: Request) -> dict:
    user = _require_permission(request, "execute")
    manager = get_resource_manager()
    ok = manager.cancel(task_id, by=user["username"])
    if not ok:
        raise HTTPException(status_code=404, detail="task not found")
    return {"cancelled": task_id}


class BudgetUpdate(BaseModel):
    category: Literal["transform", "query", "streaming", "system"]
    memory_gb: float = Field(..., gt=0, le=1024)
    threads: int = Field(..., ge=1, le=256)
    max_concurrent: int = Field(..., ge=1, le=256)


@router.put("/api/resources/allocation")
def update_allocation(body: BudgetUpdate, request: Request) -> dict:
    user = _require_permission(request, "write")
    manager = get_resource_manager()
    manager.update_budget(
        body.category,
        CategoryBudget(
            memory_gb=body.memory_gb,
            threads=body.threads,
            max_concurrent=body.max_concurrent,
        ),
    )
    _persist_allocation(body)
    return {"updated": body.category, "snapshot": _snapshot(user)}


def _persist_allocation(body: BudgetUpdate) -> None:
    """Write the updated budget back to project.yml under ``resources:``.

    No-op when project.yml is absent (useful in tests).
    """
    from havn import yamlio

    path = _get_project_dir() / "project.yml"
    if not path.exists():
        return
    try:
        # Edited in place: the user's comments and formatting survive.
        with yamlio.edit_yaml(path) as raw:
            resources = yamlio.ensure_map(raw, "resources")
            yamlio.set_value(resources, body.category, {
                "memory_gb": body.memory_gb,
                "threads": body.threads,
                "max_concurrent": body.max_concurrent,
            })
    except yamlio.YamlLoadError:
        return  # an unreadable project.yml is left alone, as before

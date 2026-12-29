"""Pipeline Rewind API endpoints: runs, snapshots, restore, GC."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from havn.server.deps import (
    DETAILS_KEPT_BACK,
    PageLimit,
    DbConn,
    DbConnReadOnlyOptional,
    _counts_withheld,
    _details_withheld,
    _get_config,
    _get_project_dir,
    _governed_relation,
    _require_permission,
)

logger = logging.getLogger("havn.server.rewind")

router = APIRouter()


# --- Pydantic models ---


class RestoreRequest(BaseModel):
    run_id: str = Field(..., min_length=1)
    model_name: str = Field(..., min_length=1)
    cascade: bool = True
    hold: bool = Field(default=True, description="Builds leave the table alone until it is released")


def _rows_withheld(user: dict, conn, model_name: str) -> bool:
    """Whether a snapshot's rows are kept from ``user``.

    A snapshot is the table as it was built, before any mask or row policy,
    and it is read from its file, not through the governed query path.
    """
    from havn.engine.governance import viewer_policies

    try:
        vp = viewer_policies(conn, user, _get_project_dir())
    except Exception:
        return user.get("role") != "admin"
    if vp.unrestricted:
        return False
    schema, _, name = (model_name or "").partition(".")
    if not name or not vp.snapshot.catalog.exists((schema.lower(), name.lower())):
        return True  # a model that is gone: nothing says which of its columns were masked
    return _governed_relation(user, conn, schema, name)


# --- Endpoints ---


@router.get("/api/rewind/runs")
def get_rewind_runs(request: Request, limit: PageLimit = 100) -> list[dict]:
    """Get pipeline runs for the rewind slider."""
    _require_permission(request, "read")
    from havn.engine.snapshots import get_runs

    project_dir = _get_project_dir()
    runs = get_runs(project_dir, limit=limit)
    return [
        {
            "run_id": r.run_id,
            "started_at": r.started_at,
            "finished_at": r.finished_at,
            "status": r.status,
            "trigger": r.trigger,
            "models_run": r.models_run,
        }
        for r in runs
    ]


def _shown_snapshots(user: dict, conn, snapshots: list) -> list[dict]:
    """Snapshots as ``user`` is shown them: how many rows one holds, and how large it is, say how
    many rows the table had, the ones a row policy filters for this reader too."""
    withheld = _counts_withheld(user, conn) if conn is not None else (lambda _name=None: user.get("role") != "admin")
    return [
        {
            "run_id": s.run_id,
            "model_name": s.model_name,
            "row_count": None if (kept := withheld(s.model_name)) else s.row_count,
            "col_count": s.col_count,
            "schema_hash": s.schema_hash,
            "size_bytes": None if kept else s.size_bytes,
            "checksum": None if kept else s.checksum,
            "file_path": s.file_path,
            "created_at": s.created_at,
        }
        for s in snapshots
    ]


@router.get("/api/rewind/snapshots")
def get_rewind_snapshots(request: Request, limit: PageLimit = 5000, conn: DbConnReadOnlyOptional = None) -> list[dict]:
    """Get all snapshot metadata for the DAG time slider.

    Returns all snapshots in one batch for fast client-side rendering.
    """
    user = _require_permission(request, "read")
    from havn.engine.snapshots import get_all_snapshots

    project_dir = _get_project_dir()
    return _shown_snapshots(user, conn, get_all_snapshots(project_dir, limit=limit))


@router.get("/api/rewind/snapshots/{run_id}")
def get_run_snapshots(request: Request, run_id: str, conn: DbConnReadOnlyOptional = None) -> list[dict]:
    """Get snapshots for a specific run."""
    user = _require_permission(request, "read")
    from havn.engine.snapshots import get_snapshots_for_run

    project_dir = _get_project_dir()
    return _shown_snapshots(user, conn, get_snapshots_for_run(project_dir, run_id))


@router.get("/api/rewind/sample/{run_id}/{model_name:path}")
def get_snapshot_sample_endpoint(
    request: Request, run_id: str, model_name: str, limit: PageLimit = 100,
    conn: DbConnReadOnlyOptional = None,
) -> dict:
    """Preview data from a snapshot."""
    user = _require_permission(request, "read")
    if _rows_withheld(user, conn, model_name):
        raise HTTPException(
            403,
            f"Masking or row policies apply to you on {model_name}, and a snapshot holds the table "
            "as it was built. Query the table to see what it holds for you.",
        )
    from havn.engine.snapshots import get_snapshot_sample

    project_dir = _get_project_dir()
    result = get_snapshot_sample(project_dir, run_id, model_name, limit=limit)
    if result.get("error"):
        raise HTTPException(404, result["error"])
    return result


@router.post("/api/rewind/restore")
def restore_endpoint(request: Request, req: RestoreRequest, conn: DbConn) -> dict:
    """Restore a model from a snapshot, optionally with downstream cascade."""
    user = _require_permission(request, "execute")
    from havn.engine.snapshots import restore_snapshot, restore_with_cascade

    project_dir = _get_project_dir()
    config = _get_config()
    transform_dir = project_dir / "transform"

    hold_for = (user.get("username") or "local") if req.hold else None
    if req.cascade:
        result = restore_with_cascade(
            project_dir, conn, req.run_id, req.model_name, transform_dir,
            db_config=config.database, hold_for=hold_for,
        )
    else:
        result = restore_snapshot(project_dir, conn, req.run_id, req.model_name, hold_for=hold_for)

    if result["status"] == "error":
        raise HTTPException(400, result["message"])

    try:
        from havn.engine.audit import log_audit

        client_ip = request.client.host if request.client else None
        log_audit(
            conn,
            user=user["username"],
            action="snapshot_restore",
            resource=req.model_name,
            detail=f"run_id={req.run_id}, cascade={req.cascade}, hold={req.hold}",
            ip_address=client_ip,
        )
    except Exception:
        pass

    return result


@router.get("/api/rewind/downstream/{model_name:path}")
def get_downstream_endpoint(request: Request, model_name: str) -> dict:
    """Get downstream models for a given model."""
    _require_permission(request, "read")
    from havn.engine.snapshots import get_downstream_models

    project_dir = _get_project_dir()
    transform_dir = project_dir / "transform"
    downstream = get_downstream_models(model_name, transform_dir)
    return {"model": model_name, "downstream": downstream}


@router.get("/api/rewind/holds")
def list_holds(request: Request, conn: DbConnReadOnlyOptional = None) -> dict:
    """The tables builds leave alone, and who put them back."""
    user = _require_permission(request, "read")
    from havn.engine.holds import held_models

    if conn is None:
        return {}
    noted = _details_withheld(user, conn)
    return {name: {**h, "reason": DETAILS_KEPT_BACK} if noted(name) else h for name, h in held_models(conn).items()}


@router.get("/api/rewind/builders/{model_name:path}")
def list_builders(request: Request, model_name: str, conn: DbConnReadOnlyOptional = None) -> list[dict]:
    """The scheduled jobs that build a model, the next to run first."""
    _require_permission(request, "read")
    from havn.engine.holds import jobs_that_build

    return jobs_that_build(_get_project_dir(), model_name, conn)


class ReleaseRequest(BaseModel):
    model_name: str = Field(..., min_length=1)


@router.post("/api/rewind/release")
def release_endpoint(request: Request, req: ReleaseRequest, conn: DbConn) -> dict:
    """Let builds write a restored table again."""
    user = _require_permission(request, "execute")
    from havn.engine.audit import log_audit
    from havn.engine.holds import release

    if not release(conn, req.model_name):
        raise HTTPException(404, f"{req.model_name} is not held")
    log_audit(conn, user=user.get("username") or "local", action="snapshot_release", resource=req.model_name,
              ip_address=request.client.host if request.client else None)
    return {"status": "released", "model": req.model_name}


@router.post("/api/rewind/gc")
def run_gc_endpoint(request: Request) -> dict:
    """Run garbage collection on expired snapshots."""
    _require_permission(request, "execute")
    from havn.engine.snapshots import RewindConfig, run_gc

    project_dir = _get_project_dir()
    config = _get_config()
    rw_cfg = RewindConfig(
        enabled=config.rewind.enabled,
        retention=config.rewind.retention,
        max_storage=config.rewind.max_storage,
        dedup=config.rewind.dedup,
        exclude=config.rewind.exclude,
    )
    deleted = run_gc(project_dir, rw_cfg)
    return {"deleted": deleted}

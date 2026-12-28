"""Exports in the simple view: every script in ``export/``, whoever made it and wherever.

Seeing them takes ``read``. Previewing, running, scheduling and fetching a file take ``execute``,
and removing one takes ``write`` as well, as in the engineer view. A preview and a run happen as
the calling user. A file an export made holds what its last run could see, so it is only handed to
someone no mask or row policy applies to.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from havn.server.deps import DbConn, DbConnReadOnly, _get_config, _get_project_dir
from havn.server.deps import _require_simple_permission as _require_permission
from havn.server.routes.simple import _has, _require_enabled

logger = logging.getLogger("havn.server.simple")
router = APIRouter()


class ScheduleChange(BaseModel):
    selected: str = Field(max_length=20)


def _label(name: str) -> str:
    return f"Export: {name}"


def _running(name: str | None = None) -> bool:
    from havn.server.routes.pipeline import _pipeline_state

    label = str(_pipeline_state["operation_label"] or "")
    return bool(_pipeline_state["running"]) and (label == _label(name) if name else label.startswith(_label("")))


def shown(path):
    """A file to look at in a page. A web page or a drawing may hold a script, so it is sent as one that cannot run any."""
    from havn.engine import exports

    suffix = path.suffix.lower()
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    if suffix in (".html", ".htm", ".svg"):
        headers["Content-Security-Policy"] = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
    return FileResponse(path, media_type=exports.MEDIA.get(suffix, "application/octet-stream"), headers=headers)


@router.get("/api/simple/exports/previews/{token}/{file}")
def kept_preview_file(token: str, file: str, request: Request):
    """A PDF, picture or web page from a preview, for the person who made the preview."""
    _require_enabled()
    user = _require_permission(request, "execute")
    from havn.engine import exports

    try:
        return shown(exports.kept_file(_get_project_dir(), token, file, str(user.get("username") or "local")))
    except KeyError:
        raise HTTPException(404, "The preview is no longer kept") from None


def _path(name: str):
    from havn.engine import exports

    try:
        path = exports.script_path(_get_project_dir(), name)
    except KeyError:
        raise HTTPException(404, "Export not found") from None
    if not path.is_file():
        raise HTTPException(404, "Export not found")
    return path


def _may_fetch(conn, user: dict) -> bool:
    """Whether the files are for this user: they are what the last run saw, not what this user may see."""
    from havn.engine.runner import governed_viewer

    return _has(user, "execute") and governed_viewer(conn, user, _get_project_dir()) is None


def _schedule(name: str, conn=None) -> dict:
    from havn.engine.orchestration import _find_job
    from havn.engine.wizard.flows import new_export
    from havn.engine.wizard.flows.new_question import schedule_timezone
    from havn.engine.wizard.meeting_schedule import scheduler_runs

    job = _find_job(_get_project_dir(), new_export.job_name(name))
    crons = list(job.schedules or ([job.cron] if job.cron else [])) if job is not None and job.enabled else []
    known = next((sid for sid, _, c in new_export.SCHEDULES if [c] == crons or (c is None and not crons)), None)
    return {"selected": known, "cron": crons[0] if crons else None, "timezone": schedule_timezone(_get_config()),
            "options": [sid for sid, _, _ in new_export.SCHEDULES],
            "scheduler_runs": conn is None or scheduler_runs(conn)}


def _can(conn, user: dict) -> dict:
    return {"make": _has(user, "write", "execute"), "run": _has(user, "execute"), "fetch": _may_fetch(conn, user),
            "engineer": not _simple_only(user)}


def _simple_only(user: dict) -> bool:
    from havn.engine.wizard.access import is_simple_only

    return is_simple_only(user)


@router.get("/api/simple/exports")
def list_exports(request: Request, conn: DbConnReadOnly) -> dict:
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine import exports

    found = exports.list_exports(_get_project_dir(), conn)
    for e in found:
        e["running"] = _running(e["name"])
        e["schedule"] = _schedule(e["name"])["selected"]
    return {"exports": found, "can": _can(conn, user)}


@router.get("/api/simple/exports/{name}")
def get_export(name: str, request: Request, conn: DbConnReadOnly) -> dict:
    _require_enabled()
    user = _require_permission(request, "read")
    from havn.engine import exports

    _path(name)
    one = next((e for e in exports.list_exports(_get_project_dir(), conn) if e["name"] == name), None)
    if one is None:
        raise HTTPException(404, "Export not found")
    return {**one, "running": _running(name), "schedule": _schedule(name, conn), "can": _can(conn, user)}


@router.post("/api/simple/exports/{name}/preview")
def preview_export(name: str, request: Request, conn: DbConn) -> dict:
    """What the export would make now, without making it."""
    _require_enabled()
    user = _require_permission(request, "execute")
    from havn.engine import exports
    from havn.engine.wizard.flows import new_export
    from havn.server.routes.simple import _locale

    shown = exports.preview(conn, _path(name), run_as=user, project_dir=_get_project_dir())
    return {"ok": shown["ok"], "error": shown["error"], "children": new_export.shown_children(_locale(request), shown, name)[:30]}


@router.post("/api/simple/exports/{name}/run")
def run_export(name: str, request: Request) -> dict:
    """Start the export in the background; the page asks how it went."""
    _require_enabled()
    user = _require_permission(request, "execute")
    from havn.engine.runner import run_script
    from havn.engine.write_queue import cursor_for
    from havn.server.deps import _get_shared_conn
    from havn.server.routes.pipeline import _finish_operation, _start_operation

    path = _path(name)

    def work() -> None:
        try:
            cursor = cursor_for(_get_shared_conn())
            try:
                run_script(cursor, path, "export", force=True, run_as=user)
            finally:
                cursor.close()
        except Exception:  # noqa: BLE001 - the run log has the script's own error
            logger.exception("Running an export from the simple view failed")
        finally:
            _finish_operation()

    started = _start_operation("script", _label(name), work, ())
    if started.get("status") == "already_running":
        raise HTTPException(409, started.get("message") or "An operation is already running.")
    return {"status": "started"}


@router.put("/api/simple/exports/{name}/schedule")
def schedule_export(name: str, body: ScheduleChange, request: Request, conn: DbConnReadOnly) -> dict:
    _require_enabled()
    _require_permission(request, "execute")
    _require_permission(request, "write")
    from havn.engine.wizard.flows import new_export

    _path(name)
    chosen = next(((sid, cron) for sid, _, cron in new_export.SCHEDULES if sid == body.selected), None)
    if chosen is None:
        raise HTTPException(400, "Unknown schedule")
    new_export.put_on_schedule(_get_project_dir(), name, chosen[1], _get_config())
    return _schedule(name, conn)


@router.delete("/api/simple/exports/{name}")
def delete_export(name: str, request: Request) -> dict:
    """Remove the script, its schedule and the files it made."""
    _require_enabled()
    user = _require_permission(request, "write")
    _require_permission(request, "execute")
    from havn.engine import exports
    from havn.engine.orchestration import delete_job
    from havn.engine.wizard.flows import new_export
    from havn.server.deps import _get_shared_conn, cursor_for

    _path(name)
    if _running(name):
        raise HTTPException(409, "The export is running")
    project_dir = _get_project_dir()
    cur = cursor_for(_get_shared_conn())
    try:
        exports.remove(cur, project_dir, name, user=str(user.get("username") or "local"))
    finally:
        cur.close()
    delete_job(project_dir, new_export.job_name(name))
    return {"removed": name}


def _pages(name: str, file: str, request: Request, conn) -> list:
    _require_enabled()
    user = _require_permission(request, "execute")
    from havn.engine import exports

    if not _may_fetch(conn, user):
        raise HTTPException(403, "This file holds what its last run could see, which is more than you may")
    try:
        return exports.pdf_pages(_get_project_dir(), exports.output_file(_get_project_dir(), name, file))
    except KeyError:
        raise HTTPException(404, "File not found") from None


@router.get("/api/simple/exports/{name}/pages/{file:path}")
def export_file_pages(name: str, file: str, request: Request, conn: DbConnReadOnly, page: int | None = None):
    """Pictures of the first pages of a PDF the last run made: how many there are, or with ``page`` one of them."""
    drawn = _pages(name, file, request, conn)
    if page is None:
        return {"pages": len(drawn)}
    if not 1 <= page <= len(drawn):
        raise HTTPException(404, "There is no picture of that page")
    return shown(drawn[page - 1])


@router.get("/api/simple/exports/{name}/files/{file:path}")
def export_file(name: str, file: str, request: Request, conn: DbConnReadOnly):
    _require_enabled()
    user = _require_permission(request, "execute")
    from havn.engine import exports

    if not _may_fetch(conn, user):
        raise HTTPException(403, "This file holds what its last run could see, which is more than you may")
    try:
        path = exports.output_file(_get_project_dir(), name, file)
    except KeyError:
        raise HTTPException(404, "File not found") from None
    return FileResponse(path, filename=path.name)

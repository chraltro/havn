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

from havn.engine import exports
from havn.engine.orchestration import delete_job, find_job
from havn.engine.runner import governed_viewer
from havn.engine.wizard.access import is_simple_only
from havn.engine.wizard.flows import new_export
from havn.engine.write_queue import cursor_for
from havn.server.deps import DbConn, DbConnReadOnly, get_config, get_project_dir, get_shared_conn
from havn.server.deps import require_simple_permission as _require_permission
from havn.server.routes.pipeline import pipeline_state
from havn.server.routes.simple.base import has_all, locale_of, require_enabled

logger = logging.getLogger("havn.server.simple")
router = APIRouter()


class ScheduleChange(BaseModel):
    selected: str = Field(max_length=20)


def _label(name: str) -> str:
    return f"Export: {name}"


def _running(name: str | None = None) -> bool:
    label = str(pipeline_state["operation_label"] or "")
    return bool(pipeline_state["running"]) and (label == _label(name) if name else label.startswith(_label("")))


def shown(path):
    """A file to look at in a page. A web page or a drawing may hold a script, so it is sent as one that cannot run any."""
    suffix = path.suffix.lower()
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    if suffix in (".html", ".htm", ".svg"):
        headers["Content-Security-Policy"] = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
    return FileResponse(path, media_type=exports.MEDIA.get(suffix, "application/octet-stream"), headers=headers)


@router.get("/api/simple/exports/previews/{token}/{file}")
def kept_preview_file(token: str, file: str, request: Request):
    """A PDF, picture or web page from a preview, for the person who made the preview."""
    require_enabled()
    user = _require_permission(request, "execute")

    try:
        return shown(exports.kept_file(get_project_dir(), token, file, str(user.get("username") or "local")))
    except KeyError:
        raise HTTPException(404, "The preview is no longer kept") from None


def _path(name: str):
    try:
        path = exports.script_path(get_project_dir(), name)
    except KeyError:
        raise HTTPException(404, "Export not found") from None
    if not path.is_file():
        raise HTTPException(404, "Export not found")
    return path


def _may_fetch(conn, user: dict) -> bool:
    """Whether the files are for this user: they are what the last run saw, not what this user may see."""
    return has_all(user, "execute") and governed_viewer(conn, user, get_project_dir()) is None


def _schedule(name: str, conn=None) -> dict:
    from havn.engine.wizard.flows.question.schedule import schedule_timezone
    from havn.engine.wizard.meetings.meeting_schedule import scheduler_runs

    job = find_job(get_project_dir(), new_export.job_name(name))
    crons = list(job.schedules or ([job.cron] if job.cron else [])) if job is not None and job.enabled else []
    known = next((sid for sid, _, c in new_export.SCHEDULES if [c] == crons or (c is None and not crons)), None)
    return {"selected": known, "cron": crons[0] if crons else None, "timezone": schedule_timezone(get_config()),
            "options": [sid for sid, _, _ in new_export.SCHEDULES],
            "scheduler_runs": conn is None or scheduler_runs(conn)}


def _can(conn, user: dict) -> dict:
    return {"make": has_all(user, "write", "execute"), "run": has_all(user, "execute"), "fetch": _may_fetch(conn, user),
            "engineer": not _simple_only(user)}


def _simple_only(user: dict) -> bool:
    return is_simple_only(user)


@router.get("/api/simple/exports")
def list_exports(request: Request, conn: DbConnReadOnly) -> dict:
    require_enabled()
    user = _require_permission(request, "read")

    found = exports.list_exports(get_project_dir(), conn)
    for e in found:
        e["running"] = _running(e["name"])
        e["schedule"] = _schedule(e["name"])["selected"]
    return {"exports": found, "can": _can(conn, user)}


@router.get("/api/simple/exports/{name}")
def get_export(name: str, request: Request, conn: DbConnReadOnly) -> dict:
    require_enabled()
    user = _require_permission(request, "read")

    _path(name)
    one = next((e for e in exports.list_exports(get_project_dir(), conn) if e["name"] == name), None)
    if one is None:
        raise HTTPException(404, "Export not found")
    return {**one, "running": _running(name), "schedule": _schedule(name, conn), "can": _can(conn, user)}


@router.post("/api/simple/exports/{name}/preview")
def preview_export(name: str, request: Request, conn: DbConn) -> dict:
    """What the export would make now, without making it."""
    require_enabled()
    user = _require_permission(request, "execute")

    shown = exports.preview(conn, _path(name), run_as=user, project_dir=get_project_dir())
    return {"ok": shown["ok"], "error": shown["error"],
            "children": new_export.shown_children(locale_of(request), shown, name)[:30]}


@router.post("/api/simple/exports/{name}/run")
def run_export(name: str, request: Request) -> dict:
    """Start the export in the background; the page asks how it went."""
    require_enabled()
    user = _require_permission(request, "execute")
    from havn.engine.runner import run_script
    from havn.server.routes.pipeline import finish_operation, start_operation

    path = _path(name)

    def work() -> None:
        try:
            cursor = cursor_for(get_shared_conn())
            try:
                run_script(cursor, path, "export", force=True, run_as=user)
            finally:
                cursor.close()
        except Exception:  # noqa: BLE001 - the run log has the script's own error
            logger.exception("Running an export from the simple view failed")
        finally:
            finish_operation()

    started = start_operation("script", _label(name), work, ())
    if started.get("status") == "already_running":
        raise HTTPException(409, started.get("message") or "An operation is already running.")
    return {"status": "started"}


@router.put("/api/simple/exports/{name}/schedule")
def schedule_export(name: str, body: ScheduleChange, request: Request, conn: DbConnReadOnly) -> dict:
    require_enabled()
    _require_permission(request, "execute")
    _require_permission(request, "write")

    _path(name)
    chosen = next(((sid, cron) for sid, _, cron in new_export.SCHEDULES if sid == body.selected), None)
    if chosen is None:
        raise HTTPException(400, "Unknown schedule")
    new_export.put_on_schedule(get_project_dir(), name, chosen[1], get_config())
    return _schedule(name, conn)


@router.delete("/api/simple/exports/{name}")
def delete_export(name: str, request: Request) -> dict:
    """Remove the script, its schedule and the files it made."""
    require_enabled()
    user = _require_permission(request, "write")
    _require_permission(request, "execute")
    from havn.server.deps import cursor_for, get_shared_conn

    _path(name)
    if _running(name):
        raise HTTPException(409, "The export is running")
    project_dir = get_project_dir()
    cur = cursor_for(get_shared_conn())
    try:
        exports.remove(cur, project_dir, name, user=str(user.get("username") or "local"))
    finally:
        cur.close()
    delete_job(project_dir, new_export.job_name(name))
    return {"removed": name}


def _pages(name: str, file: str, request: Request, conn) -> list:
    require_enabled()
    user = _require_permission(request, "execute")

    if not _may_fetch(conn, user):
        raise HTTPException(403, "This file holds what its last run could see, which is more than you may")
    try:
        return exports.pdf_pages(get_project_dir(), exports.output_file(get_project_dir(), name, file))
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
    require_enabled()
    user = _require_permission(request, "execute")

    if not _may_fetch(conn, user):
        raise HTTPException(403, "This file holds what its last run could see, which is more than you may")
    try:
        path = exports.output_file(get_project_dir(), name, file)
    except KeyError:
        raise HTTPException(404, "File not found") from None
    return FileResponse(path, filename=path.name)

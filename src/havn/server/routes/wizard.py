"""Wizard sessions for the simple view: create, read, answer, cancel.

Every handler here returns at once. Work that calls a language model or
writes to the warehouse runs in the session's job thread, and the handler
answers with the pending step the client polls.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from havn.engine import exports, no_python
from havn.engine.governance.viewer import on_page
from havn.engine.wizard import sessions
from havn.engine.wizard.config import load_wizard_config
from havn.engine.wizard.flows import spreadsheet
from havn.engine.wizard.flows.question.result import result_answer
from havn.engine.wizard.numbers import yesterday
from havn.engine.wizard.saved import answers
from havn.engine.wizard.steps import FieldErrors
from havn.server.deps import DbConnReadOnly, get_config, require_user
from havn.server.routes.simple.base import answer_or_404
from havn.server.routes.simple.dashboards import dashboard_or_404
from havn.server.routes.judgements import check_can_look
from havn.server.routes.simple.reports import check_can_draft
from havn.server.routes.simple.rows import drill_payload
from havn.server.wizard_runtime import ServerRuntime

router = APIRouter()


class CreateRequest(BaseModel):
    kind: str
    locale: str | None = None
    #: The connection the session is about, for ``remove_source`` or to replace a source's data;
    #: for ``explain_answer`` and ``ask_about`` the answer, for ``draft_report`` the report and perhaps one box of it.
    source: str | None = Field(default=None, max_length=200)
    #: The dashboard to change, for ``new_dashboard``.
    dashboard: str | None = Field(default=None, max_length=200)
    #: Make a ``new_dashboard`` at once from what there is, with nothing to choose first.
    at_once: bool = False
    #: The slug of the saved answer a ``new_question`` goes on from.
    answer: str | None = Field(default=None, max_length=200)


class AnswerRequest(BaseModel):
    step_id: str
    action: str
    values: dict[str, Any] | None = None
    text: str | None = Field(default=None, max_length=20000)


def _wizard_config():
    return load_wizard_config(get_config())


def _require_enabled() -> None:
    if not _wizard_config().enabled:
        raise HTTPException(404, "Not found")


def _runtime():
    return ServerRuntime()


def _payload(session) -> dict:
    return {"session": session.public(), "step": session.step}


def _locale(requested: str | None) -> str:
    return requested if requested in ("nb", "en") else _wizard_config().locale


def session_call(fn):
    """Run ``fn`` and map the flow engine's exceptions onto HTTP answers."""
    from havn.engine.wizard import flows, sessions

    try:
        return _payload(fn())
    except sessions.SessionNotFound:
        raise HTTPException(404, "Session not found")
    except flows.Forbidden as e:
        raise HTTPException(403, e.message)
    except flows.Conflict as e:
        return JSONResponse(status_code=409, content=_payload(e.session))
    except FieldErrors as e:
        return JSONResponse(status_code=400, content={"field_errors": e.errors})


def _check_id(session_id: str) -> None:
    if not sessions.valid_id(session_id):
        raise HTTPException(404, "Session not found")


def _without_yesterday(rt) -> bool:
    """Whether any source has not been loaded since yesterday ended."""
    from havn.engine.dashboards.windows import workspace_today

    with rt.read_cursor() as cur:
        return cur is not None and yesterday.missing(cur, rt.project_dir, workspace_today(rt.config())) is not None


@router.post("/api/wizard/sessions")
def create_session(body: CreateRequest, request: Request):
    _require_enabled()
    user = require_user(request)
    from havn.engine.wizard import flows

    try:
        flow = flows.flow_for(body.kind)
    except KeyError:
        raise HTTPException(400, f"Unknown wizard kind: {body.kind}")

    if no_python.is_no_python(user) and flow.kind not in no_python.WIZARD_KINDS:
        raise HTTPException(403, no_python.REFUSED)
    rt = _runtime()
    if body.answer is not None:
        if flow.kind != "new_question" or not answers.valid_slug(body.answer):
            raise HTTPException(404, "Answer not found")
        try:
            return session_call(lambda: flows.create(rt, body.kind, user, _locale(body.locale), source=body.answer))
        except KeyError:
            raise HTTPException(404, "Answer not found") from None
    if flow.kind == "tidy_models":  # begun from its own page, with the models it is about (routes/tidy.py)
        raise HTTPException(400, "Begin a merge with POST /api/tidy/merge")
    if flow.kind in ("explain_answer", "ask_about", "place_accounts"):
        answer_or_404(body.source or "")
    elif flow.kind == "draft_report":
        check_can_draft(body.source or "")
    elif flow.kind == "look_through":
        check_can_look(body.source or "", user)
    elif flow.kind == "new_export":
        if body.source is not None:
            try:
                known = exports.script_path(rt.project_dir, body.source).is_file()
            except KeyError:
                known = False
            if not known:
                raise HTTPException(404, "Export not found")
    elif body.source is not None or flow.kind in ("remove_source", "source_tables", "load_source"):
        from havn.engine.ingest_sources import project_sources
        from havn.engine.wizard.flows.new_source import connections

        other = flow.kind in ("new_dashboard", "new_question")
        # A source made outside the simple view can be loaded from it, and its tables chosen when its connector
        # wrote the script. The rest is changed where it was made.
        known = connections(rt.project_dir) if flow.kind not in ("load_source", "source_tables") else {
            n: e for n, e in project_sources(rt.project_dir).items() if flow.kind == "load_source" or not e.get("outside") or e.get("takes")}
        if flow.kind == "load_source" and body.source is None and _without_yesterday(rt):
            return session_call(lambda: flows.create(rt, body.kind, user, _locale(body.locale), source=""))
        if flow.begin is None or other or body.source not in known:
            raise HTTPException(404, "Source not found")
    if body.dashboard is not None:
        if flow.kind != "new_dashboard":
            raise HTTPException(404, "Dashboard not found")

        with rt.write_cursor() as cur:
            dashboard_or_404(cur, body.dashboard, user)
    about = body.dashboard if body.dashboard is not None else "" if body.at_once and flow.kind == "new_dashboard" else body.source
    return session_call(lambda: flows.create(rt, body.kind, user, _locale(body.locale), source=about))


@router.post("/api/wizard/sessions/{session_id}/upload")
async def upload_file(session_id: str, request: Request, name: str = Query(default="", max_length=400), more: bool = Query(default=False)):
    """The file for a spreadsheet source, as the raw body. ``name`` is what it is called on the user's computer.
    With ``more`` it comes after those sent before it, and is no replacement for them.

    Who may send one is settled before the body is read, and reading stops at the size limit.
    """

    from havn.connectors.spreadsheet_reader import MAX_BYTES
    from havn.engine.wizard import flows, sessions
    from havn.engine.wizard.copy import t

    _require_enabled()
    _check_id(session_id)
    user = require_user(request)
    rt = _runtime()

    def refuse(e: Exception):
        if isinstance(e, sessions.SessionNotFound):
            raise HTTPException(404, "Session not found")
        if isinstance(e, flows.Forbidden):
            raise HTTPException(403, e.message)
        return JSONResponse(status_code=409, content=_payload(e.session))

    refusals = (sessions.SessionNotFound, flows.Forbidden, flows.Conflict)
    try:
        await run_in_threadpool(spreadsheet.check_can_upload, rt, session_id, user)
    except refusals as e:
        return refuse(e)
    folder = sessions.private_dir(rt.project_dir / spreadsheet.UPLOADS_DIR)
    fd, part = tempfile.mkstemp(dir=folder, prefix=".part_")
    try:
        size = 0
        with open(fd, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(413, t("sheet.too_big", _locale(None), megabytes=MAX_BYTES // 1024 // 1024))
                f.write(chunk)
        if not size:
            raise HTTPException(400, t("upload.missing", _locale(None)))
        return await run_in_threadpool(lambda: spreadsheet.attach(rt, session_id, user, Path(part), name, more=more))
    except spreadsheet.TooManyFiles:
        raise HTTPException(400, t("upload.too_many", _locale(None), most=spreadsheet.MOST_FILES))
    except refusals as e:
        return refuse(e)
    finally:
        Path(part).unlink(missing_ok=True)


@router.get("/api/wizard/sessions")
def list_sessions(request: Request, open: bool = True):
    _require_enabled()
    user = require_user(request)
    from havn.engine.wizard import flows, sessions

    rt = _runtime()
    flows.mark_interrupted(rt)
    if open:
        found = sessions.list_open(rt.project_dir, str(user.get("username")))
    else:
        found = [s for s in sessions.all_sessions(rt.project_dir) if s.user == user.get("username")]
    return {"sessions": [s.public() for s in found]}


@router.get("/api/wizard/sessions/{session_id}")
def get_session(session_id: str, request: Request):
    _require_enabled()
    _check_id(session_id)
    user = require_user(request)
    from havn.engine.wizard import flows

    rt = _runtime()
    return session_call(lambda: flows.get(rt, session_id, user))


@router.get("/api/wizard/sessions/{session_id}/drill")
def drill_session(session_id: str, request: Request, conn: DbConnReadOnly):
    """The rows behind one number on the result step, before the answer is confirmed
    and has a slug to drill by. Same parameters and response as an answer's drill."""
    _require_enabled()
    _check_id(session_id)
    user = require_user(request)
    from havn.engine.wizard import flows, sessions

    try:
        session = flows.get(_runtime(), session_id, user)
        answer = result_answer(session)
    except sessions.SessionNotFound:
        raise HTTPException(404, "Session not found")
    except flows.Conflict as e:
        return JSONResponse(status_code=409, content=_payload(e.session))
    return drill_payload(conn, answer, on_page(user), request)


@router.post("/api/wizard/sessions/{session_id}/answer")
def answer_session(session_id: str, body: AnswerRequest, request: Request):
    _require_enabled()
    _check_id(session_id)
    user = require_user(request)
    from havn.engine.wizard import flows

    rt = _runtime()
    return session_call(lambda: flows.answer(rt, session_id, body.model_dump(), user))


@router.post("/api/wizard/sessions/{session_id}/cancel")
def cancel_session(session_id: str, request: Request, unused: bool = False, idle: bool = False):
    _require_enabled()
    _check_id(session_id)
    user = require_user(request)
    from havn.engine.wizard import flows

    rt = _runtime()
    return session_call(lambda: flows.cancel(rt, session_id, user, unused=unused, idle=idle))

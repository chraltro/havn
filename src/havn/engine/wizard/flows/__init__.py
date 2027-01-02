"""Flows: state machines owned by the server.

A flow is a table of states. Each state builds its step on entry, handles
the answer to that step, and may have a background job that does the work
of the state and names the next state when it ends. No state outside the
table can be entered, and the language model never picks the next state: a
flow's code does, from what the model returned.

The engine here holds the protocol every flow shares: stale step ids and
answers during a job get 409 with the current step, invalid values get 400 with
field errors, a job that fails ends in the ``problem`` state with a message
that has passed through ``scrub_text``.
"""

from __future__ import annotations

import importlib
import logging
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from havn.clock import now_utc
from havn.engine import why
from havn.engine.ai.gate import scrub_text
from havn.engine.governance.viewer import on_page
from havn.engine.people import has_permission
from havn.engine.wizard import jobs, sessions, waits
from havn.engine.wizard.access import is_simple_only
from havn.engine.wizard.copy import t
from havn.engine.wizard.runtime import GateBusyError, Runtime
from havn.engine.wizard.sessions import Session
from havn.engine.wizard.steps import (
    FieldErrors,
    action,
    check_step,
    make_step,
    new_step_id,
    validate_answer,
)

logger = logging.getLogger("havn.wizard")

POLL_MS = 800
#: How long after it is on file a job may take to start, before it counts as gone.
JOB_STARTS_WITHIN_S = 10
MAX_TEXT = 2000


class WizardProblem(Exception):
    """A failure the user is told about in plain words (already safe to show).

    ``final``: the same step would end the same way, so it is not offered again.
    """

    def __init__(self, message: str, *, final: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.final = final


class Conflict(Exception):
    """The answer is for a step that is no longer current, or a job runs (HTTP 409)."""

    def __init__(self, session: Session) -> None:
        super().__init__("conflict")
        self.session = session


class Forbidden(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class Answer:
    action: str
    values: dict
    text: str | None


@dataclass
class Go:
    """What a handler returns: the next state, and data to set on the way."""

    state: str
    error: str | None = None
    #: For ``state == "@session"``: switch the client to another session.
    session: Session | None = None


class Ctx:
    """What a state function sees."""

    def __init__(self, rt: Runtime, session: Session, user: dict) -> None:
        self.rt = rt
        self.session = session
        # Sees what a page of the simple view shows (engine/governance/viewer.py). A script it runs reads everything.
        self.user = on_page(user)
        #: While a job runs, what it reports progress to and hears of a cancel from.
        self.handle: jobs.JobHandle | None = None
        #: What a job leaves to be done once its result is shown.
        self.later: Callable[[], None] | None = None

    @property
    def data(self) -> dict:
        return self.session.data

    @property
    def locale(self) -> str:
        return self.session.locale

    def t(self, key: str, **fmt) -> str:
        return t(key, self.locale, **fmt)


@dataclass
class State:
    name: str
    step: Callable[[Ctx], dict]
    handle: Callable[[Ctx, Answer], Go] | None = None
    #: Background work: ``job(ctx, handle) -> next state``. ``kind/state`` goes on in
    #: another flow, which starts there with the data the job left.
    job: Callable[[Ctx, jobs.JobHandle], str] | None = None
    #: Task list of a job state: ``[(id, copy key)]``.
    tasks: Callable[[Ctx], list[tuple[str, str]]] | None = None
    terminal: bool = False
    #: Position in the progress indicator, or None to show none.
    index: int | None = None
    #: A session that waits here holds no work worth keeping. The first state never does.
    unused: bool = False


@dataclass
class Flow:
    kind: str
    start: str
    states: dict[str, State]
    total: int
    #: Every permission the caller needs to create or answer the flow.
    permissions: tuple[str, ...] = ("write", "execute")
    #: Copy key shown when a permission is missing.
    forbidden_key: str = "needs_editor"
    identifiers: Callable[[Ctx], list[str]] = field(default=lambda ctx: [])
    #: For a session about one existing source, dashboard or saved answer: puts it in ``ctx.data``
    #: and returns the state to start in. Raises KeyError for one that is not there.
    begin: Callable[[Ctx, str], str] | None = None
    #: Whether the user may go on with a session, when the permissions alone do not say. The second
    #: argument is what a new session is about.
    allowed: Callable[[Ctx, str | None], bool] | None = None
    #: Removes what a session built and nobody confirmed. Runs in the background when it is cancelled.
    abandon: Callable[[Ctx], None] | None = None


FLOWS: dict[str, Flow] = {}


def register_flow(flow: Flow) -> Flow:
    """Add ``flow`` with the shared ``problem`` and ``cancelled`` states."""
    flow.states.setdefault("problem", State("problem", _problem_step, _problem_handle, terminal=False))
    flow.states.setdefault("cancelled", State("cancelled", cancelled_step, terminal=True))
    FLOWS[flow.kind] = flow
    return flow


def flow_for(kind: str) -> Flow:
    _load_builtin_flows()
    if kind not in FLOWS:
        raise KeyError(kind)
    return FLOWS[kind]


_builtin_loaded = False
_builtin_lock = threading.RLock()


def _load_builtin_flows() -> None:
    global _builtin_loaded
    if _builtin_loaded:
        return

    # Requests that come at the same moment wait for the first one's import: until
    # it is done, a flow that is not read yet looks like one that does not exist.
    with _builtin_lock:
        if _builtin_loaded:
            return
        for name in ("new_source", "new_question", "new_dashboard", "remove_source", "load_source", "explain_answer", "ask_about", "draft_report",
                     "look_through", "new_report", "new_export", "tidy_models", "place_accounts"):
            try:
                importlib.import_module(f"havn.engine.wizard.flows.{name}")
            except ModuleNotFoundError as e:
                if e.name != f"havn.engine.wizard.flows.{name}":
                    raise
        _builtin_loaded = True


# ---------------------------------------------------------------------------
# Shared states
# ---------------------------------------------------------------------------


def _problem_step(ctx: Ctx) -> dict:
    p = ctx.data.get("_problem") or {}
    locked = is_simple_only(ctx.user)
    final = bool(p.get("final") and p.get("back"))
    actions = []
    if p.get("from") and not final:
        actions.append(action("retry", ctx.t("action.retry"), "primary"))
    if p.get("back"):
        actions.append(action("back", ctx.t("action.back"), "primary" if final else "secondary"))
    if not locked:
        actions.append(action("engineer", ctx.t("action.engineer"), "quiet", href="/"))
    elif not actions:
        actions.append(action("home", ctx.t("action.home"), "primary", href="/simple"))
    return make_step(
        "problem", "message", ctx.t("problem.title"),
        props={"tone": "problem",
               "text": ctx.t("problem.text_final" if final else "problem.text_locked" if locked else "problem.text"),
               "details": p.get("message")},
        actions=actions,
    )


def _problem_handle(ctx: Ctx, answer: Answer) -> Go:
    p = ctx.data.get("_problem") or {}
    target = p.get("from") if answer.action == "retry" else p.get("back")
    if not target:
        return Go("problem")
    return Go(target)


def cancelled_step(ctx: Ctx) -> dict:
    return make_step(
        "cancelled", "message", ctx.t("cancelled.title"),
        props={"tone": "info", "text": ctx.t("cancelled.text")},
        actions=[action("home", ctx.t("action.home"), "primary", href="/simple")],
    )


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------


def check_permissions(flow: Flow, user: dict, locale: str) -> None:
    if not all(has_permission(user.get("role", ""), p) for p in flow.permissions):
        raise Forbidden(t(flow.forbidden_key, locale))


def _previous_state(session: Session, before: str) -> str | None:
    """The state entered before the last entry of ``before``, if any."""
    names = [h["state"] for h in session.history]
    for i in range(len(names) - 1, -1, -1):
        if names[i] == before:
            for j in range(i - 1, -1, -1):
                if names[j] not in (before, "problem"):
                    return names[j]
            return None
    return None


def _work(ctx: Ctx, state_name: str) -> str:
    return waits.key(ctx.session.kind, state_name, ctx.data.get("plan_source"))


def _done_on_the_way(s: Session, again: set[str]) -> list[dict]:
    """What was done on the page somebody is already waiting at, when one job hands over to the next."""
    if s.step.get("component") != "progress" or not s.job or s.job.get("status") != "done":
        return []
    return [{"id": x["id"], "label": x["label"], "status": "done"} for x in s.job.get("tasks") or []
            if x["status"] in ("done", "running") and x["id"] not in again]


def enter(ctx: Ctx, state_name: str, *, error: str | None = None) -> None:
    """Move the session into ``state_name``: build its step, start its job."""
    flow = flow_for(ctx.session.kind)
    if state_name not in flow.states:
        raise WizardProblem(f"unknown state {state_name!r}")
    state = flow.states[state_name]
    s = ctx.session
    s.state = state_name
    s.history.append({"state": state_name, "at": now_utc()})
    why.note(why.DID, f"{s.kind} went on to {state_name}")
    if state.job is None:
        step = state.step(ctx)
        if error:
            step["error"] = error
    else:
        ahead = [
            {"id": tid, "label": ctx.t(key), "status": "waiting"}
            for tid, key in (state.tasks(ctx) if state.tasks else [])
        ]
        tasks = _done_on_the_way(s, {x["id"] for x in ahead}) + ahead
        step = state.step(ctx)
        step["props"]["tasks"] = tasks
        step["props"]["usual_s"] = waits.usual(ctx.rt.project_dir, _work(ctx, state_name))
        step["pending"] = True
        step["poll_ms"] = POLL_MS
        s.job = {"id": secrets.token_hex(6), "state": state_name, "status": "running",
                 "tasks": [dict(x) for x in tasks], "started_at": now_utc(), "error": None}
    # A step that is one of several alike has its own count in its title.
    if state.index is not None and not step.pop("own_count", False):
        step["progress"] = {"index": state.index, "total": flow.total}
    step["state"] = state_name
    step["id"] = new_step_id()
    check_step(step)
    s.step = step
    s.finished = state.terminal


def _start_job(rt: Runtime, session_id: str, user: dict) -> None:
    def work() -> None:
        with sessions.lock_for(session_id):
            s = sessions.load(rt.project_dir, session_id)
        job = dict(s.job or {})
        flow = flow_for(s.kind)
        ctx = Ctx(rt, s, user)
        if job.get("status") != "running":
            return _abandon(ctx)  # cancelled before the thread got going
        state = flow.states[job["state"]]
        handle = ctx.handle = jobs.JobHandle(rt.project_dir, session_id, job["id"])
        next_state: str | None = None
        problem: str | None = None
        final = False
        try:
            next_state = state.job(ctx, handle)
        except jobs.JobCancelled:
            return _abandon(ctx)
        except WizardProblem as e:
            problem, final = e.message, e.final
        except GateBusyError:
            problem = ctx.t("problem.gate_timeout")
        except Exception as e:
            logger.exception("Wizard job %s/%s failed", session_id, job["state"])

            problem = scrub_text(f"{type(e).__name__}: {e}", flow.identifiers(ctx)) or ctx.t("problem.unexpected")
        with sessions.lock_for(session_id):
            fresh = sessions.load(rt.project_dir, session_id)
            stopped = not fresh.job or fresh.job.get("id") != job["id"] or fresh.job.get("status") != "running"
            if not stopped:
                _end_job(ctx, fresh, next_state, problem, final)
        if not stopped:
            if ctx.later:
                jobs.later(session_id, ctx.later)
            _after_enter(rt, fresh, user)
        elif fresh.state == "cancelled":
            _abandon(ctx)

    def run() -> None:
        try:
            work()
        except Exception:  # noqa: BLE001 - logged
            logger.exception("The job of wizard session %s ended without its last step", session_id)
            _never_pending(rt, session_id, user)

    try:
        # The job before this one saves its last step a moment before its thread ends.
        jobs.start(session_id, run, after=True)
    except RuntimeError:
        logger.exception("The job of wizard session %s could not be started", session_id)
        _never_pending(rt, session_id, user)


def _never_pending(rt: Runtime, session_id: str, user: dict) -> None:
    """A step says it is working only while something works: with no job behind it the page would ask for ever."""
    with sessions.lock_for(session_id):
        s = sessions.load(rt.project_dir, session_id)
        if s.job and s.job.get("status") == "running":
            _stopped(Ctx(rt, s, user), "problem.unexpected")


def _stopped(ctx: Ctx, key: str) -> None:
    """The session's job is gone: to ``problem``, where the same step can be tried again."""
    s = ctx.session
    s.job["status"], s.job["error"] = "failed", key.rpartition(".")[2]
    try:
        _to_problem(ctx, s.job.get("state") or s.state, ctx.t(key))
    except Exception:
        logger.exception("Could not end the job of wizard session %s", s.id)
        return
    s.revision += 1
    try:
        sessions.save(ctx.rt.project_dir, s)
    except OSError:  # a full disk is one of the things a job ends of; whoever waits is told all the same
        logger.exception("Wizard session %s could not be saved", s.id)


def _end_job(ctx: Ctx, fresh: Session, next_state: str | None, problem: str | None, final: bool = False) -> None:
    """Close the job on ``fresh``, with the data the job left, and enter the next state. Under the session's lock."""
    failed = fresh.job["state"]
    fresh.data = ctx.session.data
    fresh.job["status"] = "failed" if problem else "done"
    fresh.job["error"] = problem
    fresh.job["finished_at"] = now_utc()
    if not problem:
        waits.note(ctx.rt.project_dir, _work(ctx, failed), fresh.job.get("started_at"), fresh.job["finished_at"])
    fresh.job["tasks"] = [dict(x) for x in (fresh.step.get("props") or {}).get("tasks", fresh.job.get("tasks", []))]
    ctx.session = fresh
    if next_state and "/" in next_state:
        # The session is the other flow's from here, so "back" leads to where that one starts.
        fresh.kind, next_state = next_state.split("/", 1)
        fresh.history = [{"state": flow_for(fresh.kind).start, "at": now_utc()}]
    if problem:
        _to_problem(ctx, failed, problem, final=final)
    else:
        _enter_safely(ctx, next_state or "problem", failed)
    fresh.revision += 1
    sessions.save(ctx.rt.project_dir, fresh)


def _enter_safely(ctx: Ctx, state_name: str, came_from: str, *, error: str | None = None) -> None:
    """``enter``; a step that cannot be built becomes ``problem``, never a pending session or a server error."""
    try:
        enter(ctx, state_name, error=error)
    except Exception as e:  # noqa: BLE001 - logged, and shown scrubbed
        logger.exception("Entering the wizard state %s failed", state_name)
        _to_problem(ctx, came_from, scrub_text(f"{type(e).__name__}: {e}", flow_for(ctx.session.kind).identifiers(ctx)))


def _handled(ctx: Ctx, state: State, answer: Answer) -> Go:
    # The names of the fields only: what is typed in one can be a password.
    fields = {"fields": sorted(answer.values)}
    why.note(why.ASKED, f"pressed {answer.action} on {ctx.session.state}", text=answer.text, more=fields)
    go = state.handle(ctx, answer)
    if go.session is None:
        _enter_safely(ctx, go.state, ctx.session.state, error=go.error)
    return go


def _noted(ctx: Ctx):
    """What is done inside is written down as this session's (:mod:`havn.engine.why`)."""
    return why.thread(ctx.rt.project_dir, ctx.session.id, ctx.session.kind, ctx.session.user)


def _abandon(ctx: Ctx) -> None:
    """Run the flow's ``abandon`` for a cancelled session, and save what it left of the session's data."""
    flow, s = flow_for(ctx.session.kind), ctx.session
    if flow.abandon is None:
        return
    try:
        flow.abandon(ctx)
        with sessions.lock_for(s.id):
            fresh = sessions.load(ctx.rt.project_dir, s.id)
            fresh.data = s.data
            sessions.save(ctx.rt.project_dir, fresh)
    except Exception:
        logger.exception("Could not remove what wizard session %s built", s.id)


def _to_problem(ctx: Ctx, failed_state: str, message: str, *, final: bool = False) -> None:
    # What was asked on failed, and what had been answered in words stands: that is the page to go back to.
    answered = any(not turn.get("chart") for turn in ctx.data.get("turns") or [])
    ctx.data["_problem"] = {
        "from": failed_state,
        "back": "findings" if answered and failed_state != "findings" else _previous_state(ctx.session, failed_state),
        "message": message,
        "final": final,
    }
    why.note(why.FAILED, f"{failed_state} stopped", text=message)
    enter(ctx, "problem")


def _after_enter(rt: Runtime, session: Session, user: dict) -> None:
    """Start the job of the state just entered, outside the session lock."""
    if session.job and session.job.get("status") == "running" and session.step.get("pending"):
        with _noted(Ctx(rt, session, user)):
            _start_job(rt, session.id, user)


def _job_is_gone(s: Session) -> bool:
    """Whether the session waits for a job that no longer runs: one that could not save what it came to, or start the next."""
    if not s.job or s.job.get("status") != "running" or not s.step.get("pending") or jobs.running(s.id):
        return False
    # A job is on file a moment before its thread starts.
    return (datetime.now(timezone.utc) - datetime.fromisoformat(s.job["started_at"])).total_seconds() > JOB_STARTS_WITHIN_S


def mark_interrupted(rt: Runtime) -> None:
    """Sessions whose job was running when the process stopped: to ``problem``."""

    def mark(s: Session) -> None:
        _stopped(Ctx(rt, s, {"username": s.user, "role": "admin"}), "problem.interrupted")

    def abandoned(s: Session) -> None:
        ctx = Ctx(rt, s, {"username": s.user, "role": "admin"})
        jobs.start(s.id, lambda: _abandon(ctx), after=True)

    sessions.interrupted_once(rt.project_dir, mark, abandoned)


def create(rt: Runtime, kind: str, user: dict, locale: str, *, source: str | None = None) -> Session:
    """Start a session. ``source`` is the connection, dashboard or answer it is about, for a flow that has ``begin``."""
    flow = flow_for(kind)
    check_permissions(flow, user, locale)
    mark_interrupted(rt)
    sessions.prune(rt.project_dir)
    for old in sessions.left_behind(rt.project_dir):
        try:
            cancel(rt, old.id, {"username": old.user, "role": "admin"})
        except Exception:  # noqa: BLE001 - it waits for the next one; the session asked for must still start
            logger.warning("What session %s left behind could not be removed", old.id, exc_info=True)
    s = Session(id=sessions.new_id(), kind=kind, user=str(user.get("username") or "local"), locale=locale)
    with sessions.lock_for(s.id):
        ctx = Ctx(rt, s, user)
        if flow.allowed is not None and not flow.allowed(ctx, source):
            raise Forbidden(t(flow.forbidden_key, locale))
        with _noted(ctx):
            why.note(why.ASKED, f"started {kind}", f"from {source}" if source else "")
            enter(ctx, flow.begin(ctx, source) if source is not None and flow.begin else flow.start)
        s.revision = 1
        sessions.save(rt.project_dir, s)
    _after_enter(rt, s, user)
    return s


def get(rt: Runtime, session_id: str, user: dict) -> Session:
    mark_interrupted(rt)
    with sessions.lock_for(session_id):
        s = sessions.load(rt.project_dir, session_id)
        if _job_is_gone(s):
            logger.error("The job of wizard session %s ended without a result", session_id)
            _stopped(Ctx(rt, s, {"username": s.user, "role": "admin"}), "problem.unexpected")
        elif s.state == "findings" and s.user == user.get("username") and "turns" not in s.step["props"]:
            enter(Ctx(rt, s, user), "findings")  # from before an answer in words could be saved and asked on
            sessions.save(rt.project_dir, s)
    _check_owner(s, user)
    if s.state == "problem":
        # Written for whoever ran the job, which after a restart is nobody:
        # what a locked user may be offered depends on the one reading.
        fresh = _problem_step(Ctx(rt, s, user))
        s.step = {**s.step, "props": fresh["props"], "actions": fresh["actions"]}
    return s


def _check_owner(s: Session, user: dict) -> None:
    if s.user != user.get("username") and user.get("role") != "admin":
        raise sessions.SessionNotFound(s.id)


def answer(rt: Runtime, session_id: str, body: dict, user: dict) -> Session:
    """Apply one answer. Raises Conflict (409), FieldErrors (400), Forbidden (403)."""
    mark_interrupted(rt)
    with sessions.lock_for(session_id):
        s = sessions.load(rt.project_dir, session_id)
        _check_owner(s, user)
        flow = flow_for(s.kind)
        check_permissions(flow, user, s.locale)
        if flow.allowed is not None and not flow.allowed(Ctx(rt, s, user), None):
            raise Forbidden(t(flow.forbidden_key, s.locale))
        if body.get("step_id") != s.step.get("id"):
            raise Conflict(s)
        if s.job and s.job.get("status") == "running":
            raise Conflict(s)
        state = flow.states[s.state]
        # A finished session still takes the navigation answers of its last
        # screen (ask a question, connect another source); nothing else.
        if s.finished and state.handle is None:
            raise Conflict(s)
        text = body.get("text")
        text = str(text).strip()[:MAX_TEXT] if text is not None else None
        text = text or None
        if text is not None and not (s.step.get("free_text") or {}).get("enabled"):
            text = None
        values = validate_answer(s.step, str(body.get("action") or ""), body.get("values"), text, s.locale)
        if state.handle is None:
            raise Conflict(s)
        ctx = Ctx(rt, s, user)
        with _noted(ctx):
            go = _handled(ctx, state, Answer(str(body.get("action")), values, text))
        if go.session is not None:
            return go.session
        s.revision += 1
        sessions.save(rt.project_dir, s)
    _after_enter(rt, s, user)
    return s


def cancel(rt: Runtime, session_id: str, user: dict, *, unused: bool = False, idle: bool = False) -> Session:
    """Cancel a session. ``unused`` only one nobody got anywhere with: the caller read the list of
    sessions a while ago, and another tab may have gone on since. ``idle`` only one nobody is at
    either: a session the caller did not start itself may be open in another tab, about to be answered."""
    mark_interrupted(rt)
    running = False
    with sessions.lock_for(session_id):
        s = sessions.load(rt.project_dir, session_id)
        _check_owner(s, user)
        flow = flow_for(s.kind)
        if s.finished or (unused and s.state != flow.start and not flow.states[s.state].unused) or (
                idle and sessions.in_use(s)):
            return s
        if s.job and s.job.get("status") == "running":
            running = True  # the job itself removes what it built, when it notices
            jobs.cancel_event(s.id).set()
            s.job["status"] = "cancelled"
        ctx = Ctx(rt, s, user)
        with _noted(ctx):
            enter(ctx, "cancelled")
        s.revision += 1
        sessions.save(rt.project_dir, s)
    if not running and flow_for(s.kind).abandon is not None and any(
            s.data.get(k) for k in ("build", "before", "unfinished", "fresh", "upload", "waiting", "placed", "staged")):
        ctx = Ctx(rt, sessions.load(rt.project_dir, session_id), user)
        with _noted(ctx):
            jobs.start(session_id, lambda: _abandon(ctx), after=True)
    return s


def problem(ctx: Ctx, message: str) -> Go:
    """From a handler: go to ``problem`` with ``message`` (retry re-enters this state)."""
    ctx.data["_problem"] = {
        "from": ctx.session.state,
        "back": _previous_state(ctx.session, ctx.session.state),
        "message": message,
    }
    return Go("problem")


__all__ = [
    "Answer", "Conflict", "Ctx", "FieldErrors", "Flow", "Forbidden", "Go", "State",
    "WizardProblem", "answer", "cancel", "create", "enter", "flow_for", "get",
    "mark_interrupted", "problem", "register_flow",
]

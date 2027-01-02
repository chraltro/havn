"""The session job: the one background thread a session may have at a time.

A request handler never calls a language model and never writes to the
warehouse inline. It starts the session's job and answers with a pending
progress step; the client polls, and the job updates its tasks and, when it
ends, moves the session to its next state itself.
"""

from __future__ import annotations

import contextvars
import threading
import time
from typing import Callable

from havn.engine import why
from havn.engine.client_gone import current_reads
from havn.engine.wizard import sessions
from havn.engine.wizard.runtime import GateBusyError

#: How long a job waits for a busy run gate before giving up, and how often it retries.
GATE_WAIT_S = 300.0
GATE_RETRY_S = 2.0

_cancel_events: dict[str, threading.Event] = {}
_threads: dict[str, threading.Thread] = {}
_guard = threading.Lock()
#: What goes on after a job without holding up the next one.
_later: dict[str, threading.Thread] = {}


class JobCancelled(Exception):
    """The session was cancelled while its job ran."""


class JobHandle:
    """What a running job uses to report progress and notice a cancel."""

    def __init__(self, project_dir, session_id: str, job_id: str) -> None:
        self.project_dir = project_dir
        self.session_id = session_id
        self.job_id = job_id
        self._cancel = cancel_event(session_id)

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def check(self) -> None:
        if self.cancelled:
            raise JobCancelled()

    def task(self, task_id: str, status: str, detail: str | None = None, *, label: str | None = None) -> None:
        """Set one task's status (adding it when ``label`` is given and it is new)."""
        with sessions.lock_for(self.session_id):
            s = sessions.load(self.project_dir, self.session_id)
            if not s.job or s.job.get("id") != self.job_id:
                return
            tasks = s.job.setdefault("tasks", [])
            entry = next((x for x in tasks if x["id"] == task_id), None)
            if entry is None:
                if label is None:
                    return
                entry = {"id": task_id, "label": label, "status": "waiting"}
                tasks.append(entry)
            entry["status"] = status
            if detail is not None:
                entry["detail"] = detail
            elif "detail" in entry and status in ("done", "running"):
                entry.pop("detail", None)
            if s.step.get("component") == "progress":
                s.step["props"]["tasks"] = [dict(x) for x in tasks]
            s.revision += 1
            sessions.save(self.project_dir, s)
        if status in ("done", "failed"):
            why.note(why.FAILED if status == "failed" else why.DID, f"{task_id} {status}", text=detail)

    def checkpoint(self, **data) -> None:
        """Save ``data`` in the session now. The rest is saved when the job ends, which a restart prevents."""
        with sessions.lock_for(self.session_id):
            s = sessions.load(self.project_dir, self.session_id)
            if self.cancelled or not s.job or s.job.get("id") != self.job_id or s.job.get("status") != "running":
                raise JobCancelled()
            s.data.update(sessions.jsonable(data))
            sessions.save(self.project_dir, s)

    def wait_for_gate(self, attempt: Callable[[], dict | None], waiting_label: str, task_id: str) -> dict:
        """Call ``attempt`` until it returns a result (None means the gate is busy).

        While busy the task shows as waiting; after :data:`GATE_WAIT_S` the
        job fails with :class:`havn.engine.wizard.runtime.GateBusyError`.
        """
        deadline = time.monotonic() + GATE_WAIT_S
        shown = False
        while True:
            self.check()
            result = attempt()
            if result is not None:
                if shown:
                    self.task(task_id, "running")
                return result
            if not shown:
                self.task(task_id, "waiting", waiting_label)
                shown = True
            if time.monotonic() >= deadline:
                raise GateBusyError("the run gate stayed busy")
            time.sleep(GATE_RETRY_S)


def cancel_event(session_id: str) -> threading.Event:
    with _guard:
        ev = _cancel_events.get(session_id)
        if ev is None:
            ev = _cancel_events[session_id] = threading.Event()
        return ev


def start(session_id: str, target: Callable[[], None], *, after: bool = False) -> threading.Thread:
    """Start ``target`` as the session's job thread; with ``after``, once a job still ending has ended."""
    with _guard:
        running = _threads.get(session_id)
        busy = running is not None and running.is_alive() and running is not threading.current_thread()
        if busy and not after:
            raise RuntimeError(f"session {session_id} already has a running job")
        ev = _cancel_events.get(session_id)
        if ev is not None and not busy:
            ev.clear()

        def run() -> None:
            # The job goes on when the page that started it is closed.
            current_reads.set(None)
            if busy:
                running.join()
            target()

        # In the caller's context, so a run it starts knows who asked for it.
        thread = threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True, name=f"havn-wizard-{session_id}")
        # Nobody finds a thread that is not started yet and takes it for one that has ended.
        thread.start()
        _threads[session_id] = thread
    return thread


def later(session_id: str, target: Callable[[], None]) -> None:
    """Run ``target`` beside the session's jobs: nothing waits for it, and it moves the session to no state."""
    def run() -> None:
        current_reads.set(None)
        target()

    here = contextvars.copy_context()
    thread = threading.Thread(target=here.run, args=(run,), daemon=True, name=f"havn-later-{session_id}")
    with _guard:
        _later[session_id] = thread
        for done in [k for k, t in _later.items() if t is not thread and t.ident and not t.is_alive()]:
            del _later[done]
    thread.start()


def thread_for(session_id: str) -> threading.Thread | None:
    with _guard:
        return _threads.get(session_id)


def running(session_id: str) -> bool:
    t = thread_for(session_id)
    return t is not None and t.is_alive()


def wait(session_id: str, timeout: float = 120.0) -> None:
    """Tests: block until the session's job thread ends, and what it left for later."""
    for threads in (_threads, _later):
        with _guard:
            t = threads.get(session_id)
        if t is not None:
            t.join(timeout)

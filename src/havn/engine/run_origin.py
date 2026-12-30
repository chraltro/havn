"""What started a run: by hand, by its schedule or after something else, who did it, and when it was planned.

The place that starts something says so with :func:`started`. What runs inside
the block notes it once per run, in ``_havn.runs``, and the run gate and the
task list show it while it lasts. A thread of its own does not inherit it:
start one with ``contextvars.copy_context().run``.
"""

from __future__ import annotations

import contextlib
import contextvars
import datetime
import logging
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import duckdb

from havn.clock import stamp

logger = logging.getLogger("havn.runs")

MANUAL = "manual"
SCHEDULED = "scheduled"
CATCHUP = "catchup"
COMMAND_LINE = "command line"
FILE_CHANGE = "file change"
#: What the simple view builds with SQL a language model wrote, for whoever asked.
LANGUAGE_MODEL = "language model"


@dataclass(eq=False)
class Origin:
    """How one operation came about. ``cancel`` is set to stop it, for what can be stopped, by ``stopped_by``."""

    trigger: str = MANUAL
    by: str | None = None
    planned_for: datetime.datetime | None = None    # aware
    name: str | None = None
    code: str | None = None     # which code it ran, when that is worth telling
    cancel: threading.Event = field(default_factory=threading.Event)
    stopped_by: str | None = None
    run_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    noted: set[str] = field(default_factory=set)


_origin: contextvars.ContextVar[Origin | None] = contextvars.ContextVar("havn_run_origin", default=None)
_asker: contextvars.ContextVar[str | None] = contextvars.ContextVar("havn_asker", default=None)


def asked_by(username: str | None) -> None:
    """Whom the rest of this request or session is for."""
    _asker.set(username)


def who() -> str | None:
    """The person behind what this thread does, or None for what starts by itself."""
    origin = _origin.get()
    return origin.by if origin is not None else _asker.get()


def current() -> Origin | None:
    return _origin.get()


@contextlib.contextmanager
def started(origin: Origin | None = None, **how: Any) -> Iterator[Origin]:
    """Everything inside belongs to one operation. ``how`` is the fields of :class:`Origin`."""
    if origin is None:
        how.setdefault("by", who() if how.get("trigger", MANUAL) in (MANUAL, COMMAND_LINE) else None)
        origin = Origin(**how)
    token = _origin.set(origin)
    try:
        yield origin
    finally:
        _origin.reset(token)


def stop_asked() -> threading.Event | None:
    """What is set when somebody stops the operation this thread is part of."""
    origin = _origin.get()
    return origin.cancel if origin is not None else None


@contextlib.contextmanager
def interrupting(conn: Any, cancel: threading.Event | None) -> Iterator[None]:
    """Break off what ``conn`` runs inside the block once ``cancel`` is set.

    DuckDB rolls the statement back and raises ``InterruptException``. An
    interrupt reaches only the statement in flight, so it is sent until the
    block ends: a build is several statements.
    """
    if cancel is None:
        yield
        return
    ended = threading.Event()

    def watch() -> None:
        while not ended.wait(0.2):
            if cancel.is_set():
                try:
                    conn.interrupt()
                except Exception as e:
                    logger.debug("Could not interrupt: %s", e)

    watcher = threading.Thread(target=watch, daemon=True, name="havn-stop")
    watcher.start()
    try:
        yield
    finally:
        ended.set()
        watcher.join()


@contextlib.contextmanager
def within(run_id: str) -> Iterator[None]:
    """What is logged inside without a run of its own belongs to ``run_id``."""
    origin = _origin.get()
    if origin is None:
        yield
        return
    before, origin.run_id = origin.run_id, run_id
    try:
        yield
    finally:
        origin.run_id = before


def note_run(conn: Any, run_id: str, kind: str, name: str | None = None, trigger: str | None = None) -> None:
    """Keep what started run ``run_id``, once. Never raises.

    ``trigger`` is what the caller knows itself, for a run nobody has said
    more about than that it was started.
    """
    origin = _origin.get() or Origin(by=who())
    if run_id in origin.noted:
        return
    origin.noted.add(run_id)
    how, by, planned = origin.trigger, origin.by, origin.planned_for
    if how == MANUAL and trigger and trigger not in (MANUAL, "ui", "pipeline"):
        how, by = trigger, None
    try:
        conn.execute(
            "INSERT INTO _havn.runs (id, kind, name, trigger, started_by, planned_for, started_at, code) "
            "VALUES (?, ?, ?, ?, ?, CAST(? AS TIMESTAMPTZ)::TIMESTAMP, current_timestamp, ?)",
            [run_id, kind, name or origin.name, how, by, planned.isoformat() if planned else None, origin.code],
        )
    except Exception as e:
        logger.debug("Could not note what started run %s: %s", run_id, e)


def note_time(conn: Any, run_id: str, duration_ms: int) -> None:
    """Keep how long run ``run_id`` took. Never raises."""
    try:
        conn.execute("UPDATE _havn.runs SET duration_ms = ? WHERE id = ?", [duration_ms, run_id])
    except duckdb.Error as e:
        logger.debug("Could not note how long run %s took: %s", run_id, e)


#: The run a row of ``_havn.run_log`` belongs to. A load or a seed from before every run had an id is a run of its own;
#: None for the rest, such as a round of a live model.
RUN_KEY = ("COALESCE(pipeline_run_id, CASE WHEN run_type IN ('ingest', 'export', 'import', 'seed', 'script') "
           "THEN run_id END)")


def origins(conn: Any, run_ids: list[str]) -> dict[str, dict]:
    """``{run id: {name, kind, trigger, started_by, planned_for, status, duration_ms}}`` of the runs something is known about.

    ``status`` is what the job or stream itself ended with, when it was one.
    Runs from before migration 16 have the job and its trigger only.
    """
    if not run_ids:
        return {}
    found: dict[str, dict] = {}
    marks = ", ".join("?" for _ in run_ids)
    try:
        for run_id, name, trigger, status, took in conn.execute(
            f"SELECT id, job_name, trigger, status, duration_ms FROM _havn.job_runs WHERE id IN ({marks})", run_ids).fetchall():
            found[run_id] = {
                "name": name, "kind": "job", "trigger": SCHEDULED if trigger == "schedule" else trigger or MANUAL,
                "started_by": None, "planned_for": None, "status": status, "duration_ms": took}
        for run_id, kind, name, trigger, by, planned, begun, code, took in conn.execute(
            f"SELECT id, kind, name, trigger, started_by, planned_for, started_at, code, duration_ms FROM _havn.runs WHERE id IN ({marks})",
            run_ids,
        ).fetchall():
            old = found.get(run_id, {})
            found[run_id] = {
                "name": name or old.get("name"), "kind": kind, "trigger": trigger, "started_by": by,
                "planned_for": stamp(planned), "started_at": stamp(begun), "status": old.get("status"), "code": code,
                "duration_ms": old.get("duration_ms") or took}
    except Exception as e:  # a warehouse opened for reading may not have the tables yet
        logger.debug("Could not read what started the runs: %s", e)
    return found


def with_origins(conn: Any, runs: list[dict], user: dict | None = None) -> list[dict]:
    """``runs`` (by ``pipeline_run_id``) with what started each. An agent is not told who."""
    known = origins(conn, [r["pipeline_run_id"] for r in runs])
    agent = bool((user or {}).get("agent"))
    for run in runs:
        origin = known.get(run["pipeline_run_id"], {})
        run["name"] = origin.get("name")
        run["kind"] = origin.get("kind")
        run["trigger"] = origin.get("trigger")
        run["started_by"] = None if agent else origin.get("started_by")
        run["planned_for"] = origin.get("planned_for")
        run["code"] = origin.get("code")
        run["started_at"] = origin.get("started_at") or run["started_at"]
        for key in ("duration_ms", "total_duration_ms"):
            if key in run and origin.get("duration_ms"):
                run[key] = origin["duration_ms"]
        if run["status"] == "success" and origin.get("status") in ("cancelled", "timeout"):
            run["status"] = "cancelled" if origin["status"] == "cancelled" else "failed"
    return runs

"""Stopping a build: within seconds, with what was there before kept, and the next run free to start."""

from __future__ import annotations

import datetime as dt
import signal
import threading
import time
import urllib.request
from pathlib import Path

import duckdb
import pytest
from test_serve_process import Server
from test_serve_process import project as serve_project  # noqa: F401

from havn.config import load_project
from havn.engine.orchestration import execute_job, find_job, resolve_execution_plan
from havn.engine.pipeline_engine import RunSpec, Step, run_pipeline
from havn.engine.run_gate import gate_for
from havn.engine.run_origin import Origin, started
from havn.engine.schedule_history import read_history
from havn.engine.scheduler import SchedulerThread, collect_schedules
from havn.engine.transform import run_transform
from havn.engine.transform.discovery import build_dag, discover_all_models

#: Hours of work for one processor.
ENDLESS = "SELECT count(*) AS n FROM range(100000000) a, range(1000000) b WHERE hash(a.range, b.range) = 3"
PYTHON = ("from havn import model\n\n@model(materialized='table', schema='gold')\n"
          "def big(db):\n    {body}\n    return db.sql('SELECT 1 AS n')\n")
SOON = 10.0


def _model(project: Path, name: str, sql: str, config: str = "materialized=table") -> None:
    (project / "transform" / "gold" / f"{name}.sql").write_text(f"@config {config}\n\n{sql}\n", encoding="utf-8")


@pytest.fixture
def project(tmp_path):
    for d in ("ingest", "transform/gold", "orchestration"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "project.yml").write_text(
        "name: t\ndatabase:\n  path: warehouse.duckdb\nscheduler:\n  timezone: UTC\n", encoding="utf-8")
    _model(tmp_path, "big", "SELECT 1 AS n")
    _model(tmp_path, "after", "SELECT n FROM gold.big")
    (tmp_path / "orchestration" / "night.yml").write_text(
        "name: night\ntargets: [gold.after]\nschedules: ['0 6 * * *']\n", encoding="utf-8")
    return tmp_path


@pytest.fixture
def conn(project):
    c = duckdb.connect(str(project / "warehouse.duckdb"))
    yield c
    c.close()


def _build(project, conn, stop_after: float | None = None, **spec):
    """Build everything. With ``stop_after``, stop so many seconds after the first model has started."""
    cancel = threading.Event()

    def seen(event, _):
        if event == "node_start" and stop_after is not None:
            _stop_soon(cancel, stop_after)

    return run_pipeline(
        RunSpec(operation="transform", label="t", steps=[Step("transform", ["all"])], ordered=False, gate=False, **spec),
        project, load_project(project), conn, seen, cancel=cancel)


def _stop_soon(cancel: threading.Event, after: float = 1.0) -> None:
    threading.Timer(after, cancel.set).start()


def _log(conn) -> list[tuple]:
    return conn.execute("SELECT target, status FROM _havn.run_log ORDER BY started_at").fetchall()


@pytest.mark.parametrize("config", ["materialized=table", "materialized=incremental, unique_key=n"])
def test_a_build_stops_within_seconds_and_leaves_what_was_there(project, conn, config):
    _model(project, "big", "SELECT 1 AS n", config)
    assert _build(project, conn).status == "success"
    _model(project, "big", ENDLESS, config)
    began = time.monotonic()
    result = _build(project, conn, stop_after=1)
    assert time.monotonic() - began < SOON
    assert result.status == "cancelled"
    assert _log(conn)[-1] == ("gold.big", "cancelled"), "and gold.after was not tried"
    assert conn.execute("SELECT n FROM gold.big").fetchall() == [(1,)]
    # What was stopped counts as not built: the next run takes it, and what is below it.
    _model(project, "big", "SELECT 2 AS n", config)
    assert _build(project, conn).status == "success"
    assert 2 in [n for (n,) in conn.execute("SELECT n FROM gold.after").fetchall()]


def test_a_stopped_table_is_built_by_the_next_run_though_its_sql_is_the_same(project, conn):
    _model(project, "big", ENDLESS)
    for _ in range(2):
        assert _build(project, conn, stop_after=0.5).status == "cancelled"
    assert [r for r in _log(conn) if r[0] == "gold.big"] == [("gold.big", "cancelled")] * 2


@pytest.mark.parametrize("body", [f"db.execute('{ENDLESS}').fetchall()", "import time; time.sleep(120)",
                                  "while True: pass"], ids=["query", "wait", "loop"])
def test_a_python_model_stops_too(project, conn, body):
    (project / "transform" / "gold" / "big.sql").unlink()
    (project / "transform" / "gold" / "big.py").write_text(PYTHON.format(body=body), encoding="utf-8")
    began = time.monotonic()
    assert _build(project, conn, stop_after=1).status == "cancelled"
    assert time.monotonic() - began < SOON
    assert ("gold.big", "cancelled") in _log(conn), conn.execute("SELECT error FROM _havn.run_log").fetchall()


def test_a_model_stopped_during_its_checks_is_not_taken_for_checked(project, conn):
    _model(project, "big", f"@assert (SELECT n FROM ({ENDLESS})) >= 0\n\nSELECT 5 AS n")
    assert _build(project, conn, stop_after=1.5).status == "cancelled"
    assert conn.execute("SELECT model_path FROM _havn.model_blocked").fetchall() == [("gold.big",)]
    _model(project, "big", "@assert n > 0\n\nSELECT 5 AS n")
    assert _build(project, conn).status == "success"
    assert conn.execute("SELECT count(*) FROM _havn.model_blocked").fetchone() == (0,)


@pytest.mark.parametrize("parallel", [False, True])
def test_the_command_line_runner_stops_with_its_operation(project, conn, parallel):
    _model(project, "big", ENDLESS)
    _model(project, "other", ENDLESS)
    origin = Origin()
    _stop_soon(origin.cancel)
    began = time.monotonic()
    with started(origin):
        got = run_transform(conn, project / "transform", project_dir=project, parallel=parallel,
                            db_path=str(project / "warehouse.duckdb"))
    assert time.monotonic() - began < SOON
    assert got["gold.big"] == "cancelled" and got["gold.after"] != "built"


def test_a_job_stops_and_says_so(project, conn):
    _model(project, "big", ENDLESS)
    job = find_job(project, "night")
    plan = resolve_execution_plan(job.targets, build_dag(discover_all_models(project)), project, conn=conn)
    origin = Origin()
    _stop_soon(origin.cancel)
    with started(origin):
        result = execute_job(job, plan, conn, project)
    assert result.status == "cancelled"
    assert conn.execute("SELECT status FROM _havn.job_runs").fetchall() == [("cancelled",)]
    assert _log(conn) == [("gold.big", "cancelled")]


def test_one_stopped_model_makes_the_run_a_stopped_one(project, conn):
    from havn.engine.resource_manager import get_resource_manager

    _model(project, "big", ENDLESS)

    def stop_it() -> None:
        manager = get_resource_manager()
        for _ in range(100):
            for task in manager.active_tasks():
                if task.label == "model:gold.big":
                    time.sleep(0.3)
                    manager.cancel(task.task_id, by="eli")
                    return
            time.sleep(0.05)

    threading.Thread(target=stop_it, daemon=True).start()
    assert _build(project, conn).status == "cancelled"
    assert conn.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name IN ('big', 'after')").fetchone() == (0,)


# --- the scheduler ----------------------------------------------------------------

SIX = dt.datetime(2026, 4, 6, 6, 0, tzinfo=dt.timezone.utc)


def _fires(project) -> list[tuple]:
    c = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        return [(f["status"], f["error"]) for f in read_history(c, not_run=False)]
    finally:
        c.close()


def _until(true, seconds: float = 20.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if (got := true()):
            return got
        time.sleep(0.05)
    raise AssertionError("it never came")


@pytest.fixture
def scheduler(project):
    t = SchedulerThread(project, clock=lambda: SIX, shutdown_grace=0.5, poll_seconds=3600)
    yield t
    t.stop()


def _start(scheduler, project) -> str:
    [spec] = [s for s in collect_schedules(project)[0] if s.name == "night"]
    return scheduler._dispatch(spec, spec.expressions[0], SIX, SIX)


def test_a_planned_run_that_waits_says_for_what_and_runs_afterwards(project, scheduler):
    gate = gate_for(project)
    held = gate.try_exclusive("transform 'gold.sales'")
    try:
        assert _start(scheduler, project) == "queued"
        _until(lambda: _fires(project) == [("queued", "Waits for transform 'gold.sales'")])
        [waiting] = gate.waiting()
        assert (waiting.label, waiting.origin.trigger, waiting.stoppable) == ("job 'night'", "scheduled", True)
        assert _start(scheduler, project) == "skipped"
        assert ("skipped_overlap", "A run of this schedule was already waiting") in _fires(project)
    finally:
        held.release()
    assert scheduler.wait_idle(60)
    assert "success" in [status for status, _ in _fires(project)]
    assert gate.waiting() == []


def test_a_planned_run_can_be_stopped_while_it_waits_and_while_it_runs(project, scheduler):
    _model(project, "big", ENDLESS)
    gate = gate_for(project)
    held = gate.try_exclusive("transform 'gold.sales'")
    _start(scheduler, project)
    [waiting] = _until(gate.waiting)
    waiting.origin.stopped_by = "eli"
    waiting.origin.cancel.set()
    assert scheduler.wait_idle(20)
    held.release()
    assert _fires(project) == [("cancelled", "Stopped by eli before it started")]

    _start(scheduler, project)
    [running] = _until(gate.holders)
    time.sleep(1)
    running.origin.cancel.set()
    assert scheduler.wait_idle(20), "and the next one can start"
    assert ("cancelled", "Stopped") in _fires(project)


def test_a_stopping_scheduler_breaks_off_what_does_not_end_by_itself(project, scheduler):
    _model(project, "big", ENDLESS)
    scheduler.start()
    _start(scheduler, project)
    _until(gate_for(project).holders)
    time.sleep(1)
    began = time.monotonic()
    scheduler.stop()
    scheduler.join(30)
    assert time.monotonic() - began < SOON
    assert _fires(project) == [("cancelled", "Stopped by the server, which shut down")]


def test_history_tells_which_planned_runs_never_ran(project, scheduler):
    held = gate_for(project).try_exclusive("x")
    try:
        _start(scheduler, project)
        _start(scheduler, project)
        _until(lambda: ("queued", "Waits for x") in _fires(project))
    finally:
        held.release()
    assert scheduler.wait_idle(60)
    c = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        assert [f["status"] for f in read_history(c, not_run=True)] == ["skipped_overlap"]
    finally:
        c.close()


# --- the server -------------------------------------------------------------------


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGINT], ids=["SIGTERM", "Ctrl+C"])
def test_a_server_stops_while_it_builds_and_somebody_looks_on(serve_project, sig):  # noqa: F811
    (serve_project / "transform" / "gold").mkdir()
    _model(serve_project, "big", ENDLESS)
    server = Server(serve_project).wait_up()
    try:
        # The stream a browser tab holds open.
        watching = urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            f"http://127.0.0.1:{server.port}/api/resources/stream", timeout=60)
        assert server.request("/api/transform/start", {"targets": None, "force": True})[1]["status"] == "started"
        _until(lambda: any("gold.big" in t["label"] for t in server.request("/api/resources")[1]["active"]))
        began = time.monotonic()
        server.proc.send_signal(sig)
        code = server.proc.wait(timeout=30)
        assert time.monotonic() - began < SOON, server.output()
        watching.close()
    finally:
        server.stop()
    assert code == (-signal.SIGTERM if sig == signal.SIGTERM else 0)
    assert "Traceback" not in server.output()
    c = duckdb.connect(str(serve_project / "warehouse.duckdb"))
    try:
        assert _log(c) == [("gold.big", "cancelled")]
    finally:
        c.close()

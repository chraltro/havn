"""One list of everything that starts by itself, and jobs that start after another."""

import datetime as dt
import textwrap

import duckdb
import pytest

from havn.config import load_project
from havn.engine.orchestration import discover_jobs, execute_job, resolve_execution_plan, save_job
from havn.engine.scheduler import SchedulerThread, collect_schedules
from havn.engine.starts import everything_that_starts

UTC = dt.timezone.utc

PROJECT = """\
    name: t
    database: {path: warehouse.duckdb}
    rewind: {enabled: false}
    scheduler: {timezone: Europe/Oslo}
    streams:
      early: {schedule: "30 5 * * *", steps: [{ingest: [all]}]}
      wrong: {schedule: "99 5 * * *", steps: [{ingest: [all]}]}
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text(textwrap.dedent(PROJECT))
    (tmp_path / "ingest").mkdir()
    (tmp_path / "transform").mkdir()
    for name in ("load", "sum"):
        (tmp_path / "ingest" / f"{name}.py").write_text(f"db.execute('CREATE OR REPLACE TABLE {name}_ran AS SELECT 1 a')\n")
    save_job(tmp_path, {"name": "Load", "targets": ["ingest/load.py"], "schedules": ["0 6 * * *"]})
    save_job(tmp_path, {"name": "Sum", "targets": ["ingest/sum.py"], "schedules": ["after Load"]})
    return tmp_path


def _run_by_hand(project, name, status=None):
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    job = next(j for j in discover_jobs(project) if j.name == name)
    plan = resolve_execution_plan(job.targets, {}, project, conn=conn)
    result = execute_job(job, plan, conn, project, trigger="manual")
    if status:
        conn.execute("UPDATE _havn.job_runs SET status = ? WHERE id = ?", [status, result.run_id])
    conn.close()
    return result


def _fires(project, name):
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        return conn.execute("SELECT status, trigger FROM _havn.schedule_history WHERE schedule_name = ? ORDER BY scheduled_for", [name]).fetchall()
    finally:
        conn.close()


def _turn(scheduler):
    scheduler._tick()
    assert scheduler.wait_idle(60)


@pytest.fixture
def scheduler(project):
    made = SchedulerThread(project)
    made._startup()
    _turn(made)
    yield made
    made.stop()


def test_a_job_starts_after_the_one_it_waits_for(project, scheduler):
    assert _fires(project, "Sum") == []
    assert _run_by_hand(project, "Load").status == "success"
    _turn(scheduler)
    _turn(scheduler)
    assert _fires(project, "Sum") == [("success", "after job")]


def test_a_job_that_failed_starts_nothing(project, scheduler):
    _run_by_hand(project, "Load", status="failure")
    _turn(scheduler)
    assert _fires(project, "Sum") == []


def test_a_restart_does_not_start_it_twice(project, scheduler):
    _run_by_hand(project, "Load")
    _turn(scheduler)
    scheduler.stop()
    again = SchedulerThread(project)
    again._startup()
    _turn(again)
    again.stop()
    assert len(_fires(project, "Sum")) == 1


@pytest.mark.parametrize("name,waits,why", [
    ("Load", "after Sum", "start each other"),
    ("New", "after New", "start itself"),
    ("New", "after Gone", "no job"),
])
def test_jobs_that_would_never_start_or_never_stop_are_refused(project, name, waits, why):
    with pytest.raises(ValueError, match=why):
        save_job(project, {"name": name, "targets": ["ingest/load.py"], "schedules": [waits]})
    # And when somebody writes the file by hand, only that way of starting is left out.
    (project / "orchestration" / "load.yml").write_text(
        "name: Load\ntargets: [ingest/load.py]\nschedules: ['0 6 * * *', 'after Sum']\n")
    specs, errors, warnings = collect_schedules(project)
    assert [s.expressions for s in specs if s.name == "Load"] == [("0 6 * * *",)]
    assert not errors and any("start each other" in w for w in warnings)


def test_one_list_has_everything_with_its_time_zone(project, scheduler):
    save_job(project, {"name": "Rest", "targets": ["ingest/load.py"], "schedules": ["0 7 * * *"], "enabled": False,
                       "timezone": "Asia/Tokyo"})
    (project / "orchestration" / "lost.yml").write_text("name: Lost\ntargets: [ingest/load.py]\nschedules: [after Gone]\n")
    save_job(project, {"name": "East", "targets": ["ingest/load.py"], "schedules": ["0 7 * * *"], "timezone": "Asia/Tokyo"})
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    backup = {"supported": True, "nightly": True, "at": "03:30", "keep": 7, "running": True, "next": "2030-01-01T03:30:00+01:00", "problem": None}
    got = everything_that_starts(project, load_project(project), conn, backup=backup, live=["gold.now"])
    conn.close()
    assert got["scheduler_runs"]
    by = {e["name"]: e for e in got["starts"]}
    assert set(by) == {"early", "wrong", "Load", "Sum", "Rest", "Lost", "East", "Nightly backup", "Live models"}
    assert by["early"]["timezone"] == "Europe/Oslo" and by["early"]["next_run"]
    assert by["East"]["timezone"] == "Asia/Tokyo" and dt.datetime.fromisoformat(by["East"]["next_run"]).astimezone(UTC).hour == 22
    assert by["Sum"]["when"] == ["after Load"] and by["Sum"]["next_run"] is None and by["Sum"]["timezone"] is None
    assert by["Rest"]["paused"] and not by["Rest"]["on"]
    assert "not a valid cron" in by["wrong"]["problem"]
    assert "no job 'Gone'" in by["Lost"]["problem"]


def test_it_says_when_no_scheduler_runs(project):
    got = everything_that_starts(project, load_project(project), None)
    assert not got["scheduler_runs"] and all(not e["on"] and e["next_run"] is None for e in got["starts"])

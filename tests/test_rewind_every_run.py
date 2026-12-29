"""Every run that builds models can be gone back to in Rewind."""

from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.engine.orchestration import Job, execute_job, resolve_execution_plan
from havn.engine.snapshots import get_runs, get_snapshots_for_run, restore_snapshot
from havn.engine.transform.discovery import build_dag, discover_all_models


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: warehouse.duckdb\n")
    gold = tmp_path / "transform" / "gold"
    gold.mkdir(parents=True)
    (gold / "a.sql").write_text("@config materialized=table, schema=gold\n\nSELECT 1 AS id\n")
    (gold / "b.sql").write_text("@config materialized=table, schema=gold\n\nSELECT id FROM gold.a\n")
    yield tmp_path
    from havn.engine import snapshots

    for conn in snapshots._meta_conns.values():
        conn.close()
    snapshots._meta_conns.clear()


def write(project, number):
    (project / "transform" / "gold" / "a.sql").write_text(
        f"@config materialized=table, schema=gold\n\nSELECT {number} AS id\n")


def run_job(project, conn, **kw):
    job = Job("night", "gold.b", file_path=project / "orchestration" / "night.yml")
    dag = build_dag(discover_all_models(project))
    plan = resolve_execution_plan("gold.b", dag, project, conn=conn)
    return execute_job(job, plan, conn, project, **kw)


def test_a_scheduled_job_can_be_gone_back_to(project):
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    assert run_job(project, conn, trigger="scheduled").status == "success"
    write(project, 2)
    assert run_job(project, conn).status == "success"

    latest, first = get_runs(project)
    assert (first.trigger, latest.trigger) == ("scheduled:night", "job:night")
    assert (first.status, sorted(first.models_run)) == ("success", ["gold.a", "gold.b"])
    assert {s.model_name for s in get_snapshots_for_run(project, first.run_id)} == {"gold.a", "gold.b"}
    assert conn.execute("SELECT id FROM gold.a").fetchone() == (2,)
    restore_snapshot(project, conn, first.run_id, "gold.a")
    assert conn.execute("SELECT id FROM gold.a").fetchone() == (1,)

    (project / "transform" / "gold" / "a.sql").write_text(
        "@config materialized=table, schema=gold\n\nSELECT nothing AS id\n")
    assert run_job(project, conn).status == "failure"
    assert get_runs(project)[0].status == "failed"
    conn.close()


def test_rewind_turned_off_records_no_job(project):
    (project / "project.yml").write_text("name: t\ndatabase:\n  path: warehouse.duckdb\nrewind:\n  enabled: false\n")
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    assert run_job(project, conn).status == "success"
    assert get_runs(project) == []
    conn.close()


def test_the_watcher_and_the_api_are_recorded(project, monkeypatch):
    import havn.server.app as server_app
    from havn.engine.scheduler import FileWatcher
    from havn.server import deps

    FileWatcher(project)._rebuild(None)
    assert [r.trigger for r in get_runs(project)] == ["watch"]
    monkeypatch.setattr(server_app, "PROJECT_DIR", project)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    deps.reset_shared_conn()
    deps._clear_config_cache()
    write(project, 3)
    assert TestClient(server_app.app).post("/api/transform", json={}).json()["results"]["gold.a"] == "built"
    deps.reset_shared_conn()
    run = get_runs(project)[0]
    assert run.trigger == "ui"
    assert "gold.a" in {s.model_name for s in get_snapshots_for_run(project, run.run_id)}

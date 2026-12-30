"""A table that was put back stays so until somebody releases it."""

from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from havn.engine.database import ensure_meta_table
from havn.engine.holds import held_models, jobs_that_build, release
from havn.engine.orchestration.execute import execute_job
from havn.engine.orchestration.jobs import discover_jobs
from havn.engine.orchestration.plan import resolve_execution_plan
from havn.engine.snapshots import capture_snapshot, finish_run, restore_with_cascade, start_run
from havn.engine.transform import build_dag, discover_all_models, run_transform

GOOD = "@config materialized=table, schema=gold\n\nSELECT 100 AS amount\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (tmp_path / "transform/gold").mkdir(parents=True)
    (tmp_path / "transform/gold/pay.sql").write_text(GOOD)
    (tmp_path / "transform/gold/twice.sql").write_text("@config materialized=table, schema=gold\n\nSELECT amount * 2 AS amount FROM gold.pay\n")
    (tmp_path / "orchestration").mkdir()
    (tmp_path / "orchestration/nightly.yml").write_text("name: nightly\ntargets: ['+gold.twice']\nschedules: ['27 * * * *']\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(conn)
    run_transform(conn, tmp_path / "transform", project_dir=tmp_path)
    run = start_run(tmp_path, trigger="manual")
    capture_snapshot(tmp_path, conn, "gold.pay", run, 1)
    finish_run(tmp_path, run, "success", ["gold.pay"])
    (tmp_path / "transform/gold/pay.sql").write_text(GOOD.replace("100", "999"))
    run_transform(conn, tmp_path / "transform", project_dir=tmp_path)
    yield tmp_path, conn, run
    conn.close()


def amounts(conn):
    return tuple(conn.execute(f"SELECT amount FROM gold.{t}").fetchone()[0] for t in ("pay", "twice"))


def restore(project, **kwargs):
    root, conn, run = project
    return restore_with_cascade(root, conn, run, "gold.pay", root / "transform", **kwargs)


def test_a_job_leaves_a_restored_table_alone(project):
    root, conn, _ = project
    assert amounts(conn) == (999, 1998)
    restore(project, hold_for="henrik")
    assert amounts(conn) == (100, 200)
    job = discover_jobs(root)[0]
    plan = resolve_execution_plan(job.targets, build_dag(discover_all_models(root)), root, conn)
    result = execute_job(job, plan, conn, root)
    assert (result.status, amounts(conn)) == ("success", (100, 200))
    step = next(s for s in result.step_details if s["target"] == "gold.pay")
    assert "Held since" in step["log_output"] and "henrik" in step["log_output"]


@pytest.mark.parametrize("parallel", [False, True])
def test_no_build_writes_over_it_forced_or_not(project, parallel):
    root, conn, _ = project
    restore(project, hold_for="henrik")
    kwargs = {"db_path": str(root / "w.duckdb")} if parallel else {}
    out = run_transform(conn, root / "transform", project_dir=root, force=True, parallel=parallel, **kwargs)
    assert out["gold.pay"] == "skipped" and out["gold.twice"] == "built"
    assert amounts(conn) == (100, 200)


def test_released_the_next_build_writes_it_though_the_sql_is_the_same(project):
    root, conn, _ = project
    restore(project, hold_for="henrik")
    assert release(conn, "gold.pay") and not release(conn, "gold.pay")
    run_transform(conn, root / "transform", project_dir=root)
    assert amounts(conn) == (999, 1998)


def test_without_a_hold_nothing_is_kept(project):
    root, conn, _ = project
    restore(project)
    assert held_models(conn) == {}


def test_the_jobs_that_would_write_it_are_named(project):
    root, conn, _ = project
    (found,) = jobs_that_build(root, "gold.pay", conn)
    assert found["name"] == "nightly" and found["next_run"]
    assert jobs_that_build(root, "gold.other", conn) == []


def test_over_the_api_and_on_home(project):
    import havn.server.app as server_app
    from havn.server.deps import clear_config_cache, reset_shared_conn

    root, conn, run = project
    conn.close()
    reset_shared_conn()
    clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = root, False
    api = TestClient(server_app.app)
    assert api.get("/api/rewind/builders/gold.pay").json()[0]["name"] == "nightly"
    assert api.post("/api/rewind/restore", json={"run_id": run, "model_name": "gold.pay"}).status_code == 200
    assert "gold.pay" in api.get("/api/rewind/holds").json()
    assert [a["title"] for a in api.get("/api/home").json()["attention"] if a["kind"] == "held"] == ["gold.pay is held"]
    api.post("/api/transform", json={"targets": ["gold.pay"], "force": True})
    assert api.post("/api/query", json={"sql": "SELECT amount FROM gold.pay"}).json()["rows"] == [[100]]
    assert api.post("/api/rewind/release", json={"model_name": "gold.pay"}).status_code == 200
    assert api.post("/api/rewind/release", json={"model_name": "gold.pay"}).status_code == 404


def test_on_the_command_line(project):
    from havn.cli import app

    root, conn, run = project
    conn.close()
    cli = CliRunner()
    out = cli.invoke(app, ["restore", "gold.pay", "--run", run, "-p", str(root)])
    assert out.exit_code == 0 and "havn release gold.pay" in out.output.replace("\n", " ")
    assert "gold.pay" in cli.invoke(app, ["release", "-p", str(root)]).output
    assert cli.invoke(app, ["release", "gold.pay", "-p", str(root)]).exit_code == 0
    assert cli.invoke(app, ["release", "gold.pay", "-p", str(root)]).exit_code == 1


def test_the_checks_run_again_when_a_table_is_put_back(tmp_path):
    from havn.engine.transform.discovery import blocked_models
    from havn.engine.transform.quality import checks_not_run, current_assertion_results

    pay = "@config materialized=table, schema=gold\n@assert amount < 500\n\nSELECT {} AS amount\n"
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (tmp_path / "transform/gold").mkdir(parents=True)
    (tmp_path / "contracts").mkdir()
    (tmp_path / "contracts/pay.yml").write_text(
        "contracts:\n  - name: pay_is_low\n    model: gold.pay\n    assertions: ['amount < 500']\n")
    (tmp_path / "transform/gold/pay.sql").write_text(pay.format(100))
    (tmp_path / "transform/gold/twice.sql").write_text("@config materialized=table, schema=gold\n\nSELECT amount * 2 AS amount FROM gold.pay\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(conn)
    run_transform(conn, tmp_path / "transform", project_dir=tmp_path)
    good = start_run(tmp_path, trigger="manual")
    capture_snapshot(tmp_path, conn, "gold.pay", good, 1)
    (tmp_path / "transform/gold/pay.sql").write_text(pay.format(999))
    run_transform(conn, tmp_path / "transform", project_dir=tmp_path)
    # A snapshot from before the check was written. A build that fails one is never captured.
    conn.execute("CREATE OR REPLACE TABLE gold.pay AS SELECT 999 AS amount")
    bad = start_run(tmp_path, trigger="manual")
    capture_snapshot(tmp_path, conn, "gold.pay", bad, 1)
    models = discover_all_models(tmp_path)
    assert blocked_models(conn) == {"gold.pay"}

    done = restore_with_cascade(tmp_path, conn, good, "gold.pay", tmp_path / "transform", hold_for="henrik")
    assert done["failed_checks"] == [] and done["message"].endswith("Its checks hold")
    assert [r[2] for r in current_assertion_results(conn, models)] == [True]
    assert checks_not_run(conn, models) == {} and blocked_models(conn) == set()
    assert conn.execute("SELECT passed FROM _havn.contract_results ORDER BY checked_at DESC LIMIT 1").fetchone() == (True,)
    # What reads from it was held back by the failed check, and is built now.
    assert done["cascade_results"]["gold.twice"] == "built" and amounts(conn) == (100, 200)

    again = restore_with_cascade(tmp_path, conn, bad, "gold.pay", tmp_path / "transform", hold_for="henrik")
    assert again["failed_checks"] == ["amount < 500", "pay_is_low"] and blocked_models(conn) == {"gold.pay"}
    conn.close()


def test_the_list_of_runs_counts_what_was_held(project):
    root, conn, _ = project
    restore(project, hold_for="henrik")
    job = discover_jobs(root)[0]
    execute_job(job, resolve_execution_plan(job.targets, build_dag(discover_all_models(root)), root, conn), conn, root)
    conn.close()
    import havn.server.app as server_app
    from havn.server import deps

    before = server_app.PROJECT_DIR
    server_app.PROJECT_DIR = root
    deps.reset_shared_conn()
    deps.clear_config_cache()
    try:
        run = TestClient(server_app.app).get("/api/jobs/nightly/history").json()[0]
        assert (run["status"], run["held"]) == ("success", 1)
    finally:
        server_app.PROJECT_DIR = before
        deps.reset_shared_conn()
        deps.clear_config_cache()


def test_nothing_to_debug_in_a_model_whose_last_build_was_good(project):
    from havn.cli import app

    root, conn, _ = project
    conn.close()
    out = CliRunner().invoke(app, ["debug", "gold.pay", "--project", str(root)])
    assert out.exit_code == 0 and "nothing to debug" in out.output, out.output
    assert not list(root.rglob("*.dpnb"))
    out = CliRunner().invoke(app, ["debug", "gold.pay", "--anyway", "--project", str(root)])
    assert out.exit_code == 0 and list(root.rglob("*.dpnb")), out.output

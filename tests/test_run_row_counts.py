"""The row count of a run, and what it is compared with."""

from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient

import havn.server.app as server_app
from havn.engine.database import ensure_meta_table, log_run
from havn.engine.transform import run_transform
from havn.server.deps import _clear_config_cache, reset_shared_conn


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    folder = tmp_path / "transform/gold"
    folder.mkdir(parents=True)
    (folder / "v.sql").write_text("@config materialized=view, schema=gold\n\nSELECT * FROM range(60)\n")
    (folder / "t.sql").write_text("@config materialized=table, schema=gold\n\nSELECT * FROM range(60)\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(conn)
    yield tmp_path, conn
    conn.close()


@pytest.mark.parametrize("parallel", [False, True])
def test_a_view_has_no_row_count_rather_than_0(project, parallel):
    root, conn = project
    run_transform(conn, root / "transform", project_dir=root, parallel=parallel, db_path=str(root / "w.duckdb"))
    rows = dict(conn.execute("SELECT target, rows_affected FROM _havn.run_log").fetchall())
    assert rows == {"gold.v": None, "gold.t": 60}
    assert dict(conn.execute("SELECT model_path, rows_out FROM _havn.model_perf").fetchall()) == rows


def test_a_run_is_compared_with_the_last_build_that_succeeded(project):
    root, conn = project
    log_run(conn, "transform", "gold.t", "success", 5, 60, pipeline_run_id="r1")
    log_run(conn, "transform", "gold.t", "error", 5, 0, error="no", pipeline_run_id="r2")
    log_run(conn, "transform", "gold.v", "success", 5, None, pipeline_run_id="r3")
    log_run(conn, "transform", "gold.t", "success", 5, 61, pipeline_run_id="r4")
    log_run(conn, "transform", "gold.u", "error", 5, 0, error="no", pipeline_run_id="r4")
    conn.execute("UPDATE _havn.run_log SET started_at = TIMESTAMP '2026-01-01' + INTERVAL (pipeline_run_id[2:]::INT) HOUR")
    conn.close()
    reset_shared_conn()
    _clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = root, False
    out = TestClient(server_app.app).get("/api/history/runs/r4/comparison").json()["models"]
    by = {m["target"]: m for m in out}
    assert (by["gold.t"]["is_new"], by["gold.t"]["prev_rows_affected"], by["gold.t"]["rows_affected"]) == (False, 60, 61)
    assert by["gold.u"]["is_new"] is False


def test_a_job_that_loads_first_is_compared_too(project):
    """Its run has rows of two kinds, and the models were looked for among the loads."""
    root, conn = project
    for run in ("r1", "r2"):
        log_run(conn, "ingest", "shop.py", "success", 5, 60, pipeline_run_id=run)
        log_run(conn, "transform", "gold.t", "success", 5, 60, pipeline_run_id=run)
        log_run(conn, "transform", "gold.v", "success", 5, None, pipeline_run_id=run)
    log_run(conn, "transform", "gold.u", "success", 5, 1, pipeline_run_id="r2")
    conn.execute("UPDATE _havn.run_log SET started_at = TIMESTAMP '2026-01-01' + INTERVAL (pipeline_run_id[2:]::INT) HOUR")
    conn.close()
    reset_shared_conn()
    _clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = root, False
    got = TestClient(server_app.app).get("/api/history/runs/r2/comparison").json()
    assert got["previous_run_id"] == "r1"
    assert {m["target"]: m["is_new"] for m in got["models"]} == {"shop.py": False, "gold.t": False, "gold.v": False, "gold.u": True}


def test_a_view_that_was_counted_as_0_before_has_no_count_in_perf(project):
    from havn.engine.perf.store import model_history, slowest_models, trend

    root, conn = project
    run_transform(conn, root / "transform", project_dir=root)
    conn.execute("UPDATE _havn.model_perf SET rows_out = 0 WHERE materialized = 'view'")
    assert {m["model_path"]: m["last_rows"] for m in slowest_models(conn)} == {"gold.v": None, "gold.t": 60}
    assert model_history(conn, "gold.v")[0]["rows_out"] is None and trend(conn, ["gold.v"])["gold.v"][0]["rows_out"] is None

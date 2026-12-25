"""``alerts.on_assertion_failure``: an alert when an assertion rejects a model."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import duckdb
import pytest

from havn.engine.transform import run_transform

REJECTED = "@config materialized=table, schema=gold\n@assert row_count > 5\n\nSELECT 1 AS id\n"


@pytest.fixture
def hook():
    """A local webhook that keeps what it was sent."""
    received: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/hook", received
    server.shutdown()
    server.server_close()


def _project(tmp_path, url: str, extra: str = "", **models: str):
    (tmp_path / "project.yml").write_text(
        "name: test\ndatabase:\n  path: warehouse.duckdb\n"
        f"alerts:\n  webhook_url: {url}\n{extra}"
    )
    gold = tmp_path / "transform" / "gold"
    gold.mkdir(parents=True)
    for name, sql in models.items():
        (gold / f"{name}.sql").write_text(sql)
    return tmp_path


def _transform(project, **kwargs):
    db_path = str(project / "warehouse.duckdb")
    conn = duckdb.connect(db_path)
    try:
        results = run_transform(conn, project / "transform", project_dir=project, db_path=db_path, **kwargs)
        logged = conn.execute("SELECT alert_type, target, status FROM _havn.alert_log").fetchall()
    finally:
        conn.close()
    return results, logged


@pytest.mark.parametrize("parallel", [False, True])
def test_one_alert_per_rejected_model(tmp_path, hook, parallel):
    url, received = hook
    project = _project(
        tmp_path, url, a=REJECTED, b=REJECTED,
        fine="@config materialized=table, schema=gold\n@assert row_count > 0\n\nSELECT 1 AS id\n",
    )
    results, logged = _transform(project, parallel=parallel)
    assert results == {"gold.a": "assertion_failed", "gold.b": "assertion_failed", "gold.fine": "built"}
    assert sorted(r["target"] for r in received) == ["gold.a", "gold.b"]
    assert {r["alert_type"] for r in received} == {"assertion_failed"}
    assert all("row_count > 5" in r["message"] for r in received)
    assert sorted(logged) == [("assertion_failed", "gold.a", "sent"), ("assertion_failed", "gold.b", "sent")]


def test_switched_off(tmp_path, hook):
    url, received = hook
    project = _project(tmp_path, url, "  on_assertion_failure: false\n", a=REJECTED)
    assert _transform(project) == ({"gold.a": "assertion_failed"}, [])
    assert received == []


def test_a_warning_sends_nothing(tmp_path, hook):
    url, received = hook
    project = _project(
        tmp_path, url,
        a="@config materialized=table, schema=gold\n@assert row_count > 5, severity=warn\n\nSELECT 1 AS id\n",
    )
    results, _ = _transform(project)
    assert results == {"gold.a": "built"}
    assert received == []


def test_a_trial_build_sends_nothing(tmp_path, hook):
    url, received = hook
    project = _project(tmp_path, url, a=REJECTED)
    results, _ = _transform(project, assertion_alerts=False)
    assert results == {"gold.a": "assertion_failed"}
    assert received == []


def test_an_unreachable_hook_does_not_change_the_result(tmp_path):
    project = _project(tmp_path, "http://127.0.0.1:9/hook", a=REJECTED)
    results, logged = _transform(project)
    assert results == {"gold.a": "assertion_failed"}
    assert logged == [("assertion_failed", "gold.a", "error")]


def test_a_job_with_a_retry_sends_it_once(tmp_path, hook):
    from havn.engine.database import ensure_meta_table
    from havn.engine.orchestration import Job, execute_job, resolve_execution_plan
    from havn.engine.transform import build_dag, discover_models

    url, received = hook
    project = _project(tmp_path, url, a=REJECTED)
    job = Job(name="j", target="gold.a", file_path=project / "orchestration" / "j.yml", retry=1)
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        ensure_meta_table(conn)
        dag = build_dag(discover_models(project / "transform"))
        plan = resolve_execution_plan(job.target, dag, project, conn=conn)
        assert execute_job(job, plan, conn, project).status == "failure"
    finally:
        conn.close()
    assert [r["alert_type"] for r in received].count("assertion_failed") == 1

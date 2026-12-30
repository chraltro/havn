"""What /api/health tells anyone, what /api/health/details adds, and who is told of a failed scheduled run."""

from __future__ import annotations

import datetime as dt
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.together import sign_in

UTC = dt.timezone.utc
START = dt.datetime(2026, 10, 9, 5, 59, tzinfo=UTC)

JOB = 'name: {name}\ntargets:\n  - {target}\nschedules:\n  - "0 6 * * *"\n'


@pytest.fixture
def hook():
    got: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    got_url = f"http://127.0.0.1:{server.server_address[1]}/hook"
    yield got, got_url
    server.shutdown()


@pytest.fixture
def project(tmp_path, hook):
    from havn.together.auth import authenticate, create_user

    (tmp_path / "project.yml").write_text(
        "name: t\ndatabase:\n  path: warehouse.duckdb\n"
        f"scheduler:\n  timezone: UTC\nalerts:\n  webhook_url: {hook[1]}\n  on_success: false\n"
    )
    models = tmp_path / "transform" / "gold"
    models.mkdir(parents=True)
    (models / "good.sql").write_text("@config materialized=table, schema=gold\n\nSELECT 1 AS id\n")
    (models / "bad.sql").write_text("@config materialized=table, schema=gold\n\nSELECT error('hemmelig') AS id\n")
    jobs = tmp_path / "orchestration"
    jobs.mkdir()
    (jobs / "good.yml").write_text(JOB.format(name="good", target="gold.good"))
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    tokens = {}
    for name, role in (("ada", "admin"), ("vic", "viewer")):
        create_user(conn, name, "pw-" + name, role)
        tokens[name] = authenticate(conn, name, "pw-" + name)
    conn.close()
    (tmp_path / "tokens.json").write_text(json.dumps(tokens))
    return tmp_path


@pytest.fixture
def client(project, monkeypatch):
    import havn.server.app as server_app
    from havn.server import deps
    from havn.server.routes import metrics

    def reset():
        deps.reset_shared_conn()
        deps.clear_config_cache()
        sign_in.invalidate_token_cache()

    reset()
    monkeypatch.setattr(server_app, "PROJECT_DIR", project)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
    monkeypatch.setattr(metrics, "_WORKSPACE_STATE_TTL", 0.0)
    yield TestClient(server_app.app)
    reset()


def _run_scheduler(project, *times: dt.datetime) -> None:
    from havn.engine.scheduler import SchedulerThread

    now = [START]
    thread = SchedulerThread(project, clock=lambda: now[0])
    thread._startup(START)
    for t in (START, *times):
        now[0] = t
        thread._tick(t)
        assert thread.wait_idle(60)
    now[0] = dt.datetime.now(UTC)  # the heartbeat of a scheduler that is running
    thread._history.heartbeat(now[0])
    thread.stop()


SIX = START.replace(hour=6, minute=0, second=5)


def _details(client, project, who="ada"):
    token = json.loads((project / "tokens.json").read_text())[who]
    return client.get("/api/health/details", headers={"Authorization": f"Bearer {token}"})


def test_a_working_project_is_healthy(client, project):
    _run_scheduler(project, SIX)
    got = client.get("/api/health").json()
    assert got.pop("boot") > 0
    assert got == {
        "status": "ok", "database": True, "healthy": True, "disk_low": False,
        "scheduler_running": True, "schedules": 1, "schedules_failing": 0,
    }


def test_a_failed_job_shows_until_it_succeeds(client, project, hook):
    (project / "orchestration" / "nightly.yml").write_text(JOB.format(name="nightly-lonn", target="gold.bad"))
    _run_scheduler(project, SIX)
    public = client.get("/api/health")
    got = public.json()
    assert (got["status"], got["healthy"], got["schedules"], got["schedules_failing"]) == ("ok", False, 2, 1)
    assert "nightly" not in public.text and "hemmelig" not in public.text

    assert client.get("/api/health/details").status_code == 401
    state = _details(client, project).json()
    assert state["last_failure"]["name"] == "nightly-lonn"
    by_name = {s["name"]: s for s in state["schedules"]}
    assert by_name["good"]["failing"] is False and by_name["good"]["last_success_at"]
    assert by_name["nightly-lonn"]["failing"] is True and by_name["nightly-lonn"]["last_success_at"] is None
    assert state["disk"]["free_bytes"] > 0
    # The project's alert was sent once, by the job itself.
    assert [a["target"] for a in hook[0]] == ["job:nightly-lonn"]

    # Run by hand once it is fixed.
    (project / "transform" / "gold" / "bad.sql").write_text("@config materialized=table, schema=gold\n\nSELECT 2 AS id\n")
    from havn.engine.scheduler import _run_job_task
    from havn.server import deps

    deps.reset_shared_conn()
    assert _run_job_task(str(project), "nightly-lonn", trigger="manual")["status"] == "success"
    assert client.get("/api/health").json()["healthy"] is True


def test_a_stream_run_by_hand_clears_its_failure(client, project):
    yml = project / "project.yml"
    yml.write_text(yml.read_text() + 'streams:\n  natt:\n    schedule: "0 6 * * *"\n    steps:\n      - transform: [gold.bad]\n')
    _run_scheduler(project, SIX)
    assert client.get("/api/health").json()["schedules_failing"] == 1
    (project / "transform" / "gold" / "bad.sql").write_text("@config materialized=table, schema=gold\n\nSELECT 2 AS id\n")
    from havn.engine.scheduler import _run_stream_task
    from havn.server import deps

    deps.reset_shared_conn()
    assert _run_stream_task(str(project), "natt", trigger="manual")["status"] == "success"
    assert client.get("/api/health").json()["schedules_failing"] == 0


def test_a_job_that_cannot_even_start_is_alerted(client, project, hook):
    (project / "transform" / "gold" / "a.sql").write_text("SELECT * FROM gold.b\n")
    (project / "transform" / "gold" / "b.sql").write_text("SELECT * FROM gold.a\n")
    _run_scheduler(project, SIX)
    (alert,) = hook[0]
    assert (alert["alert_type"], alert["target"]) == ("pipeline_failure", "job:good")
    assert client.get("/api/health").json()["schedules_failing"] == 1


def test_a_failed_report_is_alerted_and_named_only_to_those_who_may_see_it(client, project, hook):
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    from havn.engine.database import ensure_meta_table
    from havn.engine.reports import create_report

    ensure_meta_table(conn)
    conn.execute("INSERT INTO _havn.dashboards (id, name) VALUES ('d1', 'Salg')")
    create_report(conn, {"name": "Styret", "dashboard_id": "d1", "schedule": "0 6 * * *",
                         "recipients": {"slack": ["${NOT_SET_ANYWHERE}"]}}, owner="ada")
    conn.execute("UPDATE _havn.reports SET updated_at = TIMESTAMP '2026-01-01'")
    conn.close()
    _run_scheduler(project, SIX)
    assert [a["target"] for a in hook[0]] == ["report:Styret"]
    assert client.get("/api/health").json()["schedules_failing"] == 1
    assert _details(client, project).json()["last_failure"]["name"] == "Styret"
    viewer = _details(client, project, "vic")
    assert viewer.status_code == 200 and "Styret" not in viewer.text
    token = json.loads((project / "tokens.json").read_text())["vic"]
    history = client.get("/api/scheduler/history", headers={"Authorization": f"Bearer {token}"})
    assert history.status_code == 200 and "Styret" not in history.text and "good" in history.text


def test_nothing_running_the_schedules_is_not_healthy(client):
    got = client.get("/api/health").json()
    assert (got["healthy"], got["scheduler_running"], got["schedules"], got["schedules_failing"]) == (False, False, 1, 0)


def test_a_project_without_schedules_needs_no_scheduler(client, project):
    (project / "orchestration" / "good.yml").unlink()
    assert client.get("/api/health").json()["healthy"] is True


def test_no_database(client, project):
    from havn.server import deps

    deps.reset_shared_conn()
    (project / "warehouse.duckdb").unlink()
    r = client.get("/api/health")
    got = r.json()
    assert (r.status_code, got["status"], got["database"]) == (200, "ok", False)
    assert (got["healthy"], got["schedules"], got["schedules_failing"]) == (False, None, None)


def test_a_full_disk(client, project, monkeypatch):
    import collections
    import shutil

    usage = collections.namedtuple("usage", "total used free")(10**12, 10**12 - 1, 5 * 10**8)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage)
    (project / "orchestration" / "good.yml").unlink()
    got = client.get("/api/health").json()
    assert (got["disk_low"], got["healthy"]) == (True, False)
    assert "500000000" not in client.get("/api/health").text

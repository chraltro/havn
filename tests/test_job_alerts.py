"""Whom a job tells when it fails, how often it tries, and what its form is told before it is saved."""

import textwrap

import duckdb
import pytest

from havn.config import AlertsConfig, load_project
from havn.engine.orchestration import Job, discover_jobs, execute_job, resolve_execution_plan
from havn.engine.pipeline_alerts import alerts_of, who_is_told

BOTH = AlertsConfig(slack_webhook_url="https://slack.example/x", webhook_url="https://hook.example/y")


@pytest.mark.parametrize("alerts, told", [
    (AlertsConfig(), []),
    (AlertsConfig(channels=["slack"]), []),
    (AlertsConfig(channels=["log"]), ["log"]),
    (BOTH, ["slack", "webhook"]),
    (BOTH.model_copy(update={"on_failure": False}), []),
])
def test_who_is_told_when_something_fails(alerts, told):
    assert who_is_told(alerts) == told


@pytest.mark.parametrize("notify, told", [
    ([], ["slack", "webhook"]), (["webhook"], ["webhook"]), (["none"], []), (["slak"], ["slack", "webhook"]),
])
def test_a_job_can_name_its_channels(notify, told):
    assert who_is_told(alerts_of(BOTH, notify)) == told


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text(textwrap.dedent("""\
        name: t
        database: {path: warehouse.duckdb}
        rewind: {enabled: false}
        scheduler: {timezone: Europe/Oslo}
        alerts: {channels: [log]}
    """))
    for folder in ("ingest", "transform/bronze", "transform/gold", "orchestration"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "ingest" / "load.py").write_text(
        "import pathlib\nmark = pathlib.Path(__file__).with_suffix('.tries')\n"
        "n = len(mark.read_text()) if mark.exists() else 0\nmark.write_text('x' * (n + 1))\n"
        "if n < 2:\n    raise ConnectionError('away')\n")
    (tmp_path / "transform" / "bronze" / "a.sql").write_text("SELECT 1 AS id\n")
    (tmp_path / "transform" / "gold" / "b.sql").write_text("SELECT id FROM bronze.a\n")
    return tmp_path


def _run(project, trigger, **settings):
    job = Job(name="night", target="ingest/load.py", **settings)
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        plan = resolve_execution_plan(job.targets, [], project, conn=conn)
        return execute_job(job, plan, conn, project, trigger=trigger), conn.execute(
            "SELECT channel FROM _havn.alert_log WHERE target = 'job:night'").fetchall()
    finally:
        conn.close()


@pytest.mark.parametrize("trigger, settings, tries, status", [
    ("schedule", {}, 3, "success"),
    ("schedule", {"retry": 0}, 1, "failure"),
    ("schedule", {"retry": 1, "retry_delay": 0}, 2, "failure"),
    ("manual", {}, 1, "failure"),
])
def test_a_load_that_fails_at_night_is_tried_again(project, monkeypatch, trigger, settings, tries, status):
    from havn.engine.orchestration import execute, jobs

    waits = []
    monkeypatch.setattr(execute, "_interruptible_sleep", lambda seconds, *a: waits.append(seconds) or "ok")
    result, told = _run(project, trigger, **settings)
    assert (project / "ingest" / "load.tries").read_text() == "x" * tries
    assert result.status == status and told == [("log",)]
    if not settings:
        assert waits == [jobs.LOAD_RETRY_DELAY] * (tries - 1)


def test_a_job_that_tells_nobody_sends_nothing(project):
    result, told = _run(project, "manual", notify=["none"])
    assert result.status == "failure" and told == []


@pytest.fixture
def client(project):
    import havn.server.app as server_app
    from fastapi.testclient import TestClient

    from havn.server.deps import reset_shared_conn

    duckdb.connect(str(project / "warehouse.duckdb")).close()
    reset_shared_conn()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = project, False
    yield TestClient(server_app.app)
    reset_shared_conn()


def test_the_form_has_the_time_zone_the_channels_and_the_retries(client, project):
    made = client.post("/api/jobs", json={"name": "Night", "targets": ["gold.b"], "schedules": ["0 6 * * *"]})
    assert made.status_code == 200, made.text
    [job] = client.get("/api/jobs").json()
    assert (job["timezone"], job["runs_in"], job["retry"], job["told"]) == (None, "Europe/Oslo", None, ["log"])
    assert "retry:" not in (project / "orchestration" / "night.yml").read_text(), "unsaid, so the default for loads holds"

    assert client.patch("/api/jobs/Night", json={"timezone": "America/New_York", "notify": ["none"], "retry": 3}).status_code == 200
    [job] = client.get("/api/jobs").json()
    assert (job["timezone"], job["runs_in"], job["retry"], job["told"]) == ("America/New_York", "America/New_York", 3, [])
    assert client.patch("/api/jobs/Night", json={"timezone": "", "retry": None}).status_code == 200
    [job] = discover_jobs(project)
    assert job.timezone is None and job.retry is None
    assert load_project(project).scheduler.timezone == "Europe/Oslo"


@pytest.mark.parametrize("wrong, said", [
    ({"schedules": ["61 6 * * *"]}, "minute: 61 is outside 0-59"),
    ({"schedules": ["0 6 * *"]}, "expected 5 fields, got 4"),
    ({"schedules": ["every other day"]}, "every 30 minutes"),
    ({"timezone": "Oslo"}, "Europe/Oslo"),
    ({"notify": ["slak"]}, "no alert channel 'slak'"),
])
def test_what_is_wrong_is_named(client, wrong, said):
    client.post("/api/jobs", json={"name": "Night", "targets": ["gold.b"]})
    for answer in (client.post("/api/jobs", json={"name": "New", "targets": ["gold.b"], **wrong}),
                   client.patch("/api/jobs/Night", json=wrong)):
        assert answer.status_code == 400 and said in answer.json()["detail"]


def test_what_a_job_builds_is_known_before_it_is_saved(client):
    plan = client.post("/api/jobs/plan", json={"targets": ["+gold.b", "ingest/load.py"]}).json()
    assert [s["target"] for s in plan["steps"]] == ["ingest/load.py", "bronze.a", "gold.b"]
    assert client.post("/api/jobs/plan", json={"targets": ["gold.nothing"]}).json()["problems"]
    assert client.post("/api/jobs/plan", json={"targets": ["../x"]}).status_code == 422

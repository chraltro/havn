"""What runs now and what ran: which job it was, who or what started it, when it was planned, and how to stop it."""

from __future__ import annotations

import datetime
import threading
import time

import duckdb
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from havn.engine import resource_manager as rm
from havn.engine.database import connect, ensure_meta_table, log_run
from havn.engine.run_origin import CATCHUP, Origin, origins, started
from havn.together import sign_in

HEAVY = "SELECT count(*) FROM range(600000) a, range(4000000) b WHERE a.range * b.range % 7 = 3"
JOB = "name: night\ntargets: [ingest/slow.py, gold.a]\nschedules: ['0 6 * * *']\n"


@pytest.fixture
def people(tmp_path, monkeypatch):
    """Clients signed in as an administrator, an editor and two viewers."""
    import havn.server.app as server_app
    from havn.server import deps

    (tmp_path / "project.yml").write_text(
        "name: t\ndatabase: {path: warehouse.duckdb}\nrewind: {enabled: false}\n"
        "streams:\n  small: {steps: [{transform: [all]}]}\n", encoding="utf-8")
    for folder in ("ingest", "transform/gold", "orchestration"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "ingest" / "quick.py").write_text("db.execute('SELECT 1')\n", encoding="utf-8")
    (tmp_path / "ingest" / "slow.py").write_text(
        "import time\nfor _ in range(300):\n    time.sleep(0.05)\n", encoding="utf-8")
    (tmp_path / "transform" / "gold" / "a.sql").write_text(
        "@config materialized=table\n\nSELECT 1 AS id\n", encoding="utf-8")
    (tmp_path / "orchestration" / "night.yml").write_text(JOB, encoding="utf-8")
    monkeypatch.setattr(server_app, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
    monkeypatch.setattr(server_app, "ACTIVE_ENV", None)
    deps.reset_shared_conn()
    deps.clear_config_cache()
    sign_in.invalidate_token_cache()
    rm.reset_resource_manager()
    duckdb.connect(str(tmp_path / "warehouse.duckdb")).close()

    def signed_in(token):
        client = TestClient(server_app.app)
        client.headers["Authorization"] = f"Bearer {token}"
        return client

    first = TestClient(server_app.app).post(
        "/api/auth/setup", json={"username": "asta", "password": "correct horse 1", "display_name": "Asta"})
    assert first.status_code == 200, first.text
    out = {"asta": signed_in(first.json()["token"]), "project": tmp_path}
    for name, role in (("eli", "editor"), ("vera", "viewer"), ("vidar", "viewer")):
        made = out["asta"].post("/api/users", json={"username": name, "password": "correct horse 1", "role": role})
        assert made.status_code == 200, made.text
        out[name] = signed_in(TestClient(server_app.app).post(
            "/api/auth/login", json={"username": name, "password": "correct horse 1"}).json()["token"])
    yield out
    until(lambda: not out["asta"].get("/api/stream/active").json()["running"])
    deps.reset_shared_conn()
    rm.reset_resource_manager()


def until(true, seconds=15.0):
    end = time.monotonic() + seconds
    while not (found := true()):
        assert time.monotonic() < end, "took too long"
        time.sleep(0.03)
    return found


def _idle(client):
    until(lambda: not client.get("/api/stream/active").json()["running"])


def test_a_run_says_which_job_it_was_and_who_started_it(people):
    eli = people["eli"]
    (people["project"] / "orchestration" / "night.yml").write_text("name: night\ntargets: [gold.a]\n", encoding="utf-8")
    assert eli.post("/api/jobs/night/run?force=true").status_code == 200
    _idle(eli)
    assert eli.post("/api/run", json={"script_path": "ingest/quick.py"}).json()["status"] == "success"
    assert eli.post("/api/run/start", json={"script_path": "ingest/quick.py"}).json()["status"] == "started"
    _idle(eli)
    runs = eli.get("/api/history/runs").json()
    said = [(r["name"], r["kind"], r["trigger"], r["started_by"], r["planned_for"], r["model_count"]) for r in runs]
    assert said[2] == ("night", "job", "manual", "eli", None, 1)
    assert [s[2:] for s in said[:2]] == [("manual", "eli", None, 1)] * 2, "a load by hand is a run too"
    assert len(runs) == 3
    [step] = eli.get(f"/api/history/runs/{runs[0]['pipeline_run_id']}").json()
    assert step["target"] == "quick.py"
    assert [r["started_by"] for r in eli.get("/api/home").json()["runs"]] == ["eli"] * 3


def test_a_load_from_before_runs_had_an_id_is_listed(people):
    from havn.server import deps

    conn = deps.get_shared_conn().cursor()
    ensure_meta_table(conn)
    log_run(conn, "ingest", "old.py", "success")
    log_run(conn, "live", "gold.a", "success")
    [run] = people["eli"].get("/api/history/runs").json()
    assert (run["target"], run["name"], run["started_by"], run["trigger"]) == ("old.py", None, None, None)
    [step] = people["eli"].get(f"/api/history/runs/{run['pipeline_run_id']}").json()
    assert step["target"] == "old.py"


def test_a_scheduled_run_has_its_planned_time(tmp_path):
    """Through the scheduler itself: the planned time, and a late one is called that."""
    from havn.engine.scheduler import SchedulerThread, _RunTask

    (tmp_path / "project.yml").write_text(
        "name: t\ndatabase: {path: warehouse.duckdb}\nrewind: {enabled: false}\n"
        "streams:\n  small:\n    schedule: '0 6 * * *'\n    steps: [{transform: [all]}]\n", encoding="utf-8")
    (tmp_path / "transform" / "gold").mkdir(parents=True)
    (tmp_path / "transform" / "gold" / "a.sql").write_text("SELECT 1 AS id\n", encoding="utf-8")
    scheduler = SchedulerThread(tmp_path)
    spec = scheduler_specs(scheduler)[0]
    planned = datetime.datetime(2026, 3, 2, 5, 0, tzinfo=datetime.timezone.utc)
    scheduler._execute(_RunTask(row_id="x", spec=spec, expr="0 6 * * *", scheduled_for=planned, trigger="catchup"))
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    try:
        [(run_id,)] = conn.execute("SELECT DISTINCT pipeline_run_id FROM _havn.run_log").fetchall()
        origin = origins(conn, [run_id])[run_id]
    finally:
        conn.close()
    assert (origin["name"], origin["trigger"], origin["started_by"]) == ("small", CATCHUP, None)
    assert datetime.datetime.fromisoformat(origin["planned_for"]) == planned


def scheduler_specs(scheduler):
    from havn.engine.scheduler import collect_schedules

    return collect_schedules(scheduler.project_dir)[0]


def test_what_belongs_to_one_operation_is_one_run(tmp_path):
    conn = connect(tmp_path / "w.duckdb")
    ensure_meta_table(conn)
    with started(Origin(by="kari", name="contracts")) as origin:
        for name in ("a", "b"):
            log_run(conn, "contract", name, "success")
    log_run(conn, "contract", "c", "success")
    assert conn.execute("SELECT target, pipeline_run_id FROM _havn.run_log ORDER BY target").fetchall() == [
        ("a", origin.run_id), ("b", origin.run_id), ("c", None)]
    assert conn.execute("SELECT id, name, started_by FROM _havn.runs").fetchall() == [(origin.run_id, "contracts", "kari")]
    conn.close()


def test_what_runs_now_is_listed_and_a_job_can_be_stopped(people):
    eli, vera = people["eli"], people["vera"]
    assert vera.get("/api/running").json() == []
    assert eli.post("/api/jobs/night/run").status_code == 200
    [run] = until(lambda: vera.get("/api/running").json())
    assert (run["kind"], run["label"], run["started_by"], run["can_stop"]) == ("run", "job 'night'", "eli", False)
    assert vera.post(f"/api/running/{run['id']}/stop").status_code == 403
    until(lambda: eli.get("/api/resources").json()["active"])
    began = time.monotonic()
    assert eli.post(f"/api/running/{run['id']}/stop").json() == {"status": "stopping"}
    _idle(eli)
    assert time.monotonic() - began < 8, "a script is stopped, not waited for"
    [done] = eli.get("/api/history/runs").json()
    assert (done["name"], done["status"], done["model_count"]) == ("night", "cancelled", 1), "gold.a was not built"
    assert eli.post(f"/api/running/{run['id']}/stop").status_code == 404


def test_a_query_is_stopped_by_whoever_ran_it_or_may_run_things(people):
    answers = {}

    def ask(name, key):
        answers[key] = people[name].post("/api/query", json={"sql": HEAVY + " AND 'secret' <> ''"})

    for key, stopper in (("own", "vera"), ("other", "eli")):
        thread = threading.Thread(target=ask, args=("vera", key), daemon=True)
        thread.start()
        [query] = until(lambda: people["vera"].get("/api/running").json())
        assert query["started_by"] == "vera" and query["label"].startswith("SELECT count") and query["can_stop"]
        [theirs] = people["vidar"].get("/api/running").json()
        assert theirs["label"] == "sql" and not theirs["can_stop"], "the words of a query can hold a value"
        assert "count" not in people["vidar"].get("/api/resources").text
        assert people["vidar"].post(f"/api/running/{query['id']}/stop").status_code == 403
        assert people["asta"].get("/api/running").json()[0]["label"].startswith("SELECT count")
        assert people[stopper].post(f"/api/running/{query['id']}/stop").status_code == 200
        thread.join(timeout=10)
        assert answers[key].status_code == 409 and answers[key].json()["detail"] == f"The query was stopped by {stopper}"


def test_an_agent_is_not_told_who_started_a_run(tmp_path):
    from havn.engine.run_origin import with_origins

    conn = connect(tmp_path / "w.duckdb")
    ensure_meta_table(conn)
    with started(Origin(by="kari")) as origin:
        log_run(conn, "ingest", "a.py", "success")
    for user, by in (({}, "kari"), ({"agent": True}, None)):
        [run] = with_origins(conn, [{"pipeline_run_id": origin.run_id, "started_at": None, "status": "success"}], user)
        assert run["started_by"] == by
    conn.close()


def test_no_answer_makes_a_browser_send_the_question_again():
    """A browser that gets 408 on an open connection repeats the request by itself, also a POST."""
    import re
    from pathlib import Path

    import havn

    for path in Path(havn.__file__).parent.rglob("*.py"):
        assert not re.search(r"(Error|Exception|Response)\(\s*(status_code=)?408\b", path.read_text(encoding="utf-8")), path


def test_what_the_simple_view_builds_is_the_language_models_work(monkeypatch):
    from havn.engine import run_origin
    from havn.server.routes import pipeline
    from havn.server.wizard_runtime import ServerRuntime

    seen = {}
    monkeypatch.setattr(pipeline, "start_operation", lambda *a: seen.update(origin=run_origin.current()) or {"status": "busy"})
    run_origin.asked_by("jonas")
    try:
        runtime = ServerRuntime.__new__(ServerRuntime)
        runtime.project_dir = None
        assert runtime.run_transform(["gold.x"]) is None
        assert (seen["origin"].trigger, seen["origin"].by) == (run_origin.LANGUAGE_MODEL, "jonas")
        # A load is the script somebody pressed for, and is by hand as before.
        assert runtime.run_script("ingest/a.py", {}) is None and seen["origin"] is None
    finally:
        run_origin.asked_by(None)


def test_a_model_is_broken_off_and_keeps_the_rows_it_had(people):
    eli = people["eli"]
    gold = people["project"] / "transform" / "gold"
    (gold / "b.sql").write_text("@config materialized=table\n\nSELECT id FROM gold.a\n", encoding="utf-8")
    (people["project"] / "orchestration" / "build.yml").write_text("name: build\ntargets: [gold.a, gold.b]\n", encoding="utf-8")
    assert eli.post("/api/transform/start", json={"force": True}).status_code == 200
    _idle(eli)
    (gold / "a.sql").write_text(f"@config materialized=table\n\n{HEAVY.replace('count(*)', 'count(*) AS id')}\n", encoding="utf-8")
    for begin in ("/api/transform/start", "/api/jobs/build/run"):
        assert eli.post(begin, json={"targets": None}).status_code == 200
        [run] = until(lambda: eli.get("/api/running").json())
        until(lambda: [t for t in eli.get("/api/resources").json()["active"] if t["label"] == "model:gold.a"])
        began = time.monotonic()
        assert eli.post(f"/api/running/{run['id']}/stop").json() == {"status": "stopping"}
        _idle(eli)
        assert time.monotonic() - began < 8, "the query is broken off"
        done = eli.get("/api/history/runs").json()[0]
        assert done["status"] == "cancelled" and done["model_count"] == 1, "gold.b was not begun"
        assert eli.post("/api/query", json={"sql": "SELECT id FROM gold.a"}).json()["rows"] == [[1]]

"""A source counts, and shows its load time, however it was added."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import havn.server.app as server_app
from havn.engine.ingest_sources import project_sources
from havn.server.deps import clear_config_cache, reset_shared_conn


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\nsimple_view:\n  enabled: true\n")
    (tmp_path / "ingest").mkdir()
    (tmp_path / "ingest/connector_hr_staff.py").write_text(
        'db.execute("CREATE OR REPLACE TABLE landing.hr_staff AS SELECT 1 AS id")\n')
    (tmp_path / "ingest/never_run.py").write_text('db.execute("CREATE TABLE landing.later AS SELECT 1 AS id")\n')
    (tmp_path / "ingest/connector_shop.py").write_text('db.execute("CREATE TABLE landing.shop AS SELECT 1 AS id")\n')
    record = tmp_path / ".havn/wizard/connections.json"
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"shop": {"connector": "demo_webshop", "script": "ingest/connector_shop.py", "tables": ["shop"]}}))
    reset_shared_conn()
    clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = tmp_path, False
    api = TestClient(server_app.app)
    api.post("/api/query", json={"sql": "SELECT 1"})
    return tmp_path, api


def test_the_ones_recorded_and_the_others(project):
    root, _ = project
    found = project_sources(root)
    assert set(found) == {"shop", "hr_staff", "never_run"}
    assert found["hr_staff"] == {"connector": None, "script": "ingest/connector_hr_staff.py", "tables": ["hr_staff"],
                                 "label": "Hr staff", "outside": True}
    assert "outside" not in found["shop"]


def test_the_simple_view_shows_when_a_script_loaded(project):
    from havn.config import load_project
    from havn.engine.database import open_warehouse
    from havn.engine.runner import run_script

    root, api = project
    reset_shared_conn()
    conn = open_warehouse(load_project(root), root)
    conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
    assert run_script(conn, root / "ingest/connector_hr_staff.py", "ingest")["status"] == "success"
    from havn.engine.wizard.meetings.meeting import loaded_at

    assert loaded_at(conn, root, {"sources": ["landing.hr_staff"]}) is not None
    conn.close()
    sources = {s["name"]: s for s in api.get("/api/simple/home").json()["sources"]}
    assert set(sources) == {"shop", "hr_staff"}  # never_run has loaded nothing
    mine = sources["hr_staff"]
    assert (mine["status"], mine["rows"], mine["outside"], mine["has_login"]) == ("ok", 1, True, False)
    assert mine["last_sync_at"]
    tables = {t["name"]: t["source"] for t in api.get("/api/simple/tables").json()["tables"]}
    assert tables["hr_staff"] == "hr_staff"
    # It can be loaded from there, and not taken away.
    start = lambda kind: api.post("/api/wizard/sessions", json={"kind": kind, "source": "hr_staff"}).status_code  # noqa: E731
    assert start("load_source") in (200, 201)
    assert start("remove_source") == start("source_tables") == 404

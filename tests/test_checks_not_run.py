"""A check that did not run is not counted as passed."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import havn.server.app as server_app
from havn.config import load_project
from havn.engine.database import open_warehouse
from havn.engine.transform import run_transform
from havn.server.deps import _clear_config_cache, reset_shared_conn


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (tmp_path / "transform/gold").mkdir(parents=True)
    write(tmp_path, "a", "SELECT 1 AS id", "@assert row_count > 0\n@assert unique(id)")
    write(tmp_path, "b", "SELECT id FROM gold.a", "@assert row_count > 0")
    return tmp_path


def write(root, name, sql, asserts):
    (root / f"transform/gold/{name}.sql").write_text(f"@config materialized=table, schema=gold\n{asserts}\n{sql}\n")


def build(root):
    reset_shared_conn()
    conn = open_warehouse(load_project(root), root)
    try:
        return run_transform(conn, root / "transform")
    finally:
        conn.close()


def seen(root):
    _clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = root, False
    api = TestClient(server_app.app)
    tile = api.get("/api/home").json()["tiles"]["checks"]
    rows = api.get("/api/assertions").json()
    assert sum(r["passed"] is True for r in rows) == tile["passed"]
    assert sum(r["passed"] is None for r in rows) == tile["not_run"]
    return tile["passed"], tile["failed"], tile["not_run"], {(r["model"], r["not_run"]) for r in rows if r["not_run"]}


def test_a_failed_build_leaves_its_checks_not_run(project):
    build(project)
    assert seen(project) == (3, 0, 0, set())
    build(project)  # nothing changed, and nothing was found to be wrong
    assert seen(project)[:3] == (3, 0, 0)
    write(project, "a", "SELECT no_such AS id", "@assert row_count > 0\n@assert unique(id)")
    build(project)
    assert seen(project) == (0, 0, 3, {("gold.a", "The last build failed"), ("gold.b", "The last build did not run")})
    write(project, "a", "SELECT * FROM (VALUES (1), (1)) t(id)", "@assert row_count > 0\n@assert unique(id)")
    build(project)
    passed, failed, waiting, _ = seen(project)
    assert (passed, failed, waiting) == (1, 1, 1)  # b waits for a


def test_a_new_check_has_not_run(project):
    build(project)
    write(project, "b", "SELECT id FROM gold.a", "@assert row_count > 0\n@assert no_nulls(id)")
    assert seen(project) == (3, 0, 1, {("gold.b", "Has not run yet")})

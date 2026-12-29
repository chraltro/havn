"""A model that is deleted is not counted, and not called fresh."""

from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

import havn.server.app as server_app
from havn.engine.database import ensure_meta_table
from havn.engine.transform import run_transform
from havn.server.deps import _clear_config_cache, reset_shared_conn


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    folder = tmp_path / "transform/gold"
    folder.mkdir(parents=True)
    for name in ("kept", "file_gone", "all_gone"):
        (folder / f"{name}.sql").write_text(f"@config materialized=table, schema=gold\n\nSELECT 1 AS {name}\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(conn)
    run_transform(conn, tmp_path / "transform", project_dir=tmp_path)
    (folder / "file_gone.sql").unlink()
    (folder / "all_gone.sql").unlink()
    (folder / "new.sql").write_text("@config materialized=table, schema=gold\n\nSELECT 1 AS new\n")
    conn.execute("DROP TABLE gold.all_gone")
    conn.close()
    reset_shared_conn()
    _clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = tmp_path, False
    return tmp_path


def test_every_page_counts_the_same_models(project):
    api = TestClient(server_app.app)
    fresh = {m["model"]: m for m in api.get("/api/freshness").json()}
    assert {n: m["kind"] for n, m in fresh.items()} == {"gold.kept": "model", "gold.new": "model", "gold.file_gone": "gone"}
    tiles = api.get("/api/home").json()["tiles"]["models"]
    assert tiles["total"] == sum(m["kind"] == "model" for m in fresh.values()) == 2
    assert not fresh["gold.new"]["is_stale"] and fresh["gold.new"]["last_run_at"] is None
    for path in ("/api/profiles", "/api/metrics/models"):
        assert "gold.all_gone" not in str(api.get(path).json())
    assert "gold.all_gone" not in str(api.get("/api/metrics").json())


def test_the_command_line_says_file_gone(project):
    from havn.cli import app

    out = CliRunner().invoke(app, ["freshness", "-p", str(project)], env={"COLUMNS": "160"}).output
    assert "file gone" in out and "not built" in out and "all_gone" not in out

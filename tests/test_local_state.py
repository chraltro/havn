"""Warehouse data and local state under .havn/ stay out of git."""

from __future__ import annotations

import subprocess

import duckdb
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from havn.cli import app
from havn.engine.local_state import IGNORED, ensure_ignored

DATA = [
    "snapshots/run_1/gold.orders.parquet", "metadata/sentinel.duckdb", "metadata/rewind.json",
    "branches/feature.duckdb", "branches/feature.json", "data/main/x.parquet", "catalog.ducklake",
    "pr-build/1/warehouse.duckdb", "deploy/1/x.sql", "versions/ab/index.json", "ci-base/base.duckdb",
    "wizard/files/budget.xlsx", "wizard/uploads/ws_1", "wizard/sessions/ws_1.json",
    "wizard/checks/revenue.json", "wizard/removed/1_x.py",
    "changesets/a.json", "ask/history.json", "serve.json", "live.json", "scheduler/x.lock", "streaming/x.pid",
]
SHARED = ["prs/1.json", "wizard/connections.json", "registry/entries/q.json"]


def _untracked(project) -> set[str]:
    out = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                         cwd=project, capture_output=True, text=True, check=True).stdout
    return {line[3:].strip('"') for line in out.splitlines()}


def _fill(project) -> None:
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    for rel in DATA + SHARED:
        path = project / ".havn" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")


@pytest.fixture
def serve():
    """Start and stop the server for a project."""
    import havn.server.app as server_app
    from havn.server import deps

    old = server_app.PROJECT_DIR, server_app.AUTH_ENABLED

    def _serve(project):
        deps.reset_shared_conn()
        deps._clear_config_cache()
        server_app.PROJECT_DIR, server_app.AUTH_ENABLED = project, False
        with TestClient(server_app.app) as client:
            assert client.get("/api/health").status_code == 200

    yield _serve
    deps.reset_shared_conn()
    deps._clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = old


def test_init_keeps_local_state_out_of_git(tmp_path):
    project = tmp_path / "p"
    result = CliRunner().invoke(app, ["init", "p", "--dir", str(project), "--empty"])
    assert result.exit_code == 0, result.output
    _fill(project)
    seen = _untracked(project)
    assert not {f".havn/{rel}" for rel in DATA} & seen
    assert {f".havn/{rel}" for rel in SHARED} <= seen


def test_server_covers_a_project_made_before(tmp_path, serve):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: warehouse.duckdb\n")
    (tmp_path / ".gitignore").write_text("*.duckdb\n.havn/pr-build/\n")
    duckdb.connect(str(tmp_path / "warehouse.duckdb")).close()
    _fill(tmp_path)
    assert ".havn/snapshots/run_1/gold.orders.parquet" in _untracked(tmp_path)
    serve(tmp_path)
    seen = _untracked(tmp_path)
    assert not {f".havn/{rel}" for rel in DATA} & seen
    assert {f".havn/{rel}" for rel in SHARED} <= seen
    # Nothing new to commit, and the user's own file is as it was.
    assert ".havn/.gitignore" not in seen
    assert (tmp_path / ".gitignore").read_text() == "*.duckdb\n.havn/pr-build/\n"


def test_rewind_copies_of_a_build_are_ignored(tmp_path):
    from havn.engine.snapshots import _SNAPSHOTS_DIR

    project = tmp_path / "p"
    run = CliRunner()
    assert run.invoke(app, ["init", "p", "--dir", str(project), "--empty"]).exit_code == 0
    (project / "transform" / "gold").mkdir(parents=True, exist_ok=True)
    (project / "transform" / "gold" / "t.sql").write_text("@config materialized=table\nSELECT 1 AS a\n")
    result = run.invoke(app, ["transform", "--project", str(project)])
    assert result.exit_code == 0, result.output
    assert list((project / _SNAPSHOTS_DIR).rglob("*.parquet"))
    subprocess.run(["git", "init", "-q"], cwd=project, check=True)
    assert not [p for p in _untracked(project) if p.endswith((".parquet", ".duckdb"))]


def test_existing_lines_are_kept_and_respected(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\n")
    path = tmp_path / ".havn" / ".gitignore"
    path.parent.mkdir()
    path.write_text("mine/\nmetadata\n!wizard/checks/")
    added = ensure_ignored(tmp_path)
    lines = path.read_text().splitlines()
    assert lines[:3] == ["mine/", "metadata", "!wizard/checks/"]
    assert "/snapshots/" in added and len(added) == len(IGNORED) - 2
    assert not {"/metadata/", "/wizard/checks/", "/.gitignore"} & set(lines)
    before = path.read_text()
    assert ensure_ignored(tmp_path) == [] and path.read_text() == before


def test_nothing_is_written_when_all_is_ignored_or_there_is_no_project(tmp_path):
    assert ensure_ignored(tmp_path) == [] and not (tmp_path / ".havn").exists()
    (tmp_path / "project.yml").write_text("name: t\n")
    (tmp_path / ".havn").mkdir()
    (tmp_path / ".havn" / ".gitignore").write_text("*\n")
    assert ensure_ignored(tmp_path) == []
    assert (tmp_path / ".havn" / ".gitignore").read_text() == "*\n"

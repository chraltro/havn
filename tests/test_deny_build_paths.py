"""``policies.deny`` stops a model on every path that builds models.

Each path is a function that builds the project below in its own way and
returns the warehouse file it built into. The matching itself is covered in
test_feature_roadmap.py.
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import duckdb
import pytest

from havn.config import load_project
from havn.engine.database import ensure_meta_table
from havn.engine.transform import run_transform

PROJECT_YML = """\
name: d
database:
  path: warehouse.duckdb
streams:
  all:
    steps:
      - transform: [all]
policies:
  deny:
    - column: national_id
      forbid_in_schemas: [gold]
      reason: only allowed in silver
"""
CLEAN = "@config materialized=table, schema=silver\n\nSELECT id, national_id FROM landing.customers\n"
LEAK = "@config materialized=table, schema=gold\n\nSELECT national_id FROM silver.clean\n"
AFTER = (
    "from havn import model\n\n\n@model(materialized='table')\n"
    "def after(ref):\n    return ref('gold.leak')\n"
)


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


def _commit(project: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        (project / rel).parent.mkdir(parents=True, exist_ok=True)
        (project / rel).write_text(text)
    _git(project, "add", "-A")
    _git(project, "commit", "-m", "x")


def _landing(path: Path) -> Path:
    conn = duckdb.connect(str(path))
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.customers AS SELECT 1 AS id, '0101' AS national_id")
    ensure_meta_table(conn)
    conn.close()
    return path


def _with_conn(project: Path, body) -> Path:
    db = project / "warehouse.duckdb"
    conn = duckdb.connect(str(db))
    try:
        body(conn)
    finally:
        conn.close()
    return db


@pytest.fixture
def project(tmp_path):
    """``silver.clean`` on main; the denied ``gold.leak`` and what reads it on a branch."""
    root = tmp_path / "proj"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "t@havn.dev")
    _git(root, "config", "user.name", "T")
    _git(root, "config", "commit.gpgsign", "false")
    _commit(root, {
        "project.yml": PROJECT_YML,
        ".gitignore": "*.duckdb\n*.wal\n.havn/\n_snapshots/\n__pycache__/\n",
        "transform/silver/clean.sql": CLEAN,
    })
    _git(root, "checkout", "-b", "feature")
    _commit(root, {"transform/gold/leak.sql": LEAK, "transform/gold/after.py": AFTER})
    _landing(root / "warehouse.duckdb")
    return root


def engine(project):
    return _with_conn(project, lambda conn: run_transform(conn, project / "transform"))


def engine_parallel(project):
    db = project / "warehouse.duckdb"
    return _with_conn(project, lambda conn: run_transform(
        conn, project / "transform", parallel=True, db_path=str(db)))


def cli_transform(project):
    from typer.testing import CliRunner

    from havn.cli import app

    result = CliRunner().invoke(app, ["transform", "--project", str(project)])
    assert result.exit_code == 1, result.output
    assert "1 policy denials" in result.output
    return project / "warehouse.duckdb"


def stream(project):
    from havn.engine.stream_runner import run_stream

    assert run_stream(load_project(project), project, "all").status != "success"
    return project / "warehouse.duckdb"


def job(project):
    from havn.engine.orchestration import Job, execute_job, resolve_execution_plan
    from havn.engine.transform import build_dag, discover_all_models

    spec = Job(name="j", target="gold.after", resolve="upstream", file_path=project / "orchestration" / "j.yml")

    def body(conn):
        plan = resolve_execution_plan(
            spec.target, build_dag(discover_all_models(project)), project, conn=conn, resolve="upstream")
        assert execute_job(spec, plan, conn, project).status != "success"

    return _with_conn(project, body)


def file_watcher(project):
    from havn.engine.scheduler import FileWatcher

    FileWatcher(project)._rebuild(None)
    return project / "warehouse.duckdb"


def mcp(project):
    from havn.mcp.server import MCPServer

    out = MCPServer(project)._tool_run_transform({})
    assert out["results"]["gold.leak"] == "policy_denied"
    assert out["summary"]["policy_denied"] == 1
    return project / "warehouse.duckdb"


def rewind_cascade(project):
    from havn.engine.snapshots import capture_snapshot, restore_with_cascade, start_run

    def body(conn):
        run_transform(conn, project / "transform", targets=["silver.clean"])
        run_id = start_run(project, trigger="manual")
        assert capture_snapshot(project, conn, "silver.clean", run_id, 1)
        out = restore_with_cascade(project, conn, run_id, "silver.clean", project / "transform")
        assert out["cascade_results"]["gold.leak"] == "policy_denied"

    return _with_conn(project, body)


def branch_build(project):
    from havn.engine.branches import build_branch
    from havn.engine.database import open_warehouse

    _with_conn(project, lambda conn: run_transform(conn, project / "transform", targets=["silver.clean"]))
    _commit(project, {
        "project.yml": PROJECT_YML + "branches:\n  enabled: true\n",
        "transform/silver/clean.sql": CLEAN.replace("SELECT id", "SELECT id + 1 AS id"),
    })
    config = load_project(project)
    assert config.branch.active
    conn = open_warehouse(config)
    try:
        built_into = conn.execute("SELECT path FROM duckdb_databases() WHERE database_name = current_database()").fetchone()[0]
        assert build_branch(conn, config)["failed"]["gold.leak"] == "policy_denied"
    finally:
        conn.close()
    return Path(built_into)


def deploy(project):
    """A deploy undoes what it built, so only the refusal can be seen."""
    from havn.engine.deploy import new_record, run_deploy

    prod = _landing(project / "prod.duckdb")
    conn = duckdb.connect(str(prod))
    try:
        rec = run_deploy(project, new_record("prod", "feature", deployed_by="ada"), conn, db_path=str(prod))
    finally:
        conn.close()
    assert rec["status"] == "rolled_back"
    assert rec["results"]["silver.clean"] == "built"
    assert rec["failed"]["gold.leak"]["status"] == "policy_denied"
    return None


def pull_request(project):
    from havn.engine.pr import build_pr, create_pr

    def body(conn):
        pr = create_pr(project, "T", "", "main", "feature", "ada")
        record = build_pr(project, pr.id, conn)
        assert record["status"] == "error"
        assert "gold.leak (policy_denied)" in record["error"]

    _with_conn(project, body)
    return None


def change_set(project):
    """The models of a change set are built in a scratch database, thrown away after."""
    from havn.engine.changesets import create_change_set
    from havn.engine.changesets.verify import verify_change_set

    cs = create_change_set(project, [
        {"path": "transform/gold/leak.sql", "content": LEAK + "WHERE id > 0\n"},
        {"path": "transform/silver/clean.sql", "content": CLEAN + "WHERE id > 0\n"},
    ], source="test")

    def body(conn):
        report = verify_change_set(project, cs, conn=conn)
        assert not report["ok"]
        builds = {b["model"]: b for b in report["builds"]}
        assert builds["silver.clean"]["status"] == "built"
        assert builds["gold.leak"]["status"] == "skipped"
        assert "only allowed in silver" in builds["gold.leak"]["error"]
        assert "gold.leak" not in {d["model"] for d in report["diffs"]}
        validate = next(c for c in report["checks"] if c["name"] == "validate")
        assert validate["status"] == "fail"

    _with_conn(project, body)
    return None


def live(project):
    from havn.engine.backends import create_backend
    from havn.engine.live import LiveRunner, LiveSettings, advance_source
    from havn.engine.write_queue import WriteQueue

    (project / "transform/silver/clean.sql").write_text(CLEAN.replace("=table", "=view, live=true"))
    (project / "transform/gold/leak.sql").write_text(LEAK.replace("=table", "=view, live=true"))
    config = load_project(project)
    wq = WriteQueue(create_backend(config.database, project_dir=project))
    try:
        with_advance = wq.cursor()
        advance_source(with_advance, "landing.customers")
        with_advance.close()
        runner = LiveRunner(project, wq, settings=LiveSettings())
        runner._load_models(force=True)
        by_name = {r.model: r for r in runner.run_cycle()}
        assert by_name["silver.clean"].status == "built"
        assert by_name["gold.leak"].status == "error"
        assert "only allowed in silver" in by_name["gold.leak"].error
    finally:
        wq.close()
    return project / "warehouse.duckdb"


def _client(project):
    import havn.server.app as server_app
    from fastapi.testclient import TestClient

    server_app.PROJECT_DIR = project
    server_app.AUTH_ENABLED = False
    return TestClient(server_app.app)


def _served(project) -> Path:
    from havn.server.deps import reset_shared_conn

    reset_shared_conn()
    return project / "warehouse.duckdb"


def api_transform(project):
    r = _client(project).post("/api/transform", json={})
    assert r.status_code == 200, r.text
    assert r.json()["results"]["gold.leak"] == "policy_denied"
    return _served(project)


def _started(project, url: str) -> Path:
    from havn.server.routes import pipeline

    assert _client(project).post(url, json={}).json()["status"] == "started"
    deadline = time.monotonic() + 60
    while pipeline._pipeline_state["running"]:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return _served(project)


def api_transform_start(project):
    return _started(project, "/api/transform/start")


def api_stream_start(project):
    return _started(project, "/api/stream/all/start")


def simple_view(project):
    from havn.server.wizard_runtime import ServerRuntime

    _client(project)
    out = ServerRuntime().run_transform(["silver.clean", "gold.leak", "gold.after"])
    assert out["status"] == "error" and "gold.leak" in out["failed"]
    return _served(project)


@pytest.mark.parametrize("build", [
    engine, engine_parallel, cli_transform, stream, job, file_watcher, mcp, rewind_cascade,
    branch_build, deploy, pull_request, change_set, live,
    api_transform, api_transform_start, api_stream_start, simple_view,
], ids=lambda f: f.__name__)
def test_a_denied_column_stops_the_build(project, build):
    built_into = build(project)
    if built_into is None:
        return
    conn = duckdb.connect(str(built_into), read_only=True)
    try:
        built = {f"{s}.{t}" for s, t in conn.execute(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_schema IN ('silver', 'gold')").fetchall()}
        logged = conn.execute(
            "SELECT error FROM _havn.run_log WHERE target = 'gold.leak' AND status = 'error'").fetchall()
    finally:
        conn.close()
    assert built == {"silver.clean"}  # neither the denied model nor the one that reads it
    assert logged and "only allowed in silver" in logged[0][0]


def test_a_live_model_builds_once_the_rule_is_gone(project):
    live(project)
    (project / "project.yml").write_text(PROJECT_YML.split("policies:")[0])

    from havn.engine.backends import create_backend
    from havn.engine.live import LiveRunner, LiveSettings
    from havn.engine.write_queue import WriteQueue

    wq = WriteQueue(create_backend(load_project(project).database, project_dir=project))
    try:
        runner = LiveRunner(project, wq, settings=LiveSettings())
        runner._load_models(force=True)
        assert {r.model: r.status for r in runner.run_cycle()}["gold.leak"] == "built"
    finally:
        wq.close()

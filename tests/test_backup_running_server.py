"""Backups while another process, or this server, has the warehouse open."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import textwrap
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from havn.cli import app as cli_app
from havn.engine import backup as backup_mod
from havn.engine.backup import (
    BackupError,
    WarehouseLockedError,
    create_backup,
    list_backups,
    restore_backup,
    verify_backup,
)

SRC = str(Path(backup_mod.__file__).resolve().parents[2])


def _env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "HAVN_TOKEN"}
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [env.get("PYTHONPATH"), SRC]))
    env.update(extra)
    return env


def _rows(path: Path | str, table: str = "gold.customers") -> int:
    conn = duckdb.connect(str(path), read_only=True)
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\n", encoding="utf-8")
    (tmp_path / "transform").mkdir()
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA gold")
    conn.execute("CREATE TABLE gold.customers (id INTEGER)")
    conn.execute("INSERT INTO gold.customers VALUES (1), (2)")
    conn.close()
    return tmp_path


@pytest.fixture
def holder(project):
    """Another process with the warehouse open and a row only in its WAL."""
    script = textwrap.dedent("""
        import duckdb, sys
        conn = duckdb.connect(sys.argv[1])
        conn.execute("INSERT INTO gold.customers VALUES (3)")
        print("ready", flush=True)
        sys.stdin.read()
    """)
    proc = subprocess.Popen(
        [sys.executable, "-c", script, str(project / "warehouse.duckdb")],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    assert proc.stdout.readline().strip() == "ready"
    yield proc
    proc.stdin.close()
    proc.wait(timeout=20)


def test_backup_beside_another_writer_is_refused(project, holder):
    with pytest.raises(WarehouseLockedError, match="in use by another process"):
        create_backup(project, project / "warehouse.duckdb")
    assert list_backups(project) == []
    assert not (project / "_backups").exists(), "an empty folder would look like a backup"


def test_cli_backup_beside_another_writer_exits_1(project, holder):
    result = CliRunner().invoke(cli_app, ["backup", "-p", str(project)])
    assert result.exit_code == 1
    assert "Backup failed" in result.output
    assert "in use by another process" in result.output.replace("\n", " ")
    assert "verified" not in result.output
    assert list_backups(project) == []


def test_restore_beside_another_process_is_refused(project, holder):
    other = project / "other.duckdb"
    duckdb.connect(str(other)).close()
    before = (project / "warehouse.duckdb").stat().st_ino
    with pytest.raises(BackupError, match="in use by another process"):
        restore_backup(project, project / "warehouse.duckdb", other, verify=False)
    assert (project / "warehouse.duckdb").stat().st_ino == before


def test_restore_over_a_damaged_warehouse_still_works(project):
    entry = create_backup(project, project / "warehouse.duckdb")
    (project / "warehouse.duckdb").write_bytes(b"garbage")
    restore_backup(project, project / "warehouse.duckdb", Path(entry["path"]))
    assert _rows(project / "warehouse.duckdb") == 2


# ---------------------------------------------------------------------------
# Row counts
# ---------------------------------------------------------------------------


def test_row_counts_are_recorded_and_checked(project):
    entry = create_backup(project, project / "warehouse.duckdb")
    assert entry["row_counts"] == {"gold.customers": 2}
    assert verify_backup(Path(entry["path"]))["rows_match"] is True

    # A copy that lost rows but whose checksum was recorded as it is.
    path = Path(entry["path"])
    conn = duckdb.connect(str(path))
    conn.execute("DELETE FROM gold.customers WHERE id = 2")
    conn.close()
    manifest = project / "_backups" / "manifest.json"
    entries = json.loads(manifest.read_text(encoding="utf-8"))
    entries[0]["sha256"] = backup_mod._compute_sha256(path)
    manifest.write_text(json.dumps(entries), encoding="utf-8")

    result = verify_backup(path)
    assert result["valid"] is False
    assert "gold.customers has 1 rows, expected 2" in result["error"]
    with pytest.raises(BackupError, match="expected 2"):
        restore_backup(project, project / "warehouse.duckdb", path)
    assert _rows(project / "warehouse.duckdb") == 2


def test_a_copy_that_lost_rows_is_not_called_verified(project, monkeypatch):
    def stale_copy(src, dst):
        conn = duckdb.connect(str(dst))
        conn.execute("CREATE SCHEMA gold; CREATE TABLE gold.customers (id INTEGER); INSERT INTO gold.customers VALUES (1)")
        conn.close()
        return True

    monkeypatch.setattr(backup_mod, "_copy_file", stale_copy)
    with pytest.raises(BackupError, match="has 1 rows, expected 2"):
        create_backup(project, project / "warehouse.duckdb")
    assert list_backups(project) == []
    assert not list(project.glob("_backups/*"))


def test_backup_from_before_row_counts_still_verifies_and_restores(project):
    entry = create_backup(project, project / "warehouse.duckdb")
    manifest = project / "_backups" / "manifest.json"
    entries = json.loads(manifest.read_text(encoding="utf-8"))
    del entries[0]["row_counts"]
    manifest.write_text(json.dumps(entries), encoding="utf-8")

    result = verify_backup(Path(entry["path"]))
    assert result["valid"] is True
    assert result["rows_match"] is None
    restore_backup(project, project / "warehouse.duckdb", Path(entry["path"]))


# ---------------------------------------------------------------------------
# In the process that has the warehouse open
# ---------------------------------------------------------------------------


def test_rows_still_in_the_wal_are_in_the_backup(project):
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        conn.execute("INSERT INTO gold.customers VALUES (3)")
        entry = create_backup(project, project / "warehouse.duckdb", conn=conn.cursor())
    finally:
        conn.close()
    assert _rows(entry["path"]) == 3


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX advisory locks")
def test_backup_does_not_release_the_warehouse_lock(project):
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        create_backup(project, project / "warehouse.duckdb", conn=conn.cursor())
        other = subprocess.run(
            [sys.executable, "-c", "import duckdb, sys; duckdb.connect(sys.argv[1])",
             str(project / "warehouse.duckdb")],
            capture_output=True, text=True,
        )
        assert other.returncode != 0
        assert "lock" in other.stderr.lower()
    finally:
        conn.close()


def test_backup_is_one_moment_while_others_commit(project):
    """Two tables written together never differ in a backup."""
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    conn.execute("CREATE TABLE gold.a AS SELECT 0 AS i")
    conn.execute("CREATE TABLE gold.b AS SELECT 0 AS i")
    stop = threading.Event()
    commits = []

    def write() -> None:
        cur = conn.cursor()
        while not stop.is_set():
            cur.execute("BEGIN")
            cur.execute("INSERT INTO gold.a SELECT range FROM range(5000)")
            cur.execute("INSERT INTO gold.b SELECT range FROM range(5000)")
            cur.execute("COMMIT")
            commits.append(1)
            time.sleep(0.005)

    writer = threading.Thread(target=write)
    writer.start()
    try:
        for _ in range(3):
            entry = create_backup(project, project / "warehouse.duckdb", conn=conn.cursor())
            copy = duckdb.connect(entry["path"], read_only=True)
            a, b = (copy.execute(f"SELECT COUNT(*), SUM(i) FROM gold.{t}").fetchone() for t in "ab")
            copy.close()
            assert a == b
            assert entry["row_counts"]["gold.a"] == a[0]
    finally:
        stop.set()
        writer.join()
        conn.close()
    assert commits


def test_backup_gives_up_while_a_transaction_stays_open(project, monkeypatch):
    monkeypatch.setattr(backup_mod, "_CHECKPOINT_WAIT_S", 0.3)
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    busy = conn.cursor()
    busy.execute("BEGIN")
    busy.execute("CREATE TABLE gold.half_built (i INTEGER)")
    try:
        with pytest.raises(BackupError, match="No backup was made"):
            create_backup(project, project / "warehouse.duckdb", conn=conn.cursor())
        busy.execute("COMMIT")
        assert list_backups(project) == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


@pytest.fixture
def client(project):
    import havn.server.app as server_app
    from havn.server.deps import reset_shared_conn

    reset_shared_conn()
    server_app.PROJECT_DIR = project
    server_app.AUTH_ENABLED = False
    yield TestClient(server_app.app)
    reset_shared_conn()


def test_api_backup_has_every_committed_row(client, project):
    from havn.server.deps import _get_shared_conn

    _get_shared_conn().cursor().execute("INSERT INTO gold.customers VALUES (3)")
    resp = client.post("/api/backup", json={"note": "n"})
    assert resp.status_code == 200, resp.text
    entry = resp.json()
    assert entry["verified"] is True
    assert entry["tables_counted"] > 0
    assert "row_counts" not in entry
    assert _rows(entry["path"]) == 3
    [listed] = client.get("/api/backups").json()
    assert "row_counts" not in listed


def test_api_backup_refuses_another_warehouse(client, project):
    resp = client.post("/api/backup", json={"db_path": str(project / "prod.duckdb")})
    assert resp.status_code == 409
    assert list_backups(project) == []


# ---------------------------------------------------------------------------
# A real `havn serve` beside the command
# ---------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _post(base: str, path: str, body: dict, token: str | None = None) -> dict:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=30) as resp:
        return json.loads(resp.read())


@pytest.fixture
def serve(project):
    procs = []

    def start(*flags: str) -> str:
        port = _free_port()
        log = open(project / "serve.log", "w")  # noqa: SIM115 - closed with the process
        proc = subprocess.Popen(
            [sys.executable, "-c", "from havn.cli import app; app()", "serve", "--port", str(port), "-p", str(project), *flags],
            env=_env(), stdout=log, stderr=subprocess.STDOUT, cwd=project,
        )
        procs.append((proc, log))
        base = f"http://127.0.0.1:{port}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(300):
            try:
                opener.open(base + "/api/health", timeout=2).read()
                return base
            except (urllib.error.URLError, OSError):
                assert proc.poll() is None, (project / "serve.log").read_text()
                time.sleep(0.1)
        raise AssertionError((project / "serve.log").read_text())

    yield start
    for proc, log in procs:
        proc.terminate()
        proc.wait(timeout=30)
        log.close()


def _cli_backup(project: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", "from havn.cli import app; app()", "backup", "-p", str(project), *args],
        env=_env(**env), capture_output=True, text=True, timeout=120,
    )


def _add_row_through_server(project: Path, base: str, token: str | None = None) -> None:
    (project / "ingest").mkdir(exist_ok=True)
    (project / "ingest" / "add.py").write_text("db.execute('INSERT INTO gold.customers VALUES (3)')\n", encoding="utf-8")
    result = _post(base, "/api/run", {"script_path": "ingest/add.py"}, token)
    assert result.get("status") == "success", result


def test_cli_has_the_running_server_take_the_backup(project, serve):
    base = serve()
    _add_row_through_server(project, base)

    out = _cli_backup(project)
    assert out.returncode == 0, out.stdout + out.stderr
    [entry] = list_backups(project)
    assert entry["verified"] is True
    assert _rows(entry["path"]) == 3

    target = project / "elsewhere" / "nightly.duckdb"
    out = _cli_backup(project, "--output", str(target))
    assert out.returncode == 0, out.stdout + out.stderr
    assert _rows(target) == 3
    assert verify_backup(target, project_dir=project)["rows_match"] is True


def test_cli_backup_of_a_server_with_auth_needs_its_key_or_a_token(project, serve):
    base = serve("--auth")
    token = _post(base, "/api/auth/setup", {"username": "admin", "password": "long-enough-1"})["token"]
    _add_row_through_server(project, base, token)

    # The user who started the server.
    assert _cli_backup(project).returncode == 0
    assert len(list_backups(project)) == 1

    # Somebody who cannot read the key.
    (project / ".havn" / "serve.key").unlink()
    out = _cli_backup(project)
    assert out.returncode == 1
    assert "HAVN_TOKEN" in out.stdout
    assert len(list_backups(project)) == 1

    out = _cli_backup(project, HAVN_TOKEN="wrong")
    assert out.returncode == 1

    out = _cli_backup(project, HAVN_TOKEN=token)
    assert out.returncode == 0, out.stdout + out.stderr
    assert [_rows(entry["path"]) for entry in list_backups(project)] == [3, 3]

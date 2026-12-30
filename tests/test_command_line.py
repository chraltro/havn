"""Commands that a running server carries out, and the key they sign in with."""

from __future__ import annotations

import json
import os
import re
import socket
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from havn.cli import app as cli_app
from havn.engine import server_key
from tests.people import forget

PASSWORD = "langt-passord-1"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\n", encoding="utf-8")
    for name, sql in (("a", "SELECT 1 AS id, 'x' AS name"), ("b", "SELECT id FROM silver.a")):
        path = tmp_path / "transform" / "silver" / f"{name}.sql"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"@config materialized=table, schema=silver\n@assert row_count > 0\n\n{sql}\n", encoding="utf-8")
    return tmp_path


def havn(project, *args):
    return CliRunner().invoke(cli_app, [*args, "-p", str(project)])


@pytest.fixture
def serve(project):
    """A real ``havn serve`` for the project."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if k != "HAVN_TOKEN"}
    env.pop("HAVN_SETUP_CODE", None)
    log = open(project / "serve.log", "w")  # noqa: SIM115 - closed with the process
    proc = subprocess.Popen(
        [sys.executable, "-c", "from havn.cli import app; app()", "serve", "--port", str(port), "-p", str(project)],
        env=env, stdout=log, stderr=subprocess.STDOUT, cwd=project,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(300):
        try:
            call(base, "GET", "/api/health")
            break
        except OSError:
            assert proc.poll() is None, (project / "serve.log").read_text()
            time.sleep(0.1)
    yield base
    proc.terminate()
    proc.wait(timeout=30)
    log.close()


def call(base, method, path, body=None, **headers):
    request = urllib.request.Request(
        base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json", **{k.replace("_", "-"): v for k, v in headers.items()}},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=30) as answer:
        return answer.read().decode()


def steady(text):
    """Without what differs from one run to the next: times and durations."""
    return re.sub(r"[ │]+", " ", re.sub(r"\d+(\.\d+)?m?s\b|\d\d:\d\d(:\d\d)?|just now|\d+[smh] ago|\d+\.\d+h|\([\d.]+\s+[KMG]B\)", "T", text))


COMMANDS = (
    ("status",), ("check",), ("validate",), ("impact", "silver.a"), ("lineage", "silver.b", "--json"), ("jobs", "list"),
    ("assertions",), ("freshness",), ("profile",), ("mask", "list"),
    ("transform", "silver.b", "--force"), ("transform", "nothing.here"), ("impact", "nothing.here"),
)


def test_a_command_says_the_same_with_and_without_the_server(project, monkeypatch, request):
    monkeypatch.delenv("HAVN_TOKEN", raising=False)
    monkeypatch.setenv("COLUMNS", "120")
    assert havn(project, "transform").exit_code == 0
    without = {c: havn(project, *c) for c in COMMANDS}
    assert without[("transform", "silver.b", "--force")].exit_code == 0
    assert without[("transform", "nothing.here")].exit_code == 1

    # The commands above ran in this process, which still has the Rewind log open.
    from havn.engine import snapshots

    while snapshots._meta_conns:
        snapshots._meta_conns.popitem()[1].close()
    base = request.getfixturevalue("serve")
    for command in COMMANDS:
        now, before = havn(project, *command), without[command]
        assert now.exit_code == before.exit_code, now.output
        assert set(steady(now.output).split()) ^ set(steady(before.output).split()) <= {"(parallel):", "(sequential):"}, command
    # A command that already asked the server needs no token of its own either.
    assert "silver" in havn(project, "tables").output
    assert "just now" in havn(project, "history").output or "silver.b" in havn(project, "history").output

    # Nobody gets in with less than the key itself.
    key = server_key.read(project)
    body = {"command": "project.status", "params": {}}
    ran = call(base, "POST", "/api/command-line", body, Authorization=f"Bearer {key}")
    assert json.loads(ran.splitlines()[-1]) == {"exit": 0}

    def refused(status, sent=body, **headers):
        with pytest.raises(urllib.error.HTTPError) as e:
            call(base, "POST", "/api/command-line", sent, **headers)
        assert e.value.code in status

    closed = (401, 403)
    refused(closed)
    refused(closed, Authorization=f"Bearer {key[:-1]}")
    refused(closed, Authorization=f"Bearer {server_key.PREFIX}")
    refused(closed, Authorization=f"Bearer {key}", X_Forwarded_For="10.0.0.7")
    refused(closed, Authorization=f"Bearer {key}", Forwarded="for=10.0.0.7")
    refused((403,), Authorization=f"Bearer {key}", X_Havn_Agent="1")
    refused((404,), {"command": "project.clear", "params": {}}, Authorization=f"Bearer {key}")
    assert key not in (project / "serve.log").read_text()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_the_key_is_for_one_user_and_one_server(tmp_path):
    folder = tmp_path / ".havn"
    folder.mkdir()
    other = tmp_path / "somebody-elses"
    other.write_text("")
    (folder / server_key.FILE).symlink_to(other)
    old = os.umask(0)
    try:
        assert server_key.create(tmp_path)
    finally:
        os.umask(old)
    path = folder / server_key.FILE
    assert other.read_text() == "" and not path.is_symlink()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    first = server_key.read(tmp_path)
    assert server_key.accepts(first, "127.0.0.1", "127.0.0.1", {})
    assert server_key.accepts(first, "192.168.1.5", "192.168.1.5", {})
    assert not server_key.accepts(first, "192.168.1.7", "192.168.1.5", {})
    assert not server_key.accepts(first, None, None, {})
    assert not server_key.accepts("", "127.0.0.1", "127.0.0.1", {})

    assert server_key.create(tmp_path) and server_key.read(tmp_path) != first
    assert not server_key.accepts(first, "127.0.0.1", "127.0.0.1", {})
    server_key.drop(tmp_path)
    assert server_key.read(tmp_path) == "" and not server_key.accepts("", "127.0.0.1", "127.0.0.1", {})


def test_a_key_that_others_could_read_is_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(server_key, "_keep_private", lambda path: False)
    assert not server_key.create(tmp_path)
    assert not (tmp_path / ".havn" / server_key.FILE).exists() and server_key._expected is None


@pytest.fixture
def client(project, monkeypatch):
    import havn.server.app as server_app
    from havn.server import deps

    monkeypatch.setattr(server_app, "PROJECT_DIR", project)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
    monkeypatch.setattr(server_app, "ACTIVE_ENV", None)
    deps.reset_shared_conn()
    deps.clear_config_cache()
    forget()
    with TestClient(server_app.app, client=("127.0.0.1", 50000)) as c:
        token = c.post("/api/auth/setup", json={"username": "kari", "password": PASSWORD}).json()["token"]
        c.headers["Authorization"] = f"Bearer {token}"
        yield c
    server_key.drop(project)
    deps.reset_shared_conn()


def test_the_key_cannot_be_read_through_the_server(client, project):
    assert server_key.create(project)
    editor = {"username": "ola", "password": PASSWORD, "role": "editor", "no_python": True}
    assert client.post("/api/users", json=editor).status_code == 200
    ola = client.post("/api/auth/login", json={"username": "ola", "password": PASSWORD}).json()["token"]
    for headers in ({}, {"Authorization": f"Bearer {ola}"}):
        assert client.get("/api/files/.havn/serve.key", headers=headers).status_code in (400, 403, 404)
        for sql in ("SELECT * FROM read_text('.havn/serve.key')", "SELECT * FROM read_csv('.havn/serve.key')"):
            assert client.post("/api/query", json={"sql": sql}, headers=headers).status_code in (400, 403)
    model = "@config materialized=table, schema=silver\n\nSELECT * FROM read_text('.havn/serve.key')\n"
    saved = client.put("/api/files/transform/silver/k.sql", json={"content": model}, headers={"Authorization": f"Bearer {ola}"})
    assert saved.status_code == 403


def test_a_run_in_progress_keeps_a_writing_command_out(client, project):
    from havn.engine.run_gate import gate_for
    from havn.server.deps import get_project_dir

    server_key.create(project)
    headers = {"Authorization": f"Bearer {server_key.read(project)}"}
    ticket = gate_for(get_project_dir()).try_exclusive("pipeline")
    try:
        body = {"command": "pipeline.transform", "params": {}}
        busy = client.post("/api/command-line", json=body, headers=headers)
        assert busy.status_code == 409 and "pipeline" in busy.json()["detail"]
        reads = client.post("/api/command-line", json={"command": "pipeline.ls", "params": {}}, headers=headers)
        assert "silver.a" in reads.text
    finally:
        ticket.release()
    entries = client.get("/api/audit").json()
    assert not [e for e in entries if e["action"] == "command_line"]
    client.post("/api/command-line", json=body, headers=headers)
    assert [e["user"] for e in client.get("/api/audit").json() if e["action"] == "command_line"] == ["command line"]

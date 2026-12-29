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
    """A real ``havn serve --auth`` for the project, with one administrator."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {k: v for k, v in os.environ.items() if k != "HAVN_TOKEN"}
    env.pop("HAVN_SETUP_CODE", None)
    log = open(project / "serve.log", "w")  # noqa: SIM115 - closed with the process
    proc = subprocess.Popen(
        [sys.executable, "-c", "from havn.cli import app; app()", "serve", "--auth", "--port", str(port), "-p", str(project)],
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
    ("assertions",), ("freshness",), ("profile",), ("rls", "list"), ("mask", "list"), ("users", "list"),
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
        assert e.value.code == status

    refused(401)
    refused(401, Authorization=f"Bearer {key[:-1]}")
    refused(401, Authorization=f"Bearer {server_key.PREFIX}")
    refused(401, Authorization=f"Bearer {key}", X_Forwarded_For="10.0.0.7")
    refused(401, Authorization=f"Bearer {key}", Forwarded="for=10.0.0.7")
    refused(403, Authorization=f"Bearer {key}", X_Havn_Agent="1")
    refused(404, {"command": "admin.users_create", "params": {}}, Authorization=f"Bearer {key}")
    refused(404, {"command": "project.clear", "params": {}}, Authorization=f"Bearer {key}")
    # Nor does an administrator's own session: a command is held to no mask.
    admin = json.loads(call(base, "POST", "/api/auth/setup", {"username": "kari", "password": PASSWORD}))["token"]
    refused(403, Authorization=f"Bearer {admin}")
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
    deps._clear_config_cache()
    deps._login_attempts.clear()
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
    from havn.server.deps import _get_project_dir

    server_key.create(project)
    headers = {"Authorization": f"Bearer {server_key.read(project)}"}
    ticket = gate_for(_get_project_dir()).try_exclusive("pipeline")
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


# --- Tokens people make themselves ---


def test_a_token_is_made_used_and_withdrawn(client):
    def make(**changes):
        return client.post("/api/auth/tokens", json={"name": "nightly script", "days": 30, "password": PASSWORD, **changes})

    assert make(password="wrong").status_code == 403
    assert make(name="  ").status_code == 400
    assert make(days=366).status_code == 422
    made = make().json()
    assert made["token"].startswith("havn_token_")
    assert make().status_code == 400  # the name is taken
    listed = client.get("/api/auth/tokens").json()
    assert [t["name"] for t in listed] == ["nightly script"] and made["token"] not in json.dumps(listed)
    assert made["token"] not in json.dumps(client.get("/api/audit").json())

    program = {"Authorization": f"Bearer {made['token']}"}
    assert client.get("/api/auth/me", headers=program).json()["username"] == "kari"
    # Without the password a token makes no other.
    assert client.post("/api/auth/tokens", json={"name": "more", "password": "guess"}, headers=program).status_code == 403

    from havn.server import deps

    deps._login_attempts.clear()
    assert client.post("/api/users", json={"username": "ola", "password": PASSWORD, "role": "admin"}).status_code == 200
    ola = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"username": "ola", "password": PASSWORD}).json()["token"]}
    assert client.get("/api/auth/tokens", headers=ola).json() == []
    assert client.delete(f"/api/auth/tokens/{made['id']}", headers=ola).status_code == 404

    assert client.delete(f"/api/auth/tokens/{made['id']}").status_code == 200
    assert client.get("/api/auth/me", headers=program).status_code == 401


def test_people_change_their_own_password(client):
    from havn.server import deps

    change = lambda password, new, **more: client.put("/api/auth/password", json={"password": password, "new": new}, **more)  # noqa: E731
    made = client.post("/api/auth/tokens", json={"name": "a", "password": PASSWORD}).json()
    other = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"username": "kari", "password": PASSWORD}).json()["token"]}
    program = {"Authorization": f"Bearer {made['token']}"}
    # A token alone, or a session somebody else got hold of, is not enough.
    assert change("guess", "et-annet-passord").status_code == 403
    assert change("guess", "et-annet-passord", headers=program).status_code == 403
    assert change(PASSWORD, "kort").status_code == 422
    deps._login_attempts.clear()
    assert change(PASSWORD, "et-annet-passord").status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    assert client.get("/api/auth/me", headers=other).status_code == 401
    assert client.get("/api/auth/me", headers=program).status_code == 401
    assert client.post("/api/auth/login", json={"username": "kari", "password": PASSWORD}).status_code == 401
    log = json.dumps(client.get("/api/audit").json())
    assert "password=changed" in log and "et-annet-passord" not in log and PASSWORD not in log
    deps._login_attempts.clear()
    guesses = [change("guess", "yet another one").status_code for _ in range(30)]
    assert guesses[0] == 403 and guesses[-1] == 429
    deps._login_attempts.clear()


def test_a_new_password_ends_the_tokens_and_guessing_is_limited(client):
    made = client.post("/api/auth/tokens", json={"name": "a", "password": PASSWORD}).json()
    assert client.put("/api/users/kari", json={"password": "et-annet-passord"}).status_code == 200
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {made['token']}"}).status_code == 401
    codes = [client.post("/api/auth/tokens", json={"name": "b", "password": "guess"}).status_code for _ in range(12)]
    assert codes[0] == 403 and codes[-1] == 429


def git(project, *args):
    who = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
    done = subprocess.run(["git", *who, *args], cwd=project, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_a_branch_beside_a_server_builds_apart(project, monkeypatch, request):
    monkeypatch.delenv("HAVN_TOKEN", raising=False)
    monkeypatch.setenv("COLUMNS", "200")
    (project / ".gitignore").write_text(".havn/\n*.duckdb*\n*.log\n", encoding="utf-8")
    git(project, "init", "-q", "-b", "main")
    git(project, "add", ".")
    git(project, "commit", "-q", "-m", "first")
    assert havn(project, "transform").exit_code == 0
    from havn.engine import snapshots

    while snapshots._meta_conns:
        snapshots._meta_conns.popitem()[1].close()
    request.getfixturevalue("serve")
    git(project, "checkout", "-q", "-b", "mine")
    model = project / "transform" / "silver" / "a.sql"
    model.write_text(model.read_text().replace("1 AS id", "2 AS id"), encoding="utf-8")

    def everybody_reads():
        return re.search(r"│ +(\d) +│", havn(project, "query", "SELECT id FROM silver.b").output)[1]

    for command in (("branch", "build"), ("branch", "build", "--defer-snapshot", "--force"), ("transform", "--force")):
        done = havn(project, *command)
        assert done.exit_code == 0, done.output
        assert "mine" in done.output
        assert everybody_reads() == "1", command
    assert "2 of 2 model(s) built" in havn(project, "branch", "status").output
    assert "changed" in havn(project, "branch", "diff").output

    # A model that is only on the branch is read from the branch's tables, and said to be.
    (project / "transform" / "silver" / "c.sql").write_text("@config materialized=table, schema=silver\n\nSELECT id + 40 AS id FROM silver.b\n", encoding="utf-8")
    refused = havn(project, "query", "SELECT id FROM silver.c")
    assert refused.exit_code == 1 and "not built yet" in refused.output
    assert havn(project, "transform", "--force").exit_code == 0
    read = havn(project, "query", "SELECT id FROM silver.c", "--csv")
    assert read.exit_code == 0 and read.stdout.split() == ["id", "42"], read.output
    assert "tables of branch mine" in read.stderr

    said = havn(project, "transform", "--force", "--shared")
    assert said.exit_code == 0 and "every other branch use too" in said.output
    assert everybody_reads() == "2"

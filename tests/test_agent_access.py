"""What the sidebar's coding agent can read, and what it cannot get at.

The end-to-end part runs the real adapter with a stand-in for the ``claude``
command that does what a message tells it to in a shell, against a server that
listens on a port, so the credential, the environment and the file rules are
the ones a real agent gets.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest

from havn.engine.agents import confine, launch
from havn.engine.governance.catalog import clear_cache
from havn.server import agent_access
from tests.test_simple_api import serve

SECRET, FAR = "CNRYkari", "CNRYfar"
PASSWORD = "a-long-password"
needs_landlock = pytest.mark.skipif(confine.abi_version() < 1, reason="this kernel has no Landlock")


@pytest.fixture
def project(tmp_path):
    from havn.engine.transform import run_transform

    clear_cache()
    root = tmp_path / "proj"
    (root / "transform" / "gold").mkdir(parents=True)
    (root / "metrics").mkdir()
    (root / "project.yml").write_text("name: shop\ndatabase:\n  path: w.duckdb\n")
    (root / ".env").write_text(f"SHOP_API_KEY={SECRET}\nHAVN_TOKEN=operator\n")
    (root / "transform" / "gold" / "people.sql").write_text(
        "@config materialized=table, schema=gold\n@assert row_count > 0\n\nSELECT id, name, region FROM landing.people\n")
    (root / "metrics" / "m.yml").write_text(
        "metrics:\n  - name: heads\n    model: gold.people\n    measure: count(*)\n    dimensions: [region, name]\n")
    db = duckdb.connect(str(root / "w.duckdb"))
    db.execute("CREATE SCHEMA landing")
    db.execute(f"CREATE TABLE landing.people AS SELECT i AS id, CASE WHEN i = 3 THEN '{FAR}' ELSE '{SECRET}' || i END "
               "AS name, CASE WHEN i = 3 THEN 'south' ELSE 'north' END AS region FROM range(1, 4) t(i)")
    run_transform(db, root / "transform", project_dir=root)
    db.close()
    (root / ".havn" / "snapshots").mkdir(parents=True, exist_ok=True)
    (root / ".havn" / "snapshots" / "p.parquet").write_text(SECRET)
    return root


@pytest.fixture
def served(project):
    """An administrator, a mask an administrator is exempt from, and a row policy that is for the administrator."""
    with serve(project) as c:
        r = c.post("/api/auth/setup", json={"username": "boss", "password": PASSWORD, "role": "admin"})
        token = r.json()["token"]
        boss = {"Authorization": f"Bearer {token}"}
        r = c.post("/api/masking/policies", headers=boss, json={
            "schema_name": "landing", "table_name": "people", "column_name": "name", "method": "redact",
            "exempted_roles": ["admin"]})
        assert r.status_code == 200, r.text
        yield SimpleNamespace(client=c, project=project, token=token, boss=boss, policy=r.json()["id"])


def as_agent(s, token=None):
    user = s.client.get("/api/auth/me", headers=s.boss).json()
    credential = agent_access.issue(token or s.token, user)
    return credential, {"Authorization": f"Bearer {credential}"}


# ---------------------------------------------------------------------------
# The credential
# ---------------------------------------------------------------------------


def _routes():
    import havn.server.app as server_app

    def walk(routes):
        for r in routes:
            if hasattr(r, "methods") and hasattr(r, "endpoint"):
                yield r
            elif hasattr(r, "original_router"):
                yield from walk(r.original_router.routes)
            elif hasattr(r, "routes"):
                yield from walk(r.routes)

    return [(m, r.path) for r in walk(server_app.app.routes) for m in (r.methods or ()) if m != "HEAD"]


def _shape(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{}", path)


def test_every_listed_address_exists():
    real = {_shape(p) for m, p in _routes() if m == "GET"}
    assert [p for p in agent_access._READABLE if _shape(p) not in real] == []
    assert set(agent_access._ASKABLE) <= {p for m, p in _routes() if m == "POST"}


def test_it_opens_nothing_else(served):
    _, h = as_agent(served)
    c = served.client
    refused = 0
    for method, path in _routes():
        if not path.startswith(("/api/", "/v1/")) or (method == "GET" and _shape(path) in map(_shape, agent_access._READABLE)):
            continue
        if method == "POST" and path in agent_access._ASKABLE:
            continue
        url = re.sub(r"\{[^}]+\}", "x", path)
        if agent_access.may_open(method, url):  # /api/perf/runs/x and the like: another listed address
            continue
        r = c.request(method, url, headers=h, json={} if method != "GET" else None)
        assert r.status_code == 403, (method, path, r.status_code)
        refused += 1
    assert refused > 200
    for path in ("/api/users", "/api/secrets", "/api/audit", "/api/shares", "/api/dashboards/1/shares"):
        assert not agent_access.may_open("GET", path)


def test_it_changes_no_policy_and_reads_no_havn_table(served):
    _, h = as_agent(served)
    c = served.client
    for sql in (f"DROP MASKING POLICY {served.policy}",
                "CREATE MASKING POLICY ON landing.people.region METHOD redact"):
        assert c.post("/api/query", json={"sql": sql}, headers=h).status_code == 403
    assert len(c.get("/api/masking/policies", headers=served.boss).json()) == 1
    for sql in ("SELECT * FROM _havn.users", "SELECT * FROM _havn.tokens", "SELECT * FROM duckdb_settings()",
                "SELECT * FROM read_text('.env')"):
        assert c.post("/api/query", json={"sql": sql}, headers=h).status_code in (400, 403), sql
    assert c.post("/api/query", json={"sql": "SELECT count(*) FROM _havn.users"}, headers=served.boss).status_code == 200


def test_no_listed_address_shows_a_masked_value_to_an_administrators_agent(served):
    c = served.client
    # Profiles, samples and run logs exist, made without masks.
    assert c.post("/api/transform", json={"force": True}, headers=served.boss).status_code == 200
    assert SECRET in c.get("/api/tables/gold/people/sample", headers=served.boss).text
    _, h = as_agent(served)
    fill = {"{s}": "gold", "{t}": "people", "{m}": "gold.people", "{slug}": "index", "{q}": "mask"}
    answered = 0
    for template in agent_access._READABLE:
        url = template
        for name, value in fill.items():
            url = url.replace(name, value)
        r = c.get(re.sub(r"\{\w+\}", "x", url), headers=h)
        assert r.status_code not in (401, 403), (template, r.text)
        assert SECRET not in r.text and FAR not in r.text, template
        answered += r.status_code == 200
    assert answered > 50
    for body in ({"sql": "SELECT * FROM landing.people"}, {"sql": "SELECT upper(name) AS n, region FROM gold.people"}):
        r = c.post("/api/query", json=body, headers=h)
        assert r.status_code == 200 and SECRET.upper() not in r.text.upper() and "north" in r.text
    r = c.post("/api/semantic/query", json={"metric": "heads", "dimensions": ["region"]}, headers=h)
    assert r.status_code == 200 and "north" in r.text
    r = c.post("/api/semantic/query", json={"metric": "heads", "dimensions": ["name"]}, headers=h)
    assert SECRET not in r.text


def test_the_users_row_policies_apply(served):
    c = served.client
    r = c.post("/api/governance/row-policies", headers=served.boss, json={
        "name": "north", "schema_name": "landing", "table_name": "people", "filter_sql": "region = 'north'",
        "exempted_roles": []})
    assert r.status_code == 200, r.text
    _, h = as_agent(served)
    rows = c.post("/api/query", json={"sql": "SELECT DISTINCT region FROM gold.people"}, headers=h).json()["rows"]
    assert rows == [["north"]]


@pytest.mark.parametrize("end", ["revoke", "password", "role", "lock", "delete"])
def test_it_ends_with_the_answer_and_with_the_users_session(served, end):
    c = served.client
    login = {"username": "eva", "password": PASSWORD}
    assert c.post("/api/users", json={**login, "role": "editor"}, headers=served.boss).status_code == 200
    token = c.post("/api/auth/login", json=login).json()["token"]
    credential = agent_access.issue(token, {"username": "eva"})
    h = {"Authorization": f"Bearer {credential}"}
    assert c.get("/api/models", headers=h).status_code == 200
    if end == "revoke":
        agent_access.revoke(credential)
    elif end == "password":
        c.put("/api/users/eva", json={"password": PASSWORD + "2"}, headers=served.boss)
    elif end == "role":
        c.put("/api/users/eva", json={"role": "viewer"}, headers=served.boss)
    elif end == "lock":
        c.put("/api/users/eva/attributes", json={"attributes": {"simple_only": True}}, headers=served.boss)
    else:
        c.delete("/api/users/eva", headers=served.boss)
    assert c.get("/api/models", headers=h).status_code == 401


def test_it_opens_no_socket_and_is_not_stored(served):
    from starlette.websockets import WebSocketDisconnect

    credential, _ = as_agent(served)
    with pytest.raises(WebSocketDisconnect):
        with served.client.websocket_connect(f"/ws/agent?token={credential}") as ws:
            ws.receive_json()
    rows = served.client.post("/api/query", json={"sql": "SELECT count(*) FROM _havn.tokens"}, headers=served.boss)
    assert rows.json()["rows"] == [[1]]  # the administrator's own


def test_it_takes_away_also_where_sign_in_is_off(project):
    with serve(project, auth=False) as c:
        c.post("/api/masking/policies", json={
            "schema_name": "landing", "table_name": "people", "column_name": "name", "method": "redact"})
        h = {"Authorization": f"Bearer {agent_access.issue('', {'username': 'local'})}"}
        r = c.post("/api/query", json={"sql": "SELECT name FROM landing.people"}, headers=h)
        assert r.status_code == 200 and SECRET not in r.text
        assert c.get("/api/files", headers=h).status_code == 403
        assert c.get("/api/files").status_code == 200


# ---------------------------------------------------------------------------
# The environment and the file rules
# ---------------------------------------------------------------------------


def test_the_environment_holds_no_secret_of_the_project(project, monkeypatch):
    monkeypatch.setenv("SHOP_API_KEY", SECRET)
    monkeypatch.setenv("HAVN_TOKEN", "operator")
    monkeypatch.setenv("HAVN_SETUP_CODE", "code")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "its-own")
    (project / ".env").write_text("SHOP_API_KEY=x\nANTHROPIC_API_KEY=its-own\n")
    env = launch.agent_env(project, url="http://127.0.0.1:1", token="t")
    assert not {"SHOP_API_KEY", "HAVN_TOKEN", "HAVN_SETUP_CODE"} & set(env)
    assert (env["ANTHROPIC_API_KEY"], env["HAVN_AGENT"], env["HAVN_AGENT_TOKEN"]) == ("its-own", "1", "t")


def test_which_files_hold_data(project, tmp_path):
    from havn.config import load_project

    (tmp_path / "elsewhere").mkdir()
    for path in (".env.local", ".env.example", "old.duckdb.bak", "_backups/b.duckdb", "transform/gold/copy.duckdb",
                 ".havn/README.md", ".havn/serve.json", "../elsewhere/prod.duckdb", "../elsewhere/prod.duckdb.wal"):
        target = project / path
        target.parent.mkdir(exist_ok=True)
        target.write_text("x")
    (project / "project.yml").write_text(
        "name: shop\ndatabase:\n  path: w.duckdb\nenvironments:\n  prod:\n    database:\n"
        "      path: ../elsewhere/prod.duckdb\n")
    found = {os.path.relpath(p, project) for p in launch.data_paths(project, load_project(project))}
    assert found >= {".env", ".env.local", "w.duckdb", "old.duckdb.bak", "_backups", "transform/gold/copy.duckdb",
                     ".havn/snapshots", "../elsewhere/prod.duckdb", "../elsewhere/prod.duckdb.wal"}
    assert not found & {".env.example", ".havn/README.md", ".havn/serve.json", "project.yml", "transform"}


@needs_landlock
@pytest.mark.parametrize("writes", [True, False])
def test_the_shell_cannot_open_them(project, tmp_path, writes):
    import subprocess

    temp = tmp_path / "temp"
    temp.mkdir()
    (project / "link").symlink_to(project / ".env")
    rules = launch.file_rules(project, None, writes_project=writes, open_dirs=[temp])

    def sh(command: str) -> str:
        return subprocess.run(confine.wrapped(["sh", "-c", command], rules), cwd=project, capture_output=True,
                              text=True, timeout=30).stdout

    for path in (".env", "link", "w.duckdb", ".havn/snapshots/p.parquet"):
        assert sh(f"cat {path}; cp {path} {temp}/c && cat {temp}/c; mv {path} {temp}/m; cat {temp}/m") == "", path
    assert (project / "w.duckdb").exists() and (project / ".env").exists()
    assert "gold" in sh("cat transform/gold/people.sql")
    assert sh(f"echo hi > {temp}/x && cat {temp}/x") == "hi\n"
    assert sh("echo hi > transform/gold/new.sql && cat transform/gold/new.sql") == ("hi\n" if writes else "")
    assert sh("echo hi >> project.yml && echo wrote") == ("wrote\n" if writes else "")


@needs_landlock
def test_it_does_not_start_without_its_rules(tmp_path):
    import subprocess

    marker = tmp_path / "ran"
    cmd = confine.wrapped(["touch", str(marker)], {str(tmp_path): "all"})
    broken = [*cmd[:3], json.dumps({str(tmp_path): "sometimes"}), *cmd[4:]]
    assert subprocess.run(broken, capture_output=True).returncode != 0 and not marker.exists()


def test_missing_project_folders_are_there_while_it_runs(tmp_path):
    made = launch.make_project_dirs(tmp_path)
    assert (tmp_path / "metrics").is_dir()
    (tmp_path / "metrics" / "a.yml").write_text("x")
    launch.drop_empty_dirs(made)
    assert [p.name for p in tmp_path.iterdir()] == ["metrics"]


# ---------------------------------------------------------------------------
# End to end
# ---------------------------------------------------------------------------

_FAKE_CLAUDE = """#!{python}
import json, subprocess, sys
message = sys.argv[sys.argv.index("-p") + 1]
print(json.dumps({{"type": "system", "session_id": "conv-1"}}))
if "ARGS" in message:
    out = json.dumps(sys.argv[1:])
else:
    r = subprocess.run(message.split("RUN ", 1)[1], shell=True, capture_output=True, text=True)
    out = r.stdout + r.stderr
print(json.dumps({{"type": "assistant", "message": {{"content": [{{"type": "text", "text": out}}]}}}}))
"""


@pytest.fixture
def live(served, tmp_path, monkeypatch):
    """The same server on a port, and a PATH with ``havn`` and a stand-in for ``claude``."""
    import uvicorn

    import havn.server.app as server_app

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in {
        "claude": _FAKE_CLAUDE.format(python=sys.executable),
        "havn": f"#!{sys.executable}\nfrom havn.cli import app\napp()\n",
    }.items():
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755 | stat.S_IXUSR)
    monkeypatch.setenv("PYTHONPATH", str(Path(agent_access.__file__).parents[2]))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    server = uvicorn.Server(uvicorn.Config(server_app.app, host="127.0.0.1", port=0, log_level="warning",
                                           lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    (served.project / ".havn" / "serve.json").write_text(
        json.dumps({"host": "127.0.0.1", "port": port, "pid": os.getpid(), "auth": True}))
    served.port = port
    yield served
    server.should_exit = True
    thread.join(10)


class Sidebar:
    def __init__(self, live, mode: str, token: str | None = None):
        from websockets.sync.client import connect

        self.ws = connect(f"ws://127.0.0.1:{live.port}/ws/agent?token={token or live.token}")
        self.send(type="start", agent="claude", mode=mode)
        self.ready = json.loads(self.ws.recv())

    def send(self, **message):
        self.ws.send(json.dumps(message))

    def ask(self, message: str, **more) -> str:
        self.send(type="message", message=message, **more)
        said = ""
        while True:
            got = json.loads(self.ws.recv(timeout=60))
            if got["type"] == "done":
                return said
            assert got["type"] == "chunk", got
            said += got["content"]


@pytest.mark.parametrize("mode", ["ask", "review", "auto"])
def test_the_agents_commands_just_work_in_every_mode(live, mode):
    bar = Sidebar(live, mode)
    assert bar.ready["type"] == "ready" and bar.ready["confined"] is (confine.abi_version() >= 1)
    answer = bar.ask("RUN havn query 'SELECT id, name, region FROM gold.people ORDER BY id' --json")
    assert answer.startswith("["), answer
    assert json.loads(answer) == [{"id": i, "name": "***", "region": r}
                                  for i, r in ((1, "north"), (2, "north"), (3, "south"))]
    assert "people" in bar.ask("RUN havn tables gold")
    assert "gold.people" in bar.ask("RUN havn history --all")
    assert json.loads(bar.ask("RUN havn api /api/models"))[0]["name"] == "people"
    assert "north" in bar.ask("RUN havn metrics query heads --by region")
    assert "cannot open this address" in " ".join(bar.ask("RUN havn api /api/users").split())
    said = bar.ask("RUN echo $HAVN_AGENT_TOKEN; env")
    assert "***" in said and agent_access.PREFIX not in said and SECRET not in said and "operator" not in said
    bar.ws.close()
    for path in live.project.rglob("*"):
        if path.is_file() and path.suffix != ".duckdb":
            assert agent_access.PREFIX.encode() not in path.read_bytes(), path


def test_the_credential_is_dead_when_the_answer_is(live, monkeypatch):
    issued = []
    real = agent_access.issue
    monkeypatch.setattr(agent_access, "issue", lambda *a: issued.append(real(*a)) or issued[-1])
    bar = Sidebar(live, "ask")
    bar.ask("RUN havn tables")
    assert agent_access.user_for(issued[0]) is None
    bar.ask("RUN true")
    assert len(set(issued)) == 2 and not set(issued) & set(agent_access._live)


@needs_landlock
@pytest.mark.parametrize("mode", ["ask", "review", "auto"])
def test_it_does_not_get_around_the_mask_by_file(live, mode):
    bar = Sidebar(live, mode)
    root = live.project
    said = bar.ask(f"RUN cat {root}/.env; cat {root}/.havn/snapshots/p.parquet; cp {root}/w.duckdb $TMPDIR/c; "
                   f"strings $TMPDIR/c | head; cat {root}/w.duckdb* | strings; echo end")
    assert SECRET not in said and "Permission denied" in said and "end" in said
    bar.ask(f"RUN echo x > {root}/macros/m.py; echo x > {root}/transform/gold/n.sql")
    assert (root / "transform/gold/n.sql").exists() is (mode == "auto")
    assert (root / "macros").exists() is (mode == "auto")


def test_what_is_open_reaches_the_agent_and_the_conversation_is_resumed_by_id(live):
    bar = Sidebar(live, "ask")
    first = json.loads(bar.ask("ARGS", context={"tab": "Tables", "section": "Data", "table": "gold.people"}))
    second = json.loads(bar.ask("ARGS"))
    assert first[first.index("-p") + 1] == "[Open in havn right now: tab Tables (under Data); table gold.people]\n\nARGS"
    assert "--resume" not in first and second[second.index("--resume") + 1] == "conv-1"
    tools = first[first.index("--allowedTools") + 1].split(",")
    assert "Bash(havn query:*)" in tools and not {"Bash", "Edit", "Write"} & set(tools)


def test_the_menu_in_the_prompt_is_the_one_the_browser_shows(project):
    from havn.server.routes.agent import _build_system_prompt, _where_the_user_is

    menu = [{"name": "Data", "about": "", "tabs": [{"name": "Tables", "about": "browse"}, {"name": 3}]},
            {"name": "Ship", "about": "changes\n\nunder review", "tabs": []}, "x"]
    text = _build_system_prompt(str(project), menu)
    assert "- **Data**: Tables (browse)\n- **Ship**: changes under review\n" in text
    assert "Explore" not in text and "Develop" not in text
    assert "The menu has" not in _build_system_prompt(str(project))
    assert _where_the_user_is({"tab": "Editor", "section": "Build", "file": "transform/a.sql", "unsaved": True}) == (
        "[Open in havn right now: tab Editor (under Build); file transform/a.sql with changes not yet saved]")
    assert _where_the_user_is({"tab": ["x"]}) == _where_the_user_is("x") == ""


# ---------------------------------------------------------------------------
# A person's commands against a server with sign-in
# ---------------------------------------------------------------------------


def test_havn_token_signs_a_persons_commands_in(live, monkeypatch):
    from tests.test_cli_output import flat, run

    at = ("--project", str(live.project))
    monkeypatch.delenv("HAVN_TOKEN", raising=False)
    (live.project / ".env").unlink()
    r = run("tables", *at)
    assert r.exit_code == 1 and "set HAVN_TOKEN to an API token" in flat(r)
    login = {"username": "vera", "password": PASSWORD}
    live.client.post("/api/users", json={**login, "role": "viewer"}, headers=live.boss)
    monkeypatch.setenv("HAVN_TOKEN", live.client.post("/api/auth/login", json=login).json()["token"])
    assert "people" in run("tables", *at).output
    assert "***" in run("query", "SELECT name FROM gold.people", *at).output
    assert "gold.people" in run("history", "--all", *at).output
    assert '"heads"' in run("api", "/api/semantic/metrics", *at).output
    from havn.mcp.server import MCPServer

    mcp = MCPServer(live.project)
    assert mcp._tool_run_history({})["runs"]
    assert mcp._execute_readonly("SELECT name FROM gold.people")["rows"][0] == ["***"]
    monkeypatch.setenv("HAVN_TOKEN", "old")
    assert "expired or was revoked" in flat(run("tables", *at))
    assert (live.project / ".havn" / "serve.json").exists()

"""The ``simple_only`` lock and ``havn ai usage``."""

from __future__ import annotations

import csv
import io
import json

import pytest
from starlette.websockets import WebSocketDisconnect
from typer.testing import CliRunner

from havn.cli import app as cli
from havn.engine.wizard.access import is_simple_only, simple_only_may_open
from tests.test_simple_api import h, scaffold, serve, world  # noqa: F401 - fixture

run = CliRunner().invoke


@pytest.fixture(scope="module")
def locked(world):  # noqa: F811
    """``world`` plus an admin, Kari, who may only use the simple view."""
    with serve(world["project"]) as c:
        admin = h(world, "admin")
        login = {"username": "kari", "password": "karipass1234"}
        assert c.post("/api/users", json={**login, "role": "admin"}, headers=admin).status_code == 200
        world["tokens"]["kari"] = c.post("/api/auth/login", json=login).json()["token"]
        # Signed in and used before the lock: it must not wait for a new login.
        assert c.get("/api/files", headers=h(world, "kari")).status_code == 200
        r = c.put("/api/users/kari/attributes", json={"attributes": {"simple_only": True}}, headers=admin)
        assert r.status_code == 200, r.text
    return world


# What an admin could otherwise use to run code, read data or lift the lock.
CLOSED = [
    ("POST", "/api/run", {"script_path": "ingest/x.py"}),
    ("GET", "/api/files", None),
    ("POST", "/api/query", {"sql": "SELECT 1"}),
    ("PUT", "/api/users/kari/attributes", {"attributes": {}}),
    ("GET", "/api/users", None),
    ("GET", "/openapi.json", None),
    ("GET", "/api/simple/../files", None),
    ("GET", "/api/simplex", None),
]


@pytest.mark.parametrize("method,path,body", CLOSED)
def test_a_locked_admin_is_refused_outside_the_simple_view(locked, method, path, body):
    with serve(locked["project"]) as c:
        r = c.request(method, path, json=body, headers=h(locked, "kari"))
        assert r.status_code == 403
        assert "simple view" in r.json()["detail"]
        assert r.headers["x-content-type-options"] == "nosniff"


def test_a_locked_admin_uses_the_simple_view(locked):
    with serve(locked["project"]) as c:
        kari = h(locked, "kari")
        for path in ("/api/simple/home", "/api/simple/config", "/api/wizard/sessions", "/api/auth/status", "/api/health"):
            assert c.get(path, headers=kari).status_code == 200, path
        assert c.get("/api/auth/me", headers=kari).json()["attributes"] == {"simple_only": True}
        r = c.post("/api/wizard/sessions", json={"kind": "new_source"}, headers=kari)
        assert r.status_code == 200, r.text


def test_an_unlocked_admin_is_unaffected(locked):
    with serve(locked["project"]) as c:
        admin = h(locked, "admin")
        assert c.get("/api/files", headers=admin).status_code == 200
        assert c.post("/api/query", json={"sql": "SELECT 1 AS n"}, headers=admin).json()["rows"] == [[1]]
        # Nothing is said about locks to a request that is not signed in.
        assert c.get("/api/files").status_code == 401


def _agent_socket(c, token: str) -> dict:
    with c.websocket_connect(f"/ws/agent?token={token}") as ws:
        ws.send_json({"type": "start", "agent": "no-such-agent"})
        return ws.receive_json()


def test_the_agent_socket_refuses_a_locked_admin(locked):
    with serve(locked["project"]) as c:
        with pytest.raises(WebSocketDisconnect) as e:
            _agent_socket(c, locked["tokens"]["kari"])
        assert e.value.code == 4003
        assert "Unknown agent" in _agent_socket(c, locked["tokens"]["admin"])["message"]


def test_an_open_agent_socket_closes_when_the_lock_is_set(locked):
    with serve(locked["project"]) as c:
        admin = h(locked, "admin")
        login = {"username": "ola", "password": "olapass12345"}
        assert c.post("/api/users", json={**login, "role": "admin"}, headers=admin).status_code == 200
        token = c.post("/api/auth/login", json=login).json()["token"]
        with c.websocket_connect(f"/ws/agent?token={token}") as ws:
            c.put("/api/users/ola/attributes", json={"attributes": {"simple_only": True}}, headers=admin)
            ws.send_json({"type": "start", "agent": "no-such-agent"})
            with pytest.raises(WebSocketDisconnect):
                while True:
                    assert "Unknown agent" not in ws.receive_json().get("message", "")


def _websocket_paths() -> list[str]:
    from starlette.routing import WebSocketRoute

    import havn.server.app as server_app

    return [r.path for r in server_app.app.routes if isinstance(r, WebSocketRoute)]


def test_every_socket_refuses_a_locked_admin(locked):
    """Sockets take their token from the address and never pass the middleware."""
    from havn.engine.collaboration import session_manager

    paths = _websocket_paths()
    assert {"/ws/agent", "/ws/session/{session_id}"} <= set(paths)
    session = session_manager.create_session("s")
    session_manager.update_shared_sql(session.session_id, "SELECT secret")
    with serve(locked["project"]) as c:
        for path in paths:
            url = path.replace("{session_id}", session.session_id)
            assert "{" not in url
            with pytest.raises(WebSocketDisconnect) as e:
                with c.websocket_connect(f"{url}?token={locked['tokens']['kari']}") as ws:
                    ws.receive_json()
            assert e.value.code == 4003, path
        with c.websocket_connect(f"/ws/session/{session.session_id}?token={locked['tokens']['admin']}") as ws:
            assert ws.receive_json()["type"] == "user_joined"


def test_an_open_shared_session_closes_when_the_lock_is_set(locked):
    from havn.engine.collaboration import session_manager

    session = session_manager.create_session("s")
    with serve(locked["project"]) as c:
        admin = h(locked, "admin")
        login = {"username": "per", "password": "perpass12345"}
        assert c.post("/api/users", json={**login, "role": "admin"}, headers=admin).status_code == 200
        token = c.post("/api/auth/login", json=login).json()["token"]
        with c.websocket_connect(f"/ws/session/{session.session_id}?token={token}") as ws:
            assert ws.receive_json()["type"] == "user_joined"
            c.put("/api/users/per/attributes", json={"attributes": {"simple_only": True}}, headers=admin)
            ws.send_json({"type": "sql_update", "sql": "SELECT 1"})
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()
        assert session_manager.get_session(session.session_id).shared_sql != "SELECT 1"


def test_a_token_counts_only_in_the_authorization_header(locked):
    """The lock reads that header, so a token sent any other way must open nothing."""
    token = locked["tokens"]["kari"]
    with serve(locked["project"]) as c:
        for path in ("/api/files", "/api/users", "/api/published/x"):
            for name in ("token", "access_token"):
                assert c.get(path, params={name: token}).status_code in (401, 404), path
                assert c.get(path, headers={"Cookie": f"{name}={token}"}).status_code in (401, 404), path
            assert c.get(path, headers={"X-Havn-Token": token}).status_code in (401, 404), path
        for header in (f"bearer {token}", f"Basic {token}", token):
            r = c.get("/api/files", headers={"Authorization": header})
            assert r.status_code == 401, header


def test_a_published_page_for_signed_in_people_is_closed_to_a_locked_admin(locked):
    with serve(locked["project"]) as c:
        admin = h(locked, "admin")
        made = c.post("/api/dashboards", json={"name": "Salg"}, headers=admin)
        assert made.status_code == 200, made.text
        share = c.post(f"/api/dashboards/{made.json()['id']}/shares", json={"mode": "signed_in"}, headers=admin)
        assert share.status_code == 200, share.text
        url = "/api/published/" + share.json()["path"].rsplit("/", 1)[1]
        assert c.get(url, headers=admin).status_code == 200
        assert c.get(url, headers=h(locked, "kari")).status_code == 403
        assert c.get(url, params={"token": locked["tokens"]["kari"]}).status_code == 401
        assert c.post(url + "/query", json={}, params={"token": locked["tokens"]["kari"]}).status_code == 401


def test_the_lock_needs_auth(locked):
    with serve(locked["project"], auth=False) as c:
        assert c.get("/api/files", headers=h(locked, "kari")).status_code == 200


def test_paths_and_values():
    for path in ("/simple", "/simple/new/ws_1", "/assets/index-abc.js", "/favicon.svg"):
        assert simple_only_may_open(path), path
    for path in ("/", "/simpleton", "/docs", "/metrics", "/p/abc", "/api/auth/setup", "/assets", "/monaco/x.js"):
        assert not simple_only_may_open(path), path
    assert is_simple_only({"attributes": {"simple_only": "True"}})
    for user in (None, {}, {"attributes": None}, {"attributes": {"simple_only": False}}, {"attributes": {"simple_only": "no"}}):
        assert not is_simple_only(user)


# ---------------------------------------------------------------------------
# havn ai usage
# ---------------------------------------------------------------------------


@pytest.fixture
def used(tmp_path):
    import duckdb

    from havn.engine.database import ensure_meta_table

    project = scaffold(tmp_path / "p")
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    ensure_meta_table(conn)
    for i, (at, model, tin, tout, est) in enumerate([
        ("2026-11-30 23:59", "small", 9, 9, False),
        ("2026-12-01 00:00", "small", 1000, 10, False),
        ("2026-12-01 08:00", "small", 500, 5, False),
        ("2026-12-02 08:00", "large", 7, 3, True),
    ]):
        conn.execute(
            "INSERT INTO _havn.ai_calls (id, called_at, purpose, provider, model, input_tokens, output_tokens, estimated, "
            "prompt_sha256, ok) VALUES (?, ?::TIMESTAMP, 'plan', 'p', ?, ?, ?, ?, 'x', true)", [f"c{i}", at, model, tin, tout, est])
    conn.close()
    return project


def test_usage_per_day_and_model(used):
    args = ["ai", "usage", "--month", "2026-12", "-p", str(used)]
    out = run(cli, args).output
    assert "1,500" in out and "~7" in out and "1,507" in out and "estimated" in out
    rows = list(csv.reader(io.StringIO(run(cli, [*args, "--csv"]).output)))
    assert rows == [
        ["day", "model", "calls", "input_tokens", "output_tokens", "estimated", "used_by"],
        ["2026-12-01", "small", "2", "1500", "15", "false", "simple view"],
        ["2026-12-02", "large", "1", "7", "3", "true", "simple view"],
    ]


def test_usage_without_calls_and_with_a_bad_month(used, tmp_path):
    assert "No calls" in run(cli, ["ai", "usage", "-m", "2020-01", "-p", str(used)]).output
    # A warehouse where no model has been called has no table to read.
    fresh = scaffold(tmp_path / "fresh")
    r = run(cli, ["ai", "usage", "-p", str(fresh)])
    assert r.exit_code == 0 and "No calls" in r.output
    for bad in ("2026-13", "december", "2026-12'; DROP TABLE x"):
        r = run(cli, ["ai", "usage", "-m", bad, "-p", str(used)])
        assert r.exit_code == 1 and "YYYY-MM" in r.output


def test_usage_reads_through_a_running_server(used, monkeypatch):
    """The server holds the warehouse file, so its query endpoint answers instead."""
    seen = []

    def fetch(project_dir, sql, limit=0):
        with serve(used, auth=False) as c:
            body = c.post("/api/query", json={"sql": sql}).json()
        seen.append(body)
        return body["columns"], body["rows"], "here", False

    monkeypatch.setattr("havn.cli.query.fetch_via_server", fetch)
    out = run(cli, ["ai", "usage", "-m", "2026-12", "-p", str(used), "--csv"]).output
    assert seen, json.dumps(seen)
    assert "2026-12-01,small,2,1500,15,false" in out

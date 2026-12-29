"""The PostgreSQL endpoint inside ``havn serve``: its settings, its sign-in limits, and the files for BI tools."""

from __future__ import annotations

import json
import socket
import xml.etree.ElementTree as ET
from pathlib import Path

import duckdb
import pytest
import typer
from fastapi.testclient import TestClient

from havn.cli.admin import _postgres_settings
from havn.config import ProjectConfigError, load_project
from havn.server import pgwire
from havn.server.pgwire import PgSettings
from tests.pgwire_client import Closed, PgClient, ServerError

PROJECT = "name: t\ndatabase:\n  path: warehouse.duckdb\n"


def write_project(folder: Path, extra: str = "") -> Path:
    (folder / "project.yml").write_text(PROJECT + extra)
    return folder


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def test_the_endpoint_is_off_unless_a_port_is_given(tmp_path):
    write_project(tmp_path)
    assert load_project(tmp_path).server.postgres.port is None
    assert _postgres_settings(tmp_path, "127.0.0.1", None, None, None, None, None, []) is None


def test_settings_from_project_yml(tmp_path):
    write_project(tmp_path, (
        "server:\n  trusted_proxies: [172.18.0.0/16]\n  postgres:\n    port: 5433\n    host: 0.0.0.0\n"
        "    tls: proxy\n    cert: certs/tls.crt\n    key: /etc/havn/tls.key\n"
        "    public_host: data.example.com\n    public_port: 5432\n"))
    configured = load_project(tmp_path).server.postgres
    assert (configured.port, configured.host, configured.tls) == (5433, "0.0.0.0", "proxy")
    settings = _postgres_settings(tmp_path, "127.0.0.1", None, None, None, None, None, ["172.18.0.0/16"])
    assert settings == PgSettings(
        port=5433, host="0.0.0.0", cert=tmp_path / "certs" / "tls.crt", key=Path("/etc/havn/tls.key"),
        tls="proxy", trusted_proxies=["172.18.0.0/16"], public_host="data.example.com", public_port=5432)


def test_options_win_over_project_yml_and_the_host_follows_the_web_server(tmp_path, monkeypatch):
    write_project(tmp_path, "server:\n  postgres:\n    port: 5433\n    tls: 'off'\n")
    monkeypatch.chdir(tmp_path)
    settings = _postgres_settings(tmp_path, "0.0.0.0", 6000, None, "mine.crt", "mine.key", "required", [])
    assert (settings.port, settings.host, settings.tls) == (6000, "0.0.0.0", "required")
    assert settings.cert == (tmp_path / "mine.crt").resolve()
    assert settings.key == (tmp_path / "mine.key").resolve()


@pytest.mark.parametrize("extra", [
    "server:\n  postgres:\n    port: 5433\n    tls: sometimes\n",
    "server:\n  postgres:\n    port: 70000\n",
    "server:\n  postgres:\n    port: nope\n",
    "server:\n  postgres:\n    port: 5433\n    public_port: 0\n",
])
def test_a_setting_that_cannot_be_right_is_refused(tmp_path, extra):
    write_project(tmp_path, extra)
    with pytest.raises(ProjectConfigError):
        load_project(tmp_path)


def test_an_unknown_tls_mode_on_the_command_line_stops_the_server(tmp_path):
    write_project(tmp_path)
    with pytest.raises(typer.Exit):
        _postgres_settings(tmp_path, "127.0.0.1", 5433, None, None, None, "sometimes", [])


# ---------------------------------------------------------------------------
# The endpoint over a running server
# ---------------------------------------------------------------------------

@pytest.fixture
def env(tmp_path):
    import havn.server.app as server_app
    from havn.server import deps

    write_project(tmp_path)
    c = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    c.execute("CREATE SCHEMA landing; CREATE SCHEMA gold")
    c.execute("CREATE TABLE landing.people AS SELECT 1 AS id, 'alice@example.com' AS email")
    c.execute("CREATE TABLE gold.\"sales 2024\" AS SELECT 1 AS id, 12.5 AS amount")
    c.close()

    deps.reset_shared_conn()
    deps._clear_config_cache()
    deps.invalidate_token_cache()
    old_dir, old_auth = server_app.PROJECT_DIR, server_app.AUTH_ENABLED
    server_app.PROJECT_DIR = tmp_path
    server_app.AUTH_ENABLED = True

    anon = TestClient(server_app.app)
    token = anon.post("/api/auth/setup", json={
        "username": "admin", "password": "adminpass1", "role": "admin"}).json()["token"]
    admin = TestClient(server_app.app)
    admin.headers["Authorization"] = f"Bearer {token}"
    assert admin.post("/api/users", json={
        "username": "viewer", "password": "viewerpass1", "role": "viewer"}).status_code == 200
    assert admin.post("/api/masking/policies", json={
        "schema_name": "landing", "table_name": "people", "column_name": "email",
        "method": "redact"}).status_code == 200
    viewer = TestClient(server_app.app)
    viewer.headers["Authorization"] = "Bearer " + anon.post(
        "/api/auth/login", json={"username": "viewer", "password": "viewerpass1"}).json()["token"]
    yield {"admin": admin, "viewer": viewer, "anon": anon, "dir": tmp_path}
    pgwire.stop_for_serve()
    deps.reset_shared_conn()
    deps._clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = old_dir, old_auth


@pytest.fixture
def endpoint(env):
    server = pgwire.start_for_serve(PgSettings(port=0))
    assert pgwire.active() is server
    yield server
    pgwire.stop_for_serve()
    assert pgwire.active() is None


def audit(env) -> list[tuple]:
    rows = env["admin"].get("/api/audit", params={"limit": 200}).json()
    rows = rows.get("entries", rows) if isinstance(rows, dict) else rows
    return [(r["user"], r["action"], r["resource"]) for r in rows]


def test_the_users_of_the_server_sign_in_and_see_what_they_may(env, endpoint):
    with PgClient(endpoint.port, "viewer", "viewerpass1") as client:
        assert client.rows("select id, email from landing.people") == [["1", "***"]]
        assert client.rows("select current_user") == [["viewer"]]
        with pytest.raises(ServerError) as refused:
            client.query("select * from _havn.users")
        assert refused.value.sqlstate == "42501"
    with PgClient(endpoint.port, "admin", "adminpass1") as client:
        assert client.rows("select email from landing.people") == [["alice@example.com"]]


def test_sign_ins_and_queries_are_in_the_audit_log(env, endpoint):
    with PgClient(endpoint.port, "viewer", "viewerpass1") as client:
        client.query("select count(*) from landing.people")
    with PgClient(endpoint.port, "viewer", "viewerpass1"):
        pass
    with pytest.raises(ServerError):
        PgClient(endpoint.port, "viewer", "wrong-password")
    entries = audit(env)
    assert entries.count(("viewer", "login", "postgres")) == 1
    assert ("viewer", "auth_failed", "postgres") in entries
    assert ("viewer", "query", "select count(*) from landing.people") in entries


def test_wrong_passwords_for_one_username_are_limited(env, endpoint):
    from havn.server import deps

    for _ in range(deps._LOGIN_USER_MAX):
        with pytest.raises(ServerError) as wrong:
            PgClient(endpoint.port, "viewer", "wrong-password")
        assert wrong.value.sqlstate == "28P01"
    with pytest.raises(ServerError) as limited:
        PgClient(endpoint.port, "viewer", "viewerpass1")
    assert limited.value.sqlstate == "53300"
    with PgClient(endpoint.port, "admin", "adminpass1") as client:
        assert client.rows("select 1") == [["1"]]


def test_correct_sign_ins_do_not_use_up_the_limit(env, endpoint):
    from havn.server import deps

    for _ in range(deps._LOGIN_USER_MAX + 5):
        with PgClient(endpoint.port, "viewer", "viewerpass1") as client:
            assert client.status == "I"


def test_a_user_who_is_removed_can_no_longer_sign_in(env, endpoint):
    assert env["admin"].delete("/api/users/viewer").status_code == 200
    with pytest.raises(ServerError) as gone:
        PgClient(endpoint.port, "viewer", "viewerpass1")
    assert gone.value.sqlstate == "28P01"


def test_a_new_table_shows_up_in_the_catalog(env, endpoint):
    with PgClient(endpoint.port, "admin", "adminpass1") as client:
        names = client.rows("select table_name from information_schema.tables where table_schema = 'gold'")
        assert names == [["sales 2024"]]
        assert client.rows('select amount from gold."sales 2024"') == [["12.5"]]


# ---------------------------------------------------------------------------
# Connection details and files for BI tools
# ---------------------------------------------------------------------------

def test_connection_details_say_when_the_endpoint_is_off(env):
    body = env["viewer"].get("/api/bi/connection").json()
    assert body["username"] == "viewer"
    assert body["postgres"] == {"enabled": False}
    assert body["odata"]["url"] == "http://testserver/odata/"
    assert env["viewer"].get("/api/bi/powerbi.pbids").status_code == 409
    assert env["viewer"].get("/api/bi/tableau.tds", params={"schema": "gold", "table": "sales 2024"}).status_code == 409


def test_connection_details(env, endpoint):
    postgres = env["viewer"].get("/api/bi/connection").json()["postgres"]
    assert postgres == {"enabled": True, "host": "testserver", "port": endpoint.port, "database": "havn",
                        "encrypted": False, "tls": "required", "local_only": True}


def test_connection_details_use_the_public_address(env):
    pgwire.start_for_serve(PgSettings(port=0, tls="proxy", public_host="data.example.com", public_port=5432))
    postgres = env["viewer"].get("/api/bi/connection").json()["postgres"]
    assert (postgres["host"], postgres["port"]) == ("data.example.com", 5432)
    assert postgres["encrypted"] is True


def test_the_power_bi_file_points_at_the_endpoint(env, endpoint):
    response = env["viewer"].get("/api/bi/powerbi.pbids")
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="testserver.pbids"'
    body = json.loads(response.text)
    assert body == {"version": "0.1", "connections": [{
        "details": {"protocol": "postgresql",
                    "address": {"server": f"testserver:{endpoint.port}", "database": "havn"}},
        "options": {}, "mode": "DirectQuery"}]}
    assert json.loads(env["viewer"].get("/api/bi/powerbi.pbids", params={"mode": "Import"}).text)[
        "connections"][0]["mode"] == "Import"
    assert env["viewer"].get("/api/bi/powerbi.pbids", params={"mode": "Other"}).status_code == 400


def test_the_tableau_file_names_the_table_and_holds_no_password(env, endpoint):
    response = env["viewer"].get("/api/bi/tableau.tds", params={"schema": "gold", "table": "sales 2024"})
    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="gold.sales_2024.tds"'
    root = ET.fromstring(response.text)
    connection = root.find("./connection/named-connections/named-connection/connection")
    assert connection.attrib["class"] == "postgres"
    assert (connection.attrib["server"], connection.attrib["port"], connection.attrib["dbname"]) == (
        "testserver", str(endpoint.port), "havn")
    assert connection.attrib["username"] == "viewer"
    assert "password" not in response.text.lower().replace("username-password", "")
    assert root.find("./connection/relation").attrib["table"] == "[gold].[sales 2024]"


@pytest.mark.parametrize("schema, table", [("gold", "nope"), ("_havn", "users"), ("gold", "x' or '1'='1")])
def test_the_tableau_file_is_only_for_tables_the_person_can_see(env, endpoint, schema, table):
    assert env["viewer"].get("/api/bi/tableau.tds", params={"schema": schema, "table": table}).status_code == 404


def test_the_files_need_a_sign_in(env, endpoint):
    for path in ("/api/bi/connection", "/api/bi/powerbi.pbids", "/api/bi/tableau.tds?schema=gold&table=x"):
        assert env["anon"].get(path).status_code == 401


# ---------------------------------------------------------------------------
# Accounts locked to the simple view
# ---------------------------------------------------------------------------

@pytest.fixture
def locked(env):
    """An admin who may only open the simple view, signed in."""
    import havn.server.app as server_app

    assert env["admin"].post("/api/users", json={
        "username": "liv", "password": "livpassword1", "role": "admin"}).status_code == 200
    assert env["admin"].put("/api/users/liv/attributes", json={
        "attributes": {"simple_only": True}}).status_code == 200
    client = TestClient(server_app.app)
    client.headers["Authorization"] = "Bearer " + env["anon"].post(
        "/api/auth/login", json={"username": "liv", "password": "livpassword1"}).json()["token"]
    return client


def test_an_account_locked_to_the_simple_view_gets_its_data_and_not_havns_own_tables(env, endpoint, locked):
    with PgClient(endpoint.port, "liv", "livpassword1") as client:
        assert client.rows("select email from landing.people") == [["alice@example.com"]]
        for sql in ("select * from _havn.users", "select password_hash from _havn.users",
                    'select * from "_havn"."users"', "select * from (select * from _havn.audit_log) t",
                    "describe _havn.users"):
            with pytest.raises(ServerError) as closed:
                client.query(sql)
            assert closed.value.sqlstate == "42501"
        assert client.rows("select table_name from information_schema.tables where table_schema = '_havn'") == []
    with PgClient(endpoint.port, "admin", "adminpass1") as client:
        assert client.rows("select count(*) from _havn.users") == [["3"]]


def test_an_account_locked_to_the_simple_view_gets_the_files_and_nothing_else_new(env, endpoint, locked):
    assert locked.get("/api/bi/connection").json()["username"] == "liv"
    assert locked.get("/api/bi/powerbi.pbids").status_code == 200
    assert locked.get("/api/bi/tableau.tds", params={"schema": "landing", "table": "people"}).status_code == 200
    assert locked.get("/api/bi/tableau.tds", params={"schema": "_havn", "table": "users"}).status_code == 404
    assert locked.post("/api/query", json={"sql": "select 1"}).status_code == 403
    assert locked.get("/api/users").status_code == 403


def test_the_table_list_is_for_everyone_who_may_read_and_leaves_out_havns_own(env, locked):
    for client in (env["viewer"], env["admin"], locked):
        listed = client.get("/api/bi/tables").json()["tables"]
        assert {"schema": "landing", "name": "people", "description": "", "answers": []} in listed
        assert not [t for t in listed if t["schema"].startswith("_havn") or t["schema"] == "information_schema"]
    assert env["anon"].get("/api/bi/tables").status_code == 401


# ---------------------------------------------------------------------------
# An account that changes while it is connected
# ---------------------------------------------------------------------------

def _ended(client: PgClient, sql: str) -> bytes:
    """The message the server answers ``sql`` with when it ends the connection."""
    client.send(b"Q", sql.encode() + b"\x00")
    kind, body = client.read_message()
    assert kind == b"E"
    return body


def test_a_demoted_user_loses_the_admins_view_on_an_open_connection(env):
    server = pgwire.start_for_serve(PgSettings(port=0, user_check_interval=0))
    assert env["admin"].post("/api/users", json={
        "username": "boss", "password": "bosspassword1", "role": "admin"}).status_code == 200
    with PgClient(server.port, "boss", "bosspassword1") as client:
        assert client.rows("select count(*) from _havn.users") == [["3"]]
        assert client.rows("select email from landing.people") == [["alice@example.com"]]
        assert env["admin"].put("/api/users/boss", json={"role": "viewer"}).status_code == 200
        with pytest.raises(ServerError) as refused:
            client.query("select username, password_hash from _havn.users")
        assert refused.value.sqlstate == "42501"
        assert client.rows("select email from landing.people") == [["***"]]


@pytest.mark.parametrize("change", ["password", "delete"])
def test_a_changed_password_or_a_removed_account_ends_an_open_connection(env, change):
    server = pgwire.start_for_serve(PgSettings(port=0, user_check_interval=0))
    assert env["admin"].post("/api/users", json={
        "username": "boss", "password": "bosspassword1", "role": "admin"}).status_code == 200
    with PgClient(server.port, "boss", "bosspassword1") as client:
        assert client.rows("select count(*) from _havn.users") == [["3"]]
        if change == "password":
            assert env["admin"].put("/api/users/boss", json={"password": "anotherpassword1"}).status_code == 200
        else:
            assert env["admin"].delete("/api/users/boss").status_code == 200
        body = _ended(client, "select username, password_hash from _havn.users")
        assert b"C57P01" in body and b"SFATAL" in body
        with pytest.raises((Closed, ConnectionError, OSError)):
            client.read_message()
    if change == "password":
        with PgClient(server.port, "boss", "anotherpassword1") as client:
            assert client.rows("select 1") == [["1"]]


def test_the_account_is_not_looked_up_for_every_statement(env, endpoint, monkeypatch):
    from havn.server.pgwire.server import HavnBackend

    looked = []
    real = HavnBackend.current_user
    monkeypatch.setattr(HavnBackend, "current_user", lambda self, user: looked.append(1) or real(self, user))
    with PgClient(endpoint.port, "viewer", "viewerpass1") as client:
        for _ in range(30):
            client.query("select 1 from landing.people")
    assert len(looked) <= 2


# ---------------------------------------------------------------------------
# The switch in Settings
# ---------------------------------------------------------------------------

@pytest.fixture
def switchable(env, monkeypatch):
    from havn.server.pgwire import server as pg

    setup = pg.ServeSetup(lambda port, cert, key: _postgres_settings(
        env["dir"], "127.0.0.1", port, None, cert, key, None, []))
    monkeypatch.setattr(pg, "serve_setup", setup)
    return setup


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_an_administrator_opens_and_closes_the_port(env, switchable):
    admin, port = env["admin"], _free_port()
    before = admin.get("/api/bi/endpoint").json()
    assert (before["on"], before["port"], before["fixed_by"]) == (False, 5433, None)

    now = admin.put("/api/bi/endpoint", json={"on": True, "port": port}).json()
    assert (now["on"], now["port"], now["postgres"]["local_only"]) == (True, port, True)
    assert load_project(env["dir"]).server.postgres.port == port
    with PgClient(port, "viewer", "viewerpass1") as client:
        assert client.rows("select email from landing.people") == [["***"]]

    # A certificate that is not there: said, and the port stays as it was.
    refused = admin.put("/api/bi/endpoint", json={"on": True, "port": port, "cert": "no.crt", "key": "no.key"})
    assert refused.status_code == 400 and "certificate" in refused.json()["detail"]
    assert pgwire.active().port == port and load_project(env["dir"]).server.postgres.cert is None

    assert admin.put("/api/bi/endpoint", json={"on": False}).json()["on"] is False
    assert pgwire.active() is None and load_project(env["dir"]).server.postgres.port is None
    assert "server" not in (env["dir"] / "project.yml").read_text()
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=2)
    assert ("admin", "config_change", "server.postgres") in audit(env)


def test_nobody_else_opens_the_port(env, switchable):
    body = {"on": True, "port": _free_port()}
    assert env["viewer"].put("/api/bi/endpoint", json=body).status_code == 403
    assert env["viewer"].get("/api/bi/endpoint").status_code == 403
    assert env["anon"].put("/api/bi/endpoint", json=body).status_code == 401
    assert env["admin"].put("/api/bi/endpoint", json=body, headers={"X-Havn-Agent": "1"}).status_code == 403
    assert pgwire.active() is None

    switchable.fixed = True
    fixed = env["admin"].put("/api/bi/endpoint", json=body)
    assert fixed.status_code == 409 and "--pg-port" in fixed.json()["detail"]
    assert pgwire.active() is None


def test_without_sign_in_the_port_is_for_this_machine_only(env, switchable, monkeypatch):
    import havn.server.app as server_app

    switchable.settings = lambda port, cert, key: _postgres_settings(env["dir"], "0.0.0.0", port, None, cert, key, None, [])
    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    refused = env["admin"].put("/api/bi/endpoint", json={"on": True, "port": _free_port()})
    assert refused.status_code == 400 and "sign-in" in refused.json()["detail"]
    assert pgwire.active() is None

"""An editor who may not run Python: SQL as before, and nothing that runs Python or steps round a mask."""

from __future__ import annotations

import re

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.engine import no_python
from havn.engine.database import ensure_meta_table
from havn.engine.masking import create_policy
from havn.together import sign_in


@pytest.fixture
def api(tmp_path):
    import havn.server.app as server_app
    from havn.engine.governance.catalog import clear_cache
    from havn.server import deps

    def forget():
        deps.reset_shared_conn()
        deps.clear_config_cache()
        sign_in.invalidate_token_cache()
        with sign_in._login_attempts_lock:
            sign_in._login_attempts.clear()

    clear_cache()
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (tmp_path / "ingest").mkdir()
    (tmp_path / "ingest/load.py").write_text("print('ran')\n")
    with duckdb.connect(str(tmp_path / "w.duckdb")) as c:
        c.execute("CREATE SCHEMA landing; CREATE TABLE landing.hr AS SELECT 'Ada' AS name, 'it' AS dept, 990000 AS salary")
        ensure_meta_table(c)
        create_policy(c, schema_name="landing", table_name="hr", column_name="salary", method="redact")
    forget()
    old = server_app.PROJECT_DIR, server_app.AUTH_ENABLED
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = tmp_path, True
    anon = TestClient(server_app.app)
    clients = {}

    def client(token):
        c = TestClient(server_app.app)
        c.headers["Authorization"] = f"Bearer {token}"
        return c

    clients["admin"] = client(anon.post("/api/auth/setup", json={"username": "admin", "password": "adminpass1"}).json()["token"])
    for name, kept in (("sql", True), ("python", False)):
        assert clients["admin"].post("/api/users", json={"username": name, "password": name + "pass123", "role": "editor",
                                                         "no_python": kept}).status_code == 200
        clients[name] = client(anon.post("/api/auth/login", json={"username": name, "password": name + "pass123"}).json()["token"])
    clients["root"] = tmp_path
    yield clients
    forget()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = old


@pytest.mark.parametrize("path, content", [
    ("ingest/mine.py", "print(1)"), ("transform/gold/m.py", "x"), ("macros/m.py", "x"), ("notebooks/n.dpnb", "{}"),
    ("project.yml", "name: t\n"), ("./project.yml", "name: t\n"), (".sqlfluff", "[sqlfluff]\n"),
    ("havn_packages/a/transform/x.sql", "SELECT 1"),
])
def test_files_that_are_python_or_run_the_server_are_closed(api, path, content):
    for method, url, body in (("PUT", f"/api/files/{path}", {"content": content}),
                              ("PUT", "/api/files", {"files": [{"path": path, "content": content}]})):
        before = (api["root"] / path).read_text() if (api["root"] / path).exists() else None
        assert api["sql"].request(method, url, json=body).status_code in (400, 403)
        assert ((api["root"] / path).read_text() if (api["root"] / path).exists() else None) == before


def test_a_file_cannot_become_python_by_being_moved(api):
    assert api["sql"].put("/api/files/notes/a.md", json={"content": "print(1)"}).status_code == 200
    assert api["sql"].post("/api/files/notes/a.md/move", json={"destination": "ingest/a.py"}).status_code == 403
    assert not (api["root"] / "ingest/a.py").exists()


def test_a_file_is_taken_in_through_havns_own_steps(api):
    """They choose the file and what its columns hold. The script for it is havn's own, and only that one is run."""
    from havn.engine.wizard import jobs
    from havn.server.deps import clear_config_cache

    (api["root"] / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\nsimple_view:\n  enabled: true\n")
    clear_config_cache()
    c = api["sql"]
    assert c.get("/api/auth/me").json()["attributes"]["no_python"]
    home = c.get("/api/simple/home").json()
    assert home["can_upload"] and not home["can_connect"]

    def settle(r):
        assert r.status_code in (200, 201), r.text
        body = r.json()
        while body["step"].get("pending"):
            jobs.wait(body["session"]["id"])
            body = c.get(f"/api/wizard/sessions/{body['session']['id']}").json()
        return body

    def answer(body, action, values=None):
        return settle(c.post(f"/api/wizard/sessions/{body['session']['id']}/answer",
                             json={"step_id": body["step"]["id"], "action": action, "values": values or {}}))

    evil = "x''' + '); open(\"ran.txt\", \"w\").write(\"1\") #"
    body = settle(c.post("/api/wizard/sessions", json={"kind": "new_source"}))
    if body["step"]["state"] == "choose_source":
        assert [o["id"] for o in body["step"]["props"]["options"]] == ["spreadsheet", "ask"]
        body = answer(body, "continue", {"selected": ["spreadsheet"]})
    assert body["step"]["state"] == "upload", body["step"]
    sid, header = body["session"]["id"], evil.replace('"', '""')
    r = c.post(f"/api/wizard/sessions/{sid}/upload", params={"name": f"{evil}.csv"},
               content=f'City,"{header}",Sold\nOslo,a,10\nBergen,b,20\n'.encode())
    assert r.status_code == 200, r.text
    body = answer(c.get(f"/api/wizard/sessions/{sid}").json(), "continue", {"fields": {"file": "x.csv", "name": evil}})
    assert body["step"]["state"] == "preview", body["step"]
    body = answer(body, "load")
    assert body["step"]["state"] == "column_review", body["step"]
    body = answer(body, "save", {"decisions": {
        f"{t['schema']}.{t['name']}": {k["name"]: k["visible"] for k in t["columns"]} for t in body["step"]["props"]["tables"]}})
    assert body["step"]["state"] == "source_done", body["step"]
    assert not list(api["root"].rglob("ran.txt"))
    source = c.get("/api/simple/home").json()["sources"][0]
    assert source["rows"] == 2 and source["mine"]

    # Theirs to take away, and not somebody else's. What runs a script that is there is closed as before.
    start = lambda who, kind: api[who].post("/api/wizard/sessions", json={"kind": kind, "source": source["name"]}).status_code  # noqa: E731
    assert start("python", "remove_source") == 403 and start("sql", "remove_source") in (200, 201)
    assert [start("sql", k) for k in ("load_source", "source_tables", "new_export")] == [403, 403, 403]


def test_sql_models_are_built_as_before(api):
    sql = "@config materialized=table, schema=gold\n\nSELECT dept, count(*) AS n FROM landing.hr GROUP BY dept\n"
    assert api["sql"].put("/api/files/transform/gold/depts.sql", json={"content": sql}).status_code == 200
    assert api["sql"].post("/api/transform", json={"targets": ["gold.depts"]}).status_code == 200
    assert api["sql"].post("/api/query", json={"sql": "SELECT n FROM gold.depts"}).json()["rows"] == [[1]]


def test_scripts_do_not_run_for_them(api):
    ran = api["sql"].post("/api/run", json={"script_path": "ingest/load.py"})
    assert "cannot run Python" in ran.text and "ran\\n" not in ran.text
    assert "cannot run Python" not in api["python"].post("/api/run", json={"script_path": "ingest/load.py"}).text
    for method, url in (("POST", "/api/models/preview-python"), ("POST", "/api/notebooks/create/x"),
                        ("POST", "/api/import/file"), ("POST", "/api/connectors/setup"), ("POST", "/api/packages/install"),
                        ("PUT", "/api/lint/config"), ("GET", "/v1/export/duckdb"), ("POST", "/api/backup/restore")):
        assert api["sql"].request(method, url, json={}).status_code in (403, 422), url


@pytest.mark.parametrize("sql", [
    "COPY (SELECT 'print(1)') TO 'ingest/x.py' (HEADER false, QUOTE '')",
    "CREATE TABLE landing.f AS SELECT * FROM read_text('project.yml')",
    "CREATE TABLE landing.f AS SELECT * FROM 'ingest/load.py'",
    "ATTACH 'other.db' AS o (TYPE sqlite)",
    "INSTALL httpfs",
    "EXPORT DATABASE 'out'",
])
def test_the_sql_door_writes_and_reads_no_files(api, sql):
    done = api["sql"].post("/v1/sql", json={"statement": sql, "sql": sql, "wait": True})
    assert done.status_code != 200 or done.json()["status"] == "failed", done.text
    assert not (api["root"] / "ingest/x.py").exists()


def test_every_address_that_changes_something_is_open_by_name_only():
    """A route nobody has thought about is closed to them."""
    import havn.server.app as server_app

    changing = {(m.upper(), path) for path, ways in server_app.app.openapi()["paths"].items() for m in ways
                if m in ("post", "put", "patch", "delete")}
    closed = {f"{m} {p}" for m, p in changing if not no_python.may_change(m, re.sub(r"\{\w+(:path)?\}", "x", p))}
    for one in ("POST /api/notebooks/run/{name}", "POST /api/upload", "POST /api/connectors/setup",
                "PUT /api/config/database", "PUT /api/environment/{env_name}", "POST /api/deploys",
                "POST /api/simple/exports/{name}/run", "POST /api/packages/install", "PUT /api/lint/config"):
        assert one in closed, one
    assert no_python.may_change("PUT", "/api/auth/password") and no_python.may_change("PUT", "/api/simple/password")
    assert not no_python.may_change("PUT", "/api/files/ingest/../project.yml")
    assert not no_python.may_change("PUT", "/api/files/ingest//..//x.py")
    assert not no_python.may_change("POST", "/api/something/new")


def test_who_it_is_about():
    assert no_python.is_no_python({"role": "editor", "attributes": {"no_python": "true"}})
    assert not no_python.is_no_python({"role": "admin", "attributes": {"no_python": True}})
    assert not no_python.is_no_python({"role": "editor", "attributes": {}})
    assert not no_python.is_no_python(None)


def test_an_administrator_turns_it_on_and_off(api):
    admin = api["admin"]
    assert admin.put("/api/users/python/attributes", json={"attributes": {"region": "north"}}).status_code == 200
    for kept in (True, False):
        assert admin.put("/api/users/python", json={"no_python": kept}).status_code == 200
        has = next(u for u in admin.get("/api/users").json() if u["username"] == "python")["attributes"]
        assert has == {"region": "north", **({"no_python": True} if kept else {})}
        answer = api["python"].put("/api/files/ingest/p.py", json={"content": "x = 1"})
        assert answer.status_code == (403 if kept else 200)
    assert api["sql"].put("/api/users/sql", json={"no_python": False}).status_code == 403

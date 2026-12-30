"""It can be seen afterwards who gave whom access, and when."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from havn.cli import app as cli


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: warehouse.duckdb\n")
    import duckdb

    with duckdb.connect(str(tmp_path / "warehouse.duckdb")) as conn:
        conn.execute("CREATE SCHEMA gold; CREATE TABLE gold.people AS SELECT 1 AS id, 'north' AS region, 'a@b.no' AS email")
    return tmp_path


@pytest.fixture
def client(project, monkeypatch):
    import havn.server.app as server_app
    from havn.server.deps import reset_shared_conn

    reset_shared_conn()
    monkeypatch.setattr(server_app, "PROJECT_DIR", project)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
    c = TestClient(server_app.app)
    token = c.post("/api/auth/setup", json={"username": "kari", "password": "long-enough"}).json()["token"]
    c.headers["Authorization"] = f"Bearer {token}"
    yield c
    reset_shared_conn()


def _log(client):
    return [(e["user"], e["action"], e["resource"], e["detail"]) for e in client.get("/api/audit?access=true").json()][::-1]


def test_every_change_of_access_is_in_the_log(client):
    made = client.post("/api/users", json={"username": "lise", "role": "editor", "display_name": "Lise", "simple_only": True}).json()
    client.put("/api/users/lise", json={"role": "viewer"})
    mask = client.post("/api/masking/policies", json={"schema_name": "gold", "table_name": "people", "column_name": "email", "method": "hash"}).json()
    client.put(f"/api/masking/policies/{mask['id']}", json={"method": "redact"})
    client.delete(f"/api/masking/policies/{mask['id']}")
    row = client.post("/api/governance/row-policies", json={"schema_name": "gold", "table_name": "people", "filter_sql": "region = 'north'"}).json()
    client.delete(f"/api/governance/row-policies/{row['id']}")
    client.post("/api/query", json={"sql": "CREATE MASKING POLICY ON gold.people.email METHOD hash"})
    client.delete("/api/users/lise")
    log = _log(client)
    assert log == [
        ("kari", "user_create", "kari", "role=admin (the first user)"),
        ("kari", "user_create", "lise", "role=editor simple_only=true"),
        ("kari", "user_update", "lise", "role=viewer (was editor)"),
        ("kari", "masking_policy_create", "gold.people.email", "method=hash, exempt: admin"),
        ("kari", "masking_policy_update", "gold.people.email", "method=redact (was hash), updated fields: method"),
        ("kari", "masking_policy_delete", "gold.people.email", "policy deleted, was redact"),
        ("kari", "row_policy_create", "gold.people", "filter=region = 'north'"),
        ("kari", "row_policy_delete", "gold.people", "row policy deleted, was filter=region = 'north'"),
        ("kari", "masking_policy_create", "gold.people.email", "method=hash, exempt: admin"),
        ("kari", "user_delete", "lise", "was viewer"),
    ]
    assert made["password"] not in client.get("/api/audit?limit=1000").text


def test_an_invitation_has_a_password_that_works_and_the_limit_it_was_given(client):
    made = client.post("/api/users", json={"username": "ola", "simple_only": True}).json()
    assert client.post("/api/auth/login", json={"username": "ola", "password": made["password"]}).status_code == 200
    assert made["password"] not in client.get("/api/users").text
    assert [u["attributes"] for u in client.get("/api/users").json() if u["username"] == "ola"] == [{"simple_only": True}]
    given = client.post("/api/users", json={"username": "per", "password": "chosen-by-kari"}).json()
    assert "password" not in given
    assert client.post("/api/users", json={"username": "ola"}).status_code == 400
    assert [e[2] for e in _log(client)] == ["kari", "ola", "per"], "a login that was not made is not in the log"


def test_the_command_line_leaves_the_same_trace(project):
    from havn.engine.database import connect
    from havn.together.log import query_audit_log

    run = CliRunner()
    at = ["--project", str(project)]
    for args in (["users", "create", "ada", "long-enough", "--role", "admin", *at], ["users", "create", "bo", "long-enough", *at], ["users", "delete", "bo", *at],
                 ["mask", "add", "--schema", "gold", "--table", "people", "--column", "email", "--method", "hash", *at],
                 ["rls", "add", "-t", "gold.people", "-f", "region = 'north'", *at]):
        done = run.invoke(cli, args)
        assert done.exit_code == 0, done.output
    with connect(project / "warehouse.duckdb") as conn:
        log = query_audit_log(conn, access=True)[::-1]
    assert [(e["action"], e["resource"]) for e in log] == [
        ("user_create", "ada"), ("user_create", "bo"), ("user_delete", "bo"), ("masking_policy_create", "gold.people.email"), ("row_policy_create", "gold.people")]
    assert all(e["user"].endswith("(command line)") for e in log)
    assert "long-enough" not in str(log)

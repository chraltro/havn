"""What a person ran and saved on the query page is kept on the server, and is theirs alone."""

from __future__ import annotations

import datetime
import json
import os

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.engine import query_store, secrets
from havn.engine.database import ensure_meta_table
from havn.together import sign_in


@pytest.fixture
def people(tmp_path):
    import havn.server.app as server_app
    from havn.server import deps

    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    with duckdb.connect(str(tmp_path / "w.duckdb")) as c:
        ensure_meta_table(c)

    def forget():
        deps.reset_shared_conn()
        deps.clear_config_cache()
        sign_in.invalidate_token_cache()

    forget()
    old = server_app.PROJECT_DIR, server_app.AUTH_ENABLED
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = tmp_path, True
    anon = TestClient(server_app.app)

    def client_of(name):
        c = TestClient(server_app.app)
        c.headers["Authorization"] = "Bearer " + anon.post(
            "/api/auth/login", json={"username": name, "password": name + "pass123"}).json()["token"]
        return c

    anon.post("/api/auth/setup", json={"username": "admin", "password": "adminpass123"})
    admin = client_of("admin")
    admin.post("/api/users", json={"username": "ida", "password": "idapass123", "role": "viewer"})
    yield {"admin": admin, "ida": client_of("ida"), "sign_in": client_of, "root": tmp_path}
    forget()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = old


def test_queries_are_found_after_signing_out_failed_ones_too(people):
    ida = people["ida"]
    assert ida.post("/api/query", json={"sql": "SELECT 1 AS a", "remember": True}).status_code == 200
    assert ida.post("/api/query", json={"sql": "SELECT nope", "remember": True}).status_code == 400
    ida.post("/api/auth/logout")
    kept = people["sign_in"]("ida").get("/api/query/history").json()["history"]
    assert [(h["sql"], h["status"]) for h in kept] == [("SELECT nope", "failed"), ("SELECT 1 AS a", "ok")]
    assert "nope" in kept[0]["error"] and kept[1]["rows"] == 1


def test_a_query_of_a_dashboard_or_a_script_is_not_kept(people):
    people["ida"].post("/api/query", json={"sql": "SELECT 1"})
    assert people["ida"].get("/api/query/history").json()["history"] == []


def test_nobody_reads_the_queries_of_somebody_else(people):
    people["ida"].post("/api/query", json={"sql": "SELECT 'mine'", "remember": True})
    people["ida"].post("/api/query/saved", json={"name": "Mine", "sql": "SELECT 2"})
    seen = people["admin"].get("/api/query/history").json()
    assert (seen["history"], seen["saved"]) == ([], [])
    assert people["admin"].delete("/api/query/saved", params={"name": "Mine"}).status_code == 404
    folder = people["root"] / ".havn" / "queries"
    assert people["ida"].get(f"/api/files/.havn/queries/{next(folder.iterdir()).name}").status_code in (400, 403, 404)


def test_saved_queries_have_names_and_are_not_replaced_unasked(people):
    ida = people["ida"]
    save = lambda **body: ida.post("/api/query/saved", json=body)  # noqa: E731
    assert save(name="  Late   invoices ", sql="SELECT 1").json()["name"] == "Late invoices"
    assert save(name="late invoices", sql="SELECT 2").status_code == 409
    assert save(name="late invoices", sql="SELECT 2", replace=True).status_code == 200
    assert save(name=" ", sql="SELECT 2").status_code == 400
    assert [(q["name"], q["sql"]) for q in ida.get("/api/query/history").json()["saved"]] == [("late invoices", "SELECT 2")]
    assert ida.delete("/api/query/history").status_code == 200
    assert len(ida.get("/api/query/history").json()["saved"]) == 1
    assert ida.delete("/api/query/saved", params={"name": "late invoices"}).status_code == 200


def test_a_deleted_user_leaves_nothing_to_the_next_with_that_name(people):
    people["ida"].post("/api/query/saved", json={"name": "Mine", "sql": "SELECT 2"})
    assert people["admin"].delete("/api/users/ida").status_code == 200
    people["admin"].post("/api/users", json={"username": "ida", "password": "idapass123", "role": "viewer"})
    assert people["sign_in"]("ida").get("/api/query/history").json()["saved"] == []


def test_old_runs_go_and_the_same_text_is_kept_once(tmp_path):
    old = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=query_store.KEEP_DAYS + 1)).isoformat()
    query_store.remember(tmp_path, "a", [{"sql": "SELECT 0", "ts": old}, {"sql": "SELECT 1"}, {"sql": "SELECT 1", "status": "ok"}])
    assert [h["sql"] for h in query_store.load(tmp_path, "a")["history"]] == ["SELECT 1"]
    query_store.remember(tmp_path, "a", [{"sql": f"SELECT {i}"} for i in range(query_store.KEEP_RUNS + 5)])
    assert len(query_store.load(tmp_path, "a")["history"]) == query_store.KEEP_RUNS


def test_passwords_are_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "_known_values", {"hunter2hunter2"})
    sql = "SELECT * FROM postgres_scan('host=x password=abc123', 'hunter2hunter2')"
    query_store.remember(tmp_path, "a", [{"sql": sql, "status": "failed", "error": sql}])
    file = next((tmp_path / ".havn" / "queries").iterdir())
    assert "abc123" not in file.read_text() and "hunter2" not in file.read_text()
    with pytest.raises(ValueError, match="password"):
        query_store.save(tmp_path, "a", "x", sql)


@pytest.mark.skipif(os.name == "nt", reason="file modes")
def test_only_the_user_who_runs_the_server_can_read_the_file(tmp_path):
    query_store.save(tmp_path, "../../etc/passwd", "x", "SELECT 1")
    files = list((tmp_path / ".havn" / "queries").iterdir())
    assert len(files) == 1 and files[0].stat().st_mode & 0o077 == 0


def test_a_damaged_file_is_no_history(tmp_path):
    query_store.save(tmp_path, "a", "x", "SELECT 1")
    file = next((tmp_path / ".havn" / "queries").iterdir())
    for text in ("{", json.dumps([1]), json.dumps({"history": "x", "saved": [1]})):
        file.write_text(text)
        assert query_store.load(tmp_path, "a")["history"] == []


def test_a_conversation_is_kept_without_the_numbers_and_for_one_person(people, monkeypatch):
    import havn.engine.ai.ask as engine
    from havn.server.routes import ask as route

    monkeypatch.setattr(route, "_context", lambda *a, **k: None)
    monkeypatch.setattr(engine, "ask", lambda question, ctx, **k: {
        "status": "error" if question == "broken" else "answered", "spec": {"metrics": ["revenue"]}, "sql": "SELECT 1",
        "result": {"columns": ["a"], "rows": [["secret-number-42"]]}, "summary": "It is secret-number-42", "explanation": "Revenue"})
    ida, body = people["ida"], {"conversation": "abcdef123456"}
    for question in ("how much", "broken", "per month"):
        assert ida.post("/api/ask", json={"question": question, **body}).status_code == 200
    ida.post("/api/ask", json={"question": "not kept"})
    ida.post("/api/ask", json={"question": "another", "conversation": "fedcba654321"})
    assert ida.post("/api/ask", json={"question": "x", "conversation": "../../etc"}).status_code == 422
    kept = ida.get("/api/ask/conversations").json()["conversations"]
    assert [[t["question"] for t in c["turns"]] for c in kept] == [["another"], ["how much", "per month"]]
    assert kept[1]["turns"][0]["answer"] == {"status": "answered", "spec": {"metrics": ["revenue"]}, "sql": "SELECT 1", "explanation": "Revenue"}
    files = list((people["root"] / ".havn/queries").iterdir())
    assert files and not any("secret-number-42" in f.read_text() for f in files)
    if os.name == "posix":
        assert all(f.stat().st_mode & 0o077 == 0 for f in files)
    assert people["admin"].get("/api/ask/conversations").json()["conversations"] == []
    ida.delete("/api/ask/conversations")
    assert ida.get("/api/ask/conversations").json()["conversations"] == []
    ida.post("/api/ask", json={"question": "again", **body})
    people["admin"].delete("/api/users/ida")
    people["admin"].post("/api/users", json={"username": "ida", "password": "idapass123", "role": "viewer"})
    assert people["sign_in"]("ida").get("/api/ask/conversations").json()["conversations"] == []


def test_an_administrator_sees_what_everybody_ran_and_nobody_else_does(people):
    people["ida"].post("/api/query", json={"sql": "SELECT 'hers'", "remember": True})
    people["ida"].post("/api/query/history", json={"queries": [{"sql": "SELECT unrun"}]})
    seen = people["admin"].get("/api/query/history/everybody").json()["history"]
    assert [(h["who"], h["sql"], h["status"]) for h in seen] == [("ida", "SELECT 'hers'", "ok")]
    assert people["ida"].get("/api/query/history/everybody").status_code == 403

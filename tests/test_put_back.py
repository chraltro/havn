"""Going back to a backup beside a running server: the tables go back, the people and the masks do not."""

from __future__ import annotations

import threading
import time

import duckdb
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from havn.engine.database import ensure_meta_table
from havn.together.auth import create_user


@pytest.fixture
def server(tmp_path):
    import havn.server.app as server_app
    from havn.server.deps import reset_shared_conn

    (tmp_path / "project.yml").write_text(
        "name: demo\ndatabase:\n  path: warehouse.duckdb\nalerts:\n  channels: [log]\n", encoding="utf-8")
    (tmp_path / "transform" / "gold").mkdir(parents=True)
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA gold")
    conn.execute("CREATE TABLE gold.pay AS SELECT 1 AS id, 'Ada' AS who, 100 AS salary")
    for name, role in (("boss", "admin"), ("ed", "editor"), ("leaver", "viewer")):
        create_user(conn, name, "Password123!", role)
    conn.close()
    reset_shared_conn()
    app = server_app.app
    before = (server_app.PROJECT_DIR, server_app.AUTH_ENABLED, getattr(app.state, "bootstrap_open", False))
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = tmp_path, True
    app.state.bootstrap_open = False
    client = TestClient(app)

    def signed_in(name):
        got = client.post("/api/auth/login", json={"username": name, "password": "Password123!"})
        assert got.status_code == 200, got.text
        c = TestClient(app)
        c.headers["Authorization"] = f"Bearer {got.json()['token']}"
        return c

    yield signed_in, tmp_path
    reset_shared_conn()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED, app.state.bootstrap_open = before


def _rows(client, sql):
    done = client.post("/api/query", json={"sql": sql})
    assert done.status_code == 200, done.text
    return done.json()["rows"]


def _sql(sql):
    from havn.server.deps import get_write_queue

    cur = get_write_queue().cursor()
    try:
        return cur.execute(sql).fetchall()
    finally:
        cur.close()


def test_the_tables_go_back_and_the_people_do_not(server):
    signed_in, project = server
    boss, ed = signed_in("boss"), signed_in("ed")
    backup = boss.post("/api/backup", json={}).json()["path"]

    _sql("UPDATE gold.pay SET salary = 200")
    _sql("CREATE TABLE gold.newer AS SELECT 1 AS a")
    _sql("DELETE FROM _havn.users WHERE username = 'leaver'")
    _sql("INSERT INTO _havn.dashboards (id, name) VALUES ('d1', 'Made since')")
    _sql("INSERT INTO _havn.masking_policies (schema_name, table_name, column_name, method, exempted_roles) "
         "VALUES ('gold', 'pay', 'who', 'redact', '[\"admin\"]')")

    assert ed.post("/api/backup/restore", json={"backup_path": backup}).status_code == 403
    assert _rows(boss, "SELECT salary FROM gold.pay") == [[200]]

    done = boss.post("/api/backup/restore", json={"backup_path": backup})
    assert done.status_code == 200, done.text
    assert _rows(boss, "SELECT salary, who FROM gold.pay") == [[100, "Ada"]]
    assert boss.post("/api/query", json={"sql": "SELECT * FROM gold.newer"}).status_code != 200
    # The same sign-in still holds, somebody taken away stays away, and what was closed stays closed.
    assert _sql("SELECT username FROM _havn.users ORDER BY 1") == [("boss",), ("ed",)]
    assert _sql("SELECT name FROM _havn.dashboards") == [("Made since",)]
    assert _rows(ed, "SELECT who FROM gold.pay") != [["Ada"]]

    # The warehouse of a moment ago can be gone forward to.
    kept = done.json()["kept"]
    assert kept["verified"] and "before going back" in kept["note"] and "row_counts" not in kept
    assert boss.post("/api/backup/restore", json={"backup_path": kept["path"]}).status_code == 200
    assert _rows(boss, "SELECT salary FROM gold.pay") == [[200]]
    assert _rows(boss, "SELECT a FROM gold.newer") == [[1]]


def test_everybody_is_told(server):
    signed_in, _ = server
    boss, ed = signed_in("boss"), signed_in("ed")
    backup = boss.post("/api/backup", json={}).json()
    assert ed.get("/api/backup/restored").json() == {"at": None, "by": None, "backup": None, "taken": None}
    done = boss.post("/api/backup/restore", json={"backup_path": backup["path"]})
    assert done.json()["alerted"] == ["log"]
    told = ed.get("/api/backup/restored").json()
    assert told["by"] == "boss" and told["backup"] == backup["filename"] and told["at"] and told["taken"]
    assert _sql("SELECT \"user\", resource FROM _havn.audit_log WHERE action = 'backup_restore'") == [("boss", backup["filename"])]
    assert _sql("SELECT status FROM _havn.run_log WHERE run_type = 'restore'") == [("success",)]


def test_a_mask_on_a_column_renamed_since_comes_back_with_the_column(server):
    signed_in, _ = server
    boss, ed = signed_in("boss"), signed_in("ed")
    _sql("INSERT INTO _havn.masking_policies (schema_name, table_name, column_name, method, exempted_roles) "
         "VALUES ('gold', 'pay', 'salary', 'redact', '[\"admin\"]')")
    backup = boss.post("/api/backup", json={}).json()["path"]
    _sql("ALTER TABLE gold.pay RENAME COLUMN salary TO wage")
    _sql("UPDATE _havn.masking_policies SET column_name = 'wage'")
    assert boss.post("/api/backup/restore", json={"backup_path": backup}).status_code == 200
    assert _rows(ed, "SELECT salary FROM gold.pay") != [[100]]
    assert sorted(_sql("SELECT column_name FROM _havn.masking_policies")) == [("salary",), ("wage",)]


def test_refused_while_something_runs(server):
    from havn.engine.run_gate import gate_for

    signed_in, project = server
    boss = signed_in("boss")
    backup = boss.post("/api/backup", json={}).json()["path"]
    _sql("UPDATE gold.pay SET salary = 200")
    ticket = gate_for(project).try_exclusive("nightly build")
    try:
        refused = boss.post("/api/backup/restore", json={"backup_path": backup})
    finally:
        ticket.release()
    assert refused.status_code == 409 and "nightly build" in refused.text
    assert _rows(boss, "SELECT salary FROM gold.pay") == [[200]]


def test_a_bad_backup_changes_nothing(server):
    signed_in, project = server
    boss = signed_in("boss")
    bad = project / "_backups" / "bad.duckdb"
    bad.parent.mkdir(exist_ok=True)
    bad.write_bytes(b"not a warehouse")
    assert boss.post("/api/backup/restore", json={"backup_path": str(bad)}).status_code == 400
    assert boss.post("/api/backup/restore", json={"backup_path": str(project / "warehouse.duckdb")}).status_code == 400
    assert _rows(boss, "SELECT salary FROM gold.pay") == [[100]]


def test_pages_read_while_it_goes_back_wait_and_get_an_answer(server):
    signed_in, _ = server
    boss, ed = signed_in("boss"), signed_in("ed")
    backup = boss.post("/api/backup", json={}).json()["path"]
    stop, bad = threading.Event(), []

    def look():
        while not stop.is_set():
            r = ed.post("/api/query", json={"sql": "SELECT count(*) FROM gold.pay"})
            if r.status_code != 200:
                bad.append(r.text)
            time.sleep(0.02)

    t = threading.Thread(target=look)
    t.start()
    try:
        done = boss.post("/api/backup/restore", json={"backup_path": backup})
    finally:
        stop.set()
        t.join()
    assert done.status_code == 200, done.text
    assert not bad, bad[:2]

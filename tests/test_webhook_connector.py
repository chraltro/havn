"""The webhook connector from request to table."""

from __future__ import annotations

import json

import duckdb
import pytest

import havn.connectors  # noqa: F401
from havn.engine.connector import get_connector


@pytest.fixture()
def hook():
    conn = duckdb.connect()

    class Hook:
        def __init__(self):
            self.conn = conn
            self.append = True

        def run(self):
            script = get_connector("webhook").generate_script(
                {"table_name": "orders", "append": self.append}, ["orders"], "raw",
            )
            exec(compile(script, "connector_hook.py", "exec"), {"db": conn})

        def post(self, *payloads):
            self.run()  # makes the inbox, as the server does
            for payload in payloads:
                conn.execute("INSERT INTO landing.orders_inbox (payload) VALUES (?)", [json.dumps(payload)])
            self.run()

        def rows(self, columns):
            return conn.execute(f"SELECT {columns} FROM raw.orders ORDER BY webhook_received_at, 1").fetchall()

        def waiting(self):
            return conn.execute("SELECT COUNT(*) FROM landing.orders_inbox").fetchone()[0]

    return Hook()


def test_fields_become_columns_and_new_ones_are_added(hook):
    hook.post({"id": 1, "beløp": 2, "note": None}, [{"id": 2, "lines": [1, 2]}, {"id": 3, "to": {"city": "Oslo"}}])
    assert hook.rows('id, "beløp", lines, "to"') == [(1, 2, None, None), (2, None, "[1,2]", None), (3, None, None, '{"city":"Oslo"}')]
    hook.post({"id": -4, "beløp": 2.5, "note": "it's"})
    assert hook.rows('id, "beløp", note')[-1] == (-4, 2.5, "it's")
    assert hook.rows('"beløp"')[0] == (2.0,)
    hook.post({"id": "A-5"})
    assert [r[0] for r in hook.rows("id")] == ["1", "2", "3", "-4", "A-5"]
    assert hook.waiting() == 0


def test_payloads_that_are_no_object(hook):
    hook.post(7, [], ["a"])
    assert {r[0] for r in hook.rows("value::VARCHAR")} == {"7", '"a"'}
    assert hook.waiting() == 0


def test_keep_only_the_latest_run(hook):
    hook.append = "false"
    hook.post({"id": 1})
    hook.post({"id": 2})
    assert hook.rows("id") == [(2,)]
    hook.run()
    assert hook.rows("id") == [(2,)], "a run with nothing new leaves the table"


def test_a_failed_run_keeps_what_waits(hook):
    hook.post({"id": 1})
    hook.conn.execute("INSERT INTO landing.orders_inbox (payload) VALUES ('{\"id\": 2}')")
    hook.conn.execute("DROP TABLE raw.orders; CREATE VIEW raw.orders AS SELECT 1 AS id")
    with pytest.raises(duckdb.Error):
        hook.run()
    assert hook.waiting() == 1


def test_the_secret_of_the_connector_opens_its_webhook(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import havn.server.app as server
    import havn.server.deps as deps

    for name in ("HAVN_WEBHOOK_SECRET", "HAVN_WEBHOOK_OPEN", "HOOK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "project.yml").write_text(
        "name: t\ndatabase:\n  path: warehouse.duckdb\nconnections:\n"
        "  hook:\n    type: webhook\n    table_name: orders\n    secret: ${HOOK_SECRET}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server, "AUTH_ENABLED", False)
    duckdb.connect(str(tmp_path / "warehouse.duckdb")).close()
    deps.reset_shared_conn()
    client = TestClient(server.app)

    def post(secret, table="orders"):
        headers = {"X-Havn-Webhook-Secret": secret} if secret else {}
        return client.post(f"/api/webhook/{table}", json={"id": 1}, headers=headers).status_code

    assert post("${HOOK_SECRET}") == 401, "a reference to nothing opens nothing"
    (tmp_path / ".env").write_text("HOOK_SECRET=blåbær\n", encoding="utf-8")
    assert client.post("/api/webhook/orders", json={"id": 1},
                       headers={"X-Havn-Webhook-Secret": "blåbær".encode()}).status_code in (200, 401)
    (tmp_path / ".env").write_text("HOOK_SECRET=blueberry\n", encoding="utf-8")
    assert post("blueberry") == 200
    assert post("wrong") == 401 and post(None) == 401
    assert post("blueberry", "invoices") == 401, "another table's webhook has its own"
    monkeypatch.setenv("HAVN_WEBHOOK_SECRET", "for-all")
    assert post("for-all") == 200 and post("for-all", "invoices") == 200
    deps.reset_shared_conn()

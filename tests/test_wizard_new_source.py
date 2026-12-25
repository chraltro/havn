"""Flow new_source through the HTTP API."""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from havn.engine.ai.providers import LLMProvider
from havn.engine.connector import (
    CONNECTORS,
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
)
from havn.engine.wizard import jobs, library, sessions

TOKEN = "goodtokenvalue"


class NoModel(LLMProvider):
    name = "none"
    model = "none"

    def complete_json(self, *, system, messages, schema=None):
        raise AssertionError("no model call may happen here")


class Routed(LLMProvider):
    name = "fake"
    model = "fake-router"

    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def complete_json(self, *, system, messages, schema=None):
        self.calls.append(messages)
        self.last_usage = {"input_tokens": 50, "output_tokens": 5}
        return self.answer


class SecretConnector(BaseConnector):
    name = "fake_secret"
    display_name = "Fake secret"
    description = "test double"
    params = [
        ParamSpec("account", "Account id", example="acme"),
        ParamSpec("token", "API token", secret=True),
    ]

    def test_connection(self, config):
        if config.get("token") != TOKEN:
            return {"success": False, "error": f"401 for token {config.get('token')} on account {config.get('account')}"}
        return {"success": True}

    def discover(self, config):
        return [DiscoveredResource(name="fake_things", description="Things"),
                DiscoveredResource(name="fake_other", description="Other")]

    def generate_script(self, config, tables, target_schema="landing"):
        return (
            f"db.execute('CREATE SCHEMA IF NOT EXISTS {target_schema}')\n"
            f"db.execute(\"CREATE OR REPLACE TABLE {target_schema}.fake_things AS "
            "SELECT * FROM (VALUES (1, 'a'), (2, 'b')) t(id, label)\")\n"
        )


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("HAVN_DEMO_END_MONTH", "2026-11")
    monkeypatch.setenv("HAVN_REGISTRY_DIR", str(tmp_path / "registry"))
    root = tmp_path / "proj"
    root.mkdir()
    (root / "project.yml").write_text(
        "name: ns\ndatabase:\n  path: warehouse.duckdb\nsimple_view:\n  enabled: true\n  locale: en\n"
    )
    for d in ("ingest", "transform/bronze", "transform/silver", "transform/gold", "metrics", "export"):
        (root / d).mkdir(parents=True)
    duckdb.connect(str(root / "warehouse.duckdb")).close()
    sessions.forget_scan()
    return root


@pytest.fixture
def provider(monkeypatch):
    """The provider every model call gets; NoModel unless a test sets another."""
    box = {"p": NoModel()}
    monkeypatch.setattr("havn.engine.wizard.config.provider_for", lambda tier, config, wizard=None: box["p"])
    return box


@contextmanager
def client_for(project: Path):
    import havn.server.app as server_app
    import havn.server.deps as deps

    deps.reset_shared_conn()
    deps._clear_config_cache()
    server_app.PROJECT_DIR = project
    server_app.AUTH_ENABLED = False
    try:
        yield TestClient(server_app.app)
    finally:
        deps.reset_shared_conn()


def settle(c, body):
    """Follow a pending step until its job (and any it chains to) is done."""
    sid = body["session"]["id"]
    while body["step"].get("pending"):
        jobs.wait(sid)
        body = c.get(f"/api/wizard/sessions/{sid}").json()
    return body


def answer(c, body, action, values=None, text=None):
    sid = body["session"]["id"]
    r = c.post(f"/api/wizard/sessions/{sid}/answer",
               json={"step_id": body["step"]["id"], "action": action, "values": values or {}, "text": text})
    return r


def decisions_of(step):
    return {f"{t['schema']}.{t['name']}": {c["name"]: c["visible"] for c in t["columns"]} for t in step["props"]["tables"]}


def query(sql, params=None):
    from havn.server.deps import _get_shared_conn

    cur = _get_shared_conn().cursor()
    try:
        return cur.execute(sql, params or []).fetchall()
    finally:
        cur.close()


def run_sample_company(c):
    body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "en"}).json()
    assert body["step"]["state"] == "choose_source"
    assert body["step"]["props"]["options"][0]["id"] == "demo_accounting"
    r = answer(c, body, "continue", {"selected": ["demo_accounting"]})
    assert r.status_code == 200, r.text
    body = settle(c, r.json())
    assert body["step"]["state"] == "column_review", body["step"]
    return body


class TestSampleCompany:
    def test_whole_flow_without_a_model_call(self, project, provider):
        with client_for(project) as c:
            body = run_sample_company(c)
            step = body["step"]
            by_table = {t["name"]: t for t in step["props"]["tables"]}
            assert set(by_table) == {"demo_customer", "demo_invoice", "demo_ledger_account", "demo_ledger_posting"}
            assert by_table["demo_customer"]["row_count"] == 40
            hidden = {c["name"] for c in by_table["demo_customer"]["columns"] if not c["visible"]}
            assert hidden == {"name", "contact_person", "email", "phone", "postal_address"}
            assert all("reason" in c for c in by_table["demo_customer"]["columns"] if not c["visible"])

            r = answer(c, body, "save", {"decisions": decisions_of(step)})
            assert r.status_code == 200, r.text
            done = settle(c, r.json())
            assert done["step"]["state"] == "source_done", done["step"]
            assert done["step"]["props"]["tone"] == "success"

            counted = query("SELECT COUNT(*) FROM landing.demo_customer")[0][0]
            assert counted == 40
            vis = {(s, t, col): v for s, t, col, v in query(
                "SELECT schema_name, table_name, column_name, visible FROM _havn.ai_column_visibility")}
            for table, info in by_table.items():
                for col in info["columns"]:
                    assert ("landing", table, col["name"]) in vis
            assert vis[("bronze", "acc_customer", "customer_name")] is False
            assert vis[("bronze", "acc_customer", "email")] is False
            assert vis[("bronze", "acc_invoice", "amount_ex_vat")] is True
            views = {r[0] for r in query("SELECT table_name FROM information_schema.tables WHERE table_schema = 'bronze'")}
            assert {"acc_customer", "acc_invoice", "acc_ledger_account", "acc_ledger_posting"} <= views
            assert (project / "ingest/connector_demo_accounting.py").is_file()
            assert "demo_accounting" in (project / "project.yml").read_text()

            # The finished screen still navigates: another source starts a new session.
            r = answer(c, done, "another")
            assert r.status_code == 200 and r.json()["session"]["id"] != done["session"]["id"]
            assert r.json()["step"]["state"] == "choose_source"

    def test_incomplete_column_review_is_400(self, project, provider):
        with client_for(project) as c:
            body = run_sample_company(c)
            decisions = decisions_of(body["step"])
            decisions["landing.demo_customer"].pop("email")
            r = answer(c, body, "save", {"decisions": decisions})
            assert r.status_code == 400 and "decisions" in r.json()["field_errors"]

    def test_a_provider_connected_meanwhile_stops_in_preparing(self, project, provider):
        with client_for(project) as c:
            body = run_sample_company(c)
            other = library.source("tripletex")
            for f in other.pack_files:
                (project / f["path"]).write_text(f["content"])
            path = project / ".havn/wizard/connections.json"
            path.write_text(json.dumps({**json.loads(path.read_text()), "tripletex": {
                "connector": "tripletex", "script": "ingest/connector_tripletex.py", "tables": []}}))
            r = answer(c, body, "save", {"decisions": decisions_of(body["step"])})
            done = settle(c, r.json())
            assert done["step"]["state"] == "problem"
            assert "already has an accounting system (Tripletex)" in done["step"]["props"]["details"]


class TestRouting:
    def test_known_source_continues(self, project, provider):
        provider["p"] = Routed({"decision": "source", "source_id": "demo_accounting"})
        with client_for(project) as c:
            body = c.post("/api/wizard/sessions", json={"kind": "new_source"}).json()
            r = answer(c, body, "continue", {"selected": []}, text="our sample company books")
            assert r.status_code == 200, r.text
            assert r.json()["step"]["state"] == "identify"
            body = settle(c, r.json())
            assert body["step"]["state"] == "column_review"
            assert len(provider["p"].calls) == 1
            rows = query("SELECT purpose, ok FROM _havn.ai_calls")
            assert rows == [("route_source", True)]

    def test_unknown_source_is_recorded(self, project, provider):
        provider["p"] = Routed({"decision": "source", "source_id": "made_up"})
        with client_for(project) as c:
            body = c.post("/api/wizard/sessions", json={"kind": "new_source"}).json()
            body = settle(c, answer(c, body, "continue", {"selected": []}, text="We use Fiken").json())
            assert body["step"]["state"] == "unsupported" and body["session"]["finished"]
        lines = (project.parent / "registry/inbox/requests.jsonl").read_text().splitlines()
        assert json.loads(lines[-1])["kind"] == "source" and json.loads(lines[-1])["text"] == "We use Fiken"


class TestCredentials:
    @pytest.fixture
    def fake_source(self, monkeypatch):
        from havn.engine.connector import _ensure_connectors_loaded

        _ensure_connectors_loaded()  # before adding to CONNECTORS, or the built-ins never load
        CONNECTORS["fake_secret"] = SecretConnector
        src = library.SourceDef(
            connector="fake_secret", label={"nb": "Falsk", "en": "Fake"}, description={"nb": "x", "en": "x"},
            default_tables=["fake_things"], guide={"title": {"en": "Find your token"},
                                                   "steps": [{"text": {"en": "Open settings"}}]},
            provides=None,
        )
        real = library._sources()
        monkeypatch.setattr(library, "_sources", lambda: {**real, "fake_secret": src})
        yield
        CONNECTORS.pop("fake_secret", None)

    def test_failing_then_passing_test(self, project, provider, fake_source):
        with client_for(project) as c:
            body = c.post("/api/wizard/sessions", json={"kind": "new_source"}).json()
            ids = [o["id"] for o in body["step"]["props"]["options"]]
            assert ids[0] == "demo_accounting" and "fake_secret" in ids
            body = answer(c, body, "continue", {"selected": ["fake_secret"]}).json()
            step = body["step"]
            assert step["state"] == "credentials" and step["props"]["guide"]["title"] == "Find your token"
            assert {f["name"]: f["type"] for f in step["props"]["fields"]} == {"account": "text", "token": "secret"}

            r = answer(c, body, "test", {"fields": {"account": "acme", "token": "wrongtokenvalue"}})
            assert r.status_code == 200
            body = r.json()
            step = body["step"]
            assert step["state"] == "credentials" and step["error"]
            assert "wrongtokenvalue" not in json.dumps(body)
            fields = {f["name"]: f for f in step["props"]["fields"]}
            assert fields["account"]["value"] == "acme" and "value" not in fields["token"]

            r = answer(c, body, "test", {"fields": {"account": "acme", "token": TOKEN}})
            body = r.json()
            assert body["step"]["state"] == "choose_tables"
            assert body["step"]["props"]["selected"] == ["fake_things"]
            assert TOKEN not in json.dumps(body)
            sid = body["session"]["id"]
            session_file = (sessions.store_dir(project) / f"{sid}.json").read_text()
            assert TOKEN not in session_file and "${FAKE_SECRET_TOKEN}" in session_file
            assert f'FAKE_SECRET_TOKEN="{TOKEN}"' in (project / ".env").read_text()

            body = settle(c, answer(c, body, "continue", {"selected": ["fake_things"]}).json())
            assert body["step"]["state"] == "column_review", body["step"]
            assert [t["name"] for t in body["step"]["props"]["tables"]] == ["fake_things"]
            assert "${FAKE_SECRET_TOKEN}" in (project / "project.yml").read_text()
            assert TOKEN not in (project / "project.yml").read_text()

"""Disconnecting a source: what goes, what stays, and the one set of accounts."""

from __future__ import annotations

import json

import pytest
import yaml

from havn.connectors import tripletex_client
from havn.engine.wizard import answers, library, sessions
from tests.test_wizard_new_question import connect_sample, relations, step_to
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    load_tables,
    project,
    provider,
    query,
    settle,
)
from tests.tripletex_fake import API_TOKEN, FakeTripletex

DEMO_TABLES = {"demo_customer", "demo_invoice", "demo_ledger_account", "demo_ledger_posting"}


@pytest.fixture
def fake(monkeypatch):
    server = FakeTripletex()
    monkeypatch.setitem(tripletex_client.BASE_URLS, "production", server.base)
    yield server
    server.close()


def start(c, kind: str, **more) -> dict:
    r = c.post("/api/wizard/sessions", json={"kind": kind, "locale": "en", **more})
    assert r.status_code == 200, r.text
    return r.json()


def ready_answer(c, playbook: str = "revenue_per_month") -> str:
    body = step_to(c, start(c, "new_question"), "continue", {"selected": [playbook]}, expect="plan_review")
    body = step_to(c, body, "build", expect="result")
    body = step_to(c, body, "confirm")
    if body["step"]["state"] == "schedule":  # Only for the first answer from a source.
        step_to(c, body, "save", {"selected": "daily"}, expect="question_done")
    return c.get("/api/simple/home").json()["answers"][0]["slug"]


def connect_tripletex(c, body: dict) -> dict:
    body = step_to(c, body, "test", {"fields": {"api_token": API_TOKEN, "start_date": "2025-01-01"}}, expect="choose_tables")
    done = load_tables(c, body)
    assert done["step"]["state"] == "source_done", done["step"]
    return done


def disconnect(c, name: str) -> dict:
    body = start(c, "remove_source", source=name)
    assert body["step"]["state"] == "confirm", body["step"]
    return step_to(c, body, "remove", expect="removed")


def visibility_rows() -> set[tuple[str, str]]:
    return set(query("SELECT DISTINCT schema_name, table_name FROM _havn.ai_column_visibility"))


def to_switch(c) -> dict:
    """From the sample company to the step that says what happens to its answers with the real books."""
    body = step_to(c, start(c, "new_source"), "continue", {"selected": ["tripletex"]}, expect="slot_taken")
    # Before a token is asked for, it says what this does.
    assert "Sample company" in body["step"]["props"]["text"]
    assert [a["id"] for a in body["step"]["actions"] if a["kind"] == "primary"] == ["continue"]
    body = step_to(c, body, "continue", expect="credentials")
    body = step_to(c, body, "test", {"fields": {"api_token": API_TOKEN, "start_date": "2025-01-01"}}, expect="choose_tables")
    return load_tables(c, body)


def files_of(project) -> dict:  # noqa: F811
    return {p.relative_to(project).as_posix(): p.read_bytes() for d in ("transform", "metrics", "ingest", "orchestration", ".havn/wizard/answers")
            for p in (project / d).rglob("*") if p.is_file()} | {
        n: (project / n).read_bytes() for n in ("project.yml", ".havn/wizard/connections.json", ".havn/wizard/providers.json")}


def test_the_sample_company_makes_way_for_the_real_books(project, provider, fake):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        slug = ready_answer(c)
        ready_answer(c, "outstanding_per_customer")
        ready_answer(c, "bank_balance_per_month")  # needs the opening balance, which Tripletex does not mark
        before, sample = files_of(project), query("SELECT * FROM gold.revenue_by_month ORDER BY ALL")

        body = to_switch(c)
        assert body["step"]["state"] == "switch", body["step"]
        named = {g["title"]: g["items"] for g in body["step"]["props"]["groups"]}
        assert sum(len(v) for v in named.values()) == 3 and "Revenue per month" in json.dumps(named)
        assert next(v for k, v in named.items() if "cannot be calculated" in k) == ["Bank balance per month"], named
        assert files_of(project) == before and relations("landing") == DEMO_TABLES, "nothing has changed before the answer"
        step_to(c, body, "keep", expect="cancelled")
        assert files_of(project) == before and API_TOKEN not in (project / ".env").read_text()

        done = step_to(c, to_switch(c), "switch", expect="source_done")
        assert "Prøveselskapet" in done["step"]["props"]["text"]
        home = c.get("/api/simple/home?locale=en").json()
        assert [s["connector"] for s in home["sources"]] == ["tripletex"]
        assert not relations("landing") & DEMO_TABLES
        assert "landing.tripletex_customer" in (project / "transform/bronze/acc_customer.sql").read_text()
        assert slug in [a["slug"] for a in home["answers"]]
        now = query("SELECT * FROM gold.revenue_by_month ORDER BY ALL")
        assert now and now != sample
        kept = next(a for a in answers.list_answers(project) if a["slug"] == slug)
        assert all(s.startswith("landing.tripletex_") for s in kept["sources"]), kept["sources"]
        (job,) = (project / "orchestration").glob("*.yml")
        assert job.name == "simple-tripletex.yml"
        assert yaml.safe_load(job.read_text())["targets"][0] == "ingest/connector_tripletex.py"
        assert not (project / "ingest/connector_demo_accounting.py").exists()


@pytest.mark.parametrize("when", ["build", "commit"])
def test_a_switch_that_fails_leaves_the_old_books(project, provider, fake, monkeypatch, when):  # noqa: F811
    from havn.engine.wizard.flows import new_source

    with client_for(project) as c:
        connect_sample(c)
        ready_answer(c)
        before, rows = files_of(project), query("SELECT * FROM gold.revenue_by_month ORDER BY ALL")
        body = to_switch(c)

        def fail(*args, **kwargs):
            raise RuntimeError("the disk is full")

        monkeypatch.setattr(new_source, "_build" if when == "build" else "_only_on_request", fail)
        body = settle(c, answer(c, body, "switch").json())
        assert body["step"]["state"] == "problem", body["step"]
        now = files_of(project)
        assert {k for k in before.keys() | now.keys() if before.get(k) != now.get(k)} == set()
        assert relations("landing") == DEMO_TABLES
        assert query("SELECT * FROM gold.revenue_by_month ORDER BY ALL") == rows
        assert query("SELECT count(*) FROM bronze.acc_customer") == [(40,)]


def test_a_real_system_is_not_removed_in_passing(project, provider, fake):  # noqa: F811
    with client_for(project) as c:
        connect_tripletex(c, step_to(c, start(c, "new_source"), "continue", {"selected": ["tripletex"]}))
        body = step_to(c, start(c, "new_source"), "continue", {"selected": ["demo_accounting"]}, expect="slot_taken")
        assert [(a["id"], a.get("href")) for a in body["step"]["actions"]] == [("sources", "/simple/sources"), ("back", None)]
        assert "Disconnect Tripletex" in body["step"]["props"]["text"]


def test_disconnect_removes_all_the_wizard_made(project, provider, fake):  # noqa: F811
    with client_for(project) as c:
        before = {p.relative_to(project).as_posix() for d in ("transform", "metrics", "ingest", "orchestration")
                  for p in (project / d).rglob("*") if p.is_file()}
        connect_tripletex(c, step_to(c, start(c, "new_source"), "continue", {"selected": ["tripletex"]}))
        for pb in ("revenue_per_month", "outstanding_per_customer"):
            ready_answer(c, pb)
        assert (project / "orchestration/simple-tripletex.yml").is_file() and API_TOKEN in (project / ".env").read_text()

        body = start(c, "remove_source", source="tripletex")
        (group,) = body["step"]["props"]["groups"]
        assert len(group["items"]) == 2 and body["step"]["title"] == "Disconnect Tripletex?"
        done = step_to(c, body, "remove", expect="removed")
        assert done["session"]["finished"]

        after = {p.relative_to(project).as_posix() for d in ("transform", "metrics", "ingest", "orchestration")
                 for p in (project / d).rglob("*") if p.is_file()}
        assert after == before
        assert not any(relations(s) for s in ("landing", "bronze", "silver", "gold"))
        assert API_TOKEN not in (project / ".env").read_text()
        config = yaml.safe_load((project / "project.yml").read_text())
        assert not config.get("connections") and not config.get("streams")
        assert not visibility_rows() and not answers.list_answers(project)
        assert json.loads((project / ".havn/wizard/connections.json").read_text()) == {}
        assert json.loads((project / ".havn/wizard/providers.json").read_text()) == {}
        home = c.get("/api/simple/home").json()
        assert not home["sources"] and not home["answers"]
        assert c.post("/api/wizard/sessions", json={"kind": "remove_source", "source": "tripletex"}).status_code == 404
        # The books in Tripletex are read, never written.
        assert step_to(c, done, "connect")["step"]["state"] == "choose_source"


def test_what_an_engineer_made_stays(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        ready_answer(c)
        mine = project / "transform/silver/my_customers.sql"
        mine.write_text("@config materialized=view, schema=silver\n\nSELECT customer_id FROM bronze.acc_customer\n")
        edited = next((project / "transform/gold").glob("*.sql"))
        edited.write_text(edited.read_text() + "\n-- a note\n")
        query("CREATE TABLE landing.mine AS SELECT 1 AS a")

        body = start(c, "remove_source", source="demo_accounting")
        left = next(g for g in body["step"]["props"]["groups"] if "engineer view" in g["title"])
        assert set(left["items"]) == {"silver.my_customers", f"gold.{edited.stem}"}
        step_to(c, body, "remove", expect="removed")
        assert mine.is_file() and edited.is_file()
        # Their models read these two views, so the files stay for the next source to fill.
        assert (project / "transform/bronze/acc_customer.sql").is_file()
        assert not (project / "transform/bronze/acc_ledger_posting.sql").exists()
        assert relations("landing") == {"mine"}


def test_views_left_for_an_engineer_do_not_block_the_next_source(project, provider, fake):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        (project / "transform/silver/my_customers.sql").write_text(
            "@config materialized=view, schema=silver\n\nSELECT customer_id FROM bronze.acc_customer\n")
        disconnect(c, "demo_accounting")
        connect_tripletex(c, step_to(c, start(c, "new_source"), "continue", {"selected": ["tripletex"]}, expect="credentials"))
        assert query("SELECT count(*) FROM bronze.acc_customer") == [(12,)]


def test_a_file_an_engineer_wrote_is_named(project, provider):  # noqa: F811
    (project / "transform/bronze/acc_customer.sql").write_text("SELECT 1 AS customer_id")
    with client_for(project) as c:
        body = step_to(c, start(c, "new_source"), "continue", {"selected": ["demo_accounting"]}, expect="slot_taken")
        assert "transform/bronze/acc_customer.sql" in body["step"]["props"]["text"]
        assert [a["id"] for a in body["step"]["actions"]] == ["back"]


def test_an_edited_script_is_disconnected_in_the_engineer_view(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        script = project / "ingest/connector_demo_accounting.py"
        script.write_text(script.read_text() + "\n# mine\n")
        body = start(c, "remove_source", source="demo_accounting")
        assert "changed in the engineer view" in body["step"]["props"]["text"]
        assert [a["id"] for a in body["step"]["actions"]] == ["sources"]
        body = step_to(c, start(c, "new_source"), "continue", {"selected": ["tripletex"]}, expect="slot_taken")
        assert [a["id"] for a in body["step"]["actions"]] == ["back"]


def test_a_source_from_0_5_0_leaves_a_copy_of_its_script(project, provider):  # noqa: F811
    """Its record has no digest, so nobody can tell whether the script was changed."""
    with client_for(project) as c:
        connect_sample(c)
        path = project / ".havn/wizard/connections.json"
        recorded = json.loads(path.read_text())
        del recorded["demo_accounting"]["script_sha"]
        path.write_text(json.dumps(recorded))
        text = (project / "ingest/connector_demo_accounting.py").read_text()
        disconnect(c, "demo_accounting")
        (copy,) = (project / ".havn/wizard/removed").iterdir()
        assert copy.read_text() == text


def test_an_unconfirmed_answer_goes_with_its_source(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, start(c, "new_question"), "continue", {"selected": ["revenue_per_month"]}, expect="plan_review")
        body = step_to(c, body, "build", expect="result")
        disconnect(c, "demo_accounting")
        assert sessions.load(project, body["session"]["id"]).state == "cancelled"
        assert not relations("gold") and not list((project / "metrics").iterdir())


def test_it_waits_for_a_run_to_end(project, provider, monkeypatch):  # noqa: F811
    import threading
    import time

    from havn.server.routes import pipeline

    with client_for(project) as c:
        connect_sample(c)
        go = threading.Event()

        def busy():
            go.wait(20)
            pipeline._finish_operation()

        assert pipeline._start_operation("script", "busy", busy, ())["status"] == "started"
        monkeypatch.setattr("havn.engine.wizard.jobs.GATE_RETRY_S", 0.05)
        body = answer(c, start(c, "remove_source", source="demo_accounting"), "remove").json()
        time.sleep(0.4)
        assert relations("landing") == DEMO_TABLES
        go.set()
        assert settle(c, body)["step"]["state"] == "removed"


def test_disconnecting_needs_what_connecting_needs(project, provider, monkeypatch):  # noqa: F811
    import havn.server.app as server_app
    from havn.engine.auth import create_user

    with client_for(project) as c:
        connect_sample(c)
        from havn.server.deps import _get_shared_conn

        cur = _get_shared_conn().cursor()
        tokens = {}
        from havn.engine.auth import authenticate

        for role in ("editor", "viewer"):
            create_user(cur, f"a_{role}", "long-enough-pass-1", role)
            tokens[role] = authenticate(cur, f"a_{role}", "long-enough-pass-1")
        cur.close()
        monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
        for role, token in tokens.items():
            r = c.post("/api/wizard/sessions", json={"kind": "remove_source", "source": "demo_accounting"},
                       headers={"Authorization": f"Bearer {token}"})
            assert r.status_code == 403, (role, r.text)


def test_every_library_pack_is_known_as_the_wizards(project):  # noqa: F811
    from havn.engine.wizard.disconnect import _wizard_texts, digest

    known = _wizard_texts(project)
    for src in library.sources().values():
        assert all(digest(f["content"]) in known[f["path"]] for f in src.pack_files)


def test_an_answer_goes_with_all_that_only_it_uses(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        slug, other = ready_answer(c), ready_answer(c, "outstanding_per_customer")
        uses = c.get(f"/api/simple/answers/{slug}/uses").json()
        assert uses["dashboards"] == [] and uses["tables"] == ["gold.revenue_by_month", "silver.sales_invoices"], uses
        files = {p for p in files_of(project) if "revenue_by_month" in p or "monthly_revenue" in p}
        assert files
        assert c.delete(f"/api/simple/answers/{slug}?all=true").status_code == 200
        left = files_of(project)
        assert not files & set(left) and "revenue_by_month" not in relations("gold")
        # The source is still loaded, and what the other answer reads is still built.
        jobs = b"".join(v for p, v in left.items() if p.startswith("orchestration/"))
        assert b"ingest/" in jobs and b"gold.revenue_by_month" not in jobs and b"gold.outstanding" in jobs
        assert c.get(f"/api/simple/answers/{other}?locale=en").json()["headline"]["value"]


def test_a_table_somebody_else_reads_stays_with_its_file(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        slug = ready_answer(c)
        (project / "notebooks").mkdir(exist_ok=True)
        (project / "notebooks" / "mine.dpnb").write_text('{"cells": ["SELECT * FROM gold.revenue_by_month"]}')
        assert c.get(f"/api/simple/answers/{slug}/uses").json()["tables"] == []
        assert c.delete(f"/api/simple/answers/{slug}?all=true").status_code == 200
        assert "revenue_by_month" in relations("gold") and (project / "transform/gold/revenue_by_month.sql").is_file()

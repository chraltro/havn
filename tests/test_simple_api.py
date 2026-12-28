"""The simple view API: each endpoint's happy path and permission, drill safety, masking."""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path

import duckdb
import pytest
import yaml
from fastapi.testclient import TestClient

from havn.engine.wizard import sessions
from tests.test_wizard_new_question import connect_sample, start_question, step_to
from tests.test_wizard_new_source import query

SLUG = "revenue-per-customer-per-month"


@contextmanager
def serve(project: Path, auth: bool = True):
    import havn.server.app as server_app
    import havn.server.deps as deps

    deps.reset_shared_conn()
    deps._clear_config_cache()
    deps.invalidate_token_cache()
    server_app.PROJECT_DIR = project
    server_app.AUTH_ENABLED = auth
    try:
        yield TestClient(server_app.app)
    finally:
        deps.reset_shared_conn()


def scaffold(root: Path) -> Path:
    root.mkdir(parents=True)
    (root / "project.yml").write_text(
        "name: shop\ndatabase:\n  path: warehouse.duckdb\nsimple_view:\n  enabled: true\n  locale: en\n"
        "ai:\n  wizard:\n    monthly_token_cap: 1000\n")
    for d in ("ingest", "transform/bronze", "transform/silver", "transform/gold", "metrics", "export"):
        (root / d).mkdir(parents=True)
    duckdb.connect(str(root / "warehouse.duckdb")).close()
    return root


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    """A workspace with the sample company, one confirmed answer with a job, and three users."""
    base = tmp_path_factory.mktemp("simple")
    saved = {k: os.environ.get(k) for k in ("HAVN_DEMO_END_MONTH", "HAVN_REGISTRY_DIR")}
    os.environ["HAVN_DEMO_END_MONTH"] = "2026-11"
    os.environ["HAVN_REGISTRY_DIR"] = str(base / "registry")
    project = scaffold(base / "proj")
    sessions.forget_scan()
    tokens = {}
    with serve(project) as c:
        r = c.post("/api/auth/setup", json={"username": "admin", "password": "adminpass1", "role": "admin"})
        assert r.status_code == 200, r.text
        tokens["admin"] = r.json()["token"]
        c.headers["Authorization"] = f"Bearer {tokens['admin']}"
        for name, role in (("ed", "editor"), ("vi", "viewer")):
            r = c.post("/api/users", json={"username": name, "password": f"{name}pass1234", "role": role})
            assert r.status_code == 200, r.text
            tokens[name] = c.post("/api/auth/login", json={"username": name, "password": f"{name}pass1234"}).json()["token"]
        connect_sample(c)
        body = step_to(c, start_question(c), "continue", {"selected": ["revenue_per_customer_month"]},
                       expect="plan_review")
        body = step_to(c, body, "build", expect="result")
        body = step_to(c, body, "confirm", expect="schedule")
        step_to(c, body, "save", {"selected": "daily"}, expect="question_done")
    yield {"project": project, "tokens": tokens}
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def h(world, who: str) -> dict:
    return {"Authorization": f"Bearer {world['tokens'][who]}"}


def test_config_is_public_and_says_three_things(world):
    with serve(world["project"]) as c:
        r = c.get("/api/simple/config")
        assert r.status_code == 200
        assert r.json() == {"enabled": True, "default_view": "engineer", "locale": "en"}


def test_disabled_simple_view_hides_the_api(tmp_path):
    project = scaffold(tmp_path / "p")
    (project / "project.yml").write_text("name: x\ndatabase:\n  path: warehouse.duckdb\n")
    with serve(project, auth=False) as c:
        assert c.get("/api/simple/config").json()["enabled"] is False
        assert c.get("/api/simple/home").status_code == 404


def test_the_front_page_comes_before_the_numbers_that_have_to_be_worked_out(world):
    from havn.engine.dashboards import remembered

    with serve(world["project"]) as c:
        who = h(world, "admin")
        remembered.clear()
        quick = c.get("/api/simple/home?quick=true", headers=who).json()
        assert quick["pending"] and quick["sources"]
        (card,) = quick["answers"]
        assert card["slug"] == SLUG and card["title"] and card["headline"] is None and card["status"] == "ok"
        # What came early is not what is kept.
        full = c.get("/api/simple/home", headers=who).json()
        assert not full["pending"] and full["answers"][0]["headline"]["value"]
        assert c.get("/api/simple/home?quick=true", headers=who).json() == full


def test_home(world):
    with serve(world["project"]) as c:
        assert c.get("/api/simple/home").status_code == 401
        body = c.get("/api/simple/home", headers=h(world, "admin")).json()
        assert body["workspace"] == {"name": "shop"}
        assert body["can_connect"] and body["can_ask"]
        (src,) = body["sources"]
        assert src["name"] == "demo_accounting" and src["label"] == "Sample company"
        assert src["rows"] > 4000 and src["status"] == "ok" and src["last_sync_at"]
        (ans,) = body["answers"]
        assert ans["slug"] == SLUG and ans["title"] == "Revenue per customer per month"
        assert ans["status"] == "ok", ans
        assert len(ans["preview"]["rows"]) == 5
        # Newest month first, largest customer first within it.
        months = [r[0] for r in ans["preview"]["rows"]]
        assert months[0].startswith("2026-11") and months == sorted(months, reverse=True)
        assert ans["bars"] == []  # a series over time is drawn as one
        assert 0 < len(body["ready"]) <= 4
        assert all(q["text"].endswith("?") and q["id"] != "revenue_per_customer_month" for q in body["ready"])
        head = ans["headline"]
        assert head["metric"] == "customer_revenue" and head["grain"] == "month"
        assert head["period"].startswith("2026-11") and head["previous_period"].startswith("2026-10")
        assert head["value"] == pytest.approx(1230111.78) and head["count"] == 17
        assert head["top"] == {"label": ans["preview"]["rows"][0][1], "value": ans["preview"]["rows"][0][2],
                               "lowest": False, "metric": "customer_revenue"}
        # A card has room for a year; the split over time is in it, and adds up to the figure.
        drawn = head["picture"]
        assert len(head["periods"]) == 13 == len(drawn["rows"]) and drawn["form"] == "stacked"
        assert sum(v for v in drawn["rows"][-1][1:] if v) == pytest.approx(head["value"])
        assert {ch["status"] for ch in ans["checks"]} == {"pass"}
        assert body["open_sessions"] == []

        viewer = c.get("/api/simple/home", headers=h(world, "vi")).json()
        assert not viewer["can_connect"] and not viewer["can_ask"]
        editor = c.get("/api/simple/home", headers=h(world, "ed")).json()
        assert not editor["can_connect"] and editor["can_ask"]


def test_unfinished_work_is_listed_with_what_it_was_about(world):
    from havn.engine.wizard import sessions

    asked = "How   have sales\ndeveloped month by month?"
    for sid, data in (("ws_" + "a" * 12, {"goal": asked}), ("ws_" + "b" * 12, {"goal": "x" * 200}), ("ws_" + "c" * 12, {})):
        sessions.save(world["project"], sessions.Session(id=sid, kind="new_question", user="ed", locale="en", data=data))
    with serve(world["project"]) as c:
        about = {s["id"]: s["about"] for s in c.get("/api/simple/home", headers=h(world, "ed")).json()["open_sessions"]}
    assert about["ws_" + "a" * 12] == "How have sales developed month by month?"
    assert len(about["ws_" + "b" * 12]) == 80 and about["ws_" + "b" * 12].endswith("…")
    assert about["ws_" + "c" * 12] is None


def test_a_ready_question_whose_file_name_is_taken_is_not_offered(world):
    from havn.engine.wizard import library

    with serve(world["project"]) as c:
        first = c.get("/api/simple/home", headers=h(world, "ed")).json()["ready"][0]["id"]
        taken = next(f["path"] for f in library.playbook(first).plan["files"]
                     if not (world["project"] / f["path"]).exists())
        (world["project"] / taken).write_text("SELECT 1 AS something_else")
        try:
            ready = c.get("/api/simple/home", headers=h(world, "ed")).json()["ready"]
        finally:
            (world["project"] / taken).unlink()
        assert ready and first not in [q["id"] for q in ready]


def test_answer_and_check(world):
    with serve(world["project"]) as c:
        r = c.get(f"/api/simple/answers/{SLUG}", headers=h(world, "vi"))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["answer"]["origin"] == "playbook:revenue_per_customer_month"
        assert [col["name"] for col in body["table"]["columns"]] == ["month", "customer_name", "customer_revenue"]
        assert {ch["status"] for ch in body["checks"]} == {"pass"} and body["checked_at"]
        assert all("summary" not in ch for ch in body["checks"])
        assert body["against"] == ["the books"] and body["stale"] is False
        assert "landing.demo_invoice" in body["answer"]["sources"]
        assert body["drill_params"] == ["customer_name", "period"]
        assert body["refresh"] == {"running": False, "failed": False}
        assert body["can"] == {"refresh": False, "delete": False, "rename": False, "ask": False, "explain": False}
        assert body["freshness"]["last_built_at"] and body["freshness"]["last_sync_at"]
        assert c.get("/api/simple/answers/nope", headers=h(world, "vi")).status_code == 404
        assert c.get("/api/simple/answers/..%2Fx", headers=h(world, "vi")).status_code == 404

        r = c.post(f"/api/simple/answers/{SLUG}/check", headers=h(world, "vi"))
        assert r.status_code == 200, r.text
        assert {ch["id"] for ch in r.json()["checks"]} == {"answer_runs", "drill_sums_match", "control_ledger_revenue"}
        assert (world["project"] / f".havn/wizard/checks/{SLUG}.json").is_file()


def test_answer_says_where_it_is_found_outside_the_simple_view(world):
    """The table to open in Excel, Power BI or Tableau for everyone; the file to change for those who may."""
    with serve(world["project"]) as c:
        seen = {who: c.get(f"/api/simple/answers/{SLUG}", headers=h(world, who)).json()["answer"]["outside"]
                for who in ("admin", "ed", "vi")}
        assert seen["vi"] == {"table": "gold.revenue_by_customer_month", "file": None}
        assert seen["admin"] == seen["ed"]
        assert seen["admin"]["table"] == "gold.revenue_by_customer_month"
        file = seen["admin"]["file"]
        assert file and file.endswith(".sql") and "\\" not in file
        assert (world["project"] / file).is_file()

        set_to = c.put("/api/users/ed/attributes", json={"attributes": {"simple_only": "true"}}, headers=h(world, "admin"))
        assert set_to.status_code == 200, set_to.text
        try:
            locked = c.get(f"/api/simple/answers/{SLUG}", headers=h(world, "ed")).json()["answer"]["outside"]
            assert locked == {"table": "gold.revenue_by_customer_month", "file": None}
        finally:
            c.put("/api/users/ed/attributes", json={"attributes": {}}, headers=h(world, "admin"))


def _first_row(c, world) -> dict:
    body = c.get(f"/api/simple/answers/{SLUG}", headers=h(world, "admin")).json()
    names = [col["name"] for col in body["table"]["columns"]]
    return dict(zip(names, body["table"]["rows"][0]))


def test_drill(world):
    with serve(world["project"]) as c:
        row = _first_row(c, world)
        params = {"customer_name": row["customer_name"], "period": row["month"]}
        r = c.get(f"/api/simple/answers/{SLUG}/drill", params=params, headers=h(world, "admin"))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["row_count"] >= 1
        assert body["aggregate_value"] == pytest.approx(row["customer_revenue"], abs=0.005)
        chain = {n["name"]: n for n in body["chain"]}
        assert chain["gold.revenue_by_customer_month"]["kind"] == "model"
        assert chain["gold.revenue_by_customer_month"]["label"].startswith("Revenue excluding VAT")
        assert chain["landing.demo_invoice"]["label"] == "Sample company"
        assert chain["landing.demo_invoice"]["row_count"] > 1000

        bad = c.get(f"/api/simple/answers/{SLUG}/drill", params={**params, "evil": "1"}, headers=h(world, "admin"))
        assert bad.status_code == 400 and "evil" in bad.json()["detail"]
        missing = c.get(f"/api/simple/answers/{SLUG}/drill", params={"customer_name": "x"}, headers=h(world, "admin"))
        assert missing.status_code == 400

        quoted = {"customer_name": "x' OR '1'='1", "period": row["month"]}
        r = c.get(f"/api/simple/answers/{SLUG}/drill", params=quoted, headers=h(world, "admin"))
        assert r.status_code == 200, r.text
        assert r.json()["rows"] == []


def test_viewer_sees_masked_values(world):
    from havn.engine.masking import create_policy
    from havn.server.deps import _get_shared_conn

    with serve(world["project"]) as c:
        row = _first_row(c, world)
        cur = _get_shared_conn().cursor()
        try:
            # The drill filters on customer_name and sorts on the invoice number and date,
            # which a masked column refuses (tested below), so its masked column is is_credit_note.
            for schema, table, column, method in (("gold", "revenue_by_customer_month", "customer_name", "redact"),
                                                  ("silver", "sales_invoices", "is_credit_note", "null")):
                create_policy(cur, schema_name=schema, table_name=table, column_name=column,
                              method=method, exempted_roles=["admin"])
        finally:
            cur.close()
        try:
            body = c.get(f"/api/simple/answers/{SLUG}", headers=h(world, "vi")).json()
            names = {r[1] for r in body["table"]["rows"]}
            assert names == {"***"}
            assert [col["name"] for col in body["table"]["columns"] if col.get("hidden")] == ["customer_name"]
            assert body["headline"]["value"] and body["headline"]["top"] is None
            r = c.get(f"/api/simple/answers/{SLUG}/drill", headers=h(world, "vi"),
                      params={"customer_name": row["customer_name"], "period": row["month"]})
            assert r.status_code == 200, r.text
            drill = r.json()
            at = [col["name"] for col in drill["columns"]].index("is_credit_note")
            assert drill["rows"] and {r[at] for r in drill["rows"]} == {None}
            admin_drill = c.get(f"/api/simple/answers/{SLUG}/drill", headers=h(world, "admin"),
                                params={"customer_name": row["customer_name"], "period": row["month"]}).json()
            assert {r[at] for r in admin_drill["rows"]} <= {True, False} and admin_drill["rows"]
            admin = c.get(f"/api/simple/answers/{SLUG}", headers=h(world, "admin")).json()
            assert row["customer_name"] in {r[1] for r in admin["table"]["rows"]}
            assert not any(col.get("hidden") for col in admin["table"]["columns"])

            create_policy(cur := _get_shared_conn().cursor(), schema_name="silver", table_name="sales_invoices",
                          column_name="customer_name", method="redact", exempted_roles=["admin"])
            cur.close()
            r = c.get(f"/api/simple/answers/{SLUG}/drill", headers=h(world, "vi"),
                      params={"customer_name": "***", "period": row["month"]})
            assert r.status_code == 403 and "masked" in r.json()["detail"]
        finally:
            query("DELETE FROM _havn.masking_policies")


def settled() -> None:
    """Wait for the operation that is running."""
    import time

    from havn.server.routes import pipeline

    for _ in range(600):
        if not pipeline._pipeline_state["running"]:
            break
        time.sleep(0.05)


def test_refresh_runs_the_job(world):
    with serve(world["project"]) as c:
        assert c.post(f"/api/simple/answers/{SLUG}/refresh", headers=h(world, "vi")).status_code == 403
        assert c.patch(f"/api/simple/answers/{SLUG}", json={"title": "x"}, headers=h(world, "vi")).status_code == 403
        # Whoever may read the answer can see how its update goes, without the numbers being read.
        state = c.get(f"/api/simple/answers/{SLUG}/refresh", headers=h(world, "vi"))
        assert state.json() == {"running": False, "failed": False}
        r = c.post(f"/api/simple/answers/{SLUG}/refresh", headers=h(world, "ed"))
        assert r.status_code == 200, r.text
        assert r.json()["job"] == "simple-demo_accounting"
        settled()


def test_visibility(world):
    with serve(world["project"]) as c:
        assert c.get("/api/simple/sources/demo_accounting/visibility", headers=h(world, "ed")).status_code == 403
        r = c.get("/api/simple/sources/demo_accounting/visibility", headers=h(world, "admin"))
        assert r.status_code == 200, r.text
        tables = r.json()["tables"]
        decisions = {f"{t['schema']}.{t['name']}": {col["name"]: col["visible"] for col in t["columns"]}
                     for t in tables}
        assert decisions["landing.demo_customer"]["name"] is False
        assert c.get("/api/simple/sources/nope/visibility", headers=h(world, "admin")).status_code == 404

        incomplete = {k: dict(v) for k, v in decisions.items()}
        incomplete["landing.demo_customer"].pop("name")
        r = c.put("/api/simple/sources/demo_accounting/visibility", json={"decisions": incomplete},
                  headers=h(world, "admin"))
        assert r.status_code == 400 and "decisions" in r.json()["field_errors"]

        decisions["landing.demo_customer"]["name"] = True
        r = c.put("/api/simple/sources/demo_accounting/visibility", json={"decisions": decisions},
                  headers=h(world, "admin"))
        assert r.status_code == 200, r.text
        assert query("SELECT visible FROM _havn.ai_column_visibility WHERE schema_name = 'bronze' "
                     "AND table_name = 'acc_customer' AND column_name = 'customer_name'") == [(True,)]
        decisions["landing.demo_customer"]["name"] = False
        c.put("/api/simple/sources/demo_accounting/visibility", json={"decisions": decisions}, headers=h(world, "admin"))
        assert query("SELECT visible FROM _havn.ai_column_visibility WHERE schema_name = 'bronze' "
                     "AND table_name = 'acc_customer' AND column_name = 'customer_name'") == [(False,)]


def test_tables_loaded_outside_the_wizard(world):
    def tables(who):
        got = c.get("/api/simple/tables", headers=h(world, who)).json()
        return {f"{t['schema']}.{t['name']}": t for t in got["tables"]}, got["can_decide"]

    with serve(world["project"]) as c:
        before, _ = tables("admin")
        assert before and all(t["source"] == "demo_accounting" and t["undecided"] == 0 for t in before.values()), before
        query("CREATE TABLE landing.\"Budsjett 2026\" AS SELECT 'Kari' AS kontaktperson, 5 AS belop")
        query("CREATE VIEW bronze.budsjett AS SELECT * FROM landing.\"Budsjett 2026\"")
        query("CREATE TABLE landing.gone AS SELECT 1 AS x")
        query("CREATE VIEW bronze.broken AS SELECT * FROM landing.gone")
        query("DROP TABLE landing.gone")
        try:
            assert c.get("/api/simple/tables").status_code == 401
            seen, can_decide = tables("vi")
            assert not can_decide
            assert seen["bronze.budsjett"] == {"schema": "bronze", "name": "budsjett", "source": None, "columns": 2, "undecided": 0}
            at = "/api/simple/sources/landing.Budsjett%202026/visibility"
            assert c.get(at, headers=h(world, "ed")).status_code == 403
            (table,) = c.get(at, headers=h(world, "admin")).json()["tables"]
            assert table["row_count"] == 1
            assert {col["name"]: col["visible"] for col in table["columns"]} == {"kontaktperson": False, "belop": True}
            # What is shown is a suggestion until it is saved, and hidden from the model meanwhile.
            assert all(col["undecided"] for col in table["columns"])
            assert c.put(at, json={"decisions": {}}, headers=h(world, "admin")).status_code == 400
            chosen = {"landing.Budsjett 2026": {"kontaktperson": False, "belop": True}}
            r = c.put(at, json={"decisions": chosen}, headers=h(world, "admin"))
            assert r.status_code == 200 and not any("undecided" in col for col in r.json()["tables"][0]["columns"])
            seen, _ = tables("admin")
            assert seen["landing.Budsjett 2026"]["undecided"] == 0 and seen["bronze.budsjett"]["undecided"] == 0

            assert c.get("/api/simple/sources/bronze.broken/visibility", headers=h(world, "admin")).status_code == 409
            # A source's own tables are decided on under the source, and other schemas not at all.
            for name in ("landing.demo_customer", "gold.revenue_per_customer_month", "_havn.users"):
                assert c.get(f"/api/simple/sources/{name}/visibility", headers=h(world, "admin")).status_code == 404
        finally:
            query("DROP VIEW bronze.budsjett")
            query("DROP VIEW bronze.broken")
            query("DROP TABLE landing.\"Budsjett 2026\"")


def test_usage(world):
    with serve(world["project"]) as c:
        assert c.get("/api/simple/usage", headers=h(world, "ed")).status_code == 403
        body = c.get("/api/simple/usage", headers=h(world, "admin")).json()
        assert body["cap"] == 1000 and body["tokens"] == 0 and body["cap_reached"] is False
        assert body["models"] == []


def test_settings_and_inviting_a_person(world, caplog):
    with serve(world["project"]) as c:
        assert c.get("/api/simple/settings", headers=h(world, "ed")).json() == {"can_manage": False, "logins": True}
        assert c.post("/api/simple/people", json={"username": "x"}, headers=h(world, "ed")).status_code == 403
        got = c.get("/api/simple/settings", headers=h(world, "admin")).json()
        assert got["logins"] and {p["username"]: p["may"] for p in got["people"]} == {"admin": "connect", "ed": "ask", "vi": "see"}
        assert got["usage"]["cap"] == 1000 and got["model"]["name"] and "password" not in str(got["people"])

        for bad, word in (("", "Write"), ("kåre", "letters"), ("ED", "taken")):
            r = c.post("/api/simple/people?locale=en", json={"username": bad}, headers=h(world, "admin"))
            assert r.status_code == 400 and word in r.json()["field_errors"]["username"]
        assert c.post("/api/simple/people", json={"username": "y", "may": "root"}, headers=h(world, "admin")).status_code == 422

        r = c.post("/api/simple/people", json={"username": "ola", "name": "Ola", "may": "ask", "simple_only": True}, headers=h(world, "admin"))
        assert r.status_code == 200, r.text
        password = r.json()["password"]
        token = c.post("/api/auth/login", json={"username": "ola", "password": password}).json()["token"]
        mine = {"Authorization": f"Bearer {token}"}
        assert c.get("/api/simple/home", headers=mine).json()["can_ask"] is True
        assert c.get("/api/tables", headers=mine).status_code == 403, "the engineer view is closed to them"
        assert password not in c.get("/api/simple/settings", headers=h(world, "admin")).text + caplog.text
        log = query("SELECT detail FROM _havn.audit_log WHERE action = 'user_create' AND resource = 'ola'")
        assert log == [("role=editor simple_only=true",)]
        assert password not in str(query("SELECT * FROM _havn.users")) + str(query("SELECT * FROM _havn.audit_log"))

        def change(current, new):
            return c.put("/api/simple/password?locale=en", json={"current": current, "new": new}, headers=mine)

        other = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'username': 'ola', 'password': password}).json()['token']}"}
        assert "not the password" in change("guess", "a better password").json()["field_errors"]["current"]
        assert "at least 8" in change(password, "short").json()["field_errors"]["new"]
        assert change(password, "a better password").status_code == 200
        assert c.get("/api/simple/home", headers=mine).status_code == 200
        assert c.get("/api/simple/home", headers=other).status_code == 401, "their other sessions end"
        assert c.post("/api/auth/login", json={"username": "ola", "password": password}).status_code == 401
        assert c.post("/api/auth/login", json={"username": "ola", "password": "a better password"}).status_code == 200
        assert "a better password" not in str(query("SELECT * FROM _havn.audit_log")) + caplog.text
        guesses = [change("guess", "yet another one").status_code for _ in range(30)]
        assert guesses[0] == 400 and guesses[-1] == 429, "a borrowed session cannot try passwords for ever"
    # The first login of a server is its administrator's, made at setup.
    with serve(world["project"], auth=False) as c:
        assert c.get("/api/simple/settings").json()["logins"] is False
        assert c.post("/api/simple/people", json={"username": "first"}).status_code == 409
        assert c.put("/api/simple/password", json={"current": "x", "new": "a better password"}).status_code == 409


def test_delete_keeps_the_models(world):
    project = world["project"]
    with serve(project) as c:
        assert c.delete(f"/api/simple/answers/{SLUG}", headers=h(world, "vi")).status_code == 403
        r = c.delete(f"/api/simple/answers/{SLUG}", headers=h(world, "ed"))
        assert r.status_code == 200
        assert not (project / f"simple/answers/{SLUG}.yml").exists()
        assert (project / "transform/gold/revenue_by_customer_month.sql").is_file()
        assert (project / "metrics/customer_revenue.yml").is_file()
        assert yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
        assert query("SELECT count(*) FROM gold.revenue_by_customer_month")[0][0] > 0
        assert c.get(f"/api/simple/answers/{SLUG}", headers=h(world, "ed")).status_code == 404
        assert c.get("/api/simple/home", headers=h(world, "ed")).json()["answers"] == []

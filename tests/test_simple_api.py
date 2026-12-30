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
from havn.together import sign_in
from tests.test_wizard_new_question import connect_sample, start_question, step_to
from tests.test_wizard_new_source import query

SLUG = "revenue-per-customer-per-month"


@contextmanager
def serve(project: Path, auth: bool = True):
    import havn.server.app as server_app
    import havn.server.deps as deps

    deps.reset_shared_conn()
    deps.clear_config_cache()
    sign_in.invalidate_token_cache()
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
    (project / "simple").mkdir(exist_ok=True)
    (project / "simple" / "settings.yml").write_text("plan_first: true\n")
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
        step_to(c, body, "confirm", expect="question_done")
    # These logins are not the ones a test makes, also when it is the first to run.
    sign_in._login_attempts.clear()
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


def test_the_menu_leads_to_nothing_that_is_empty(world):
    with serve(world["project"]) as c:
        assert c.get("/api/simple/menu").status_code == 401
        for who in ("admin", "vi"):
            before = c.get("/api/simple/menu", headers=h(world, who)).json()
            assert before == {"answers": True, "dashboards": False, "reports": False}
            assert c.get("/api/simple/home", headers=h(world, who)).json()["made"] == before
        made = c.post("/api/simple/dashboards", json={"title": "Sales"}, headers=h(world, "admin")).json()["id"]
        try:
            assert c.get("/api/simple/menu", headers=h(world, "vi")).json()["dashboards"]
        finally:
            assert c.delete(f"/api/simple/dashboards/{made}", headers=h(world, "admin")).status_code == 200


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
    for sid, data in (("ws_" + "a" * 12, {"goal": asked}), ("ws_" + "b" * 12, {"goal": "x" * 200}), ("ws_" + "c" * 12, {}),
                      ("ws_" + "d" * 12, {"goal": "Hvem har flest vakter med fravær? Vis navn"})):
        sessions.save(world["project"], sessions.Session(id=sid, kind="new_question", user="ed", locale="en", data=data))
    with serve(world["project"]) as c:
        about = {s["id"]: s["about"] for s in c.get("/api/simple/home", headers=h(world, "ed")).json()["open_sessions"]}
    assert about["ws_" + "a" * 12] == "How have sales developed month by month?"
    assert len(about["ws_" + "b" * 12]) == 80 and about["ws_" + "b" * 12].endswith("…")
    assert about["ws_" + "c" * 12] is None
    assert about["ws_" + "d" * 12] is None, "what is hidden about people is not on the front page"


def test_unfinished_work_about_hidden_columns_does_not_say_what(world):
    from havn.engine.ai.gate import forget_visibility, set_visibility
    from havn.engine.wizard import sessions

    with duckdb.connect(str(world["project"] / "warehouse.duckdb")) as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS landing; CREATE TABLE landing.vakter AS SELECT 'Ola' AS navn, 'Syk' AS aarsak, 7.5 AS timer")
        set_visibility(conn, "landing", "vakter", {"navn": False, "aarsak": False, "timer": True}, "ed", people=[])
    reads = {"answer": {}, "files": [{"path": "transform/gold/x.sql", "content": "SELECT aarsak, count(*) FROM landing.vakter GROUP BY 1"}]}
    for sid, data in (("ws_" + "a" * 12, {"goal": "Hvem var borte? Vis navn, takk"}), ("ws_" + "b" * 12, {"goal": "Hvor mange var borte", "plan": reads}),
                      ("ws_" + "c" * 12, {"goal": "Hvor mange timer per uke?"})):
        sessions.save(world["project"], sessions.Session(id=sid, kind="new_question", user="ed", locale="nb", data=data))
    with serve(world["project"]) as c:
        there = {s["id"]: s for s in c.get("/api/simple/home", headers=h(world, "ed")).json()["open_sessions"]}
    for sid in ("ws_" + "a" * 12, "ws_" + "b" * 12):
        assert there[sid]["about"] is None and there[sid]["private"]
    assert there["ws_" + "c" * 12]["about"] == "Hvor mange timer per uke?"
    with duckdb.connect(str(world["project"] / "warehouse.duckdb")) as conn:  # the other tests share the warehouse
        conn.execute("DROP TABLE landing.vakter")
        forget_visibility(conn, [("landing", "vakter")], "ed")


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
        assert body["can"] == {"refresh": False, "delete": False, "rename": False, "ask": False, "reveal": False, "explain": False, "share": False, "mail": False}
        assert body["freshness"]["last_built_at"] and body["freshness"]["last_sync_at"]
        assert c.get("/api/simple/answers/nope", headers=h(world, "vi")).status_code == 404
        assert c.get("/api/simple/answers/..%2Fx", headers=h(world, "vi")).status_code == 404

        r = c.post(f"/api/simple/answers/{SLUG}/check", headers=h(world, "vi"))
        assert r.status_code == 200, r.text
        assert {ch["id"] for ch in r.json()["checks"]} == {"answer_runs", "drill_sums_match", "control_ledger_revenue"}
        assert (world["project"] / f".havn/wizard/checks/{SLUG}.json").is_file()


def test_a_check_from_before_the_last_build_is_done_again_and_not_told(world):
    """"Differs by -875,952.66" stood beside the right figure until somebody opened the answer."""
    import json

    path = world["project"] / f".havn/wizard/checks/{SLUG}.json"
    before = path.read_text(encoding="utf-8")
    stored = json.loads(before)
    stored["checks"][0].update(status="fail", detail="The answer gives 1, the control gives 2")
    card = lambda c: next(a for a in c.get("/api/simple/home", headers=h(world, "ed")).json()["answers"] if a["slug"] == SLUG)  # noqa: E731
    try:
        with serve(world["project"]) as c:
            path.write_text(json.dumps(stored), encoding="utf-8")
            assert card(c)["status"] == "failed"
            path.write_text(json.dumps({**stored, "built_at": "2020-01-01T00:00:00"}), encoding="utf-8")
            assert card(c)["status"] == "stale", "the front page has a stale answer checked again"
    finally:
        path.write_text(before, encoding="utf-8")


def test_the_page_says_that_a_year_in_the_text_has_passed(world):
    path = world["project"] / "simple" / "answers" / f"{SLUG}.yml"
    before = path.read_text(encoding="utf-8")
    try:
        with serve(world["project"]) as c:
            assert c.get(f"/api/simple/answers/{SLUG}", headers=h(world, "ed")).json()["changed"] is None
            answer = yaml.safe_load(before)
            answer.update(created_at="2025-06-01T00:00:00+00:00", changed_at="2025-06-01T00:00:00+00:00", assumptions={"en": ["This year is 2025."]})
            path.write_text(yaml.safe_dump(answer, allow_unicode=True), encoding="utf-8")
            told = c.get(f"/api/simple/answers/{SLUG}?locale=en", headers=h(world, "ed")).json()["changed"]
        assert told["year"] == 2026 and told["models"] == [] and "years that grow old" in told["ask"]
    finally:
        path.write_text(before, encoding="utf-8")


def test_what_moved_since_a_reader_last_looked(world):
    from havn.server.deps import get_shared_conn

    with serve(world["project"]) as c:
        def look(who, **more):
            r = c.get("/api/simple/moved", params={"answer": [SLUG, "not-there"], "locale": "en", **more}, headers=h(world, who))
            assert r.status_code == 200, r.text
            return r.json()["moved"]

        assert look("vi") == [] and look("vi", new=True) == []
        before = get_shared_conn().cursor().execute(
            "SELECT customer_name, invoice_month, revenue FROM gold.revenue_by_customer_month ORDER BY 2, 1 LIMIT 1").fetchone()
        change = "UPDATE gold.revenue_by_customer_month SET revenue = revenue + ? WHERE customer_name = ? AND invoice_month = ?"
        get_shared_conn().cursor().execute(change, [1000, before[0], before[1]])
        try:
            (found,) = look("vi", new=True)
            (row,) = found["rows"]
            assert str(row[0]).startswith(str(before[1])[:10]) and row[1] == before[0] and round(row[3] - row[2], 2) == 1000
            assert found["total"] is None, "the newest month is as it was"
            assert [col["name"] for col in found["columns"]] == ["month", "customer_name"]
            assert look("vi", new=True) == [] and look("vi") == [found]
            assert look("ed") == [], "it was not there before"
        finally:
            get_shared_conn().cursor().execute(change, [-1000, before[0], before[1]])
        assert c.get("/api/simple/moved", params={"answer": SLUG}).status_code == 401


def test_what_was_seen_goes_with_the_answer(world):
    """A new answer can get the name of one that was deleted, and nobody has seen that one."""
    from havn.server.deps import get_shared_conn

    folder = world["project"] / "simple" / "answers"
    (folder / "copy-of-it.yml").write_text((folder / f"{SLUG}.yml").read_text(encoding="utf-8"), encoding="utf-8")
    with serve(world["project"]) as c:
        run = get_shared_conn().cursor().execute
        seen = lambda: {r[0] for r in run("SELECT slug FROM _havn.numbers_seen").fetchall()}  # noqa: E731
        c.get("/api/simple/moved", params={"answer": [SLUG, "copy-of-it"]}, headers=h(world, "ed"))
        assert {SLUG, "copy-of-it"} <= seen()
        assert c.delete("/api/simple/answers/copy-of-it", headers=h(world, "ed")).status_code == 200
        assert SLUG in seen() and "copy-of-it" not in seen()
        # One that went away together with its source.
        run("INSERT INTO _havn.numbers_seen (username, slug, numbers) VALUES ('ed', 'gone', '{}')")
        c.get("/api/simple/moved", params={"answer": [SLUG]}, headers=h(world, "vi"))
        assert SLUG in seen() and "gone" not in seen()


def test_an_administrator_sees_a_page_as_its_reader_does(world):
    """With the reader's rows, and with nothing that can be changed on the way."""
    from havn.server.deps import get_shared_conn
    from havn.together import view_as

    def seen_as(who, said):
        return {**h(world, who), view_as.HEADER: said}

    view_as._logged.clear()
    page = f"/api/simple/answers/{SLUG}"
    with serve(world["project"]) as c:
        rows = lambda headers: c.get(page, headers=headers).json()["table"]["rows"]  # noqa: E731
        name = rows(h(world, "admin"))[0][1]
        made = c.post("/api/governance/row-policies", headers=h(world, "admin"), json={
            "name": "one customer", "schema_name": "gold", "table_name": "revenue_by_customer_month",
            "filter_sql": "customer_name = '" + name.replace("'", "''") + "'", "applies_to_users": ["vi"]})
        assert made.status_code == 200, made.text
        try:
            as_vi = rows(seen_as("admin", "user:vi"))
            assert as_vi == rows(h(world, "vi")) and {r[1] for r in as_vi} == {name}
            assert len(rows(seen_as("admin", "role:viewer"))) == len(rows(h(world, "admin"))) > len(as_vi)
        finally:
            c.delete(f"/api/governance/row-policies/{made.json()['id']}", headers=h(world, "admin"))

        me = c.get("/api/auth/me", headers=seen_as("admin", "user:vi")).json()
        assert (me["username"], me["role"], me["viewed_by"]) == ("vi", "viewer", "admin")
        home = c.get("/api/simple/home", headers=seen_as("admin", "role%3Aviewer")).json()
        assert not home["can_ask"] and not home["can_connect"] and home["open_sessions"] == []

        # What a person saw last is theirs, and stays as it was.
        kept = "SELECT * FROM _havn.numbers_seen WHERE username = 'vi' ORDER BY ALL"
        before = get_shared_conn().cursor().execute(kept).fetchall()
        get_shared_conn().cursor().execute("UPDATE gold.revenue_by_customer_month SET revenue = revenue + 7")
        assert c.get("/api/simple/moved", params={"answer": SLUG}, headers=seen_as("admin", "user:vi")).json() == {"moved": []}
        get_shared_conn().cursor().execute("UPDATE gold.revenue_by_customer_month SET revenue = revenue - 7")
        assert get_shared_conn().cursor().execute(kept).fetchall() == before

        logged = c.get("/api/audit", params={"action": "view_as"}, headers=h(world, "admin")).json()
        entries = logged["entries"] if isinstance(logged, dict) else logged
        assert sorted(e["resource"] for e in entries) == ["role:viewer", "user:vi"] and {e["user"] for e in entries} == {"admin"}


@pytest.mark.parametrize("method,path", [
    ("DELETE", f"/api/simple/answers/{SLUG}"), ("POST", f"/api/simple/answers/{SLUG}/refresh"), ("POST", "/api/query"),
    ("PUT", "/api/simple/password"), ("POST", "/api/auth/users"), ("GET", "/api/users"), ("GET", "/api/simple/settings"),
    ("GET", "/api/secrets"), ("GET", "/api/simple/exports"), ("POST", "/api/wizard/sessions"),
])
def test_nothing_else_is_open_while_looking_as_somebody_else(world, method, path):
    from havn.together import view_as

    with serve(world["project"]) as c:
        r = c.request(method, path, json={}, headers={**h(world, "admin"), view_as.HEADER: "user:ed"})
        assert r.status_code == 403 and r.json()["detail"] == view_as.CLOSED


def test_only_an_administrator_looks_as_somebody_else(world):
    """The header can take away and never give."""
    from havn.engine.governance.viewer import AGENT_HEADER
    from havn.together import view_as

    page = f"/api/simple/answers/{SLUG}"
    with serve(world["project"]) as c:
        for who in ("ed", "vi"):
            for said in ("user:admin", "role:editor", "user:vi"):
                assert c.get(page, headers={**h(world, who), view_as.HEADER: said}).status_code == 403
        assert c.get(page, headers={view_as.HEADER: "user:admin"}).status_code == 401
        assert c.get(page, headers={**h(world, "admin"), AGENT_HEADER: "1", view_as.HEADER: "user:vi"}).status_code == 403
        for said in ("role:admin", "user:nobody", "vi", "user:"):
            assert c.get(page, headers={**h(world, "admin"), view_as.HEADER: said}).status_code == 404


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


def test_a_number_that_is_not_made_of_rows_opens_how_it_is_worked_out(world):
    import yaml

    folder = world["project"] / "simple" / "answers"
    a = yaml.safe_load((folder / f"{SLUG}.yml").read_text(encoding="utf-8"))
    a["drill"] = {"sql": "SELECT customer_name, LENGTH(customer_name) AS letters FROM gold.revenue_by_customer_month "
                         "WHERE customer_name IS NOT DISTINCT FROM $customer_name",
                  "params": ["customer_name"], "measure_column": "letters", "aggregate": "max"}
    a["steps"] = {"nb": ["Teller bokstavene i navnet."], "en": ["Counts the letters in the name."]}
    copy = folder / "letters-per-customer.yml"
    copy.write_text(yaml.safe_dump({**a, "slug": "letters-per-customer"}, allow_unicode=True), encoding="utf-8")
    try:
        with serve(world["project"]) as c:
            name = _first_row(c, world)["customer_name"]

            def drill():
                r = c.get("/api/simple/answers/letters-per-customer/drill", params={"customer_name": name, "locale": "en"}, headers=h(world, "admin"))
                assert r.status_code == 200, r.text
                return r.json()

            body = drill()
            assert body["aggregate_value"] == len(name)
            assert body["steps"] == ["Counts the letters in the name."]
            assert body["rows"] == [] and body["row_count"] == 0 and body["chain"] == []
            # A sum is made of its rows.
            a["drill"]["aggregate"] = "sum"
            copy.write_text(yaml.safe_dump({**a, "slug": "letters-per-customer"}, allow_unicode=True), encoding="utf-8")
            body = drill()
            assert body["rows"] and "steps" not in body and body["sql"].startswith("SUM(")
    finally:
        copy.unlink()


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
        # Drawn from the source to the number: each has a few words of its own, and those it is made from.
        assert len({n["short"] for n in body["chain"]}) == len(body["chain"]) and not any("landing." in n["short"] for n in body["chain"])
        assert chain["landing.demo_invoice"]["from"] == [] and all(f in chain for n in body["chain"] for f in n["from"])
        assert chain["gold.revenue_by_customer_month"]["from"]
        assert body["made"]["how"] == "sum" and body["made"]["column"] in [x["name"] for x in body["columns"]]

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
    from havn.server.deps import get_shared_conn

    with serve(world["project"]) as c:
        row = _first_row(c, world)
        cur = get_shared_conn().cursor()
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

            create_policy(cur := get_shared_conn().cursor(), schema_name="silver", table_name="sales_invoices",
                          column_name="customer_name", method="redact", exempted_roles=["admin"])
            cur.close()
            r = c.get(f"/api/simple/answers/{SLUG}/drill", headers=h(world, "vi"),
                      params={"customer_name": "***", "period": row["month"]})
            assert r.status_code == 403 and "a column that is hidden" in r.json()["detail"]
        finally:
            query("DELETE FROM _havn.masking_policies")


def test_what_is_hidden_from_everybody_is_stars_until_an_administrator_asks_for_this_page(world):
    at = "/api/simple/sources/demo_accounting/visibility"
    with serve(world["project"]) as c:
        name = _first_row(c, world)["customer_name"]
        before = c.get(at, headers=h(world, "admin")).json()["tables"]
        choice = {"decisions": {f"{t['schema']}.{t['name']}": {col["name"]: col["visible"] for col in t["columns"]} for t in before}}
        seen = {f"{t['schema']}.{t['name']}": [col["name"] for col in t["columns"] if col.get("people")] for t in before}
        assert any("name" in cols for cols in seen.values()), "a customer's name is for people from the start"
        try:
            assert c.put(at, json={**choice, "people": {}}, headers=h(world, "admin")).status_code == 200
            for who in ("admin", "ed", "vi"):
                r = c.get(f"/api/simple/answers/{SLUG}", headers=h(world, who))
                assert name not in r.text and len({row[1] for row in r.json()["table"]["rows"]}) > 1
                body = r.json()
                assert body["hidden"] and body["shut"] is None and body["can"]["reveal"] is (who == "admin")
                home = c.get("/api/simple/home", headers=h(world, who))
                assert home.status_code == 200 and name not in home.text
            assert c.get(f"/api/simple/answers/{SLUG}?reveal=1", headers=h(world, "ed")).status_code == 403
            assert query("SELECT count(*) FROM _havn.audit_log WHERE action = 'hidden_values_shown'") == [(0,)]
            shown = c.get(f"/api/simple/answers/{SLUG}?reveal=1", headers=h(world, "admin"))
            assert name in shown.text
            assert query("SELECT \"user\", resource FROM _havn.audit_log WHERE action = 'hidden_values_shown'") == [("admin", f"answer:{SLUG}")]
            # For that reading only.
            assert name not in c.get(f"/api/simple/answers/{SLUG}", headers=h(world, "admin")).text
            # With the amounts hidden too there is nothing left to show, and the page says who did it.
            none = {table: {c: seen and "amount" not in c for c, seen in cols.items()} for table, cols in choice["decisions"].items()}
            moved = lambda: c.get("/api/simple/moved", params={"answer": SLUG}, headers=h(world, "vi")).json()["moved"]  # noqa: E731
            moved()
            assert c.put(at, json={"decisions": none, "people": {}}, headers=h(world, "admin")).status_code == 200
            empty = c.get(f"/api/simple/answers/{SLUG}", headers=h(world, "vi"))
            assert empty.json().get("shut") == {"by": "admin"}, empty.text
            # A number that goes by another name than the column it is made of is hidden with it, and has not changed.
            assert {col["name"] for col in empty.json()["table"]["columns"] if col.get("hidden")} >= set(empty.json()["headline"]["metric"].split())
            assert moved() == []
            board = c.post("/api/simple/dashboards", json={"title": "Hidden", "answer": SLUG}, headers=h(world, "ed"))
            assert board.status_code == 200, board.text
            tile = next(x for x in c.get(f"/api/simple/dashboards/{board.json()['id']}", headers=h(world, "ed")).json()["tiles"] if x["answer"] == SLUG)
            assert (tile["problem"], tile["hidden_by"], tile["value"]) == ("hidden", "admin", None)
        finally:
            assert c.put(at, json={**choice, "people": seen}, headers=h(world, "admin")).status_code == 200
        assert name in c.get(f"/api/simple/answers/{SLUG}", headers=h(world, "vi")).text


def settled() -> None:
    """Wait for the operation that is running."""
    import time

    from havn.server.routes import pipeline

    for _ in range(600):
        if not pipeline.pipeline_state["running"]:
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
            assert seen["bronze.budsjett"] == {"schema": "bronze", "name": "budsjett", "label": "Budsjett", "source": None, "columns": 2, "undecided": 0}
            at = "/api/simple/sources/landing.Budsjett%202026/visibility"
            assert c.get(at, headers=h(world, "ed")).status_code == 403
            (table,) = c.get(at, headers=h(world, "admin")).json()["tables"]
            assert table["row_count"] == 1
            assert {col["name"]: col["visible"] for col in table["columns"]} == {"kontaktperson": False, "belop": True}
            # What is shown is a suggestion until it is saved, and hidden from the model meanwhile.
            assert all(col["undecided"] for col in table["columns"])
            # A masked column is not a choice, on the page as in the list.
            mask = c.post("/api/masking/policies", headers=h(world, "admin"), json={
                "schema_name": "landing", "table_name": "Budsjett 2026", "column_name": "belop", "method": "null"})
            assert mask.status_code == 200, mask.text
            (masked,) = c.get(at, headers=h(world, "admin")).json()["tables"]
            assert sum("undecided" in col for col in masked["columns"]) == tables("admin")[0]["landing.Budsjett 2026"]["undecided"] == 1
            assert c.delete(f"/api/masking/policies/{mask.json()['id']}", headers=h(world, "admin")).status_code == 200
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
        assert body["cap"] == 1000 and body["tokens"] == body["questions"] == 0 and body["cap_reached"] is False
        assert body["models"] == []


def test_settings_and_inviting_a_person(world, caplog):
    with serve(world["project"]) as c:
        assert c.get("/api/simple/settings", headers=h(world, "ed")).json() == {"can_manage": False, "logins": True}
        group = "/api/simple/settings/house?locale=nb"
        assert c.put(group, json={"smallest_group": 3}, headers=h(world, "ed")).status_code == 403
        assert c.put(group, json={"smallest_group": 3}, headers=h(world, "admin")).json()["smallest_group"] == 3
        r = c.put(group, json={"smallest_group": 900}, headers=h(world, "admin"))
        assert r.status_code == 400 and r.json()["field_errors"] == {"smallest_group": "Skriv et helt tall fra 0 til 100."}
        assert c.get("/api/simple/rules", headers=h(world, "admin")).json()["house"]["smallest_group"] == 3
        assert c.post("/api/simple/people", json={"username": "x"}, headers=h(world, "ed")).status_code == 403
        got = c.get("/api/simple/settings", headers=h(world, "admin")).json()
        assert got["logins"] and {p["username"]: p["may"] for p in got["people"]} == {"admin": "connect", "ed": "ask", "vi": "see"}
        code = lambda who: next(p["code"] for p in c.get("/api/simple/settings", headers=h(world, "admin")).json()["people"] if p["username"] == who)  # noqa: E731
        assert code("ed") is True, "an editor runs code, and so reads what is hidden"
        for limit in ("no_python", "simple_only"):
            assert c.put("/api/users/ed/attributes", json={"attributes": {limit: True}}, headers=h(world, "admin")).status_code == 200
            assert code("ed") is False
        assert c.put("/api/users/ed/attributes", json={"attributes": {}}, headers=h(world, "admin")).status_code == 200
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
        home = c.get("/api/simple/home", headers=mine).json()
        assert home["can_ask"] is True and home["given_password"] is True
        assert c.get("/api/tables", headers=mine).status_code == 403, "the engineer view is closed to them"
        assert password not in c.get("/api/simple/settings", headers=h(world, "admin")).text + caplog.text
        log = query("SELECT detail FROM _havn.audit_log WHERE action = 'user_create' AND resource = 'ola'")
        assert log == [("role=editor simple_only=true",)]
        assert password not in str(query("SELECT * FROM _havn.users")) + str(query("SELECT * FROM _havn.audit_log"))

        # Another administrator changes what a person may do, from the same page, and it applies at once.
        may = lambda who, what, by: c.put(f"/api/simple/people/{who}", json={"may": what}, headers=h(world, by))  # noqa: E731
        assert may("ola", "see", "ed").status_code == 403 and may("nobody", "see", "admin").status_code == 404
        assert may("ola", "see", "admin").status_code == 200
        assert c.get("/api/simple/home", headers=mine).json()["can_ask"] is False
        assert c.get("/api/tables", headers=mine).status_code == 403, "still kept to the simple view"
        assert may("ola", "ask", "admin").status_code == 200 and may("admin", "see", "admin").status_code == 409
        assert query("SELECT \"user\", detail FROM _havn.audit_log WHERE action = 'user_update' AND resource = 'ola' ORDER BY id") == [
            ("admin", "role=viewer (was editor)"), ("admin", "role=editor (was viewer)")]

        def change(current, new):
            return c.put("/api/simple/password?locale=en", json={"current": current, "new": new}, headers=mine)

        other = {"Authorization": f"Bearer {c.post('/api/auth/login', json={'username': 'ola', 'password': password}).json()['token']}"}
        assert "not the password" in change("guess", "a better password").json()["field_errors"]["current"]
        assert "at least 8" in change(password, "short").json()["field_errors"]["new"]
        assert change(password, "a better password").status_code == 200
        assert "given_password" not in c.get("/api/simple/home", headers=mine).json(), "it is their own now"
        assert c.get("/api/tables", headers=mine).status_code == 403, "and the limit is as it was"
        assert c.get("/api/simple/home", headers=other).status_code == 401, "their other sessions end"
        assert c.post("/api/auth/login", json={"username": "ola", "password": password}).status_code == 401
        assert c.post("/api/auth/login", json={"username": "ola", "password": "a better password"}).status_code == 200
        assert "a better password" not in str(query("SELECT * FROM _havn.audit_log")) + caplog.text
        guesses = [change("guess", "yet another one").status_code for _ in range(30)]
        assert guesses[0] == 400 and guesses[-1] == 429, "a borrowed session cannot try passwords for ever"

        remove = lambda who, by: c.delete(f"/api/simple/people/{who}", headers=h(world, by)).status_code  # noqa: E731
        assert (remove("ola", "ed"), remove("nobody", "admin"), remove("admin", "admin"), remove("ola", "admin")) == (403, 404, 409, 200)
        assert c.get("/api/simple/home", headers=mine).status_code == 401, "a login that is taken away ends at once"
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


def test_each_number_of_an_answer_has_its_line_of_sql(monkeypatch):
    from havn.server.routes.simple import answers

    monkeypatch.setattr(answers, "line_of", lambda a, m: {"stops": "COUNT(*)", "wait": "AVG(wait)"}.get(m))
    assert answers._lines({"spec": {"metrics": ["stops"]}}) == "COUNT(*)"
    assert answers._lines({"spec": {"metrics": ["stops", "wait"], "order_by": ["wait desc"]}}) == "AVG(wait) AS wait\nCOUNT(*) AS stops"
    assert answers._lines({"spec": {"metrics": []}}) is None

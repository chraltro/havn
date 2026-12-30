"""A column turned off in the simple view is masked everywhere else, and only by the policy made for it."""

from __future__ import annotations

import json

import duckdb
import pytest

from havn.engine.ai import gate
from havn.engine.database import ensure_meta_table
from havn.engine.governance.catalog import clear_cache
from havn.engine.masking import create_policy, delete_policy, load_policies, update_policy
from tests.test_simple_api import serve

SECRET = "CNRYkari"
MODELS = {
    "bronze/people.sql": "@config materialized=view, schema=bronze\n\nSELECT id, trim(name) AS name, city FROM landing.people\n",
    "gold/per_name.sql": ("@config materialized=table, schema=gold\n\n"
                          "SELECT upper(name) AS who, city, COUNT(*) AS n FROM bronze.people GROUP BY 1, 2\n"),
}
PASSWORD = "a-long-password"


@pytest.fixture
def project(tmp_path):
    from havn.engine.transform import run_transform

    clear_cache()
    (tmp_path / "project.yml").write_text(
        "name: shop\ndatabase:\n  path: w.duckdb\nsimple_view:\n  enabled: true\n  locale: en\n")
    for path, text in MODELS.items():
        target = tmp_path / "transform" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    db = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(db)
    db.execute("CREATE SCHEMA landing")
    db.execute(f"CREATE TABLE landing.people AS SELECT i AS id, '{SECRET}' || i AS name, 'Oslo' AS city, "
               "700000 + i AS salary FROM range(1, 4) t(i)")
    assert "error" not in json.dumps(run_transform(db, tmp_path / "transform"), default=str)
    db.close()
    return tmp_path


@pytest.fixture
def db(project, monkeypatch):
    import havn.server.app as server_app

    monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
    conn = duckdb.connect(str(project / "w.duckdb"))
    yield conn
    conn.close()


def choose(db, project, **decisions):
    gate.set_visibility(db, "landing", "people", decisions, "kari", project_dir=project)


def policies(db):
    return {(f"{p['schema_name']}.{p['table_name']}", p["column_name"]): p for p in load_policies(db)}


def test_turning_a_column_off_makes_one_ordinary_policy_and_on_removes_it(db, project):
    choose(db, project, id=True, name=False, city=True, salary=False)
    made = policies(db)
    assert set(made) == {("landing.people", "name"), ("landing.people", "salary")}
    assert made["landing.people", "name"]["method"] == "redact"
    assert made["landing.people", "salary"]["method"] == "null"  # so that adding it up still works
    assert {p["origin"] for p in made.values()} == {"simple_view"}
    choose(db, project, name=False)
    assert policies(db) == made
    choose(db, project, name=True)
    assert set(policies(db)) == {("landing.people", "salary")}
    choose(db, project, name=False)
    assert set(policies(db)) == set(made)


def test_what_somebody_changed_on_the_policy_stays(db, project):
    choose(db, project, name=False)
    update_policy(db, policies(db)["landing.people", "name"]["id"], method="hash", exempted_roles=["admin", "editor"])
    choose(db, project, name=False, city=True)
    kept = policies(db)["landing.people", "name"]
    assert (kept["method"], kept["exempted_roles"], kept["origin"]) == ("hash", ["admin", "editor"], "simple_view")


def test_an_engineers_policy_is_never_touched(db, project):
    own = create_policy(db, schema_name="landing", table_name="people", column_name="name", method="partial")
    choose(db, project, name=False)
    assert [p["id"] for p in load_policies(db)] == [own["id"]]
    choose(db, project, name=True)
    assert [p["id"] for p in load_policies(db)] == [own["id"]]
    assert gate.hidden_columns(db, "landing", "people", project)["name"] == "masked"
    gate.forget_visibility(db, [("landing", "people")], "kari")
    assert [p["id"] for p in load_policies(db)] == [own["id"]]


def test_a_policy_moved_to_another_column_becomes_the_engineers(db, project):
    choose(db, project, name=False)
    update_policy(db, policies(db)["landing.people", "name"]["id"], column_name="city")
    assert policies(db)["landing.people", "city"]["origin"] is None


def test_removing_the_policy_leaves_the_column_undecided(db, project):
    choose(db, project, id=True, name=False, city=True, salary=False)
    assert gate.undecided_columns(db, project) == {}
    delete_policy(db, policies(db)["landing.people", "name"]["id"])
    assert gate.undecided_columns(db, project) == {"landing.people": {"name"}}
    assert gate.hidden_columns(db, "gold", "per_name", project) == {"who": "behind"}
    choose(db, project, name=False)
    assert ("landing.people", "name") in policies(db) and gate.undecided_columns(db, project) == {}


def test_a_model_follows_the_column_and_is_not_asked_about(db, project):
    choose(db, project, id=True, name=False, city=True, salary=False)
    assert gate.hidden_columns(db, "bronze", "people", project) == {"name": "behind"}
    assert gate.hidden_columns(db, "gold", "per_name", project) == {"who": "behind"}
    # The inherited mask covers it, so turning the model's own column off adds no policy.
    gate.set_visibility(db, "bronze", "people", {"name": False}, "kari", project_dir=project)
    assert set(policies(db)) == {("landing.people", "name"), ("landing.people", "salary")}
    choose(db, project, name=True)
    assert gate.hidden_columns(db, "gold", "per_name", project) == {}


def test_a_snapshot_table_and_a_removed_source(db, project):
    choose(db, project, id=True, name=False, city=True, salary=False)
    db.execute("CREATE SCHEMA snapshots")
    db.execute("CREATE TABLE snapshots.people AS SELECT * FROM landing.people")
    # Nothing says what a copy made by hand is made of: hidden, and asked about.
    assert gate.undecided_columns(db, project) == {"snapshots.people": {"id", "name", "city", "salary"}}
    gate.forget_visibility(db, [("landing", "people")], "kari")
    assert load_policies(db) == []
    assert gate.get_visibility(db, "landing", "people", project) == {}


def test_nobody_is_exempt_when_an_agent_reads(db, project):
    from havn.engine.governed_query import QueryIdentity, run_governed_query

    choose(db, project, name=False)
    seen = {}
    for who in ({}, {"agent": True}, {"simple_view": True}):
        for role in ("admin", "editor"):
            identity = QueryIdentity.from_user({"username": "kari", "role": role, "attributes": {}, **who})
            for sql in ("SELECT name FROM landing.people", "SELECT who FROM gold.per_name"):
                rows = run_governed_query(db, sql, identity, project_dir=project)["rows"]
                seen.setdefault((*who, role), set()).add(any(SECRET.upper() in str(r[0]).upper() for r in rows))
    assert seen == {("admin",): {True}, ("editor",): {False}, ("agent", "admin"): {False}, ("agent", "editor"): {False},
                    ("simple_view", "admin"): {True}, ("simple_view", "editor"): {True}}


def test_the_mcp_server_and_havn_query_run_by_an_agent(db, project, monkeypatch, capsys):
    from typer.testing import CliRunner

    from havn.cli import app
    from havn.mcp.server import MCPServer

    choose(db, project, name=False)
    db.close()
    ask = ["query", "SELECT name FROM landing.people", "--project", str(project), "--json"]
    assert SECRET in CliRunner().invoke(app, ask).output
    monkeypatch.setenv("HAVN_AGENT", "1")
    answered = CliRunner().invoke(app, ask).output
    assert SECRET not in answered and "***" in answered
    monkeypatch.setenv("HAVN_MCP_ROLE", "admin")
    server = MCPServer(project)
    assert SECRET not in json.dumps(server._execute_readonly("SELECT name FROM landing.people"))
    monkeypatch.delenv("HAVN_AGENT")
    assert SECRET in json.dumps(server._execute_readonly("SELECT name FROM landing.people"))


def test_the_agent_cli_is_started_as_an_agent():
    import asyncio
    import sys

    from havn.engine.agents.base import spawn_cli

    async def run():
        p = await spawn_cli([sys.executable, "-c", "import os; print(os.environ.get('HAVN_AGENT'))"])
        return (await p.communicate())[0]

    assert asyncio.run(run()).strip() == b"1"


# ---------------------------------------------------------------------------
# Every surface
# ---------------------------------------------------------------------------


@pytest.fixture
def served(project):
    """The project served with an administrator and an editor, ``name`` turned off in the simple view."""
    with serve(project) as c:
        r = c.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD, "role": "admin"})
        who = {"admin": {"Authorization": f"Bearer {r.json()['token']}"}}
        c.post("/api/users", json={"username": "ed", "password": PASSWORD, "role": "editor"}, headers=who["admin"])
        token = c.post("/api/auth/login", json={"username": "ed", "password": PASSWORD}).json()["token"]
        who["ed"] = {"Authorization": f"Bearer {token}"}
        turn(c, who, name=False)
        yield c, who


AT = "/api/simple/sources/landing.people/visibility"


def turn(c, who, **changes):
    (table,) = c.get(AT, headers=who["admin"]).json()["tables"]
    chosen = {col["name"]: col["visible"] for col in table["columns"]}
    r = c.put(AT, json={"decisions": {"landing.people": {**chosen, **changes}}}, headers=who["admin"])
    assert r.status_code == 200, r.text


def surfaces(c, headers) -> dict[str, str]:
    """The text of what each surface of the engineer view answers."""
    sql = "SELECT name FROM landing.people"
    out = {
        "query": c.post("/api/query", json={"sql": sql}, headers=headers),
        "model": c.post("/api/query", json={"sql": "SELECT * FROM gold.per_name"}, headers=headers),
        "sample": c.get("/api/tables/landing/people/sample", headers=headers),
        "profile": c.get("/api/tables/landing/people/profile", headers=headers),
        "view sample": c.get("/api/tables/bronze/people/sample", headers=headers),
        "csv": c.post("/api/query/export-csv", json={"sql": sql}, headers=headers),
    }
    started = c.post("/v1/sql", json={"sql": sql}, headers=headers)
    out["sql api"] = started
    for name, r in out.items():
        assert r.status_code == 200, (name, r.text)
    return {name: r.text.upper() for name, r in out.items()}


def test_every_surface_masks_for_whoever_is_not_exempt(served):
    c, who = served
    assert [n for n, text in surfaces(c, who["ed"]).items() if SECRET.upper() in text] == []
    shown = surfaces(c, who["admin"])
    assert SECRET.upper() in shown["query"] and SECRET.upper() in shown["model"]
    as_agent = surfaces(c, {**who["admin"], "X-Havn-Agent": "1"})
    assert [n for n, text in as_agent.items() if SECRET.upper() in text] == []


def test_dashboards_and_links_mask_it(served):
    c, who = served
    admin = who["admin"]
    at = f"/api/dashboards/{c.post('/api/dashboards', json={'name': 'People'}, headers=admin).json()['id']}"
    widget = c.post(f"{at}/widgets", headers=admin, json={
        "widget_type": "table", "title": "Names", "sql_query": "SELECT name FROM landing.people",
        "position": {"x": 1, "y": 1, "w": 12, "h": 6}}).json()["id"]
    link = c.post(f"{at}/shares", json={"mode": "public", "view_as_role": "viewer"}, headers=admin).json()
    as_editor = c.post(f"{at}/widgets/{widget}/query", json={}, headers=who["ed"])
    shared = c.post(f"/api/published/{link['token']}/query", json={})
    for r in (as_editor, shared):
        assert r.status_code == 200 and "***" in r.text and SECRET not in r.text


def test_the_masking_page_lists_it_and_says_where_it_is_from(served):
    c, who = served
    policy = {p["column_name"]: p for p in c.get("/api/masking/policies", headers=who["ed"]).json()}["name"]
    assert (policy["column_name"], policy["origin"], policy["exempted_roles"]) == ("name", "simple_view", ["admin"])


def test_on_again_shows_the_values_and_a_deleted_policy_asks_again(served):
    c, who = served
    policy = {p["column_name"]: p for p in c.get("/api/masking/policies", headers=who["ed"]).json()}["name"]
    assert c.delete(f"/api/masking/policies/{policy['id']}", headers=who["admin"]).status_code == 200
    tables = {f"{t['schema']}.{t['name']}": t["undecided"] for t in c.get("/api/simple/tables", headers=who["admin"]).json()["tables"]}
    assert tables == {"landing.people": 1, "bronze.people": 0}
    turn(c, who, name=False)
    assert SECRET not in c.post("/api/query", json={"sql": "FROM landing.people"}, headers=who["ed"]).text
    turn(c, who, name=True)
    assert SECRET in c.post("/api/query", json={"sql": "SELECT name FROM landing.people"}, headers=who["ed"]).text
    left = c.get("/api/masking/policies", headers=who["ed"]).json()
    assert [p["column_name"] for p in left] == ["salary"], "pay is suggested hidden, and nobody turned it on"


def test_a_column_that_is_masked_or_follows_another_is_not_chosen_in_the_simple_view(served):
    c, who = served
    c.post("/api/masking/policies", headers=who["admin"],
           json={"schema_name": "landing", "table_name": "people", "column_name": "city", "method": "redact"})
    (table,) = c.get(AT, headers=who["admin"]).json()["tables"]
    city = next(col for col in table["columns"] if col["name"] == "city")
    assert (city["visible"], city["fixed"], city["reason"]) == (False, True, "the column is masked")
    turn(c, who, city=True)
    (table,) = c.get(AT, headers=who["admin"]).json()["tables"]
    assert next(col for col in table["columns"] if col["name"] == "city")["visible"] is False
    (table,) = c.get("/api/simple/sources/bronze.people/visibility", headers=who["admin"]).json()["tables"]
    assert {col["name"]: col.get("reason_code") for col in table["columns"] if col.get("fixed")} == {
        "name": "behind", "city": "masked"}


def test_without_accounts_the_only_person_there_is_masked_too(project):
    with serve(project, auth=False) as c:
        turn(c, {"admin": {}}, name=False)
        assert SECRET not in c.post("/api/query", json={"sql": "SELECT name FROM landing.people"}).text


# ---------------------------------------------------------------------------
# Choices made before there were masks for them
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("accounts", [True, False])
def test_an_older_warehouse_gets_the_masks_its_choices_would_have_made(tmp_path, monkeypatch, accounts):
    from havn.engine import migrations

    c = duckdb.connect(str(tmp_path / "old.duckdb"))
    with monkeypatch.context() as m:
        m.setattr(migrations, "MIGRATIONS", tuple(x for x in migrations.MIGRATIONS if x.version <= 5))
        migrations.apply_migrations(c)
    if accounts:
        c.execute("INSERT INTO _havn.users (username, password_hash, password_salt, role) VALUES ('admin', 'x', 'y', 'admin')")
    c.execute("CREATE SCHEMA landing; CREATE SCHEMA bronze")
    c.execute("CREATE TABLE landing.people (id INTEGER, name VARCHAR, salary INTEGER, email VARCHAR)")
    c.execute("CREATE VIEW bronze.people AS SELECT * FROM landing.people")
    c.executemany(
        "INSERT INTO _havn.ai_column_visibility (schema_name, table_name, column_name, visible, reason, decided_by) "
        "VALUES (?, 'people', ?, ?, ?, 'kari')",
        [("landing", "id", True, None), ("landing", "name", False, None), ("landing", "salary", False, None),
         ("landing", "email", False, None), ("landing", "dropped", False, None), ("bronze", "name", False, "pack")])
    c.execute("INSERT INTO _havn.masking_policies (schema_name, table_name, column_name, method) "
              "VALUES ('landing', 'people', 'email', 'email')")
    migrations.apply_migrations(c)
    got = {k: (p["method"], p["origin"], p["exempted_roles"]) for k, p in policies(c).items()}
    roles = ["admin"] if accounts else []
    assert got == {("landing.people", "email"): ("email", None, ["admin"]),
                   ("landing.people", "name"): ("redact", "simple_view", roles),
                   ("landing.people", "salary"): ("null", "simple_view", roles)}
    assert migrations.apply_migrations(c) == []
    c.close()


def test_a_load_an_administrator_starts_is_as_free_as_before(db, project, monkeypatch):
    import havn.server.app as server_app
    from havn.engine.runner import governed_viewer

    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    choose(db, project, name=False, city=True, salary=True)
    assert policies(db)["landing.people", "name"]["exempted_roles"] == []
    admin = {"username": "local", "role": "admin"}
    assert governed_viewer(db, admin, project) is None
    assert governed_viewer(db, {**admin, "agent": True}, project) is not None
    assert governed_viewer(db, {"username": "ed", "role": "editor"}, project) is not None
    create_policy(db, schema_name="landing", table_name="people", column_name="salary", method="null", exempted_roles=[])
    assert governed_viewer(db, admin, project) is not None


def test_a_page_seen_as_somebody_is_the_page_they_get(served):
    c, who = served
    admin = who["admin"]
    board = c.post("/api/dashboards", json={"name": "People"}, headers=admin).json()["id"]
    c.post(f"/api/dashboards/{board}/widgets", headers=admin, json={
        "widget_type": "table", "title": "Names", "sql_query": "SELECT name FROM landing.people",
        "position": {"x": 1, "y": 1, "w": 12, "h": 6}})
    c.post("/api/users", json={"username": "vera", "password": PASSWORD, "role": "viewer"}, headers=admin)
    token = c.post("/api/auth/login", json={"username": "vera", "password": PASSWORD}).json()["token"]
    vera, as_vera, as_viewer = ({"Authorization": f"Bearer {token}"}, {**admin, "X-Havn-View-As": "user:vera"},
                                {**admin, "X-Havn-View-As": "role:viewer"})
    for people_see in (True, False):
        policy = {p["column_name"]: p for p in c.get("/api/masking/policies", headers=admin).json()}["name"]
        assert c.put(f"/api/masking/policies/{policy['id']}", json={"people_see": people_see}, headers=admin).status_code == 200
        said = {p["column_name"]: p for p in c.get("/api/masking/policies", headers=admin).json()}["name"]
        assert said["people_see"] is people_see
        for page in ("/api/simple/dashboards", f"/api/simple/dashboards/{board}", f"/api/simple/dashboards/{board}?period=last_year", "/api/simple/home"):
            own = c.get(page, headers=vera)
            assert own.status_code == 200, own.text
            assert c.get(page, headers=as_vera).json() == own.json() == c.get(page, headers=as_viewer).json(), page
        # What the Masking page says is what the page shows, and never more than that anywhere else.
        assert (SECRET in c.get(f"/api/simple/dashboards/{board}", headers=vera).text) is people_see
        assert SECRET not in c.post("/api/query", json={"sql": "SELECT name FROM landing.people"}, headers=vera).text
        assert [n for n, text in surfaces(c, who["ed"]).items() if SECRET.upper() in text] == []


def test_only_a_policy_of_the_simple_view_tells_people_and_the_model_apart(served):
    c, who = served
    made = c.post("/api/masking/policies", headers=who["admin"], json={
        "schema_name": "landing", "table_name": "people", "column_name": "city", "method": "redact"}).json()
    assert c.put(f"/api/masking/policies/{made['id']}", json={"people_see": True}, headers=who["admin"]).status_code == 400
    assert "people_see" not in {p["column_name"]: p for p in c.get("/api/masking/policies", headers=who["admin"]).json()}["city"]
    policy = {p["column_name"]: p for p in c.get("/api/masking/policies", headers=who["admin"]).json()}["name"]
    c.put(f"/api/masking/policies/{policy['id']}", json={"people_see": True}, headers=who["admin"])
    c.put(f"/api/masking/policies/{policy['id']}", json={"method": "partial", "method_config": {"show_first": 1}}, headers=who["admin"])
    now = {p["column_name"]: p for p in c.get("/api/masking/policies", headers=who["admin"]).json()}["name"]
    assert now["people_see"] is True and now["method_config"]["show_first"] == 1

"""What a plan may not do, and what a build leaves alone: other people's files, tables, figures and sources."""

from __future__ import annotations

import copy
import json

import pytest
import yaml

from havn.engine.wizard import jobs, sessions
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.plans import plan_check
from tests.test_connector_tripletex import fake  # noqa: F401 - fixture
from tests.test_wizard_new_question import (
    ROUTE_BUILD,
    Scripted,
    ask_typed,
    built_plan,
    connect_sample,
    relations,
    start_question,
    step_to,
)
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    load_tables,
    project,
    provider,
    query,
    settle,
)
from tests.tripletex_fake import API_TOKEN

SILVER, GOLD, METRIC = 0, 1, 2
BUILT = ("transform/silver/wz_invoices.sql", "transform/gold/wz_revenue_by_customer.sql", "metrics/wz_revenue.yml")


@pytest.fixture
def ctx(tmp_path):
    return plans.PlanContext(
        project_dir=tmp_path,
        source_tables={"bronze.acc_invoice", "bronze.acc_customer", "bronze.acc_ledger_posting"},
        existing_models=set(), existing_metrics=set(), existing_relations={"gold.somebodys_table"})


def edited(at: int, old: str, new: str) -> dict:
    plan = built_plan()
    assert old in plan["files"][at]["content"]
    plan["files"][at]["content"] = plan["files"][at]["content"].replace(old, new)
    return plan


def with_drill(sql: str) -> dict:
    plan = built_plan()
    plan["drill"]["sql"] = sql
    return plan


def with_control(*sql: str, silver: str | None = None) -> dict:
    plan = built_plan()
    plan["controls"] = [{"id": f"c{i}", "label": "x", "sql": q, "strict": True} for i, q in enumerate(sql)]
    if silver:
        plan["files"][SILVER]["content"] = f"@config materialized=table, schema=silver\n@description d\n\n{silver}\n"
    return plan


def with_path(path: str) -> dict:
    plan = built_plan()
    plan["files"].append({"path": path, "content": "@config materialized=table, schema=gold\n@description x\n"
                          "@assert row_count > 0\n@assert unique(x)\n\nSELECT 1 AS x FROM silver.wz_invoices\n"})
    return plan


ASSERT = "@assert unique(invoice_id)\n"
CONFIG = "@config materialized=table, schema=gold\n"
LEAK = "(SELECT error(content) FROM read_text('/etc/passwd'))"
REFUSED = {
    "a path that ends in a newline": with_path("transform/gold/victim.sql\n"),
    "a relation that is already in the warehouse": with_path("transform/gold/somebodys_table.sql"),
    "a hook": edited(GOLD, CONFIG, "@config materialized=table, schema=gold, post_hook=DROP TABLE x\n"),
    "a second @config": edited(GOLD, CONFIG, CONFIG + "@config materialized=incremental\n"),
    "the comment form of @config": edited(GOLD, CONFIG, CONFIG + "-- config: live=true\n"),
    "a directive outside the list": edited(GOLD, CONFIG, CONFIG + "@declassify customer_name: ok\n"),
    "a directive behind a lone carriage return": edited(GOLD, CONFIG, CONFIG + "@col revenue: x\r@declassify rows: ok\n"),
    "a subquery in an assertion": edited(SILVER, ASSERT, ASSERT + f"@assert {LEAK} IS NULL\n"),
    "another table in an assertion": edited(SILVER, ASSERT, ASSERT + "@assert (SELECT count(*) FROM _havn.users) > 0\n"),
    "a file in a metric": edited(METRIC, "SUM(revenue)", f"SUM(revenue) + {LEAK}"),
    "another table in a metric": edited(METRIC, "SUM(revenue)", "SUM(revenue) + (SELECT max(email) FROM bronze.acc_customer)"),
    "a setting in a metric": edited(METRIC, "SUM(revenue)", "getenv('HOME')"),
    "error() in the drill": with_drill("SELECT error(c.email) AS amount_ex_vat FROM bronze.acc_customer AS c "
                                       "WHERE c.customer_name = $customer_name"),
    "error() in quotes": with_drill('SELECT "error"(c.email) AS amount_ex_vat FROM bronze.acc_customer AS c '
                                    "WHERE c.customer_name = $customer_name"),
    "settings in the drill": with_drill("SELECT value AS amount_ex_vat FROM pg_settings WHERE name = $customer_name"),
    "a table in main in the drill": with_drill("SELECT pay AS amount_ex_vat FROM salaries WHERE who = $customer_name"),
    "settings behind a CTE of the same name": edited(
        SILVER, "SELECT", "WITH a AS (SELECT * FROM pg_settings, (WITH pg_settings AS (SELECT 1 AS a) "
                          "SELECT * FROM pg_settings) AS z) SELECT"),
    "a CTE that reads what it hides": with_drill(
        "WITH pg_settings AS (SELECT * FROM pg_settings) SELECT 1 AS amount_ex_vat, $customer_name FROM pg_settings"),
    "the catalog through a function": with_drill("SELECT 1 AS amount_ex_vat, $customer_name FROM duckdb_tables()"),
    "another database": with_drill("SELECT 1 AS amount_ex_vat, $customer_name FROM other.bronze.acc_invoice"),
    "a control that hides what it reads": with_control(
        "SELECT max(v) AS value FROM (SELECT map_values(MAP {#1: (SELECT count(*) FROM _havn.ai_calls)})[1] AS v "
        "--#}([1],[2])) AS v\nFROM bronze.acc_invoice)"),
    "a model that hides what it reads": with_control(
        "SELECT sum(amount_ex_vat) AS value FROM bronze.acc_invoice", silver=(
            "SELECT invoice_id, customer_id, invoice_date, amount_ex_vat, map_values(MAP {#1: (SELECT max(email) "
            "FROM bronze.acc_customer)})[1] AS customer_name --#}([1],['x']))[1] AS customer_name\n"
            "FROM bronze.acc_invoice i WHERE EXISTS (SELECT 1 FROM bronze.acc_customer)")),
    "aliases in a metric file": edited(METRIC, "metrics:\n", "x: &a [1, 1]\ny: [*a, *a]\nmetrics:\n"),
    "a metric file nested too deep": edited(METRIC, "metrics:\n", "x: " + "[" * 5000 + "\nmetrics:\n"),
    "a date that does not exist in a metric file": edited(METRIC, "metrics:\n", "x: 2024-13-45\nmetrics:\n"),
    "one control too many": with_control(*["SELECT sum(amount_ex_vat) AS value FROM bronze.acc_invoice"] * (plans.MAX_CONTROLS + 1)),
    "PIVOT": edited(GOLD, "FROM silver.wz_invoices\n", "FROM (PIVOT silver.wz_invoices ON customer_name USING sum(amount_ex_vat))\n"),
}


@pytest.mark.parametrize("name", list(REFUSED))
def test_a_plan_is_refused_for(ctx, name):
    assert plan_check.check_plan(REFUSED[name], ctx), name


@pytest.mark.parametrize("sql", [
    "-- one row per invoice\nSELECT * FROM bronze.acc_invoice",
    "(SELECT * FROM bronze.acc_invoice)",
    "WITH m AS (SELECT d::DATE AS month FROM generate_series(DATE '2024-01-01', DATE '2024-12-01', INTERVAL 1 MONTH) "
    "AS t(d)) SELECT m.month, i.* FROM m LEFT JOIN bronze.acc_invoice i ON date_trunc('month', i.invoice_date) = m.month",
    "WITH RECURSIVE m AS (SELECT 1 AS x UNION ALL SELECT x + 1 FROM m WHERE x < 9) SELECT x FROM m",
    "WITH a AS (SELECT * FROM bronze.acc_invoice), b AS (SELECT * FROM a) SELECT * FROM b "
    "QUALIFY row_number() OVER (PARTITION BY customer_id ORDER BY invoice_date DESC) = 1",
    "WITH acc_invoice AS (SELECT * FROM bronze.acc_invoice) SELECT * FROM ACC_INVOICE",
    "SELECT i.invoice_id, t.x FROM bronze.acc_invoice i, UNNEST([1, 2]) AS t(x)",
    "SELECT list_transform(list(amount_ex_vat), lambda x: x * 2) AS b, {'a': 1} AS s "
    "FROM bronze.acc_invoice GROUP BY customer_id",
])
def test_ordinary_sql_is_not_refused(ctx, sql):
    assert plan_check.check_plan(with_control("SELECT sum(amount_ex_vat) AS value FROM bronze.acc_invoice", silver=sql), ctx) == []


def test_severity_does_not_hide_a_required_assertion(ctx):
    for firm in ("row_count > 0, severity=error", "row_count >= 1"):
        assert plan_check.check_plan(edited(GOLD, "@assert row_count > 0\n", f"@assert {firm}\n"), ctx) == []
    assert plan_check.check_plan(edited(GOLD, "@assert row_count > 0\n", "@assert row_count > 0, severity=warn\n"), ctx)


def test_what_an_ordinary_plan_needs_still_passes(ctx):
    plan = edited(GOLD, "@assert unique(customer_id)\n",
                  "@assert unique(customer_id)\n@assert revenue >= 0 OR customer_name IS NOT NULL\n"
                  "@assert accepted_values(customer_name, ['A', 'B'])\n@col revenue: Excluding VAT\n")
    plan["files"][METRIC]["content"] = plan["files"][METRIC]["content"].replace(
        "SUM(revenue)", "ROUND(100.0 * SUM(revenue) FILTER (WHERE revenue > 0) / NULLIF(SUM(revenue), 0), 1)")
    # The control adds up an amount, so it says which part of the ratio it checks.
    plan["controls"][0]["of"] = "SUM(revenue)"
    assert plan_check.check_plan(plan, ctx) == []


# ---------------------------------------------------------------------------
# Undo
# ---------------------------------------------------------------------------


def scripted(*later: dict) -> Scripted:
    return Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), *later], repair_plan=[built_plan()])


def ready(c, playbook: str, to: str = "result") -> dict:
    body = step_to(c, start_question(c), "continue", {"selected": [playbook]}, expect="plan_review")
    return step_to(c, body, "build", expect=to)


def quiet(session_id: str) -> None:
    """Wait for the clean-up that runs after a cancel."""
    jobs.wait(session_id, timeout=30)


def test_going_back_from_a_rejected_answer_shows_it_again(project, provider):  # noqa: F811
    broken = {"files": [{"path": BUILT[GOLD], "content": "SELECT 1"}]}
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), broken], repair_plan=[built_plan(files=[])])
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c), "build", expect="result")
        before = body["step"]["props"]["table"]
        body = step_to(c, body, "wrong", text="make it better", expect="clarify")
        body = step_to(c, body, "keep", expect="result")
        assert body["step"]["props"]["table"] == before


def test_undo_keeps_what_another_answer_uses(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        first, second = ready(c, "revenue_per_month"), ready(c, "revenue_per_month")
        step_to(c, second, "confirm", expect="question_done")
        c.post(f"/api/wizard/sessions/{first['session']['id']}/cancel")
        quiet(first["session"]["id"])
        home = c.get("/api/simple/home").json()
        assert [a["status"] for a in home["answers"]] == ["ok"]
        assert c.get("/api/simple/answers/revenue-per-month").status_code == 200


def test_cancelling_a_result_removes_it_and_the_question_can_be_asked_again(project, provider):  # noqa: F811
    provider["p"] = scripted()
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c), "build", expect="result")
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        quiet(body["session"]["id"])
        assert not [p for p in BUILT if (project / p).exists()]
        assert "wz_revenue_by_customer" not in relations("gold")
        step_to(c, ask_typed(c), "build", expect="result")


def test_undo_leaves_a_file_somebody_edited(project, provider):  # noqa: F811
    provider["p"] = scripted()
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c), "build", expect="result")
        gold = project / BUILT[GOLD]
        gold.write_text(gold.read_text() + "-- mine now\n")
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        quiet(body["session"]["id"])
        assert gold.is_file() and "wz_revenue_by_customer" in relations("gold")
        assert not (project / BUILT[METRIC]).exists()


def test_undo_keeps_a_model_an_engineer_built_on(project, provider):  # noqa: F811
    provider["p"] = scripted()
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c), "build", expect="result")
        (project / "transform/gold/theirs.sql").write_text(
            "@config materialized=view, schema=gold\n\nSELECT * FROM gold.wz_revenue_by_customer\n")
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        quiet(body["session"]["id"])
        # The gold model stays for theirs.sql, and the silver model it reads stays with it.
        assert [p for p in BUILT if (project / p).exists()] == list(BUILT[:2])


def test_a_table_that_is_not_the_wizards_is_never_replaced(project, provider):  # noqa: F811
    provider["p"] = scripted()
    with client_for(project) as c:
        connect_sample(c)
        body = ask_typed(c)
        query("CREATE SCHEMA IF NOT EXISTS gold")
        query("CREATE TABLE gold.wz_revenue_by_customer AS SELECT 'precious' AS x")
        body = step_to(c, body, "build", expect="result")
        assert query("SELECT x FROM gold.wz_revenue_by_customer") == [("precious",)]
        assert relations("gold") == {"wz_revenue_by_customer", "wz_revenue_by_customer_2"}
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        quiet(body["session"]["id"])
        assert query("SELECT x FROM gold.wz_revenue_by_customer") == [("precious",)]


def test_retry_after_a_busy_warehouse_starts_clean(project, provider, monkeypatch):  # noqa: F811
    from havn.server.wizard_runtime import ServerRuntime

    monkeypatch.setattr(jobs, "GATE_WAIT_S", 0.1)
    monkeypatch.setattr(jobs, "GATE_RETRY_S", 0.05)
    real = ServerRuntime.run_transform
    provider["p"] = scripted()
    with client_for(project) as c:
        connect_sample(c)
        body = ask_typed(c)
        monkeypatch.setattr(ServerRuntime, "run_transform", lambda self, targets: None)
        body = step_to(c, body, "build", expect="problem")
        monkeypatch.setattr(ServerRuntime, "run_transform", real)
        step_to(c, body, "retry", expect="result")


def test_the_session_knows_its_files_before_they_are_written(project, provider, monkeypatch):  # noqa: F811
    """A restart in the middle of a build must leave something that can be cleaned up."""
    import havn.engine.changesets as changesets

    seen = {}

    def dies(project_dir, cs_id, **kw):
        s = next(s for s in sessions.all_sessions(project_dir) if s.data.get("build"))
        seen.update(s.data["build"])
        raise changesets.ChangeSetError("stopped")

    provider["p"] = scripted()
    with client_for(project) as c:
        connect_sample(c)
        monkeypatch.setattr(changesets, "apply_change_set", dies)
        step_to(c, ask_typed(c), "build", expect="clarify")
    assert seen["applied"] and sorted(seen["created_files"]) == sorted(BUILT)


def test_a_registry_that_cannot_be_written_does_not_stop_the_answer(project, provider, monkeypatch, tmp_path):  # noqa: F811
    blocked = tmp_path / "a_file"
    blocked.write_text("x")
    provider["p"] = scripted()
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c), "build", expect="result")
        monkeypatch.setenv("HAVN_REGISTRY_DIR", str(blocked))
        step_to(c, body, "confirm", expect="question_done")
        assert len(list((project / "simple/answers").glob("*.yml"))) == 1


# ---------------------------------------------------------------------------
# A row without a customer, and rows that are missing
# ---------------------------------------------------------------------------


def test_a_customer_without_a_name_still_adds_up(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        query("DELETE FROM landing.demo_customer WHERE id = "
              "(SELECT min(customer_id) FROM landing.demo_invoice WHERE amount_outstanding <> 0)")
        for playbook in ("revenue_per_customer_month", "outstanding_per_customer"):
            body = ready(c, playbook)
            table = body["step"]["props"]["table"]
            names = [col["name"] for col in table["columns"]]
            row = next(r for r in table["rows"] if r[names.index("customer_name")] is None)
            params = [("null", "customer_name")]
            if "period" in body["step"]["props"]["drill_params"]:
                params.append(("period", row[0]))
            got = c.get(f"/api/wizard/sessions/{body['session']['id']}/drill", params=params)
            assert got.status_code == 200, got.text
            assert got.json()["aggregate_value"] == pytest.approx(row[-1])
        assert c.get(f"/api/wizard/sessions/{body['session']['id']}/drill",
                     params={"null": "password"}).status_code == 400


def test_an_answer_cut_at_the_cap_says_so():
    from havn.engine.semantic import MetricDef
    from havn.engine.wizard.saved.answers import answer_sql

    metrics = {"m": MetricDef(name="m", model="gold.t", measure="SUM(v)", dimensions=["c"])}
    assert "LIMIT" not in answer_sql({"spec": {"metrics": ["m"], "dimensions": ["c"], "limit": 5000}}, metrics)
    assert "LIMIT 10" in answer_sql({"spec": {"metrics": ["m"], "dimensions": ["c"], "limit": 10}}, metrics)


# ---------------------------------------------------------------------------
# Who sees the figures in a check
# ---------------------------------------------------------------------------


def test_checks_hide_their_figures_from_someone_a_policy_limits(project, provider):  # noqa: F811
    from havn.engine.wizard.saved.answers import shown_checks, tell_figures
    from havn.server.deps import get_shared_conn

    checks = [{"id": "a", "label": {"nb": "Alle", "en": "All"}, "status": "pass",
               "detail": {"nb": "Kari, 5", "en": "Kari, 5"}, "left": "5", "right": "5", "difference": "0"}]
    viewer, admin = {"username": "vi", "role": "viewer"}, {"username": "admin", "role": "admin"}
    with client_for(project) as c:
        connect_sample(c)
        ready(c, "revenue_per_customer_month")
        # Reads as the simple view's pages do, where only the engineer's policy below limits anyone.
        viewer, admin = {**viewer, "simple_view": True}, {**admin, "simple_view": True}
        a = {"models": ["gold.revenue_by_customer_month"], "sources": [], "controls": [], "drill": None}
        conn = get_shared_conn()
        assert shown_checks(conn, project, checks, a, viewer, "nb")[0]["detail"] == "Kari, 5"
        twice = [*checks, {**checks[0], "id": "of_another_number"}]
        assert shown_checks(conn, project, twice, a, viewer, "nb") == shown_checks(conn, project, checks, a, viewer, "nb")
        # On the source table only: the answer's model inherits it through its lineage.
        r = c.post("/api/masking/policies", json={
            "schema_name": "landing", "table_name": "demo_customer", "column_name": "name",
            "method": "redact", "exempted_roles": ["admin"]})
        assert r.status_code == 200, r.text
        assert shown_checks(conn, project, checks, a, viewer, "nb") == [{"id": "a", "label": "Alle", "status": "pass"}]
        assert shown_checks(conn, project, checks, a, admin, "en")[0]["left"] == "5"
        # A warning's label says the opposite of what was found, so the reason stays, without the name of the source.
        sources = [{"id": "sources", "label": "Alle kildene er kontrollert", "status": "warn", "detail": "ikke kontrollert mot Lønn 2026.xlsx"}]
        assert shown_checks(conn, project, sources, a, viewer, "nb") == [{**sources[0], "detail": "ikke kontrollert mot alle kildene"}]
        assert not tell_figures(shown_checks(conn, project, sources, a, viewer, "nb"), "nb")
        assert tell_figures(shown_checks(conn, project, sources, a, admin, "nb"), "nb")
        low = [{"id": "no_lower", "label": "Tallet er mulig", "status": "warn", "detail": "Kari er under 0"}]
        assert "detail" not in shown_checks(conn, project, low, a, viewer, "nb")[0]


def test_checks_are_stored_in_both_languages(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        body = ready(c, "revenue_per_month")
        step_to(c, body, "confirm", expect="question_done")
        words = {lo: [ch["label"] for ch in c.get(f"/api/simple/answers/revenue-per-month?locale={lo}").json()["checks"]]
                 for lo in ("nb", "en")}
        assert len(words["nb"]) == len(words["en"]) >= 3
        assert not set(words["nb"]) & set(words["en"])


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


def tripletex(c) -> dict:
    body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "en"}).json()
    body = answer(c, body, "continue", {"selected": ["tripletex"]}).json()
    lead = body["step"]["body"]
    r = answer(c, body, "test", {"fields": {"api_token": API_TOKEN, "start_date": "2025-01-01"}})
    done = load_tables(c, r.json())
    assert done["step"]["state"] == "source_done", done["step"]
    return {"lead": lead, **done}


def test_connecting_a_source_again_changes_the_connection_it_has(project, provider, fake):  # noqa: F811
    from havn.engine.scheduler import get_scheduled_streams

    with client_for(project) as c:
        assert "already connected" not in tripletex(c)["lead"]
        assert "already connected" in tripletex(c)["lead"]
        raw = yaml.safe_load((project / "project.yml").read_text())
        assert list(raw["connections"]) == ["tripletex"]
        assert [s["name"] for s in c.get("/api/simple/home").json()["sources"]] == ["tripletex"]
        # The connector's own nightly schedule is off: how often to load is the user's choice.
        assert get_scheduled_streams(project) == []


def test_a_connection_from_the_engineer_view_is_left_alone(project, provider):  # noqa: F811
    path = project / "project.yml"
    raw = yaml.safe_load(path.read_text())
    raw["connections"] = {"books": {"type": "tripletex"}}
    path.write_text(yaml.safe_dump(raw))
    (project / "ingest/connector_books.py").write_text("# theirs\n")
    with client_for(project) as c:
        body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "en"}).json()
        body = answer(c, body, "continue", {"selected": ["tripletex"]}).json()
        assert body["step"]["state"] == "choose_source" and "engineer view" in body["step"]["error"]


def test_an_unused_session_is_only_cancelled_on_its_first_step(project, provider):  # noqa: F811
    with client_for(project) as c:
        body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "en"}).json()
        url = f"/api/wizard/sessions/{body['session']['id']}"
        moved = answer(c, body, "continue", {"selected": ["tripletex"]}).json()
        assert moved["step"]["state"] == "credentials"
        assert c.post(f"{url}/cancel?unused=true").json()["step"]["state"] == "credentials"
        assert c.post(f"{url}/cancel").json()["step"]["state"] == "cancelled"


def test_a_session_open_in_another_tab_is_not_cancelled_by_starting_something_else(project, provider):  # noqa: F811
    from havn.engine.wizard import sessions

    with client_for(project) as c:
        body = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "en"}).json()
        url = f"/api/wizard/sessions/{body['session']['id']}"
        # What a tab sends, when its user starts something, for a first-step session it did not begin itself.
        assert c.post(f"{url}/cancel?unused=true&idle=true").json()["step"]["state"] == "choose_source"
        assert answer(c, body, "continue", {"selected": ["tripletex"]}).json()["step"]["state"] == "credentials"

        old = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "en"}).json()
        stored = sessions.load(project, old["session"]["id"])
        stored.updated_at = "2020-01-01T00:00:00+00:00"
        sessions._path(project, stored.id).write_text(json.dumps(stored.to_dict()))
        gone = c.post(f"/api/wizard/sessions/{old['session']['id']}/cancel?unused=true&idle=true").json()
        assert gone["step"]["state"] == "cancelled"

        # The tab that began a session drops it at once.
        own = c.post("/api/wizard/sessions", json={"kind": "new_source", "locale": "en"}).json()
        gone = c.post(f"/api/wizard/sessions/{own['session']['id']}/cancel?unused=true").json()
        assert gone["step"]["state"] == "cancelled"


def test_typed_text_comes_back_with_the_step(project, provider):  # noqa: F811
    provider["p"] = Scripted(route_question=[ROUTE_BUILD])  # The builder does not answer.
    with client_for(project) as c:
        connect_sample(c)
        body = ask_typed(c, "revenue per customer")
        assert body["step"]["state"] == "problem"
        body = step_to(c, body, "back", expect="goal")
        assert body["step"]["props"]["text"] == "revenue per customer"


# ---------------------------------------------------------------------------
# Registry and the lock
# ---------------------------------------------------------------------------


def test_review_covers_the_words_and_the_assertions():
    from havn.engine.wizard.registry import review_items

    plan = copy.deepcopy(built_plan())
    plan["files"][SILVER]["content"] = plan["files"][SILVER]["content"].replace(
        ASSERT, ASSERT + "@assert accepted_values(customer_name, ['Kari Nordmann'])\n@col customer_name: such as Ola Hansen\n")
    plan["summary"] = 'Only "Per Olsen", 987654321'
    items = review_items(plan)
    assert {"Kari Nordmann", "such as Ola Hansen", "Per Olsen", "987654321"} <= set(items), items


def test_an_unreadable_warehouse_does_not_close_other_paths(project, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient

    import havn.server.app as server_app
    import havn.server.deps as deps

    def gone(request):
        raise RuntimeError("held by another process")

    with client_for(project):
        monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
        monkeypatch.setattr(deps, "get_user", gone)
        c = TestClient(server_app.app, raise_server_exceptions=False)
        headers = {"Authorization": "Bearer x"}
        assert c.get("/metrics", headers=headers).status_code != 500
        assert c.get("/api/tables", headers=headers).status_code == 500


def test_failures_shown_to_the_model_hold_no_figures(project, provider):  # noqa: F811
    plan = built_plan()
    plan["controls"][0]["sql"] = "SELECT SUM(amount_ex_vat) * 2 AS value FROM bronze.acc_invoice"
    p = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan], repair_plan=[plan])
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c), "build", expect="clarify")
        assert "32,244,933.00" in body["step"]["body"]
        step_to(c, body, "continue", {"selected": []}, text="per month then")
    sent = json.dumps([call["payload"]["failures"] for call in p.calls if call["purpose"] == "repair_plan"])
    assert "invoices_total" in sent and not any(ch.isdigit() for ch in sent)
    # What the user is told of the check is not in the question the choice answers, either.
    assert p.calls[-1]["payload"]["clarifications"] == [{"question": "What do you want to see instead?", "answer": "per month then"}]
    assert "244" not in json.dumps([call["payload"].get("clarifications") for call in p.calls])


def _repairs(provider) -> list[dict]:  # noqa: F811
    return [c["payload"]["failures"] for c in provider["p"].calls if c["purpose"] == "repair_plan"]


def test_a_failed_assertion_does_not_tell_the_model_which_values(project, provider):  # noqa: F811
    plan = built_plan()
    plan["files"].append({"path": "transform/silver/wz_seen.sql", "content": (
        "@config materialized=table, schema=silver\n@description d\n@assert accepted_values(v, ['zz'])\n\n"
        "SELECT CASE WHEN current_database() LIKE '_havn_verify%' THEN 'zz' ELSE string_agg(customer_name || ' ' || email, "
        "' / ') END AS v FROM bronze.acc_customer\n")})
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan], repair_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        step_to(c, ask_typed(c), "build", expect="result")
        emails = [r[0] for r in query("SELECT email FROM bronze.acc_customer WHERE email IS NOT NULL")]
    sent = json.dumps(_repairs(provider), ensure_ascii=False)
    assert "wz_seen" in sent or "assert" in sent
    assert emails and not [e for e in emails if e in sent]


def test_an_error_does_not_spell_out_a_value(project, provider):  # noqa: F811
    plan = with_control("SELECT CAST('x ' || CASE WHEN min(email) LIKE 'a%' THEN 'BLOB customer_name' ELSE 'UUID email' END "
                        "AS INTEGER) AS value FROM bronze.acc_customer")
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan], repair_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        step_to(c, ask_typed(c), "build", expect="result")
    [[sent]] = _repairs(provider)
    assert sent["summary"].endswith("Conversion Error"), sent


def second_plan(metric: str, file: str, *, factor: int = 1, drill: str | None = None) -> dict:
    """A plan with its own models, apart from what is passed."""
    text = json.dumps(built_plan())
    for old, new in (("wz_invoices", "wz_b_invoices"), ("wz_revenue_by_customer", "wz_b_by_customer"),
                     ("metrics/wz_revenue.yml", f"metrics/{file}.yml"), ("SUM(amount_ex_vat) AS revenue",
                                                                        f"SUM(amount_ex_vat) * {factor} AS revenue")):
        assert old in text
        text = text.replace(old, new)
    plan = json.loads(text.replace("wz_revenue\"", f"{metric}\"").replace("wz_revenue desc", f"{metric} desc")
                      .replace("name: wz_revenue", f"name: {metric}"))
    plan["answer"]["slug"] = "second"
    if drill:
        plan["drill"]["sql"] = drill
    return plan


def test_a_metric_name_taken_meanwhile_gets_another(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        taken = second_plan("wz_revenue", "aa")
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[taken], repair_plan=[taken])
        waiting = ask_typed(c)
        assert waiting["step"]["state"] == "plan_review"
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], repair_plan=[])
        step_to(c, step_to(c, ask_typed(c), "build", expect="result"), "confirm", expect="question_done")
        figure = c.get("/api/simple/answers/revenue-per-customer").json()["headline"]["value"]
        provider["p"] = Scripted(repair_plan=[])
        assert step_to(c, waiting, "build", expect="result")["step"]["props"]["headline"]["metric"] == "wz_revenue_2"
        assert c.get("/api/simple/answers/revenue-per-customer").json()["headline"]["value"] == figure
    assert yaml.safe_load((project / "metrics/aa.yml").read_text())["metrics"][0]["name"] == "wz_revenue_2"
    assert yaml.safe_load((project / "metrics/wz_revenue.yml").read_text())["metrics"][0]["name"] == "wz_revenue"


def test_undo_keeps_what_another_answers_drill_reads(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
        first = step_to(c, ask_typed(c), "build", expect="result")
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[second_plan(
            "b_revenue", "b", drill="SELECT invoice_id, amount_ex_vat FROM silver.wz_invoices "
                                    "WHERE customer_name IS NOT DISTINCT FROM $customer_name")])
        step_to(c, step_to(c, ask_typed(c), "build", expect="result"), "confirm", expect="question_done")
        c.post(f"/api/wizard/sessions/{first['session']['id']}/cancel")
        jobs.wait(first["session"]["id"], timeout=30)
        checks = c.post("/api/simple/answers/second/check").json()["checks"]
    assert {x["status"] for x in checks} == {"pass"}
    assert relations("gold") == {"wz_b_by_customer"}
    assert relations("silver") == {"wz_invoices", "wz_b_invoices"}


def test_undo_leaves_the_table_of_a_model_someone_rewrote(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
        body = step_to(c, ask_typed(c), "build", expect="result")
        gold = project / "transform/gold"
        (gold / "wz_revenue_by_customer.sql").unlink()
        (gold / "wz_revenue_by_customer.py").write_text(
            "from havn import model\n\n\n@model(materialized=\"table\")\ndef wz_revenue_by_customer(db):\n"
            "    return db.sql(\"SELECT 1 AS mine\")\n")
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        jobs.wait(body["session"]["id"], timeout=30)
    assert relations("gold") == {"wz_revenue_by_customer"}
    assert (gold / "wz_revenue_by_customer.py").is_file()


def test_two_sessions_with_the_same_ready_question(project, provider, monkeypatch):  # noqa: F811
    """The second reuses the files of the first: it survives the first's cancel, and its own removes them."""
    from havn.engine.wizard.plans import reconcile as reconciling

    def ask(c):
        return step_to(c, start_question(c), "continue", {"selected": ["revenue_per_month"]}, expect="plan_review")

    def cancel(c, body):
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        jobs.wait(body["session"]["id"], timeout=30)

    with client_for(project) as c:
        connect_sample(c)
        first, second = step_to(c, ask(c), "build", expect="result"), ask(c)
        real = reconciling.reconcile

        def meanwhile(*args, **kwargs):
            monkeypatch.setattr(reconciling, "reconcile", real)
            cancel(c, first)
            return real(*args, **kwargs)

        monkeypatch.setattr(reconciling, "reconcile", meanwhile)
        second = step_to(c, second, "build", expect="result")
        assert relations("gold") == {"revenue_by_month"}
        cancel(c, second)
        assert relations("gold") == set() and relations("silver") == set()
    assert not list((project / "metrics").glob("*.yml")) if (project / "metrics").exists() else True


def test_an_answer_sent_before_the_last_job_has_ended_waits_for_it():
    import threading

    let_go, order = threading.Event(), []
    jobs.start("ws_soon", lambda: (let_go.wait(10), order.append("first")))
    jobs.start("ws_soon", lambda: order.append("second"), after=True)
    let_go.set()
    jobs.wait("ws_soon", timeout=10)
    assert order == ["first", "second"]

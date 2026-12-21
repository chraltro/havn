"""What a plan may not do, and what a build leaves alone: other people's files, tables, figures and sources."""

from __future__ import annotations

import copy
import json

import pytest
import yaml

from havn.engine.wizard import jobs, sessions
from havn.engine.wizard import plan as plans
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
    decisions_of,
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
    "PIVOT": edited(GOLD, "FROM silver.wz_invoices\n", "FROM (PIVOT silver.wz_invoices ON customer_name USING sum(amount_ex_vat))\n"),
}


@pytest.mark.parametrize("name", list(REFUSED))
def test_a_plan_is_refused_for(ctx, name):
    assert plans.check_plan(REFUSED[name], ctx), name


def test_what_an_ordinary_plan_needs_still_passes(ctx):
    plan = edited(GOLD, "@assert unique(customer_id)\n",
                  "@assert unique(customer_id)\n@assert revenue >= 0 OR customer_name IS NOT NULL\n"
                  "@assert accepted_values(customer_name, ['A', 'B'])\n@col revenue: Excluding VAT\n")
    plan["files"][METRIC]["content"] = plan["files"][METRIC]["content"].replace(
        "SUM(revenue)", "ROUND(100.0 * SUM(revenue) FILTER (WHERE revenue > 0) / NULLIF(SUM(revenue), 0), 1)")
    assert plans.check_plan(plan, ctx) == []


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
    broken = built_plan(files=[])
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), broken], repair_plan=[broken])
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c), "build", expect="result")
        before = body["step"]["props"]["table"]
        body = step_to(c, body, "wrong", text="no", expect="problem")
        body = step_to(c, body, "back", expect="result")
        assert body["step"]["props"]["table"] == before


def test_undo_keeps_what_another_answer_uses(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        first, second = ready(c, "revenue_per_month"), ready(c, "revenue_per_month")
        saved = step_to(c, second, "confirm", expect="schedule")
        step_to(c, saved, "save", {"selected": "daily"}, expect="question_done")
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
        body = step_to(c, body, "build", expect="problem")
        assert query("SELECT x FROM gold.wz_revenue_by_customer") == [("precious",)]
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
        step_to(c, ask_typed(c), "build", expect="problem")
    assert seen["applied"] and sorted(seen["created_files"]) == sorted(BUILT)


def test_a_registry_that_cannot_be_written_does_not_stop_the_answer(project, provider, monkeypatch, tmp_path):  # noqa: F811
    blocked = tmp_path / "a_file"
    blocked.write_text("x")
    provider["p"] = scripted()
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c), "build", expect="result")
        monkeypatch.setenv("HAVN_REGISTRY_DIR", str(blocked))
        step_to(c, body, "confirm", expect="schedule")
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
    from havn.engine.wizard.answers import answer_sql

    metrics = {"m": MetricDef(name="m", model="gold.t", measure="SUM(v)", dimensions=["c"])}
    assert "LIMIT" not in answer_sql({"spec": {"metrics": ["m"], "dimensions": ["c"], "limit": 5000}}, metrics)
    assert "LIMIT 10" in answer_sql({"spec": {"metrics": ["m"], "dimensions": ["c"], "limit": 10}}, metrics)


# ---------------------------------------------------------------------------
# Who sees the figures in a check
# ---------------------------------------------------------------------------


def test_checks_hide_their_figures_from_someone_a_policy_limits(project, provider):  # noqa: F811
    from havn.engine.wizard.answers import shown_checks
    from havn.server.deps import _get_shared_conn

    checks = [{"id": "a", "label": {"nb": "Alle", "en": "All"}, "status": "pass",
               "detail": {"nb": "Kari, 5", "en": "Kari, 5"}, "left": "5", "right": "5", "difference": "0"}]
    viewer, admin = {"username": "vi", "role": "viewer"}, {"username": "admin", "role": "admin"}
    with client_for(project) as c:
        connect_sample(c)
        ready(c, "revenue_per_customer_month")
        a = {"models": ["gold.revenue_by_customer_month"], "sources": [], "controls": [], "drill": None}
        conn = _get_shared_conn()
        assert shown_checks(conn, project, checks, a, viewer, "nb")[0]["detail"] == "Kari, 5"
        # On the source table only: the answer's model inherits it through its lineage.
        r = c.post("/api/masking/policies", json={
            "schema_name": "landing", "table_name": "demo_customer", "column_name": "name",
            "method": "redact", "exempted_roles": ["admin"]})
        assert r.status_code == 200, r.text
        assert shown_checks(conn, project, checks, a, viewer, "nb") == [{"id": "a", "label": "Alle", "status": "pass"}]
        assert shown_checks(conn, project, checks, a, admin, "en")[0]["left"] == "5"


def test_checks_are_stored_in_both_languages(project, provider):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        body = ready(c, "revenue_per_month")
        step_to(c, body, "confirm", expect="schedule")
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
    body = settle(c, r.json())
    assert body["step"]["state"] == "column_review", body["step"]
    body = step_to(c, body, "save", {"decisions": decisions_of(body["step"])}, expect="source_done")
    return {"lead": lead, **body}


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


def test_typed_text_comes_back_with_the_step(project, provider):  # noqa: F811
    broken = built_plan(files=[])
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[broken], repair_plan=[broken])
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
        monkeypatch.setattr(deps, "_get_user", gone)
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
        step_to(c, ask_typed(c), "build", expect="problem")
    sent = json.dumps([call["payload"]["failures"] for call in p.calls if call["purpose"] == "repair_plan"])
    assert "invoices_total" in sent and not any(ch.isdigit() for ch in sent)

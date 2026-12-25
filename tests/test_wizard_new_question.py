"""Flow new_question through the HTTP API: ready questions, built plans, repair, undo, limits."""

from __future__ import annotations

import copy
import json

import pytest
import yaml

from havn.engine.ai.providers import LLMProvider
from havn.engine.wizard import plan as plans
from havn.engine.wizard import prompts, sessions
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    decisions_of,
    project,
    provider,
    query,
    run_sample_company,
    settle,
)
from tests.wizard_plans import WHY_OCTOBER, load_orders, margin_plan, webshop_plan

PURPOSE_BY_SYSTEM = {
    prompts.ROUTE_QUESTION: "route_question",
    prompts.BUILD_PLAN: "build_plan",
    prompts.REPAIR_PLAN: "repair_plan",
    prompts.ROUTE_SOURCE: "route_source",
}


class Scripted(LLMProvider):
    """Answers each purpose from its own queue and records every call."""

    name = "fake"
    model = "fake-model"

    def __init__(self, **queues):
        self.queues = {k: list(v) for k, v in queues.items()}
        self.calls: list[dict] = []

    def complete_json(self, *, system, messages, schema=None):
        purpose = PURPOSE_BY_SYSTEM[system]
        payload = json.loads(messages[0]["content"])
        self.calls.append({"purpose": purpose, "system": system, "payload": payload})
        self.last_usage = {"input_tokens": 100, "output_tokens": 20}
        queue = self.queues.get(purpose) or []
        if not queue:
            raise AssertionError(f"unexpected {purpose} call")
        return copy.deepcopy(queue.pop(0) if len(queue) > 1 else queue[0])

    def purposes(self) -> list[str]:
        return [c["purpose"] for c in self.calls]


def built_plan(**changes) -> dict:
    """A correct plan as a model would write it: revenue per customer, plain strings."""
    plan = {
        "title": "Revenue per customer",
        "summary": "Invoiced amount excluding VAT per customer.",
        "steps": ["Joins invoices to customers.", "Adds up the amounts per customer."],
        "assumptions": ["Credit notes count as negative revenue."],
        "files": [
            {"path": "transform/silver/wz_invoices.sql", "content": (
                "@config materialized=table, schema=silver\n"
                "@description One row per invoice with the customer's name\n"
                "@assert unique(invoice_id)\n\n"
                "SELECT i.invoice_id, i.customer_id, c.customer_name, i.invoice_date, i.amount_ex_vat\n"
                "FROM bronze.acc_invoice AS i\n"
                "LEFT JOIN bronze.acc_customer AS c ON c.customer_id = i.customer_id\n")},
            {"path": "transform/gold/wz_revenue_by_customer.sql", "content": (
                "@config materialized=table, schema=gold\n"
                "@description Revenue excluding VAT per customer\n"
                "@assert row_count > 0\n"
                "@assert unique(customer_id)\n\n"
                "SELECT customer_id, customer_name, SUM(amount_ex_vat) AS revenue\n"
                "FROM silver.wz_invoices\n"
                "GROUP BY customer_id, customer_name\n")},
            {"path": "metrics/wz_revenue.yml", "content": (
                "metrics:\n"
                "  - name: wz_revenue\n"
                "    description: Revenue excluding VAT\n"
                "    model: gold.wz_revenue_by_customer\n"
                "    measure: SUM(revenue)\n"
                "    dimensions: [customer_name]\n")},
        ],
        "answer": {
            "slug": "revenue-per-customer",
            "spec": {"metrics": ["wz_revenue"], "dimensions": ["customer_name"], "grain": None,
                     "filters": [], "start": None, "end": None, "order_by": ["wz_revenue desc"], "limit": 5000},
            "chart": {"type": "bar", "x": "customer_name", "y": "wz_revenue", "series": None},
        },
        "drill": {
            "sql": "SELECT invoice_id, amount_ex_vat FROM silver.wz_invoices WHERE customer_name = $customer_name",
            "params": ["customer_name"],
            "measure_column": "amount_ex_vat",
            "aggregate": "sum",
        },
        "controls": [{"id": "invoices_total", "label": "All invoices",
                      "sql": "SELECT SUM(amount_ex_vat) AS value FROM bronze.acc_invoice", "strict": True}],
    }
    plan.update(changes)
    return plan


def with_silver(plan: dict, sql: str) -> dict:
    plan = copy.deepcopy(plan)
    plan["files"][0]["content"] = (
        "@config materialized=table, schema=silver\n"
        "@description One row per invoice with the customer's name\n\n" + sql)
    return plan


#: The silver model casts a text column to INTEGER: DuckDB names the value in its error.
CAST_FAILS = with_silver(built_plan(), (
    "SELECT i.invoice_id, i.customer_id, CAST(c.customer_name AS INTEGER) AS customer_name,\n"
    "       i.invoice_date, i.amount_ex_vat\n"
    "FROM bronze.acc_invoice AS i LEFT JOIN bronze.acc_customer AS c ON c.customer_id = i.customer_id\n"))

#: Joins every invoice to every ledger posting of its customer: the rows repeat.
FAN_OUT = with_silver(built_plan(), (
    "SELECT i.invoice_id, i.customer_id, c.customer_name, i.invoice_date, i.amount_ex_vat\n"
    "FROM bronze.acc_invoice AS i\n"
    "LEFT JOIN bronze.acc_customer AS c ON c.customer_id = i.customer_id\n"
    "JOIN bronze.acc_ledger_posting AS p ON p.customer_id = i.customer_id\n"))

ROUTE_BUILD = {"decision": "build", "playbook_id": None, "question": None, "options": []}


def connect_sample(c) -> None:
    body = run_sample_company(c)
    r = answer(c, body, "save", {"decisions": decisions_of(body["step"])})
    assert r.status_code == 200, r.text
    done = settle(c, r.json())
    assert done["step"]["state"] == "source_done", done["step"]


def start_question(c) -> dict:
    r = c.post("/api/wizard/sessions", json={"kind": "new_question", "locale": "en"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["step"]["state"] == "goal"
    return body


def step_to(c, body, action_id, values=None, text=None, expect=None) -> dict:
    r = answer(c, body, action_id, values, text)
    assert r.status_code == 200, r.text
    body = settle(c, r.json())
    if expect:
        assert body["step"]["state"] == expect, json.dumps(body["step"], ensure_ascii=False)
    return body


def ask_typed(c, text="revenue per customer") -> dict:
    return step_to(c, start_question(c), "continue", {"selected": []}, text=text)


def relations(schema: str) -> set[str]:
    return {r[0] for r in query("SELECT table_name FROM information_schema.tables WHERE table_schema = ?", [schema])}


def add_orders() -> None:
    """A webshop's orders next to the sample company's books."""
    from havn.server.deps import _get_shared_conn

    cur = _get_shared_conn().cursor()
    try:
        load_orders(cur)
    finally:
        cur.close()


def ai_calls() -> list[tuple]:
    return query("SELECT purpose, ok FROM _havn.ai_calls ORDER BY called_at")


class TestReady:
    def test_ready_question_end_to_end_without_a_model_call(self, project, provider):
        from havn.engine.orchestration import preview_plan
        from havn.engine.transform.discovery import build_dag, discover_all_models

        with client_for(project) as c:
            connect_sample(c)
            body = start_question(c)
            ids = [o["id"] for o in body["step"]["props"]["options"]]
            assert "revenue_per_customer_month" in ids and "margin_per_product_group_month" not in ids

            body = step_to(c, body, "continue", {"selected": ["revenue_per_customer_month"]}, expect="plan_review")
            props = body["step"]["props"]
            assert props["origin"] == "ready"
            assert "bronze.acc_invoice" in props["sources"]
            assert props["result_columns"] == ["month", "customer_name", "customer_revenue"]

            body = step_to(c, body, "build", expect="result")
            checks = {ch["id"]: ch for ch in body["step"]["props"]["checks"]}
            assert {ch["status"] for ch in checks.values()} == {"pass"}, checks
            assert set(checks) == {"answer_runs", "drill_sums_match", "control_ledger_revenue"}
            table = body["step"]["props"]["table"]
            assert [col["name"] for col in table["columns"]] == ["month", "customer_name", "customer_revenue"]
            assert table["row_count"] > 100

            body = step_to(c, body, "confirm", expect="schedule")
            saved = yaml.safe_load((project / "simple/answers/revenue-per-customer-per-month.yml").read_text())
            assert saved["origin"] == "playbook:revenue_per_customer_month"
            assert saved["models"] == ["silver.sales_invoices", "gold.revenue_by_customer_month"]
            assert "landing.demo_invoice" in saved["sources"]
            assert saved["created_by"] == "local" and saved["session_id"] == body["session"]["id"]

            body = step_to(c, body, "save", {"selected": "daily"}, expect="question_done")
            job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
            assert job["targets"][0] == "ingest/connector_demo_accounting.py"
            assert "gold.revenue_by_customer_month" in job["targets"]
            assert job["resolve"] == "upstream" and job["schedules"] == ["0 6 * * *"]
            saved = yaml.safe_load((project / "simple/answers/revenue-per-customer-per-month.yml").read_text())
            assert saved["job"] == "simple-demo_accounting"

            dag = build_dag(discover_all_models(project))
            kinds = [s["type"] for s in preview_plan(job["targets"], dag, project, resolve="upstream")["steps"]]
            assert kinds.index("ingest") < kinds.index("transform")
            assert body["step"]["actions"][0]["href"] == "/simple/a/revenue-per-customer-per-month"

            assert ai_calls() == []
            assert not (project.parent / "registry/inbox/playbooks").exists()

    def test_second_ready_question_reuses_the_shared_silver_model(self, project, provider):
        with client_for(project) as c:
            connect_sample(c)
            for pb, slug in (("revenue_per_customer_month", "revenue-per-customer-per-month"),
                             ("revenue_per_month", "revenue-per-month")):
                body = step_to(c, start_question(c), "continue", {"selected": [pb]}, expect="plan_review")
                body = step_to(c, body, "build", expect="result")
                assert {ch["status"] for ch in body["step"]["props"]["checks"]} == {"pass"}
                body = step_to(c, body, "confirm", expect="schedule")
                body = step_to(c, body, "save", {"selected": "weekly"}, expect="question_done")
                assert (project / f"simple/answers/{slug}.yml").is_file()
            job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
            assert {"gold.revenue_by_customer_month", "gold.revenue_by_month"} <= set(job["targets"])
            assert job["schedules"] == ["0 6 * * 1"]

    def test_no_source_offers_to_connect_one(self, project, provider):
        with client_for(project) as c:
            body = start_question(c)
            assert body["step"]["component"] == "message"
            r = answer(c, body, "connect")
            assert r.status_code == 200 and r.json()["session"]["kind"] == "new_source"


class TestResultDrill:
    def test_a_number_can_be_opened_before_the_answer_is_confirmed(self, project, provider):
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, start_question(c), "continue", {"selected": ["revenue_per_customer_month"]},
                           expect="plan_review")
            url = f"/api/wizard/sessions/{body['session']['id']}/drill"
            assert c.get(url, params={"customer_name": "x", "period": "2026-11-01"}).status_code == 409
            body = step_to(c, body, "build", expect="result")
            props = body["step"]["props"]
            assert props["drill"] is True and props["drill_params"] == ["customer_name", "period"]
            assert props["headline"]["period"].startswith("2026-11")
            month, customer, value = props["table"]["rows"][0]
            r = c.get(url, params={"customer_name": customer, "period": month})
            assert r.status_code == 200, r.text
            assert r.json()["aggregate_value"] == pytest.approx(value, abs=0.005)
            assert {n["kind"] for n in r.json()["chain"]} == {"model", "source"}
            assert c.get(url, params={"customer_name": customer}).status_code == 400
            assert c.get("/api/wizard/sessions/ws_000000000000/drill").status_code == 404


class TestBuilt:
    def test_built_plan_makes_two_calls_and_a_candidate(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c, "how much did each customer buy?")
            assert body["step"]["state"] == "plan_review", body["step"]
            assert body["step"]["props"]["origin"] == "built"
            body = step_to(c, body, "build", expect="result")
            assert {ch["status"] for ch in body["step"]["props"]["checks"]} == {"pass"}
            body = step_to(c, body, "confirm", expect="schedule")
            step_to(c, body, "save", {"selected": "manual"}, expect="question_done")

        assert fake.purposes() == ["route_question", "build_plan"]
        assert [r[0] for r in ai_calls()] == ["route_question", "build_plan"]
        build_payload = fake.calls[1]["payload"]
        assert build_payload["goal"] == "how much did each customer buy?"
        assert {t["table"] for t in build_payload["tables"]} >= {"bronze.acc_invoice", "landing.demo_customer"}

        saved = yaml.safe_load((project / "simple/answers/revenue-per-customer.yml").read_text())
        assert saved["origin"] == "model" and saved["title"] == {"en": "Revenue per customer"}
        job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
        assert "schedules" not in job and "gold.wz_revenue_by_customer" in job["targets"]

        candidates = list((project.parent / "registry/inbox/playbooks").glob("*.yml"))
        assert len(candidates) == 1
        cand = yaml.safe_load(candidates[0].read_text())
        assert cand["id"] == candidates[0].stem
        assert cand["examples"] == {"en": ["how much did each customer buy?"]}
        tables = {r["table"]: r["columns"] for r in cand["requires"]}
        assert set(tables) == {"bronze.acc_invoice", "bronze.acc_customer"}
        assert {"amount_ex_vat", "customer_id"} <= set(tables["bronze.acc_invoice"])
        assert cand["review"] == []
        text = candidates[0].read_text()
        assert "local" not in text.split("plan:")[0] and str(project) not in text

    def test_labels_and_unit_follow_the_answer(self, project, provider):
        plan = built_plan()
        plan["answer"].update(unit="kr", labels={"customer_name": "Buyer", "WZ_Revenue": "Bought for", "invoice_id": "Invoice"})
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c, "how much did each customer buy?")
            assert body["step"]["props"]["labels"]["wz_revenue"] == "Bought for"
            body = step_to(c, body, "build", expect="result")
            props = body["step"]["props"]
            assert [col["label"] for col in props["table"]["columns"]] == ["Buyer", "Bought for"]
            assert props["headline"]["unit"] == "kr"
            customer = {"customer_name": props["table"]["rows"][0][0]}
            drill = c.get(f"/api/wizard/sessions/{body['session']['id']}/drill", params=customer).json()
            # A column the plan did not name falls back to its own name in the client.
            assert [col.get("label") for col in drill["columns"]] == ["Invoice", None]
            step_to(c, body, "confirm", expect="schedule")

            saved = c.get("/api/simple/answers/revenue-per-customer").json()
            assert [col["label"] for col in saved["table"]["columns"]] == ["Buyer", "Bought for"]
            assert saved["headline"]["unit"] == "kr"
            assert c.get("/api/simple/home").json()["answers"][0]["headline"]["unit"] == "kr"
        assert plans.plain(plans.localise(plan, "en")) == plan

    def test_a_caveat_stands_at_the_number_everywhere(self, project, provider):
        said = "You asked for the contribution margin. The books have no cost of goods, so this is the operating margin."
        plan = built_plan()
        plan["answer"]["caveat"] = said
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan, built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c, "margin")
            assert body["step"]["props"]["caveat"] == said
            body = step_to(c, body, "build", expect="result")
            shown = body["step"]["props"]["answer"]
            assert shown["caveat"] == said and shown["assumptions"] == plan["assumptions"]
            step_to(c, body, "confirm", expect="schedule")
            path = project / "simple/answers/revenue-per-customer.yml"
            assert yaml.safe_load(path.read_text())["caveat"] == {"en": said}
            assert c.get("/api/simple/answers/revenue-per-customer").json()["answer"]["caveat"] == said
            assert c.get("/api/simple/home").json()["answers"][0]["caveat"] == said

            old = yaml.safe_load(path.read_text())
            del old["caveat"]
            path.write_text(yaml.safe_dump(old))
            assert c.get("/api/simple/answers/revenue-per-customer").json()["answer"]["caveat"] is None
            assert c.get("/api/simple/home").json()["answers"][0]["caveat"] is None
        assert plans.plain(plans.localise(plan, "nb")) == plan
        cand = next((project.parent / "registry/inbox/playbooks").glob("*.yml"))
        assert yaml.safe_load(cand.read_text())["plan"]["answer"]["caveat"] == {"en": said}

    def test_a_ratio_is_checked_row_by_row_and_opens(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[margin_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c, "margin per month"), "build", expect="result")
            props = body["step"]["props"]
            assert {ch["status"] for ch in props["checks"]} == {"pass"}, props["checks"]
            month, value = props["table"]["rows"][0]
            url = f"/api/wizard/sessions/{body['session']['id']}/drill"
            assert c.get(url, params={"period": month}).json()["aggregate_value"] == pytest.approx(value, abs=0.005)
            step_to(c, body, "confirm", expect="schedule")
            at = "/api/simple/answers/driftsmargin-per-maaned"
            got = c.get(at + "/drill", params={"period": month}).json()
            assert got["aggregate_value"] == pytest.approx(value, abs=0.005)
            assert {ch["status"] for ch in c.post(at + "/check").json()["checks"]} == {"pass"}
        cand = yaml.safe_load(next((project.parent / "registry/inbox/playbooks").glob("*.yml")).read_text())
        assert cand["plan"]["drill"] == margin_plan()["drill"]
        from havn.engine.wizard.registry import problems_elsewhere

        assert problems_elsewhere(cand) == []

    def test_a_question_about_one_month_shows_that_month_first(self, project, provider):
        plan = margin_plan()
        plan["answer"]["period"] = "2026-10-01"
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c, "what was the margin in October?"), "build", expect="result")
            props = body["step"]["props"]
            months = {r[0][:10]: r[1] for r in props["table"]["rows"]}
            head = props["headline"]
            assert max(months) == "2026-11-01" and head["period"][:10] == "2026-10-01"
            assert head["value"] == pytest.approx(months["2026-10-01"])
            assert head["previous_period"][:10] == "2026-09-01" and head["comparison"] is None
            assert head["previous"] == pytest.approx(months["2026-09-01"])
            step_to(c, body, "confirm", expect="schedule")
            saved = c.get("/api/simple/answers/driftsmargin-per-maaned").json()["headline"]
            assert saved["period"][:10] == "2026-10-01"

    @pytest.mark.parametrize("period", ["October", "2026-13-01"])
    def test_a_period_that_is_no_date_is_refused(self, period, project, provider):
        plan = margin_plan()
        plan["answer"]["period"] = period
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan], repair_plan=[margin_plan()])
        with client_for(project) as c:
            connect_sample(c)
            ask_typed(c, "margin in October")
        assert "answer.period" in str(fake.calls[-1]["payload"]["failures"])

    def test_a_question_about_a_change_is_answered_for_its_own_period(self, project, provider):
        plan = margin_plan(comparison=WHY_OCTOBER)
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c, "why did the margin fall in October?"), "build", expect="result")
            props = body["step"]["props"]
            months = {r[0][:10]: r[1] for r in props["table"]["rows"]}
            head = props["headline"]
            found = head["comparison"]
            assert head["period"][:10] == found["period"] == "2026-10-01" and max(months) == "2026-11-01"
            assert head["value"] == found["value"] == pytest.approx(months["2026-10-01"])
            assert head["previous"] == pytest.approx(months["2026-09-01"])
            # The margin rose, and the question said it fell.
            assert found["assumed"] == "down" and found["change"] > 0 and found["holds"] is False
            assert sum(p["effect"] for p in found["parts"]) == pytest.approx(found["change"], abs=1e-9)
            sizes = [abs(p["effect"]) for p in found["parts"]]
            assert sizes == sorted(sizes, reverse=True)
            checks = {ch["id"]: ch["status"] for ch in props["checks"]}
            assert checks["comparison"] == "pass" and set(checks.values()) == {"pass"}

            step_to(c, body, "confirm", expect="schedule")
            at = "/api/simple/answers/driftsmargin-per-maaned"
            assert c.get(at).json()["headline"]["comparison"] == found
            assert c.get("/api/simple/home").json()["answers"][0]["headline"]["comparison"] == found
            assert {ch["status"] for ch in c.post(at + "/check").json()["checks"]} == {"pass"}

            # New data that takes the period away is said, and nothing is computed from what is left.
            query("DELETE FROM gold.wz_margin_by_month WHERE month_start = DATE '2026-10-01'")
            head = c.get(at).json()["headline"]
            assert head["value"] is None and head["comparison"]["missing"] is True
            assert {ch["id"]: ch["status"] for ch in c.post(at + "/check").json()["checks"]}["comparison"] == "fail"
        assert plans.plain(plans.localise(plan, "nb")) == plan
        cand = yaml.safe_load(next((project.parent / "registry/inbox/playbooks").glob("*.yml")).read_text())
        assert {"2026-10-01", "2026-09-01"} <= set(cand["review"])

    def test_two_sources_with_the_same_money_are_asked_about(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[webshop_plan()])
        with client_for(project) as c:
            connect_sample(c)
            add_orders()
            body = ask_typed(c, "share from the webshop")
            step = body["step"]
            assert step["state"] == "clarify", step
            assert "nettbutikk_ordre" in step["body"] and "Sample company" in step["body"]
            options = {o["label"]: o["id"] for o in step["props"]["options"]}
            inside = "Yes, everything in nettbutikk_ordre is also in Sample company"
            assert inside in options and "I do not know" in options
            tables = {t["table"]: t for t in fake.calls[0]["payload"]["tables"]}
            assert tables["bronze.acc_invoice"]["source"] == tables["landing.demo_invoice"]["source"] == "Sample company"
            assert "kundenavn" in tables["landing.nettbutikk_ordre"]["columns"]

            body = step_to(c, body, "continue", {"selected": [options[inside]]}, expect="plan_review")
            assert fake.purposes() == ["route_question", "build_plan", "build_plan"]
            assert fake.calls[-1]["payload"]["clarifications"][-1]["answer"] == inside
            assert body["step"]["props"]["choices"] == [inside]

            body = step_to(c, body, "build", expect="result")
            checks = {ch["id"]: ch for ch in body["step"]["props"]["checks"]}
            assert {ch["status"] for ch in checks.values()} == {"pass"}, checks
            assert {"control_books_revenue", "control_webshop_orders", "parts", "sources", "link_1"} <= set(checks)
            # "Change something" builds on the same choice and does not ask again.
            body = step_to(c, body, "wrong", text="only this year", expect="plan_review")
            assert fake.calls[-1]["payload"]["clarifications"][-1]["answer"] == inside
            step_to(c, step_to(c, body, "build", expect="result"), "confirm", expect="schedule")
            again = c.post("/api/simple/answers/nettbutikkens-andel/check").json()["checks"]
            assert {ch["id"]: ch["status"] for ch in again} == {k: "pass" for k in checks}
        cand = yaml.safe_load(next((project.parent / "registry/inbox/playbooks").glob("*.yml")).read_text())
        assert {"landing.nettbutikk_ordre", "bronze.acc_customer"} <= {r["table"] for r in cand["requires"]}
        from havn.engine.wizard.registry import problems_elsewhere

        assert problems_elsewhere(cand) == []

    def test_a_repair_that_brings_in_another_source_asks_too(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[FAN_OUT], repair_plan=[webshop_plan()])
        with client_for(project) as c:
            connect_sample(c)
            add_orders()
            body = step_to(c, ask_typed(c), "build", expect="clarify")
            assert "nettbutikk_ordre" in body["step"]["body"]
            assert not list((project / "transform/gold").glob("wz_*"))

    def test_the_router_may_ask_about_the_same_money(self, project, provider):
        asks = {"decision": "clarify", "playbook_id": None, "question": "Are webshop orders invoiced too?",
                "options": ["Yes", "No"], "about": "overlap"}
        fake = provider["p"] = Scripted(route_question=[asks, ROUTE_BUILD], build_plan=[webshop_plan()])
        with client_for(project) as c:
            connect_sample(c)
            add_orders()
            body = ask_typed(c, "share from the webshop")
            assert body["step"]["body"] == "Are webshop orders invoiced too?"
            step_to(c, body, "continue", {"selected": ["o1"]}, expect="plan_review")
        assert fake.purposes() == ["route_question", "route_question", "build_plan"]

    def test_routing_to_a_playbook_uses_it(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[
            {"decision": "playbook", "playbook_id": "revenue_per_month", "question": None, "options": []}])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c, "monthly sales")
            assert body["step"]["props"]["origin"] == "ready"
        assert fake.purposes() == ["route_question"]

    def test_routing_to_an_unknown_playbook_builds(self, project, provider):
        fake = provider["p"] = Scripted(
            route_question=[{"decision": "playbook", "playbook_id": "nope", "question": None, "options": []}],
            build_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c)
            assert body["step"]["props"]["origin"] == "built"
        assert fake.purposes() == ["route_question", "build_plan"]

    def test_invalid_plan_twice_is_a_problem(self, project, provider):
        bad = built_plan()
        bad["files"][1]["content"] = bad["files"][1]["content"].replace("@assert row_count > 0\n", "")
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[bad], repair_plan=[bad])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c)
            assert body["step"]["state"] == "problem"
            assert "row_count > 0" in body["step"]["props"]["details"]
        assert fake.purposes() == ["route_question", "build_plan", "repair_plan"]
        assert fake.calls[2]["payload"]["failures"][0]["check"] == "plan_gold_asserts"
        lines = (project.parent / "registry/inbox/requests.jsonl").read_text().splitlines()
        assert json.loads(lines[-1])["kind"] == "question"


class TestRepair:
    def test_failed_verification_is_repaired_once(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[CAST_FAILS],
                                        repair_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            names = [r[0] for r in query("SELECT customer_name FROM bronze.acc_customer")]
            body = ask_typed(c)
            body = step_to(c, body, "build", expect="result")
            assert {ch["status"] for ch in body["step"]["props"]["checks"]} == {"pass"}
        assert fake.purposes() == ["route_question", "build_plan", "repair_plan"]
        repair = fake.calls[2]["payload"]
        assert repair["failures"], repair
        assert repair["previous_plan"]["title"] == "Revenue per customer"
        sent = json.dumps(repair["failures"])
        for name in names:
            assert name not in sent
        assert all(set(f) == {"check", "summary"} for f in repair["failures"])

    def test_fan_out_fails_on_the_control_and_is_undone(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[FAN_OUT], repair_plan=[FAN_OUT])
        keep = project / "transform/gold/keep_me.sql"
        keep.write_text("@config materialized=table, schema=gold\n@description Kept\nSELECT 42 AS answer\n")
        with client_for(project) as c:
            connect_sample(c)
            query("CREATE SCHEMA IF NOT EXISTS gold")
            query("CREATE TABLE gold.keep_me AS SELECT 42 AS answer")

            body = ask_typed(c)
            body = step_to(c, body, "build", expect="problem")
            assert "control" in json.dumps(fake.calls[2]["payload"]["failures"])
            assert "invoices_total" in body["step"]["props"]["details"] or "differs" in body["step"]["props"]["details"]

            assert keep.is_file() and "keep_me" in relations("gold")
            assert query("SELECT answer FROM gold.keep_me")[0][0] == 42
            for path in ("transform/silver/wz_invoices.sql", "transform/gold/wz_revenue_by_customer.sql",
                         "metrics/wz_revenue.yml"):
                assert not (project / path).exists(), path
            assert "wz_revenue_by_customer" not in relations("gold")
            assert "wz_invoices" not in relations("silver")
            assert (project / "transform/bronze/acc_invoice.sql").is_file()
        assert fake.purposes() == ["route_question", "build_plan", "repair_plan"]


def negative(plan: dict) -> dict:
    """``plan`` with its amounts turned around everywhere, so every check but the bounds agrees."""
    plan = replace_files(plan, "i.amount_ex_vat\n", "-i.amount_ex_vat AS amount_ex_vat\n")
    plan["controls"][0]["sql"] = "SELECT -SUM(amount_ex_vat) AS value FROM bronze.acc_invoice"
    plan["answer"]["range"] = {"min": 0, "max": None}
    return plan


class TestImpossible:
    def test_an_impossible_number_is_not_an_answer_and_not_for_the_model_to_repair(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[negative(built_plan())])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c, "how long does the money last?"), "build", expect="problem")
            props = body["step"]["props"]
            assert props["details"].startswith("The data cannot answer this question")
            assert "cannot be below 0" in props["details"]
            assert [a["id"] for a in body["step"]["actions"]][0] == "back"
            assert "retry" not in [a["id"] for a in body["step"]["actions"]]
            assert "wz_revenue_by_customer" not in relations("gold")
            body = step_to(c, body, "back", expect="plan_review")
        assert fake.purposes() == ["route_question", "build_plan"]

    def test_a_repair_of_something_else_keeps_the_bounds(self, project, provider):
        fan_out = copy.deepcopy(FAN_OUT)
        fan_out["answer"]["range"] = {"min": 0}
        widened = negative(built_plan())
        widened["answer"]["range"] = {"min": -1e9}
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[fan_out], repair_plan=[widened])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="problem")
            assert "cannot be below 0" in body["step"]["props"]["details"]
        assert fake.purposes() == ["route_question", "build_plan", "repair_plan"]

    def test_a_saved_number_that_becomes_impossible_is_taken_down(self, project, provider):
        plan = built_plan()
        plan["answer"]["range"] = {"max": 1e9}
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="result")
            step_to(c, body, "confirm", expect="schedule")
            at = "/api/simple/answers/revenue-per-customer"
            assert c.get(at).json()["headline"]["value"] > 0
            query("UPDATE gold.wz_revenue_by_customer SET revenue = 2e9")
            head = c.get(at).json()["headline"]
            assert head["impossible"] is True and head["value"] is None and head["periods"] == []
            checks = {ch["id"]: ch["status"] for ch in c.post(at + "/check").json()["checks"]}
            assert checks["within_bounds"] == "fail"
            card = c.get("/api/simple/home").json()["answers"][0]
            assert card["status"] == "failed" and card["headline"]["impossible"] is True


CANNOT = {"cannot": {"reason": "The books have no account for cost of goods",
                     "alternatives": ["Operating margin per month", "Revenue per month"]}}


def hollow_plan() -> dict:
    """Revenue less a cost of goods the books do not have."""
    plan = replace_files(built_plan(), "SUM(amount_ex_vat) AS revenue\n", "SUM(amount_ex_vat) AS revenue, 0 AS cogs\n")
    plan["files"][2]["content"] = plan["files"][2]["content"].replace("SUM(revenue)", "SUM(revenue) - SUM(cogs)")
    plan["controls"][0]["of"] = "SUM(revenue)"
    return plan


class TestCannot:
    def test_the_builder_can_say_that_the_data_lacks_something(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[CANNOT, built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c, "gross margin per month")
            step = body["step"]
            assert step["state"] == "clarify" and step["title"] == "The data does not have this"
            assert step["body"] == "The books have no account for cost of goods. What do you want to see instead?"
            assert [o["label"] for o in step["props"]["options"]] == CANNOT["cannot"]["alternatives"]
            body = step_to(c, body, "continue", {"selected": ["o1"]}, expect="plan_review")
            assert body["step"]["props"]["choices"] == ["Operating margin per month"]
            session = sessions.load(project, body["session"]["id"])
            assert session.data["clarify_rounds"] == 0
        # The choice is complete, so the router is not asked again.
        assert fake.purposes() == ["route_question", "build_plan", "build_plan"]
        assert fake.calls[-1]["payload"]["clarifications"][-1]["answer"] == "Operating margin per month"
        requests = (project.parent / "registry/inbox/requests.jsonl").read_text()
        assert "gross margin per month" in requests

    def test_it_is_not_asked_twice(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[CANNOT])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "continue", {"selected": ["o1"]}, expect="problem")
            assert "no account for cost of goods" in body["step"]["props"]["details"]
            # Back is the same question, where something else can be picked.
            body = step_to(c, body, "back", expect="clarify")
            assert len(body["step"]["props"]["options"]) == 2
        assert fake.purposes() == ["route_question", "build_plan", "build_plan"]

    def test_a_number_with_a_part_missing_goes_the_same_way(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[hollow_plan(), built_plan()],
                                        repair_plan=[CANNOT])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="clarify")
            assert "What do you want to see instead?" in body["step"]["body"]
            labels = [o["label"] for o in body["step"]["props"]["options"]]
            assert labels == [*CANNOT["cannot"]["alternatives"], "Zero is right. Show the number anyway."]
            assert not list((project / "transform/gold").glob("wz_*"))
            assert fake.calls[-1]["payload"]["failures"][0]["check"] == "empty_part"
            body = step_to(c, body, "continue", {"selected": ["o2"]}, expect="plan_review")
            step_to(c, body, "build", expect="result")

    def test_a_model_that_insists_does_not_get_its_number_through(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[hollow_plan()], repair_plan=[hollow_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="clarify")
            assert body["step"]["body"].startswith("cogs is 0 in all the data")
            options = {o["label"]: o["id"] for o in body["step"]["props"]["options"]}
            assert "Revenue per month" in options and len(options) == 4
            ready = step_to(c, body, "continue", {"selected": [options["Revenue per month"]]}, expect="plan_review")
            assert ready["step"]["props"]["origin"] == "ready"

    def test_the_user_can_say_that_the_zero_is_right(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[hollow_plan()], repair_plan=[hollow_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="clarify")
            anyway = body["step"]["props"]["options"][-1]["id"]
            body = step_to(c, body, "continue", {"selected": [anyway]}, expect="result")
            checks = {ch["id"]: ch["status"] for ch in body["step"]["props"]["checks"]}
            assert checks["empty_part"] == "warn"
            step_to(c, body, "confirm", expect="schedule")
            again = c.post("/api/simple/answers/revenue-per-customer/check").json()["checks"]
            assert {ch["id"]: ch["status"] for ch in again}["empty_part"] == "warn"
        cand = yaml.safe_load(next((project.parent / "registry/inbox/playbooks").glob("*.yml")).read_text())
        assert "accepts_zero" not in cand["plan"]


class TestFeedback:
    def test_wrong_sends_the_feedback_and_the_next_build_replaces_the_last(self, project, provider):
        fake = provider["p"] = Scripted(build_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, start_question(c), "continue", {"selected": ["revenue_per_customer_month"]},
                           expect="plan_review")
            body = step_to(c, body, "build", expect="result")
            assert "revenue_by_customer_month" in relations("gold")

            r = answer(c, body, "wrong")
            assert r.status_code == 200 and r.json()["step"]["state"] == "result"
            assert r.json()["step"]["error"]
            body = step_to(c, r.json(), "wrong", text="leave out credit notes", expect="plan_review")
            assert "revenue_by_customer_month" in relations("gold")
            step_to(c, body, "build", expect="result")
            assert "revenue_by_customer_month" not in relations("gold")
            assert not (project / "transform/gold/revenue_by_customer_month.sql").exists()
            assert not (project / "transform/silver/sales_invoices.sql").exists()
            assert (project / "transform/bronze/acc_invoice.sql").is_file()
        assert fake.purposes() == ["build_plan"]
        assert fake.calls[0]["payload"]["feedback"] == ["leave out credit notes"]
        assert fake.calls[0]["payload"]["goal"] == "Revenue per customer per month"


class TestLimits:
    def test_fourth_change_round_is_refused(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c)
            for i in range(3):
                body = step_to(c, body, "change", text=f"change {i}", expect="plan_review")
            r = answer(c, body, "change", text="one more")
            assert r.status_code == 200
            step = r.json()["step"]
            assert step["state"] == "problem"
            assert step["props"]["details"] == "The plan has been changed too many times. Start a new question."
        assert fake.purposes() == ["route_question"] + ["build_plan"] * 4
        assert fake.calls[-1]["payload"]["feedback"] == ["change 0", "change 1", "change 2"]

    def test_change_needs_text(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c)
            r = answer(c, body, "change")
            assert r.json()["step"]["state"] == "plan_review" and r.json()["step"]["error"]

    def test_third_clarify_round_is_refused(self, project, provider):
        clarify = {"decision": "clarify", "playbook_id": None, "question": "Which amount?",
                   "options": ["Excluding VAT", "Including VAT"]}
        fake = provider["p"] = Scripted(route_question=[clarify], build_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c, "sales")
            assert body["step"]["state"] == "clarify" and body["step"]["component"] == "choice"
            body = step_to(c, body, "continue", {"selected": ["o1"]}, expect="clarify")
            body = step_to(c, body, "continue", {"selected": []}, text="per customer", expect="plan_review")
        assert fake.purposes() == ["route_question"] * 3 + ["build_plan"]
        assert fake.calls[2]["payload"]["clarifications"] == [
            {"question": "Which amount?", "answer": "Excluding VAT"},
            {"question": "Which amount?", "answer": "per customer"},
        ]

    def test_the_choice_reaches_every_builder_call(self, project, provider):
        clarify = {"decision": "clarify", "playbook_id": None, "question": "Which costs?",
                   "options": ["Cost of goods only", "All costs"]}
        bad = built_plan()
        bad["files"][1]["content"] = bad["files"][1]["content"].replace("@assert row_count > 0\n", "")
        fake = provider["p"] = Scripted(route_question=[clarify, ROUTE_BUILD], build_plan=[bad, CAST_FAILS],
                                        repair_plan=[built_plan()])
        chosen = [{"question": "Which costs?", "answer": "Cost of goods only"}]
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c, "contribution margin")
            body = step_to(c, body, "continue", {"selected": ["o1"]}, expect="plan_review")
            assert body["step"]["props"]["choices"] == ["Cost of goods only"]
            sessions.forget_scan()  # as after a restart: the session is read from disk
            body = step_to(c, body, "change", text="per customer", expect="plan_review")
            step_to(c, body, "build", expect="result")
        builder = [call for call in fake.calls if call["purpose"] != "route_question"]
        assert [call["purpose"] for call in builder] == ["build_plan", "repair_plan", "build_plan", "repair_plan"]
        assert all(call["payload"]["clarifications"] == chosen for call in builder)
        assert all("clarifications is binding" in call["system"] for call in builder)

    def test_going_back_to_a_question_replaces_its_answer(self, project, provider):
        clarify = {"decision": "clarify", "playbook_id": None, "question": "Which costs?",
                   "options": ["Cost of goods only", "All costs"]}
        bad = built_plan(answer={"slug": "x", "spec": {}, "chart": {}})
        fake = provider["p"] = Scripted(route_question=[clarify, ROUTE_BUILD], build_plan=[bad, built_plan()],
                                        repair_plan=[bad])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c, "margin"), "continue", {"selected": ["o1"]}, expect="problem")
            body = step_to(c, body, "back", expect="clarify")
            assert body["step"]["body"] == "Which costs?"
            step_to(c, body, "continue", {"selected": ["o2"]}, expect="plan_review")
        assert fake.calls[-1]["payload"]["clarifications"] == [{"question": "Which costs?", "answer": "All costs"}]

    def test_clarify_without_options_uses_compose(self, project, provider):
        clarify = {"decision": "clarify", "playbook_id": None, "question": "For which period?", "options": []}
        provider["p"] = Scripted(route_question=[clarify, ROUTE_BUILD], build_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c, "sales")
            assert body["step"]["component"] == "compose"
            assert body["step"]["props"]["children"] == [{"kind": "text", "value": "For which period?"}]
            body = step_to(c, body, "continue", text="last year", expect="plan_review")


@pytest.mark.parametrize("cron_id,cron", [("hourly", "0 * * * *")])
def test_schedule_options(project, provider, cron_id, cron):
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, start_question(c), "continue", {"selected": ["outstanding_per_customer"]},
                       expect="plan_review")
        body = step_to(c, body, "build", expect="result")
        assert {ch["status"] for ch in body["step"]["props"]["checks"]} == {"pass"}
        body = step_to(c, body, "confirm", expect="schedule")
        assert [o["id"] for o in body["step"]["props"]["options"]] == ["daily", "weekly", "hourly", "manual"]
        step_to(c, body, "save", {"selected": cron_id}, expect="question_done")
    job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
    assert job["schedules"] == [cron]


def _ask_and_schedule(c, playbook: str) -> dict:
    body = step_to(c, start_question(c), "continue", {"selected": [playbook]}, expect="plan_review")
    body = step_to(c, body, "build", expect="result")
    body = step_to(c, body, "confirm", expect="schedule")
    step_to(c, body, "save", {"selected": "daily"}, expect="question_done")
    return body["step"]


def _job_spec(project):
    from havn.engine.scheduler import collect_schedules

    specs, errors, _ = collect_schedules(project)
    assert not errors, errors
    return next(s for s in specs if s.name == "simple-demo_accounting")


class TestScheduleTimezone:
    def test_without_a_workspace_zone_jobs_run_in_oslo(self, project, provider):
        with client_for(project) as c:
            connect_sample(c)
            step = _ask_and_schedule(c, "outstanding_per_customer")
        assert step["props"]["timezone"] == "Europe/Oslo"
        job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
        assert job["timezone"] == "Europe/Oslo"
        spec = _job_spec(project)
        assert spec.timezone == "Europe/Oslo"
        from datetime import datetime as dt
        from datetime import timezone as tzmod

        from havn.engine.scheduler import next_run

        fire = next_run(spec, dt(2026, 12, 18, 12, 0, tzinfo=tzmod.utc))
        assert fire == dt(2026, 12, 19, 5, 0, tzinfo=tzmod.utc)  # 06:00 in Oslo in winter

    def test_the_workspace_zone_is_inherited(self, project, provider):
        cfg = project / "project.yml"
        cfg.write_text(cfg.read_text() + "scheduler:\n  timezone: America/New_York\n")
        with client_for(project) as c:
            connect_sample(c)
            step = _ask_and_schedule(c, "outstanding_per_customer")
        assert step["props"]["timezone"] == "America/New_York"
        job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
        assert "timezone" not in job
        assert _job_spec(project).timezone == "America/New_York"

    def test_a_zone_set_on_the_job_is_kept(self, project, provider):
        path = project / "orchestration/simple-demo-accounting.yml"
        with client_for(project) as c:
            connect_sample(c)
            _ask_and_schedule(c, "outstanding_per_customer")
            job = yaml.safe_load(path.read_text())
            job["timezone"] = "UTC"
            path.write_text(yaml.safe_dump(job))
            _ask_and_schedule(c, "revenue_per_month")
        job = yaml.safe_load(path.read_text())
        assert job["timezone"] == "UTC"
        assert any("revenue" in t for t in job["targets"]), job["targets"]


class TestRegistry:
    def test_approved_playbook_is_offered_and_wins_on_a_clash(self, project, provider):
        from havn.engine.wizard import library

        raw = {"id": "revenue_per_month", "version": 2, "provider": "accounting.v1",
               "requires": [{"table": "bronze.acc_invoice", "columns": ["amount_ex_vat"]}],
               "examples": {"en": ["sales by month"]}, "plan": library.plan_of(library.playbook("revenue_per_month"))}
        raw["plan"]["title"] = {"nb": "Salg per måned", "en": "Sales per month (registry)"}
        folder = project.parent / "registry/playbooks"
        folder.mkdir(parents=True)
        (folder / "revenue_per_month.yml").write_text(yaml.safe_dump(raw, allow_unicode=True))
        (folder / "broken.yml").write_text("id: other\n")
        with client_for(project) as c:
            connect_sample(c)
            options = {o["id"]: o["label"] for o in start_question(c)["step"]["props"]["options"]}
        assert options["revenue_per_month"] == "Sales per month (registry)"
        assert "broken" not in options and "other" not in options

    def test_candidate_review_lists_literals_and_long_numbers(self):
        from havn.engine.wizard.registry import derive_requires, review_items

        plan = replace_files(built_plan(), "FROM silver.wz_invoices\n",
                             "FROM silver.wz_invoices WHERE customer_name <> 'Kari Nordmann' AND customer_id <> 1234567\n")
        plan["controls"][0]["sql"] += " WHERE invoice_date >= DATE '2024-01-01' AND amount_ex_vat < 5000"
        assert review_items(plan) == ["Kari Nordmann", "1234567", "2024-01-01"]
        requires = derive_requires(plan, {"bronze.acc_invoice": {"invoice_id", "customer_id", "amount_ex_vat",
                                                                "invoice_date", "currency"},
                                          "bronze.acc_customer": {"customer_id", "customer_name", "email"}})
        assert requires == [
            {"table": "bronze.acc_customer", "columns": ["customer_id", "customer_name"]},
            {"table": "bronze.acc_invoice", "columns": ["amount_ex_vat", "customer_id", "invoice_date", "invoice_id"]},
        ]


def replace_files(plan: dict, old: str, new: str) -> dict:
    plan = copy.deepcopy(plan)
    for f in plan["files"]:
        f["content"] = f["content"].replace(old, new)
    return plan

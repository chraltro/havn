"""Flow new_question through the HTTP API: ready questions, built plans, repair, undo, limits."""

from __future__ import annotations

import copy
import json
import re
import subprocess
import time

import pytest
import yaml

from havn.engine.ai.providers import LLMProvider, ProviderError
from havn.engine.wizard import jobs, prompts, row_advice, sessions
from havn.engine.wizard import notes
from havn.engine.wizard.meetings import meeting_text
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.texts import explain, findings, replies, text_check
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    project,
    provider,
    query,
    run_sample_company,
    save_columns,
    settle,
)
from tests.wizard_plans import WHY_OCTOBER, load_orders, margin_plan, webshop_plan

PURPOSE_BY_SYSTEM = {
    prompts.ROUTE_QUESTION: "route_question",
    replies.ROUTE_REPLY: "route_reply",
    prompts.BUILD_PLAN: "build_plan",
    prompts.REPAIR_PLAN: "repair_plan",
    prompts.CHANGE_PLAN: "build_plan",
    prompts.CLOSE_BY: "repair_plan",
    prompts.PLAN_DASHBOARD: "plan_dashboard",
    prompts.ROUTE_SOURCE: "route_source",
    explain.SYSTEM: "explain_answer",
    prompts.PLAN_REPORT: "plan_report",
    meeting_text.SYSTEM: "draft_report",
    text_check.SYSTEM: "check_text",
    text_check.MISSING: "check_hidden",
    replies.SYSTEM: "answer_about",
    replies.CHECK: "check_text",
    prompts.WRITE_EXPORT: "write_export",
    findings.SYSTEM: "find_findings",
    findings.CHECK: "check_text",
    row_advice.SYSTEM: "look_through_rows",
    row_advice.CHECK: "check_text",
}


def follows(payload: dict) -> dict:
    """The second reader's answer when it finds nothing wrong."""
    return {"sentences": [{"id": s["id"], "why": "fits", "follows": True} for s in payload["sentences"]]}


class Scripted(LLMProvider):
    """Answers each purpose from its own queue and records every call."""

    name = "fake"
    model = "fake-model"

    def __init__(self, **queues):
        self.queues = {k: list(v) for k, v in queues.items()}
        self.calls: list[dict] = []
        self.read_for_hidden: list[dict] = []

    def complete_json(self, *, system, messages, schema=None):
        purpose = PURPOSE_BY_SYSTEM[system]
        if purpose == "explain_answer" and not self.queues.get(purpose):
            raise ProviderError("no text")  # an answer stands without one: not what most tests are about
        payload = json.loads(messages[0]["content"])
        if system == text_check.MISSING:
            # Every plan over tables with a hidden column is read once more. It is not what most tests are about.
            self.read_for_hidden.append(payload)
            self.last_usage = {"input_tokens": 100, "output_tokens": 20}
            return follows(payload)
        self.calls.append({"purpose": purpose, "system": system, "payload": payload, "effort": self.effort})
        self.last_usage = {"input_tokens": 100, "output_tokens": 20}
        queue = self.queues.get(purpose) or {"check_text": [follows], "route_reply": [{"decision": "change"}]}.get(purpose, [])
        if not queue:
            raise AssertionError(f"unexpected {purpose} call")
        out = queue.pop(0) if len(queue) > 1 else queue[0]
        return out(payload) if callable(out) else copy.deepcopy(out)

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

CLOSE = {"alternatives": ["Revenue per month", "Revenue per product"]}
ROUTE_BUILD = {"decision": "build", "playbook_id": None, "question": None, "options": []}


def connect_sample(c) -> None:
    done = save_columns(c, run_sample_company(c))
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
    from havn.server.deps import get_shared_conn

    cur = get_shared_conn().cursor()
    try:
        load_orders(cur)
    finally:
        cur.close()


def ai_calls() -> list[tuple]:
    """The calls, without the text about an answer that :class:`Scripted` did not write, and the reading of a plan for hidden columns."""
    return query("SELECT purpose, ok FROM _havn.ai_calls WHERE (ok OR purpose <> 'explain_answer') AND purpose <> 'check_hidden' ORDER BY called_at")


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
            assert set(checks) == {"answer_runs", "drill_sums_match", "control_invoiced",
                                  "control_ledger_revenue"}
            table = body["step"]["props"]["table"]
            assert [col["name"] for col in table["columns"]] == ["month", "customer_name", "customer_revenue"]
            assert table["row_count"] > 100

            body = step_to(c, body, "confirm", expect="question_done")
            # Every morning without being asked, and nothing runs the jobs here, which the page has to say.
            assert "every morning at 06:00" in body["step"]["props"]["text"] and body["step"]["props"]["asleep"] is True
            saved = yaml.safe_load((project / "simple/answers/revenue-per-customer-per-month.yml").read_text())
            assert saved["origin"] == "playbook:revenue_per_customer_month"
            assert saved["models"] == ["silver.sales_invoices", "gold.revenue_by_customer_month"]
            assert "landing.demo_invoice" in saved["sources"]
            assert saved["created_by"] == "local" and saved["session_id"] == body["session"]["id"]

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

    def test_an_answer_is_committed_with_only_its_own_files(self, project, provider):
        def git(*args):
            return subprocess.run(["git", *args], cwd=project, capture_output=True, text=True, check=True).stdout

        with client_for(project) as c:
            connect_sample(c)
            (project / ".gitignore").write_text(".havn/\n*.duckdb*\n")
            git("init", "-b", "main")
            for key, value in (("user.email", "t@havn.dev"), ("user.name", "T"), ("commit.gpgsign", "false")):
                git("config", key, value)
            git("add", "-A")
            git("commit", "-m", "first")
            (project / "notes.sql").write_text("SELECT 1\n")
            body = step_to(c, start_question(c), "continue", {"selected": ["revenue_per_customer_month"]}, expect="plan_review")
            body = step_to(c, step_to(c, body, "build", expect="result"), "confirm", expect="question_done")
            assert body["step"]["props"]["files"]["text"].endswith("files, saved in Git")
            assert git("show", "--format=%s", "--name-only").split("\n")[0] == "Answer: Revenue per customer per month"
            assert set(git("show", "--format=", "--name-only").split()) == set(body["step"]["props"]["files"]["paths"])
            assert git("status", "--porcelain").split() == ["??", "notes.sql"]
            # Another time of the day is a change of the same answer.
            body = set_often(c, body, "weekly")
            assert git("show", "--format=", "--name-only").split() == ["orchestration/simple-demo-accounting.yml"]
            assert c.put("/api/simple/settings/house", json={"commit_answers": False}).json()["commit_answers"] is False
            head = git("rev-parse", "HEAD")
            body = set_often(c, body, "daily")
            assert git("rev-parse", "HEAD") == head and body["step"]["props"]["files"]["text"].count("not in Git yet")

    def test_second_ready_question_reuses_the_shared_silver_model(self, project, provider):
        with client_for(project) as c:
            connect_sample(c)
            for pb, slug in (("revenue_per_customer_month", "revenue-per-customer-per-month"),
                             ("revenue_per_month", "revenue-per-month")):
                body = step_to(c, start_question(c), "continue", {"selected": [pb]}, expect="plan_review")
                body = step_to(c, body, "build", expect="result")
                assert {ch["status"] for ch in body["step"]["props"]["checks"]} == {"pass"}
                body = step_to(c, body, "confirm")
                if pb == "revenue_per_customer_month":
                    body = set_often(c, body, "weekly")
                assert body["step"]["state"] == "question_done"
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
            body = step_to(c, body, "confirm", expect="question_done")
            assert set_often(c, body, "manual")["step"]["props"]["asleep"] is False, "nothing waits for a server that starts jobs"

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
            # The rows behind say it with the words of the answer, also where the drill has not named the column.
            assert [col.get("label") for col in drill["columns"]] == ["Invoice", "Bought for"]
            step_to(c, body, "confirm", expect="question_done")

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
            step_to(c, body, "confirm", expect="question_done")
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
            step_to(c, body, "confirm", expect="question_done")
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
            step_to(c, body, "confirm", expect="question_done")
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

            step_to(c, body, "confirm", expect="question_done")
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
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[webshop_plan(), webshop_plan(), {"title": "The webshop"}])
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
            body = step_to(c, body, "wrong", text="make the title shorter", expect="result")
            assert fake.calls[-1]["payload"]["clarifications"][-1]["answer"] == inside
            step_to(c, body, "confirm", expect="question_done")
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

    def test_the_schedule_takes_in_what_an_engineer_loads(self, project, provider):
        asks = {"decision": "clarify", "playbook_id": None, "question": "Are webshop orders invoiced too?",
                "options": ["Yes", "No"], "about": "overlap"}
        provider["p"] = Scripted(route_question=[asks, ROUTE_BUILD], build_plan=[webshop_plan()])
        with client_for(project) as c:
            connect_sample(c)
            add_orders()
            (project / "ingest/webshop_orders.py").write_text('db.execute("CREATE OR REPLACE TABLE landing.nettbutikk_ordre AS SELECT 1")\n')
            body = step_to(c, ask_typed(c, "share from the webshop"), "continue", {"selected": ["o1"]}, expect="plan_review")
            body = step_to(c, step_to(c, body, "build", expect="result"), "confirm", expect="question_done")
            assert "webshop orders" in body["step"]["props"]["text"]
            body = step_to(c, body, "often", expect="schedule")
            assert "webshop orders" in body["step"]["title"] and "webshop orders" in body["step"]["body"]
        from havn.engine.orchestration import preview_plan
        from havn.engine.transform.discovery import build_dag, discover_all_models

        job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
        steps = preview_plan(job["targets"], build_dag(discover_all_models(project)), project, resolve="upstream")["steps"]
        assert [s["target"] for s in steps if s["type"] == "ingest"] == ["ingest/connector_demo_accounting.py", "ingest/webshop_orders.py"]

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

    @pytest.mark.parametrize(("file", "old", "new"), [
        (2, "    dimensions:", "    filters: [\"customer_name = 'Nobody'\"]\n    dimensions:"),
        (1, "GROUP BY customer_id, customer_name", "GROUP BY ALL HAVING SUM(amount_ex_vat) IS NULL"),
    ])
    def test_an_answer_with_no_rows_is_told_as_nothing_found(self, project, provider, file, old, new):
        """Which products did they stop buying: none is an answer, and nothing that could not be confirmed."""
        none = built_plan()
        none["files"][file]["content"] = none["files"][file]["content"].replace(old, new)
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[none],
                                        repair_plan=[none, none, CLOSE])
        with client_for(project) as c:
            connect_sample(c)
            step = step_to(c, ask_typed(c), "build", expect="clarify")["step"]
            assert step["title"] == "Nothing fits the question"
            assert fake.calls[2]["payload"]["failures"][0]["summary"].startswith("the answer query returned no rows")
            assert "found no rows" in step["body"] and "confirmed" not in step["body"]

    def test_a_plan_that_never_holds_ends_in_what_lies_close_to_the_question(self, project, provider):
        bad = built_plan()
        bad["files"][1]["content"] = bad["files"][1]["content"].replace("@assert row_count > 0\n", "")
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[bad, built_plan()],
                                        repair_plan=[bad, bad, {"alternatives": ["Revenue per customer?", *CLOSE["alternatives"]]}])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c)
            step = body["step"]
            # What was refused is kept for whoever looks into it, by the names of the checks.
            kept = json.loads((project / ".havn/wizard/sessions" / f"{body['session']['id']}.json").read_text())["data"]["refused"]
            assert [r["at"] for r in kept] == ["plan", "repair", "repair"] and kept[0]["why"][0]["check"] == "plan_gold_asserts"
            assert step["state"] == "clarify" and step["title"] == "It could not be calculated"
            # The checks' own words are for the model and the log.
            assert "row_count" not in json.dumps(step) and "plan_gold_asserts" not in json.dumps(step)
            labels = [o["label"] for o in step["props"]["options"]]
            # Nor is what was asked offered as something else to ask.
            assert labels == [*CLOSE["alternatives"], "Try the same once more"] and step["free_text"]["enabled"]
            body = step_to(c, body, "continue", {"selected": ["o3"]}, expect="plan_review")
        assert fake.purposes() == ["route_question", "build_plan", "repair_plan", "repair_plan", "repair_plan", "build_plan"]
        assert fake.calls[2]["payload"]["failures"][0]["check"] == "plan_gold_asserts"
        assert fake.calls[2]["payload"]["earlier_failures"] == []
        assert fake.calls[3]["payload"]["earlier_failures"][0]["check"] == "plan_gold_asserts"
        assert fake.calls[4]["system"] == prompts.CLOSE_BY and fake.calls[4]["payload"]["goal"] == "revenue per customer"
        assert fake.calls[5]["payload"]["clarifications"] == []
        lines = (project.parent / "registry/inbox/requests.jsonl").read_text().splitlines()
        assert json.loads(lines[-1])["kind"] == "question"


class TestRepair:
    def test_the_same_part_failing_for_two_numbers_is_put_right_once(self, project, provider, monkeypatch):
        from havn.engine.wizard.plans import reconcile

        real, times = reconcile.reconcile, []

        def twice(*args, **kw):
            checks = real(*args, **kw)
            times.append(1)
            if len(times) == 1:
                control = next(c for c in checks if c["id"].startswith("control_"))
                bad = {**control, "status": "fail", "summary": "Off by 1."}
                return [*(c for c in checks if c is not control), bad, {**bad, "id": f"{control['id']}_again"}]
            return checks

        monkeypatch.setattr(reconcile, "reconcile", twice)
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], repair_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="result")
            assert {ch["status"] for ch in body["step"]["props"]["checks"]} == {"pass"}
        assert [f["summary"] for f in fake.calls[-1]["payload"]["failures"]] == ["Off by 1."]

    def test_a_likely_mistake_is_sent_back_once_and_then_said(self, project, provider, monkeypatch):
        from havn.engine.wizard.plans import two_names

        monkeypatch.setattr(two_names, "found", lambda *a: "two values look alike")
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], repair_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="result")
        assert fake.purposes() == ["route_question", "build_plan", "repair_plan"]
        assert fake.calls[-1]["payload"]["failures"] == [{"check": "two_names", "summary": "two values look alike"}]
        assert [ch["status"] for ch in body["step"]["props"]["checks"] if ch["id"] == "two_names"] == ["warn"]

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

    def test_a_repair_gives_only_what_changes(self, project, provider):
        """The model writes one file, and the rest of the plan stays as it was."""
        part = {"files": [f for f in built_plan()["files"] if f["path"].startswith("transform/silver/")]}
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[CAST_FAILS], repair_plan=[part])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="result")
            assert body["step"]["props"]["answer"]["title"] == "Revenue per customer"
            assert {ch["status"] for ch in body["step"]["props"]["checks"]} == {"pass"}
        assert fake.purposes() == ["route_question", "build_plan", "repair_plan"]

    def test_the_last_try_thinks_longer(self, project, provider):
        bad = built_plan()
        bad["files"][1]["content"] = bad["files"][1]["content"].replace("@assert row_count > 0\n", "")
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[bad], repair_plan=[bad, bad, CLOSE])
        fake.effort = "low"
        with client_for(project) as c:
            connect_sample(c)
            ask_typed(c)
        assert [call["effort"] for call in fake.calls][:4] == ["low", "low", "low", "medium"]

    def test_fan_out_fails_on_the_control_and_is_undone(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[FAN_OUT],
                                        repair_plan=[FAN_OUT, FAN_OUT, CLOSE])
        keep = project / "transform/gold/keep_me.sql"
        keep.write_text("@config materialized=table, schema=gold\n@description Kept\nSELECT 42 AS answer\n")
        with client_for(project) as c:
            connect_sample(c)
            query("CREATE SCHEMA IF NOT EXISTS gold")
            query("CREATE TABLE gold.keep_me AS SELECT 42 AS answer")

            body = ask_typed(c)
            body = step_to(c, body, "build", expect="clarify")
            assert "control" in json.dumps(fake.calls[2]["payload"]["failures"])
            assert "All invoices" in body["step"]["body"] or "differ" in body["step"]["body"], body["step"]["body"]

            assert keep.is_file() and "keep_me" in relations("gold")
            assert query("SELECT answer FROM gold.keep_me")[0][0] == 42
            for path in ("transform/silver/wz_invoices.sql", "transform/gold/wz_revenue_by_customer.sql",
                         "metrics/wz_revenue.yml"):
                assert not (project / path).exists(), path
            assert "wz_revenue_by_customer" not in relations("gold")
            assert "wz_invoices" not in relations("silver")
            assert (project / "transform/bronze/acc_invoice.sql").is_file()
        assert fake.purposes() == ["route_question", "build_plan"] + ["repair_plan"] * 3


def negative(plan: dict) -> dict:
    """``plan`` with its amounts turned around everywhere, so every check but the bounds agrees."""
    plan = replace_files(plan, "i.amount_ex_vat\n", "-i.amount_ex_vat AS amount_ex_vat\n")
    plan["controls"][0]["sql"] = "SELECT -SUM(amount_ex_vat) AS value FROM bronze.acc_invoice"
    plan["answer"]["range"] = {"min": 0, "max": None}
    return plan


class TestImpossible:
    def test_an_impossible_number_is_not_an_answer_and_not_for_the_model_to_repair(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[negative(built_plan())],
                                        repair_plan=[CLOSE])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c, "how long does the money last?"), "build", expect="clarify")
            said = body["step"]["body"]
            assert said.startswith("The data cannot answer this question") and "cannot be below 0" in said
            # The data decides, so another attempt would end the same way.
            assert [o["label"] for o in body["step"]["props"]["options"]] == CLOSE["alternatives"]
            assert "wz_revenue_by_customer" not in relations("gold")
        assert fake.purposes() == ["route_question", "build_plan", "repair_plan"]
        assert fake.calls[-1]["system"] == prompts.CLOSE_BY

    def test_a_repair_of_something_else_keeps_the_bounds(self, project, provider):
        fan_out = copy.deepcopy(FAN_OUT)
        fan_out["answer"]["range"] = {"min": 0}
        widened = negative(built_plan())
        widened["answer"]["range"] = {"min": -1e9}
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[fan_out],
                                        repair_plan=[widened, CLOSE])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="clarify")
            assert "cannot be below 0" in body["step"]["body"]
        assert fake.purposes() == ["route_question", "build_plan", "repair_plan", "repair_plan"]

    def test_a_saved_number_that_becomes_impossible_is_taken_down(self, project, provider):
        plan = built_plan()
        plan["answer"]["range"] = {"max": 1e9}
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="result")
            step_to(c, body, "confirm", expect="question_done")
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

    def test_it_says_so_again_when_the_other_choice_lacks_something_too(self, project, provider):
        other = {"cannot": {"reason": "The books have no hours", "alternatives": ["Revenue per employee"]}}
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[CANNOT, other])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "continue", {"selected": ["o1"]}, expect="clarify")
            assert body["step"]["body"].startswith("The books have no hours.")
            assert [o["label"] for o in body["step"]["props"]["options"]] == ["Revenue per employee"]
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
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[hollow_plan(), built_plan()],
                                        repair_plan=[hollow_plan(), hollow_plan(), CLOSE])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="clarify")
            assert body["step"]["body"].startswith("cogs is 0 in all the data")
            labels = [o["label"] for o in body["step"]["props"]["options"]]
            assert labels == [*CLOSE["alternatives"], "Zero is right. Show the number anyway."]
            body = step_to(c, body, "continue", {"selected": ["o1"]}, expect="plan_review")
            assert body["step"]["props"]["choices"] == ["Revenue per month"]

    def test_the_user_can_say_that_the_zero_is_right(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[hollow_plan()],
                                        repair_plan=[hollow_plan(), hollow_plan(), CLOSE])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c), "build", expect="clarify")
            anyway = body["step"]["props"]["options"][-1]["id"]
            body = step_to(c, body, "continue", {"selected": [anyway]}, expect="result")
            checks = {ch["id"]: ch["status"] for ch in body["step"]["props"]["checks"]}
            assert checks["empty_part"] == "warn"
            step_to(c, body, "confirm", expect="question_done")
            again = c.post("/api/simple/answers/revenue-per-customer/check").json()["checks"]
            assert {ch["id"]: ch["status"] for ch in again}["empty_part"] == "warn"
        cand = yaml.safe_load(next((project.parent / "registry/inbox/playbooks").glob("*.yml")).read_text())
        assert "accepts_zero" not in cand["plan"]


def without_credit_notes(payload: dict) -> dict:
    """What a model sends for "leave out credit notes": the gold model, the drill and the control, and nothing else."""
    before = payload["previous_plan"]
    gold = next(f for f in before["files"] if f["path"].startswith("transform/gold/"))
    return {
        "title": "Revenue without credit notes",
        "files": [{"path": gold["path"], "content": gold["content"].replace("GROUP BY", "WHERE amount_ex_vat > 0\nGROUP BY")}],
        "drill": {**before["drill"], "sql": before["drill"]["sql"] + " AND amount_ex_vat > 0"},
        "controls": [{**before["controls"][0], "sql": before["controls"][0]["sql"] + " WHERE amount_ex_vat > 0"}],
    }


def per_year(**changes) -> dict:
    """The invoiced amount of the newest year, as one figure."""
    plan = built_plan(title="Invoiced")
    plan["files"] = [plan["files"][0], {"path": "transform/gold/wz_invoiced.sql", "content": (
        "@config materialized=table, schema=gold\n@description The invoiced amount of each day\n@assert row_count > 0\n@assert unique(invoice_date)\n\n"
        "SELECT invoice_date, SUM(amount_ex_vat) AS revenue\nFROM silver.wz_invoices\nGROUP BY invoice_date\n")},
        {"path": "metrics/wz_revenue.yml", "content": (
            "metrics:\n  - name: wz_revenue\n    description: Revenue excluding VAT\n    model: gold.wz_invoiced\n"
            "    measure: SUM(revenue)\n    time_dimension: invoice_date\n")}]
    plan["answer"] = {**plan["answer"], "slug": "invoiced", "opens": "number", "chart": {"type": "bar", "x": "year", "y": "wz_revenue"},
                      "spec": {**plan["answer"]["spec"], "dimensions": [], "grain": "year", "order_by": []}}
    plan["drill"] = {"sql": "SELECT invoice_id, invoice_date, amount_ex_vat FROM silver.wz_invoices "
                            "WHERE date_trunc('year', invoice_date) = CAST($period AS DATE)",
                     "params": ["period"], "measure_column": "amount_ex_vat", "aggregate": "sum"}
    return {**plan, **changes}


def per_quarter(payload: dict, only: str = "") -> dict:
    """The same for each quarter, of ``only`` some of the invoices."""
    before = payload["previous_plan"]
    gold = before["files"][1]
    return {
        "files": [{**gold, "content": gold["content"].replace("GROUP BY", f"WHERE {only or True}\nGROUP BY")}],
        "answer": {"spec": {**before["answer"]["spec"], "grain": "quarter"}, "chart": {"type": "bar", "x": "quarter", "y": "wz_revenue"}},
        "drill": {**before["drill"], "sql": before["drill"]["sql"].replace("'year'", "'quarter'") + f" AND {only or True}"},
        "controls": [{**before["controls"][0], "sql": before["controls"][0]["sql"] + f" WHERE {only or True}"}],
    }


def breaks_the_control(payload: dict) -> dict:
    """The same without the control following: the numbers no longer agree."""
    return {"files": without_credit_notes(payload)["files"]}


def repaired(payload: dict) -> dict:
    return {**payload["previous_plan"], "controls": [{**payload["previous_plan"]["controls"][0], "label": "Still not it"}]}


AS_COLUMNS = {"title": "Sales per customer", "answer": {"chart": {"type": "table"}}}


def answer_file(project, slug: str) -> dict:
    return yaml.safe_load((project / f"simple/answers/{slug}.yml").read_text())


def built(c, text="revenue per customer") -> dict:
    return step_to(c, ask_typed(c, text), "build", expect="result")


def saved(c) -> dict:
    return set_often(c, step_to(c, built(c), "confirm", expect="question_done"), "weekly")


def set_often(c, body: dict, how: str) -> dict:
    """The saved page, where how often the numbers are loaded is changed."""
    return step_to(c, step_to(c, body, "often", expect="schedule"), "save", {"selected": how}, expect="question_done")


def follow_up(c, slug: str, text: str, expect: str | None = None) -> dict:
    r = c.post("/api/wizard/sessions", json={"kind": "new_question", "locale": "en", "answer": slug})
    assert r.status_code == 200, r.text
    assert r.json()["step"]["state"] == "follow_up"
    return step_to(c, r.json(), "continue", {"selected": []}, text=text, expect=expect)


def gone(relation: str) -> bool:
    """Whether the gold table goes. It is removed in the background, after the answer to the user."""
    until = time.monotonic() + 30
    while relation in relations("gold") and time.monotonic() < until:
        time.sleep(0.05)
    return relation not in relations("gold")


def total(body: dict) -> float:
    return sum(row[1] for row in body["step"]["props"]["table"]["rows"])


class TestChange:
    """Changing a plan, a result and a saved answer in the user's own words."""

    def test_the_plan_is_changed_and_not_written_again(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), without_credit_notes, AS_COLUMNS])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c)
            body = step_to(c, body, "change", text="leave out credit notes", expect="plan_review")
            sent = fake.calls[-1]
            assert sent["system"] == prompts.CHANGE_PLAN and sent["payload"]["change"] == "leave out credit notes"
            assert sent["payload"]["previous_plan"]["title"] == "Revenue per customer"
            assert body["step"]["body"] == "Revenue without credit notes"
            # Nobody asked about the rest, so it is there to the letter.
            assert body["step"]["props"]["steps"] == built_plan()["steps"]
            session = sessions.load(project, body["session"]["id"])
            first = built_plan()["files"][0]
            assert session.data["plan"]["files"][0] == {**first, "content": plans.with_grain(first["content"])}
            body = step_to(c, body, "change", text="as a table", expect="plan_review")
            assert fake.calls[-1]["payload"]["feedback"] == ["leave out credit notes"]
            assert fake.calls[-1]["payload"]["previous_plan"]["title"] == "Revenue without credit notes"
            assert body["step"]["props"]["choices"] == ["leave out credit notes", "as a table"]
            body = step_to(c, body, "build", expect="result")
            assert {ch["status"] for ch in body["step"]["props"]["checks"]} == {"pass"}

    def test_there_is_no_limit_to_the_changes(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), *({"title": f"Title {i}"} for i in range(6))])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c)
            for i in range(6):
                body = step_to(c, body, "change", text=f"change {i}", expect="plan_review")
            assert fake.calls[-1]["payload"]["feedback"] == [f"change {i}" for i in range(5)]
            # The model gives the last one again: the user is told that nothing happened.
            step = step_to(c, body, "change", text="once more", expect="plan_review")["step"]
            assert "same as before" in step["error"] and "once more" not in step["props"]["choices"]

    def test_the_answer_stays_until_the_changed_one_is_confirmed(self, project, provider):
        put_right = lambda p: {k: v for k, v in without_credit_notes(p).items() if k != "title"}  # noqa: E731
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), put_right])
        with client_for(project) as c:
            connect_sample(c)
            body = built(c)
            before = total(body)
            r = answer(c, body, "wrong")
            assert r.json()["step"]["state"] == "result" and r.json()["step"]["error"]
            body = step_to(c, r.json(), "wrong", text="leave out credit notes", expect="plan_review")
            assert "keep" in [a["id"] for a in body["step"]["actions"]]
            body = step_to(c, body, "build", expect="proposal")
            # What was asked last, and not the question it all began with, stands over the work.
            assert body["session"]["asked"] == "leave out credit notes"
            # What it does to the numbers is said before any of them is changed.
            assert body["step"]["props"]["asked"] == "leave out credit notes" and body["step"]["props"]["rows"]
            assert all(r["before"] != r["after"] for r in body["step"]["props"]["rows"])
            body = step_to(c, body, "use", expect="result")
            assert total(body) > before
            assert {"wz_revenue_by_customer", "wz_revenue_by_customer_2"} <= relations("gold")
            assert body["step"]["props"]["table"]["columns"][1]["name"] == "wz_revenue_2"

            # The one before is a press away, both ways.
            body = step_to(c, body, "previous", expect="result")
            assert total(body) == pytest.approx(before) and body["step"]["props"]["answer"]["title"] == "Revenue per customer"
            body = step_to(c, body, "previous", expect="result")
            assert total(body) > before

            body = step_to(c, body, "confirm", expect="question_done")
            assert gone("wz_revenue_by_customer") and "wz_revenue_by_customer_2" in relations("gold")
            assert not (project / "transform/gold/wz_revenue_by_customer.sql").exists()
            assert not (project / "metrics/wz_revenue.yml").exists()
            # Shared by both, so it stays.
            assert (project / "transform/silver/wz_invoices.sql").is_file()
            kept = answer_file(project, "revenue-per-customer")
            assert kept["goal"] == "revenue per customer (leave out credit notes)"
            assert {x["status"] for x in c.post("/api/simple/answers/revenue-per-customer/check").json()["checks"]} == {"pass"}
        assert fake.purposes() == ["route_question", "build_plan", "route_reply", "build_plan"]

    def test_an_answer_that_was_asked_on_from_is_among_what_was_asked_before(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), without_credit_notes])
        with client_for(project) as c:
            connect_sample(c)
            body = built(c)
            first = total(body)
            body = step_to(c, body, "wrong", text="only the invoices", expect="plan_review")
            body = step_to(c, step_to(c, body, "build", expect="proposal"), "use", expect="result")
            step_to(c, body, "confirm", expect="question_done")
            recent = c.get("/api/simple/home").json()["recent"]
            assert {r.get("slug") or r["text"] for r in recent} == {"revenue-per-customer", "revenue per customer"}
            left = next(r["id"] for r in recent if r.get("id"))
            # It opens as it was, can be saved, and what it is made from is still there.
            earlier = c.get(f"/api/wizard/sessions/{left}").json()
            assert earlier["step"]["state"] == "result" and total(earlier) == pytest.approx(first)
            assert "wz_revenue_by_customer" in relations("gold")
            step_to(c, earlier, "confirm", expect="question_done")
            assert answer_file(project, "revenue-per-customer-2")["goal"] == "revenue per customer"

    @pytest.mark.parametrize("only", ["", "amount_ex_vat > 0"])
    def test_other_steps_of_time_are_held_against_the_same_time(self, project, provider, only):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[per_year(), lambda p: per_quarter(p, only)])
        with client_for(project) as c:
            connect_sample(c)
            year = "SELECT SUM(amount_ex_vat) FROM bronze.acc_invoice WHERE year(invoice_date) = (SELECT max(year(invoice_date)) FROM bronze.acc_invoice)"
            was, now = query(year)[0][0], query(f"{year} AND {only or True}")[0][0]
            asked = step_to(c, start_question(c), "continue", {"selected": []}, text="what have we invoiced this year", expect="plan_review")
            body = step_to(c, step_to(c, asked, "build", expect="result"), "wrong", text="show it per quarter", expect="plan_review")
            # The last quarter is less than the year, and no number has changed: there is nothing to ask about.
            step = step_to(c, body, "build", expect="proposal" if only else "result")["step"]
        if only:
            assert [[int(re.sub(r"\D", "", r[k])) for k in ("before", "after")] for r in step["props"]["rows"]] == [[round(was), round(now)]]

    def test_a_change_that_does_not_hold_leaves_the_answer(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), breaks_the_control, without_credit_notes],
                                        repair_plan=[repaired, repaired, CLOSE])
        with client_for(project) as c:
            connect_sample(c)
            body = built(c)
            before = total(body)
            body = step_to(c, body, "wrong", text="leave out credit notes", expect="plan_review")
            body = step_to(c, body, "build", expect="clarify")
            assert "The answer you had has not changed." in body["step"]["body"]
            assert "wz_revenue_by_customer" in relations("gold") and "wz_revenue_by_customer_2" not in relations("gold")
            kept = step_to(c, body, "keep", expect="result")
            assert total(kept) == pytest.approx(before)
            body = step_to(c, kept, "wrong", text="leave out credit notes", expect="plan_review")
            body = step_to(c, body, "build", expect="proposal")
            # And it can be left at that.
            body = step_to(c, body, "keep", expect="result")
            jobs.wait(body["session"]["id"])
            assert total(body) == pytest.approx(before) and "wz_revenue_by_customer_2" not in relations("gold")
        # The last change is sent on its own again, with the plan that stands and not the one that failed.
        assert fake.calls[-1]["payload"]["change"] == "leave out credit notes"
        assert fake.calls[-1]["payload"]["feedback"] == []
        assert fake.calls[-1]["payload"]["previous_plan"]["title"] == "Revenue per customer"

    def test_what_only_looks_different_is_not_built_again(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), AS_COLUMNS])
        with client_for(project) as c:
            connect_sample(c)
            body = built(c)
            runs = query("SELECT count(*) FROM _havn.run_log")[0][0]
            body = step_to(c, body, "wrong", text="call it sales, and as a table", expect="result")
            props = body["step"]["props"]
            assert props["answer"]["title"] == "Sales per customer" and props["chart"]["type"] == "table"
            assert query("SELECT count(*) FROM _havn.run_log")[0][0] == runs
            step_to(c, body, "confirm", expect="question_done")
            assert answer_file(project, "revenue-per-customer")["models"] == ["silver.wz_invoices", "gold.wz_revenue_by_customer"]

    def test_a_ready_question_is_changed_from_its_own_plan(self, project, provider):
        def largest(payload):
            spec = payload["previous_plan"]["answer"]["spec"]
            return {"title": "The largest customers", "answer": {"spec": {**spec, "limit": 10}}}

        fake = provider["p"] = Scripted(build_plan=[largest])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, start_question(c), "continue", {"selected": ["revenue_per_customer_month"]}, expect="plan_review")
            body = step_to(c, body, "build", expect="result")
            step_to(c, body, "wrong", text="only the ten largest", expect="result")
        sent = fake.calls[1]["payload"]
        assert fake.purposes() == ["route_reply", "build_plan"] and sent["goal"] == "Revenue per customer per month"
        assert "transform/gold/revenue_by_customer_month.sql" in [f["path"] for f in sent["previous_plan"]["files"]]
        assert "controls" in sent["previous_plan"]


@pytest.mark.parametrize(("sentence", "may"), [
    ("The data does not hold the wages.", True),
    ("Lønn mangler i tallene.", True),
    ("There's no column for tax, so it is left out.", True),
    ("Employer's tax isn't in the books.", True),
    ("Cancelled orders are not counted.", False),
    ("Returnerte varer er ikke tatt med.", False),
    ("Adds up the amounts per customer.", False),
    ("Hvem som førte timene er skjult for alle, så bare ansattnummeret brukes.", False),
    ("Returned goods are not counted, and the wages are not in the data.", True),
])
def test_only_a_sentence_that_may_say_something_is_lacking_is_read_again(sentence, may):
    assert text_check.may_say_lacking(sentence) is may


def test_a_hidden_column_is_not_called_missing(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from havn.engine.ai import gate
    from havn.engine.wizard.flows import WizardProblem
    from havn.engine.wizard.flows.question import planning

    ctx = SimpleNamespace(rt=SimpleNamespace(read_cursor=lambda: nullcontext(object()), project_dir=None))
    pctx = SimpleNamespace(sources=SimpleNamespace(columns={"bronze.payslips": {"pay"}, "bronze.orders": {"id"}, "landing.payslips": {"pay"}}))
    plan = {"summary": {"en": "Pay per month. The payslips leave out the employer's tax."}, "answer": {}}
    monkeypatch.setattr(gate, "hidden_columns", lambda conn, schema, table, project_dir: {"employer_tax"} if table == "payslips" else set())
    asked = []

    def reads(ctx, purpose, system, payload, schema, tier):
        asked.append(payload)
        return {"sentences": [{"id": s["id"], "why": "bronze.payslips has employer_tax.", "follows": "tax" not in s["text"]} for s in payload["sentences"]]}

    monkeypatch.setattr(planning, "call_model", reads)
    (said,) = planning._hidden_called_missing(ctx, plan, pctx)
    assert "leave out the employer's tax" in said and "bronze.payslips has employer_tax." in said
    assert asked[0]["hidden"] == {"bronze.payslips": ["employer_tax"]}, "names of columns, and nothing where none is hidden"

    def fails(*args):
        raise WizardProblem("no answer")

    monkeypatch.setattr(planning, "call_model", fails)
    assert planning._hidden_called_missing(ctx, plan, pctx) == []
    monkeypatch.setattr(gate, "hidden_columns", lambda *a: set())
    monkeypatch.setattr(planning, "call_model", lambda *a: 1 / 0)
    assert planning._hidden_called_missing(ctx, plan, pctx) == []


class TestAsked:
    """A question or an objection is answered in words, and the figures stay."""

    QUESTION = {"decision": "question"}
    SAID = {"sentences": [{"text": "Credit notes count as less revenue.", "figures": ["about"]}], "not_here": False}

    def test_a_question_about_a_result_leaves_it_as_it_is(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], route_reply=[self.QUESTION], answer_about=[self.SAID])
        with client_for(project) as c:
            connect_sample(c)
            body = built(c)
            before, tables = body["step"]["props"]["table"], relations("gold")
            body = step_to(c, body, "wrong", text="why are credit notes in this", expect="result")
            assert body["step"]["props"]["reply"]["lines"] == ["Credit notes count as less revenue."]
            assert body["step"]["props"]["reply"]["asked"] == "why are credit notes in this"
            assert body["step"]["props"]["table"] == before and relations("gold") == tables
        assert fake.purposes()[-3:] == ["route_reply", "answer_about", "check_text"] and "method" in fake.calls[-2]["payload"]["about"]

    def test_a_question_about_a_saved_answer_does_too(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], route_reply=[self.QUESTION], answer_about=[self.SAID])
        with client_for(project) as c:
            connect_sample(c)
            saved(c)
            slug = "revenue-per-customer"
            before = c.get(f"/api/simple/answers/{slug}").json()["table"]
            for text in ("why are credit notes in this", "leave out credit notes"):
                assert c.post(f"/api/simple/answers/{slug}/reply", json={"text": text}).json() == {"reply": None, "time": None, "change": False}
            body = c.post("/api/wizard/sessions", json={"kind": "ask_about", "source": slug}).json()
            body = step_to(c, body, "continue", text="why are credit notes in this", expect="told")
            assert body["step"]["props"]["reply"]["lines"] == ["Credit notes count as less revenue."] and body["step"]["props"]["change"] is False
            fake.queues["route_reply"] = [{"decision": "change"}]
            body = c.post("/api/wizard/sessions", json={"kind": "ask_about", "source": slug}).json()
            body = step_to(c, body, "continue", text="leave out credit notes", expect="told")
            assert body["step"]["props"]["change"] is True and body["step"]["props"]["reply"] is None
            assert c.get(f"/api/simple/answers/{slug}").json()["table"] == before
            assert not any(s["kind"] == "ask_about" for s in c.get("/api/simple/home").json()["open_sessions"])
        assert fake.purposes().count("build_plan") == 1

    def test_when_nobody_can_tell_what_it_is_the_figures_stay(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], route_reply=[{"decision": "maybe"}], answer_about=[self.SAID])
        with client_for(project) as c:
            connect_sample(c)
            body = built(c)
            props = step_to(c, body, "wrong", text="leave out credit notes", expect="result")["step"]["props"]
            assert props["reply"]["lines"] == ["Credit notes count as less revenue."] and props["table"] == body["step"]["props"]["table"]

    def test_without_words_it_is_how_it_is_calculated(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], route_reply=[self.QUESTION], answer_about=[{"sentences": [{"text": "It is 12 345.", "figures": ["about"]}], "not_here": False}])
        with client_for(project) as c:
            connect_sample(c)
            reply = step_to(c, built(c), "wrong", text="who said so", expect="result")["step"]["props"]["reply"]
            assert reply["lines"] == built_plan()["steps"] and "This is how it is calculated" in reply["first"]


class TestSaved:
    """Going on from an answer that is saved."""

    def test_it_is_replaced_where_it_is_shown(self, project, provider):
        slug = "revenue-per-customer"
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), without_credit_notes])
        with client_for(project) as c:
            connect_sample(c)
            saved(c)
            before = c.get(f"/api/simple/answers/{slug}").json()
            assert before["can"]["ask"] and before["can"]["rename"]
            board = c.post("/api/simple/dashboards", json={"title": "Money", "answer": slug}).json()["id"]

            body = follow_up(c, slug, "leave out credit notes", expect="plan_review")
            assert next(a for a in body["step"]["actions"] if a["id"] == "keep")["href"] == f"/simple/a/{slug}"
            body = step_to(c, step_to(c, body, "build", expect="proposal"), "use", expect="result")
            # It was asked for as a change, so the green one saves it as that.
            assert [(a["id"], a["kind"]) for a in body["step"]["actions"]] == [("swap", "primary"), ("wrong", "secondary"), ("confirm", "quiet")]
            body = step_to(c, body, "swap", expect="swap")
            assert "Money" in body["step"]["props"]["text"] and [a["id"] for a in body["step"]["actions"]] == ["confirm", "replace", "to_answer"]
            body = step_to(c, step_to(c, body, "to_answer", expect="result"), "swap", expect="swap")
            # Not replaced yet: the saved one is what it was.
            assert c.get(f"/api/simple/answers/{slug}").json()["table"] == before["table"]
            body = step_to(c, body, "replace", expect="question_done")
            assert body["step"]["actions"][0]["href"] == f"/simple/a/{slug}"

            now = c.get(f"/api/simple/answers/{slug}").json()
            assert now["answer"]["title"] == "Revenue without credit notes" and now["table"] != before["table"]
            assert {x["status"] for x in now["checks"]} == {"pass"}
            assert [f.name for f in (project / "simple/answers").glob("*.yml")] == [f"{slug}.yml"]
            tiles = c.get(f"/api/simple/dashboards/{board}").json()["tiles"]
            assert tiles[0]["answer"] == slug and "wz_revenue_2" not in json.dumps(tiles[0])
            job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
            assert "gold.wz_revenue_by_customer" in job["targets"] and job["schedules"] == ["0 6 * * 1"]
            # The model that was there is the one that is changed, and nothing is left beside it.
            assert gone("wz_revenue_by_customer_2") and "wz_revenue_by_customer" in relations("gold")
            assert "amount_ex_vat > 0" in (project / "transform/gold/wz_revenue_by_customer.sql").read_text()
            assert not [f.name for f in project.rglob("*_2.*") if ".havn" not in f.parts]

    def _changed(self, c):
        body = follow_up(c, "revenue-per-customer", "leave out credit notes", expect="plan_review")
        return step_to(c, step_to(c, body, "build", expect="proposal"), "use", expect="result")

    def test_one_nobody_else_sees_is_replaced_without_asking(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), without_credit_notes])
        with client_for(project) as c:
            connect_sample(c)
            saved(c)
            step_to(c, self._changed(c), "swap", expect="question_done")
            assert answer_file(project, "revenue-per-customer")["models"] == ["silver.wz_invoices", "gold.wz_revenue_by_customer"]
            assert gone("wz_revenue_by_customer_2")

    def test_one_that_got_a_number_before_goes_back_to_its_plain_name(self, project, provider):
        plan = json.loads(json.dumps(built_plan()).replace("wz_revenue_by_customer", "wz_revenue_by_customer_2"))
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan, without_credit_notes])
        with client_for(project) as c:
            connect_sample(c)
            saved(c)
            step_to(c, self._changed(c), "swap", expect="question_done")
            assert answer_file(project, "revenue-per-customer")["models"] == ["silver.wz_invoices", "gold.wz_revenue_by_customer"]

    def test_a_model_something_else_reads_keeps_what_it_says(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), without_credit_notes])
        with client_for(project) as c:
            connect_sample(c)
            saved(c)
            (project / "transform/gold/theirs.sql").write_text(
                "@config materialized=view, schema=gold\n\nSELECT * FROM gold.wz_revenue_by_customer\n")
            before = (project / "transform/gold/wz_revenue_by_customer.sql").read_text()
            step_to(c, self._changed(c), "swap", expect="question_done")
            assert (project / "transform/gold/wz_revenue_by_customer.sql").read_text() == before
            assert "gold.wz_revenue_by_customer_2" in answer_file(project, "revenue-per-customer")["models"]
            assert {x["status"] for x in c.post("/api/simple/answers/revenue-per-customer/check").json()["checks"]} == {"pass"}

    def test_one_that_does_not_hold_in_its_place_is_kept_beside(self, project, provider, monkeypatch):
        from havn.engine.wizard.flows.question import placing

        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), without_credit_notes])
        with client_for(project) as c:
            connect_sample(c)
            saved(c)
            body = self._changed(c)
            path = project / "transform/gold/wz_revenue_by_customer.sql"
            before, whole = path.read_text(), placing.attempt_plan

            def built_and_then_wrong(*args):
                assert whole(*args)["ok"] and path.read_text() != before
                return {"ok": False, "checks": [], "failures": []}

            monkeypatch.setattr(placing, "attempt_plan", built_and_then_wrong)
            step_to(c, body, "swap", expect="question_done")
            assert path.read_text() == before and "wz_revenue_by_customer_2" in relations("gold")
            assert "gold.wz_revenue_by_customer_2" in answer_file(project, "revenue-per-customer")["models"]
            assert {x["status"] for x in c.post("/api/simple/answers/revenue-per-customer/check").json()["checks"]} == {"pass"}

    def test_or_both_are_kept(self, project, provider):
        def another(payload):
            return {**without_credit_notes(payload), "new_question": True}

        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), another])
        with client_for(project) as c:
            connect_sample(c)
            saved(c)
            body = follow_up(c, "revenue-per-customer", "leave out credit notes", expect="plan_review")
            body = step_to(c, body, "build", expect="result")
            # It is another question, so keeping both is what the first button does.
            assert next(a["id"] for a in body["step"]["actions"] if a["kind"] == "primary") == "confirm"
            step_to(c, body, "confirm", expect="question_done")
            assert {f.stem for f in (project / "simple/answers").glob("*.yml")} == {"revenue-per-customer", "revenue-per-customer-2"}
            for f in ("revenue-per-customer", "revenue-per-customer-2"):
                assert {x["status"] for x in c.post(f"/api/simple/answers/{f}/check").json()["checks"]} == {"pass"}

    def test_leaving_it_keeps_the_saved_answer(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), without_credit_notes])
        with client_for(project) as c:
            connect_sample(c)
            saved(c)
            body = follow_up(c, "revenue-per-customer", "leave out credit notes", expect="plan_review")
            body = step_to(c, step_to(c, body, "build", expect="proposal"), "use", expect="result")
            r = c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
            assert r.status_code == 200, r.text
            assert gone("wz_revenue_by_customer_2") and "wz_revenue_by_customer" in relations("gold")
            assert {x["status"] for x in c.post("/api/simple/answers/revenue-per-customer/check").json()["checks"]} == {"pass"}

    def test_one_without_its_files_is_asked_again_in_words(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            saved(c)
            path = project / "simple/answers/revenue-per-customer.yml"
            kept = yaml.safe_load(path.read_text())
            path.write_text(yaml.safe_dump({k: v for k, v in kept.items() if k not in ("models", "goal")}))
            body = follow_up(c, "revenue-per-customer", "per year", expect="plan_review")
            assert "keep" not in [a["id"] for a in body["step"]["actions"]]
            step_to(c, body, "build", expect="result")
        sent = fake.calls[-1]
        assert sent["system"] == prompts.BUILD_PLAN and sent["payload"]["feedback"] == ["per year"]
        assert sent["payload"]["goal"].startswith("Revenue per customer. Invoiced amount")

    def test_an_answer_that_is_not_there(self, project, provider):
        with client_for(project) as c:
            r = c.post("/api/wizard/sessions", json={"kind": "new_question", "locale": "en", "answer": "nope"})
            assert r.status_code == 404

    def test_it_is_renamed_without_a_model(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
        at = "/api/simple/answers/revenue-per-customer"
        with client_for(project) as c:
            connect_sample(c)
            saved(c)
            calls = len(fake.calls)
            assert c.patch(at, json={"title": "  Who   pays us "}).json()["title"] == "Who pays us"
            assert c.get(at).json()["answer"]["title"] == "Who pays us"
            assert c.patch(at, json={"title": "   "}).status_code == 400
            assert c.patch(at, json={"title": "x" * 200}).status_code == 422
            assert c.patch("/api/simple/answers/nope", json={"title": "x"}).status_code == 404
            assert len(fake.calls) == calls


class TestSchedule:
    def test_a_new_answer_joins_the_one_the_source_has(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
        path = project / "orchestration/simple-demo-accounting.yml"
        with client_for(project) as c:
            connect_sample(c)
            _ask_and_schedule(c, "outstanding_per_customer")
            body = step_to(c, built(c), "confirm", expect="question_done")
            job = yaml.safe_load(path.read_text())
            assert "gold.wz_revenue_by_customer" in job["targets"] and job["schedules"] == ["0 6 * * *"]
            assert "every morning at 06:00" in body["step"]["props"]["text"] and "Sample company" in body["step"]["props"]["text"]

            body = step_to(c, body, "often", expect="schedule")
            assert body["step"]["props"]["selected"] == "daily" and "every answer and dashboard with numbers from Sample company" in body["step"]["body"]
            step_to(c, body, "save", {"selected": "hourly"}, expect="question_done")
            assert yaml.safe_load(path.read_text())["schedules"] == ["0 * * * *"]

    def test_one_set_some_other_way_is_kept(self, project, provider):
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
        path = project / "orchestration/simple-demo-accounting.yml"
        with client_for(project) as c:
            connect_sample(c)
            _ask_and_schedule(c, "outstanding_per_customer")
            job = yaml.safe_load(path.read_text())
            job["schedules"] = ["15 5 * * *", "15 17 * * *"]
            path.write_text(yaml.safe_dump(job))
            body = step_to(c, built(c), "confirm", expect="question_done")
            body = step_to(c, body, "often", expect="schedule")
            assert body["step"]["props"]["selected"] == "as_is"
            step_to(c, body, "save", {"selected": "as_is"}, expect="question_done")
            assert yaml.safe_load(path.read_text())["schedules"] == ["15 5 * * *", "15 17 * * *"]


def test_notes_go_with_the_question_and_the_answer_says_which_it_followed(project, provider):
    class Noting(Scripted):
        def complete_json(self, *, system, messages, schema=None):
            told.append("# What people have asked" in system or "notes" in messages[0]["content"])
            known = next(s for s in PURPOSE_BY_SYSTEM if system.startswith(s))
            return super().complete_json(system=known, messages=messages, schema=schema)

    told: list[bool] = []
    notes.add(project, {}, "everyone", "Revenue is without VAT", "Kari")
    note = notes.mark("Revenue is without VAT")
    fake = provider["p"] = Noting(route_question=[ROUTE_BUILD], build_plan=[built_plan(notes_followed=[note, "made up"])])
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c), "build", expect="result")
    assert all(told) and [n["note"] for n in fake.calls[1]["payload"]["notes"]["company"]] == ["Revenue is without VAT"]
    assert body["step"]["component"] == "result"
    assert [(n["id"], n["text"]) for n in body["step"]["props"]["noted"]["followed"]] == [(note, "Revenue is without VAT")]


class TestWhatIsThere:
    """What the company has calculated already is there to ask about and build on."""

    def engineer(self, project) -> None:
        (project / "transform/silver").mkdir(parents=True, exist_ok=True)
        (project / "transform/silver/staff.sql").write_text(
            "@config materialized=table, schema=silver\n@description One row per department and month\n"
            "SELECT DATE '2026-01-01' AS month, 'Sales' AS department, 7 AS heads, 'Kari Nordmann' AS leader\n")
        (project / "metrics").mkdir(exist_ok=True)
        (project / "metrics/heads.yml").write_text(
            "metrics:\n  - name: heads\n    description: People employed\n    model: silver.staff\n"
            "    measure: SUM(heads)\n    dimensions: [department]\n    filters: [\"heads > 0\"]\n")

    def test_the_builder_sees_models_and_metrics(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
        self.engineer(project)
        with client_for(project) as c:
            connect_sample(c)
            assert c.post("/api/transform", json={"targets": ["silver.staff"]}).status_code == 200
            ask_typed(c, "heads per department")
        routed, built_from = (call["payload"] for call in fake.calls)
        assert {"table": "silver.staff", "source": "calculated", "description": "One row per department and month",
                "columns": ["department", "heads", "leader", "month"]} in routed["tables"]
        assert {"name": "heads", "description": "People employed"} in routed["existing_metrics"]
        staff = next(m for m in built_from["existing_models"] if isinstance(m, dict) and m["table"] == "silver.staff")
        assert staff["description"] == "One row per department and month"
        assert [col["name"] for col in staff["columns"]] == ["month", "department", "heads", "leader"]
        assert built_from["existing_metrics"] == [{
            "name": "heads", "description": "People employed", "model": "silver.staff", "measure": "SUM(heads)",
            "dimensions": ["department"], "time_dimension": None, "filters": ["heads > 0"]}]

    def test_a_column_somebody_hid_does_not_come_back_through_a_model(self, project, provider):
        fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
        with client_for(project) as c:
            connect_sample(c)
            at = "/api/simple/sources/demo_accounting/visibility"
            tables = c.get(at).json()["tables"]
            hidden = {f"{t['schema']}.{t['name']}": {col["name"]: col["visible"] and "name" not in col["name"] for col in t["columns"]}
                      for t in tables}
            assert c.put(at, json={"decisions": hidden}).status_code == 200
            step_to(c, built(c), "confirm", expect="question_done")
            names = [r[0] for r in query("SELECT DISTINCT customer_name FROM bronze.acc_customer")]
            ask_typed(c, "something else about customers")
        sent = json.dumps(fake.calls[-1]["payload"]["existing_models"], ensure_ascii=False)
        assert "silver.wz_invoices" in sent and not [n for n in names if n in sent]

    def test_a_project_without_sources_can_ask(self, project, provider):
        plan = built_plan()
        plan["files"] = [plan["files"][1], plan["files"][2]]
        plan["files"][0]["content"] = (
            "@config materialized=table, schema=gold\n@description Employees per department\n@assert row_count > 0\n@assert unique(customer_name)\n\n"
            "SELECT department AS customer_name, SUM(heads) AS revenue\nFROM silver.staff\nGROUP BY department\n")
        plan["drill"] = {"sql": "SELECT month, heads FROM silver.staff WHERE department = $customer_name",
                         "params": ["customer_name"], "measure_column": "heads", "aggregate": "sum"}
        plan["controls"] = [{"id": "heads", "label": "All employees", "sql": "SELECT SUM(heads) AS value FROM silver.staff", "strict": True}]
        provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[plan])
        self.engineer(project)
        with client_for(project) as c:
            assert c.post("/api/transform", json={"targets": ["silver.staff"]}).status_code == 200
            home = c.get("/api/simple/home").json()
            assert home["has_data"] and not home["sources"]
            body = ask_typed(c, "heads per department")
            assert body["step"]["state"] == "plan_review", body["step"]["props"]
            assert body["step"]["props"]["sources"] == ["silver.staff"]
            body = step_to(c, body, "build", expect="result")
            assert body["step"]["props"]["headline"]["value"] == 7


class TestDashboard:
    def test_a_text_that_asks_for_one_goes_there_without_retyping(self, project, provider):
        ask = {"decision": "dashboard", "playbook_id": None, "question": None, "options": []}
        provider["p"] = Scripted(route_question=[ask], build_plan=[built_plan()], plan_dashboard=[{"title": "Sales", "tiles": [
            {"id": None, "question": "Revenue per customer", "name": "Revenue", "title": "Revenue per customer", "form": "bars", "step": None}]}])
        with client_for(project) as c:
            connect_sample(c)
            body = ask_typed(c, "a dashboard for sales, with revenue per customer")
            assert body["session"]["kind"] == "new_dashboard" and body["step"]["state"] == "proposal", body["step"]
        sent = next(call for call in provider["p"].calls if call["purpose"] == "plan_dashboard")
        assert sent["payload"]["text"] == "a dashboard for sales, with revenue per customer"

class TestLimits:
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

    def test_what_was_chosen_before_a_failure_still_counts(self, project, provider):
        clarify = {"decision": "clarify", "playbook_id": None, "question": "Which costs?",
                   "options": ["Cost of goods only", "All costs"]}
        bad = built_plan(answer={"slug": "x", "spec": {}, "chart": {}})
        fake = provider["p"] = Scripted(route_question=[clarify, ROUTE_BUILD], build_plan=[bad, built_plan()],
                                        repair_plan=[bad, bad, CLOSE])
        with client_for(project) as c:
            connect_sample(c)
            body = step_to(c, ask_typed(c, "margin"), "continue", {"selected": ["o1"]}, expect="clarify")
            step_to(c, body, "continue", {"selected": ["o1"]}, expect="plan_review")
        assert [g["answer"] for g in fake.calls[-1]["payload"]["clarifications"]] == ["Cost of goods only", "Revenue per month"]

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
        body = step_to(c, step_to(c, body, "confirm", expect="question_done"), "often", expect="schedule")
        assert [o["id"] for o in body["step"]["props"]["options"]] == ["daily", "weekly", "hourly", "manual"]
        step_to(c, body, "save", {"selected": cron_id}, expect="question_done")
    job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
    assert job["schedules"] == [cron]


def _ask_and_schedule(c, playbook: str) -> dict:
    body = step_to(c, start_question(c), "continue", {"selected": [playbook]}, expect="plan_review")
    body = step_to(c, body, "build", expect="result")
    return step_to(c, step_to(c, body, "confirm", expect="question_done"), "often", expect="schedule")["step"]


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
            body = step_to(c, start_question(c), "continue", {"selected": ["revenue_per_month"]}, expect="plan_review")
            step_to(c, step_to(c, body, "build", expect="result"), "confirm", expect="question_done")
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


@pytest.mark.parametrize(("mended", "title"), [
    (lambda: built_plan(title="Revenue, said right"), "Revenue, said right"),
    (lambda: with_silver(built_plan(title="Broken"), "SELECT nothing FROM bronze.not_there\n"), "Revenue per customer"),
])
def test_a_right_number_stands_while_what_is_said_of_it_is_put_right(project, provider, monkeypatch, mended, title):
    from havn.engine.wizard.flows.question import building, planning

    said = [planning.plans.failure(planning._HIDDEN_CHECK, "The wages are called missing, and are hidden.")]
    monkeypatch.setattr(building, "second_look", lambda *a: lambda: said)
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], repair_plan=[mended()])
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c), "build", expect="result")
        assert body["step"]["props"]["answer"]["title"] == title and body["step"]["props"]["headline"]["value"]
        assert fake.purposes().count("repair_plan") == 1, "one try, and the number was right all along"
        last = fake.calls[-1]
        assert last["purpose"] != "repair_plan" or "The wages are called missing" in json.dumps(last["payload"])

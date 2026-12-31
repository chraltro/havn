"""Flow new_dashboard: ready sets, a dashboard from a sentence, numbers made for it, and what the model is sent."""

from __future__ import annotations

import copy
import datetime as dt
import json
import threading
from types import SimpleNamespace

import pytest
import yaml

from havn.engine.ai.providers import LLMProvider
from havn.engine.dashboards import windows
from havn.engine.wizard import library, prompts
from havn.engine.wizard.dashboards.dashboard_sets import MAX_PROPOSED, SETS, clean_proposal, offered_sets
from havn.engine.wizard.prompts import MAX_NEW_TILES
from havn.engine.wizard.texts import text_check
from tests.test_wizard_new_question import TestWhatIsThere as Engineered
from tests.test_wizard_new_question import built_plan, connect_sample, set_often, settle, step_to
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    project,
    provider,
    query,
)


class Planner(LLMProvider):
    """Answers the dashboard call with ``reply`` and each plan with what ``plans`` has for its question."""

    name = "fake"
    model = "fake-model"

    def __init__(self, reply, plans=None, repairs=None):
        self.reply, self.plans, self.repairs = reply, plans or {}, repairs or {}
        self.sent: list[dict] = []
        self.planned: list[dict] = []
        self._guard = threading.Lock()

    def complete_json(self, *, system, messages, schema=None):
        payload = json.loads(messages[0]["content"])
        self.last_usage = {"input_tokens": 100, "output_tokens": 20}
        if system == text_check.MISSING:
            return {"sentences": [{"id": s["id"], "why": "fits", "follows": True} for s in payload["sentences"]]}
        if system in (prompts.PLAN_DASHBOARD, prompts.CHANGE_DASHBOARD):
            self.sent.append(payload)
            out = self.reply
        else:
            with self._guard:
                self.planned.append(payload)
            out = (self.plans if system == prompts.BUILD_PLAN else self.repairs)[payload["goal"]]
            out = out(payload) if callable(out) else out
        if isinstance(out, Exception):
            raise out
        return copy.deepcopy(out)


def item(id: str, form: str = "figure", step=None) -> dict:
    return {"id": id, "question": None, "name": None, "title": None, "form": form, "step": step}


def asked(question: str, name: str = "x", form: str = "bars", step=None) -> dict:
    return {"id": None, "question": question, "name": name, "title": question[:40], "form": form, "step": step}


OWED_SUMMARY = str(library.playbooks()["outstanding_per_customer"].plan["summary"]["en"]).rstrip(".")


def start(c, locale: str = "en") -> dict:
    r = c.post("/api/wizard/sessions", json={"kind": "new_dashboard", "locale": locale})
    assert r.status_code == 200, r.text
    assert r.json()["step"]["state"] == "pick", r.json()["step"]
    return r.json()


def typed(c, text: str = "sales, and who owes us money", expect: str = "proposal") -> dict:
    return step_to(c, start(c), "continue", {"selected": []}, text=text, expect=expect)


def saved(project) -> set[str]:
    return {p.stem for p in (project / "simple/answers").glob("*.yml")}


def test_a_ready_set_is_built_without_a_model(project, provider):
    with client_for(project) as c:
        connect_sample(c)
        body = start(c)
        assert [o["id"] for o in body["step"]["props"]["options"]] == ["profitability", "money", "sales"]
        assert "Revenue per month" in body["step"]["props"]["options"][2]["description"]
        done = step_to(c, body, "continue", {"selected": ["sales"]}, expect="dashboard_done")
        forward = done["step"]["props"]["forward"]
        assert saved(project) == {"revenue-per-month", "outstanding-per-customer", "revenue-per-customer-per-month",
                                  "overdue-per-customer"}

        d = c.get(f"/api/simple/dashboards/{forward.rsplit('/', 1)[1]}", params={"locale": "en"}).json()
        assert d["title"] == "Sales and customers"
        assert [(t["title"], t["form"], t["size"]) for t in d["tiles"]] == [
            ("Revenue per month", "column", "wide"), ("Outstanding per customer", "figure", "small"),
            ("Revenue per customer per month", "bars", "small"), ("Overdue per customer", "bars", "small")]
        for t in d["tiles"]:
            assert t["problem"] is None and t["value"] > 0
            assert {ch["status"] for ch in t["trust"]["checks"]} == {"pass"}, t["title"]
            assert t["trust"]["stale"] is False

        job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
        assert job["schedules"] == ["0 6 * * *"]
        assert {"gold.revenue_by_month", "gold.outstanding_by_customer"} <= set(job["targets"])
        assert query("SELECT count(*) FROM _havn.ai_calls") == [(0,)]

        # A second time everything is there already, so nothing is built and the name is told apart.
        models = {p: p.stat().st_mtime_ns for p in (project / "transform").rglob("*.sql")}
        again = step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
        assert {p: p.stat().st_mtime_ns for p in (project / "transform").rglob("*.sql")} == models
        assert again["step"]["title"] == "Sales and customers"
        assert len({x["title"] for x in c.get("/api/simple/dashboards").json()["dashboards"]}) == 2


def test_one_is_made_at_once_of_what_there_is(project, provider):
    def at_once(c):
        r = c.post("/api/wizard/sessions", json={"kind": "new_dashboard", "locale": "en", "at_once": True})
        assert r.status_code == 200, r.text
        done = settle(c, r.json())
        assert done["step"]["state"] == "dashboard_done", done["step"]
        return c.get(f"/api/simple/dashboards/{done['step']['props']['forward'].rsplit('/', 1)[1]}", params={"locale": "en"}).json()

    with client_for(project) as c:
        nothing = c.post("/api/wizard/sessions", json={"kind": "new_dashboard", "locale": "en", "at_once": True}).json()
        assert nothing["step"]["state"] == "pick", "with nothing to make it of, it says so"
        connect_sample(c)
        d = at_once(c)
        assert d["title"] == "Profitability" and len(d["tiles"]) >= 2
        own = saved(project)
        assert all(t["problem"] is None for t in d["tiles"])
        # The next time there are answers to take.
        d = at_once(c)
        assert d["title"] == "Your numbers" and {t["answer"] for t in d["tiles"]} >= own
        assert query("SELECT count(*) FROM _havn.ai_calls") == [(0,)]


def test_a_set_keeps_the_schedule_someone_chose(project, provider):
    with client_for(project) as c:
        connect_sample(c)
        body = c.post("/api/wizard/sessions", json={"kind": "new_question", "locale": "en"}).json()
        body = step_to(c, body, "continue", {"selected": ["revenue_per_month"]}, expect="plan_review")
        body = step_to(c, step_to(c, body, "build", expect="result"), "confirm", expect="question_done")
        set_often(c, body, "weekly")
        step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
    job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
    assert job["schedules"] == ["0 6 * * 1"] and "gold.outstanding_by_customer" in job["targets"]


def test_what_was_put_right_for_one_number_is_not_said_of_the_next(monkeypatch):
    from types import SimpleNamespace

    from havn.engine.wizard.flows import new_dashboard
    from havn.engine.wizard.flows.question import asking, building, shared

    ctx = SimpleNamespace(data={"goal": "Costs per account?", "put_right": [{"label": "x"}], "feedback": ["per month"], "clarifications": [{"a": 1}]})
    monkeypatch.setattr(shared, "columns_by_relation", lambda ctx: {})
    monkeypatch.setattr(shared, "remember_names", lambda *a: None)
    monkeypatch.setattr(asking, "ready_plan", lambda *a: ({}, "playbook"))
    monkeypatch.setattr(building, "attempt_plan", lambda *a: {"ok": True, "checks": []})
    monkeypatch.setattr(new_dashboard, "_save", lambda ctx: "overdue")
    assert new_dashboard._build_one(ctx, None, {"id": f"{new_dashboard.READY}overdue_per_customer"}) == "overdue"
    assert (ctx.data["goal"], ctx.data["put_right"], ctx.data["feedback"], ctx.data["clarifications"]) == ("", None, [], [])


def fail_once(monkeypatch, playbook: str) -> None:
    """The first build of ``playbook`` does not pass its checks."""
    from havn.engine.wizard.flows.question import building

    build, failed = building.attempt_plan, []

    def attempt(ctx, handle, plan):
        if ctx.data.get("playbook_id") == playbook and not failed:
            failed.append(1)
            return {"ok": False, "checks": [], "failures": [{"check": "x", "summary": "It does not add up"}]}
        return build(ctx, handle, plan)

    monkeypatch.setattr(building, "attempt_plan", attempt)


def test_names_that_are_taken_do_not_stop_a_ready_set(project, provider):
    """Somebody's own model, and a metric of theirs, have the names two ready questions use."""
    with client_for(project) as c:
        connect_sample(c)
        theirs = project / "transform/gold/outstanding_by_customer.sql"
        theirs.parent.mkdir(parents=True, exist_ok=True)
        theirs.write_text("@config materialized=table, schema=gold\n\nSELECT 1 AS something_else\n")
        mine = project / "metrics/mine.yml"
        mine.parent.mkdir(exist_ok=True)
        mine.write_text("metrics:\n  - {name: customer_revenue, model: gold.outstanding_by_customer, measure: SUM(something_else)}\n")
        done = step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
        assert "details" not in done["step"]["props"], done["step"]
        d = c.get("/api" + done["step"]["props"]["forward"].replace("/simple/d/", "/simple/dashboards/")).json()
        assert len(d["tiles"]) == 4 and all(t["value"] > 0 and t["problem"] is None for t in d["tiles"])
        assert theirs.read_text().endswith("something_else\n") and "something_else" in mine.read_text()
        kept = yaml.safe_load((project / "simple/answers/revenue-per-customer-per-month.yml").read_text())
        assert kept["spec"]["metrics"] == ["customer_revenue_2"]
        assert c.get("/api/simple/answers/revenue-per-customer-per-month").json()["headline"]["value"] > 0


def test_a_ready_question_that_cannot_be_used_here_is_planned_from_its_words(project, provider, monkeypatch):
    from havn.engine.wizard.plans import plan_check

    check = plan_check.check_plan
    monkeypatch.setattr(plan_check, "check_plan", lambda plan, pctx: [{"check": "x", "summary": "no"}] if pctx.playbook else check(plan, pctx))
    fake = provider["p"] = Planner(None, plans={"Outstanding per customer. " + OWED_SUMMARY: built_plan()})
    with client_for(project) as c:
        connect_sample(c)
        body = c.post("/api/wizard/sessions", json={"kind": "new_question", "locale": "en"}).json()
        body = step_to(c, body, "continue", {"selected": ["outstanding_per_customer"]}, expect="plan_review")
        step_to(c, body, "build", expect="result")
    assert len([p for p in fake.planned if "goal" in p]) == 1


def test_what_could_not_be_made_can_be_tried_again_from_the_last_step(project, provider, monkeypatch):
    fail_once(monkeypatch, "outstanding_per_customer")
    fake = provider["p"] = Planner(None, plans={"Outstanding per customer. " + OWED_SUMMARY: built_plan(title="Outstanding per customer")})
    with client_for(project) as c:
        connect_sample(c)
        done = step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
        assert "retry" in [a["id"] for a in done["step"]["actions"]]
        assert len(opened(c, done)["tiles"]) == 3
        body = step_to(c, done, "retry", expect="proposal")
        assert [r[0] for r in proposed(body)] == ["Outstanding per customer"]
        after = step_to(c, body, "create", expect="dashboard_done")
        assert "retry" not in [a["id"] for a in after["step"]["actions"]]
        d = opened(c, after)
        # The same dashboard, with the number where it was to stand.
        assert d["title"] == "Sales and customers" and [t["title"] for t in d["tiles"]][:2] == [
            "Revenue per month", "Outstanding per customer"]
        assert len(d["tiles"]) == 4 and len(c.get("/api/simple/dashboards").json()["dashboards"]) == 1
    assert len([p for p in fake.planned if "goal" in p]) == 1


def test_one_answer_that_fails_is_named_and_the_others_stand(project, provider, monkeypatch):
    fail_once(monkeypatch, "outstanding_per_customer")
    with client_for(project) as c:
        connect_sample(c)
        done = step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
        props = done["step"]["props"]
        assert props["tone"] == "problem" and "forward" not in props
        assert props["details"].startswith("Outstanding per customer: ") and "\n" not in props["details"]
        assert saved(project) == {"revenue-per-month", "revenue-per-customer-per-month", "overdue-per-customer"}
        d = c.get("/api" + done["step"]["actions"][-1]["href"].replace("/simple/d/", "/simple/dashboards/")).json()
        assert len(d["tiles"]) == 3 and all(t["value"] > 0 for t in d["tiles"])


def worked_out(body: dict) -> list[tuple[str, str]]:
    """The new numbers of the step, each with how it is calculated."""
    return [(k["title"], k["value"]) for k in body["step"]["props"]["children"] if k["kind"] == "text" and k.get("title")]


def notes(body: dict, tone: str = "info") -> list[str]:
    return [k["value"] for k in body["step"]["props"]["children"] if k["kind"] == "note" and k["tone"] == tone]


def proposed(body: dict) -> list[list[str]]:
    return next(k for k in body["step"]["props"]["children"] if k["kind"] == "table")["rows"]


def opened(c, done: dict) -> dict:
    href = next(a["href"] for a in done["step"]["actions"] if a["id"] == "open")
    return c.get("/api" + href.replace("/simple/d/", "/simple/dashboards/")).json()


def test_a_sentence_becomes_a_proposal_that_has_to_be_approved(project, provider):
    fake = provider["p"] = Planner({"title": "Money and sales", "tiles": [
        item("ready:outstanding_per_customer", "bars"), item("ready:payroll"),
        item("ready:revenue_per_month", "pie"), item("ready:revenue_per_month", "line")]})
    with client_for(project) as c:
        connect_sample(c)
        body = typed(c)
        assert saved(project) == set() and c.get("/api/simple/dashboards").json()["dashboards"] == []
        # The unknown id is gone, the form the data cannot take is havn's own choice, the repeat is dropped.
        rows = proposed(body)
        assert [r[0] for r in rows] == ["Outstanding per customer", "Revenue per month"]
        assert rows[0][1] == "Bars per name" and rows[1][1] in ("Line", "Columns")
        # A form that was asked for by name is not swapped without a word.
        assert notes(body, "warn") == [
            f"“Pie chart” does not fit “Revenue per month”, because the number is not split into anything. It is shown as “{rows[1][1]}”."]
        d = opened(c, step_to(c, body, "create", expect="dashboard_done"))
        assert d["title"] == "Money and sales" and [t["form"] for t in d["tiles"]][0] == "bars"
        assert d["suggestions"] == [] and d["period"]["id"] == "last12"
    assert len(fake.sent) == 1 and fake.planned == []
    assert query("SELECT purpose, ok, input_tokens FROM _havn.ai_calls") == [("plan_dashboard", True, 100)]


def test_two_answers_to_the_same_question_are_asked_about(project, provider):
    fake = provider["p"] = Planner(None)
    with client_for(project) as c:
        connect_sample(c)
        step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
        one, other = sorted(saved(project))[:2]
        names = {s: yaml.safe_load((project / f"simple/answers/{s}.yml").read_text())["title"]["en"] for s in (one, other)}
        fake.reply = {"title": "Money", "tiles": [{**item(f"answer:{one}", "table"), "or": f"answer:{other}"}]}
        for chosen, expected in (("o1", [names[one]]), ("o2", [names[other]]), ("o3", [names[one], names[other]])):
            body = typed(c, "how is it going", expect="clarify")
            assert [o["label"] for o in body["step"]["props"]["options"]] == [names[one], names[other], "Both"]
            got = step_to(c, body, "continue", {"selected": [chosen]}, expect="proposal")
            assert [row[0] for row in proposed(got)] == expected
        body = typed(c, "how is it going", expect="clarify")
        again = step_to(c, body, "continue", {"selected": []}, text="hm", expect="clarify")
        assert again["step"]["error"] == "Choose one of the answers, or both."
        # With both on the board already there is nothing to choose.
        fake.reply["tiles"].append(item(f"answer:{other}", "table"))
        typed(c, "how is it going")


def test_what_was_asked_per_year_is_shown_per_year(project, provider):
    provider["p"] = Planner({"title": "Profit", "tiles": [
        item("ready:gross_margin_per_month", "column", "year"), item("ready:revenue_per_month", "column", "year")]})
    with client_for(project) as c:
        connect_sample(c)
        body = typed(c, "profit per year")
        assert [r[0] for r in proposed(body)] == ["Gross profit per year", "Revenue per year"]
        d = opened(c, step_to(c, body, "create", expect="dashboard_done"))
        assert d["period"]["id"] == "all"
        for t in d["tiles"]:
            assert t["step"] == t["grain"] == "year" and t["title"].endswith("per year")
            years = [p[0][:4] for p in t["points"]]
            assert years == sorted(set(years)) and len(years) >= 2 and t["value"] == t["points"][-1][1]
        sales = d["tiles"][1]
        want = query("SELECT year(invoice_date), SUM(amount_ex_vat) FROM bronze.acc_invoice GROUP BY 1 ORDER BY 1")
        assert [round(p[1], 2) for p in sales["points"]] == [round(float(v), 2) for _, v in want]


def test_what_is_missing_is_made(project, provider):
    """Two numbers no ready question gives, one the data cannot give, and one whose plan has to be repaired."""
    wrong = built_plan(controls=[{"id": "t", "label": "All invoices", "strict": True,
                                  "sql": "SELECT SUM(amount_ex_vat) + 1 AS value FROM bronze.acc_invoice"}])
    second = json.loads(json.dumps(built_plan(title="Revenue again")).replace("wz_", "again_").replace(
        "revenue-per-customer", "revenue-again"))
    broken = json.loads(json.dumps(wrong).replace("wz_", "again_").replace("revenue-per-customer", "revenue-again"))
    fake = provider["p"] = Planner(
        {"title": "Customers", "tiles": [asked("Revenue per customer?", "wz"), asked("Revenue again?", "again", "table"),
                                         asked("Rain per customer?", "rain"), item("ready:revenue_per_month", "column")]},
        plans={"Revenue per customer?": built_plan(), "Revenue again?": broken,
               "Rain per customer?": {"cannot": {"reason": "There is no weather in the data", "alternatives": ["Revenue"]}}},
        repairs={"Revenue again?": second})
    with client_for(project) as c:
        connect_sample(c)
        body = typed(c, "customers and rain")
        assert [(r[0], r[2]) for r in proposed(body)] == [
            ("Revenue per customer", "New"), ("Revenue per customer", "New"), ("Revenue per month", "New")]
        assert worked_out(body)[0] == ("Revenue per customer", "Invoiced amount excluding VAT per customer.")
        assert notes(body, "warn") == ["Rain per customer? There is no weather in the data."]
        assert saved(project) == set() and not list((project / "transform/gold").glob("wz_*"))
        # No two plans may take the same names.
        told = {p["goal"]: p["conventions"] for p in fake.planned}
        assert "wz_ or call it wz" in told["Revenue per customer?"] and "again_" in told["Revenue again?"]

        # The second number is the first one again: the user says that it is to stand by itself.
        body = step_to(c, body, "create", expect="clarify")
        assert "The same number is already in the answer “Revenue per customer”" in body["step"]["body"]
        body = step_to(c, body, "continue", {"selected": ["o2"]}, expect="proposal")
        done = step_to(c, body, "create", expect="dashboard_done")
        assert done["step"]["props"]["details"].startswith("Rain per customer? There is no weather")
        d = opened(c, done)
        assert [t["form"] for t in d["tiles"]] == ["bars", "table", "column"]
        total = float(query("SELECT SUM(amount_ex_vat) FROM bronze.acc_invoice")[0][0])
        assert [round(t["value"], 2) for t in d["tiles"][:2]] == [round(total, 2)] * 2
        assert all({ch["status"] for ch in t["trust"]["checks"]} == {"pass"} for t in d["tiles"])
        assert saved(project) == {"revenue-per-customer", "revenue-again", "revenue-per-month"}
        job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
        assert {"gold.wz_revenue_by_customer", "gold.again_revenue_by_customer"} <= set(job["targets"])


def test_nothing_of_it_can_be_shown(project, provider):
    provider["p"] = Planner({"title": "Rain", "tiles": [asked("Rain?", "rain")]},
                            plans={"Rain?": {"cannot": {"reason": "There is no weather in the data", "alternatives": ["x"]}}})
    with client_for(project) as c:
        connect_sample(c)
        body = typed(c, "rain", expect="pick")
        assert "There is no weather in the data." in body["step"]["error"] and body["step"]["props"]["text"] == "rain"


def test_the_model_is_sent_names_and_no_values(project, provider):
    fake = provider["p"] = Planner({"title": "x", "tiles": []})
    with client_for(project) as c:
        connect_sample(c)
        step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
        body = typed(c, expect="pick")
        assert body["step"]["error"] and body["step"]["props"]["text"] == "sales, and who owes us money"
        numbers = [t["value"] for d in c.get("/api/simple/dashboards").json()["dashboards"]
                   for t in c.get(f"/api/simple/dashboards/{d['id']}").json()["tiles"]]
    (sent,) = fake.sent
    assert set(sent) == {"text", "locale", "today", "tables", "items"}
    assert all(set(t) - {"description", "column_descriptions"} == {"table", "source", "columns"} for t in sent["tables"])
    assert all(set(i) == {"id", "title", "description", "numbers", "unit", "forms", "steps"} for i in sent["items"])
    assert {i["id"] for i in sent["items"]} == {
        "answer:revenue-per-month", "answer:outstanding-per-customer", "answer:revenue-per-customer-per-month",
        "answer:overdue-per-customer", "ready:income_statement", "ready:gross_margin_per_month", "ready:cost_growth",
        "ready:bank_balance_per_month", "ready:days_late_per_customer", "ready:how_customers_pay"}
    text = json.dumps(sent, ensure_ascii=False)
    names = [r[0] for r in query("SELECT DISTINCT customer_name FROM bronze.acc_customer WHERE customer_name IS NOT NULL")]
    assert len(names) > 10 and not [n for n in names if n in text]
    assert not [n for n in numbers if str(round(n)) in text or f"{n:.2f}" in text]


@pytest.mark.parametrize("reply", [RuntimeError("no such model"), {"title": "x"}])
def test_without_a_model_the_ready_sets_are_still_there(project, provider, reply):
    provider["p"] = Planner(reply)
    with client_for(project) as c:
        connect_sample(c)
        body = typed(c, expect="pick")
        assert "did not answer" in body["step"]["error"]
        assert body["step"]["props"]["options"]
        step_to(c, body, "continue", {"selected": ["sales"]}, expect="dashboard_done")


def test_the_monthly_cap_is_said(project, provider):
    fake = provider["p"] = Planner({"title": "x", "tiles": []})
    cfg = yaml.safe_load((project / "project.yml").read_text())
    cfg["ai"] = {"wizard": {"monthly_token_cap": 1}}
    (project / "project.yml").write_text(yaml.safe_dump(cfg))
    with client_for(project) as c:
        connect_sample(c)
        query("INSERT INTO _havn.ai_calls (id, called_at, purpose, provider, model, input_tokens, output_tokens, prompt_sha256, ok) "
              "VALUES ('x', now(), 'route_question', 'fake', 'm', 100, 100, 'x', true)")
        body = typed(c, expect="pick")
        assert "limit" in body["step"]["error"]
    assert fake.sent == []


def test_no_data_leads_to_a_source(project, provider):
    with client_for(project) as c:
        body = start(c)
        assert body["step"]["component"] == "message"
        assert answer(c, body, "connect").json()["session"]["kind"] == "new_source"


def test_what_only_an_engineer_has_calculated_is_enough(project, provider):
    fake = provider["p"] = Planner({"title": "Staff", "tiles": []})
    Engineered().engineer(project)
    with client_for(project) as c:
        assert c.post("/api/transform", json={"targets": ["silver.staff"]}).status_code == 200
        typed(c, "heads per department", expect="pick")
    assert fake.sent[0]["tables"] == [
        {"table": "silver.staff", "source": "calculated", "description": "One row per department and month",
         "columns": ["department", "heads", "leader", "month"]}]


def test_cancelling_while_it_is_built_leaves_whole_answers(project, provider):
    with client_for(project) as c:
        connect_sample(c)
        r = answer(c, start(c), "continue", {"selected": ["sales"]})
        body = c.post(f"/api/wizard/sessions/{r.json()['session']['id']}/cancel", json={}).json()
        assert body["session"]["finished"]
        assert c.get("/api/simple/dashboards").json()["dashboards"] == []
        for a in c.get("/api/simple/home").json()["answers"]:
            assert a["headline"]["value"] is not None


# ---------------------------------------------------------------------------
# Plain code
# ---------------------------------------------------------------------------

OFFERED = {f"ready:{i}": {"forms": ["figure", "table"], "form": "figure", "steps": ["month", "quarter", "year"]}
           for i in range(20)}


@pytest.mark.parametrize("raw", [
    {}, {"tiles": None, "title": None},
    {"tiles": ["ready:1", 7, None, {"id": ["ready:1"]}, {"form": "table"}, {"id": "ready:99", "question": "  "}]},
])
def test_an_unusable_proposal_is_empty(raw):
    assert clean_proposal(raw, OFFERED, 5) == {"title": "", "items": [], "suggestions": [], "note": ""}


def test_too_long_a_proposal_is_cut():
    got = clean_proposal({"title": "a  b\n" * 90, "tiles": [item(i, "table") for i in OFFERED]}, OFFERED, 5)
    assert len(got["items"]) == MAX_PROPOSED and len(got["title"]) <= 80 and "\n" not in got["title"]
    got = clean_proposal({"title": "x", "tiles": [asked(f"q {n} " + "x" * 900, "Same Name!") for n in range(9)]}, OFFERED,
                         MAX_NEW_TILES)
    # What there was no room for is kept to ask later, not dropped.
    assert len(got["items"]) == MAX_NEW_TILES and len(got["suggestions"]) == 9 - MAX_NEW_TILES
    assert [i["name"] for i in got["items"]][:3] == ["same_name", "same_name_2", "same_name_3"]
    assert max(map(len, got["suggestions"])) <= 200


def test_a_length_of_time_is_kept_when_the_data_has_it():
    tiles = [item("ready:1", step="year"), item("ready:2", step="month"), item("ready:3", step="day"), item("ready:1")]
    assert [(i["id"], i["step"]) for i in clean_proposal({"tiles": tiles}, OFFERED, 5)["items"]] == [
        ("ready:1", "year"), ("ready:2", None), ("ready:3", None), ("ready:1", None)]


KNOWN = {"answer:month": {"forms": ["column"], "form": "column", "steps": ["month", "quarter", "year"], "unit": "kr"},
         "answer:this-year": {"forms": ["column"], "form": "column", "steps": ["quarter", "year"], "unit": "kr",
                              "reach": lambda first, last: not first or first.year >= 2026},
         "answer:now": {"forms": ["bars"], "form": "bars", "steps": [], "unit": "%"}}


@pytest.mark.parametrize("wish,kept", [
    ({"id": "answer:month", "unit": "money", "step": "quarter"}, True),
    ({"id": "answer:month", "unit": "percent"}, False),
    ({"id": "answer:month", "step": "week"}, False),
    ({"id": "answer:this-year", "from": "2025-01-01", "to": "2026-12-31"}, False),
    ({"id": "answer:this-year", "from": "2026-01-01", "to": "2026-12-31"}, True),
    ({"id": "answer:now", "step": "month"}, False),
    ({"id": "answer:now", "unit": "percent"}, True),
    ({"id": "answer:now", "unit": "money"}, False),
    # Without words to plan from, the nearest there is has to do.
    ({"id": "answer:month", "unit": "percent", "question": None}, True),
])
def test_a_saved_answer_is_used_only_when_it_is_what_was_asked_for(wish, kept):
    tile = {**item("x"), "question": "Margin per product group?", "name": "margin", **wish}
    (got,) = clean_proposal({"tiles": [tile]}, KNOWN, 5)["items"]
    assert (got["id"] == wish["id"]) is kept
    assert kept or got["question"] == "Margin per product group?"


class December(dt.datetime):
    """The last days of 2026, the year the sample books end in."""

    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 30, 12, tzinfo=tz)


def test_two_years_beside_each_other_are_not_this_year_against_the_last(project, provider, monkeypatch):
    """A saved answer about this year, asked for as two years, and one without words in the user's language."""
    monkeypatch.setattr(windows, "_dt", SimpleNamespace(**{**vars(dt), "datetime": December}))
    fake = provider["p"] = Planner(None)
    with client_for(project) as c:
        connect_sample(c)
        step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
        path = project / "simple/answers/revenue-per-month.yml"
        short = yaml.safe_load(path.read_text())
        short["spec"]["start"] = "2026-01-01"
        path.write_text(yaml.safe_dump(short))
        other = project / "simple/answers/overdue-per-customer.yml"
        other.write_text(yaml.safe_dump({**yaml.safe_load(other.read_text()), "title": {"nb": "Forfalt per kunde"}}))
        wish = {**item("answer:revenue-per-month", "line", "quarter"), "question": "Revenue per quarter, a line per year?",
                "title": "Two years", "name": "wz"}
        fake.reply = {"title": "Years", "tiles": [{**wish, "from": "2025-01-01", "to": "2026-12-31"}]}
        fake.plans = {"Revenue per quarter, a line per year?": built_plan()}
        assert proposed(typed(c, "compare 2025 and 2026"))[0][2] == "New"
        fake.reply = {"title": "Years", "period": "this_year", "tiles": [wish]}
        assert proposed(typed(c, "this year"))[0][2] == "Exists"
        fake.reply = {"title": "Years", "period": "last_year", "tiles": [wish]}
        assert proposed(typed(c, "2025"))[0][2] == "New"
        typed(c, "forfalt PER kunde")
    ids = [{i["id"] for i in s["items"]} for s in fake.sent]
    assert "answer:overdue-per-customer" not in ids[0] and "answer:overdue-per-customer" in ids[-1]


def test_sets_are_offered_when_their_core_is_there():
    ids = {q for s in SETS for q, _, _ in s.items}
    assert [s.id for s, _ in offered_sets(ids)] == [s.id for s in SETS]
    assert offered_sets(set()) == []
    assert offered_sets({"revenue_per_month"}) == []
    (only, items), = offered_sets({"revenue_per_month", "outstanding_per_customer"})
    assert only.id == "sales" and len(items) == 2

"""Flow new_dashboard: ready sets, a typed sentence, one answer that fails, and what the model is sent."""

from __future__ import annotations

import copy
import json

import pytest
import yaml

from havn.engine.ai.providers import LLMProvider
from havn.engine.wizard import prompts
from havn.engine.wizard.dashboard_sets import (
    MAX_PROPOSED,
    MAX_SUGGESTIONS,
    SETS,
    clean_proposal,
    offered_sets,
)
from tests.test_wizard_new_question import connect_sample, step_to
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    answer,
    client_for,
    project,
    provider,
    query,
)


class Planner(LLMProvider):
    """Answers the one dashboard call and records what it was sent."""

    name = "fake"
    model = "fake-model"

    def __init__(self, reply):
        self.reply = reply
        self.sent: list[dict] = []

    def complete_json(self, *, system, messages, schema=None):
        assert system == prompts.PLAN_DASHBOARD and len(messages) == 1
        self.sent.append(json.loads(messages[0]["content"]))
        self.last_usage = {"input_tokens": 100, "output_tokens": 20}
        if isinstance(self.reply, Exception):
            raise self.reply
        return copy.deepcopy(self.reply)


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


def test_a_set_keeps_the_schedule_someone_chose(project, provider):
    with client_for(project) as c:
        connect_sample(c)
        body = c.post("/api/wizard/sessions", json={"kind": "new_question", "locale": "en"}).json()
        body = step_to(c, body, "continue", {"selected": ["revenue_per_month"]}, expect="plan_review")
        body = step_to(c, step_to(c, body, "build", expect="result"), "confirm", expect="schedule")
        step_to(c, body, "save", {"selected": "weekly"}, expect="question_done")
        step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
    job = yaml.safe_load((project / "orchestration/simple-demo-accounting.yml").read_text())
    assert job["schedules"] == ["0 6 * * 1"] and "gold.outstanding_by_customer" in job["targets"]


def test_one_answer_that_fails_is_named_and_the_others_stand(project, provider):
    with client_for(project) as c:
        connect_sample(c)
        theirs = project / "transform/gold/outstanding_by_customer.sql"
        theirs.parent.mkdir(parents=True, exist_ok=True)
        theirs.write_text("@config materialized=table, schema=gold\n\nSELECT 1 AS something_else\n")
        done = step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
        props = done["step"]["props"]
        assert props["tone"] == "problem" and "forward" not in props
        assert props["details"].startswith("Outstanding per customer: ") and "\n" not in props["details"]
        assert saved(project) == {"revenue-per-month", "revenue-per-customer-per-month", "overdue-per-customer"}
        assert theirs.read_text().endswith("something_else\n")
        d = c.get("/api" + done["step"]["actions"][-1]["href"].replace("/simple/d/", "/simple/dashboards/")).json()
        assert len(d["tiles"]) == 3 and all(t["value"] > 0 for t in d["tiles"])


def test_a_sentence_becomes_a_proposal_that_has_to_be_approved(project, provider):
    fake = provider["p"] = Planner({
        "title": "Money and sales",
        "items": [{"id": "ready:outstanding_per_customer", "form": "bars"}, {"id": "ready:payroll", "form": "figure"},
                  {"id": "ready:revenue_per_month", "form": "pie"}, {"id": "ready:revenue_per_month", "form": "line"}],
        "new_questions": ["Which customers pay late?", "Which customers pay late?", "How is payroll doing?", "One more"]})
    with client_for(project) as c:
        connect_sample(c)
        body = typed(c)
        assert saved(project) == set() and c.get("/api/simple/dashboards").json()["dashboards"] == []
        texts = [k for k in body["step"]["props"]["children"]]
        table = next(k for k in texts if k["kind"] == "table")
        # The unknown id is gone, the form the data cannot take is havn's own choice, the repeat is dropped.
        assert [r[0] for r in table["rows"]] == ["Outstanding per customer", "Revenue per month"]
        assert table["rows"][0][1] == "Bars per name" and table["rows"][1][1] in ("Line", "Columns")
        assert [k["value"] for k in texts if k["kind"] == "note"] == ["Which customers pay late?", "How is payroll doing?"]

        done = step_to(c, body, "create", expect="dashboard_done")
        d = c.get("/api" + done["step"]["props"]["forward"].replace("/simple/d/", "/simple/dashboards/")).json()
        assert d["title"] == "Money and sales" and [t["form"] for t in d["tiles"]][0] == "bars"
        assert d["suggestions"] == ["Which customers pay late?", "How is payroll doing?"]
        c.patch(f"/api/simple/dashboards/{d['id']}", json={"drop_suggestion": 0})
        assert c.get(f"/api/simple/dashboards/{d['id']}").json()["suggestions"] == ["How is payroll doing?"]
    assert len(fake.sent) == 1
    assert query("SELECT purpose, ok, input_tokens FROM _havn.ai_calls") == [("plan_dashboard", True, 100)]


def test_the_model_is_sent_names_and_no_values(project, provider):
    fake = provider["p"] = Planner({"title": "x", "items": [], "new_questions": []})
    with client_for(project) as c:
        connect_sample(c)
        step_to(c, start(c), "continue", {"selected": ["sales"]}, expect="dashboard_done")
        body = typed(c, expect="pick")
        assert body["step"]["error"] and body["step"]["props"]["text"] == "sales, and who owes us money"
        numbers = [t["value"] for d in c.get("/api/simple/dashboards").json()["dashboards"]
                   for t in c.get(f"/api/simple/dashboards/{d['id']}").json()["tiles"]]
    (sent,) = fake.sent
    assert set(sent) == {"text", "items"}
    assert all(set(i) == {"id", "title", "description", "forms"} for i in sent["items"])
    assert {i["id"] for i in sent["items"]} == {
        "answer:revenue-per-month", "answer:outstanding-per-customer", "answer:revenue-per-customer-per-month",
        "answer:overdue-per-customer", "ready:gross_margin_per_month", "ready:cost_growth",
        "ready:bank_balance_per_month", "ready:days_late_per_customer"}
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
    fake = provider["p"] = Planner({"title": "x", "items": [], "new_questions": []})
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


def test_nothing_to_show_leads_to_a_question(project, provider):
    with client_for(project) as c:
        body = start(c)
        assert body["step"]["component"] == "message"
        assert answer(c, body, "ask").json()["session"]["kind"] == "new_question"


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

OFFERED = {f"ready:{i}": {"forms": ["figure", "table"], "form": "figure"} for i in range(20)}


@pytest.mark.parametrize("raw", [
    {}, {"items": None, "new_questions": None, "title": None},
    {"items": ["ready:1", 7, None, {"id": ["ready:1"]}, {"form": "table"}], "new_questions": [None, 3, "  "]},
])
def test_an_unusable_proposal_is_empty(raw):
    assert clean_proposal(raw, OFFERED) == {"title": "", "items": [], "suggestions": []}


def test_too_long_a_proposal_is_cut():
    got = clean_proposal({
        "title": "a  b\n" * 90, "items": [{"id": i, "form": "table"} for i in OFFERED],
        "new_questions": [f"q {n} " + "x" * 900 for n in range(9)]}, OFFERED)
    assert len(got["items"]) == MAX_PROPOSED and len(got["suggestions"]) == MAX_SUGGESTIONS
    assert len(got["title"]) <= 80 and "\n" not in got["title"] and max(map(len, got["suggestions"])) <= 200


def test_sets_are_offered_when_their_core_is_there():
    ids = {q for s in SETS for q, _, _ in s.items}
    assert [s.id for s, _ in offered_sets(ids)] == [s.id for s in SETS]
    assert offered_sets(set()) == []
    assert offered_sets({"revenue_per_month"}) == []
    (only, items), = offered_sets({"revenue_per_month", "outstanding_per_customer"})
    assert only.id == "sales" and len(items) == 2

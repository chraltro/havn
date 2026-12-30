"""Flow new_report: a meeting report from a sentence, and the texts that come with it."""

from __future__ import annotations

import copy
import json

import pytest

from havn.engine.ai.providers import LLMProvider, ProviderError
from havn.engine.wizard import prompts
from havn.engine.wizard.meetings import meeting_text
from havn.engine.wizard.texts import text_check
from tests.test_wizard_new_dashboard import asked
from tests.test_wizard_new_question import built_plan, connect_sample, follows, step_to
from tests.test_wizard_new_source import (  # noqa: F401 - fixtures
    client_for,
    project,
    provider,
    query,
)


class Writer(LLMProvider):
    """Answers ``plan_report`` with ``reply``, each plan by its question, and the texts with ``texts``."""

    name = "fake"
    model = "fake-model"

    def __init__(self, reply, plans=None, texts=None):
        self.reply, self.plans, self.texts = reply, plans or {}, texts
        self.calls: list[tuple[str, dict]] = []

    def complete_json(self, *, system, messages, schema=None):
        payload = json.loads(messages[0]["content"])
        self.last_usage = {"input_tokens": 100, "output_tokens": 20}
        purpose = {prompts.PLAN_REPORT: "plan_report", prompts.BUILD_PLAN: "build_plan",
                   meeting_text.SYSTEM: "draft_report"}.get(system, "other")
        self.calls.append((purpose, payload))
        out = {"plan_report": self.reply, "build_plan": self.plans.get(payload.get("goal")),
               "draft_report": self.texts}.get(purpose)
        if system == text_check.SYSTEM:
            return follows(payload)
        if out is None:
            raise ProviderError("no answer")
        return copy.deepcopy(out)

    def sent(self, purpose: str) -> list[dict]:
        return [p for name, p in self.calls if name == purpose]


def reply(*items: dict, period: str | None = "quarter:2026-07", other: str | None = None, title: str = "Board report") -> dict:
    return {"title": title, "period": period, "other_period": other,
            "items": [{k: v for k, v in i.items() if k not in ("form", "step")} for i in items]}


def ready(question: str) -> dict:
    return {"id": f"ready:{question}", "question": None, "name": None, "title": None}


@pytest.fixture
def december(monkeypatch):
    import datetime as dt

    from havn.engine.wizard.meetings import meeting

    monkeypatch.setattr(meeting, "workspace_today", lambda config: dt.date(2026, 12, 25))


def described(c, text: str = "board report for the third quarter on profit", expect: str = "setup") -> dict:
    r = c.post("/api/wizard/sessions", json={"kind": "new_report", "locale": "en"})
    assert r.status_code == 200, r.text
    return step_to(c, r.json(), "continue", {"selected": []}, text=text, expect=expect)


def test_a_report_from_a_sentence(project, provider, december):  # noqa: F811
    question = "Revenue per product group per month"
    fake = provider["p"] = Writer(
        reply(ready("revenue_per_month"), asked(question), asked("Sick leave per month", "sick")), {question: built_plan()},
        {"summary": [{"text": "Revenue fell in Q3 2026.", "figures": ["s1.f1"]}], "comments": []})
    with client_for(project) as c:
        connect_sample(c)
        body = described(c)
        props = body["step"]["props"]
        (sent,) = fake.sent("plan_report")
        assert sent["text"].startswith("board report") and sent["today"] == "2026-12-25"
        assert {"id": "quarter:2026-07", "is": "Q3 2026"} in sent["periods"]
        assert next(i for i in sent["items"] if i["id"] == "ready:revenue_per_month")["per"] == "month"

        assert (props["title"], props["period"], props["period_note"]) == ("Board report", "quarter:2026-07", None)
        shown = {a["slug"]: a for a in props["answers"]}
        assert list(shown) == ["ready:revenue_per_month", "new:1"] and all(a["selected"] and a["how"] for a in shown.values())
        assert [x["title"] for x in props["cannot"]] == ["Sick leave per month"] and props["cannot"][0]["why"]
        assert not list((project / "simple/answers").glob("*.yml")), "nothing is built before the user has seen it"

        # The user changes the period, the order and the title.
        values = {"title": "Q3 for the board", "company": "", "period": "month:2026-11", "answers": ["new:1", "ready:revenue_per_month"]}
        for wrong in ({"answers": []}, {"answers": ["answer:nope"]}, {"period": "month:2026-12"}):
            r = c.post(f"/api/wizard/sessions/{body['session']['id']}/answer", json={
                "step_id": body["step"]["id"], "action": "create", "values": {**values, **wrong}})
            assert r.status_code == 400, wrong
        done = step_to(c, body, "create", values, expect="report_done")["step"]["props"]
        report = c.get("/api" + done["forward"], params={"locale": "en"}).json()
        assert (report["title"], report["period"]["id"], report["state"]) == ("Q3 for the board", "month:2026-11", "draft")
        assert len(report["sections"]) == 2 and report["sections"][1]["slug"] == "revenue-per-month"
        assert all(s["problem"] is None and s["value"] for s in report["sections"])
        # The texts were drafted from what the user asked for, and wait beside the words.
        assert fake.sent("draft_report")[0]["report"]["asked_for"] == "board report for the third quarter on profit"
        assert report["summary"] == ""
        assert {p for (p,) in query("SELECT DISTINCT purpose FROM _havn.ai_calls")} >= {"plan_report", "build_plan", "draft_report"}


def test_a_period_that_was_not_chosen_does_not_pass_for_the_users(project, provider, december):  # noqa: F811
    with client_for(project) as c:
        connect_sample(c)
        for period, other, said in ((None, "the fourth quarter", '"the fourth quarter"'), ("quarter:2026-10", None, "did not mention"),
                                    (None, None, "did not mention")):
            provider["p"] = Writer(reply(ready("revenue_per_month"), period=period, other=other))
            props = described(c)["step"]["props"]
            assert props["period"] == "month:2026-11" and said in props["period_note"], (period, other)


def test_the_report_stands_when_its_texts_do_not_come(project, provider, december):  # noqa: F811
    provider["p"] = Writer(reply(ready("revenue_per_month")))
    with client_for(project) as c:
        connect_sample(c)
        body = described(c)
        p = body["step"]["props"]
        done = step_to(c, body, "create", {**{k: p[k] for k in ("title", "company", "period")}, "answers": [p["answers"][0]["slug"]]},
                       expect="report_done")
        report = c.get("/api" + done["step"]["props"]["forward"]).json()
        assert report["summary_text"]["draft"] is None and report["sections"][0]["value"]
        # Saved answers the model left out are there to tick.
        provider["p"] = Writer(reply(ready("outstanding_per_customer")))
        rows = described(c)["step"]["props"]["answers"]
        assert [(a["slug"], a["selected"]) for a in rows] == [("ready:outstanding_per_customer", True), ("answer:revenue-per-month", False)]


def test_without_an_answer_from_the_model_the_way_by_hand_is_open(project, provider, december):  # noqa: F811
    with client_for(project) as c:
        r = c.post("/api/wizard/sessions", json={"kind": "new_report", "locale": "en"}).json()
        assert r["step"]["component"] == "message" and "Connect a data source" in r["step"]["props"]["text"]
        connect_sample(c)
        provider["p"] = Writer(None)
        step = described(c, expect="describe")["step"]
        assert "did not answer" in step["error"] and step["props"]["text"].startswith("board report")
        assert next(a for a in step["actions"] if a["id"] == "by_hand")["href"] == "/simple/reports/new"
        provider["p"] = Writer(reply())
        assert "did not give a suggestion" in described(c, expect="describe")["step"]["error"]

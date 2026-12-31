"""An answer that is not saved follows what is decided beside it, such as the time and the currency, without a language model."""

from __future__ import annotations

from havn.engine.currency import project_currency
from havn.engine.wizard.flows.question.findings import _in_order, _one_of_each
from havn.engine.wizard.steps import validate_answer
from tests.test_wizard_new_question import (  # noqa: F401 - fixtures
    ROUTE_BUILD,
    Scripted,
    ask_typed,
    built_plan,
    client_for,
    connect_sample,
    project,
    provider,
    step_to,
)


def test_the_currency_is_asked_for_once_and_then_stands_after_the_amounts(project, provider, monkeypatch):  # noqa: F811
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
    # The sample company's books say kroner. These do not say anything.
    said = lambda root, config=None: "EUR" if "currency: EUR" in (root / "project.yml").read_text() else None  # noqa: E731
    for module in ("wizard.numbers.money", "wizard.flows.question.result", "wizard.saved.answers"):
        monkeypatch.setattr(f"havn.engine.{module}.project_currency", said)
    with client_for(project) as c:
        connect_sample(c)
        body = ask_typed(c)
        while body["step"]["state"] != "result":
            body = step_to(c, body, body["step"]["actions"][0]["id"])
        assert body["step"]["props"]["headline"]["asks_currency"] is True
        asked = len(fake.calls)
        assert c.put("/api/simple/settings/currency", json={"currency": "kroner"}).status_code == 422
        assert c.put("/api/simple/settings/currency", json={"currency": "EUR"}).json()["set"] == "EUR"
        assert project_currency(project) == "EUR"
        now = step_to(c, body, "wrong", {"redraw": True}, expect="result")["step"]
        assert "asks_currency" not in now["props"]["headline"] and now["error"] is None
        assert "EUR" in str(now["props"]["headline"]) and len(fake.calls) == asked, "nobody writes it again"
        assert c.get("/api/simple/rules").json()["currency"] == {"set": "EUR", "used": "EUR"}
        assert c.put("/api/simple/settings/currency", json={"currency": ""}).json()["set"] is None


def test_what_an_answer_takes_back_is_a_time_it_offers():
    step = {"component": "result", "actions": [{"id": "wrong"}], "props": {"time": {"choices": [{"id": "last_year"}]}}}
    assert validate_answer(step, "wrong", {"time": "last_year"}, "Last year", "en") == {"time": "last_year"}
    assert validate_answer(step, "wrong", {"time": "2019", "other": 1, "change": True}, "x", "en") == {"change": True}


def test_findings_stand_in_the_order_of_what_matters_most():
    a, b, c = ({"text": f"{n} {i}", "question": q} for n, i, q in (("Oslo", 1, "one"), ("Bergen", 2, "two"), ("Moss", 3, "three")))
    anew = {"text": "Oslo 4", "question": "one"}
    assert _in_order([a, b, c], [b, c], [anew], [anew]) == [anew, b, c]
    assert _in_order([a, b, c], [b, c], [c, anew, b], [anew]) == [c, anew, b], "all of them written again"
    again = {"text": "In all, Bergen 2", "question": "another"}
    assert _one_of_each([b, again, c]) == [b, c], "the same number in other words is one finding"

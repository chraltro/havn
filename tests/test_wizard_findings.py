"""A question for what there is to know is answered in words, and every number in them is in the rows it names."""

from __future__ import annotations

import pytest

from havn.engine.wizard import sessions
from havn.engine.wizard.texts import findings, text_check
from tests.test_wizard_disconnect import ready_answer, start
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

ROUTE = {**ROUTE_BUILD, "decision": "findings"}
BY_CUSTOMER = """SELECT c.customer_name AS "Customer", SUM(i.amount_ex_vat) AS "Revenue (kr)" FROM bronze.acc_invoice AS i
JOIN bronze.acc_customer AS c USING (customer_id) GROUP BY ALL ORDER BY 2 DESC LIMIT 5"""
INVOICES = 'SELECT COUNT(*) AS "Invoices" FROM bronze.acc_invoice'


def look(payload: dict) -> dict:
    return {"lookups": [{"why": "who buys most", "sql": BY_CUSTOMER}, {"why": "how many invoices there are", "sql": INVOICES}]}


def first(payload: dict) -> list:
    return payload["looked_up"][0]["found"]["rows"][0]


def customer(payload: dict) -> dict:
    name, amount = first(payload)
    return {"text": f"{name} is the largest customer, with {round(float(amount)):,} kr in revenue.", "lookup": "l1", "question": "Revenue per customer"}


def invoices(payload: dict, more: int = 0) -> dict:
    count = next(x for x in payload["looked_up"] if len(x["found"]["columns"]) == 1)
    count, at = count["found"]["rows"][0][0], count["id"]
    return {"text": f"There are {count + more} invoices in all.", "lookup": at, "question": "Invoices per month"}


def test_findings_are_sentences_with_their_numbers_and_a_way_to_a_chart(project, provider):  # noqa: F811
    fake = provider["p"] = Scripted(route_question=[ROUTE], find_findings=[look, lambda p: {"asked_for": 2, "findings": [customer(p), invoices(p)]}])
    with client_for(project) as c:
        connect_sample(c)
        step = ask_typed(c, "Two key findings")["step"]
        assert step["component"] == "findings" and step["props"]["turns"][0]["said"] is None, step
        one, two = step["props"]["turns"][0]["items"]
        assert one["question"] == "Revenue per customer"
        name = one["table"]["rows"][0][0]
        assert name in one["text"] and "[" not in one["text"], "a hidden name is put back for somebody who sees it"
        assert [x["name"] for x in one["table"]["columns"]] == ["Customer", "Revenue (kr)"]
        assert two["table"]["row_count"] == 1
        sent = [x["payload"] for x in fake.calls if x["purpose"] == "find_findings"]
        assert name not in str(sent), "customers are hidden from the model"
        assert "build_plan" not in fake.purposes(), "nothing is built"


def test_a_number_that_is_not_in_the_rows_is_written_once_more_and_then_left_out(project, provider):  # noqa: F811
    fake = provider["p"] = Scripted(route_question=[ROUTE], find_findings=[
        look, lambda p: {"asked_for": 2, "findings": [invoices(p, 7), customer(p)]},
        lambda p: {"asked_for": 2, "findings": [invoices(p, 9)]}])
    with client_for(project) as c:
        connect_sample(c)
        step = ask_typed(c, "Two key findings")["step"]
        assert [i["question"] for i in step["props"]["turns"][0]["items"]] == ["Revenue per customer"]
        assert step["props"]["turns"][0]["said"] == "1 of 2 findings held when the numbers were checked."
        again = [x["payload"] for x in fake.calls if x["purpose"] == "find_findings"][-1]
        assert "is not one of the figures" in str(again["your_last_findings"][0]["problems"])
        assert [x["id"] for x in again["looked_up"]] == ["l1", "l2"], "what was seen is not looked up again"


def test_none_that_hold_is_said_and_can_be_tried_again(project, provider):  # noqa: F811
    provider["p"] = Scripted(route_question=[ROUTE], find_findings=[look, lambda p: {"asked_for": 1, "findings": [invoices(p, 7)]}])
    with client_for(project) as c:
        connect_sample(c)
        step = ask_typed(c, "Key findings")["step"]
        assert step["state"] == "problem" and "None of the sentences held" in str(step)


def by_month(payload: dict) -> dict:
    one = {"text": "It is month by month.", "lookup": "l1", "question": "Revenue per month"}
    return {"asked_for": 0, "findings": [one]}


def told_of(fake, purpose: str) -> list[dict]:
    return [x["payload"] for x in fake.calls if x["purpose"] == purpose]


def test_a_follow_up_is_answered_in_the_light_of_what_stands_and_under_it(project, provider):  # noqa: F811
    seen_again = lambda p: {"asked_for": 0, "findings": [customer(p)]}  # noqa: E731
    fake = provider["p"] = Scripted(route_question=[ROUTE, ROUTE], find_findings=[
        look, lambda p: {"asked_for": 0, "findings": [customer(p)]}, seen_again])
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c, "Who buys most?"), "wrong", text="how much is that a month?", expect="findings")
        one, two = body["step"]["props"]["turns"]
        assert (one["asked"], two["asked"]) == ("Who buys most?", "how much is that a month?")
        assert body["step"]["title"] == "Who buys most?" and one["items"] and two["items"]
        name = one["items"][0]["table"]["rows"][0][0]
        assert name in one["items"][0]["text"] and name in two["items"][0]["text"]
        last = told_of(fake, "find_findings")[-1]
        assert last["goal"] == "how much is that a month?" and "feedback" not in last
        assert [x["asked"] for x in last["earlier"]] == ["Who buys most?"]
        # The rows the first was written from are there from the start, and the name has the same label in both.
        assert first(last)[0] in last["earlier"][0]["told"][0]["text"]
        assert name not in str(fake.calls), "customers are hidden from the model, in what they were told too"
        assert told_of(fake, "route_question")[-1]["text"] == "how much is that a month?"


def test_what_cannot_be_answered_leaves_what_stands(project, provider):  # noqa: F811
    good = lambda p: {"asked_for": 0, "findings": [invoices(p)]}  # noqa: E731
    bad = lambda p: {"asked_for": 0, "findings": [{**invoices(p), "text": "It fell because of rain."}]}  # noqa: E731
    provider["p"] = Scripted(route_question=[ROUTE, ROUTE], find_findings=[look, good, bad, bad])
    with client_for(project) as c:
        connect_sample(c)
        step = step_to(c, ask_typed(c, "Are we busy?"), "wrong", text="why?", expect="findings")["step"]
        one, two = step["props"]["turns"]
        assert one["items"] and not two["items"]
        assert "None of the sentences held" in two["said"], two["said"]


def test_an_answer_in_words_is_saved_among_the_others(project, provider, monkeypatch):  # noqa: F811
    good = lambda p: {"asked_for": 0, "findings": [invoices(p)]}  # noqa: E731
    provider["p"] = Scripted(route_question=[ROUTE], find_findings=[look, good])
    with client_for(project) as c:
        connect_sample(c)
        body = ask_typed(c, "Are we busy?")

        def mine() -> dict:
            recent = c.get("/api/simple/home?locale=en").json()["recent"]
            return next(x for x in recent if x.get("id") == body["session"]["id"])

        assert mine()["kept"] is False
        body = step_to(c, body, "save", expect="findings")
        assert body["step"]["props"]["kept"] and mine()["kept"] is True
        assert "save" not in [a["id"] for a in body["step"]["actions"]]
        monkeypatch.setattr(sessions, "MAX_SESSIONS", 1)
        sessions.prune(project)
        assert sessions.load(project, body["session"]["id"]).data["kept"], "a saved answer is not cleared away"
        assert not step_to(c, body, "unsave", expect="findings")["step"]["props"]["kept"]


def test_a_chart_of_one_of_them_can_be_asked_for_in_words(project, provider):  # noqa: F811
    good = lambda p: {"asked_for": 0, "findings": [invoices(p)]}  # noqa: E731
    fake = provider["p"] = Scripted(route_question=[ROUTE, {**ROUTE_BUILD, "question": "Revenue per customer"}],
                                    find_findings=[look, good], build_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c, "Are we busy?"), "save", expect="findings")
        step_to(c, body, "wrong", text="show the first one as a chart", expect="plan_review")
        route = told_of(fake, "route_question")[-1]
        assert "invoices in all" in route["earlier"][0]["told"][0]["text"]
        assert route["text"] == "show the first one as a chart"
        plan = told_of(fake, "build_plan")[0]
        assert plan["goal"] == "Revenue per customer" and plan["feedback"] == []
        # The answer in words is still there, as it was.
        words = next(x for x in c.get("/api/simple/home?locale=en").json()["recent"] if x.get("kept"))
        assert words["text"] == "Are we busy?"
        stays = c.get(f"/api/wizard/sessions/{words['id']}").json()["step"]
        assert stays["props"]["turns"][0]["items"] == body["step"]["props"]["turns"][0]["items"]


def test_a_label_for_a_hidden_name_never_becomes_a_question(project, provider):  # noqa: F811
    again = lambda p: {"asked_for": 0, "findings": [customer(p)]}  # noqa: E731
    per_month = {**ROUTE_BUILD, "question": "Revenue from [customer_name 1] per month"}
    fake = provider["p"] = Scripted(route_question=[ROUTE, per_month], find_findings=[look, again, again])
    with client_for(project) as c:
        connect_sample(c)
        step_to(c, ask_typed(c, "Who buys most?"), "wrong", text="show that customer per month", expect="findings")
        assert "build_plan" not in fake.purposes()


def test_a_follow_up_that_breaks_off_leads_back_to_the_answer(project, provider):  # noqa: F811
    good = lambda p: {"asked_for": 0, "findings": [invoices(p)]}  # noqa: E731

    def broken(p: dict) -> dict:
        raise RuntimeError("no line")

    provider["p"] = Scripted(route_question=[ROUTE, broken], find_findings=[look, good])
    with client_for(project) as c:
        connect_sample(c)
        body = step_to(c, ask_typed(c, "Are we busy?"), "wrong", text="why?", expect="problem")
        body = step_to(c, body, "back", expect="findings")
        assert len(body["step"]["props"]["turns"]) == 1


def test_a_saved_answer_can_be_asked_on_in_words_and_stays_as_it_is(project, provider):  # noqa: F811
    fake = provider["p"] = Scripted(route_question=[ROUTE], find_findings=[by_month])
    with client_for(project) as c:
        connect_sample(c)
        slug = ready_answer(c)
        title = next(a["title"] for a in c.get("/api/simple/home?locale=en").json()["answers"] if a["slug"] == slug)
        body = c.post("/api/wizard/sessions", json={"kind": "new_question", "locale": "en", "answer": slug}).json()
        body = step_to(c, body, "continue", {"selected": [], "look": True}, text="why did it fall?", expect="findings")
        props = body["step"]["props"]
        assert props["about"] == {"title": title, "href": f"/simple/a/{slug}"}
        assert [x["asked"] for x in props["turns"]] == ["why did it fall?"], "the chart is not repeated, only named"
        sent = told_of(fake, "find_findings")[0]
        assert title in sent["earlier"][0]["told"][0]["text"] and sent["looked_up"][0]["found"]["rows"]
        assert c.get(f"/api/simple/answers/{slug}").status_code == 200


def test_a_result_can_be_asked_on_in_words_and_stands_until_it_is_saved(project, provider):  # noqa: F811
    provider["p"] = Scripted(route_question=[ROUTE], find_findings=[by_month])
    with client_for(project) as c:
        connect_sample(c)
        ready = {"selected": ["outstanding_per_customer"]}
        built = step_to(c, start(c, "new_question"), "continue", ready, expect="plan_review")
        built = step_to(c, built, "build", expect="result")
        asked = step_to(c, built, "wrong", {"look": True}, text="why did it fall?", expect="findings")
        assert asked["session"]["id"] != built["session"]["id"]
        assert asked["step"]["props"]["about"]["href"] == f"/simple/new/{built['session']['id']}"
        assert c.get(f"/api/wizard/sessions/{built['session']['id']}").json()["step"]["state"] == "result"


RESULT = {"l1": {"found": {
    "columns": [{"name": "Month", "type": "DATE"}, {"name": "City", "type": "VARCHAR"}, {"name": "Revenue (kr)", "type": "DECIMAL(18,2)"},
                {"name": "Share (%)", "type": "DOUBLE"}, {"name": "Orders", "type": "BIGINT"}],
    "rows": [["2026-10-01", "Oslo", 1234567.5, 41.6, 120], ["2026-10-01", "Bergen", 400000, 13.4, None]]}}}


@pytest.mark.parametrize(("text", "holds"), [
    ("Oslo stod for 41,6 % av omsetningen i oktober 2026.", True),
    ("Oslo solgte for 1,2 mill. kr på 120 ordrer.", True),
    ("Oslo solgte for 1,2 mill. kr i november 2026.", False),
    ("Bergen stod for 41,6 % av omsetningen.", False),
    ("Oslo stod for 41,6 kr.", False),
    ("Oslo stod for 52 % av omsetningen.", False),
    ("Oslo solgte mest fordi det var kampanje.", False),
])
def test_a_finding_is_held_against_the_rows_it_names(text, holds):
    assert (findings.problems(text_check.Sentence(text, ["l1"]), RESULT, "nb") == []) == holds


CHOSEN = """SELECT name AS "Name", SUM(hours) AS "Hours" FROM bronze.time
WHERE project = '1001' AND day >= DATE '2026-12-01' AND day < DATE '2027-01-01'
AND (kind = '77' OR kind <> '88') GROUP BY 1"""


@pytest.mark.parametrize(("text", "holds"), [
    ("Oslo had 120 hours on project 1001 in December 2026.", True),
    ("Oslo had 120 hours on 15 days.", True),
    ("Oslo had 120 hours on project 1002.", False),
    ("Oslo had 120 hours in January 2027.", False),
    ("Oslo had 120 hours of kind 77.", False),
])
def test_what_the_query_chose_its_rows_by_may_be_said(text, holds):
    columns = [{"name": "Name", "type": "VARCHAR"}, {"name": "Hours", "type": "BIGINT"},
               {"name": "Days", "type": "BIGINT"}]
    seen = {"l1": {"sql": CHOSEN, "found": {"columns": columns, "rows": [["Oslo", 120, 15]]}}}
    assert (findings.problems(text_check.Sentence(text, ["l1"]), seen, "en") == []) == holds


def test_all_of_them_written_anew_take_the_place_of_the_first(project, provider):  # noqa: F811
    def anew(p: dict) -> dict:
        name, amount = first(p)
        text = f"{name} buys most, for {float(amount) / 1e6:.2f} million kr."
        return {"text": text, "lookup": "l1", "question": "Who buys most"}

    provider["p"] = Scripted(route_question=[ROUTE], find_findings=[
        look, lambda p: {"asked_for": 0, "findings": [invoices(p, 7), customer(p)]},
        lambda p: {"asked_for": 0, "findings": [invoices(p), anew(p)]}])
    with client_for(project) as c:
        connect_sample(c)
        items = ask_typed(c, "How are we doing?")["step"]["props"]["turns"][0]["items"]
        assert [i["question"] for i in items] == ["Invoices per month", "Who buys most"]


def test_a_result_that_is_not_there_bears_nothing_out():
    assert findings.problems(text_check.Sentence("Oslo er størst.", ["l9"]), RESULT, "nb")


def test_a_date_is_written_as_people_write_it():
    found = {"columns": [{"name": "Name", "type": "VARCHAR"}, {"name": "Started", "type": "DATE"},
                         {"name": "Years", "type": "DOUBLE"}], "rows": [["Oslo", "2010-04-13", 16.7]]}
    one = {"text": "Oslo åpnet 2010-04-13, for 16,7 år siden.", "lookup": "l1", "question": "Hvor gamle er de?"}
    text = findings.tidy({"findings": [one]}, "nb")[0]["text"]
    assert text == "Oslo åpnet 13. april 2010, for 16,7 år siden."
    assert findings.problems(text_check.Sentence(text, ["l1"]), {"l1": {"found": found}}, "nb") == []


def test_a_question_about_somebody_hidden_by_name_goes_on_as_a_calculation(project, provider):  # noqa: F811
    """The model may not look for a name it does not see. A plan may choose by it, and the first answer stays."""
    good = lambda p: {"asked_for": 0, "findings": [invoices(p)]}  # noqa: E731
    named = {"by_name": "What does Nordbygg AS owe?"}
    fake = provider["p"] = Scripted(route_question=[ROUTE, ROUTE], find_findings=[look, good, named],
                                    build_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        step_to(c, ask_typed(c, "Are we busy?"), "wrong", text="and Nordbygg AS?", expect="plan_review")
        assert told_of(fake, "build_plan")[0]["goal"] == named["by_name"]
        assert "Are we busy?" in [x["text"] for x in c.get("/api/simple/home?locale=en").json()["recent"]]


def test_the_first_question_about_somebody_hidden_is_kept_as_it_was_typed(project, provider):  # noqa: F811
    fake = provider["p"] = Scripted(route_question=[ROUTE], find_findings=[{"by_name": "What does the customer owe?"}],
                                    build_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        assert ask_typed(c, "What does Nordbygg AS owe?")["step"]["component"] == "plan_review"
        assert told_of(fake, "build_plan")[0]["goal"] == "What does Nordbygg AS owe?"


@pytest.mark.parametrize("decision", ["build", "clarify"])
def test_what_is_asked_in_words_is_answered_in_words(project, provider, decision):  # noqa: F811
    """Whatever the model would rather do with it, unless only the user knows whether money is counted twice."""
    route = {**ROUTE, "form": "words", "decision": decision, "question": "Best by what?", "options": ["Sales"]}
    provider["p"] = Scripted(route_question=[route], find_findings=[
        look, lambda p: {"asked_for": 0, "findings": [invoices(p)]}])
    with client_for(project) as c:
        connect_sample(c)
        assert ask_typed(c, "Who is our best customer?")["step"]["component"] == "findings"

"""A question for what there is to know is answered in words, and every number in them is in the rows it names."""

from __future__ import annotations

import pytest

from havn.engine.wizard.texts import findings, text_check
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
    count = payload["looked_up"][1]["found"]["rows"][0][0]
    return {"text": f"There are {count + more} invoices in all.", "lookup": "l2", "question": "Invoices per month"}


def test_findings_are_sentences_with_their_numbers_and_a_way_to_a_chart(project, provider):  # noqa: F811
    fake = provider["p"] = Scripted(route_question=[ROUTE], find_findings=[look, lambda p: {"asked_for": 2, "findings": [customer(p), invoices(p)]}])
    with client_for(project) as c:
        connect_sample(c)
        step = ask_typed(c, "Two key findings")["step"]
        assert step["component"] == "findings" and step["body"] is None, step
        one, two = step["props"]["items"]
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
        assert [i["question"] for i in step["props"]["items"]] == ["Revenue per customer"]
        assert step["body"] == "1 of 2 findings held when the numbers were checked."
        again = [x["payload"] for x in fake.calls if x["purpose"] == "find_findings"][-1]
        assert "is not one of the figures" in str(again["your_last_findings"][0]["problems"])
        assert [x["id"] for x in again["looked_up"]] == ["l1", "l2"], "what was seen is not looked up again"


def test_none_that_hold_is_said_and_can_be_tried_again(project, provider):  # noqa: F811
    provider["p"] = Scripted(route_question=[ROUTE], find_findings=[look, lambda p: {"asked_for": 1, "findings": [invoices(p, 7)]}])
    with client_for(project) as c:
        connect_sample(c)
        step = ask_typed(c, "Key findings")["step"]
        assert step["state"] == "problem" and "None of the sentences held" in str(step)


def test_what_is_written_under_them_has_them_looked_for_again(project, provider):  # noqa: F811
    good = lambda p: {"asked_for": 1, "findings": [invoices(p)]}  # noqa: E731
    fake = provider["p"] = Scripted(route_question=[ROUTE, ROUTE], find_findings=[look, good, look, good])
    with client_for(project) as c:
        connect_sample(c)
        step_to(c, ask_typed(c, "Key findings"), "wrong", text="only this year", expect="findings")
        assert [x["payload"] for x in fake.calls if x["purpose"] == "find_findings"][-1]["feedback"] == ["only this year"]


def test_a_chart_of_one_of_them_can_be_asked_for_in_words(project, provider):  # noqa: F811
    good = lambda p: {"asked_for": 0, "findings": [invoices(p)]}  # noqa: E731
    fake = provider["p"] = Scripted(route_question=[ROUTE, {**ROUTE_BUILD, "question": "Revenue per customer"}],
                                    find_findings=[look, good], build_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        body = ask_typed(c, "Are we busy?")
        assert body["step"]["title"] == "Are we busy?" and body["step"]["body"] is None
        step_to(c, body, "wrong", text="show the first one as a chart", expect="plan_review")
        route = [x["payload"] for x in fake.calls if x["purpose"] == "route_question"][-1]
        assert "invoices in all" in route["told"][0]["text"] and route["feedback"] == ["show the first one as a chart"]
        plan = next(x["payload"] for x in fake.calls if x["purpose"] == "build_plan")
        assert plan["goal"] == "Revenue per customer" and plan["feedback"] == []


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


def test_a_result_that_is_not_there_bears_nothing_out():
    assert findings.problems(text_check.Sentence("Oslo er størst.", ["l9"]), RESULT, "nb")

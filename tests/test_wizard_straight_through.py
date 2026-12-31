"""From the question to the number without a stop, and when the plan comes first after all."""

from __future__ import annotations

import copy
import re

from havn.config import load_project
from havn.engine.dashboards.windows import workspace_today
from tests.test_wizard_new_question import (
    ROUTE_BUILD,
    Scripted,
    ask_typed,
    built_plan,
    connect_sample,
    relations,
    step_to,
)
from tests.test_wizard_new_source import client_for, project, provider, query  # noqa: F401 - fixtures

AT = "/api/simple/sources/demo_accounting/visibility"


def straight(project) -> None:
    (project / "simple" / "settings.yml").unlink()


def files(project) -> set[str]:
    return {str(p.relative_to(project)) for d in ("transform", "metrics", "simple", "orchestration") for p in (project / d).rglob("*") if p.is_file()}


def renamed(title: str) -> dict:
    plan = copy.deepcopy(built_plan())
    plan["title"] = title
    plan["files"][0]["content"] += " WHERE i.amount_ex_vat <> 0.5\n"
    return plan


def test_one_press_gives_the_number_with_the_plan_beside_it(project, provider):
    straight(project)
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), renamed("Changed")])
    with client_for(project) as c:
        connect_sample(c)
        before, tables = files(project), relations("gold")
        body = ask_typed(c)
        assert body["step"]["state"] == "result", body["step"]
        answer = body["step"]["props"]["answer"]
        assert answer["steps"] and answer["sources"] and answer["origin"] == "built" and answer["choices"] == []

        # A change calculates again by itself, and the plan says what was asked for.
        body = step_to(c, body, "wrong", text="leave out the small ones", expect="result")
        assert body["step"]["props"]["answer"]["title"] == "Changed"
        assert body["step"]["props"]["answer"]["choices"] == ["leave out the small ones"]

        # Dropped without a yes, it leaves nothing.
        c.post(f"/api/wizard/sessions/{body['session']['id']}/cancel")
        from havn.engine.wizard import jobs

        jobs.wait(body["session"]["id"])
        assert files(project) == before and relations("gold") == tables


def test_the_plan_comes_first_when_it_reads_a_hidden_column_that_was_not_there_before(project, provider):
    straight(project)
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan(), renamed("Changed")])
    with client_for(project) as c:
        connect_sample(c)
        tables = c.get(AT).json()["tables"]
        shown = {f"{t['schema']}.{t['name']}": {col["name"]: col["visible"] for col in t["columns"]} for t in tables}
        assert c.put(AT, json={"decisions": shown, "people": {}}).status_code == 200
        body = ask_typed(c)
        assert body["step"]["state"] == "plan_review" and body["step"]["props"]["hidden"]
        assert body["step"]["props"]["hidden_href"] == "/simple/sources?columns=demo_accounting"
        body = step_to(c, body, "build", expect="result")
        # The same columns are still hidden, and the reader has said yes to that.
        step_to(c, body, "wrong", text="leave out the small ones", expect="result")


def test_what_was_written_is_said_afterwards_to_those_who_can_open_it(project, provider):
    straight(project)
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        before = files(project)
        done = step_to(c, ask_typed(c), "confirm", expect="question_done")
        told = done["step"]["props"]["files"]
        job = "orchestration/simple-demo-accounting.yml"
        assert job in before, "the source is loaded every morning from the start, and the answer joins that job"
        assert set(told["paths"]) == {job} | {p for p in files(project) - before if not re.search(r"candidates|checks|explan|notes", p)}
        assert str(len(told["paths"])) in told["text"]


def test_the_front_page_has_one_number_before_anybody_has_asked(project, provider):
    with client_for(project) as c:
        assert c.get("/api/simple/home").json()["first_number"] is None
        connect_sample(c)
        got = c.get("/api/simple/home").json()["first_number"]
        first, after = got["start"], got["end"]
        ((expected,),) = query("SELECT SUM(amount_ex_vat) FROM bronze.acc_invoice WHERE invoice_date >= $1 AND invoice_date < $2", [first, after])
        assert got["from"] == "books" and first.endswith("-01") and after.endswith("-01") and abs(got["value"] - float(expected)) < 0.005

        # The day it is where the company is, which for some hours is another one than on the machine.
        today = workspace_today(load_project(project))
        query(f"CREATE TABLE bronze.shop_order AS SELECT DATE '{today}' - day AS order_date, 100.25 * day AS amount_ex_vat "
              "FROM (VALUES (0), (2), (2), (5)) t(day)")
        shop = c.get("/api/simple/home").json()["first_number"]
        assert (shop["from"], shop["value"], shop["yesterday"]) == ("shop", 401.0, False), "the last day before today"

        (project / "simple" / "answers").mkdir(parents=True, exist_ok=True)
        (project / "simple" / "answers" / "x.yml").write_text("slug: x\ntitle: {nb: X}\nspec: {metrics: [none]}\n")
        assert c.get("/api/simple/home").json()["first_number"]["value"] == 401.0, "it stays beside the first answer"

        assert c.delete("/api/simple/first-number").status_code == 200
        assert c.get("/api/simple/home").json()["first_number"] is None


def test_following_the_first_number_saves_that_very_number(project, provider):
    with client_for(project) as c:
        connect_sample(c)
        wanted = c.get("/api/simple/home").json()["first_number"]
        asked = len(provider.calls) if hasattr(provider, "calls") else None
        slug = c.post("/api/simple/first-number?locale=nb", json={}).json()["slug"]
        got = c.get(f"/api/simple/answers/{slug}?locale=nb").json()
        assert got["answer"]["title"] == "Salg per måned i regnskapet"
        assert abs(got["headline"]["value"] - wanted["value"]) < 0.005 and got["headline"]["period"][:10] == wanted["start"]
        assert len(got["table"]["rows"]) > 1 and got["table"]["columns"][1]["label"] == "Salg uten mva"
        assert all(check["status"] == "pass" for check in got["checks"])
        home = c.get("/api/simple/home").json()
        assert home["first_number"] is None, "the answer is there instead"
        assert not home["by_hand"], "and nobody has put a figure together"
        assert asked is None or len(provider.calls) == asked, "without a language model"

"""The company's own rules: kept as written, checked, and followed by whatever is planned after them."""

from __future__ import annotations

import pytest

from havn.engine.wizard import rules
from tests.test_simple_api import h, serve, world  # noqa: F401 - fixture
from tests.test_wizard_new_question import (
    ROUTE_BUILD,
    Scripted,
    ask_typed,
    built_plan,
    connect_sample,
    start_question,
    step_to,
)
from tests.test_wizard_new_source import client_for, project, provider  # noqa: F401 - fixtures

OVERDUE = {"word": "Overdue", "means": "Not paid 14 days after the due date"}
STAFF = {"name": "Staff costs", "accounts": "7100, 5000 til 5999"}


def test_rules_are_kept_in_one_form_and_an_empty_line_is_no_rule(tmp_path):
    kept = rules.save(tmp_path, [OVERDUE, {"word": " ", "means": ""}], [STAFF])
    assert kept == {"words": [OVERDUE], "groups": [{"name": "Staff costs", "accounts": "5000-5999, 7100"}]} == rules.load(tmp_path)
    said = rules.for_model(tmp_path)
    assert "“Overdue” means: Not paid 14 days" in said and "5000-5999, 7100 and no others" in said
    assert rules.for_model(None) == "" and rules.load(None) == {"words": [], "groups": []}


@pytest.mark.parametrize("words,groups,at,why", [
    ([{"word": "Sale", "means": ""}], [], "words.0.means", "rules.missing"),
    ([OVERDUE, {"word": "overdue", "means": "x"}], [], "words.1.word", "rules.twice"),
    ([], [{"name": "A", "accounts": "wages"}], "groups.0.accounts", "rules.accounts"),
    ([], [{"name": "A", "accounts": "5999-5000"}], "groups.0.accounts", "rules.accounts"),
    ([], [STAFF, {"name": "B", "accounts": "5400"}], "groups.1.accounts", "rules.in_two"),
    ([], [{"name": "", "accounts": "5400"}], "groups.0.name", "rules.missing"),
])
def test_what_cannot_be_a_rule_is_told_at_its_line_and_nothing_is_saved(tmp_path, words, groups, at, why):
    with pytest.raises(rules.RulesError) as e:
        rules.save(tmp_path, words, groups)
    assert e.value.fields[at][0] == why
    assert not rules.path(tmp_path).exists()


def test_everybody_reads_the_rules_and_an_editor_writes_them(world):  # noqa: F811
    with serve(world["project"]) as c:
        body = {"words": [OVERDUE], "groups": [STAFF]}
        assert c.put("/api/simple/rules", json=body, headers=h(world, "vi")).status_code == 403
        assert c.put("/api/simple/rules", json=body, headers=h(world, "ed")).status_code == 200
        got = c.get("/api/simple/rules", headers=h(world, "vi")).json()
        assert got["words"] == [OVERDUE] and got["can_change"] is False
        assert any(a["number"] == 3000 and a["name"] for a in got["accounts"])
        twice = {"words": [], "groups": [STAFF, {"name": "B", "accounts": "5400"}]}
        r = c.put("/api/simple/rules?locale=nb", json=twice, headers=h(world, "admin"))
        assert r.json()["field_errors"] == {"groups.1.accounts": "Konto 5400 er også i Staff costs. Den kan bare være ett sted."}
        c.put("/api/simple/rules", json={"words": [], "groups": []}, headers=h(world, "admin"))


def test_the_model_gets_the_rules_with_each_question(project, provider):  # noqa: F811
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD, ROUTE_BUILD], build_plan=[built_plan(), built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        ask_typed(c)
        rules.save(project, [OVERDUE], [STAFF])
        ask_typed(c)
    before, after = fake.calls[:2], fake.calls[2:]
    assert before[0]["payload"]["own_rules"] == "" and "rules of its own" not in before[1]["payload"]["conventions"]
    assert "14 days" in after[0]["payload"]["own_rules"]
    assert "14 days" in after[1]["payload"]["conventions"] and "5000-5999, 7100" in after[1]["payload"]["conventions"]


def test_a_ready_question_a_rule_is_about_is_planned_anew(project, provider):  # noqa: F811
    fake = provider["p"] = Scripted(build_plan=[built_plan()])
    with client_for(project) as c:
        connect_sample(c)
        rules.save(project, [OVERDUE], [])
        body = step_to(c, start_question(c), "continue", {"selected": ["revenue_per_month"]}, expect="plan_review")
        assert body["step"]["props"]["origin"] == "ready" and fake.purposes() == []
        rules.save(project, [{"word": "Revenue", "means": "What is delivered, by delivery date"}], [])
        body = step_to(c, start_question(c), "continue", {"selected": ["revenue_per_month"]}, expect="plan_review")
        assert body["step"]["props"]["origin"] == "built" and fake.purposes() == ["build_plan"]

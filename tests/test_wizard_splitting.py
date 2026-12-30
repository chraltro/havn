"""Shared costs are divided one way in the whole company, in words anybody can read and change."""

from __future__ import annotations

import pytest

from havn.engine.wizard import rules
from havn.engine.wizard.plans import splitting
from havn.engine.wizard.plans.plan import ANSWER_EXTRAS
from havn.engine.wizard.saved import answers

INCOME = "etter inntekten til hver, måned for måned"


def divided(how=INCOME, **more) -> dict:
    return {"divided": {"how": how, "another": None, **more}}


@pytest.mark.parametrize("given", [{}, {"divided": None}, divided(), divided(another="asked"), divided(another="cannot"), {"divided": {"how": INCOME}}])
def test_a_plan_says_it_in_words_or_not_at_all(given):
    assert splitting.problems(given) == []


@pytest.mark.parametrize("given", [{"divided": INCOME}, divided(""), divided(None), divided(another="because"), divided(accounts="5000-7999"), divided("x" * 401)])
def test_what_is_no_words_is_sent_back(given):
    assert "answer.divided must be" in splitting.problems(given)[0]


def test_the_first_saved_way_is_the_companys_and_the_next_plan_is_held_to_it(tmp_path):
    assert splitting.own_way(tmp_path) is None
    assert splitting.keep(tmp_path, divided(), "nb")
    assert rules.load(tmp_path)["words"] == [{"word": "Fordeling av felleskostnader", "means": INCOME}]
    assert INCOME in rules.for_model(tmp_path)
    own = splitting.own_way(tmp_path)
    assert splitting.problems(divided("Etter  inntekten til hver, måned for måned."), own) == [], "the same words"
    assert INCOME in splitting.problems(divided("likt på alle"), own)[0]
    assert splitting.problems(divided("likt på alle"), own, before="likt på alle") == [], "an answer keeps the way it has"
    assert not splitting.keep(tmp_path, divided("likt på alle"), "nb") and splitting.own_way(tmp_path) == INCOME


def test_another_way_is_the_companys_only_when_somebody_asked_for_it(tmp_path):
    rules.save(tmp_path, [{"word": "Kunde", "means": "Den som har kjøpt noe"}], [])
    splitting.keep(tmp_path, divided(), "en")
    own = splitting.own_way(tmp_path)
    here = divided("etter antall ansatte", another="cannot")
    assert splitting.problems(here, own) == [] and not splitting.keep(tmp_path, here, "nb")
    asked = divided("etter antall ansatte", another="asked")
    assert splitting.problems(asked, own) == [] and splitting.keep(tmp_path, asked, "nb")
    assert [w["means"] for w in rules.load(tmp_path)["words"]] == ["Den som har kjøpt noe", "etter antall ansatte"]


def test_it_stands_with_what_the_answer_takes_for_granted_and_in_its_file():
    assert splitting.said(divided(), "nb") == [f"Felles kostnader er delt slik: {INCOME}."] and splitting.said({}, "nb") == []
    kept = answers.from_plan({"files": [], "answer": {"spec": {}, **divided(another="asked")}})
    assert kept["divided"] == {"how": INCOME}


def test_what_an_older_answer_kept_about_it_is_not_carried_on():
    old = {"spec": {}, "drop": {"saves": "a", "carries": "b", "split": {"accounts": "5000-7999"}}}
    assert "drop" not in ANSWER_EXTRAS and "drop" not in answers.from_plan({"files": [], "answer": old})

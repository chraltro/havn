"""The text a language model writes about an answer: what it is given, what is let through, who sees it."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import replace
from datetime import date

import pytest

from havn.engine.ai.providers import ProviderError
from havn.engine.wizard import jobs
from havn.engine.wizard.numbers.figures import Figure
from havn.engine.wizard.texts import explain, facts
from havn.engine.wizard.texts.text_check import Sentence
from tests.test_wizard_new_question import (  # noqa: F401 - fixtures
    ROUTE_BUILD,
    Scripted,
    answer,
    ask_typed,
    built_plan,
    client_for,
    connect_sample,
    follows,
    margin_plan,
    project,
    provider,
    query,
    settle,
    step_to,
)
from tests.wizard_plans import WHY_OCTOBER

# ---------------------------------------------------------------------------
# The numbers in a text
# ---------------------------------------------------------------------------

KROEN = "[customer_name 1]"
GIVEN = [
    Figure("f1", "Salg", "1 234 567 kr", "money", period="oktober 2026"),
    Figure("f2", "Bruttomargin", "41,6 %", "percent", period="september 2026"),
    Figure("f3", "Bruttomargin, change from september 2026 to oktober 2026", "-8,9 prosentpoeng", "points", period="oktober 2026", change=True),
    Figure("f4", "Salg, change from september 2026 to oktober 2026, in percent of september 2026", "-12,4 %", "percent",
           period="oktober 2026", change=True),
    Figure("f5", "Salg", "250 000 kr", "money", about="Konto 3000", period="oktober 2026"),
    Figure("f6", "number of lines, one for each Kunde", "12", "count", period="oktober 2026"),
    Figure("f7", "Salg", "14 900 000 kr", "money", period="januar til oktober 2026"),
    Figure("f8", "Dager på overtid", "476", "days", about=KROEN),
    Figure("f9", "Forfalt", "683 607", "amount", about=KROEN, period="per 30. november 2026"),
    Figure("f10", "Forfalt, the three largest together, share of all", "51,0 %", "percent"),
    Figure("f11", "how much of the change in Bruttomargin from september 2026 to oktober 2026 Rabatt made", "-6,9 prosentpoeng", "points",
           about="Rabatt", period="oktober 2026", change=True),
    Figure("about", "what the number is", "summary: Salg de siste 12 månedene", "text"),
]


def wrong(text: str, uses=None, locale: str = "nb", every=GIVEN, **more) -> list[str]:
    return explain.plain_check(Sentence(text, uses or [f.id for f in every]), every, locale, **more)


@pytest.mark.parametrize("text", [
    "Dere solgte for 1 234 567 kr i oktober 2026.",
    "Dere solgte for 1,2 mill. kr i oktober.",
    "Dere solgte for 1,23 millioner kroner.",
    "Marginen var 41,6 % i september og falt med 8,9 prosentpoeng.",
    "Marginen var 42 % i september.",
    "Marginen falt med 8,9 prosentpoeng fra 41,6 % i september.",
    "Konto 3000 sto for 250 000 kr.",
    "De 12 kundene kjøpte mest i oktober.",
    "De tolv kundene kjøpte mest i oktober.",
    "Salget gikk ned 12 %.",
    "Salget var 14,9 mill. kr fra januar til oktober.",
    "Salget var 14,9 mill. kr i januar til oktober.",
    f"{KROEN} skylder 683 607 kr og er 476 dager på overtid per 30. november 2026.",
    "De tre største står for 51,0 %.",
    "De siste 12 månedene var jevne.",
    "Rabatt trakk marginen ned med 6,9 prosentpoeng på grunn av størrelsen.",
])
def test_a_text_that_keeps_to_the_figures(text):
    assert wrong(text) == []


@pytest.mark.parametrize("text", [
    "Dere solgte for 1 234 567 i oktober.",
    "Dere solgte for 1 234 568 kr.",
    "Dere solgte for 1,3 mill. kr.",
    "Dere solgte for 2 mill. kr.",
    "Dere solgte for -1 234 567 kr.",
    "Marginen var 41,6 % i august.",
    "Marginen var 41,6 % i september 2025.",
    "Marginen var 41,6 % i oktober.",
    "Salget var 14,9 mill. kr i oktober.",
    "Salget var 1,2 mill. kr fra september til oktober 2025.",
    "Marginen falt med 8,9 %.",
    "Marginen steg med 8,9 prosentpoeng.",
    "Marginen var 41,6 kr i september.",
    f"{KROEN} skylder 476 kr.",
    "Dere har 476 kunder.",
    "Det høyeste beløpet er 683 607 kr.",
    "Halvparten kom fra én kunde.",
    "Det er 13 kunder.",
    "Det er tretten kunder.",
    "Over nitti prosent av salget var i oktober.",
    "[customer_name 9] skylder 683 607 kr.",
])
def test_a_text_with_something_else_in_it(text):
    assert wrong(text)


def test_a_sentence_is_held_against_the_figures_it_names_only():
    assert wrong("Dere solgte for 1,2 mill. kr i oktober.", ["f1"]) == []
    assert wrong("Dere solgte for 1,2 mill. kr i oktober.", ["f2"])
    assert wrong("Marginen var 41,6 % i september.", ["f1", "f99"]) == [
        "f99 is not the id of a figure", '"september" is not the period of any figure you gave for the sentence',
        '"41,6 %" is not one of the figures you gave for the sentence']
    assert wrong(f"{KROEN} har kjøpt mest.", ["f1"]) == [
        f"the sentence names {KROEN}, and none of the figures you gave for it are about {KROEN}"]
    # A sentence without a claim needs none.
    assert wrong("Tallene viser ikke hva dere har på lager.", ["about"]) == []


def test_english_numbers():
    every = [Figure("f1", "Sales", "1,234,567", "amount", period="October 2026"),
             Figure("f2", "Sales, share of all", "31.1%", "percent", about="A", period="October 2026")]
    assert wrong("Sales were 1.2 million in October 2026, and A made 31% of it.", None, "en", every) == []
    for text in ("Sales were 1.4 million.", "In May it was 1.2 million.", "Sales were three million.", "Twenty-one percent came from A."):
        assert wrong(text, None, "en", every), text


@pytest.mark.parametrize("locale, text, stops", [
    ("nb", "Salget falt fordi kundene var på ferie.", True),
    ("nb", "Salget falt på grunn av rabattene.", True),
    ("nb", "Salget falt fra september til oktober.", False),
    ("en", "Sales fell because of the holidays.", True),
])
def test_a_cause_is_found(locale, text, stops):
    assert bool(wrong(text, ["f3"], locale)) is stops
    assert not wrong(text, ["f3", "f11"], locale), "unless the figures say what the change is made of"


def test_the_first_sentence_names_the_part_the_number_covers():
    assert wrong("Marginen var 41,6 % i september.", ["f2"], scope="i nettbutikken")
    assert wrong("Nettbutikkens margin var 41,6 % i september.", ["f2"], scope="i nettbutikken") == []


# ---------------------------------------------------------------------------
# One more try, and the second reader
# ---------------------------------------------------------------------------


def said(*sentences) -> dict:
    """A model's answer. A bare text rests on the first figure."""
    return {"sentences": [{"text": s, "figures": ["f1"]} if isinstance(s, str) else {"text": s[0], "figures": s[1]} for s in sentences]}


class Model:
    """Gives one answer after the other, and keeps what it was asked. The last one is given again."""

    def __init__(self, *answers):
        self.left, self.asked = list(answers), []

    def __call__(self, payload, columns=()):
        self.asked.append(payload)
        out = self.left.pop(0) if len(self.left) > 1 else self.left[0]
        if isinstance(out, Exception):
            raise out
        return out(payload) if callable(out) else out


def refuses(*words) -> object:
    """A second reader that refuses every sentence with one of ``words`` in it."""
    return lambda payload: {"sentences": [
        {"id": s["id"], "why": "no figure shows that", "follows": not any(w in s["text"] for w in words)} for s in payload["sentences"]]}


def a_draft() -> explain.Draft:
    from havn.engine.ai.gate import StandIns

    return explain.Draft(question="?", about={"title": "Salg", "leaves_out": "Bare butikken"}, figures=GIVEN, facts={}, columns=["a.b.c"],
                         names=StandIns(), locale="nb", built_at={}, valid_until=None)


GOOD, BAD = "Dere solgte for 1,2 mill. kr i oktober.", ("Det er 40 % mer enn før.", ["f4"])


def test_one_more_try_and_then_the_sentence_is_left_out():
    model, reader = Model(said(GOOD)), Model(follows)
    assert a_draft().write(model, reader)["sentences"] == [GOOD]
    assert len(model.asked) == len(reader.asked) == 1
    assert reader.asked[0]["limits"] == {"title": "Salg", "leaves_out": "Bare butikken"}
    assert reader.asked[0]["sentences"] == [{"id": "t1", "text": GOOD, "uses": ["f1"]}]

    model, reader = Model(said(GOOD, BAD), said(GOOD, "Resten er lite.")), Model(follows)
    assert a_draft().write(model, reader)["sentences"] == [GOOD, "Resten er lite."]
    assert model.asked[1]["what_was_wrong_with_it"] == [
        {"sentence": BAD[0], "problems": ['"40 %" is not one of the figures you gave for the sentence']}]
    # What fails the plain check is not read, and what has been let through is not read again.
    assert [[s["text"] for s in x["sentences"]] for x in reader.asked] == [[GOOD], ["Resten er lite."]]
    # Again: the sentence goes, and without its first sentence so does the text.
    assert a_draft().write(Model(said(GOOD, BAD)), Model(follows))["sentences"] == [GOOD]
    assert a_draft().write(Model(said(BAD, GOOD)), Model(follows)) is None


def test_the_second_reader_refuses_what_the_words_cannot_show():
    cause = "Kampanjen løftet salget til 1,2 mill. kr."
    model = Model(said(GOOD, cause), said(GOOD))
    assert a_draft().write(model, Model(refuses("Kampanjen")))["sentences"] == [GOOD]
    (told,) = model.asked[1]["what_was_wrong_with_it"]
    assert told["sentence"] == cause and "no figure shows that" in told["problems"][0]
    assert a_draft().write(Model(said(cause)), Model(refuses("Kampanjen"))) is None
    # One it says nothing about has not been checked.
    assert a_draft().write(Model(said(GOOD)), Model({"sentences": []})) is None


def test_a_text_nobody_could_check_is_not_shown():
    from havn.engine.wizard.flows import WizardProblem

    down = WizardProblem("no answer")
    with pytest.raises(WizardProblem):
        a_draft().write(Model(said(GOOD)), Model(down))
    # What was checked before it went down holds.
    assert a_draft().write(Model(said(GOOD, BAD), said(GOOD, "Resten er lite.")), Model(follows, down))["sentences"] == [GOOD]
    with pytest.raises(WizardProblem):
        a_draft().write(Model(said(BAD, GOOD), said(GOOD, "Resten er lite.")), Model(follows, down))


# ---------------------------------------------------------------------------
# What the server works out
# ---------------------------------------------------------------------------


@pytest.fixture
def shop(tmp_path):
    """Sales per month and customer over two years, with the customer's name hidden."""
    import duckdb

    from havn.engine.ai import gate
    from havn.engine.migrations import apply_migrations
    from havn.engine.semantic import parse_metric

    (tmp_path / "project.yml").write_text("name: t\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    apply_migrations(conn)
    conn.execute("CREATE SCHEMA gold")
    conn.execute("""CREATE TABLE gold.sales AS
        SELECT m::DATE AS month, 'Kunde ' || c AS customer, (100 * c + (CASE WHEN m = DATE '2026-10-01' AND c = 5 THEN 900 ELSE 0 END))::DECIMAL(18, 2) AS amount
        FROM range(DATE '2025-01-01', DATE '2026-12-01', INTERVAL 1 MONTH) t(m), range(1, 11) u(c)""")
    gate.set_visibility(conn, "gold", "sales", {"month": True, "customer": False, "amount": True}, "kari", project_dir=tmp_path)
    metrics = {"sales": parse_metric({"name": "sales", "model": "gold.sales", "measure": "SUM(amount)",
                                       "time_dimension": "month", "dimensions": ["customer"]}, tmp_path / "m.yml")}
    yield conn, metrics, tmp_path
    conn.close()


USER = {"username": "kari", "role": "admin", "simple_view": True}


def answer_of(**changes) -> dict:
    spec = {"metrics": ["sales"], "dimensions": ["customer"], "grain": "month", "filters": [], "start": None, "end": None,
            "order_by": ["month asc"], "limit": 5000}
    return {"title": "Salg", "spec": {**spec, **changes.pop("spec", {})}, "models": ["gold.sales"], "sources": [],
            "unit": "kr", "format": "number", **changes}


def draft(shop, today=date(2026, 12, 25), **changes):
    conn, metrics, root = shop
    return explain.prepare(conn, answer_of(**changes), metrics, USER, question="Hvordan går salget?", about={}, locale="nb",
                           project_dir=root, today=today)


def uses_of(got: explain.Draft, name: str) -> list[str]:
    return [f.id for f in got.figures if f.about == name]


def test_the_server_does_the_arithmetic(shop):
    got = draft(shop, period="2026-10-01")
    now = got.facts["now"][0]
    assert (now["value"], now["period"]) == ("6 400 kr", "oktober 2026")
    assert now["the_period_before"] == {"period": "september 2026", "value": "5 500 kr", "change": "+900 kr", "change_percent": "+16,4 %"}
    assert now["the_same_period_last_year"]["change_percent"] == "+16,4 %"
    year = got.facts["this_year_so_far"][0]
    assert year == {"name": "sales", "period": "januar til oktober 2026", "value": "55 900 kr", "same_months_last_year": {
        "period": "januar til oktober 2025", "value": "55 000 kr", "change": "+900 kr", "change_percent": "+1,6 %"}}
    first = got.facts["lines"][0]["name"]
    assert first in got.names.tokens()
    assert got.facts["lines"][0] == {"name": first, "value": "1 400 kr", "share_of_all": "21,9 %"}
    moved = got.facts["moved_most_since_the_period_before"]
    assert moved == [{"name": first, "from": "500 kr", "to": "1 400 kr", "change": "+900 kr"}]
    assert got.facts["the_other_lines"]["number_of_lines"] == 2
    smallest = [f for f in got.figures if f.place == "10 of 10, largest first" and f.kind == "money"]
    assert [f.value for f in smallest] == ["100 kr"]
    assert got.columns == ["gold.sales.amount", "gold.sales.month"]
    assert "Kunde" not in json.dumps(got.payload)
    ends = got.facts["of_all_periods"]
    assert ends["highest"] == {"value": "6 400 kr", "period": "oktober 2026"}
    assert ends["lowest"] == {"value": "5 500 kr", "in_number_of_periods": 22}


def test_an_unfinished_period_is_not_compared(shop):
    now = draft(shop, today=date(2026, 11, 12)).facts["now"][0]
    assert now["period"] == "oktober 2026" and "not_over" not in now and "change" in now["the_period_before"]
    now = draft(shop, today=date(2026, 11, 12), window="running").facts["now"][0]
    assert now["period"] == "november 2026" and now["not_over"] is True
    assert "change" not in now["the_period_before"]
    assert draft(shop, today=date(2026, 11, 12)).valid_until == "2026-12-01"
    # The last whole month is another one when the next is over.
    assert draft(shop).valid_until == "2027-01-01"
    assert draft(shop, today=date(2027, 3, 1)).valid_until is None and draft(shop, period="2026-10-01").valid_until is None


def test_the_texts_have_the_unit_the_page_has(shop):
    # Nobody has said what the number is in. The project's currency stands on the page, and it is an amount.
    assert draft(shop, unit=None).facts["now"][0]["value"] == "5 500"
    (shop[2] / "project.yml").write_text("name: shop\ncurrency: NOK\n")
    got = draft(shop, unit=None)
    assert (got.facts["now"][0]["value"], got.facts["now"][0]["kind"]) == ("5 500 kr", "money")
    metrics = shop[1]
    metrics["sales"] = replace(metrics["sales"], description="Number of sales")
    assert draft(shop, unit=None).facts["now"][0]["kind"] == "count"


def test_the_most_in_a_stretch_is_not_the_most_there_is(shop):
    # The question was about this year, and what was sold before is no part of the answer.
    every = draft(shop).facts["of_all_periods"]
    assert every["number_of_periods"] == 23 and "until" not in every
    conn, metrics, root = shop
    answer = {**answer_of(), "goal": "Salg per måned i 2026", "period": "2026-01-01"}
    got = explain.prepare(conn, answer, metrics, USER, question="Salg per måned i 2026", about={}, locale="nb",
                          project_dir=root, today=date(2026, 12, 25))
    told = got.facts["of_all_periods"]
    assert (told["number_of_periods"], told["since"], told["until"]) == (11, "januar 2026", "november 2026")


def test_a_share_that_moved_is_told_of_with_what_moved_it(shop):
    from havn.engine.ai import gate
    from havn.engine.semantic import parse_metric

    conn, metrics, root = shop
    conn.execute("CREATE TABLE gold.wages AS SELECT month, customer AS account, amount, 1000::DECIMAL(18, 2) AS sales FROM gold.sales")
    gate_columns = {"month": True, "account": True, "amount": True, "sales": True}
    gate.set_visibility(conn, "gold", "wages", gate_columns, "kari", project_dir=root)
    metrics["share"] = parse_metric({"name": "share", "model": "gold.wages", "measure": "100 * SUM(amount) / SUM(sales)",
                                     "time_dimension": "month", "dimensions": ["account"]}, root / "m.yml")
    behind = "SELECT * FROM gold.wages WHERE month = $period"
    answer = answer_of(spec={"metrics": ["share"], "dimensions": []}, models=["gold.wages"], unit="%", period="2026-11-01",
                       drill={"sql": behind, "params": ["period"], "aggregate": "ratio", "measure_column": "amount",
                              "denominator_column": "sales", "scale": 100})
    got = explain.prepare(conn, answer, metrics, USER, question="Hvor stor andel?", about={}, locale="nb",
                          project_dir=root, today=date(2026, 12, 25))
    assert got.facts["what_moved_it"]["groups"]
    assert any(f.about == "Kunde 5" and f.change for f in got.figures)


def test_an_average_is_no_part_of_a_whole(shop):
    from havn.engine.semantic import parse_metric

    conn, metrics, root = shop
    metrics["sales"] = parse_metric({"name": "sales", "model": "gold.sales", "measure": "AVG(amount)",
                                      "time_dimension": "month", "dimensions": ["customer"]}, root / "m.yml")
    got = draft(shop).facts
    assert got["now"][0]["value"] == "550 kr"
    assert "share_of_all" not in got["lines"][0] and "the_other_lines" not in got and "the_three_largest_together" not in got


def test_a_second_figure_in_percent_is_written_as_one(shop):
    from havn.engine.semantic import parse_metric

    conn, metrics, root = shop
    metrics["growth_percent"] = parse_metric({"name": "growth_percent", "model": "gold.sales", "measure": "MAX(amount) / 100",
                                               "time_dimension": "month", "dimensions": ["customer"]}, root / "m.yml")
    got = draft(shop, spec={"metrics": ["sales", "growth_percent"]}).facts
    assert got["now"][1]["value"] == "10 %" and got["lines"][0]["also"]["growth percent"].endswith(" %")


def test_nothing_is_written_when_the_figure_is_hidden(shop):
    from havn.engine.ai import gate

    conn, _, root = shop
    gate.set_visibility(conn, "gold", "sales", {"amount": False}, "kari", project_dir=root)
    assert draft(shop) is None


def test_a_name_somebody_asks_about_is_among_the_figures_wherever_it_stands():
    lines = {"split_by": "product", "order": "largest first", "number_of_lines": 20, "lines": [{"name": "Drill", "value": "9 kr"}],
             "lines_asked_for": [{"name": "Batteri", "value": "4 kr", "place": 13}], "last_lines": [{"name": "Lim", "value": "1 kr"}]}
    out = explain._List("", "nb")
    explain._lines(out, {**lines, "now": [{}]}, "sales", {"sales": "money"}, None)
    assert [(f.about, f.place) for f in out.out if f.about] == [
        ("Drill", "1 of 20, largest first"), ("Batteri", "13 of 20, largest first"), ("Lim", "20 of 20, largest first")]


def test_a_losing_streak_is_counted_by_the_server(shop):
    shop[0].execute("UPDATE gold.sales SET amount = -amount WHERE month >= DATE '2026-08-01'")
    assert draft(shop).facts["below_zero_in_a_row"] == {
        "number_of_periods": 4, "from": "august 2026", "to": "november 2026"}


def test_a_name_comes_back_only_from_what_the_reader_has(shop):
    conn, metrics, root = shop
    a = answer_of(period="2026-10-01")
    got = draft(shop, period="2026-10-01")
    first = got.facts["lines"][0]["name"]
    kept = got.write(Model({"sentences": [{"text": f"{first} kjøpte for 1 400 kr.", "figures": uses_of(got, first)}]}), Model(follows))
    assert "Kunde 5" not in json.dumps(kept)

    def shown(candidates, user=USER, locale="nb"):
        return explain.shown(conn, a, metrics, kept, user, project_dir=root, locale=locale, candidates=candidates)

    assert "Kunde 5 kjøpte for" in shown(["Kunde 1", "Kunde 5"])["text"]
    assert shown(["Kunde 1"]) is None
    assert shown(["Kunde 5"], locale="en") is None
    conn.execute("UPDATE gold.sales SET amount = amount + 1 WHERE month = DATE '2026-10-01'")
    assert not explain.fresh(conn, a, metrics, {**kept, "built_at": {"gold.sales": "an earlier build"}}, USER, project_dir=root)


def test_the_text_is_of_the_time_the_number_is_of(shop):
    """And it is not shown beside the number of another time, though nothing has been loaded since."""
    conn, metrics, root = shop
    plain = {"spec": {"dimensions": [], "grain": None, "order_by": []}}
    got = draft(shop, window="last_month", **plain)
    assert [(n["value"], n["period"]) for n in got.facts["now"]] == [("5 500 kr", "Forrige måned")]
    kept = got.write(Model(said("Det går som før.")), Model(follows))

    def fresh(text, window, today=date(2026, 12, 26)):
        return explain.fresh(conn, answer_of(window=window, **plain), metrics, text, USER, project_dir=root, today=today)

    assert fresh(kept, "last_month") and not fresh(kept, "this_year") and not fresh(kept, "last_month", date(2027, 1, 2))
    # One from before the time was kept was written of every date there is.
    old = {k: v for k, v in kept.items() if k != "dates"}
    assert not fresh(old, "last_month") and fresh({**old, "own": True}, "last_month")


def test_a_period_longer_ago_than_the_newest_ones_is_still_the_one_told_of(shop, monkeypatch):
    monkeypatch.setattr(facts, "READ_PERIODS", 3)
    assert draft(shop, period="2025-03-01").facts["now"][0]["period"] == "mars 2025"
    assert draft(shop, period="2023-03-01") is None, "there are no figures for it, and a text of another month is no answer"


def test_a_new_build_of_the_same_figures_keeps_the_text(shop):
    conn, metrics, root = shop
    kept = draft(shop).write(Model(said("Det går som før.")), Model(follows))
    again = {**kept, "built_at": {"gold.sales": "an earlier build"}}
    # What is worked out from the date of the day is part of it: the period had ended both times.
    def fresh():
        return explain.fresh(conn, answer_of(), metrics, again, USER, project_dir=root, today=date(2026, 12, 26))

    assert fresh()
    # Two customers that have changed places are other figures, though no number is new.
    conn.execute("UPDATE gold.sales SET customer = CASE customer WHEN 'Kunde 10' THEN 'Kunde 9' ELSE 'Kunde 10' END "
                 "WHERE customer IN ('Kunde 9', 'Kunde 10') AND month >= DATE '2026-11-01'")
    assert not fresh()


def test_a_text_is_kept_when_only_the_way_the_figures_are_told_is_new(shop):
    """A later version tells the model more, or rounds in another way. The figures are the same, and so is the text."""
    conn, metrics, root = shop
    kept = draft(shop).write(Model(said("Det går som før.")), Model(follows))
    was = json.loads(json.dumps(kept["from"]))
    dropped = next(k for k, v in was.items() if isinstance(v, list))
    del was[dropped]
    old = {**kept, "from": was, "digest": "of another version", "built_at": {"gold.sales": "an earlier build"}}

    def fresh(text):
        return explain.fresh(conn, answer_of(), metrics, text, USER, project_dir=root, today=date(2026, 12, 26))

    assert fresh(old)
    # The same facts with another digest are other names.
    assert not fresh({**old, "from": kept["from"]})
    # A name in the text is still the one it was, whatever stand-in it gets today.
    got = draft(shop)
    first = got.facts["lines"][0]["name"]
    named = got.write(Model({"sentences": [{"text": f"{first} er størst.", "figures": uses_of(got, first)}]}), Model(follows))
    assert named["names"]
    less = {k: v for k, v in json.loads(json.dumps(named["from"])).items() if k != dropped}
    named = {**named, "from": less, "digest": "of another version", "built_at": {"gold.sales": "an earlier build"}}
    assert fresh(named)
    conn.execute("UPDATE gold.sales SET customer = CASE customer WHEN 'Kunde 10' THEN 'Kunde 9' ELSE 'Kunde 10' END "
                 "WHERE customer IN ('Kunde 9', 'Kunde 10') AND month >= DATE '2026-11-01'")
    assert not fresh(named)
    conn.execute("UPDATE gold.sales SET amount = amount * 2")
    assert not fresh(old)


@pytest.mark.parametrize("was, now, same", [
    ("34,47 %", "34,5 %", True), ("34,5 %", "34,47 %", True), ("34,47 %", "34,6 %", False),
    ("1 234 567 kr", "1 234 567 kr", True), ("1 234 567 kr", "1 234 568 kr", False), ("1,234", "1,235", False),
    ("-5 kr", "5 kr", False), ("5 kr", "5 %", False), ("oktober 2026", "november 2026", False),
    ({"a": "1", "b": "2"}, {"a": "1", "c": "3"}, True), ({"a": "1"}, {"c": "1"}, False), (["1", "2"], ["1"], False),
])
def test_figures_are_the_same_when_they_round_to_each_other(was, now, same):
    assert explain._same_figures(was, now) is same


# ---------------------------------------------------------------------------
# Through the API
# ---------------------------------------------------------------------------

LARGEST = {"sentences": [{"text": "[customer_name 1] er størst.", "figures": ["f3"]}]}


def build(c, text="revenue per customer") -> dict:
    return step_to(c, ask_typed(c, text), "build", expect="result")


def save(c, body) -> str:
    step_to(c, body, "confirm", expect="question_done")
    return next((c.root / "simple" / "answers").glob("*.yml")).stem


@pytest.fixture
def client(project):  # noqa: F811
    with client_for(project) as c:
        c.root = project
        connect_sample(c)
        yield c


def test_a_text_is_written_with_the_answer_and_follows_it(client, provider):  # noqa: F811
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], explain_answer=[LARGEST])
    body = build(client)
    text = body["step"]["props"]["explanation"]
    top = max(body["step"]["props"]["table"]["rows"], key=lambda r: r[-1])[0]
    assert text["text"] == f"{top} er størst." and text["written_at"] and text["by"]
    sent = next(x for x in fake.calls if x["purpose"] == "explain_answer")["payload"]
    assert sent["question"] == "revenue per customer" and sent["figures"][2]["about"] == "[customer_name 1]"
    assert top not in json.dumps(sent)
    assert query("SELECT count(*) FROM _havn.ai_calls WHERE purpose = 'explain_answer' AND columns_sent LIKE '%amount%'") == [(1,)]

    slug = save(client, body)
    page = client.get(f"/api/simple/answers/{slug}?locale=en").json()
    assert page["explanation"]["text"] == text["text"] and page["can"]["explain"] is False
    # Another language has a text of its own.
    page = client.get(f"/api/simple/answers/{slug}?locale=nb").json()
    assert page["explanation"] is None and page["can"]["explain"] is True

    # Checking again keeps it. New figures do not, and it can be written again.
    client.post(f"/api/simple/answers/{slug}/check?locale=en")
    assert client.get(f"/api/simple/answers/{slug}?locale=en").json()["explanation"]
    query("UPDATE gold.wz_revenue_by_customer SET revenue = revenue + 1000")
    query("UPDATE _havn.model_state SET last_run_at = last_run_at + INTERVAL 1 HOUR WHERE model_path = 'gold.wz_revenue_by_customer'")
    page = client.get(f"/api/simple/answers/{slug}?locale=en").json()
    assert page["explanation"] is None and page["can"]["explain"] is True
    r = client.post("/api/wizard/sessions", json={"kind": "explain_answer", "locale": "en", "source": slug})
    assert r.status_code == 200, r.text
    assert r.json()["step"]["pending"]
    done = settle(client, r.json())
    assert done["step"]["state"] == "written" and done["step"]["props"]["tone"] == "success", done["step"]
    assert client.get(f"/api/simple/answers/{slug}?locale=en").json()["explanation"]
    assert {s["kind"] for s in client.get("/api/simple/home?locale=en").json()["open_sessions"]} <= {"new_question"}
    assert client.post("/api/wizard/sessions", json={"kind": "explain_answer", "locale": "en", "source": "nothing"}).status_code == 404
    assert client.post("/api/wizard/sessions", json={"kind": "explain_answer", "locale": "en"}).status_code == 404


def test_a_person_can_write_the_text_and_it_follows_the_same_figures(client, provider):  # noqa: F811
    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], explain_answer=[LARGEST])
    body = build(client)
    top = max(body["step"]["props"]["table"]["rows"], key=lambda r: r[-1])[0]
    slug = save(client, body)
    at = f"/api/simple/answers/{slug}?locale=en"
    assert client.patch(at, json={"text": f"{top} owes most, and has been called."}).status_code == 200
    page = client.get(at).json()["explanation"]
    assert page["text"] == f"{top} owes most, and has been called." and page["own"] is True
    # A name is kept as the model's is: someone who does not see it on the page does not read it in the text.
    kept = answers_file(client, slug)
    assert top not in json.dumps(kept["explanations"])
    client.post(f"/api/simple/answers/{slug}/check?locale=en")
    assert client.get(at).json()["explanation"]["own"]
    query("UPDATE _havn.model_state SET last_run_at = last_run_at + INTERVAL 1 HOUR WHERE model_path = 'gold.wz_revenue_by_customer'")
    assert client.get(at).json()["explanation"]["own"], "built again with the same figures"
    query("UPDATE gold.wz_revenue_by_customer SET revenue = revenue + 1000")
    query("UPDATE _havn.model_state SET last_run_at = last_run_at + INTERVAL 1 HOUR WHERE model_path = 'gold.wz_revenue_by_customer'")
    # What a person wrote is theirs. It stays when the numbers change, with a word about it.
    after = client.get(at).json()["explanation"]
    assert after["text"] == page["text"] and after["other_numbers"] is True
    # Nothing written is the page's own sentence.
    client.patch(at, json={"text": "Mine."})
    assert client.get(at).json()["explanation"]["text"] == "Mine."
    client.patch(at, json={"text": " "})
    assert client.get(at).json()["explanation"] is None


def answers_file(client, slug) -> dict:
    from havn.engine.wizard.saved import answers

    return answers.load_checks(client.root, slug)


def test_someone_a_policy_limits_gets_the_page_without_the_text(client, provider):  # noqa: F811
    """It was written from the whole, and would tell them of what they may not see."""
    from havn.engine import masking
    from havn.server.deps import get_shared_conn

    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], explain_answer=[LARGEST])
    at = f"/api/simple/answers/{save(client, build(client))}?locale=en"
    assert client.get(at).json()["explanation"]
    cur = get_shared_conn().cursor()
    masking.create_policy(cur, schema_name="bronze", table_name="acc_customer", column_name="customer_name",
                          method="redact", exempted_roles=[])
    cur.close()
    page = client.get(at).json()
    assert page["explanation"] is None and page["can"]["explain"] is False


def test_a_model_that_makes_up_a_number_leaves_the_answer_as_it_was(client, provider):  # noqa: F811
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()],
                                    explain_answer=[said("Revenue rose by 47%.")])
    body = build(client)
    assert body["step"]["props"]["explanation"] is None and body["step"]["props"]["headline"]["value"]
    assert fake.purposes().count("explain_answer") == 2 and "check_text" not in fake.purposes(), "there was nothing left to read"


def test_a_text_that_could_not_be_checked_is_not_shown(client, provider):  # noqa: F811
    def down(payload):
        raise ProviderError("no answer")

    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], explain_answer=[LARGEST], check_text=[down])
    body = build(client)
    assert body["step"]["props"]["explanation"] is None and body["step"]["props"]["headline"]["value"]
    page = client.get(f"/api/simple/answers/{save(client, body)}?locale=en").json()
    assert page["explanation"] is None and page["can"]["explain"] is True, "it can be asked for again"
    assert query("SELECT ok, columns_sent LIKE '%amount%' FROM _havn.ai_calls WHERE purpose = 'check_text'") == [(False, True)]


def shown_while_the_text_waits(client, provider) -> tuple[dict, threading.Event]:  # noqa: F811
    """The first page with a number, and what lets the text about it be written."""
    go = threading.Event()

    def slow(sent):
        assert go.wait(30)
        return LARGEST

    provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], explain_answer=[slow])
    body = ask_typed(client, "revenue per customer")
    at = f"/api/wizard/sessions/{body['session']['id']}"
    client.post(f"{at}/answer", json={"step_id": body["step"]["id"], "action": "build", "values": {}})
    for _ in range(600):
        body = client.get(at).json()
        if body["step"]["state"] == "result":
            break
        time.sleep(0.05)
    return body, go


def test_the_number_is_shown_before_the_text_and_the_text_comes_by_itself(client, provider):  # noqa: F811
    body, go = shown_while_the_text_waits(client, provider)
    props = body["step"]["props"]
    assert props["headline"]["value"] and props["writing"] and props["explanation"] is None
    go.set()
    jobs.wait(body["session"]["id"])
    after = client.get(f"/api/wizard/sessions/{body['session']['id']}").json()
    assert after["step"]["id"] == body["step"]["id"] and after["session"]["revision"] > body["session"]["revision"]
    assert after["step"]["props"]["explanation"]["text"] and not after["step"]["props"]["writing"]


def test_the_text_follows_an_answer_that_was_saved_meanwhile(client, provider):  # noqa: F811
    body, go = shown_while_the_text_waits(client, provider)
    at = f"/api/wizard/sessions/{body['session']['id']}"
    client.post(f"{at}/answer", json={"step_id": body["step"]["id"], "action": "confirm", "values": {}})
    jobs.thread_for(body["session"]["id"]).join(60)
    assert client.get(at).json()["step"]["state"] == "question_done"
    (saved,) = (client.root / "simple" / "answers").glob("*.yml")
    page = f"/api/simple/answers/{saved.stem}?locale=en"
    assert client.get(page).json()["explanation"] is None
    go.set()
    jobs.wait(body["session"]["id"])
    assert client.get(page).json()["explanation"]["text"]
    assert client.get(at).json()["step"]["state"] == "question_done"


@pytest.mark.parametrize("setting", ["share_results: false", "monthly_token_cap: 200"])
def test_no_result_leaves_when_it_may_not(project, provider, setting):  # noqa: F811
    path = project / "project.yml"
    path.write_text(path.read_text() + f"\nai:\n  wizard:\n    {setting}\n")
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[built_plan()], explain_answer=[LARGEST])
    with client_for(project) as c:
        c.root = project
        connect_sample(c)
        body = build(c)
        assert body["step"]["props"]["explanation"] is None
        assert "explain_answer" not in fake.purposes()
        page = c.get(f"/api/simple/answers/{save(c, body)}?locale=en").json()
        assert page["explanation"] is None and page["can"]["explain"] is False


def test_what_moved_a_margin_is_given_as_parts(client, provider):  # noqa: F811
    text = "The margin rose, mostly because of the lower wages."
    fake = provider["p"] = Scripted(route_question=[ROUTE_BUILD], build_plan=[margin_plan(comparison=WHY_OCTOBER)],
                                    explain_answer=[lambda sent: {"sentences": [{"text": text, "figures": [
                                        f["id"] for f in sent["figures"] if f["what"].startswith("how much of the change")]}]}])
    body = build(client, "why did the margin fall in October?")
    sent = next(x for x in fake.calls if x["purpose"] == "explain_answer")["payload"]
    made = [f for f in sent["figures"] if f["what"].startswith("how much of the change")]
    assert len(made) == 3 and all("direction" in f and f["period"] == "October 2026" for f in made)
    assert "takes a fall for granted" in sent["the_question_is_wrong_about"]
    assert body["step"]["props"]["explanation"]["text"] == text


def test_a_month_that_is_not_over_and_goes_beyond_the_highest_is_said(shop):
    """October is the highest on the page, and the figures of the months that are over do not say so."""
    got = draft(shop, today=date(2026, 10, 12), spec={"end": "2026-11-01"}, window="running")
    assert got.facts["now"][0]["not_over"] is True
    ends = [f for f in got.figures if ", the highest " in f.what]
    assert ends and all("not counting oktober 2026, which is higher" in f.what for f in ends)
    assert all("not counting" not in f.what for f in got.figures if ", the lowest " in f.what)
    best = Sentence(f"Det høyeste var {ends[0].value}.", [ends[0].id])
    assert any("oktober 2026, which is higher than that" in w for w in explain.plain_check(best, got.figures, "nb"))
    best.text = f"Av månedene som er over, var det høyeste {ends[0].value}."
    assert explain.plain_check(best, got.figures, "nb") == []


def test_the_highest_needs_no_more_words_when_nothing_is_higher(shop):
    assert not any("not counting" in f.what for f in draft(shop, today=date(2026, 12, 25)).figures if f.what.startswith("sales, the highest of all"))


def test_the_other_months_are_said_to_be_of_their_year_and_not_of_this_one():
    ends = {"year": 2026, "highest": {"value": "9 kr", "period": "april 2026"}, "lowest": {"value": "1 kr", "period": "juli 2026"}}
    given = {"now": [{"name": "Sold", "kind": "money", "value": "5 kr", "period": "desember 2026"}], "the_other_periods_this_year": ends}
    said = [f.what for f in explain.listed(given, {}, "nb")]
    assert "Sold, the highest of the other periods in 2026" in said and not any("this year" in x for x in said)

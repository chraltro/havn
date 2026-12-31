"""A reader of an English page sees the standard accounts in English, with the number and the Norwegian name in the table."""

from __future__ import annotations

import pytest
from test_dashboard_tiles import answer_file, c, made, ok, seen, shop  # noqa: F401 - the fixtures

from havn.engine import account_names as accounts
from havn.engine.wizard.saved import answers

GOODS, ADS, OWN = "4300 Innkjøp av varer for videresalg", "7320 Reklamekostnad", "7790 Julebordet"


def test_only_the_standard_names_are_translated():
    assert accounts.in_english(GOODS) == "Purchases of goods for resale"
    assert accounts.in_english("1920: bankinnskudd") == "Bank deposits"
    assert accounts.in_english(OWN) is None
    # "Transport" is an account only in a column about accounts, and "10 Lønn" is a department.
    assert accounts.in_english("Lønn") is None and accounts.in_english("10 Lønn", account=True) is None
    assert accounts.names(["Lønn", "Frakt"], "en", "account_name") == {"Lønn": "Wages"}
    assert accounts.names([GOODS], "nb") == {}


def test_two_accounts_with_one_name_can_be_told_apart():
    shown = accounts.names(["6540 Inventar", "1280 Inventar", "Furniture and fixtures"], "en")
    assert shown == {"6540 Inventar": "Furniture and fixtures (6540)", "1280 Inventar": "Furniture and fixtures (1280)"}


@pytest.mark.parametrize("said,english", [
    (f"Purchases on {GOODS} rose.", "Purchases on Purchases of goods for resale rose."),
    ("Account 1920 Bankinnskudd is the only one.", "Account 1920 Bank deposits is the only one."),
    ("5000 Lønn and 7320 Reklamekostnad rose.", "Wages and 7320 Advertising rose."),
    ("In 2026 Lønnsomhet was 5000 Lønnsomt.", "In 2026 Lønnsomhet was 5000 Lønnsomt."),
])
def test_accounts_in_a_sentence(said, english):
    assert accounts.in_text(said, "en") == english and accounts.in_text(said, "nb") == said


def test_a_colour_follows_the_account_into_the_other_language():
    assert accounts.colours_for({ADS: "#123456"}, ["Advertising"])["Advertising"] == "#123456"
    assert accounts.colours_for({"Advertising": "#123456"}, [ADS, GOODS]) == {"Advertising": "#123456", ADS: "#123456"}


@pytest.fixture
def costs(shop, c):  # noqa: F811
    from havn.server.deps import get_shared_conn

    project = shop["project"]
    get_shared_conn().cursor().execute(
        f"CREATE OR REPLACE TABLE gold.costs AS SELECT * FROM (VALUES ('{GOODS}', 300, DATE '2026-11-03'), ('{ADS}', 50, DATE '2026-11-04'), ('{OWN}', 20, DATE '2026-11-05')) t(account, n, day)")
    (project / "metrics" / "costs.yml").write_text(
        "metrics:\n  - {name: costs, model: gold.costs, measure: SUM(n), time_dimension: day, dimensions: [account]}\n")
    a = answer_file("costs", "Costs", {"metrics": ["costs"], "dimensions": ["account"]}, "gold.costs")
    answers._write(answers._path(project, "costs"), a)
    yield
    answers.delete_answer(project, "costs")
    (project / "metrics" / "costs.yml").unlink()


def test_an_answer_and_a_dashboard_in_english(c, costs):  # noqa: F811
    english = ok(c.get("/api/simple/answers/costs?locale=en", headers={"Accept-Language": "en"}))
    column = english["table"]["columns"][0]
    assert column["names"][GOODS] == f"Purchases of goods for resale ({GOODS})" and OWN not in column["names"]
    # The rows behind an account are found by the name in the data.
    assert english["table"]["rows"][0][0] == GOODS
    assert english["headline"]["top"]["label"] == "Purchases of goods for resale"
    norwegian = ok(c.get("/api/simple/answers/costs?locale=nb", headers={"Accept-Language": "nb"}))
    assert "names" not in norwegian["table"]["columns"][0] and norwegian["headline"]["top"]["label"] == GOODS
    board = made(c, "costs")
    tile = ok(c.get(f"/api/simple/dashboards/{board}?locale=en", headers={"Accept-Language": "en"}))["tiles"][0]
    drawn = [r[0] for r in (tile.get("picture") or {}).get("rows") or tile["bars"]]
    assert drawn == ["Purchases of goods for resale", "Advertising", OWN]


def test_a_line_of_a_statement_is_named_without_its_number():
    from havn.engine.dashboards import numbered

    lines = ["1 Salgsinntekt", "6 Annen driftskostnad", "7 Vårt eget"]
    assert numbered.names(lines, True, "en", "account_line") == dict(zip(lines, ["Sales revenue", "Other operating expenses", "Vårt eget"]))
    assert numbered.names(lines, True, "nb", "account_line")["1 Salgsinntekt"] == "Salgsinntekt"

"""What an answer opens with: the names where the question is who or which, the same in every place, and a reply to an objection."""

from __future__ import annotations

import os
from datetime import date
from decimal import Decimal

import duckdb
import pytest

from havn.engine.wizard import answers, openings, replying
from tests.test_simple_api import scaffold, serve

SETUP = """
CREATE SCHEMA gold;
CREATE TABLE gold.goods AS SELECT *, sales * 0.4 AS kept, sales * 0.6 AS shared FROM (VALUES
  ('Drill 18 V', 100, 90000.0), ('Sag', 10, 60000.0), ('Skruer', 5000, 45000.0), ('Hammer', 40, 30000.0),
  ('Lim', 80, 20000.0), ('Tape', 90, 10000.0), ('Kost', 9, 5000.0)) t(product, quantity, sales);
UPDATE gold.goods SET shared = 0.1 * sales WHERE product NOT IN ('Drill 18 V', 'Sag');
CREATE TABLE gold.debt AS SELECT * FROM (VALUES ('Al', 'late', 900.4), ('Al', 'due', 100.0), ('Bo', 'late', 500.0), ('Cy', 'due', 0.0)) t(customer, why, owed);
CREATE TABLE gold.days AS SELECT current_date - CAST(n AS INTEGER) AS day, CASE WHEN n = 1 THEN 13545.0 ELSE 38000.0 + n END AS amount FROM range(1, 100) t(n);
"""
METRICS = """
metrics:
  - {name: kept, model: gold.goods, measure: SUM(kept), dimensions: [product]}
  - {name: shared, model: gold.goods, measure: SUM(shared), dimensions: [product]}
  - {name: left_over, model: gold.goods, measure: SUM(kept - shared), dimensions: [product]}
  - {name: sold, model: gold.goods, measure: SUM(quantity), dimensions: [product]}
  - {name: sales, model: gold.days, measure: SUM(amount), time_dimension: day}
  - {name: owed, model: gold.debt, measure: SUM(owed), dimensions: [customer, why]}
"""


def made(slug: str, title: str, spec: dict, goal: str | None = None, model: str = "gold.goods", **more) -> dict:
    return {"slug": slug, "title": {"nb": title, "en": title}, "goal": goal or title, "spec": spec, "models": [model], "sources": [], "drill": {},
            "controls": [], "job": None, "created_at": "2026-12-01", "chart": {"type": "bar"}, **more}


DROP = {"saves": "kept", "carries": "shared", "about": None}
ANSWERS = [
    made("loss", "Varene dere taper penger på", {"metrics": ["left_over", "kept", "shared"], "dimensions": ["product"], "order_by": ["left_over asc"]},
         "hva taper vi penger på", drop=DROP, chart={"type": "table"}),
    made("owed", "Utestående per kunde", {"metrics": ["owed"], "dimensions": ["customer"], "order_by": ["owed desc"]}, "hvem skylder oss penger",
         "gold.debt", unit="kr"),
    made("each", "Fortjeneste per vare", {"metrics": ["kept"], "dimensions": ["product"], "filters": [{"dimension": "product", "op": "=", "value": "Drill 18 V"}]}, "hva tjener vi på drill", unit="kr"),
    made("sold", "Solgte varer", {"metrics": ["sold"], "dimensions": ["product"]}, "hvor mange varer har vi solgt"),
    made("days", "Salg per dag", {"metrics": ["sales"], "grain": "day"}, "hvordan gikk det i går", "gold.days", unit="kr", chart={"type": "line"}),
]


@pytest.fixture(scope="module")
def c(tmp_path_factory):
    base = tmp_path_factory.mktemp("opens")
    saved = os.environ.get("HAVN_REGISTRY_DIR")
    os.environ["HAVN_REGISTRY_DIR"] = str(base / "registry")
    project = scaffold(base / "proj")
    (project / "metrics" / "m.yml").write_text(METRICS)
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    conn.execute(SETUP)
    conn.close()
    for a in ANSWERS:
        answers._write(answers._path(project, a["slug"]), a)
    with serve(project, auth=False) as client:
        yield client
    if saved is None:
        os.environ.pop("HAVN_REGISTRY_DIR", None)
    else:
        os.environ["HAVN_REGISTRY_DIR"] = saved


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def plain(x):
    return x.replace("\u00a0", " ") if isinstance(x, str) else x


@pytest.mark.parametrize("asked, spec, form, wanted", [
    ("hvem skylder oss penger", {}, "bars", True),
    ("hvilke varer selger best", {}, "bars", True),
    ("hvor mye skylder kundene oss", {}, "bars", False),
    ("how much do the largest customers owe us", {}, "bars", False),
    ("de tre største kundene", {}, "table", True),
    ("salg per kunde", {}, "bars", False),
    ("hvem har kjøpt per måned", {"grain": "month", "order_by": ["month desc"]}, "bars", False),
    ("hvem kjøper mest", {"dimensions": []}, "figure", False),
])
def test_the_question_decides_whether_names_stand_first(asked, spec, form, wanted):
    answer = {"goal": asked, "spec": {"metrics": ["owed"], "dimensions": ["customer"], "order_by": ["owed desc"], **spec}}
    assert openings.is_list(answer, form) is wanted


@pytest.mark.parametrize("asked, wanted", [("hvilke 3 varer skal vi slutte med", 3), ("de tre største kundene", 3), ("topp 5 kunder", 5), ("which two products sell best", 2),
                                           ("hvem skylder oss penger", None)])
def test_as_many_as_were_asked_for(asked, wanted):
    assert openings.how_many({"goal": asked, "spec": {"metrics": ["owed"], "dimensions": ["customer"]}}) == wanted


def test_an_amount_is_whole_and_never_breaks():
    assert openings.amount(-101_482.38, "kr", "nb") == "\u2212101\u00a0482\u00a0kr"
    assert plain(openings.amount(9.5, "kr", "nb")) == "9,5 kr" and plain(openings.amount(1_250_000, "kr", "nb")) == "1 250 000 kr"
    assert plain(openings.amount(12.25, "dager", "nb")) == "12,25 dager"


def test_an_amount_is_in_what_the_page_has_its_amounts_in():
    assert openings.amount(2685254.4, "kr", "nb", "thousand").replace("\u00a0", " ") == "2 685 tusen kr"
    assert openings.amount(-2685254.4, "kr", "en", "million").replace("\u00a0", " ") == "\u22122.7 million kr"
    assert openings.amount(2685, "stk", "nb", "thousand").replace("\u00a0", " ") == "2 685 stk"


def test_when_is_told_by_the_day_only_for_a_short_time():
    assert openings.when({"grain": "month", "period": "2026-10-01"}, "nb") == "oktober 2026"
    assert openings.when({"grain": None, "held": [date(2024, 12, 31), date(2026, 12, 28)]}, "nb", date(2026, 12, 29)) == "siden desember 2024"
    grown = {"grain": None, "held": [date(2026, 6, 1), date(2026, 12, 1)], "held_before": [date(2025, 6, 1), date(2025, 12, 1)]}
    assert openings.when(grown, "nb", date(2026, 12, 29)) == "juni til november 2026 mot juni til november 2025"


def test_the_same_names_and_words_in_every_place(c):
    page = ok(c.get("/api/simple/answers/loss?locale=nb"))["headline"]["opening"]
    assert [r["label"] for r in page["rows"]] == ["Drill 18 V", "Sag"] and plain(page["rest"]) == "5 andre går i pluss."
    assert plain(page["rows"][0]["text"]) == "−18 000 kr"
    assert plain(page["said"]).startswith("Bør dere slutte med dem? Ikke nå. ")
    front = next(a for a in ok(c.get("/api/simple/home?locale=nb"))["answers"] if a["slug"] == "loss")["headline"]["opening"]
    board = ok(c.post("/api/simple/dashboards", json={"title": "Tavle"}))["id"]
    ok(c.post(f"/api/simple/dashboards/{board}/tiles", json={"answer": "loss"}))
    tile = ok(c.get(f"/api/simple/dashboards/{board}?locale=nb"))["tiles"][0]["opening"]
    for key in ("rows", "rest", "where", "first", "said", "why"):
        assert front[key] == page[key] == tile[key], key


def test_who_owes_is_one_line_a_name_with_the_rest_and_the_whole(c):
    got = ok(c.get("/api/simple/answers/owed?locale=nb"))["headline"]
    assert [(r["label"], plain(r["text"])) for r in got["opening"]["rows"]] == [("Al", "1 000 kr"), ("Bo", "500 kr")]
    assert got["lead"] is None


def test_a_number_by_the_day_is_of_the_last_day_on_every_page_and_said_against_a_usual_one(c):
    page = ok(c.get("/api/simple/answers/days?locale=nb"))["headline"]
    assert page["value"] == 13_545 and "mindre enn en vanlig" in page["than_usual"]
    board = ok(c.post("/api/simple/dashboards", json={"title": "Dager"}))["id"]
    ok(c.post(f"/api/simple/dashboards/{board}/tiles", json={"answer": "days"}))
    tile = ok(c.get(f"/api/simple/dashboards/{board}?locale=nb"))["tiles"][0]
    assert (tile["value"], tile["than_usual"]) == (page["value"], page["than_usual"])
    assert ok(c.get(f"/api/simple/dashboards/{board}?locale=nb&period=last12"))["tiles"][0]["value"] > 1_000_000, "a period somebody picks adds the days up"


def test_how_many_opens_with_the_number(c):
    assert ok(c.get("/api/simple/answers/sold?locale=nb"))["headline"]["opening"] is None


def test_the_number_asked_about_stands_right_after_the_name():
    answer = {"goal": "hvem selger mest", "spec": {"metrics": ["n", "owed"], "dimensions": ["customer"], "order_by": ["owed desc"]}}
    got = openings.asked_first(answer, {"columns": ["customer", "n", "owed"], "column_types": ["V", "I", "D"], "rows": [["Al", 1, 2.0]]})
    assert got["columns"] == ["customer", "owed", "n"] and got["rows"] == [["Al", 2.0, 1]] and got["column_types"] == ["V", "D", "I"]


# -- he argues ---------------------------------------------------------------


@pytest.mark.parametrize("text, wanted", [("det kan ikke stemme vi selger masse driller", True), ("hvorfor taper vi på sag", True), ("bør vi slutte med sag", True),
                                          ("vis per år i stedet", False), ("ta med frakt", False), ("show me only 2025", False)])
def test_a_doubt_gets_a_reply_and_a_wish_a_new_answer(text, wanted):
    assert replying.wants_a_reply(text) is wanted


def test_the_thing_is_known_by_the_word_he_uses():
    names = ["Drill 18 V", "Sag", "Vinkelsliper"]
    assert replying.named("vi selger masse driller", names) == ["Drill 18 V"] and replying.named("er sag så dårlig", names) == ["Sag"]
    assert replying.named("hva med bilen", names) == []


def says(c, slug: str, text: str):
    return ok(c.post(f"/api/simple/answers/{slug}/reply?locale=nb", json={"text": text}))["reply"]


def test_a_reply_is_about_what_he_named_with_the_numbers_of_the_answer(c):
    got = says(c, "loss", "det kan ikke stemme vi selger masse driller")
    assert got["first"] is None and got["lines"] and plain(got["lines"][0]).startswith("Drill 18 V") and "−18 000 kr" in plain(got["lines"][0])
    stop = says(c, "loss", "bør vi slutte med sag")
    assert stop["first"] == "Ikke nå." and any("Sag" in line for line in stop["lines"])
    assert says(c, "loss", "vis per år i stedet") is None and says(c, "owed", "stemmer det at bo skylder penger")["lines"]


def test_a_product_that_earns_here_and_loses_there_says_both(c):
    said = plain(ok(c.get("/api/simple/answers/each?locale=nb"))["answer"]["caveat"] or "")
    assert "Varene dere taper penger på" in said and "−18 000 kr" in said, said


def test_rows_that_are_not_numbers_are_left_out():
    answer = {"goal": "hvem", "spec": {"metrics": ["owed"], "dimensions": ["customer"], "order_by": ["owed desc"]}}
    got = openings.opening(answer, ["customer", "owed"], [["Al", None], ["Bo", Decimal("5")]], "nb", form="bars", unit="kr", at=None, by="owed", adds=True)
    assert [r["label"] for r in got["rows"]] == ["Bo"]

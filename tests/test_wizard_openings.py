"""What an answer opens with: the names where the question is who or which, the same in every place."""

from __future__ import annotations

import os
from datetime import date, timedelta
from decimal import Decimal

import duckdb
import pytest

from havn.engine.wizard.numbers import openings
from havn.engine.wizard.saved import answers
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
MONTH_NAMES = ("januar", "februar", "mars", "april", "mai", "juni", "juli", "august", "september", "oktober", "november", "desember")
LAST_MONTH = (date.today().replace(day=1) - timedelta(days=1)).replace(day=1)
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


#: What answers about losses were saved with once. It is not read any more.
DROP = {"saves": "kept", "carries": "shared", "about": None, "split": {"month": "m", "sales": "sales", "costs": None, "accounts": "5000-7999", "own": None}}
ANSWERS = [
    made("loss", "Varene dere taper penger på", {"metrics": ["left_over", "kept", "shared"], "dimensions": ["product"], "order_by": ["left_over asc"]},
         "hva taper vi penger på", drop=DROP, chart={"type": "table"}, opens="names", unit="kr"),
    made("owed", "Utestående per kunde", {"metrics": ["owed"], "dimensions": ["customer"], "order_by": ["owed desc"]}, "hvem skylder oss penger",
         "gold.debt", unit="kr", opens="names"),
    made("each", "Fortjeneste per vare", {"metrics": ["kept"], "dimensions": ["product"], "filters": [{"dimension": "product", "op": "=", "value": "Drill 18 V"}]}, "hva tjener vi på drill", unit="kr"),
    made("sold", "Solgte varer", {"metrics": ["sold"], "dimensions": ["product"]}, "hvor mange varer har vi solgt"),
    made("month", "Salg per dag", {"metrics": ["sales"], "grain": "day"}, f"salg per dag i {MONTH_NAMES[LAST_MONTH.month - 1]}",
         "gold.days", unit="kr", period=str(LAST_MONTH)),
    made("best", "Beste dag", {"metrics": ["sales"], "grain": "day", "order_by": ["sales desc"]},
         "hvilken dag solgte vi mest", "gold.days", unit="kr", opens="names"),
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


@pytest.mark.parametrize("more, spec, form, wanted", [
    ({"opens": "names"}, {}, "bars", True),
    ({"opens": "number"}, {}, "bars", False),
    ({"opens": "number"}, {"limit": 20}, "table", False),
    ({"opens": "names"}, {"grain": "month", "order_by": ["month desc"]}, "bars", False),
    ({"opens": "names"}, {"dimensions": []}, "figure", False),
    ({"opens": "names", "comparison": {"by": "customer"}}, {}, "bars", False),
    # Answers from before the plan said it: a list of so many names is one, whatever the question was.
    ({}, {"limit": 20}, "bars", True),
    ({"chart": {"top": 3}}, {}, "table", True),
    ({"goal": "hvem skylder oss penger"}, {}, "bars", False),
])
def test_the_plan_decides_whether_names_stand_first(more, spec, form, wanted):
    answer = {"spec": {"metrics": ["owed"], "dimensions": ["customer"], "order_by": ["owed desc"], **spec}, **more}
    assert openings.is_list(answer, form) is wanted


def test_as_many_as_were_asked_for():
    spec = {"metrics": ["owed"], "dimensions": ["customer"]}
    assert openings.how_many({"spec": spec, "chart": {"top": 3}}) == 3 and openings.how_many({"spec": {**spec, "limit": 2}}) == 2
    assert openings.how_many({"spec": {**spec, "limit": 5000}}) is None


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
    chosen = {"held": [date(2026, 11, 1), date(2026, 11, 30)], "chosen": True}
    assert openings.when(chosen, "nb", date(2026, 12, 29)) == "november 2026"
    assert openings.when({**chosen, "held": [date(2026, 11, 1), date(2026, 12, 31)]}, "nb", date(2026, 12, 29)) == "siden 1. november 2026"
    assert openings.when(grown, "nb", date(2026, 12, 29)) == "juni til november 2026 mot juni til november 2025"


CITIES = [["Kristiansand", 12], ["Stavanger", 9], ["Trondheim", 9], ["Drammen", 7], ["Tromsø", 6], ["Bergen", 6], ["Bodø", 4]]


@pytest.mark.parametrize(("title", "about"), [("Longest city names", "Letters in the name"), ("Letters in the name, by city", None)])
def test_a_list_says_what_its_numbers_are_unless_the_title_does(title, about):
    answer = {"title": {"en": "Which names are longest"}, "labels": {"en": {"length": "Letters in the name"}},
              "spec": {"metrics": ["length"], "dimensions": ["city"], "order_by": ["length desc"]}, "opens": "names"}
    found = openings.opening(answer, ["city", "length"], CITIES, "en", form="bars", unit=None, at="as of 29 December 2026", by="length", title=title)
    assert [r["text"] for r in found["rows"]][:1] == ["12"]
    assert found["about"] == about and found["rest"] == "2 others." and found["total"] is None
    summed = openings.opening(answer, ["city", "length"], CITIES, "en", form="bars", unit="kr", at=None, by="length", adds=True, title=title)
    assert plain(summed["total"]) == "All 7 together: 53 kr."
    assert "2 others" in summed["rest"] and "others" not in summed["total"]


def test_one_word_for_what_is_counted_stands_after_every_number_and_not_over_them():
    answer = {"title": {"en": "Where it goes wrong most"}, "labels": {"en": {"stops": "Breakdowns"}},
              "spec": {"metrics": ["stops"], "dimensions": ["city"], "order_by": ["stops desc"]}, "opens": "names"}
    found = openings.opening(answer, ["city", "stops"], CITIES, "en", form="bars", unit=None, at=None, by="stops", adds=True)
    assert found["about"] is None and found["rows"][0]["text"] == "12 breakdowns"
    assert plain(found["rest"]).endswith("53 breakdowns.") and plain(found["total"]) == "All 7 together: 53 breakdowns."


def test_the_same_names_and_words_in_every_place(c):
    page = ok(c.get("/api/simple/answers/loss?locale=nb"))["headline"]["opening"]
    assert [(r["label"], plain(r["text"])) for r in page["rows"]][:2] == [("Drill 18 V", "−18 000 kr"), ("Sag", "−12 000 kr")]
    assert len(page["rows"]) == 5 and set(page) == {"rows", "about", "rest", "total", "where"}
    front = next(a for a in ok(c.get("/api/simple/home?locale=nb"))["answers"] if a["slug"] == "loss")["headline"]["opening"]
    board = ok(c.post("/api/simple/dashboards", json={"title": "Tavle"}))["id"]
    ok(c.post(f"/api/simple/dashboards/{board}/tiles", json={"answer": "loss"}))
    tile = ok(c.get(f"/api/simple/dashboards/{board}?locale=nb"))["tiles"][0]["opening"]
    for key in ("rows", "about", "rest", "total", "where"):
        assert front[key] == page[key] == tile[key], key


def test_an_answer_saved_with_what_is_no_longer_read_opens_with_its_numbers(c):
    page = ok(c.get("/api/simple/answers/loss?locale=nb"))
    assert page["table"]["row_count"] == 7 and page["headline"]["value"] is not None
    assert ok(c.post("/api/simple/answers/loss/reply?locale=nb", json={"text": "hva må den koste"})) == {"reply": None, "time": None, "change": False}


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


def test_a_tile_per_day_in_a_month_is_of_the_whole_month(c):
    page = ok(c.get("/api/simple/answers/month?locale=nb"))["headline"]
    assert str(page["period"])[:10] == str(date.today().replace(day=1) - timedelta(days=1))
    board = ok(c.post("/api/simple/dashboards", json={"title": "En måned"}))["id"]
    ok(c.post(f"/api/simple/dashboards/{board}/tiles", json={"answer": "month"}))
    tile = ok(c.get(f"/api/simple/dashboards/{board}?locale=nb"))["tiles"][0]
    assert tile["value"] == sum(v for day, v in page["periods"] if str(day)[:7] == str(LAST_MONTH)[:7])


def test_how_many_opens_with_the_number(c):
    assert ok(c.get("/api/simple/answers/sold?locale=nb"))["headline"]["opening"] is None


def test_the_number_asked_about_stands_right_after_the_name():
    answer = {"opens": "names", "spec": {"metrics": ["n", "owed"], "dimensions": ["customer"], "order_by": ["owed desc"]}}
    got = openings.asked_first(answer, {"columns": ["customer", "n", "owed"], "column_types": ["V", "I", "D"], "rows": [["Al", 1, 2.0]]})
    assert got["columns"] == ["customer", "owed", "n"] and got["rows"] == [["Al", 2.0, 1]] and got["column_types"] == ["V", "D", "I"]


def test_rows_that_are_not_numbers_are_left_out():
    answer = {"opens": "names", "spec": {"metrics": ["owed"], "dimensions": ["customer"], "order_by": ["owed desc"]}}
    got = openings.opening(answer, ["customer", "owed"], [["Al", None], ["Bo", Decimal("5")]], "nb", form="bars", unit="kr", at=None, by="owed", adds=True)
    assert [r["label"] for r in got["rows"]] == ["Bo"]


def test_which_day_opens_with_that_day_and_no_change(c):
    page, days = (ok(c.get(f"/api/simple/answers/{slug}?locale=nb"))["headline"] for slug in ("best", "days"))
    best = max(days["periods"], key=lambda p: p[1])
    assert page["value"] == best[1] > days["value"] and page["period"] == best[0]
    assert page["previous"] is None


WEEKS = [date(2026, 12, 28) - timedelta(days=7 * i) for i in range(9)]
MONTHS = [date(2026, 12 - i, 1) for i in range(12)] + [date(2025, 12 - i, 1) for i in range(12)]


@pytest.mark.parametrize("goal, grain, more, wanted", [
    ("Hvilken måned solgte vi mest?", "month", {"opens": "names"}, date(2025, 3, 1)),
    ("Hvilken måned solgte vi minst?", "month", {"opens": "names", "low": True}, date(2026, 11, 1)),
    ("Which month of 2026 had the most?", "month", {"opens": "names", "period": "2026-01-01"}, date(2026, 12, 1)),
    ("Hvor mange timer jobbet vi per uke i desember?", "week", {"period": "2026-12-01"}, date(2026, 12, 21)),
    ("Hours by week in November", "week", {"period": "2026-11-01"}, date(2026, 11, 30) - timedelta(days=7)),
    ("Sales per month in Q3", "month", {"period": "2026-07-01"}, date(2026, 9, 1)),
    ("Salg per måned i 2025", "month", {"period": "2025-01-01"}, date(2025, 12, 1)),
    # One period that is named is the one the question is about, and so is the newest where none is.
    ("Salg i 2025 (Vis det måned for måned)", "month", {"period": "2025-12-01"}, date(2025, 12, 1)),
    ("Hva solgte vi for i mars?", "month", {"period": "2026-03-01", "title": {"nb": "Salg per måned"}}, None),
    ("Salg per måned", "month", {}, None),
])
def test_a_question_about_many_periods_opens_with_one_it_is_about(goal, grain, more, wanted):
    days = WEEKS if grain == "week" else MONTHS
    order = [f"n {'asc' if more.pop('low', None) else 'desc'}"]
    spec = {"metrics": ["n"], "dimensions": [], "grain": grain, "order_by": order if more.get("opens") else []}
    # The newest is not over: most so far of its year, and least of all where the question is the least.
    numbers = [50, 2, *range(10, 10 + len(days) - 2)]
    if grain == "month":
        numbers[MONTHS.index(date(2025, 3, 1))] = 99
    if order == ["n asc"]:
        numbers[0] = 1
    at = openings.of_many({"goal": goal, "spec": spec, **more}, days, numbers, 1)
    assert (None if at is None else days[at]) == wanted


def test_the_weeks_of_a_month_are_those_with_their_thursday_in_it():
    answer = {"goal": "Timer per uke i desember", "period": "2026-12-01",
              "spec": {"metrics": ["n"], "dimensions": [], "grain": "week", "order_by": []}}
    weeks = openings.whole_steps(answer, *openings.stretch(answer))
    assert weeks == (date(2026, 11, 30), date(2027, 1, 4))


def test_a_stretch_without_figures_has_no_period_to_open_with():
    spec = {"metrics": ["n"], "dimensions": [], "grain": "month", "order_by": []}
    assert openings.of_many({"goal": "Salg per måned i 2020", "spec": spec, "period": "2020-01-01"}, MONTHS, [1] * 24, 1) is None


def test_an_average_has_one_decimal_and_a_list_has_the_same_for_all():
    from havn.engine.wizard.numbers.openings import amount

    late = [40.333333333333336, 31.8125, 4.2]
    assert [amount(v, "dager", "nb", None, late) for v in late] == ["40,3\xa0dager", "31,8\xa0dager", "4,2\xa0dager"]
    # What somebody wrote down is not rounded, and an amount goes by its own rule.
    assert amount(47.25, "timer", "nb", None, [47.25, 7.5]) == "47,25\xa0timer"
    assert amount(765912.5, "kr", "nb", None, [765912.5, 3]) == "765\xa0913\xa0kr"


def test_the_lines_of_an_income_statement_have_english_names_and_no_sorting_number():
    from havn.engine.wizard.flows.question.result import table_payload
    from havn.server.routes.simple.home import _preview

    got = {"columns": ["account_line", "result"], "column_types": ["VARCHAR", "DOUBLE"], "row_count": 2, "truncated": False,
           "rows": [["1 Salgsinntekt", 5.0], ["3 Varekostnad", -2.0]]}
    column = table_payload(got, None, ["account_line"], "en")["columns"][0]
    assert column["names"] == {"1 Salgsinntekt": "Sales revenue", "3 Varekostnad": "Cost of goods sold"}
    card = _preview(got, {"numbered": ["account_line"]}, "nb")
    assert card["names"] == {"1 Salgsinntekt": "Salgsinntekt", "3 Varekostnad": "Varekostnad"}
    assert card["rows"][0][0] == "1 Salgsinntekt"
    assert _preview({**got, "masked": ["account_line"]}, {"numbered": ["account_line"]}, "nb")["names"] == {}

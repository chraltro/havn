"""An answer to a question that names no time is about this year, and can be shown for another time without being worked out again."""

from __future__ import annotations

from datetime import date

import duckdb
import pytest

from havn.engine.semantic import MetricDef
from havn.engine.wizard.numbers import shown_period
from havn.engine.wizard.saved import answers

USER = {"username": "a", "role": "admin"}
METRICS = {"sold": MetricDef(name="sold", model="gold.sale", measure="SUM(amount)", dimensions=["product"], time_dimension="sold_on"),
           "pieces": MetricDef(name="pieces", model="gold.sale", measure="SUM(pieces)", dimensions=["product"], time_dimension="sold_on")}
ANSWER = {
    "slug": "best", "title": {"nb": "Varene dere selger mest av"}, "window": "now", "models": ["gold.sale"],
    "spec": {"metrics": ["sold", "pieces"], "dimensions": ["product"], "order_by": ["sold desc"]},
    "drill": {"sql": "SELECT s.sold_on AS order_date, s.product, s.amount FROM gold.sale AS s WHERE s.product IS NOT DISTINCT FROM $product",
              "params": ["product"], "measure_column": "amount", "aggregate": "sum",
              "also": [{"metric": "pieces", "measure_column": "pieces", "aggregate": "sum",
                        "sql": "WITH a AS (SELECT * FROM gold.sale) SELECT a.sold_on, a.pieces FROM a WHERE a.product IS NOT DISTINCT FROM $product"}]},
}


@pytest.fixture
def db():
    conn = duckdb.connect()
    conn.execute("""CREATE SCHEMA gold; CREATE TABLE gold.sale AS SELECT * FROM (VALUES
        ('Saw', DATE '2024-12-10', 1000, 10), ('Saw', DATE '2025-06-01', 300, 3), ('Drill', DATE '2025-12-31', 400, 1),
        ('Drill', DATE '2026-01-01', 70, 2), ('Saw', DATE '2026-11-05', 50, 5)) t(product, sold_on, amount, pieces)""")
    return conn


def shown(db, today: date, chosen: str | None = None) -> tuple[dict, list]:
    a = shown_period.put_on(db, ANSWER, METRICS, USER, "nb", today=today, chosen=chosen)
    rows = [tuple(r) for r in answers.read_rows(db, answers.answer_sql(a, METRICS), USER)["rows"]]
    for product, sold, pieces in rows:
        # The rows behind each number are of the same dates as the number.
        for drill, total in ((a["drill"], sold), (a["drill"]["also"][0], pieces)):
            got = answers.read_rows(db, drill["sql"], USER, params={"product": product})
            assert sum(r[got["columns"].index(drill["measure_column"])] for r in got["rows"]) == total
    return a["over"], rows


def test_no_time_named_is_this_year_and_another_is_one_press_away(db):
    over, rows = shown(db, date(2026, 12, 29))
    assert (over["id"], over["label"], rows) == ("this_year", "I år", [("Drill", 70, 2), ("Saw", 50, 5)])
    assert [c["label"] for c in over["choices"]] == ["I år", "Siste 12 måneder og denne", "I fjor", "Alt siden desember 2024"]
    over, rows = shown(db, date(2026, 12, 29), "last_year")
    assert (over["label"], rows) == ("I fjor", [("Drill", 400, 1), ("Saw", 300, 3)])
    assert shown(db, date(2026, 12, 29), "all")[1] == [("Saw", 1350, 18), ("Drill", 470, 3)]


def test_the_first_months_of_a_year_are_read_with_the_twelve_before(db):
    db.execute("INSERT INTO gold.sale VALUES ('Saw', '2027-02-02', 5, 1)")
    over, rows = shown(db, date(2027, 2, 3))
    assert over["id"] == "last12_now" and rows == [("Saw", 55, 6)]
    assert shown(db, date(2027, 4, 3))[0]["id"] == "this_year"


def test_data_that_ends_in_an_earlier_year_is_told_of_with_that_year(db):
    over, rows = shown(db, date(2029, 5, 1))
    assert (over["label"], rows) == ("2026", [("Drill", 70, 2), ("Saw", 50, 5)])
    assert "2025" in [c["label"] for c in over["choices"]]


def test_an_answer_without_a_window_is_left_as_it_is(db):
    old = {k: v for k, v in ANSWER.items() if k != "window"}
    assert shown_period.put_on(db, old, METRICS, USER, "nb") is old
    per_month = {**ANSWER, "spec": {**ANSWER["spec"], "grain": "month"}}
    assert shown_period.put_on(db, per_month, METRICS, USER, "nb") is per_month


def test_per_month_this_year_is_a_choice_and_no_table_of_its_own(db):
    per_month = {**ANSWER, "window": "this_year", "spec": {**ANSWER["spec"], "grain": "month", "dimensions": []},
                 "drill": {**ANSWER["drill"], "sql": "SELECT product, amount FROM gold.sale WHERE date_trunc('month', sold_on) = $period", "params": ["period"], "also": []}}
    a = shown_period.put_on(db, per_month, METRICS, USER, "nb", today=date(2026, 12, 29))
    assert (a["over"]["label"], a["spec"]["start"]) == ("I år", "2026-01-01")
    assert [str(r[0])[:7] for r in answers.read_rows(db, answers.answer_sql(a, METRICS), USER)["rows"]] == ["2026-01", "2026-11"]
    assert a["drill"] == per_month["drill"], "the rows behind a month are those of the month"
    before = shown_period.put_on(db, per_month, METRICS, USER, "nb", today=date(2026, 12, 29), chosen="last_year")
    assert sorted(str(r[0])[:7] for r in answers.read_rows(db, answers.answer_sql(before, METRICS), USER)["rows"]) == ["2025-06", "2025-12"]


@pytest.mark.parametrize("today, last, window, period", [
    (date(2026, 12, 29), date(2026, 12, 27), "this_year", "this_year"), (date(2028, 5, 1), date(2026, 12, 27), "this_year", "2026"),
    (date(2028, 5, 1), date(2026, 12, 27), "last_year", "2025"), (date(2027, 1, 2), date(2026, 12, 27), "this_year", None),
    (date(2027, 1, 2), date(2026, 12, 27), "last_year", "last_year"), (date(2026, 12, 29), date(2026, 12, 27), "now", None),
])
def test_the_time_of_a_card_with_months(today, last, window, period):
    assert shown_period.of_steps({"window": window, "spec": {"grain": "month"}}, today, last) == period
    assert shown_period.of_steps({"window": window, "spec": {}}, today, last) is None


def plan(window=None, drill: str = "SELECT order_date, amount FROM silver.sale", model: str = "SELECT * FROM bronze.sale", **answer) -> dict:
    return {"files": [{"path": "transform/gold/sale.sql", "content": model}], "drill": {"sql": drill, "params": []},
            "answer": {"spec": {"metrics": ["sold"], "grain": None}, "window": window, **answer}}


@pytest.mark.parametrize("today, first", [((2026, 12, 29), (2026, 1, 1)), ((2027, 3, 31), (2026, 3, 1)), ((2027, 4, 1), (2027, 1, 1)), ((2027, 1, 1), (2026, 1, 1))])
def test_the_time_nobody_named(today, first):
    assert shown_period.since(date(*today)) == date(*first)


@pytest.mark.parametrize("given, kept", [
    (plan("now"), "now"),
    (plan("all"), "all"),
    (plan("last_year"), "last_year"),
    # What is owed stands as it is now.
    (plan(None), None),
    (plan("now", balance=True), None),
    (plan("this_year", spec={"metrics": ["sold"], "grain": "month"}), "this_year"),
    (plan("this_year", balance=True, spec={"metrics": ["sold"], "grain": "month"}), "this_year"),
    (plan("now", spec={"metrics": ["sold"], "grain": "month"}), None),
    # The one that is running stands first, and no dates are put on it.
    (plan("running", spec={"metrics": ["sold"], "grain": "month"}), "running"),
])
def test_the_time_a_plan_gets(given, kept):
    assert shown_period.settled(given)["answer"].get("window") == kept


@pytest.mark.parametrize("given, about", [
    (plan("now", model="SELECT * FROM bronze.sale WHERE year(order_date) = 2026"), "gold.sale picks its own dates"),
    (plan("now", model="SELECT * FROM bronze.sale WHERE year(order_date) = (SELECT year(MAX(order_date)) FROM bronze.sale)"), "gold.sale picks its own dates"),
    (plan("now", drill="SELECT product, amount FROM silver.sale"), "drill.sql has no column with the date"),
])
def test_a_plan_that_cannot_be_read_over_a_time_is_sent_back(given, about):
    assert about in shown_period.problems(given)[0]
    assert "window" not in shown_period.settled(given)["answer"]
    assert shown_period.problems(plan("now")) == []


def named(db, window: str, today: date) -> tuple[dict, list]:
    a = shown_period.put_on(db, {**ANSWER, "window": window}, METRICS, USER, "nb", today=today)
    return a["over"], [tuple(r)[:2] for r in answers.read_rows(db, answers.answer_sql(a, METRICS), USER)["rows"]]


def test_a_day_or_a_week_that_is_named_is_the_time_of_the_number(db):
    over, rows = named(db, "yesterday", date(2026, 11, 6))
    assert over["label"] == "I går, 5. november 2026" and rows == [("Saw", 50)] and "nothing" not in over
    # 5 November is a Thursday.
    over, rows = named(db, "last_week", date(2026, 11, 10))
    assert over["label"] == "Forrige uke, 2. november 2026 til 8. november 2026" and rows == [("Saw", 50)]


def test_a_time_with_nothing_in_it_is_never_quietly_another(db):
    over, rows = named(db, "last_week", date(2026, 12, 29))
    assert over["id"] == "last_week" and rows == [] and over["nothing"] == "Ingen tall for denne tiden. De nyeste er fra 5. november 2026."
    over, rows = named(db, "last_month", date(2026, 11, 20))
    assert over["id"] == "last_month" and rows == [] and over["nothing"] == "Ingen tall for denne tiden."
    # Yesterday is not loaded yet: the newest day stands under its own date.
    over, rows = named(db, "yesterday", date(2026, 11, 7))
    assert rows == [("Saw", 50)]
    assert (over["label"], over["nothing"]) == ("Siste dag med tall, 5. november 2026", "Ingen tall for i går, 6. november 2026.")


@pytest.mark.parametrize("given, about", [
    (plan("yesteryear"), 'answer.window is "yesteryear"'), (plan("running"), 'answer.window is "running"'),
    (plan("yesterday", "SELECT amount FROM silver.sale"), "has no column with the date"),
    (plan("this_year", drill="SELECT a FROM s", spec={"metrics": ["sold"], "grain": "month"}), "has no column with the date"),
])
def test_a_time_the_question_names_is_put_right_and_not_dropped(given, about):
    assert any(about in p for p in shown_period.problems(given))
    assert shown_period.settled(given)["answer"]["window"] == given["answer"]["window"] and shown_period.named(given["answer"])


def test_dates_of_their_own_need_no_window():
    given = plan("yesteryear", spec={"grain": None, "start": "2026-10-15", "end": "2026-10-16"})
    assert shown_period.problems(given) == [] and "window" not in shown_period.settled(given)["answer"]

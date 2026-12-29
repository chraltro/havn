"""An answer to a question that names no time is about this year, and can be shown for another time without being worked out again."""

from __future__ import annotations

from datetime import date

import duckdb
import pytest

from havn.engine.semantic import MetricDef
from havn.engine.wizard import answers, within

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
    a = within.put_on(db, ANSWER, METRICS, USER, "nb", today=today, chosen=chosen)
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
    assert within.put_on(db, old, METRICS, USER, "nb") is old
    per_month = {**ANSWER, "spec": {**ANSWER["spec"], "grain": "month"}}
    assert within.put_on(db, per_month, METRICS, USER, "nb") is per_month


def plan(window=None, drill: str = "SELECT order_date, amount FROM silver.sale", model: str = "SELECT * FROM bronze.sale", **answer) -> dict:
    return {"files": [{"path": "transform/gold/sale.sql", "content": model}], "drill": {"sql": drill, "params": []},
            "answer": {"spec": {"metrics": ["sold"], "grain": None}, "window": window, **answer}}


@pytest.mark.parametrize("given, said, kept", [
    (plan("now"), "hva selger vi mest av", "now"),
    # Everything since the start is what somebody asks for in words.
    (plan("all"), "hva selger vi mest av", "now"),
    (plan("all"), "hva har vi solgt mest av siden starten", "all"),
    (plan("last_year"), "hva solgte vi mest av i fjor", "last_year"),
    # What is owed stands as it is now, and a loss is always of a time.
    (plan(None), "hvem skylder oss penger", None),
    (plan(None, drop={"saves": "sold"}), "hva taper vi penger på", "now"),
    (plan("now", balance=True), "hva er på lager", None),
])
def test_the_time_a_plan_gets(given, said, kept):
    assert within.settled(given, [said])["answer"].get("window") == kept


@pytest.mark.parametrize("given, about", [
    (plan("now", model="SELECT * FROM bronze.sale WHERE year(order_date) = 2026"), "gold.sale picks its own dates"),
    (plan("now", model="SELECT * FROM bronze.sale WHERE year(order_date) = (SELECT year(MAX(order_date)) FROM bronze.sale)"), "gold.sale picks its own dates"),
    (plan("now", drill="SELECT product, amount FROM silver.sale"), "drill.sql has no column with the date"),
])
def test_a_plan_that_cannot_be_read_over_a_time_is_sent_back(given, about):
    assert about in within.problems(given)[0]
    assert "window" not in within.settled(given, ["hva selger vi mest av"])["answer"]
    assert within.problems(plan("now")) == []


@pytest.mark.parametrize("text, time", [
    ("bare i år", "this_year"), ("og i fjor da?", "last_year"), ("Hva med siste 12 måneder", "last12_now"), ("alt", "all"), ("only last year", "last_year"),
    ("hva med batteri i fjor", None), ("hvorfor tapte vi mer i fjor", None),
])
def test_words_that_are_only_another_time(text, time):
    assert within.said_in(text) == time

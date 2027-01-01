"""Periods the data has only a part of: found from the dates in the source, named on the page, never compared with."""

from __future__ import annotations

import datetime as dt

import duckdb
import pytest

from havn.engine.dashboards.figure import figure_of_tile
from havn.engine.dashboards.reader import Reader
from havn.engine.dashboards.windows import resolve
from havn.engine.semantic import MetricDef
from havn.engine.wizard.numbers import coverage
from havn.engine.wizard.saved import answers

D = dt.date
USER = {"username": "kari", "role": "admin", "attributes": {}, "simple_view": True}
#: Weekdays from 2 December 2024 to 30 November 2026, a row a day, kept per quarter with the year before beside it.
SETUP = """
CREATE SCHEMA landing; CREATE SCHEMA gold;
CREATE TABLE landing.invoice AS SELECT CAST(d AS DATE) AS invoice_date, 100.0 + month(d) AS amount, 'Al' AS customer
FROM range(DATE '2024-12-02', DATE '2026-12-01', INTERVAL 1 DAY) t(d) WHERE isodow(d) < 6;
CREATE TABLE landing.budsjett AS SELECT CAST(d AS DATE) AS maned, 9.0 AS amount
FROM range(DATE '2026-01-01', DATE '2027-01-01', INTERVAL 1 MONTH) t(d);
CREATE VIEW gold.per_quarter AS
WITH q AS (SELECT date_trunc('quarter', invoice_date) AS quarter, SUM(amount) AS amount FROM landing.invoice GROUP BY 1)
SELECT q.quarter, q.amount, coalesce(b.amount, 0) AS amount_then, 100.0 * (q.amount / b.amount - 1) AS growth
FROM q LEFT JOIN q AS b ON b.quarter = q.quarter - INTERVAL 1 YEAR;
CREATE VIEW gold.per_month AS SELECT date_trunc('month', invoice_date) AS month, SUM(amount) AS amount FROM landing.invoice GROUP BY 1;
CREATE VIEW gold.both AS SELECT date_trunc('month', invoice_date) AS month, amount FROM landing.invoice
UNION ALL SELECT maned, amount FROM landing.budsjett;
"""


def metric(name: str, model: str, measure: str, time: str) -> MetricDef:
    return MetricDef(name=name, model=model, measure=measure, dimensions=[], time_dimension=time)


METRICS = {m.name: m for m in (
    metric("sold", "gold.per_quarter", "SUM(amount)", "quarter"),
    metric("sold_then", "gold.per_quarter", "SUM(amount_then)", "quarter"),
    metric("growth", "gold.per_quarter", "SUM(growth)", "quarter"),
    metric("monthly", "gold.per_month", "SUM(amount)", "month"),
    metric("both", "gold.both", "SUM(amount)", "month"),
    metric("planned", "landing.budsjett", "SUM(amount)", "maned"),
)}


@pytest.fixture
def conn():
    c = duckdb.connect()
    c.execute(SETUP)
    yield c
    c.close()


def answer(*metrics: str, grain: str, chart: str = "column") -> dict:
    return {"slug": "a", "title": {"en": "Sold"}, "chart": {"type": chart},
            "spec": {"metrics": list(metrics), "dimensions": [], "grain": grain}}


def of(conn, name: str) -> coverage.Coverage | None:
    return coverage.of(conn, METRICS[name], USER, None)


def test_the_dates_are_those_of_the_source_and_not_of_the_rows_per_quarter(conn):
    cover = of(conn, "sold")
    assert (cover.first, cover.last, cover.quiet, cover.monthly) == (D(2024, 12, 2), D(2026, 11, 30), 3, False)
    # A weekend at either end of a month is no hole in it, but two months of a quarter are.
    assert cover.whole(D(2024, 12, 1), D(2025, 1, 1)) and cover.whole(D(2026, 11, 1), D(2026, 12, 1))
    assert not cover.from_start(D(2024, 10, 1)) and not cover.to_end(D(2027, 1, 1))


def test_a_budget_does_not_make_the_data_reach_further(conn):
    assert of(conn, "both").last == D(2026, 11, 30)
    alone = of(conn, "planned")
    assert (alone.first, alone.last, alone.monthly) == (D(2026, 1, 1), D(2026, 12, 1), True)
    assert alone.whole(D(2026, 1, 1), D(2027, 1, 1))


class InDecember(dt.date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 15)


def test_an_answer_names_what_is_not_whole_and_compares_with_nothing_before_it(conn, monkeypatch):
    # The quarter the data ends in is still running. Once it is over, it is named as well.
    monkeypatch.setattr(answers, "date", InDecember)
    a = answer("sold", "sold_then", "growth", grain="quarter")
    got = answers.read_rows(conn, answers.answer_sql(a, METRICS), USER)
    head = answers.headline(conn, a, METRICS, USER, got, "nb")
    assert head["covers"] == (
        "De første tallene er fra 2. desember 2024. Derfor er bare en del av 4. kvartal 2024 med. "
        "Til og med 4. kvartal 2025 er tallene ikke sammenlignet med en tidligere periode, fordi dataene ikke dekker hele den.")
    rows = {str(r[0])[:10]: r[1:] for r in got["rows"]}
    assert rows["2025-10-01"][0] and rows["2025-10-01"][1:] == [None, None]
    # Nothing at all the year before is not a year of nothing.
    assert rows["2025-01-01"][1:] == [None, None]
    assert None not in rows["2026-01-01"]
    drawn = {str(r[0]): r[1:] for r in head["picture"]["rows"]}
    assert drawn["2025-10-01"][1] is None and drawn["2026-07-01"][1] is not None
    # Two months of a quarter are not held against three, and one that is running is not what the answer is about.
    assert (head["previous"] is None) == (str(head["period"])[:10] == "2026-10-01")


def test_a_month_that_is_whole_is_compared_and_nothing_is_said(conn):
    a = answer("monthly", grain="month")
    got = answers.read_rows(conn, answers.answer_sql(a, METRICS), USER)
    head = answers.headline(conn, a, METRICS, USER, got, "en")
    assert head["covers"] is None and head["previous"]


def test_an_answer_leads_with_the_last_month_that_has_the_number(conn):
    """Sales against a budget that stops in April: the sales go on, and the difference does not."""
    conn.execute("CREATE VIEW gold.against AS SELECT month, CASE WHEN month < DATE '2026-05-01' THEN amount - 1 END AS ahead, amount FROM gold.per_month")
    metrics = {n: metric(n, "gold.against", f"SUM({n})", "month") for n in ("ahead", "amount")}
    a = answer("ahead", "amount", grain="month")
    got = answers.read_rows(conn, answers.answer_sql(a, metrics), USER)
    head = answers.headline(conn, a, metrics, USER, got, "en")
    assert (str(head["period"])[:10], str(head["previous_period"])[:10]) == ("2026-04-01", "2026-03-01")
    assert head["value"] is not None and head["previous"] is not None
    # A month the question named is not another one, whatever it has.
    head = answers.headline(conn, {**a, "period": "2026-10-01"}, metrics, USER, got, "en")
    assert (str(head["period"])[:10], head["value"]) == ("2026-10-01", None)


@pytest.mark.parametrize("metrics,grain,period,step,change,says", [
    (["sold"], "quarter", "last_year", None, False, None),
    (["sold"], "quarter", "all", None, False, "en del av 4. kvartal 2024 med"),
    (["monthly"], "month", "this_year", None, True, None),
    # As many months of the year before: that is whole.
    (["monthly"], "month", "all", "year", True, "en del av 2024 med"),
    (["monthly"], "month", "last_year", "year", False, "2024"),
])
def test_a_tile_does_the_same(conn, metrics, grain, period, step, change, says):
    a = answer(*metrics, grain=grain)
    reader = Reader(conn, a, METRICS, USER, locale="nb", cover=of(conn, metrics[0]))
    window = resolve(period, D(2026, 12, 10), D(2026, 11, 30))
    out = figure_of_tile(reader, "column", reader.series(grain), window, None, "nb", step, D(2026, 12, 10))
    assert bool(out.get("change")) is change, out.get("change")
    assert (says in out["covers"]) if says else out["covers"] is None, out["covers"]
    # The one that is still running is said beside its figure and under its chart, and not once more here.
    if period == "all":
        assert D(2026, 12, 1) == out["unfinished"]["until"] or D(2026, 11, 30) == out["unfinished"]["day"]


def test_a_number_beside_another_is_only_the_year_before_when_the_data_says_so(conn):
    conn.execute("CREATE VIEW gold.cost AS SELECT quarter, amount, amount / 3 AS amount_then, 0 AS growth FROM gold.per_quarter")
    metrics = {**METRICS, "cost": metric("cost", "gold.cost", "SUM(amount_then)", "quarter"),
               "income": metric("income", "gold.cost", "SUM(amount)", "quarter")}
    reader = Reader(conn, answer("income", "cost", grain="quarter"), metrics, USER)
    assert coverage.held_back(reader, of(conn, "sold"), "quarter", ["income", "cost"]) == {}


def test_who_may_not_see_the_dates_still_gets_the_numbers(conn, monkeypatch):
    monkeypatch.setattr(coverage, "dated_columns", lambda *a: 1 / 0)
    a = answer("sold", grain="quarter")
    got = answers.read_rows(conn, answers.answer_sql(a, METRICS), USER)
    head = answers.headline(conn, a, METRICS, USER, got, "en")
    assert head["value"] and head["covers"] is None


@pytest.mark.parametrize("metric,period,today,day", [
    ("monthly", "2026-11", D(2026, 11, 20), D(2026, 11, 20)),
    ("monthly", "2026-11", D(2026, 12, 10), None),
    ("monthly", "this_year", D(2026, 11, 20), D(2026, 11, 20)),
])
def test_a_figure_of_a_period_that_is_not_over_says_up_to_which_day(conn, metric, period, today, day):
    reader = Reader(conn, answer(metric, grain="month"), METRICS, USER, locale="nb", cover=of(conn, metric))
    out = figure_of_tile(reader, "figure", reader.series("month"), resolve(period, today, D(2026, 11, 30)), None, "nb", None, today)
    assert (out["so_far"] or {}).get("day") == day


def test_months_without_days_are_said_not_to_be_over():
    monthly = coverage.Coverage(D(2026, 1, 1), D(2026, 12, 1), 31, True)
    assert coverage.so_far(monthly, D(2026, 12, 1), D(2027, 1, 1), D(2026, 12, 28)) == {"day": None}
    assert coverage.so_far(None, D(2026, 11, 1), D(2026, 12, 1), D(2026, 12, 28)) is None


def test_a_month_without_a_number_is_named_and_not_left_out():
    months = [(D(2026, m, 1), 1.0) for m in range(1, 9) if m != 6]
    assert coverage.gaps(months, "month", "nb") == "Det finnes ingen tall for juni 2026."
    assert coverage.gaps([*months, (D(2026, 6, 1), None)], "month", "en") == "There are no numbers for June 2026."
    assert coverage.gaps([(D(2026, 1, 1), 1), (D(2026, 8, 1), 1)], "month", "nb") == "6 av månedene har ingen tall."
    assert coverage.gaps(months[:5], "month", "nb") is None and coverage.gaps(months, "day", "nb") is None

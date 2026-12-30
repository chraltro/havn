"""A month without a budget is empty, and two numbers beside each other are of the same months."""

from __future__ import annotations

import datetime as dt

import duckdb
import pytest

from havn.engine.dashboards.figure import beside
from havn.engine.dashboards.reader import Reader
from havn.engine.dashboards.windows import Range
from havn.engine.semantic import MetricDef
from havn.engine.wizard.numbers import missing_budget

ADMIN = {"username": "a", "role": "admin"}
YEAR = Range(dt.date(2026, 1, 1), dt.date(2027, 1, 1))
METRICS = {n: MetricDef(name=n, model="gold.m", measure=f"SUM({n})", time_dimension="month", dimensions=["grp"]) for n in ("sales", "budget")}
METRICS["share"] = MetricDef(name="share", model="gold.m", measure="100 * SUM(sales) / SUM(budget)", time_dimension="month")
ANSWER = {"slug": "x", "spec": {"metrics": ["sales", "budget"], "grain": "month"},
          "labels": {"nb": {"sales": "Salg", "budget": "Budsjett (kr)", "share": "Prosent av budsjett"}}}


def reader(rows: list[tuple], answer: dict = ANSWER) -> Reader:
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA gold")
    conn.execute("CREATE TABLE gold.m (month DATE, grp VARCHAR, sales DOUBLE, budget DOUBLE)")
    conn.executemany("INSERT INTO gold.m VALUES (make_date(2026, ?, 1), 'a', ?, ?)", rows)
    return Reader(conn, answer, METRICS, ADMIN, locale="nb")


def test_the_budget_stops_where_there_is_none():
    r = reader([(m, 10, 5 if m < 12 else 0) for m in range(1, 13)])
    from havn.engine.dashboards.pictures import picture

    rows = picture(r, "combo", YEAR)["rows"]
    assert rows[-1] == [dt.date(2026, 12, 1), 10, None] and rows[0][1:] == [10, 5]
    (got,) = beside(r, YEAR)
    assert (got["value"], got["own"], got["when"]) == (55, 110, (dt.date(2026, 1, 1), dt.date(2026, 11, 1)))
    assert missing_budget.when_text(got["when"], "month", "nb") == "januar til november 2026"


@pytest.mark.parametrize("budget,want", [
    # The whole year has a budget and the shop has got to March: what is budgeted for later is not held against it.
    ([5] * 12, {"value": 15}),
    # Every month has both.
    ([5, 5, 5], {"value": 15}),
    # A hole in the middle: the months that have one, added up.
    ([5, None, 5], {"value": 10, "when": None, "own": 20}),
])
def test_two_numbers_are_of_the_same_months(budget, want):
    r = reader([(m, 10 if m < 4 else None, b) for m, b in enumerate(budget, 1)])
    (got,) = beside(r, YEAR)
    assert {k: got[k] for k in got if k not in ("metric", "unit", "of")} == want


def test_only_a_planned_amount_is_missing_when_it_is_nought():
    answer = {**ANSWER, "spec": {"metrics": ["sales", "budget", "share"], "grain": "month"}}
    got = {"columns": ["month", "sales", "budget", "share"], "rows": [["2026-12-01", 0, 0, 0]]}
    assert missing_budget.blank(answer, METRICS, got)["rows"] == [["2026-12-01", 0, None, 0]]


@pytest.mark.parametrize("sql,found", [
    ("SELECT COALESCE(a.v, 0) AS sales, COALESCE(b.budget_nok, 0) AS budget FROM a FULL JOIN b USING (month)", ["budget_nok"]),
    ("SELECT a.v, IFNULL(b.amount, 0) AS amount FROM a LEFT JOIN silver.budget_2026 b USING (month)", ["amount"]),
    ("SELECT a.v, SUM(b.budget_nok) AS budget FROM a LEFT JOIN b USING (month) GROUP BY 1", []),
    ("SELECT COALESCE(budget_nok, 0) AS budget FROM landing.budget", []),
])
def test_a_plan_that_fills_a_budget_with_nought_is_sent_back(sql, found):
    assert missing_budget.fills_with_nought(sql) == found

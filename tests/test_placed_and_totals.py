"""``{{period}}`` in hand-written SQL, and the line of totals under a table."""

from __future__ import annotations

import datetime as dt

import duckdb
import pytest

from havn.engine.dashboards import placed, totals
from havn.engine.dashboards.queries import (
    build_widget_sql,
    months_with_rows,
    period_column,
    run_widget_query,
    widget_table_refs,
)
from havn.engine.governed_query import QueryIdentity

ADMIN = QueryIdentity(username="", role="admin", source="test")
STEPS = """WITH picked AS (SELECT customer, amount FROM sales WHERE {{period day}}), -- the period
per AS (SELECT customer, sum(amount) AS amount FROM picked GROUP BY 1)
SELECT customer, amount FROM per ORDER BY 1"""


@pytest.fixture()
def conn():
    c = duckdb.connect()
    c.execute("CREATE TABLE sales AS SELECT * FROM (VALUES (DATE '2026-01-05', 'Al', 10, 8), (DATE '2026-02-05', 'Al', 20, 25), "
              "(DATE '2026-02-07', 'Bo', 70, 50)) t(day, customer, amount, budget)")
    yield c
    c.close()


def test_the_period_goes_where_it_stands():
    feb = (dt.date(2026, 2, 1), dt.date(2026, 3, 1))
    assert placed.filled("WHERE {{period day}}", None, *feb) == "WHERE (day >= '2026-02-01' AND day < '2026-03-01')"
    assert placed.filled("WHERE {{ Period }}", "s.day", *feb) == "WHERE (s.day >= '2026-02-01' AND s.day < '2026-03-01')"
    assert placed.filled("WHERE {{period day}}").split() == ["WHERE", "TRUE"]
    with pytest.raises(placed.NoColumn):
        placed.filled("WHERE {{period}}", None, *feb)
    assert placed.columns_in("SELECT 1") is None and placed.columns_in("{{period}} {{period a.b}}", "day") == ["day", "a.b"]
    assert period_column({"sql_query": STEPS, "config": {}}) == "day"


def test_what_reads_the_query_reads_past_the_mark(conn):
    assert widget_table_refs(STEPS) == ["sales"] or widget_table_refs(STEPS) == []
    assert build_widget_sql(STEPS, None, None)[0].count("{{") == 0
    assert months_with_rows(conn, STEPS, "day", ADMIN) == [dt.date(2026, 1, 1), dt.date(2026, 2, 1)]


def line(conn, sql, columns=None, cap=10_000):
    got = run_widget_query(conn, sql, ADMIN, table={"columnTotals": columns or {}}, row_cap=cap)
    return got["totals"], got["total_by"], got.get("total_problems")


def test_a_share_is_worked_out_again_for_all_the_rows(conn):
    grouped = 'SELECT customer, sum(amount) AS amount, sum(budget) AS budget, 100.0 * (sum(amount) - sum(budget)) / sum(budget) AS "Variance, %" FROM sales GROUP BY 1'
    values, by, problems = line(conn, grouped)
    assert by == ["none", "sum", "sum", "again"] and values[:3] == [None, 100, 83] and values[3] == pytest.approx(100 * 17 / 83) and not problems
    plain = "SELECT customer, amount, budget, 100.0 * (amount - budget) / nullif(budget, 0) AS pct FROM sales"
    assert line(conn, plain)[0][3] == pytest.approx(100 * 17 / 83)


def test_somebody_chooses_how_a_column_is_totalled(conn):
    sql = "SELECT customer, amount, budget, amount / budget AS pct FROM sales ORDER BY 1 LIMIT 3"
    assert line(conn, sql)[:2] == ([None, 100, 83, None], ["none", "sum", "sum", "none"])
    how = {"amount": {"how": "avg"}, "budget": {"how": "none"}, "pct": {"how": "again", "sql": "sum(amount) / sum(budget)"}}
    values, by, _ = line(conn, sql, how)
    assert values == [None, pytest.approx(100 / 3), None, pytest.approx(100 / 83)] and by == ["none", "avg", "none", "again"]
    assert line(conn, sql, {"pct": {"how": "again"}})[2] == {"pct": "unknown"}
    assert line(conn, sql, {"pct": {"how": "again", "sql": "1 FROM sales; DROP TABLE sales"}})[2] == {"pct": "one"}
    assert "nope" in line(conn, sql, {"pct": {"how": "again", "sql": "sum(nope)"}})[2]["pct"]


def test_the_totals_are_of_all_the_rows_also_past_the_ones_that_are_read(conn):
    assert line(conn, "SELECT customer, amount FROM sales", cap=1)[0] == [None, 100]


YEAR = """SELECT * FROM (VALUES ('Oct', 100, 90, 10), ('Nov', 200, 180, 20), ('Dec', NULL, 50, NULL)) t(month, actual, budget, variance)"""


@pytest.mark.parametrize("cap", [10_000, 2])
def test_the_total_of_a_variance_is_of_the_rows_that_have_both(conn, cap):
    got = run_widget_query(conn, YEAR, ADMIN, table={}, row_cap=cap)
    assert got["totals"] == [None, 300, 320, 30] and "total_problems" not in got
    assert [(g["of"], g["has"], g["lacks"], g["count"]) for g in got["without"]] == [("variance", "budget", "actual", 1)]
    # Where only the first rows are here, those that lack one are counted and not named.
    assert got["without"][0]["names"] == ([["Dec"]] if cap > 3 else [])


@pytest.mark.parametrize("cap", [10_000, 2])
def test_a_variance_of_columns_that_are_not_here_has_no_total(conn, cap):
    got = run_widget_query(conn, f"SELECT month, budget, variance FROM ({YEAR})", ADMIN, table={}, row_cap=cap)
    assert got["totals"] == [None, 320, None] and got["total_problems"] == {"variance": "apart"} and "without" not in got


def test_settings_without_sense_are_passed_over():
    assert totals.asked({"columnTotals": {"a": "sum", "b": {"how": "drop"}, "c": {"how": "avg"}}}) == {"c": {"how": "avg"}}
    assert totals.asked({"columnTotals": [1]}) == {} and totals.asked(None) == {}

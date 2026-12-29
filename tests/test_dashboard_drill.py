"""A mark in a chart opens into what it is made of: the steps its maker chose, with the sums that belong to it."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.dashboards.drill import NoDrill, drilled, steps_of
from havn.engine.dashboards.queries import build_widget_sql
from tests.test_dashboard_tiles import c, ok, shop  # noqa: F401 - fixtures

STEPS = [{"column": "product"}, {"column": "sold", "grain": "day"}, {"rows": True}]


@pytest.fixture
def conn():
    db = duckdb.connect()
    db.execute("CREATE TABLE sales AS SELECT * FROM (VALUES "
               "(DATE '2026-03-01', 'Saw', 'Al', 10), (DATE '2026-03-09', 'Saw', 'Bo', 5), (DATE '2026-03-09', 'Axe', 'Al', 40), "
               "(DATE '2026-03-09', NULL, 'Al', 1), (DATE '2026-04-02', 'Saw', 'Bo', 100)) t(sold, product, customer, amount)")
    db.execute("CREATE TABLE people AS SELECT * FROM (VALUES ('Al', 'north'), ('Bo', 'south')) t(customer, region)")
    yield db
    db.close()


def ask(conn, sql: str, path: list[dict], by=STEPS, **parameters):
    widget, values, about = drilled({"sql_query": sql, "config": {"drill_down": {"by": by}}}, path)
    final, params = build_widget_sql(widget["sql_query"], None, {**parameters, **values})
    got = conn.execute(final, params or None)
    return [d[0] for d in got.description], got.fetchall(), about


MONTHS = "SELECT DATE_TRUNC('month', sold) AS sold_month, SUM(amount) AS amount_sum FROM sales GROUP BY DATE_TRUNC('month', sold) HAVING SUM(amount) > 50 ORDER BY 1 LIMIT 3"
MARCH = {"column": "sold_month", "value": "2026-03-01 00:00:00"}


def test_march_opens_into_its_products_its_days_and_its_rows(conn):
    names, rows, about = ask(conn, MONTHS, [MARCH])
    assert names == ["product", "amount_sum"] and rows == [("Axe", 40), ("Saw", 15), (None, 1)]
    assert about == {"from": "sold_month", "to": "product", "timed": False, "left": 2}
    names, rows, _ = ask(conn, MONTHS, [MARCH, {"column": "product", "value": "Saw"}])
    assert names == ["sold_day", "amount_sum"] and [(str(d)[:10], n) for d, n in rows] == [("2026-03-01", 10), ("2026-03-09", 5)]
    names, rows, about = ask(conn, MONTHS, [MARCH, {"column": "product", "value": "Saw"}, {"column": "sold_day", "value": "2026-03-09"}])
    assert names == ["sold", "product", "customer", "amount"] and [r[1:] for r in rows] == [("Saw", "Bo", 5)]
    assert about["rows"] and about["left"] == 0


def test_a_mark_with_no_name_opens_too(conn):
    _, rows, _ = ask(conn, MONTHS, [MARCH, {"column": "product", "value": None}])
    assert [n for _, n in rows] == [1]


def test_the_rest_of_the_query_stays(conn):
    sql = ("WITH s AS (SELECT * FROM sales WHERE customer <> ${not_this}) "
           "SELECT s.product AS vare, p.region, SUM(s.amount) AS total FROM s JOIN people p ON p.customer = s.customer GROUP BY ALL")
    names, rows, _ = ask(conn, sql, [{"column": "vare", "value": "Saw"}], [{"column": "s.customer"}], not_this="Bo")
    assert names == ["customer", "region", "total"] and rows == [("Al", "north", 10)]


@pytest.mark.parametrize("path, by", [
    ([MARCH, {"column": "x", "value": 1}], STEPS[:1]), ([], STEPS), ([{"column": "amount_sum", "value": 1}], STEPS),
    ([{"column": "sold_month; DROP TABLE sales", "value": 1}], STEPS), ([MARCH], [{"column": "product); DROP TABLE sales; --"}]),
])
def test_only_what_its_maker_chose(path, by):
    with pytest.raises(NoDrill):
        drilled({"sql_query": MONTHS, "config": {"drill_down": {"by": by}}}, path)


@pytest.mark.parametrize("sql", ["SELECT * FROM sales", "SELECT DISTINCT product FROM sales", "SELECT 1 AS product",
                                 "SELECT product FROM sales UNION SELECT customer FROM sales", "nonsense ("])
def test_a_query_that_cannot_be_turned_says_so(sql):
    with pytest.raises(NoDrill):
        drilled({"sql_query": sql, "config": {"drill_down": {"by": STEPS}}}, [{"column": "product", "value": "Saw"}])


def test_a_pressed_value_is_never_part_of_the_sql(conn):
    nasty = "x') OR 1=1 --"
    widget, values, _ = drilled({"sql_query": MONTHS, "config": {"drill_down": {"by": STEPS}}}, [MARCH, {"column": "product", "value": nasty}])
    assert nasty not in widget["sql_query"] and nasty in values.values()
    assert ask(conn, MONTHS, [MARCH, {"column": "product", "value": nasty}])[1] == []


def test_steps_that_are_not_steps_are_left_out():
    assert steps_of({"config": {"drill_down": {"by": [None, {"column": "a b"}, {"column": "a", "grain": "x"}, {"rows": True}, {"column": "b"}]}}}) == [
        {"column": "a"}, {"rows": True}]
    assert steps_of({"config": {"drill_down": {"enabled": True}}}) == steps_of({}) == []


def test_over_the_server(c):  # noqa: F811
    d = ok(c.post("/api/dashboards", json={"name": "Drill"}))["id"]
    sql = "SELECT DATE_TRUNC('year', month) AS month_year, SUM(revenue) AS revenue FROM gold.sales GROUP BY 1 ORDER BY 1"
    found = ok(c.post("/api/dashboards/drill-choices", json={"sql_query": sql}))["columns"]
    assert [(f["column"], f["timed"]) for f in found] == [("month", True), ("customer", False), ("revenue", False), ("cost", False)]
    assert ok(c.post("/api/dashboards/drill-choices", json={"sql_query": "SELECT 1 AS a"})) == {
        "columns": [], "problem": "This query cannot be shown another way"}
    w = ok(c.post(f"/api/dashboards/{d}/widgets", json={
        "widget_type": "chart", "chart_type": "bar", "title": "Years", "sql_query": sql, "position": {"x": 1, "y": 1, "w": 4, "h": 4},
        "config": {"drill_down": {"enabled": True, "by": [{"column": "customer"}, {"column": "month", "grain": "month"}]}}}))["id"]
    at = f"/api/dashboards/{d}/widgets/{w}/query"
    years = ok(c.post(at, json={}))
    assert "drill" not in years
    year, total = years["rows"][0]
    path = [{"column": "month_year", "value": year}]
    got = ok(c.post(at, json={"drill": path}))
    assert got["columns"] == ["customer", "revenue"] and sum(float(n) for _, n in got["rows"]) == float(total)
    got = ok(c.post(at, json={"drill": path, "filters": {"customer": "Al"}}))
    assert [n for n, _ in got["rows"]] == ["Al"]
    path.append({"column": "customer", "value": "Al"})
    months = ok(c.post(at, json={"drill": path}))
    assert len(months["rows"]) == 12 and sum(float(n) for _, n in months["rows"]) == float(got["rows"][0][1])
    assert c.post(at, json={"drill": [*path, {"column": "month_month", "value": "2025-01-01"}]}).status_code == 400
    # The period of the page holds in what a mark opens into as well.
    ok(c.put(f"/api/dashboards/{d}/widgets/{w}", json={"config": {"periodColumn": "month", "drill_down": {
        "enabled": True, "by": [{"column": "customer"}, {"column": "month", "grain": "month"}]}}}))
    assert ok(c.post(at, json={"drill": path[:1], "period": "this_year"}))["rows"] == []
    c.delete(f"/api/dashboards/{d}")

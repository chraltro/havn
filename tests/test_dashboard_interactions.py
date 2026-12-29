"""Filters and clicks on a dashboard: what follows them, what says that it does not, and what its maker decides."""

from __future__ import annotations

import pytest

from havn.engine.dashboards.queries import build_widget_sql
from tests.test_dashboard_tiles import c, ok, shop  # noqa: F401 - fixtures

SQL = {
    "raw": "SELECT customer, SUM(revenue) AS revenue FROM gold.sales GROUP BY customer",
    "renamed": """SELECT customer AS "Customer", SUM(revenue) AS revenue FROM gold.sales GROUP BY 1""",
    "months": "SELECT strftime(month, '%Y-%m') AS label, SUM(revenue) AS revenue FROM gold.sales GROUP BY 1",
    "one": "SELECT SUM(amount) AS amount FROM gold.yearly",
    "broken": "SELECT nope FROM gold.sales",
}


@pytest.fixture
def board(c):  # noqa: F811
    d = ok(c.post("/api/dashboards", json={"name": "Clicks"}))["id"]
    ok(c.put(f"/api/dashboards/{d}", json={"filters": [{"id": "f", "label": "Customer", "type": "dropdown", "column": "Customer"}]}))
    ids = {name: ok(c.post(f"/api/dashboards/{d}/widgets", json={"widget_type": "table", "title": name, "sql_query": sql, "position": {"x": 1, "y": 1, "w": 4, "h": 4}}))["id"]
           for name, sql in SQL.items()}
    for slug in ("by-customer", "margin", "yearly-rows"):
        ids[slug] = ok(c.post(f"/api/dashboards/{d}/widgets", json={"widget_type": "chart", "source": "answer", "source_ref": slug, "position": {"x": 1, "y": 1, "w": 4, "h": 4}}))["id"]

    def ask(**body):
        got = ok(c.post(f"/api/dashboards/{d}/query-batch", json=body))["results"]
        return {name: got[i] for name, i in ids.items()}

    yield d, ids, ask
    c.delete(f"/api/dashboards/{d}")


def missed(result: dict) -> list:
    return result.get("unfiltered") or (result.get("tile") or {}).get("unfiltered") or []


def test_a_filter_acts_where_it_fits_and_the_rest_say_that_it_does_not(board):
    _, _, ask = board
    before, now = ask(), ask(filters={"Customer": "Al"})
    assert [r[0] for r in now["raw"]["rows"]] == ["Al"] and [r[0] for r in now["renamed"]["rows"]] == ["Al"]
    assert missed(now["raw"]) == missed(now["renamed"]) == []
    # The customer is not on the chart, but it is in the table behind it.
    assert missed(now["months"]) == [] and now["months"]["rows"] != before["months"]["rows"]
    for name in ("one", "yearly-rows"):
        assert missed(now[name]) == ["Customer"], name
        assert now[name]["rows"] == before[name]["rows"] and not now[name].get("error")
    # A widget that is wrong by itself says what is wrong with it, and not what the filter did.
    assert "nope" in now["broken"]["error"] == before["broken"]["error"]


def test_what_is_pressed_keeps_its_bars_and_the_others_follow(board):
    _, ids, ask = board
    before = ask()
    now = ask(click={"widget": ids["raw"], "column": "customer", "value": "Bo"})
    # Its query has no order, so the rows can come in another one.
    assert sorted(now["raw"]["rows"]) == sorted(before["raw"]["rows"]) and missed(now["raw"]) == []
    assert [r[0] for r in now["renamed"]["rows"]] == ["Bo"]
    assert [r[0] for r in now["by-customer"]["rows"]] == ["Bo"]
    assert missed(now["one"]) == ["customer"]
    # A label the query makes itself can be pressed too.
    now = ask(click={"widget": ids["raw"], "column": "label", "value": "2025-03"})
    assert [r[0] for r in now["months"]["rows"]] == ["2025-03"]


def test_what_is_pressed_in_two_charts_adds_up(board, c):  # noqa: F811
    d, ids, ask = board
    ok(c.put(f"/api/dashboards/{d}/widgets/{ids['one']}", json={"sql_query": "SELECT customer, month, SUM(revenue) AS revenue FROM gold.sales GROUP BY ALL"}))
    march = {"widget": ids["margin"], "column": "month", "value": "2026-03-01"}
    bo = {"widget": ids["raw"], "column": "customer", "value": "Bo"}
    both, before = ask(click=[march, bo]), ask()
    assert [(r[0], str(r[1])[:7]) for r in both["one"]["rows"]] == [("Bo", "2026-03")]
    # The chart that was pressed follows the other one, and keeps all it shows of its own.
    assert len(both["raw"]["rows"]) == len(before["raw"]["rows"]) and both["raw"]["rows"] != before["raw"]["rows"]
    assert ask(click=[bo])["one"]["rows"] == ask(click=bo)["one"]["rows"]
    # A saved view keeps what is pressed, and a copy of the dashboard presses its own charts.
    view = {"id": "v", "name": "Bo", "filters": {}, "clicks": [{"sourceWidgetId": ids["raw"], "column": "customer", "value": "Bo"}]}
    ok(c.put(f"/api/dashboards/{d}", json={"settings": {"saved_views": [view]}}))
    copy = ok(c.post(f"/api/dashboards/{d}/clone"))["id"]
    made = ok(c.get(f"/api/dashboards/{copy}"))
    pressed = made["settings"]["saved_views"][0]["clicks"][0]
    assert pressed["sourceWidgetId"] == next(w["id"] for w in made["widgets"] if w["title"] == "raw") != ids["raw"]
    c.delete(f"/api/dashboards/{copy}")


def test_a_month_that_is_pressed_is_that_month_everywhere(board, c):  # noqa: F811
    d, ids, ask = board
    ok(c.put(f"/api/dashboards/{d}/widgets/{ids['one']}", json={
        "sql_query": "SELECT SUM(revenue) AS revenue FROM gold.sales", "config": {"periodColumn": "month"}}))
    ok(c.put(f"/api/dashboards/{d}/widgets/{ids['raw']}", json={
        "sql_query": "SELECT SUM(revenue) AS revenue FROM (SELECT month AS at, revenue FROM gold.sales)", "config": {"periodColumn": "at"}}))
    now = ask(click={"widget": ids["by-customer"], "column": "month", "value": "2026-03-01"})
    march = f"{sum(100 * n + 14 for n in (1, 2, 3))}.00"
    assert now["one"]["rows"] == [[march]] and now["raw"]["rows"] == [[march]]
    assert missed(now["one"]) == missed(now["raw"]) == missed(now["margin"]) == []
    assert (now["margin"]["tile"]["from"], now["margin"]["tile"]["to"]) == ("2026-03-01", "2026-04-01")
    # The widget editor's name for a date shown per month.
    now = ask(click={"widget": "x", "column": "month_month", "value": "2026-03-01 00:00:00"})
    assert now["one"]["rows"] == [[march]] and missed(now["margin"]) == [] and missed(now["yearly-rows"]) == []
    assert now["months"]["rows"] == [["2026-03", march]]
    assert missed(ask(click={"widget": "x", "column": "month", "value": "2026-99-99"})["margin"]) == ["month"]


def test_the_maker_decides_what_a_chart_follows(board, c):  # noqa: F811
    d, ids, ask = board
    ok(c.put(f"/api/dashboards/{d}/widgets/{ids['renamed']}", json={"config": {"ignores": {"filters": ["Customer"], "clicks": [ids["raw"]]}}}))
    ok(c.put(f"/api/dashboards/{d}/widgets/{ids['by-customer']}", json={"config": {"ignores": {"filters": ["Customer"]}}}))
    now = ask(filters={"Customer": "Al"})
    assert len(now["renamed"]["rows"]) == 3 and missed(now["renamed"]) == ["Customer"]
    assert len(now["by-customer"]["rows"]) == 3 and missed(now["by-customer"]) == ["Customer"]
    now = ask(click={"widget": ids["raw"], "column": "customer", "value": "Al"})
    assert len(now["renamed"]["rows"]) == 3 and missed(now["renamed"]) == ["customer"]
    assert len(ask(click={"widget": ids["one"], "column": "customer", "value": "Al"})["renamed"]["rows"]) == 1

    copy = ok(c.post(f"/api/dashboards/{d}/clone"))["id"]
    widgets = {w["title"]: w for w in ok(c.get(f"/api/dashboards/{copy}"))["widgets"]}
    assert widgets["renamed"]["config"]["ignores"] == {"filters": ["Customer"], "clicks": [widgets["raw"]["id"]]}
    c.delete(f"/api/dashboards/{copy}")


def test_a_value_is_bound_and_never_part_of_the_query():
    value = "x'); DROP TABLE t; --"
    for around in (frozenset(), frozenset({"a"})):
        sql, params = build_widget_sql("SELECT a FROM t", {"a": value, 'a" = 1 OR "b': 1}, None, None, around)
        assert "DROP" not in sql and "OR" not in sql and list(params.values()) == [value]


def test_the_number_over_a_chart_is_the_one_in_the_simple_view(board, c, shop):  # noqa: F811
    d, ids, ask = board
    there = {t["id"]: t for t in ok(c.get(f"/api/simple/dashboards/{d}"))["tiles"]}
    for slug in ("by-customer", "margin"):
        figure = ask()[slug]["tile"]["figure"]
        assert figure["value"] == there[ids[slug]]["value"] and figure.get("of") == there[ids[slug]].get("of"), slug
    # A public link shows the chart, as it did, and no total that is not on it.
    token = ok(c.post(f"/api/dashboards/{d}/shares", json={"mode": "public", "view_as_role": "viewer"}))["token"]
    shown = ok(c.post(f"/api/published/{token}/query", json={}))["results"][ids["by-customer"]]
    assert shown["tile"]["figure"] is None

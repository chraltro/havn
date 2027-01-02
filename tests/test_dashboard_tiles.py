"""Dashboards that show saved answers and metrics: figures, periods, permissions, sharing."""

from __future__ import annotations

import datetime as dt
import json
import os

import duckdb
import pytest

from havn.engine.dashboards import forms, store, windows
from havn.engine.wizard.saved import answers
from tests.test_simple_api import h, scaffold, serve

TODAY = dt.date(2026, 12, 10)
D = dt.date

#: Revenue of customer n (1, 2, 3) in month m (0 is January 2025): 100 * n + m. Cost is half, except for Bo.
SETUP = """
CREATE SCHEMA gold;
CREATE TABLE gold.sales AS
SELECT DATE '2025-01-01' + INTERVAL (m) MONTH AS month, c AS customer, CAST(100 * n + m AS DECIMAL(18, 2)) AS revenue,
       CAST((100 * n + m) * (CASE WHEN c = 'Bo' THEN 0.9 ELSE 0.5 END) AS DECIMAL(18, 2)) AS cost
FROM range(23) t(m), (VALUES (1, 'Al'), (2, 'Bo'), (3, 'Cy')) k(n, c);
CREATE TABLE gold.debt AS SELECT * FROM (VALUES ('Al', 10.0), ('Bo', -4.0)) t(customer, owed);
CREATE TABLE gold.yearly AS SELECT * FROM (VALUES (DATE '2024-01-01', 5.0), (DATE '2025-01-01', 7.0), (DATE '2026-01-01', 6.0)) t(year, amount);
CREATE TABLE gold.budget AS SELECT DATE '2025-01-01' + INTERVAL (3 * q) MONTH AS quarter_start, 10 + q AS amount FROM range(8) t(q);
CREATE TABLE gold.spend AS SELECT 'Group ' || (a % 3) AS kind, 'Account ' || a AS account, 100 - a AS amount FROM range(12) t(a);
CREATE TABLE gold.members AS SELECT * FROM (VALUES (true, 'Oslo', 3), (false, 'Oslo', 4), (NULL, 'Bergen', 5), (true, 'Bergen', 6)) t(paid, city, amount);
CREATE TABLE gold.rated AS SELECT * FROM (VALUES (4, 30), (NULL, 20), (4, 5), (NULL, 7), (1, 9)) t(rating, amount);
"""
METRICS = """
metrics:
  - {name: revenue, model: gold.sales, measure: SUM(revenue), dimensions: [customer], time_dimension: month}
  - {name: cost, model: gold.sales, measure: SUM(cost), dimensions: [customer], time_dimension: month}
  - {name: margin, model: gold.sales, measure: "100.0 * SUM(revenue - cost) / SUM(revenue)", dimensions: [customer], time_dimension: month}
  - {name: owed, model: gold.debt, measure: SUM(owed), dimensions: [customer]}
  - {name: yearly, model: gold.yearly, measure: SUM(amount), time_dimension: year}
  - {name: budget, model: gold.budget, measure: SUM(amount), time_dimension: quarter_start}
  - {name: spend, model: gold.spend, measure: SUM(amount), dimensions: [kind, account]}
  - {name: members, model: gold.members, measure: SUM(amount), dimensions: [paid, city]}
  - {name: rated, model: gold.rated, measure: SUM(amount), dimensions: [rating]}
"""


def answer_file(slug: str, title: str, spec: dict, model: str = "gold.sales", **more) -> dict:
    return {"slug": slug, "title": {"nb": f"{title} nb", "en": title}, "spec": spec, "models": [model], "sources": [],
            "drill": {}, "controls": [], "job": None, "created_at": f"2026-12-0{len(slug) % 9 + 1}", **more}


ANSWERS = [
    answer_file("revenue", "Revenue", {"metrics": ["revenue"], "grain": "month"}, chart={"type": "line"}, unit="kr"),
    answer_file("margin", "Margin", {"metrics": ["margin"], "grain": "month"}, unit="%"),
    answer_file("per-customer", "Revenue per customer", {"metrics": ["revenue"], "dimensions": ["customer"], "grain": "month"},
                labels={"nb": {"revenue": "Omsetning"}, "en": {"revenue": "Turnover"}}),
    answer_file("owed", "Owed", {"metrics": ["owed"], "dimensions": ["customer"]}, "gold.debt"),
    answer_file("per-paid", "Per paid", {"metrics": ["members"], "dimensions": ["paid"]}, "gold.members"),
    answer_file("per-city", "Per city", {"metrics": ["members"], "dimensions": ["city"]}, "gold.members"),
    answer_file("rated", "Sold per rating", {"metrics": ["rated"], "dimensions": ["rating"]}, "gold.rated"),
    answer_file("broken", "Broken", {"metrics": ["gone"], "grain": "month"}),
    answer_file("per-year", "Per year", {"metrics": ["revenue"], "grain": "year"}),
    answer_file("yearly-rows", "Yearly rows", {"metrics": ["yearly"], "grain": "year"}, "gold.yearly"),
    answer_file("budget", "Budget", {"metrics": ["budget"], "grain": "quarter"}, "gold.budget"),
    answer_file("both", "Revenue and cost", {"metrics": ["revenue", "cost", "margin"], "grain": "month"},
                units={"margin": "%"}),
    answer_file("split", "Revenue split", {"metrics": ["revenue"], "dimensions": ["customer"], "grain": "month"},
                chart={"type": "stacked", "x": "month", "y": "revenue", "series": "customer"}),
    answer_file("by-customer", "Revenue by customer", {"metrics": ["revenue"], "dimensions": ["customer"]}),
    answer_file("standing", "Standing by customer", {"metrics": ["revenue"], "dimensions": ["customer"]}, balance=True),
    answer_file("best", "Our best customer", {"metrics": ["revenue"], "dimensions": ["customer"], "order_by": ["revenue desc"]},
                chart={"type": "bar", "x": "customer", "y": "revenue", "top": 1}, caveat={"en": "Only the web shop."}),
    answer_file("october", "Result October 2026", {"metrics": ["revenue"], "grain": "month"}),
    answer_file("per-month", "Revenue per month", {"metrics": ["revenue"], "grain": "month"}),
    answer_file("margin-per-month", "Margin per month", {"metrics": ["margin"], "grain": "month"}, units={"margin": "%"}),
    answer_file("this-year", "Sales by month", {"metrics": ["revenue"], "grain": "month"}, chart={"type": "line"}, window="this_year"),
    answer_file("yesterday", "Sold yesterday", {"metrics": ["revenue"]}, window="yesterday"),
    answer_file("one-month", "Sold in March", {"metrics": ["revenue"], "grain": "month"}, period="2026-03-01"),
    answer_file("last-year", "Sales last year", {"metrics": ["revenue"], "grain": "month"}),
    answer_file("owed-then", "Owed on 31 October 2026", {"metrics": ["owed"], "dimensions": ["customer"]}, "gold.debt"),
    answer_file("owed-in", "Owed, October 2026", {"metrics": ["owed"], "dimensions": ["customer"]}, "gold.debt"),
    answer_file("worst", "Who buys the least", {"metrics": ["revenue"], "dimensions": ["customer"], "order_by": ["revenue asc"]}, opens="names"),
    answer_file("per-account", "Costs per account", {"metrics": ["spend"], "dimensions": ["kind", "account"]}, "gold.spend", labels={"nb": {"kind": "Kostnadsgruppe"}, "en": {"kind": "Cost group"}}),
]
CHECKS = [{"id": "answer_runs", "label": "It runs", "status": "pass"},
          {"id": "control_ledger", "label": "The ledger", "status": "pass"}]


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    base = tmp_path_factory.mktemp("tiles")
    saved = os.environ.get("HAVN_REGISTRY_DIR")
    os.environ["HAVN_REGISTRY_DIR"] = str(base / "registry")
    project = scaffold(base / "proj")
    with open(project / "project.yml", "a") as f:
        f.write("sharing:\n  public_links: true\n")
    (project / "metrics" / "m.yml").write_text(METRICS)
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    conn.execute(SETUP)
    conn.close()
    for a in ANSWERS:
        answers._write(answers._path(project, a["slug"]), a)
    answers.save_checks(project, "revenue", CHECKS, built={"gold.sales": None})
    tokens = {}
    with serve(project) as c:
        tokens["admin"] = c.post("/api/auth/setup", json={
            "username": "admin", "password": "adminpass1", "role": "admin"}).json()["token"]
        c.headers["Authorization"] = f"Bearer {tokens['admin']}"
        for name, role in (("ed", "editor"), ("vi", "viewer"), ("lo", "viewer")):
            login = {"username": name, "password": f"{name}pass1234"}
            assert c.post("/api/users", json={**login, "role": role}).status_code == 200
            tokens[name] = c.post("/api/auth/login", json=login).json()["token"]
        assert c.put("/api/users/lo/attributes", json={"attributes": {"simple_only": True}}).status_code == 200
    yield {"project": project, "tokens": tokens}
    if saved is None:
        os.environ.pop("HAVN_REGISTRY_DIR", None)
    else:
        os.environ["HAVN_REGISTRY_DIR"] = saved


@pytest.fixture
def c(shop, monkeypatch):
    monkeypatch.setattr("havn.engine.dashboards.tiles.workspace_today", lambda config: TODAY)
    with serve(shop["project"]) as client:
        client.headers.update(h(shop, "admin"))
        yield client


def ok(r):
    assert r.status_code == 200, r.text
    return r.json()


def made(c, *slugs: str, title: str = "Board") -> str:
    d = ok(c.post("/api/simple/dashboards", json={"title": title}))["id"]
    for slug in slugs:
        ok(c.post(f"/api/simple/dashboards/{d}/tiles", json={"answer": slug}))
    return d


def seen(c, d: str, period: str = "", **kw) -> dict:
    return ok(c.get(f"/api/simple/dashboards/{d}" + (f"?period={period}" if period else ""), **kw))


def revenue(first: int, last: int, customers=(1, 2, 3)) -> float:
    return float(sum(100 * n + m for m in range(first, last + 1) for n in customers))


# ---------------------------------------------------------------------------
# Periods
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("period,last,want", [
    # Twelve whole months ending with the newest whole month.
    ("last12", D(2026, 11, 1), (D(2025, 12, 1), D(2026, 12, 1), D(2024, 12, 1), D(2025, 12, 1))),
    # The running month is left out, and a load that is behind still shows twelve.
    ("last12", D(2026, 12, 3), (D(2025, 12, 1), D(2026, 12, 1), D(2024, 12, 1), D(2025, 12, 1))),
    ("last12", D(2026, 8, 20), (D(2025, 9, 1), D(2026, 9, 1), D(2024, 9, 1), D(2025, 9, 1))),
    # This year against the same months of last year.
    ("this_year", D(2026, 11, 1), (D(2026, 1, 1), D(2026, 12, 1), D(2025, 1, 1), D(2025, 12, 1))),
    ("last_year", D(2026, 11, 1), (D(2025, 1, 1), D(2026, 1, 1), D(2024, 1, 1), D(2025, 1, 1))),
    ("2026-01", D(2026, 11, 1), (D(2026, 1, 1), D(2026, 2, 1), D(2025, 12, 1), D(2026, 1, 1))),
])
def test_what_a_period_holds_and_is_held_against(period, last, want):
    p = windows.resolve(period, TODAY, last)
    assert (p.now.start, p.now.end, p.then.start, p.then.end) == want


def test_the_running_month_is_added_to_the_last_twelve_and_not_to_what_they_are_held_against():
    usual, more = (windows.resolve(p, TODAY, D(2026, 12, 3)) for p in ("last12", "last12_now"))
    assert (usual.range.end, more.range.start, more.range.end) == (D(2026, 12, 1), usual.range.start, D(2027, 1, 1))
    assert (more.now, more.then, more.kind) == (usual.now, usual.then, "last12") and windows.valid_period("last12_now")


@pytest.mark.parametrize("period,today,want", [
    # Yesterday is another day tomorrow, held against the same weekday.
    ("yesterday", D(2026, 12, 10), (D(2026, 12, 9), D(2026, 12, 10), D(2026, 12, 2), D(2026, 12, 3))),
    ("yesterday", D(2026, 12, 11), (D(2026, 12, 10), D(2026, 12, 11), D(2026, 12, 3), D(2026, 12, 4))),
    # A week that is not over is held against as many days of the one before.
    ("this_week", D(2026, 12, 10), (D(2026, 12, 7), D(2026, 12, 10), D(2026, 11, 30), D(2026, 12, 3))),
    ("last_week", D(2026, 12, 10), (D(2026, 11, 30), D(2026, 12, 7), D(2026, 11, 23), D(2026, 11, 30))),
    ("last7", D(2026, 12, 10), (D(2026, 12, 3), D(2026, 12, 10), D(2026, 11, 26), D(2026, 12, 3))),
])
def test_days_and_weeks_follow_the_calendar(period, today, want):
    p = windows.resolve(period, today, D(2026, 12, 31))
    assert (p.now.start, p.now.end, p.then.start, p.then.end) == want and p.kind == "custom"
    assert windows.valid_period(period)


def test_a_day_that_has_just_begun_is_held_against_nothing():
    today = D(2026, 12, 10)
    assert windows.resolve("today", today, today).then is None
    # The week follows the company's first day, and months by name are whole months.
    assert windows.resolve("this_week", today, today, 5).range == windows.Range(D(2026, 12, 5), D(2026, 12, 11))
    assert windows.resolve("last_month", today, today).range == windows.Range(D(2026, 11, 1), D(2026, 12, 1))
    assert windows.resolve("this_month", today, today).kind == "month"


def test_periods_without_a_comparison():
    assert windows.resolve("all", TODAY, None).then is None
    # A month that is still running is not held against a whole one.
    assert windows.resolve("2026-12", TODAY, D(2026, 12, 1)).then is None
    # In January there is no whole month of this year yet.
    assert windows.resolve("this_year", D(2027, 1, 5), D(2026, 12, 1)).now is None


@pytest.mark.parametrize("text", ["", "2026-13", "2026-1", "last13", "2026-11-01", None, "'; DROP"])
def test_other_text_is_not_a_period(text):
    assert not windows.valid_period(text)


def test_weeks_and_quarters_are_not_cut():
    R = windows.Range
    assert windows.on_buckets(R(D(2026, 1, 1), D(2026, 2, 1)), "week") == R(D(2026, 1, 5), D(2026, 2, 2))
    assert windows.on_buckets(R(D(2025, 12, 1), D(2026, 12, 1)), "quarter") == R(D(2025, 10, 1), D(2026, 10, 1))
    # What is shown holds the quarter that is running, and is four quarters all the same.
    assert windows.shown_in(R(D(2025, 12, 1), D(2026, 12, 1)), "quarter") == R(D(2026, 1, 1), D(2027, 1, 1))
    assert windows.shown_in(R(D(2025, 10, 1), D(2026, 10, 1)), "quarter") == R(D(2025, 10, 1), D(2026, 10, 1))
    assert windows.shown_in(R(D(2026, 1, 1), D(2026, 12, 1)), "quarter") == R(D(2026, 1, 1), D(2027, 1, 1))
    assert not windows.applies("month", "quarter") and not windows.applies("last12", "year") and windows.applies("all", "year")


# ---------------------------------------------------------------------------
# Forms and layout
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("spec,want,default", [
    ({"metrics": ["m"]}, ["figure", "table"], "figure"),
    ({"metrics": ["m"], "grain": "month"}, ["figure", "column", "line", "table"], "column"),
    ({"metrics": ["m", "n"], "grain": "month"}, ["figure", "column", "line", "combo", "stacked", "table"], "column"),
    ({"metrics": ["m"], "dimensions": ["d"]}, ["figure", "bars", "pie", "table"], "bars"),
    ({"metrics": ["m"], "dimensions": ["d"], "grain": "month"},
     ["figure", "column", "line", "stacked", "grouped", "stacked100", "lines", "bars", "pie", "table"], "bars"),
])
def test_the_data_decides_the_forms(spec, want, default):
    assert forms.forms_for({"spec": spec}) == want
    assert forms.default_form({"spec": spec}) == default
    assert forms.fit_form({"spec": spec}, "map") == default


@pytest.mark.parametrize("chart,want", [
    ({"type": "bar", "x": "month", "y": "m", "series": "d"}, "stacked"),
    ({"type": "line", "x": "month", "y": "m", "series": "d"}, "lines"),
    ({"type": "grouped", "x": "month", "y": "m", "series": "d"}, "grouped"),
    ({"type": "stacked100", "x": "month", "y": "m", "series": "d"}, "stacked100"),
    ({"type": "bar", "x": "d", "y": "m", "series": "month"}, "stacked"),
    # One bar per name: the split over time is for the drill and the table.
    ({"type": "bar", "x": "d", "y": "m", "series": None}, "bars"),
    ({"type": "pie", "x": "d", "y": "m"}, "pie"), ({"type": "table"}, "table"),
])
def test_the_chart_the_question_asked_for_is_the_form(chart, want):
    shape = {"spec": {"metrics": ["m"], "dimensions": ["d"], "grain": "month"}, "chart": chart}
    assert forms.default_form(shape) == want
    # A share cannot be stacked: a line for each instead, or bars where the axis has names.
    in_percent = forms.default_form({**shape, "unit": "%"})
    assert in_percent == {"stacked": "lines", "stacked100": "lines", "pie": "bars"}.get(want, want)


@pytest.mark.parametrize("shape,want", [
    ({"chart": {"top": 20}}, 20), ({"chart": {"top": 9999}}, forms.MAX_ROWS), ({"chart": {"top": None}}, None),
    ({"spec": {"metrics": ["m"], "dimensions": ["d"], "limit": 20}}, 20),
    ({"spec": {"metrics": ["m"], "dimensions": ["d"], "limit": 5000}}, None),
    # Rows of names and months together are no number of names.
    ({"spec": {"metrics": ["m"], "dimensions": ["d"], "grain": "month", "limit": 24}}, None),
])
def test_the_number_of_rows_the_question_named(shape, want):
    assert forms.asked_rows(shape) == want
    assert forms.rows_of({"config": {"rows": 7}}, shape) == 7


def test_every_chart_that_fits_the_numbers_can_be_chosen():
    per_name = {"spec": {"metrics": ["m"], "dimensions": ["d"]}}
    assert forms.ways_for(per_name) == ["figure", "bars", "bar", "waterfall", "treemap", "funnel", "map", "pie", "donut", "table"]
    # Parts of an average say nothing together.
    assert forms.ways_for({**per_name, "unit": "%"}) == ["figure", "bars", "bar", "funnel", "map", "table"]
    assert forms.ways_for({"spec": {"metrics": ["m"], "grain": "month"}}) == ["figure", "column", "line", "area", "table"]
    split = {"spec": {"metrics": ["m"], "dimensions": ["d"], "grain": "month"}}
    for way in forms.ways_for(split):
        kind, chart = forms.stored_as(way)
        form = forms.form_named(way)
        stored = {"widget_type": kind, "chart_type": chart, "config": forms.with_form({}, way)}
        assert forms.form_of(stored, timed=True) == form and forms.way_of(form, chart) == way, way
        assert forms.drawn_as(stored, form, timed=True)[1] == chart, way
    # The answer's own chart is kept in its file, and a donut of an average is what it was.
    donut = {**per_name, "chart": forms.chart_as(per_name, "donut")}
    assert donut["chart"]["type"] == "pie" and forms.own_way(donut) == "donut" and forms.default_form(donut) == "pie"
    assert forms.own_way({**donut, "unit": "%"}) == "bars" and "kind" not in forms.chart_as(donut, "pie")


def test_every_form_comes_back_from_how_it_is_stored():
    for form in forms.FORMS:
        kind, chart = forms.stored_as(form)
        stored = {"widget_type": kind, "chart_type": chart, "config": forms.with_form({"split": True, "step": "year"}, form)}
        assert forms.form_of(stored, timed=form != "bars") == form
        assert stored["config"]["step"] == "year"


def box(i, w=8, h=5, x=1, y=1, page=None):
    return {"id": i, "position": {"x": x, "y": y, "w": w, "h": h}, "config": {"page_id": page} if page else {}}


def test_a_removed_tile_comes_back_as_it_was(c):
    d = made(c, "margin", "revenue", "owed")
    tile = seen(c, d)["tiles"][1]
    at = f"/api/simple/dashboards/{d}/tiles/{tile['id']}"
    ok(c.patch(at, json={"form": "column", "look": {"colour": "#ff0000", "values": True}, "title": "In"}))
    was = seen(c, d)
    raw = {w["id"]: w for w in ok(c.get(f"/api/dashboards/{d}"))["widgets"]}[tile["id"]]
    ok(c.delete(at))
    assert len(seen(c, d)["tiles"]) == 2
    ok(c.post(f"{at}/restore"))
    now = seen(c, d)
    assert [(t["id"], t["form"], t["title"], t.get("look")) for t in now["tiles"]] == [
        (t["id"], t["form"], t["title"], t.get("look")) for t in was["tiles"]]
    back = {w["id"]: w for w in ok(c.get(f"/api/dashboards/{d}"))["widgets"]}[tile["id"]]
    assert (back["config"], back["position"]) == (raw["config"], raw["position"])
    assert c.post(f"{at}/restore").status_code == 404


def test_everything_done_to_a_dashboard_can_be_taken_back_and_done_again(c):
    d = made(c, "margin", "revenue", "owed")
    at = f"/api/simple/dashboards/{d}"

    def board():
        now = seen(c, d)
        return (now["title"], [(t["id"], t["form"], t["size"], t["title"], t.get("look")) for t in now["tiles"]],
                {w["id"]: (w["config"], w["position"]) for w in ok(c.get(f"/api/dashboards/{d}"))["widgets"]})

    a, b, o = (t["id"] for t in seen(c, d)["tiles"])
    steps = seen(c, d)["steps"]["undo"]
    was = [board()]
    for change in (lambda: c.patch(at, json={"title": "Cash"}), lambda: c.patch(at, json={"order": [o, a, b]}),
                   lambda: c.patch(f"{at}/tiles/{a}", json={"form": "line", "size": "small", "title": "Ours"}),
                   lambda: c.patch(f"{at}/tiles/{b}", json={"look": {"colors": [{"color": "#ff8800"}]}}),
                   lambda: c.delete(f"{at}/tiles/{b}"), lambda: c.post(f"{at}/tiles", json={"answer": "revenue", "at": 0})):
        ok(change())
        was.append(board())
    # What changed nothing is no step.
    ok(c.patch(at, json={"title": "Cash"}))
    def left():
        return {k: v for k, v in seen(c, d)["steps"].items() if k in ("undo", "redo")}

    assert left() == {"undo": steps + 6, "redo": 0}
    for back in reversed(was[:-1]):
        ok(c.post(f"{at}/undo"))
        assert board() == back
    assert left() == {"undo": steps, "redo": 6}
    for on in was[1:]:
        ok(c.post(f"{at}/redo"))
        assert board() == on
    assert c.post(f"{at}/redo").status_code == 409

    # Something new after an undo: there is nothing more to do again.
    ok(c.post(f"{at}/undo"))
    assert ok(c.patch(at, json={"title": "Money"}))["steps"]["redo"] == 0


def test_a_change_somebody_else_made_since_is_said_before_it_is_taken_back(c, shop):
    d = made(c, "margin", "revenue")
    at = f"/api/simple/dashboards/{d}"
    a, b = (t["id"] for t in seen(c, d)["tiles"])
    ok(c.patch(f"{at}/tiles/{a}", json={"title": "Mine", "form": "line"}))
    other = h(shop, "ed")
    ok(c.patch(f"{at}/tiles/{a}", json={"title": "Theirs"}, headers=other))

    def titles():
        return [(t["title"], t["form"]) for t in seen(c, d)["tiles"]]

    asked = ok(c.post(f"{at}/undo"))
    assert "ed" in asked["ask"] and "said" not in asked
    assert titles() == [("Theirs", "line"), ("Revenue", "line")]
    assert ok(c.post(f"{at}/undo", json={"sure": True}))["said"]
    assert titles()[0] == ("Mine", "line")
    # Their own change is taken back without a question.
    assert "ask" not in ok(c.post(f"{at}/undo"))
    assert titles()[0] == ("Margin", "column")


def test_the_two_views_have_one_history(c):
    d = made(c, "margin", "revenue")
    at, there = f"/api/simple/dashboards/{d}", f"/api/dashboards/{d}"
    a, b = (t["id"] for t in seen(c, d)["tiles"])
    ok(c.patch(f"{at}/tiles/{a}", json={"title": "Here"}))
    ok(c.delete(f"{there}/widgets/{b}"))
    assert ok(c.get(there))["steps"]["undo"] == seen(c, d)["steps"]["undo"]

    # What was thrown away in the other view does not come back by itself.
    assert ok(c.post(f"{at}/undo"))["ask"] and len(seen(c, d)["tiles"]) == 1
    got = ok(c.post(f"{there}/undo", json={}))
    assert got["said"] and "ask" not in got and {w["id"] for w in got["dashboard"]["widgets"]} == {a, b}
    # The next one was made in the simple view, so the engineer view asks.
    assert ok(c.post(f"{there}/undo", json={}))["ask"] and seen(c, d)["tiles"][0]["title"] == "Here"
    ok(c.post(f"{there}/redo", json={}))
    assert [t["id"] for t in seen(c, d)["tiles"]] == [a]
    # Nothing done again brings it back.
    assert c.post(f"{at}/redo").status_code == 409 and [t["id"] for t in seen(c, d)["tiles"]] == [a]


def test_a_colour_somebody_mixed_can_be_chosen_again(c):
    d = made(c, "margin", "revenue")
    at = f"/api/simple/dashboards/{d}"
    a, b = (t["id"] for t in seen(c, d)["tiles"])
    assert seen(c, d)["own_colours"] == []
    ok(c.patch(f"{at}/tiles/{a}", json={"look": {"colors": [{"color": "#ffee00"}]}}))
    [mixed] = seen(c, d)["own_colours"]
    ok(c.patch(f"{at}/tiles/{a}", json={"look": {"colors": [{"color": "red"}]}}))
    assert seen(c, d)["own_colours"] == [mixed]
    # On another tile, as the list gives it.
    ok(c.patch(f"{at}/tiles/{b}", json={"look": {"colors": [{"color": mixed}]}}))
    assert mixed in str(seen(c, d)["tiles"][1]["look"])
    ok(c.delete(f"{at}/tiles/{b}"))
    assert seen(c, d)["own_colours"] == [mixed]


def by_hand(c, *answers):
    """A dashboard laid out in the engineer view: ``(id, the tiles, where they stand)``."""
    d = made(c, *answers)
    ids = [t["id"] for t in seen(c, d)["tiles"]]
    places = dict(zip(ids, ({"x": 9, "y": 1, "w": 16, "h": 9}, {"x": 1, "y": 1, "w": 8, "h": 4}, {"x": 1, "y": 5, "w": 8, "h": 5})))
    ok(c.patch(f"/api/dashboards/{d}/widgets/positions", json={"positions": [{"id": i, "position": p} for i, p in places.items()]}))
    return d, ids, places


def places_in(c, d, view="engineer"):
    if view == "simple":
        return {i: {k: p[k] for k in "xywh"} for i, p in seen(c, d)["places"].items()}
    return {w["id"]: {k: w["position"][k] for k in "xywh"} for w in ok(c.get(f"/api/dashboards/{d}"))["widgets"]}


def test_what_is_moved_in_one_view_is_moved_in_the_other(c):
    d, (a, b, o), places = by_hand(c, "margin", "revenue", "owed")
    at = f"/api/simple/dashboards/{d}"
    now = seen(c, d)
    assert [t["id"] for t in now["tiles"]] == [b, a, o] and now["arranged"] and not now["own_places"]
    assert places_in(c, d, "simple") == places

    # Wider: what is in the way moves down, and nothing gets another size.
    ok(c.patch(f"{at}/tiles/{b}", json={"size": "half"}))
    got = places_in(c, d)
    assert got == places_in(c, d, "simple")
    assert got[b] == {"x": 1, "y": 1, "w": 12, "h": 4} and got[a] == {"x": 9, "y": 5, "w": 16, "h": 9}
    assert got[o] == {"x": 1, "y": 5, "w": 8, "h": 5}
    ok(c.post(f"{at}/undo"))
    assert places_in(c, d) == places

    # To the bottom, by its place and by its number.
    ok(c.patch(at, json={"move": {"tile": b, "x": 1, "y": 10}}))
    assert places_in(c, d)[b] == {"x": 1, "y": 10, "w": 8, "h": 4}
    ok(c.patch(at, json={"move": {"tile": b, "to": 0}}))
    assert [t["id"] for t in seen(c, d)["tiles"]][0] == b
    assert {i: (p["w"], p["h"]) for i, p in places_in(c, d).items()} == {i: (p["w"], p["h"]) for i, p in places.items()}
    # A new one stands at the end, on top of nothing, and moves nothing.
    was = places_in(c, d)
    new = ok(c.post(f"{at}/tiles", json={"answer": "revenue"}))["added"]
    got = places_in(c, d)
    assert got.pop(new) == {"x": 1, "y": max(p["y"] + p["h"] for p in was.values()), "w": 24, "h": 5} and got == was


def test_the_simple_view_can_have_an_arrangement_of_its_own(c):
    d, (a, b, o), places = by_hand(c, "margin", "revenue", "owed")
    at = f"/api/simple/dashboards/{d}"
    ok(c.patch(at, json={"own_arrangement": True}))
    assert seen(c, d)["own_places"] and places_in(c, d, "simple") == places
    ok(c.patch(at, json={"order": [o, b, a]}))
    ok(c.patch(f"{at}/tiles/{b}", json={"title": "In", "form": "column", "size": "wide"}))
    assert [t["id"] for t in seen(c, d)["tiles"]] == [o, b, a] and places_in(c, d) == places
    assert places_in(c, d, "simple")[b]["w"] == 16
    # What a tile is, is one thing in both views.
    assert [(w["title"], w["chart_type"]) for w in ok(c.get(f"/api/dashboards/{d}"))["widgets"] if w["id"] == b] == [("In", "bar")]
    # A new tile finds a free place in both, and one taken away leaves both.
    new = ok(c.post(f"{at}/tiles", json={"answer": "revenue"}))["added"]
    assert {i: p for i, p in places_in(c, d).items() if i != new} == places and places_in(c, d)[new]["y"] == 10
    ok(c.delete(f"{at}/tiles/{new}"))
    assert places_in(c, d) == places

    ok(c.patch(at, json={"own_arrangement": False}))
    now = seen(c, d)
    assert [t["id"] for t in now["tiles"]] == [b, a, o] and not now["own_places"] and now["tiles"][0]["title"] == "In"
    ok(c.post(f"{at}/undo"))
    assert [t["id"] for t in seen(c, d)["tiles"]] == [o, b, a]


def test_a_page_goes_with_its_figures_and_comes_back_with_them(c):
    d, (a, b, o), places = by_hand(c, "margin", "revenue", "owed")
    at, there = f"/api/simple/dashboards/{d}", f"/api/dashboards/{d}"
    pages = [{"id": "main", "name": "Main"}, {"id": "p2", "name": "Details"}]
    ok(c.put(there, json={"settings_changes": {"pages": pages}}))
    ok(c.patch(at, json={"move": {"tile": o, "page": "p2"}}))
    now = seen(c, d)
    assert now["pages"] == pages and now["places"][o]["page"] == "p2" and now["places"][o]["y"] == 1
    assert [t["id"] for t in now["tiles"]] == [b, a, o]

    ok(c.delete(f"{there}/pages/p2"))
    assert [t["id"] for t in seen(c, d)["tiles"]] == [b, a] and {w["id"] for w in ok(c.get(there))["widgets"]} == {a, b}
    ok(c.post(f"{there}/undo", json={}))
    assert [t["id"] for t in seen(c, d)["tiles"]] == [b, a, o] and len(seen(c, d)["pages"]) == 2
    assert c.delete(f"{there}/pages/nope").status_code == 404


def test_what_stands_on_no_page_is_shown_to_nobody_and_said_to_the_engineer(c):
    d, (a, b, o), _ = by_hand(c, "margin", "revenue", "owed")
    there = f"/api/dashboards/{d}"
    # As dashboards from before pages took their figures with them.
    ok(c.put(f"{there}/widgets/{o}", json={"config": {"page_id": "gone"}}))
    assert [t["id"] for t in seen(c, d)["tiles"]] == [b, a]
    assert ok(c.get(there))["on_no_page"] == [o]


def test_the_filters_and_saved_views_of_a_dashboard_are_in_both_views(c):
    d = ok(c.post("/api/dashboards", json={"name": "Filtered"}))["id"]
    there = f"/api/dashboards/{d}"
    per = "SELECT customer, sum(revenue)::DOUBLE AS r FROM gold.sales GROUP BY 1 ORDER BY 1"
    widget(c, d, widget_type="chart", chart_type="bar", title="Per customer", sql_query=per)
    clicks = [{"sourceWidgetId": "w", "column": "customer", "value": "Bo"}]
    ok(c.put(there, json={"filters": [{"id": "f1", "type": "dropdown", "column": "customer", "label": "Customer", "options_sql": "SELECT DISTINCT customer FROM gold.sales ORDER BY 1"}],
                          "settings_changes": {"saved_views": [{"id": "v1", "name": "Only Bo", "filters": {"customer": "Bo"}, "clicks": clicks}]}}))
    got = seen(c, d)
    assert [(f["id"], f["column"], f["label"]) for f in got["filters"]] == [("f1", "customer", "Customer")] and "SELECT" not in str(got["filters"])
    [view] = got["saved_views"]
    assert view["filters"] == {"customer": "Bo"} and view["clicks"] == [{"widget": "w", "column": "customer", "value": "Bo"}]
    at = f"/api/simple/dashboards/{d}"
    assert ok(c.get(f"{at}/filters/f1/options"))["options"] == ["Al", "Bo", "Cy"]
    assert c.get(f"{at}/filters/nope/options").status_code == 404
    picked = ok(c.get(at, params={"picked": json.dumps({"filters": {"customer": "Bo"}})}))
    assert [r[0] for r in picked["tiles"][0]["result"]["rows"]] == ["Bo"]
    assert c.get(at, params={"picked": "{"}).status_code == 400


def test_the_editor_puts_a_deleted_widget_back_under_its_id(c):
    d = made(c, "revenue")
    w = ok(c.get(f"/api/dashboards/{d}"))["widgets"][0]
    at = f"/api/dashboards/{d}/widgets"
    ok(c.delete(f"{at}/{w['id']}"))
    fields = ("id", "widget_type", "chart_type", "title", "sql_query", "config", "position", "filters", "cache_ttl",
              "sort_order", "source", "source_ref")
    sent = {k: w.get(k) for k in fields}
    ok(c.post(at, json=sent))
    back = ok(c.get(f"/api/dashboards/{d}"))["widgets"][0]
    assert {k: back.get(k) for k in fields} == sent
    assert c.post(at, json=sent).status_code == 400
    assert c.post(at, json={**sent, "id": "x"}).status_code == 422

    # A widget of its own SQL that showed an answer before goes back to it, with nothing left of the SQL.
    ok(c.put(f"{at}/{w['id']}", json={"source": "sql", "sql_query": "SELECT 1 AS n", "chart_type": "bar"}))
    ok(c.put(f"{at}/{w['id']}", json={k: w.get(k) for k in ("source", "source_ref", "sql_query", "chart_type")}))
    back = ok(c.get(f"/api/dashboards/{d}"))["widgets"][0]
    assert {k: back.get(k) for k in fields} == sent


def test_tiles_are_laid_out_row_by_row():
    places = store.lay_out([box("a", 16), box("b", 8), box("c", 16, h=7), box("d", 16), box("e")])
    assert {k: (p["x"], p["y"]) for k, p in places.items()} == {
        "a": (1, 1), "b": (17, 1), "c": (1, 6), "d": (1, 13), "e": (17, 13)}


# ---------------------------------------------------------------------------
# Making and changing a dashboard in the simple view
# ---------------------------------------------------------------------------


def test_a_dashboard_is_made_and_changed(c):
    d = ok(c.post("/api/simple/dashboards", json={"title": "  Money   in ", "answer": "revenue"}))
    assert d["title"] == "Money in" and d["answers"] == ["revenue"] and d["contents"] == ["Revenue"]
    assert ok(c.post("/api/simple/dashboards", json={"title": "money in"}))["title"] == "money in 2"
    d = d["id"]
    ok(c.post(f"/api/simple/dashboards/{d}/tiles", json={"answer": "owed", "form": "figure"}))
    ok(c.post(f"/api/simple/dashboards/{d}/tiles", json={"answer": "margin", "at": 0}))
    tiles = seen(c, d)["tiles"]
    assert [(t["answer"], t["form"], t["size"]) for t in tiles] == [
        ("margin", "column", "wide"), ("revenue", "line", "wide"), ("owed", "figure", "small")]
    assert tiles[0]["forms"] == ["figure", "column", "line", "area", "table"] and not tiles[0]["named"]

    ids = [t["id"] for t in tiles]
    ok(c.patch(f"/api/simple/dashboards/{d}", json={"order": [ids[2], ids[0], ids[1]], "title": "Cash"}))
    one = f"/api/simple/dashboards/{d}/tiles/{ids[0]}"
    ok(c.patch(one, json={"form": "figure", "size": "small", "title": "Our margin"}))
    got = seen(c, d)
    assert got["title"] == "Cash"
    assert [(t["answer"], t["form"], t["size"], t["title"]) for t in got["tiles"]] == [
        ("owed", "figure", "small", "Owed"), ("margin", "figure", "small", "Our margin"),
        ("revenue", "line", "full", "Revenue")]
    ok(c.patch(one, json={"title": " "}))
    assert ok(c.delete(f"/api/simple/dashboards/{d}/tiles/{ids[2]}"))["answers"] == ["margin", "revenue"]
    assert [t["title"] for t in seen(c, d)["tiles"]] == ["Margin", "Revenue"]

    # The same dashboard in the engineer view: the rest stands where it stood, and is as wide as it was on the screen.
    there = ok(c.get(f"/api/dashboards/{d}"))
    assert {w["source_ref"]: (w["widget_type"], w["position"]["x"], w["position"]["y"]) for w in there["widgets"]} == {
        "margin": ("kpi", 9, 1), "revenue": ("chart", 1, 6)}
    ok(c.delete(f"/api/simple/dashboards/{d}"))
    assert c.get(f"/api/dashboards/{d}").status_code == 404
    assert c.get("/api/simple/answers/revenue").status_code == 200


def test_changes_that_do_not_fit_are_refused(c):
    d = made(c, "revenue")
    tile = seen(c, d)["tiles"][0]["id"]
    at = f"/api/simple/dashboards/{d}"
    for r in (c.post("/api/simple/dashboards", json={"title": " "}), c.patch(at, json={"title": ""}),
              c.patch(f"{at}/tiles/{tile}", json={"form": "bars"}), c.patch(f"{at}/tiles/{tile}", json={"size": "huge"}),
              c.get(f"{at}?period=2026-13")):
        assert r.status_code == 400, r.text
    for r in (c.post(f"{at}/tiles", json={"answer": "nope"}), c.post(f"{at}/tiles", json={"answer": "../x"}),
              c.patch(f"{at}/tiles/nope", json={"size": "wide"}), c.delete(f"{at}/tiles/nope"),
              c.get("/api/simple/dashboards/nope"), c.delete("/api/simple/dashboards/nope")):
        assert r.status_code == 404, r.text
    for _ in range(store.MAX_ANSWER_TILES - 1):
        ok(c.post(f"{at}/tiles", json={"answer": "owed"}))
    assert c.post(f"{at}/tiles", json={"answer": "owed"}).status_code == 400


# ---------------------------------------------------------------------------
# Figures
# ---------------------------------------------------------------------------


def test_figures_are_the_metric_over_the_period(c):
    d = made(c, "revenue", "margin", "per-customer", "owed")
    got = seen(c, d)
    assert got["period"].pop("years") == ["2026", "2025"]
    assert got["period"].pop("quarters")[:5] == ["2026-Q4", "2026-Q3", "2026-Q2", "2026-Q1", "2025-Q4"]
    assert got["period"] | {"months": len(got["period"]["months"])} == {
        "id": "last12", "kind": "last12", "start": "2025-12-01", "end": "2026-12-01", "first": "2025-01-01",
        "last": "2026-11-01", "months": 23, "book_years": []}
    assert got["period"]["months"][0] == "2026-11"
    rev, margin, per, owed = got["tiles"]
    assert rev["value"] == revenue(11, 22) and rev["in_period"] and rev["unit"] == "kr"
    assert [p[0] for p in rev["points"]][::11] == ["2025-12-01", "2026-11-01"]
    assert rev["points"][-1][1] == revenue(22, 22)
    # Data starts in January 2025: there is no whole year before to compare with.
    assert rev["change"] is None
    # A share over twelve months is the share of the sums.
    cost = sum((100 * n + m) * (0.9 if n == 2 else 0.5) for m in range(11, 23) for n in (1, 2, 3))
    assert margin["value"] == pytest.approx(100 * (1 - cost / revenue(11, 22)))
    assert per["label"] == "Turnover" and per["bar_count"] == 3
    assert per["bars"] == [["Cy", revenue(11, 22, [3])], ["Bo", revenue(11, 22, [2])], ["Al", revenue(11, 22, [1])]]
    # No month in it: the period does not reach it.
    assert (owed["timed"], owed["in_period"], owed["value"], owed["bars"]) == (
        False, False, 6.0, [["Al", 10.0], ["Bo", -4.0]])


def test_a_split_with_no_step_of_time_is_added_up_over_the_period(c):
    d = made(c, "by-customer", "standing")
    # It was asked about no time, so it is of the period the page opens with before anybody has picked one.
    itself = seen(c, d)
    assert itself["own_periods"] and (itself["tiles"][0]["in_period"], itself["tiles"][0]["value"]) == (True, revenue(11, 22))
    got = seen(c, d, "last12")
    # The months come from the numbers behind it, so the page ends where they do.
    assert (got["period"]["first"], got["period"]["last"]) == ("2025-01-01", "2026-11-01")
    by, standing = got["tiles"]
    assert (by["timed"], by["in_period"], by["from"], by["to"]) == (False, True, "2025-12-01", "2026-12-01")
    assert by["value"] == revenue(11, 22) == sum(b[1] for b in by["bars"])
    assert by["bars"][0] == ["Cy", revenue(11, 22, [3])]
    # What stands at the end of a month is as it stands now, whatever the period.
    assert (standing["in_period"], standing["value"]) == (False, revenue(0, 22))

    march = seen(c, d, "2026-03")["tiles"][0]
    assert march["value"] == revenue(14, 14) and march["bars"] == [[n, revenue(14, 14, [k])] for n, k in (("Cy", 3), ("Bo", 2), ("Al", 1))]
    assert seen(c, d, "all")["tiles"][0]["value"] == revenue(0, 22)
    # A row holds a whole month, so two dates are moved out to the months they are in.
    own = seen(c, d, "2026-03-10_2026-04-20")["tiles"][0]
    assert (own["value"], own["from"], own["to"]) == (revenue(14, 15), "2026-03-01", "2026-05-01")
    empty = seen(c, d, "2026-12-24_2026-12-31")["tiles"][0]
    assert (empty["problem"], empty["in_period"], empty["value"]) == ("empty", True, None)

    year = seen(c, d, "this_year")["tiles"][0]
    assert year["value"] == revenue(12, 22) and year["change"]["kind"] == "this_year"
    assert year["change"]["previous"] == revenue(0, 10) and year["change"]["then"] == ["2025-01-01", "2025-12-01"]
    # There is nothing before 2025 to hold it against.
    assert seen(c, d, "last_year")["tiles"][0]["change"] is None
    table = ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{by['id']}", json={"form": "table"}))
    rows = seen(c, d, "2026-03")["tiles"][0]["table"]["rows"]
    assert sorted(r[-1] for r in rows) == sorted(revenue(14, 14, [k]) for k in (1, 2, 3)) and table


def test_a_question_about_which_one_is_answered_with_its_name(c, shop, policies):
    from havn.engine.masking import create_policy

    d = made(c, "best", "worst", "by-customer", "both")
    best, worst, every, both = seen(c, d, "all")["tiles"]
    first = best["opening"]["rows"][0]
    assert (first["label"], first["value"]) == tuple(best["bars"][0]) and first["label"] == "Cy" and best["called"] is None
    assert worst["opening"]["rows"][0]["label"] == "Al" and not every.get("opening")
    # What the number leaves out goes with it, also to those who see the dashboard in the engineer view or by a link.
    assert best["caveat"] == "Only the web shop."
    at = f"/api/dashboards/{d}"
    first = ok(c.get(at))["widgets"][0]
    assert ok(c.post(f"{at}/widgets/{first['id']}/query", json={}))["tile"]["caveat"] == "Only the web shop."
    # All of them together is said beside it, in every form it can take.
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{best['id']}", json={"form": "figure"}))
    figure = seen(c, d, "all")["tiles"][0]
    assert figure["opening"] == best["opening"] and figure["of"] == {"kind": "all", "count": 3, "adds": True}
    # The first of several numbers has its name with it, unless the title says it.
    assert both["called"] == "revenue"
    page = ok(c.get("/api/simple/answers/worst"))["headline"]
    assert page["opening"] == worst["opening"], "the page and the dashboard say the same"
    cur = policies().cursor()
    create_policy(cur, schema_name="gold", table_name="sales", column_name="customer", method="redact", exempted_roles=["admin"])
    cur.close()
    hidden = seen(c, d, headers=h(shop, "vi"))["tiles"]
    assert not any("lead" in t or t.get("opening") for t in hidden)
    assert ok(c.get("/api/simple/answers/worst", headers=h(shop, "vi")))["headline"]["opening"] is None


def test_a_month_is_held_against_the_one_before_and_the_same_one_a_year_ago(c):
    d = made(c, "revenue")
    tile = seen(c, d, "2026-10")["tiles"][0]
    assert tile["change"]["difference"] == revenue(21, 21) - revenue(20, 20)
    assert tile["year_change"]["difference"] == revenue(21, 21) - revenue(9, 9)
    assert not tile.get("begins")
    # Before the data began there is nothing to hold it against, and the tile says from when there is.
    first = seen(c, d, "2025-01")["tiles"][0]
    assert not first.get("change") and not first.get("year_change") and first["begins"] == "2025-01-01"


def test_what_stands_at_the_end_of_a_month_is_not_of_the_month():
    from types import SimpleNamespace

    from havn.engine.dashboards.naming import stands_at

    flow = SimpleNamespace(measure="SUM(amount)")
    assert stands_at({"balance": True}, flow, "2026-10-01", "month") == dt.date(2026, 11, 1)
    assert stands_at({"balance": True}, flow, "2026-10-01T00:00:00", "quarter") == dt.date(2027, 1, 1)
    assert stands_at({}, flow, "2026-10-01", "month") is None
    assert stands_at({"balance": True}, flow, "2026-10-01", "day") is None


def test_a_number_named_after_a_time_stays_at_that_time(c):
    d = made(c, "october", "last-year", "per-month", "margin-per-month")
    for period in ("last12", "2026-11", "all"):
        october, last_year, *_ = seen(c, d, period)["tiles"]
        assert (october["value"], october["from"], october["to"]) == (revenue(21, 21), "2026-10-01", "2026-11-01"), period
        assert october["fixed"] and not october["in_period"]
        # Only the figure is of the month in the name. The rows are the page's, or the year up to that month.
        months = [r[0][:7] for r in october["table"]["rows"]] if october.get("table") else [p[0][:7] for p in october["points"]]
        assert "2026-10" in months and len(months) >= 10, (period, months)
        assert (last_year["from"], last_year["to"]) == ("2025-01-01", "2026-01-01") and last_year["fixed"]
    # The period on the page is its own: then there is nothing to say.
    assert seen(c, d, "2026-10")["tiles"][0]["in_period"]
    # A name somebody gave the tile counts the same.
    w = ok(c.get(f"/api/dashboards/{d}"))["widgets"][2]
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{w['id']}", json={"title": "Revenue in September 2026"}))
    assert seen(c, d, "last12")["tiles"][2]["value"] == revenue(20, 20)


def test_per_month_this_year_is_of_this_year_until_another_time_is_picked(c):
    d = made(c, "this-year")
    own = seen(c, d)["tiles"][0]
    assert (own["value"], own["from"], own["to"]) == (revenue(12, 22), "2026-01-01", "2026-12-01")
    assert {p[0][:4] for p in own["points"]} == {"2026"}
    # The table behind it holds the year before too, so that year is not empty.
    before = seen(c, d, "last_year")["tiles"][0]
    assert before["value"] == revenue(0, 11) and before["in_period"] and {p[0][:4] for p in before["points"]} == {"2025"}


def test_a_number_named_after_yesterday_is_of_the_newest_day_and_no_other(c):
    d = made(c, "yesterday")
    for period in ("", "this_year", "last_year"):
        tile = seen(c, d, period)["tiles"][0]
        assert (tile["value"], tile["from"], tile["to"], tile["in_period"]) == (revenue(22, 22), "2026-11-01", "2026-11-02", False)
        assert tile["time"] == "Newest day with figures, 1 November 2026"


def test_the_highest_of_a_group_is_not_called_all_of_them_together():
    from havn.engine.dashboards import naming
    from havn.engine.semantic import MetricDef

    metrics = {"days_overdue": MetricDef(name="days_overdue", model="gold.owed", measure="MAX(days)"),
               "oldest": MetricDef(name="oldest", model="gold.owed", measure="MAX(days)"),
               "owed": MetricDef(name="owed", model="gold.owed", measure="SUM(owed)")}
    a = {"spec": {"metrics": ["owed", "days_overdue"]}, "labels": {"en": {"oldest": "Days the oldest is overdue"}}}
    assert naming.group_label("days_overdue", a, metrics, "en") == "Days overdue, the highest"
    assert naming.group_label("oldest", a, metrics, "en") == "Days the oldest is overdue" and naming.group_label("owed", a, metrics, "en") == "Owed"
    assert naming.called({"spec": {"metrics": ["days_overdue"]}, "title": {"en": "Overdue"}}, "en", metrics) == "days overdue, the highest"


def test_twelve_months_under_a_name_that_says_per_month(c):
    d = made(c, "per-month", "margin-per-month", "revenue")
    total, share, plain = seen(c, d, "last12")["tiles"]
    assert (total["over"], share["over"], plain["over"]) == ("sum", "one", None) and share["unit"] == "%"
    assert "over" not in seen(c, d, "2026-10")["tiles"][0], "one month is what the name says"


def test_a_balance_says_which_day_it_is_of(c):
    d = made(c, "owed-then", "owed-in")
    then, inside = seen(c, d)["tiles"]
    assert (then["as_of"], then["about"], then["in_period"]) == ("2026-10-31", None, False)
    assert (inside["as_of"], inside["about"]) == (None, ["month", "2026-10-01"])
    page = ok(c.get("/api/simple/answers/owed-then"))["headline"]
    assert (page["as_of"], page["about"]) == ("2026-10-31", None)


def test_the_order_of_the_names_is_chosen_by_hand(c):
    d = made(c, "by-customer", "revenue")
    by, timed = seen(c, d)["tiles"]
    assert (by["order"], by["orders"]) == (None, ["desc", "asc", "name"]) and timed["orders"] == []

    def change(tile, **body):
        return c.patch(f"/api/simple/dashboards/{d}/tiles/{tile['id']}", json=body)

    def names():
        return [b[0] for b in seen(c, d)["tiles"][0]["bars"]]

    assert names() == ["Cy", "Bo", "Al"]
    ok(change(by, order="asc"))
    assert names() == ["Al", "Bo", "Cy"] and seen(c, d)["tiles"][0]["order"] == "asc"
    ok(change(by, order="name"))
    assert names() == ["Al", "Bo", "Cy"]
    # A pie and a table stand in the order too, and the engineer view reads the same rows.
    ok(change(by, form="table", order="asc"))
    assert [r[0] for r in seen(c, d)["tiles"][0]["table"]["rows"]] == ["Al", "Bo", "Cy"]
    w = next(w for w in ok(c.get(f"/api/dashboards/{d}"))["widgets"] if w["id"] == by["id"])
    assert w["config"]["order"] == "asc"
    assert [r[0] for r in ok(c.post(f"/api/dashboards/{d}/widgets/{by['id']}/query", json={}))["rows"]] == ["Al", "Bo", "Cy"]
    ok(change(by, order=""))
    assert seen(c, d)["tiles"][0]["order"] is None
    # Along time the dates decide, and an order that is none is refused.
    assert change(timed, order="asc").status_code == 400 and change(by, order="random").status_code == 400


def test_colours_are_given_by_hand(c):
    d = made(c, "by-customer", "revenue", "both")
    by, one, both = seen(c, d)["tiles"]

    def look(tile, **words):
        return c.patch(f"/api/simple/dashboards/{d}/tiles/{tile['id']}", json={"look": words})

    def now(i):
        return seen(c, d)["tiles"][i]["look"]

    # One number over time has one colour, whatever it is called.
    ok(look(one, colors=[{"of": "revenue", "color": "red"}]))
    assert now(1) == {"seriesColors": {"revenue": "var(--hv-8)"}}
    # A name in the data has a colour of its own, and the others keep theirs.
    ok(look(by, colors=[{"of": "Bo", "color": "red"}]))
    ok(look(by, colors=[{"of": "Al", "color": "#336699"}]))
    assert now(0)["seriesColors"] == {"Bo": "var(--hv-8)", "Al": "#336699"}
    # Everything said again from the start: what is not said any more is gone.
    ok(look(by, auto=["colors", "palette"], colors=[{"of": "Cy", "color": "green"}]))
    assert now(0)["seriesColors"] == {"Cy": "var(--hv-6)"}
    ok(look(by, auto=["colors", "palette"]))
    assert now(0) is None
    # Each number of several, and the numbers at the marks.
    ok(look(both, colors=[{"of": "cost", "color": "orange"}], values=True))
    assert now(2) == {"seriesColors": {"cost": "var(--hv-2)"}, "showDataLabels": True}
    ok(look(both, auto=["values"], text="large"))
    assert now(2) == {"seriesColors": {"cost": "var(--hv-2)"}, "textSize": "large"}
    ok(look(both, auto=["text"]))
    assert now(2) == {"seriesColors": {"cost": "var(--hv-2)"}}
    # The engineer view has the same settings on the widget, and what it sets shows here.
    w = next(w for w in ok(c.get(f"/api/dashboards/{d}"))["widgets"] if w["id"] == both["id"])
    assert w["config"]["seriesColors"] == {"cost": "var(--hv-2)"}
    ok(c.put(f"/api/dashboards/{d}/widgets/{both['id']}", json={"config": {**w["config"], "seriesColors": {"cost": "#112233"}}}))
    assert now(2)["seriesColors"] == {"cost": "#112233"}
    assert look(by, colors=[{"of": "Bo", "color": "sparkly"}]).status_code == 400


def test_a_figure_is_put_together_by_hand(c, shop):
    numbers = {n["metric"]: n for n in ok(c.get("/api/simple/numbers?locale=en"))["numbers"]}
    # The words are the ones an answer already has for the number; what nobody has named reads as words.
    assert numbers["revenue"] == {"metric": "revenue", "label": "Turnover", "description": None, "used_in": "Per year",
                                  "splits": [{"name": "customer", "label": None}], "steps": ["month", "quarter", "year"]}
    # Nothing shorter than it has been asked for, and no time where the number has no date.
    assert numbers["yearly"]["steps"] == ["year"] and numbers["owed"]["steps"] == [] and numbers["yearly"]["splits"] == []
    assert numbers["budget"]["steps"] == ["quarter", "year"] and numbers["cost"]["label"] is None

    def preview(**body):
        return c.post("/api/simple/numbers/preview?locale=en", json=body)

    got = ok(preview(metric="revenue", split="customer"))
    assert sorted(got["names"]) == ["Al", "Bo", "Cy"]
    assert sorted(r[0] for r in got["table"]["rows"]) == ["Al", "Bo", "Cy"]
    assert got["table"]["columns"][1]["label"] == "Turnover"
    kept = ok(preview(metric="revenue", split="customer", only=["Al", "Cy"]))
    # The names to choose between are all of them, also when some are left out.
    assert sorted(r[0] for r in kept["table"]["rows"]) == ["Al", "Cy"] and sorted(kept["names"]) == ["Al", "Bo", "Cy"]
    per = ok(preview(metric="revenue", step="quarter"))
    assert per["headline"]["grain"] == "quarter" and per["names"] == []
    for wrong in ({"metric": "gone"}, {"metric": "owed", "step": "month"}, {"metric": "yearly", "step": "month"},
                  {"metric": "revenue", "split": "city"}, {"metric": "revenue", "only": ["Al"]}):
        assert preview(**wrong).status_code == 400, wrong
    # A reader may not make one, and nothing is kept without a name.
    assert c.get("/api/simple/numbers", headers=h(shop, "vi")).status_code == 403
    assert c.post("/api/simple/numbers", json={"metric": "revenue"}).status_code == 400

    slug = ok(c.post("/api/simple/numbers?locale=en", json={
        "metric": "revenue", "split": "customer", "only": ["Al", "Cy"], "title": "  Al and Cy  "}))["slug"]
    try:
        assert slug == "al-and-cy"
        saved = answers.load_answer(shop["project"], slug)
        assert (saved["origin"], saved["created_by"], saved["models"], saved["title"]) == ("by_hand", "admin", ["gold.sales"], {"en": "Al and Cy"})
        assert saved["spec"]["filters"] == [{"dimension": "customer", "op": "in", "value": ["Al", "Cy"]}]
        # It is an answer like any other: a page of its own, and a tile that follows the dashboard's period.
        page = ok(c.get(f"/api/simple/answers/{slug}?locale=en"))
        assert page["answer"]["title"] == "Al and Cy" and len(page["table"]["rows"]) == 2
        d = made(c, slug)
        tile = seen(c, d, "2026-03")["tiles"][0]
        assert tile["bars"] == [["Cy", revenue(14, 14, [3])], ["Al", revenue(14, 14, [1])]] and tile["value"] == revenue(14, 14, [1, 3])
        assert "bars" in tile["forms"]
    finally:
        answers.delete_answer(shop["project"], slug)


def test_an_answer_is_given_another_form_on_its_own_page(c, shop):
    from havn.engine.dashboards import forms
    from havn.server.routes.simple.base import metrics_here

    with_metrics = metrics_here()
    own = {a["slug"]: forms.own_ways(a, with_metrics) for a in ANSWERS if a["slug"] != "broken"}
    assert own["revenue"] == ["column", "line", "area", "table"] and own["both"] == ["column", "line", "area", "combo", "table"]
    # One line for all the names together is a form of a tile: a line in the answer's own chart is one per name.
    names = ["bars", "bar", "waterfall", "treemap", "funnel", "pie", "donut"]
    # A map can be asked for of any names, and is offered where they are places.
    any_names = [*names[:5], "map", *names[5:]]
    piled = ["stacked", "stacked_area", "grouped", "heatmap", "stacked100"]
    assert own["per-customer"] == ["column", *piled, "lines", *any_names, "table"]
    assert own["owed"] == own["by-customer"] == [*any_names, "table"]

    before = answers.load_answer(shop["project"], "by-customer").get("chart")
    page = ok(c.get("/api/simple/answers/by-customer?locale=en"))
    assert (page["form"], page["forms"]) == ("bars", [*names, "table"])
    d = made(c, "by-customer")
    try:
        assert ok(c.patch("/api/simple/answers/by-customer", json={"form": "pie"})) == {"slug": "by-customer", "form": "pie"}
        page = ok(c.get("/api/simple/answers/by-customer?locale=en"))
        assert page["form"] == "pie" and page["headline"]["picture"]["form"] == "pie" and page["answer"]["title"] == "Revenue by customer"
        assert "kind" not in page["headline"]["picture"]
        # Another chart of the same numbers, on its page and on a dashboard it is put on now.
        ok(c.patch("/api/simple/answers/by-customer", json={"form": "donut"}))
        page = ok(c.get("/api/simple/answers/by-customer?locale=en"))
        assert page["form"] == "donut" and [page["headline"]["picture"][k] for k in ("form", "kind")] == ["pie", "donut"]
        tile = seen(c, made(c, "by-customer"))["tiles"][0]
        assert (tile["form"], tile["way"], tile["made"]["chart_type"]) == ("pie", "donut", "donut")
        # The tile was put on the dashboard as bars, and stays so.
        assert seen(c, d)["tiles"][0]["form"] == "bars"
        assert c.patch("/api/simple/answers/by-customer", json={"form": "lines"}).status_code == 400
        assert c.patch("/api/simple/answers/by-customer", json={"form": "pie"}, headers=h(shop, "vi")).status_code == 403
    finally:
        answers.update_answer(shop["project"], "by-customer", chart=before)


def test_a_tile_per_quarter_says_which_months_of_the_period_it_is_without(c):
    d = made(c, "revenue")
    tile = seen(c, d)["tiles"][0]
    assert (tile["from"], tile["to"]) == ("2025-12-01", "2026-12-01") and "left_out" not in tile
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{tile['id']}", json={"step": "quarter"}))
    # The last twelve months begin in December: the quarter it is in has no column, and the figure is without it.
    per = seen(c, d)["tiles"][0]
    assert (per["from"], per["value"]) == ("2026-01-01", revenue(12, 22))
    assert per["left_out"] == "December 2025 is not included, as the period only has part of quarter 4 of 2025."
    nb = ok(c.get(f"/api/simple/dashboards/{d}?locale=nb"))["tiles"][0]
    assert nb["left_out"] == "Desember 2025 er ikke med, fordi perioden bare har en del av 4. kvartal 2025."
    # A year is whole quarters, so nothing is left out of it.
    assert "left_out" not in seen(c, d, "this_year")["tiles"][0]


def test_each_period_has_its_own_comparison(c):
    d = made(c, "revenue")

    def tile(period):
        return seen(c, d, period)["tiles"][0]

    year = tile("this_year")
    assert year["value"] == revenue(12, 22) and year["change"]["kind"] == "this_year"
    assert year["change"]["previous"] == revenue(0, 10)
    assert year["change"]["percent"] == pytest.approx((revenue(12, 22) / revenue(0, 10) - 1) * 100)
    month = tile("2026-03")
    assert month["value"] == revenue(14, 14) and month["change"]["previous"] == revenue(13, 13)
    # The year up to it stands beside it, and it is the one marked.
    assert len(month["points"]) == 12 and month["mark"] == "2026-03-01" == month["points"][-1][0]
    assert tile("all")["value"] == revenue(0, 22) and tile("all")["change"] is None
    empty = tile("2020-01")
    assert empty["problem"] == "empty" and empty["points"] == []
    assert tile("last_year")["value"] == revenue(0, 11)


def test_years_quarters_and_own_dates(c):
    d = made(c, "revenue", "budget", "per-customer")

    def tiles(period):
        return seen(c, d, period)["tiles"]

    year = tiles("2025")[0]
    assert year["value"] == revenue(0, 11) and (year["from"], year["to"]) == ("2025-01-01", "2026-01-01")
    quarter, budget, per = tiles("2026-Q2")
    assert quarter["value"] == revenue(15, 17) and len(quarter["points"]) == 3
    assert (quarter["change"]["kind"], quarter["change"]["previous"]) == ("quarter", revenue(12, 14))
    assert budget["value"] == 15.0 and sum(b[1] for b in per["bars"]) == quarter["value"]
    # The running quarter is held against the same number of whole months of the one before.
    assert tiles("2026-Q4")[0]["change"]["previous"] == revenue(18, 19)
    # Dates in the middle of a month, over rows per month: whole months, and the tile says which.
    own, budget, _ = tiles("2026-02-10_2026-04-20")
    assert own["value"] == revenue(13, 15) and (own["from"], own["to"]) == ("2026-02-01", "2026-05-01")
    assert own["change"]["previous"] == revenue(1, 3)
    assert budget["value"] == 14.0 + 15.0
    assert seen(c, d, "2026-Q2")["period"]["kind"] == "quarter"
    assert {t["problem"] for t in tiles("2019")} == {"empty"}


def test_own_dates_are_exact_where_a_row_has_a_day(shop):
    from havn.engine.dashboards.figure import in_steps
    from havn.engine.dashboards.reader import Reader
    from havn.engine.semantic import load_metrics

    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA gold; CREATE TABLE gold.sales AS SELECT DATE '2026-01-01' + INTERVAL (i) DAY AS month, "
                 "'Al' AS customer, 1 AS revenue, 0 AS cost FROM range(100) t(i)")
    reader = Reader(conn, ANSWERS[0], load_metrics(shop["project"])[0], {"username": "x", "role": "admin"})
    got = in_steps(reader, reader.series("month"), windows.resolve("2026-01-15_2026-02-03", TODAY, D(2026, 4, 1)))
    assert got["value"] == 20 and [v for _, v in got["points"]] == [17, 3]
    assert (got["from"], got["to"]) == (D(2026, 1, 15), D(2026, 2, 4))


def test_yesterday_is_read_day_by_day_and_a_number_per_month_says_it_is_of_the_month(c, shop):
    from havn.engine.dashboards.figure import figure_of_tile, in_steps
    from havn.engine.dashboards.reader import Reader
    from havn.engine.semantic import load_metrics

    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA gold; CREATE TABLE gold.sales AS SELECT DATE '2026-11-01' + INTERVAL (i) DAY AS month, "
                 "'Al' AS customer, i AS revenue, 0 AS cost FROM range(39) t(i)")
    reader = Reader(conn, ANSWERS[0], load_metrics(shop["project"])[0], {"username": "x", "role": "admin"})
    rows = reader.series("month")
    # The data is of 1 November to 9 December.
    for today, value, before in ((D(2026, 12, 10), 38, 31), (D(2026, 12, 9), 37, 30)):
        got = in_steps(reader, rows, windows.resolve("yesterday", today, None))
        assert (got["value"], got["change"]["previous"], got["whole_only"]) == (value, before, None)
    conn.execute("CREATE OR REPLACE TABLE gold.sales AS SELECT DATE '2026-10-01' + INTERVAL (i) MONTH AS month, "
                 "'Al' AS customer, i AS revenue, 0 AS cost FROM range(3) t(i)")
    got = in_steps(reader, reader.series("month"), windows.resolve("yesterday", D(2026, 12, 10), None))
    assert (got["whole_only"], got["value"], got["from"], got["to"]) == ("month", 2, D(2026, 12, 1), D(2027, 1, 1))
    assert "change" not in got
    got = figure_of_tile(reader, "line", reader.series("month"), windows.resolve("yesterday", D(2026, 12, 10), None), shop["project"], "en", today=D(2026, 12, 10))
    assert got["so_far"] == {"day": None}, "the month it is of is not over, and that is said beside the number"
    d = made(c, "revenue")
    assert seen(c, d, "2026-02-01_2026-04-30")["tiles"][0]["whole_only"] is None
    assert seen(c, d, "2026-02-10_2026-04-30")["tiles"][0]["whole_only"] == "month"


def test_what_is_added_up_over_all_dates_says_which(c):
    whole = ok(c.get("/api/simple/answers/by-customer?locale=en"))["headline"]
    assert [d[:10] for d in whole["held"]] == ["2025-01-01", "2026-12-01"]
    # What is owed now is no sum over dates.
    assert ok(c.get("/api/simple/answers/standing?locale=en"))["headline"]["held"] is None
    assert ok(c.get("/api/simple/answers/revenue?locale=en"))["headline"]["held"] is None


def test_a_period_finer_than_the_answer(c):
    d = made(c, "per-year", "budget")
    year, budget = seen(c, d, "2026-03")["tiles"]
    # Rows per month are there behind the answer per year, so one month of it can be shown.
    assert year["in_period"] and year["value"] == revenue(14, 14) and year["grain"] == "month"
    # A row per quarter holds nothing about March alone.
    assert not budget["in_period"] and budget["value"] == 17.0 and budget["from"] == "2026-10-01"
    # Twelve months of quarters are four of them, with the one that is running.
    assert seen(c, d)["tiles"][1]["value"] == 14 + 15 + 16 + 17


def stepped(c, slug: str, step: str) -> tuple[str, str]:
    d = made(c, slug)
    tile = seen(c, d)["tiles"][0]["id"]
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{tile}", json={"step": step}))
    return d, tile


def test_a_monthly_answer_shown_per_year(c):
    d, tile = stepped(c, "margin", "year")
    got = seen(c, d, "all")["tiles"][0]
    assert (got["step"], got["steps"], got["grain"], got["in_period"]) == ("year", ["month", "quarter", "year"], "year", True)

    def margin(first, last):
        cost = sum((100 * n + m) * (0.9 if n == 2 else 0.5) for m in range(first, last + 1) for n in (1, 2, 3))
        return pytest.approx(100 * (1 - cost / revenue(first, last)))

    # A share over a year is the share of the sums. The year so far is held against the same months of the last one.
    assert got["points"] == [["2025-01-01", margin(0, 11)], ["2026-01-01", margin(12, 22)]]
    assert got["value"] == margin(12, 22) and (got["from"], got["to"], got["mark"]) == ("2026-01-01", "2026-12-01", "2026-01-01")
    assert got["change"]["previous"] == margin(0, 10) and got["change"]["then"] == ["2025-01-01", "2025-12-01"]
    # Twelve months are not years: the tile keeps what it shows and says that the period does not reach it.
    last12 = seen(c, d)["tiles"][0]
    assert last12["points"] == got["points"] and last12["value"] == got["value"] and not last12["in_period"]
    last = seen(c, d, "last_year")["tiles"][0]
    assert last["points"] == got["points"][:1] and last["value"] == margin(0, 11) and last["change"] is None
    # One month can still be looked into.
    month = seen(c, d, "2026-03")["tiles"][0]
    assert month["grain"] == "month" and month["value"] == margin(14, 14)
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{tile}", json={"form": "table"}))
    assert [r[0][:10] for r in seen(c, d, "all")["tiles"][0]["table"]["rows"]] == ["2026-01-01", "2025-01-01"]
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{tile}", json={"step": "month"}))
    assert seen(c, d)["tiles"][0]["grain"] == "month"


def test_other_lengths_of_time(c):
    d, tile = stepped(c, "revenue", "quarter")
    got = seen(c, d)["tiles"][0]
    # Four quarters, and the last of them is the one that is running: the newest months are not left out.
    assert got["grain"] == "quarter" and got["points"][-1] == ["2026-10-01", revenue(21, 22)]
    assert len(got["points"]) == 4 and got["value"] == revenue(12, 22)
    # It says how far that one has come, and holds the same months of the two years against each other.
    assert got["unfinished"] == {"at": "2026-10-01", "until": "2026-12-01", "day": None} and (got["from"], got["to"]) == ("2026-01-01", "2026-12-01")
    assert (got["change"]["previous"], got["change"]["then"]) == (revenue(0, 10), ["2025-01-01", "2025-12-01"])
    assert seen(c, d, "2026-Q2")["tiles"][0]["unfinished"] is None
    assert seen(c, d, "all")["tiles"][0]["points"][-1] == ["2026-10-01", revenue(21, 22)]
    # An answer that is per year already is not shown per month because the period is twelve of them.
    d = made(c, "per-year")
    got = seen(c, d)
    assert got["tiles"][0]["points"] == [["2025-01-01", revenue(0, 11)], ["2026-01-01", revenue(12, 22)]]
    assert got["tiles"][0]["value"] == revenue(12, 22) and got["period"]["last"] == "2026-11-01"
    for slug, step in (("revenue", "day"), ("per-year", "month"), ("owed", "year")):
        d = made(c, slug)
        tile = seen(c, d)["tiles"][0]
        assert c.patch(f"/api/simple/dashboards/{d}/tiles/{tile['id']}", json={"step": step}).status_code == 400
    assert tile["steps"] == [] and tile["step"] is None


def test_a_running_year_is_not_held_against_a_whole_one(c):
    got = seen(c, made(c, "yearly-rows"), "all")["tiles"][0]
    assert got["value"] == 6.0 and got["change"] is None and len(got["points"]) == 3


def test_a_split_adds_up_to_the_figure_above_it(c):
    d, tile = stepped(c, "per-customer", "year")
    got = seen(c, d, "all")["tiles"][0]
    assert got["value"] == revenue(12, 22) == sum(b[1] for b in got["bars"])
    # As a table every year has its own rows, newest first.
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{tile}", json={"form": "table"}))
    rows = seen(c, d, "all")["tiles"][0]["table"]["rows"]
    assert [r[0][:4] for r in rows] == ["2026"] * 3 + ["2025"] * 3
    assert sum(r[-1] for r in rows[:3]) == revenue(12, 22) and sum(r[-1] for r in rows[3:]) == revenue(0, 11)


def test_a_tile_holds_every_number_of_its_answer(c):
    d = made(c, "both")
    (t,) = seen(c, d)["tiles"]
    assert t["form"] == "column" and "bars" not in t["forms"]
    # A percentage cannot be stacked on an amount.
    assert "stacked" not in t["forms"]
    assert [(a["metric"], a["unit"]) for a in t["also"]] == [("cost", None), ("margin", "%")]
    p = t["picture"]
    assert [(s["name"], s["panel"]) for s in p["series"]] == [("revenue", 0), ("cost", 0), ("margin", 1)]
    # The figures are the drawn months added up; a percentage is worked out again.
    income, cost = (sum(r[i] for r in p["rows"]) for i in (1, 2))
    assert t["value"] == income == revenue(11, 22) and t["also"][0]["value"] == cost
    assert t["also"][1]["value"] == pytest.approx(100 * (income - cost) / income)


def test_a_split_over_time_adds_up_to_the_figure(c):
    d = made(c, "split")
    (t,) = seen(c, d)["tiles"]
    assert t["form"] == "stacked" and t["picture"]["split"] == "customer"
    assert sum(sum(r[1:]) for r in t["picture"]["rows"]) == t["value"] == revenue(11, 22)
    one = f"/api/simple/dashboards/{d}/tiles/{t['id']}"
    for form in ("lines", "grouped", "stacked100", "pie", "bars"):
        ok(c.patch(one, json={"form": form}))
        assert seen(c, d)["tiles"][0]["form"] == form


def test_the_number_of_rows_is_chosen_and_kept(c):
    d = made(c, "per-customer")
    (t,) = seen(c, d)["tiles"]
    assert t["rows"] is None and t["bar_order"] == "desc" and t["bar_count"] == 3
    one = f"/api/simple/dashboards/{d}/tiles/{t['id']}"
    ok(c.patch(one, json={"rows": 2}))
    t = seen(c, d)["tiles"][0]
    assert t["rows"] == 2 and t["bar_count"] == 3
    ok(c.patch(one, json={"form": "table"}))
    assert seen(c, d)["tiles"][0]["rows"] == 2
    ok(c.patch(one, json={"rows": 0}))
    assert seen(c, d)["tiles"][0]["rows"] is None
    ok(c.patch(one, json={"rows": 9999}))
    assert seen(c, d)["tiles"][0]["rows"] == forms.MAX_ROWS


def test_a_title_follows_the_length_of_time():
    assert forms.title_per("Bruttofortjeneste per varegruppe og måned", "month", "year", "nb") == "Bruttofortjeneste per varegruppe og år"
    assert forms.title_per("Omsetning per kunde per måned", "month", "quarter", "nb") == "Omsetning per kunde per kvartal"
    assert forms.title_per("Revenue per month", "month", "month", "en") == "Revenue per month"


def test_a_table_tile_and_a_locale(c):
    d = made(c, "per-customer")
    tile = seen(c, d)["tiles"][0]["id"]
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{tile}", json={"form": "table"}))
    got = ok(c.get(f"/api/simple/dashboards/{d}?locale=nb"))["tiles"][0]
    assert got["title"] == "Revenue per customer nb"
    assert [(x["name"], x.get("label")) for x in got["table"]["columns"]] == [("customer", None), ("revenue", "Omsetning")]
    assert got["table"]["rows"][0] == ["Cy", revenue(11, 22, [3])]


def test_a_tile_that_fails_says_so_and_the_others_show(c, shop):
    a = ANSWERS[0] | {"slug": "short-lived"}
    answers._write(answers._path(shop["project"], "short-lived"), a)
    d = made(c, "broken", "short-lived", "owed")
    answers.delete_answer(shop["project"], "short-lived")
    got = seen(c, d)["tiles"]
    assert [t["problem"] for t in got] == ["failed", "deleted", None]
    assert got[1]["trust"] is None and got[1]["value"] is None
    # In the editor the same widgets carry an error, and one of them can still be taken away.
    results = ok(c.post(f"/api/dashboards/{d}/query-batch", json={}))["results"]
    assert "deleted" in results[got[1]["id"]]["error"] and results[got[0]["id"]]["error"]
    assert results[got[2]["id"]]["rows"] == [["Al", 10.0], ["Bo", -4.0]]
    ok(c.delete(f"/api/simple/dashboards/{d}/tiles/{got[1]['id']}"))


def test_what_is_checked_is_said(c):
    d = made(c, "revenue", "owed")
    rev, owed = (t["trust"] for t in seen(c, d)["tiles"])
    assert [k["id"] for k in rev["checks"]] == ["answer_runs", "control_ledger"] and not rev["stale"]
    assert owed["checks"] == [] and owed["stale"]
    assert rev["refresh"] == {"running": False, "failed": False}
    results = ok(c.post(f"/api/dashboards/{d}/query-batch", json={}))["results"]
    assert [r["tile"]["checked"] for r in results.values()] == ["source", "none"]


# ---------------------------------------------------------------------------
# One dashboard, both views
# ---------------------------------------------------------------------------


def widget(c, d, **body):
    return ok(c.post(f"/api/dashboards/{d}/widgets", json={"position": {"x": 1, "y": 30, "w": 8, "h": 5}, **body}))


def test_the_simple_view_shows_what_engineers_made(c):
    d = ok(c.post("/api/dashboards", json={"name": "Made there"}))["id"]
    y = iter(range(1, 99, 5))

    def at():
        return {"position": {"x": 1, "y": next(y), "w": 8, "h": 5}}

    widget(c, d, widget_type="chart", chart_type="bar", title="By hand", **at(),
           sql_query="SELECT customer, sum(revenue) AS r FROM gold.sales GROUP BY 1 ORDER BY 1",
           config={"_visual": {"table": "x"}, "options_sql": "SELECT 1"})
    widget(c, d, widget_type="text", config={"content": "## Hello"}, **at())
    widget(c, d, widget_type="divider", **at())
    widget(c, d, widget_type="table", title="Bad", sql_query="SELECT nope FROM gold.nope", **at())
    widget(c, d, widget_type="kpi", source="metric", source_ref="margin", **at())
    chart, text, bad, metric = seen(c, d)["tiles"]
    assert chart["source"] == "sql" and chart["forms"] == [] and chart["trust"] is None
    # The builder's state stays in the engineer view: only that it named the columns comes along.
    assert chart["config"] == {"_visual": {"columnDisplayNames": {}, "table": True}}
    assert chart["result"]["rows"][0][0] == "Al" and "SELECT" not in str(chart)
    assert text["text"] == "## Hello" and bad["problem"] == "failed"
    assert metric["form"] == "figure" and metric["value"] and metric["trust"]["checks"] == []
    assert c.patch(f"/api/simple/dashboards/{d}/tiles/{chart['id']}", json={"form": "table"}).status_code == 400
    # Moving a tile keeps the divider after the text it stood behind.
    ok(c.patch(f"/api/simple/dashboards/{d}", json={"order": [bad["id"], text["id"], chart["id"], metric["id"]]}))
    now = ok(c.get(f"/api/dashboards/{d}"))
    order = sorted(now["widgets"], key=lambda w: (w["position"]["y"], w["position"]["x"]))
    assert [w["widget_type"] for w in order] == ["table", "text", "divider", "chart", "kpi"]


def test_a_chart_an_engineer_made_follows_the_period_on_its_date_column(c):
    d = ok(c.post("/api/dashboards", json={"name": "Dated"}))["id"]
    per = "SELECT customer, sum(revenue)::DOUBLE AS r FROM gold.sales GROUP BY 1 ORDER BY 1"
    widget(c, d, widget_type="chart", chart_type="bar", title="Follows", sql_query=per, config={"periodColumn": "month"})
    widget(c, d, widget_type="chart", chart_type="bar", title="Does not", sql_query=per)
    widget(c, d, widget_type="chart", chart_type="bar", title="No such column", sql_query=per,
           config={"periodColumn": "nope"})
    page = seen(c, d)
    follows, not_, wrong = page["tiles"]
    # Nothing but SQL on the page: its own dates say how far the data goes. The last twelve months end in November 2026.
    assert (page["period"]["first"], page["period"]["last"]) == ("2025-01-01", "2026-11-01")
    assert follows["in_period"] and (follows["from"], follows["to"]) == ("2025-12-01", "2026-12-01")
    assert follows["result"]["rows"] == [["Al", revenue(11, 22, (1,))], ["Bo", revenue(11, 22, (2,))], ["Cy", revenue(11, 22, (3,))]]
    assert "periodColumn" not in follows["config"]
    assert not not_["in_period"] and not_["result"]["rows"][0] == ["Al", revenue(0, 22, (1,))]
    assert not wrong["in_period"] and wrong["problem"] is None and wrong["result"]["rows"] == not_["result"]["rows"]
    one = seen(c, d, "2025-03")["tiles"][0]
    assert one["result"]["rows"][0] == ["Al", 102.0] and (one["from"], one["to"]) == ("2025-03-01", "2025-04-01")
    assert seen(c, d, "all")["tiles"][0]["result"]["rows"] == not_["result"]["rows"]
    # The engineer view reads the same numbers, and is told the dates.
    w = ok(c.get(f"/api/dashboards/{d}"))["widgets"][0]
    got = ok(c.post(f"/api/dashboards/{d}/widgets/{w['id']}/query", json={}))
    assert got["rows"] == follows["result"]["rows"] and got["tile"]["from"] == "2025-12-01"


def test_the_dates_of_a_widget_with_sql_are_those_that_were_picked(c):
    d = ok(c.post("/api/dashboards", json={"name": "Picked"}))["id"]
    ok(c.put(f"/api/dashboards/{d}", json={"filters": [{"id": "a", "type": "date_range", "column": "month"}]}))
    w = widget(c, d, widget_type="kpi", sql_query="SELECT sum(revenue)::DOUBLE AS r FROM gold.sales", config={"periodColumn": "month"})
    other = widget(c, d, widget_type="chart", chart_type="bar", sql_query="SELECT month, sum(revenue)::DOUBLE AS r FROM gold.sales GROUP BY 1")

    def dates(**body):
        got = ok(c.post(f"/api/dashboards/{d}/widgets/{w['id']}/query", json={"period": "2026", **body}))
        return got["tile"]["from"], got["tile"]["to"], got["rows"][0][0]

    assert dates() == ("2026-01-01", "2027-01-01", revenue(12, 22))
    march = [{"widget": other["id"], "column": "month", "value": "2026-03-01"}]
    assert dates(click=march) == ("2026-03-01", "2026-04-01", revenue(14, 14))
    # The builder calls a date shown per month by both, and that name says nothing of the date this one follows.
    per = widget(c, d, widget_type="chart", chart_type="bar", sql_query="SELECT date_trunc('month', month) AS day_month, sum(revenue)::DOUBLE AS r FROM gold.sales GROUP BY 1")
    assert dates(click=[{"widget": per["id"], "column": "day_month", "value": "2026-03-01 00:00:00"}]) == ("2026-03-01", "2026-04-01", revenue(14, 14))
    assert dates(filters={"month": {"from": "2026-02-01", "to": "2026-03-31"}}) == ("2026-02-01", "2026-04-01", revenue(13, 14))


def test_the_number_stands_first_and_its_change_beside_it():
    from havn.engine.dashboards.measure import measure_first

    now = {"metric": "now", "label": "Revenue this year", "unit": "kr", "value": 120.0}
    then = {"metric": "then", "label": "Revenue last year", "unit": "kr", "value": 100.0}
    got = measure_first({"value": 20.0, "also": [now, then]}, "Change from last year", "kr")
    assert (got["value"], got["metric"], got["called"], got["also"]) == (120.0, "now", "revenue this year", [])
    assert (got["change"]["percent"], got["change"]["previous"], got["change"]["label"]) == (20.0, 100.0, "Revenue last year")
    assert measure_first({"value": 20.0, "also": [now, then]}, "Growth", "%")["value"] == 120.0
    # The figure is the number itself: only the year before moves up beside it.
    margin = {"metric": "m", "label": "Margin i fjor", "unit": "%", "value": 40.0}
    got = measure_first({"value": 39.0, "also": [margin]}, "Margin", "%")
    assert "value" not in got and got["change"]["difference"] == -1.0 and got["also"] == []
    # A result is worked out from the revenue and the costs, and is not how far either has moved.
    costs = {"metric": "c", "label": "Costs", "unit": "kr", "value": 100.0}
    assert measure_first({"value": 20.0, "also": [now, costs]}, "Result", "kr") == {}
    assert measure_first({"value": 20.0, "also": [{**costs, "label": "Budget last year"}, now]}, "Result", "kr") == {}


def test_somebody_puts_their_name_to_the_numbers_until_they_are_worked_out_in_another_way(c, shop):
    d = ok(c.post("/api/dashboards", json={"name": "Signed"}))["id"]
    w = widget(c, d, widget_type="kpi", title="Sum", sql_query="SELECT sum(revenue)::DOUBLE AS r FROM gold.sales")
    assert seen(c, d)["signed"] is None
    ok(c.patch(f"/api/simple/dashboards/{d}", json={"checked": True}))
    name = seen(c, d)["signed"]
    assert name["holds"] and name["name"] and name["at"].endswith("Z")
    # What it looks like and where it stands is not how it is worked out.
    ok(c.put(f"/api/dashboards/{d}/widgets/{w['id']}", json={"title": "All of it", "config": {"suffix": " kr"}}))
    ok(c.post("/api/simple/dashboards/%s/tiles" % d, json={"text": "Hello"}))
    assert seen(c, d)["signed"]["holds"]
    # Nobody else's name can be written there, and a copy has not been checked by anybody.
    ok(c.put(f"/api/dashboards/{d}", json={"settings_changes": {"checked": {"name": "Somebody", "at": "2026-01-01"}}}))
    ok(c.put(f"/api/dashboards/{d}", json={"settings": {"checked": {"name": "Somebody", "at": "2026-01-01"}}}))
    assert seen(c, d)["signed"] == name
    assert seen(c, ok(c.post(f"/api/dashboards/{d}/clone?name=Copy"))["id"])["signed"] is None
    ok(c.put(f"/api/dashboards/{d}/widgets/{w['id']}", json={"sql_query": "SELECT sum(cost)::DOUBLE AS r FROM gold.sales"}))
    assert seen(c, d)["signed"] == {**name, "holds": False}
    ok(c.patch(f"/api/simple/dashboards/{d}", json={"checked": False}))
    assert seen(c, d)["signed"] is None


def test_a_name_on_the_page_goes_back_when_a_model_behind_is_changed(tmp_path):
    from havn.engine.dashboards import signed

    (tmp_path / "transform" / "gold").mkdir(parents=True)
    (tmp_path / "transform" / "silver").mkdir()
    (tmp_path / "transform" / "gold" / "sales.sql").write_text("SELECT * FROM silver.lines\n")
    behind = tmp_path / "transform" / "silver" / "lines.sql"
    behind.write_text("SELECT 1 AS revenue\n")
    d = {"settings": {}, "widgets": [{"id": "a", "widget_type": "kpi", "source": "sql", "sql_query": "SELECT sum(revenue) FROM gold.sales", "config": {}}]}
    was = signed.behind(d, tmp_path, {})
    d["settings"]["checked"] = {"name": "Kari", "at": "2026-12-01T10:00:00Z", "of": was}
    assert signed.state(d, tmp_path, {}) == {"name": "Kari", "at": "2026-12-01T10:00:00Z", "holds": True}
    behind.write_text("SELECT 2 AS revenue\n")
    assert not signed.state(d, tmp_path, {})["holds"]


def test_a_model_with_fewer_months_than_the_period_says_so(c):
    d = ok(c.post("/api/dashboards", json={"name": "Short"}))["id"]
    sql = "SELECT sum(revenue)::DOUBLE AS r FROM (SELECT * FROM gold.sales WHERE month >= DATE '2026-01-01') s"
    w = widget(c, d, widget_type="kpi", sql_query=sql, config={"periodColumn": "month"})

    def covers(period):
        return ok(c.post(f"/api/dashboards/{d}/widgets/{w['id']}/query", json={"period": period}))["tile"]["covers"]

    assert covers("2025-12-01_2026-11-30") == "The numbers here are for January 2026 to November 2026 only."
    assert covers("2026-05") is None
    # The month that is running is not missing yet.
    assert covers("2026") is None
    assert seen(c, d, "2025-12-01_2026-11-30")["tiles"][0]["covers"] == covers("2025-12-01_2026-11-30")


def test_the_preview_shows_the_number_the_dashboard_will_show(c, shop):
    d = ok(c.post("/api/dashboards", json={"name": "Tried"}))["id"]
    other = widget(c, d, widget_type="chart", chart_type="bar", sql_query="SELECT customer, sum(revenue)::DOUBLE AS r FROM gold.sales GROUP BY 1")
    draft = {"widget_type": "kpi", "sql_query": "SELECT sum(revenue)::DOUBLE AS r FROM gold.sales", "config": {"periodColumn": "month"}}
    bo = {"click": [{"widget": other["id"], "column": "customer", "value": "Bo"}], "period": "2026-03"}
    got = ok(c.post(f"/api/dashboards/{d}/preview", json={**draft, **bo}))
    assert got["rows"] == [[revenue(14, 14, (2,))]] and got["tile"]["from"] == "2026-03-01"
    w = widget(c, d, **draft)
    assert ok(c.post(f"/api/dashboards/{d}/widgets/{w['id']}/query", json=bo))["rows"] == got["rows"]
    # A draft of a saved widget leaves the saved one alone.
    ok(c.post(f"/api/dashboards/{d}/preview", json={**draft, "widget_id": w["id"], "sql_query": "SELECT 1 AS one"}))
    assert ok(c.post(f"/api/dashboards/{d}/widgets/{w['id']}/query", json=bo))["rows"] == got["rows"]
    wrong = c.post(f"/api/dashboards/{d}/preview", json={**draft, "sql_query": "SELECT nope FROM gold.sales"})
    assert wrong.status_code == 400 and "nope" in wrong.text


def test_the_editor_is_told_which_columns_share_an_axis(c):
    d = made(c, "per-customer")
    w = widget(c, d, widget_type="chart", chart_type="stacked", source="answer", source_ref="per-customer")
    got = ok(c.post(f"/api/dashboards/{d}/widgets/{w['id']}/query", json={}))
    assert [s["name"] for s in got["tile"]["series"]] == got["columns"][1:] and len(got["columns"]) > 2
    assert {s["panel"] for s in got["tile"]["series"]} == {0}


def test_the_editor_adds_and_filters_an_answer(c):
    d = made(c, "per-customer")
    ok(c.put(f"/api/dashboards/{d}", json={"filters": [
        {"id": "a", "type": "dropdown", "column": "customer"}, {"id": "b", "type": "date_range", "column": "month"},
        {"id": "c", "type": "dropdown", "column": "product"}]}))
    w = widget(c, d, widget_type="chart", chart_type="line", source="answer", source_ref="revenue")
    assert (w["source"], w["source_ref"], w["sql_query"]) == ("answer", "revenue", None)

    def result(**body):
        return ok(c.post(f"/api/dashboards/{d}/widgets/{w['id']}/query", json=body))

    got = result()
    assert got["columns"] == ["month", "revenue"] and len(got["rows"]) == 12 and got["tile"]["period"] == "last12"
    got = result(filters={"customer": "Bo", "month": {"from": "2025-02-01", "to": "2025-03-31"}, "product": "x"})
    assert got["rows"] == [["2025-02-01", 201.0], ["2025-03-01", 202.0]]
    assert got["tile"]["unfiltered"] == ["product"]
    assert len(result(period="all")["rows"]) == 23
    assert c.post(f"/api/dashboards/{d}/widgets/{w['id']}/query", json={"period": "x"}).status_code == 400
    small = {"widget_type": "kpi", "position": {"x": 1, "y": 1, "w": 1, "h": 1}}
    for source in ({"source": "answer"}, {"source": "answer", "source_ref": "../../etc"}):
        assert c.post(f"/api/dashboards/{d}/widgets", json={**small, **source}).status_code == 400


def test_a_cached_answer_follows_its_definition(c, shop):
    a = ANSWERS[0] | {"slug": "cached"}
    answers._write(answers._path(shop["project"], "cached"), a)
    d = made(c)
    w = widget(c, d, widget_type="kpi", source="answer", source_ref="cached", cache_ttl=600)
    url = f"/api/dashboards/{d}/widgets/{w['id']}/query"
    first = ok(c.post(url, json={}))
    assert first["rows"] == [[revenue(11, 22)]] and ok(c.post(url, json={})) == first
    only_al = {**a["spec"], "filters": [{"dimension": "customer", "op": "=", "value": "Al"}]}
    answers.update_answer(shop["project"], "cached", spec=only_al)
    assert ok(c.post(url, json={}))["rows"] == [[revenue(11, 22, [1])]]


def test_copies_hold_references(c):
    d = made(c, "revenue", "margin", title="Original")
    exported = ok(c.get(f"/api/dashboards/{d}/export"))
    assert {(w["source"], w["source_ref"], w["sql_query"]) for w in exported["widgets"]} == {
        ("answer", "revenue", None), ("answer", "margin", None)}
    for new in (ok(c.post(f"/api/dashboards/{d}/clone?name=Again")),
                ok(c.post("/api/dashboards/import", json={k: exported[k] for k in ("dashboard", "widgets")}))):
        assert [t["value"] for t in seen(c, new["id"])["tiles"]] == [t["value"] for t in seen(c, d)["tiles"]]
    before = len(ok(c.get("/api/dashboards")))
    bad = [{**exported["widgets"][0], "source_ref": "a b"}]
    assert c.post("/api/dashboards/import", json={"dashboard": {"name": "Bad"}, "widgets": bad}).status_code == 400
    assert len(ok(c.get("/api/dashboards"))) == before


# ---------------------------------------------------------------------------
# Who may see and change what
# ---------------------------------------------------------------------------


def test_reading_and_changing_need_their_permission(c, shop):
    d = made(c, "revenue")
    tile = seen(c, d)["tiles"][0]["id"]
    at = f"/api/simple/dashboards/{d}"
    for who in ("vi", "lo"):
        me = h(shop, who)
        assert seen(c, d, headers=me)["can"] == {"change": False, "ask": False, "refresh": False, "share": False}
        assert not ok(c.get("/api/simple/dashboards", headers=me))["can"]["change"]
        for r in (c.post("/api/simple/dashboards", json={"title": "x"}, headers=me),
                  c.patch(at, json={"title": "x"}, headers=me), c.delete(at, headers=me),
                  c.post(f"{at}/tiles", json={"answer": "owed"}, headers=me),
                  c.patch(f"{at}/tiles/{tile}", json={"size": "small"}, headers=me),
                  c.delete(f"{at}/tiles/{tile}", headers=me)):
            assert r.status_code == 403
    can = seen(c, d, headers=h(shop, "ed"))["can"]
    assert can["change"] and can["ask"] and can["refresh"]
    c.headers.pop("Authorization")
    assert c.get(at).status_code == 401 and c.get("/api/simple/dashboards").status_code == 401


def test_a_locked_user_does_not_get_what_engineers_keep(c, shop):
    d = ok(c.post("/api/dashboards", json={"name": "Internal"}))["id"]
    widget(c, d, widget_type="table", title="Raw", sql_query="SELECT * FROM gold.sales")
    lo = h(shop, "lo")
    assert c.get(f"/api/simple/dashboards/{d}", headers=lo).status_code == 404
    assert d not in [x["id"] for x in ok(c.get("/api/simple/dashboards", headers=lo))["dashboards"]]
    assert c.get(f"/api/dashboards/{d}", headers=lo).status_code == 403
    assert seen(c, d, headers=h(shop, "vi"))["tiles"]
    # With an answer on it, it is meant for the simple view.
    widget(c, d, widget_type="kpi", source="answer", source_ref="revenue")
    assert len(seen(c, d, headers=lo)["tiles"]) == 2


def test_an_engineer_shows_a_dashboard_to_a_locked_user(c, shop):
    d = ok(c.post("/api/dashboards", json={"name": "Shown"}))["id"]
    w = widget(c, d, widget_type="chart", chart_type="bar", title="Per customer",
               sql_query="SELECT customer, sum(revenue) AS r FROM gold.sales GROUP BY 1 ORDER BY 1")
    lo, at = h(shop, "lo"), f"/api/simple/dashboards/{d}"

    def listed() -> bool:
        return d in [x["id"] for x in ok(c.get("/api/simple/dashboards", headers=lo))["dashboards"]]

    # Only the switch itself opens it: other settings, and a value that is not true, do not.
    for settings in ({"darkMode": True}, {"show_in_simple": "yes"}, {"show_in_simple": False}):
        ok(c.put(f"/api/dashboards/{d}", json={"settings": settings}))
        assert c.get(at, headers=lo).status_code == 404 and not listed()
    ok(c.put(f"/api/dashboards/{d}", json={"settings": {"darkMode": True, "show_in_simple": True}}))
    [tile] = seen(c, d, headers=lo)["tiles"]
    assert listed() and tile["source"] == "sql" and tile["chart_type"] == "bar" and tile["result"]["rows"]
    # It is still the engineer's page: nothing here lays it out again, and the engineer view stays closed to them.
    assert "simple" not in ok(c.get(f"/api/dashboards/{d}"))["settings"]
    assert c.get(f"/api/dashboards/{d}", headers=lo).status_code == 403
    assert seen(c, d, headers=lo)["can"] == {"change": False, "ask": False, "refresh": False, "share": False}

    # What is changed in the editor is what they see next.
    ok(c.put(f"/api/dashboards/{d}/widgets/{w['id']}", json={
        "chart_type": "line", "title": "Revenue per customer",
        "sql_query": "SELECT customer, sum(revenue) AS r FROM gold.sales GROUP BY 1 ORDER BY 1 LIMIT 2"}))
    [tile] = seen(c, d, headers=lo)["tiles"]
    assert (tile["chart_type"], tile["title"], len(tile["result"]["rows"])) == ("line", "Revenue per customer", 2)

    # A template is never shown, and switching it off closes the dashboard again.
    ok(c.put(f"/api/dashboards/{d}", json={"is_template": True}))
    assert c.get(at, headers=lo).status_code == 404
    ok(c.put(f"/api/dashboards/{d}", json={"is_template": False, "settings": {"darkMode": True}}))
    assert c.get(at, headers=lo).status_code == 404 and not listed()


def test_what_an_engineer_changes_on_a_dashboard_made_here_shows_here(c):
    d = made(c, "revenue", "per-customer")
    first, second = (t["id"] for t in seen(c, d)["tiles"])
    # The editor saves the form as a widget and a chart type, a name, and a place on its grid.
    ok(c.put(f"/api/dashboards/{d}/widgets/{first}", json={"widget_type": "kpi", "chart_type": None, "title": "Money in"}))
    ok(c.patch(f"/api/dashboards/{d}/widgets/positions", json={"positions": [
        {"id": second, "position": {"x": 1, "y": 1, "w": 16, "h": 5}},
        {"id": first, "position": {"x": 17, "y": 1, "w": 8, "h": 4}}]}))
    tiles = seen(c, d)["tiles"]
    assert [(t["id"], t["size"]) for t in tiles] == [(second, "wide"), (first, "small")]
    assert (tiles[1]["form"], tiles[1]["title"], tiles[1]["named"]) == ("figure", "Money in", True)


@pytest.fixture
def policies(c):
    from havn.server.deps import get_shared_conn

    yield get_shared_conn
    cur = get_shared_conn().cursor()
    for table in ("masking_policies", "row_policies"):
        cur.execute(f"DELETE FROM _havn.{table}")
    cur.close()


@pytest.mark.parametrize("way", ["bars", "bar", "treemap", "funnel", "pie", "donut", "table"])
def test_the_rows_without_a_name_are_behind_the_mark_that_is_called_empty(c, way):
    d = made(c, "rated")
    t = seen(c, d)["tiles"][0]
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{t['id']}", json={"form": way}))
    drawn = seen(c, d)["tiles"][0].get("made")
    if drawn and way != "table":
        assert [r[0] for r in drawn["rows"]] == ["4", None, "1"]
    # "empty" is what a series without a name is called in a chart with several.
    for pressed in (None, "empty"):
        got = ok(c.post(f"/api/simple/dashboards/{d}/tiles/{t['id']}/rows?locale=en",
                        json={"mark": {"column": "rating", "value": pressed}, "period": "all"}))
        rows = got["table"]["rows"] if "table" in got else got["rows"]
        assert sorted(r[-1] for r in rows) == [7, 20]


@pytest.mark.parametrize("filtered", [None, "toggle", "dropdown", "multi_select"])
def test_a_press_on_yes_no_or_empty_is_followed_in_both_languages(c, filtered):
    d = made(c, "per-paid", "per-city")
    if filtered:
        ok(c.put(f"/api/dashboards/{d}", json={"filters": [{"id": "f", "label": "Paid", "type": filtered, "column": "paid"}]}))
    first = seen(c, d)["tiles"][0]["id"]

    def cities(value, locale="nb"):
        picked = json.dumps({"filters": {}, "parameters": {}, "clicks": [{"widget": first, "column": "paid", "value": value}]})
        tile = ok(c.get(f"/api/simple/dashboards/{d}", params={"picked": picked, "locale": locale}))["tiles"][1]
        assert not tile.get("unfiltered")
        return dict(tile["bars"])

    for no in (cities("Nei"), cities("No", "en"), cities(False)):
        assert no == {"Oslo": 4}
    assert cities("Ja") == cities("Yes", "en") == cities(True) == {"Oslo": 3, "Bergen": 6}
    assert cities(None) == cities(None, "en") == {"Bergen": 5}


def test_a_list_and_a_range_on_the_same_column_both_work(c):
    d = made(c, "rated")
    both = [{"id": "l", "label": "Rating", "type": "multi_select", "column": "rating"}, {"id": "r", "label": "Range", "type": "number_range", "column": "rating"}]

    def bars(value, code=200):
        got = c.get(f"/api/simple/dashboards/{d}", params={"picked": json.dumps({"filters": {"rating": value}, "clicks": []}), "locale": "en"})
        assert got.status_code == code, got.text
        return dict(got.json()["tiles"][0]["bars"]) if code == 200 else None

    for filters in (both, both[::-1]):
        ok(c.put(f"/api/dashboards/{d}", json={"filters": filters}))
        assert bars(["\u2205", "1"]) == {None: 27, 1: 9}
        assert bars({"min": 2, "max": None}) == bars(4) == {4: 35}
        bars({"min": "much"}, 400)


def test_a_report_holds_the_answers(c):
    from havn.engine import reports
    from havn.engine.governed_query import QueryIdentity
    from havn.server.deps import get_config, get_shared_conn

    d = made(c, "revenue", "per-customer", "owed")
    report = {"id": "r", "name": "Weekly", "dashboard_id": d, "filters": {}, "parameters": {}, "formats": []}
    conn = get_shared_conn().cursor()
    data = reports.collect_report_data(conn, report, QueryIdentity("admin", "admin", "report"), get_config())
    assert [w["title"] for w in data["widgets"]] == ["Revenue", "Revenue per customer", "Owed"]
    assert data["widgets"][1]["rows"][0] == ["Cy", revenue(11, 22, [3])]
    out = reports.render_report(conn, report, data, get_config())
    assert "Revenue per customer" in out.html and "Cy" in out.text


# ---------------------------------------------------------------------------
# The front page and updating
# ---------------------------------------------------------------------------


def to_front(c, at: str, on: bool = True, **kw):
    return ok(c.put(f"/api/simple/{at}/front", json={"on": on}, **kw))


@pytest.fixture
def fronts(shop):
    kept = shop["project"] / ".havn" / "wizard" / "fronts.json"
    kept.unlink(missing_ok=True)
    yield
    kept.unlink(missing_ok=True)


def test_the_dashboard_on_the_front_page_is_each_persons_own(c, shop, fronts):
    a, b = made(c, "revenue", title="A"), made(c, "margin", title="B")

    def front(who):
        return ok(c.get("/api/simple/dashboards", headers=h(shop, who)))["front"]

    assert front("vi") is None and front("ed") is None
    # Whoever may open it may put it there, and it is on nobody else's.
    to_front(c, f"dashboards/{a}", headers=h(shop, "vi"))
    to_front(c, f"dashboards/{a}", headers=h(shop, "ed"))
    to_front(c, f"dashboards/{b}", headers=h(shop, "ed"))
    assert (front("vi"), front("ed"), front("lo")) == (a, b, None)
    # The page is kept between readers with the same rights, and the mark is not kept with it.
    for who, marked in (("vi", a), ("ed", b)):
        assert [d for d in (a, b) if ok(c.get(f"/api/simple/dashboards/{d}", headers=h(shop, who)))["front"]] == [marked]
    to_front(c, f"dashboards/{b}", on=False, headers=h(shop, "ed"))
    assert front("ed") is None
    assert not ok(c.get(f"/api/simple/dashboards/{ok(c.post(f'/api/simple/dashboards/{a}/copy', json={}))['id']}", headers=h(shop, "vi")))["front"]
    ok(c.delete(f"/api/simple/dashboards/{a}"))
    assert front("vi") is None


def test_what_was_on_the_shared_front_page_is_there_until_somebody_changes_their_own(c, shop, fronts):
    from havn.engine.dashboards import store
    from havn.engine.wizard.saved import answers
    from havn.server.deps import get_shared_conn

    a, b = made(c, "revenue", title="A"), made(c, "margin", title="B")
    cur = get_shared_conn().cursor()
    store.update_settings(cur, a, {"front": "2026-01-01"})
    cur.close()
    answers.update_answer(shop["project"], "owed", front="2026-01-02")

    def front(who):
        listed = ok(c.get("/api/simple/home", headers=h(shop, who)))["answers"]
        return ok(c.get("/api/simple/dashboards", headers=h(shop, who)))["front"], [x["slug"] for x in listed if x["front"]]

    assert front("vi") == front("ed") == (a, ["owed"])
    to_front(c, "answers/owed", on=False, headers=h(shop, "vi"))
    to_front(c, f"dashboards/{b}", headers=h(shop, "ed"))
    assert front("vi") == (a, []) and front("ed") == (b, ["owed"])
    answers.update_answer(shop["project"], "owed", front=None)


JOB = """name: {name}
targets:
  - ingest/{name}.py
"""


def test_updating_runs_each_job_once_and_says_what_failed(c, shop):
    from tests.test_simple_api import settled

    project = shop["project"]
    (project / "orchestration").mkdir(exist_ok=True)
    (project / "ingest").mkdir(exist_ok=True)
    for name, body in (("load_a", "raise RuntimeError('no contact')\n"), ("load_b", "db.execute('SELECT 1')\n")):
        (project / f"ingest/{name}.py").write_text(body)
        (project / f"orchestration/{name}.yml").write_text(JOB.format(name=name))
    before = {slug: answers.load_answer(project, slug) for slug in ("revenue", "margin", "owed")}
    try:
        for slug, job in (("revenue", "load_a"), ("margin", "load_b"), ("owed", "load_b")):
            answers._write(answers._path(project, slug), {**before[slug], "job": job})
        d = made(c, "revenue", "margin", "owed", "per-year")
        at = f"/api/simple/dashboards/{d}"
        assert seen(c, d)["refresh"] == {"jobs": 2, "running": False, "done": 0, "total": 0, "failed": []}
        assert c.post(at + "/refresh", headers=h(shop, "vi")).status_code == 403
        ok(c.post(at + "/refresh"))
        settled()
        ran = ok(c.post("/api/query", json={"sql": "SELECT job_name FROM _havn.job_runs ORDER BY started_at"}))["rows"]
        assert ran == [["load_a"], ["load_b"]]
        after = seen(c, d)["refresh"]
        assert ok(c.get(at + "/refresh", headers=h(shop, "vi"))) == after
        assert after["running"] is False and after["failed"] == ["load_a"]
        # Nothing on it has a job: there is nothing to update.
        assert c.post(f"/api/simple/dashboards/{made(c, 'per-year')}/refresh").status_code == 409
    finally:
        for slug, a in before.items():
            answers._write(answers._path(project, slug), a)


def test_how_far_an_update_has_come(c, shop, monkeypatch):
    from havn.server.routes import pipeline
    from havn.server.routes.simple import dashboards

    monkeypatch.setitem(pipeline.pipeline_state, "running", True)
    monkeypatch.setitem(pipeline.pipeline_state, "operation_label", "Job: one, two, three")
    monkeypatch.setitem(pipeline.pipeline_state, "started_at", dt.datetime(2026, 12, 1, 12).timestamp())
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA _havn; CREATE TABLE _havn.job_runs (job_name VARCHAR, status VARCHAR, started_at TIMESTAMP)")
    conn.execute("INSERT INTO _havn.job_runs VALUES ('two', 'success', '2026-12-01 11:00'), "
                 "('one', 'failed', '2026-12-01 12:01'), ('two', 'running', '2026-12-01 12:02')")
    assert dashboards._refresh(conn, ["one", "two", "three", "other"], "en") == {
        "jobs": 4, "running": True, "done": 1, "total": 3, "failed": []}
    # A job someone started by itself, with a comma in its name.
    monkeypatch.setitem(pipeline.pipeline_state, "operation_label", "Job: a, b")
    assert dashboards._refresh(conn, ["a, b"], "en")["running"] is True
    assert dashboards._refresh(conn, ["c"], "en")["running"] is False


def test_how_many_names_and_what_becomes_of_the_others_is_chosen_by_hand(c):
    d = made(c, "by-customer", "split")
    by, split = seen(c, d)["tiles"]

    def change(tile, **body):
        return c.patch(f"/api/simple/dashboards/{d}/tiles/{tile['id']}", json=body)

    ok(change(by, form="pie", rows=1))
    pie = seen(c, d)["tiles"][0]
    p = pie["picture"]
    assert (p["names"], p["shown"], p["rest"]) == (3, 1, True) and pie["chosen"] == {"rows": 1, "along": None, "rest": None}
    # The page of the dashboard can open the others.
    assert p["left"]["names"] == ["Bo", "Al"] and sum(r[1] for r in p["rows"]) == pie["value"]
    ok(change(by, rest="out"))
    p = seen(c, d)["tiles"][0]["picture"]
    assert [r[0] for r in p["rows"]] == ["Cy"] and not p["rest"]
    ok(change(by, rows=500, rest="together"))
    assert [r[0] for r in seen(c, d)["tiles"][0]["picture"]["rows"]] == ["Cy", "Bo", "Al"]

    ok(change(split, rows=2))
    p = seen(c, d)["tiles"][1]["picture"]
    assert [s["name"] for s in p["series"] if not s["rest"]] == ["Cy", "Bo"] and any(s["rest"] for s in p["series"])
    assert change(split, rest="gone").status_code == 400 and change(split, rows=-1).status_code in (400, 422)


def test_the_editor_sees_a_draft_and_saves_nothing(c):
    d = made(c, "by-customer")
    w = seen(c, d)["tiles"][0]["id"]
    at = f"/api/dashboards/{d}/widgets/{w}/query"
    draft = {"widget_id": w, "widget_type": "chart", "chart_type": "donut", "config": {"rows": 1, "rest": "together"}}
    got = ok(c.post(f"/api/dashboards/{d}/preview", json=draft))
    assert [r[0] for r in got["rows"]] == ["Cy", got["tile"]["rest"]] and got["tile"]["counts"]["names"] == 3
    assert len(ok(c.post(at, json={}))["rows"]) == 3
    assert not ok(c.get(f"/api/dashboards/{d}"))["widgets"][0]["config"].get("rows")


@pytest.mark.parametrize("sql,adds", [
    ("SELECT customer, SUM(revenue) AS r, COUNT(*) AS n FROM gold.sales GROUP BY 1 ORDER BY 2", ["r", "n"]),
    ("SELECT customer, ROUND(SUM(revenue) / 1000, 1) AS r, AVG(revenue) AS a FROM gold.sales GROUP BY 1", ["r"]),
    ("SELECT customer, COUNT(DISTINCT month) AS n FROM gold.sales GROUP BY 1", []),
    ("SELECT customer, SUM(revenue) AS r FROM gold.sales GROUP BY 1 LIMIT 2", []),
    ("SELECT customer, SUM(revenue) AS r FROM gold.sales GROUP BY 1 HAVING r > 1", []),
    ("SELECT customer, SUM(revenue) AS r FROM gold.sales GROUP BY ROLLUP (customer)", []),
    ("SELECT customer, revenue AS r FROM gold.sales", []),
])
def test_a_query_says_which_of_its_numbers_are_parts_of_one_sum(c, sql, adds):
    d = ok(c.post("/api/dashboards", json={"name": "Own"}))["id"]
    w = ok(c.post(f"/api/dashboards/{d}/widgets", json={"widget_type": "chart", "chart_type": "bar", "sql_query": sql,
                                                            "position": {"x": 1, "y": 1, "w": 12, "h": 6}}))["id"]
    assert ok(c.post(f"/api/dashboards/{d}/widgets/{w}/query", json={}))["adds"] == adds
    assert seen(c, d)["tiles"][0]["result"]["adds"] == adds


def test_a_chart_adds_up_as_many_rows_here_as_in_the_engineer_view(c):
    d = ok(c.post("/api/dashboards", json={"name": "Long"}))["id"]
    for kind, y in (("chart", 1), ("table", 8)):
        ok(c.post(f"/api/dashboards/{d}/widgets", json={
            "widget_type": kind, "chart_type": "pie", "position": {"x": 1, "y": y, "w": 12, "h": 6},
            "sql_query": "SELECT 'n' || (i % 3) AS name, 1 AS n FROM range(2500) t(i)"}))
    chart, table = seen(c, d)["tiles"]
    assert (len(chart["result"]["rows"]), chart["result"]["truncated"]) == (2500, False)
    assert (len(table["result"]["rows"]), table["result"]["truncated"]) == (1000, True)


@pytest.mark.parametrize("change", [{"look": {"colors": [{"of": "Al", "color": "pink"}]}}, {"form": "pie"}, {"order": "asc"}, {"order": "name"},
                                    {"look": {"values": False}}, {"look": {"max": 5}}])
def test_the_looks_of_a_tile_change_nothing_it_says(c, change):
    """A colour, an order or another chart leaves the number and the name that stands largest as they were."""
    d = made(c, "best")
    said = ("value", "opening", "as_of", "about", "held", "among", "unit", "over")
    before = seen(c, d)["tiles"][0]
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{before['id']}", json=change))
    after = seen(c, d)["tiles"][0]
    assert {k: after.get(k) for k in said} == {k: before.get(k) for k in said} and after["value"] is not None and after["opening"]


def test_amounts_have_their_currency_once_the_accounts_or_the_project_say_which(c, shop):
    d = made(c, "by-customer", "margin-per-month")
    assert [t["unit"] for t in seen(c, d)["tiles"]] == [None, "%"]
    file = shop["project"] / "project.yml"
    before = file.read_text()
    try:
        file.write_text(before + "\ncurrency: nok\n")
        amount, share = seen(c, d)["tiles"]
        assert (amount["unit"], share["unit"]) == ("kr", "%")
        assert ok(c.get("/api/simple/answers/by-customer"))["headline"]["unit"] == "kr"
    finally:
        file.write_text(before)


def test_a_table_of_several_amounts_has_the_sum_of_each_over_all_rows(c):
    d = made(c, "by-customer")
    tile = seen(c, d)["tiles"][0]
    ok(c.patch(f"/api/simple/dashboards/{d}/tiles/{tile['id']}", json={"form": "table"}))
    assert "sums" not in seen(c, d)["tiles"][0]["table"], "one number has its sum in the figure"
    both = made(c, "both")
    tile = seen(c, both)["tiles"][0]
    ok(c.patch(f"/api/simple/dashboards/{both}/tiles/{tile['id']}", json={"form": "table"}))
    tile = seen(c, both)["tiles"][0]
    sums = tile["table"]["sums"]
    assert sums[0] is None and tile["value"] in sums


def test_the_query_behind_an_answer_is_shown_to_those_who_can_change_it(shop, c):
    d = made(c, "revenue")
    w = ok(c.get(f"/api/dashboards/{d}"))["widgets"][0]
    behind = ok(c.get(f"/api/dashboards/{d}/widgets/{w['id']}/source", headers=h(shop, "ed")))
    assert 'FROM "gold"."sales"' in behind["sql"]
    assert [m["name"] for m in behind["models"]] == ["gold.sales"]
    assert ok(c.post("/api/query", json={"sql": behind["sql"]}))["columns"], "the query runs as it stands"
    assert c.get(f"/api/dashboards/{d}/widgets/{w['id']}/source", headers=h(shop, "vi")).status_code == 403
    assert c.get(f"/api/dashboards/{d}/widgets/nowhere/source").status_code == 404


def test_a_query_with_steps_says_itself_where_the_period_goes(c):
    d = ok(c.post("/api/dashboards", json={"name": "Steps"}))["id"]
    steps = "WITH picked AS (SELECT customer, revenue FROM gold.sales{}) SELECT customer, sum(revenue)::DOUBLE AS r FROM picked GROUP BY 1 ORDER BY 1"
    widget(c, d, widget_type="chart", chart_type="bar", title="Placed", sql_query=steps.format(" WHERE {{period month}}"))
    widget(c, d, widget_type="chart", chart_type="bar", title="Not placed", sql_query=steps.format(""), config={"periodColumn": "month"})
    # A query that is not one SELECT has the period round it.
    both = "SELECT month, revenue::DOUBLE AS r FROM gold.sales WHERE customer = 'Al' UNION ALL SELECT month, 0 FROM gold.sales WHERE false"
    widget(c, d, widget_type="table", title="Round", sql_query=both, config={"periodColumn": "month"})
    placed, not_, around = seen(c, d, "2025-03")["tiles"]
    assert placed["result"]["rows"][0] == ["Al", 102.0] and (placed["from"], placed["to"]) == ("2025-03-01", "2025-04-01")
    assert not_["undated"] and not not_["in_period"] and not_["result"]["rows"][0] == ["Al", revenue(0, 22, (1,))]
    assert around["result"]["rows"] == [["2025-03-01", 102.0]] or around["result"]["rows"][0][1] == 102.0 and len(around["result"]["rows"]) == 1
    # The editor is shown the same as the page, and is told that the period has no place.
    draft = {"widget_type": "chart", "chart_type": "bar", "sql_query": steps.format(" WHERE {{period}}"), "period": "2025-03"}
    assert c.post(f"/api/dashboards/{d}/preview", json=draft).status_code == 400
    assert ok(c.post(f"/api/dashboards/{d}/preview", json={**draft, "config": {"periodColumn": "month"}}))["rows"][0] == ["Al", 102.0]
    # A month that is pressed in another chart goes to the same place.
    other = widget(c, d, widget_type="chart", chart_type="bar", sql_query="SELECT month, sum(revenue)::DOUBLE AS r FROM gold.sales GROUP BY 1")
    first = ok(c.get(f"/api/dashboards/{d}"))["widgets"][0]
    march = [{"widget": other["id"], "column": "month", "value": "2025-04-01"}]
    got = ok(c.post(f"/api/dashboards/{d}/widgets/{first['id']}/query", json={"period": "2025-03", "click": march}))
    assert got["rows"][0] == ["Al", 103.0] and got["tile"]["from"] == "2025-04-01"


def test_a_table_works_a_share_out_again_for_its_last_line(c):
    d = ok(c.post("/api/dashboards", json={"name": "Totals"}))["id"]
    sql = 'SELECT customer, sum(revenue)::DOUBLE AS revenue, 100.0 * sum(revenue - cost) / sum(revenue) AS "Margin, %" FROM gold.sales GROUP BY 1 ORDER BY 1'
    w = widget(c, d, widget_type="table", title="Margins", sql_query=sql, config={"showSummary": True, "periodColumn": "month"})
    asked = f"/api/dashboards/{d}/widgets/{w['id']}/query"
    got = ok(c.post(asked, json={"period": "all"}))
    of_all = ok(c.post(f"/api/dashboards/{d}/preview", json={"widget_type": "kpi", "period": "all", "sql_query": "SELECT 100.0 * sum(revenue - cost) / sum(revenue) AS m FROM gold.sales"}))
    assert got["totals"][0] is None and got["totals"][1] == revenue(0, 22) and got["totals"][2] == pytest.approx(float(of_all["rows"][0][0]))
    assert got["total_by"] == ["none", "sum", "again"]
    # It follows the period, and the simple view has the same line. The formula stays with those who write it.
    march = ok(c.post(asked, json={"period": "2025-03"}))
    assert march["totals"][1] == revenue(2, 2) and seen(c, d, "2025-03")["tiles"][0]["result"]["totals"] == march["totals"]
    config = {"showSummary": True, "columnTotals": {"revenue": {"how": "again", "sql": "max(revenue)"}}}
    ok(c.put(f"/api/dashboards/{d}/widgets/{w['id']}", json={"config": config}))
    tile = seen(c, d, "all")["tiles"][0]
    assert tile["result"]["totals"][1] == revenue(0, 22, (3,)) and "max(revenue)" not in json.dumps(tile)


def test_a_table_of_an_answer_totals_a_margin_as_the_margin_of_all(c):
    d = ok(c.post("/api/dashboards", json={"name": "Answer totals"}))["id"]
    w = widget(c, d, source="answer", source_ref="both", widget_type="table", config={"showSummary": True})
    got = ok(c.post(f"/api/dashboards/{d}/widgets/{w['id']}/query", json={"period": "2026"}))
    said = dict(zip(got["columns"], got["totals"]))
    assert said["revenue"] == revenue(12, 22) and said["margin"] == pytest.approx(100 * (said["revenue"] - said["cost"]) / said["revenue"])
    ok(c.put(f"/api/dashboards/{d}/widgets/{w['id']}", json={"config": {"showSummary": True, "columnTotals": {"margin": {"how": "none"}, "cost": {"how": "avg"}}}}))
    table = seen(c, d, "2026")["tiles"][0]["table"]
    chosen = dict(zip([x["name"] for x in table["columns"]], table["totals"]))
    assert chosen["margin"] is None and chosen["cost"] == pytest.approx(said["cost"] / len(table["rows"]))


def test_a_table_has_a_sum_for_each_name_in_both_views_and_in_the_mail(c):
    from havn.engine.report_render import table_lines

    d = ok(c.post("/api/dashboards", json={"name": "Sums"}))["id"]
    sql = "SELECT strftime(month, '%m') AS part, customer, revenue::DOUBLE AS revenue, 10 AS pct FROM gold.sales WHERE month < '2025-04-01' ORDER BY customer, part"
    w = widget(c, d, widget_type="table", title="Per month", sql_query=sql, config={})
    asked = f"/api/dashboards/{d}/widgets/{w['id']}/query"
    got = ok(c.post(asked, json={}))
    assert got["divides"] == ["part", "customer"] and "per" not in got
    ok(c.put(f"/api/dashboards/{d}/widgets/{w['id']}", json={"config": {"subtotalBy": "part"}}))
    got = ok(c.post(asked, json={}))
    # The rows of a group stand together, and a share has no sum.
    parts = [r[0] for r in got["rows"]]
    assert parts == sorted(parts, key=parts.index) and got["per"]["by"] == "part"
    assert got["per"]["sums"] == [[p, [None, None, sum(r[2] for r in got["rows"] if r[0] == p), None]] for p in dict.fromkeys(parts)]
    result = seen(c, d)["tiles"][0]["result"]
    assert result["per"] == got["per"] and result["rows"] == got["rows"]
    lines, _, which = table_lines({**got, "widget_type": "table"}, got["rows"][:5], {"locale": "en"})
    assert which.count(None) == len({r[0] for r in got["rows"][:5]}) and lines[which.index(None)][0] == f"Total {parts[0]}"
    # A column that does not divide the table, or is not there, changes nothing.
    ok(c.put(f"/api/dashboards/{d}/widgets/{w['id']}", json={"config": {"subtotalBy": "revenue"}}))
    assert "per" not in ok(c.post(asked, json={}))


def test_the_sums_of_an_answer_are_of_all_its_rows_also_where_few_are_shown(c):
    d = made(c, "per-account")
    at = f"/api/simple/dashboards/{d}/tiles/{seen(c, d)['tiles'][0]['id']}"
    ok(c.patch(at, json={"form": "table"}))
    table = seen(c, d)["tiles"][0]["table"]
    assert table["divides"] == ["kind"] and "per" not in table
    ok(c.patch(at, json={"look": {"subtotals": "Kostnadsgruppe"}}))
    tile = seen(c, d)["tiles"][0]
    table = tile["table"]
    assert tile["look"]["subtotalBy"] == "kind" and len(table["rows"]) == 12
    want = [[f"Group {g}", [None, None, sum(100 - a for a in range(12) if a % 3 == g)]] for g in range(3)]
    assert table["per"] == {"by": "kind", "sums": want}
    # Fewer rows: the sums are still of all of them.
    ok(c.patch(at, json={"rows": 5}))
    table = seen(c, d)["tiles"][0]["table"]
    assert len(table["rows"]) == 5 and table["per"]["sums"] == want
    ok(c.patch(at, json={"look": {"auto": ["subtotals"]}}))
    assert "per" not in seen(c, d)["tiles"][0]["table"]


def test_a_question_about_one_month_keeps_that_month_until_another_period_is_picked(c):
    d = made(c, "one-month")
    assert float(seen(c, d)["tiles"][0]["value"]) == revenue(14, 14)
    assert float(seen(c, d, "2026-05")["tiles"][0]["value"]) == revenue(16, 16)


def test_the_page_of_an_answer_has_every_name_and_what_else_is_known_of_it(c, shop, policies, request):
    from havn.engine.masking import create_policy

    path = answers._path(shop["project"], "accounts")
    request.addfinalizer(path.unlink)
    answers._write(path, answer_file("accounts", "Accounts", {"metrics": ["spend"], "dimensions": ["account", "kind"], "order_by": ["spend desc"]}, "gold.spend",
                                    chart={"type": "bar", "x": "account", "y": "spend", "top": 5}))

    def picture(headers=None) -> dict:
        return ok(c.get("/api/simple/answers/accounts", headers=headers))["headline"]["picture"]

    p = picture()
    whole = p["all"]
    assert (len(p["rows"]), len(whole["rows"]), p["names"]) == (5, 12, 12) and whole["rows"][:5] == p["rows"] and whole["form"] == "bars"
    assert p["beside"]["Account 4"] == "Group 1"
    # A card and a tile have no room for either.
    (card,) = [a for a in ok(c.get("/api/simple/home"))["answers"] if a["slug"] == "accounts"]
    assert not {"all", "beside"} & set(card["headline"]["picture"])
    cur = policies().cursor()
    create_policy(cur, schema_name="gold", table_name="spend", column_name="kind", method="redact", exempted_roles=["admin"])
    cur.close()
    # What is hidden from a reader is not beside a name either.
    assert c.get("/api/simple/answers/accounts", headers=h(shop, "vi")).status_code == 403 and picture()["beside"]


def test_an_answer_is_on_the_front_page_of_whoever_put_it_there(c, shop, fronts):
    def front(who) -> list[str]:
        there = [a for a in ok(c.get("/api/simple/home", headers=h(shop, who)))["answers"] if a["front"]]
        return [a["slug"] for a in sorted(there, key=lambda a: a["front"])]

    assert front("vi") == []
    for slug in ("owed", "revenue"):
        to_front(c, f"answers/{slug}", headers=h(shop, "vi"))
    assert front("vi") == ["owed", "revenue"] and front("ed") == []
    assert [ok(c.get("/api/simple/answers/owed", headers=h(shop, who)))["front"] for who in ("vi", "ed", "vi")] == [True, False, True]
    to_front(c, "answers/owed", on=False, headers=h(shop, "vi"))
    assert front("vi") == ["revenue"]
    assert c.put("/api/simple/answers/none/front", json={"on": True}).status_code == 404


def test_a_number_without_a_unit_has_the_word_for_what_it_counts():
    from havn.engine.dashboards import naming
    from havn.engine.wizard.plans.plan import real_steps

    assert [naming.counted_word(n) for n in ("Antall stopp", "Number of stops", "Driftsstanser", "Antall")] == ["stopp", "stops", "Driftsstanser", None]
    assert [naming.mid(n) for n in ("Driftsstanser", "EBITDA")] == ["driftsstanser", "EBITDA"]
    # A step that only reads or shows says nothing of how a number is worked out.
    assert real_steps(["Leser oppdragene.", "Teller stopp per heis.", "Viser de ti med flest."]) == ["Teller stopp per heis."]
    assert real_steps(["Reads only the lifts in Oslo.", "Counts them."]) == ["Reads only the lifts in Oslo.", "Counts them."]
    assert real_steps(["Viser tabellen."]) == ["Viser tabellen."]


@pytest.mark.parametrize("drill, rows, value, how", [
    ({"aggregate": "sum", "measure_column": "Amount"}, [["a", 2], ["b", 3]], 5, "sum"),
    ({"aggregate": "sum", "measure_column": "amount"}, [["a", 1], ["b", 1]], 2, "count"),
    ({"aggregate": "count"}, [["a", 4]], 1, "count"),
    ({"aggregate": "avg", "measure_column": "amount"}, [["a", 4]], 4, "avg"),
    ({"aggregate": "ratio", "measure_column": "amount", "denominator_column": "n"}, [["a", 4, 1], ["b", 2, 1]], 3, "avg"),
    ({"aggregate": "ratio", "measure_column": "amount", "denominator_column": "n"}, [["a", 4, 2]], 2, "ratio"),
    ({"aggregate": "ratio", "measure_column": "amount", "denominator_column": "n", "scale": 100}, [["a", 1, 4]], 25, "share"),
    ({"aggregate": "sum", "measure_column": "gone"}, [["a", 2]], 2, None),
    ({"aggregate": "sum", "measure_column": "amount"}, [], None, None),
])
def test_the_rows_say_how_the_number_comes_from_them(drill, rows, value, how):
    from havn.server.routes.simple.rows import _how_made

    got = {"columns": ["who", "Amount", "n"][:len(rows[0]) if rows else 2], "rows": rows, "value": value, "row_count": len(rows)}
    assert (_how_made(drill, got) or {}).get("how") == how


def test_row_policies_and_masks_reach_every_view(c, shop, policies):
    from havn.engine.masking import create_policy
    from havn.engine.row_policies import create_row_policy

    d = made(c, "revenue", "per-customer")
    w = {x["source_ref"]: x["id"] for x in ok(c.get(f"/api/dashboards/{d}"))["widgets"]}
    cur = policies().cursor()
    create_row_policy(cur, schema_name="gold", table_name="sales", filter_sql="customer <> 'Cy'", exempted_roles=["admin"])
    create_policy(cur, schema_name="gold", table_name="sales", column_name="customer", method="redact",
                  exempted_roles=["admin"])
    cur.close()
    some = revenue(11, 22, [1, 2])
    vi = h(shop, "vi")
    tiles = seen(c, d, headers=vi)["tiles"]
    assert tiles[0]["value"] == some and tiles[1]["value"] == some
    assert {b[0] for b in tiles[1]["bars"]} == {"***"} and sum(b[1] for b in tiles[1]["bars"]) == some
    # The checks compare totals over every row, so their figures are not for someone who sees fewer.
    assert all(set(k) <= {"id", "label", "status"} for k in tiles[0]["trust"]["checks"])
    assert seen(c, d)["tiles"][0]["value"] == revenue(11, 22)

    # A split hides the names it is split by, and a second number is no way round a mask.
    e = made(c, "split", "both")
    p = seen(c, e, headers=vi)["tiles"][0]["picture"]
    assert {s["name"] for s in p["series"]} == {"***"} and sum(sum(r[1:]) for r in p["rows"]) == some
    cur = policies().cursor()
    create_policy(cur, schema_name="gold", table_name="sales", column_name="cost", method="redact", exempted_roles=["admin"])
    cur.close()
    both = seen(c, e, headers=vi)["tiles"][1]
    cost = 2.0 * sum(r[1] for r in both["picture"]["rows"]) if both.get("picture") else None
    shown = json.dumps(both)
    assert not any(isinstance(a["value"], (int, float)) for a in both.get("also") or []), shown
    assert cost is None or all(not isinstance(v, (int, float)) for r in both["picture"]["rows"] for v in r[2:]), shown

    batch = ok(c.post(f"/api/dashboards/{d}/query-batch", json={}, headers=vi))["results"]
    assert sum(r[1] for r in batch[w["revenue"]]["rows"]) == some


def test_the_days_before_the_first_whole_week_are_said_as_days():
    from havn.engine.dashboards.figure import _left_out
    from havn.engine.dashboards.windows import Range

    late = Range(dt.date(2026, 1, 1), dt.date(2026, 1, 5))
    said = "1. januar 2026 til 4. januar 2026 er ikke med, fordi perioden bare har en del av uken fra 29. desember 2025."
    assert _left_out(late, "week", "nb") == said

"""What a chart is drawn from: several numbers, splits, shares, the lowest first, and older periods."""

from __future__ import annotations

import datetime as dt

import duckdb
import pytest

from havn.engine.dashboards import forms, numbered, pictures, split
from havn.engine.dashboards.reader import Reader
from havn.engine.semantic import load_metrics
from havn.engine.wizard.plans import parts
from havn.engine.wizard.saved import answers

D = dt.date
USER = {"username": "x", "role": "admin"}

#: Group n of 9 earns 10 * n a month, for 30 months from January 2024. The last has no name.
SETUP = """
CREATE SCHEMA gold;
CREATE TABLE gold.sales AS
SELECT DATE '2024-01-01' + INTERVAL (m) MONTH AS month, CASE WHEN n < 9 THEN 'G' || n END AS grp,
       CASE WHEN n % 2 = 0 THEN 'N' ELSE 'S' END AS area, CAST(10 * n AS DECIMAL(18, 2)) AS income,
       CAST(CASE WHEN n = 1 THEN 11 ELSE 5 * n END AS DECIMAL(18, 2)) AS cost, 1 AS orders
FROM range(30) t(m), range(1, 10) k(n);
CREATE TABLE gold.ages AS SELECT * FROM (VALUES ('0-30', 5), ('31-60', 9), ('61+', 2)) t(band, people);
CREATE TABLE gold.places AS SELECT * FROM (VALUES ('Moe', 'Oslo', 9), ('Lie', 'Drammen', 1), ('Aas', 'Oslo', 9)) t(place, city, people);
CREATE TABLE gold.days AS SELECT * FROM (VALUES ('1 mandag', 5), ('2 tirsdag', 9), ('3 onsdag', 2)) t(weekday, visits);
CREATE TABLE gold.marked AS SELECT printf('K%02d', n) AS customer, n AS amount,
       CASE WHEN n > 27 THEN 'Topp 3' WHEN n < 4 THEN 'Bunn 3' ELSE 'Andre kunder' END AS mark FROM range(1, 31) t(n);
CREATE TABLE gold.towns AS SELECT DATE '2026-01-01' + INTERVAL (m) MONTH AS month, printf('T%02d', n) AS town,
       CASE WHEN n = 20 THEN -7 ELSE 100 - n END AS profit FROM range(2) t(m), range(1, 21) k(n);
CREATE TABLE gold.costs AS SELECT DATE '2026-01-01' + INTERVAL (m) MONTH AS month, account, CAST(size AS DECIMAL(18, 2)) AS spent
FROM range(4) t(m), (VALUES ('Goods', 600), ('Wages', 330), ('Rent', 30), ('Tax', 20), ('Phone', 12), ('Adverts', 8)) k(account, size);
"""
METRICS = """
metrics:
  - {name: income, model: gold.sales, measure: SUM(income), dimensions: [grp, area], time_dimension: month}
  - {name: cost, model: gold.sales, measure: SUM(cost), dimensions: [grp, area], time_dimension: month}
  - {name: result, model: gold.sales, measure: SUM(income - cost), dimensions: [grp, area], time_dimension: month}
  - {name: margin_percent, model: gold.sales, measure: 100 * SUM(income - cost) / SUM(income), dimensions: [grp, area], time_dimension: month}
  - {name: now_and_then, model: gold.sales, measure: 'CASE WHEN MONTH(MAX(month)) IN (1, 2, 5, 11) THEN SUM(cost) / SUM(income) END', dimensions: [grp], time_dimension: month}
  - {name: orders, model: gold.sales, measure: COUNT(*), dimensions: [grp, area], time_dimension: month}
  - {name: spent, model: gold.costs, measure: SUM(spent), dimensions: [account], time_dimension: month}
  - {name: people, model: gold.ages, measure: SUM(people), dimensions: [band]}
  - {name: residents, model: gold.places, measure: SUM(people), dimensions: [place, city]}
  - {name: highest, model: gold.sales, measure: MAX(income), dimensions: [grp]}
  - {name: visits, model: gold.days, measure: SUM(visits), dimensions: [weekday]}
  - {name: amount, model: gold.marked, measure: SUM(amount), dimensions: [customer, mark]}
  - {name: profit, model: gold.towns, measure: SUM(profit), dimensions: [town], time_dimension: month}
  - {name: billed, model: gold.sales, measure: SUM(income), dimensions: [month]}
"""


@pytest.fixture(scope="module")
def shop(tmp_path_factory):
    project = tmp_path_factory.mktemp("pictures")
    (project / "metrics").mkdir()
    (project / "metrics" / "m.yml").write_text(METRICS)
    conn = duckdb.connect()
    conn.execute(SETUP)
    return conn, load_metrics(project)[0]


def head(shop, metrics, dims=(), grain=None, chart=None, order=(), **more):
    conn, defined = shop
    answer = {"slug": "a", "spec": {"metrics": list(metrics), "dimensions": list(dims), "grain": grain, "order_by": list(order)},
              "chart": chart, **more}
    table = answers.read_rows(conn, answers.answer_sql(answer, defined), USER)
    return answers.headline(conn, answer, defined, USER, table)


def names(p):
    return [s["name"] for s in p["series"]]


def test_a_further_number_that_is_mostly_holes_is_named_and_not_drawn(shop):
    chart = {"type": "line", "x": "month", "y": "income"}
    p = head(shop, ["income", "now_and_then", "cost"], grain="month", chart=chart, labels={"en": {"now_and_then": "Now and then"}})["picture"]
    assert names(p) == ["income", "cost"] and p["gaps"] == [{"metric": "now_and_then", "label": "Now and then"}]
    assert {len(row) for row in p["rows"]} == {3}
    own = head(shop, ["now_and_then", "cost"], grain="month", chart={**chart, "y": "now_and_then"})["picture"]
    assert names(own) == ["now_and_then", "cost"] and "gaps" not in own, "what the question is about is always drawn"


@pytest.mark.parametrize("measure,adds", [
    ("SUM(a)", True), ("COUNT(*)", True), ("SUM(a) - SUM(b)", True), ("ROUND(SUM(a) / 1000, 1)", True), ("-SUM(a)", True),
    ("COALESCE(SUM(a), 0)", True), ("SUM(a) FILTER (WHERE b > 0)", True), ("0.25 * SUM(a)", True),
    ("COUNT(DISTINCT a)", False), ("AVG(a)", False), ("MAX(a)", False), ("ARG_MAX(a, b)", False),
    ("100 * SUM(a) / SUM(b)", False), ("SUM(a) / COUNT(*)", False), ("SUM(a) + MAX(b)", False), ("nonsense((", False),
])
def test_what_can_be_added_up(measure, adds):
    assert parts.is_sum(measure) is adds


def test_several_numbers_over_time_share_a_panel_when_they_are_alike(shop):
    p = head(shop, ["income", "cost"], grain="month")["picture"]
    assert p["form"] == "column" and names(p) == ["income", "cost"]
    assert [s["panel"] for s in p["series"]] == [0, 0] and len(p["rows"]) == 30
    assert p["rows"][0] == [D(2024, 1, 1), 450, 5 * 44 + 11]


def test_a_percentage_gets_a_panel_of_its_own(shop):
    got = head(shop, ["result", "margin_percent", "orders"], grain="month", labels={"en": {"margin_percent": "Margin"}})
    marks = [(s["panel"], s["unit"], s["mark"], s["label"]) for s in got["picture"]["series"]]
    assert marks == [(0, None, "column", "Result"), (1, "%", "line", "Margin"), (2, "", "column", "Orders")]


@pytest.mark.parametrize("kind,marks", [("line", ["line", "line"]), ("combo", ["column", "line"]), ("stacked", ["stack", "stack"])])
def test_the_chart_that_was_asked_for(shop, kind, marks):
    p = head(shop, ["income", "cost"], grain="month", chart={"type": kind, "x": "month", "y": ["cost", "income"]})["picture"]
    assert p["form"] == kind and [s["mark"] for s in p["series"]] == marks
    # The chart's own y says which comes first.
    assert names(p) == ["cost", "income"]


def test_a_split_over_time_adds_up_with_the_rest_as_one(shop):
    p = head(shop, ["income"], ["grp"], "month", {"type": "bar", "x": "month", "y": "income", "series": "grp"})["picture"]
    # The one without a name is the largest of the nine, and is not the rest.
    assert names(p) == [None, "G8", "G7", "G6", "G5", "G4", None]
    assert [s["rest"] for s in p["series"]] == [False] * 6 + [True]
    assert (p["names"], p["shown"], p["form"]) == (9, 6, "stacked")
    assert {sum(row[1:]) for row in p["rows"]} == {450} and p["rows"][0][-1] == 60


def test_the_threads_of_a_stack_are_one_part_until_somebody_asks_for_them(shop):
    chart = {"type": "stacked", "x": "month", "y": "spent", "series": "account"}
    got = head(shop, ["spent"], ["account"], "month", chart)["picture"]
    assert names(got) == ["Goods", "Wages", None] and got["rows"][0][1:] == [600, 330, 70]
    assert (got["names"], got["shown"]) == (6, 2) and set(got["left"]["names"]) == {"Rent", "Tax", "Phone", "Adverts"}
    lines = head(shop, ["spent"], ["account"], "month", {**chart, "type": "line"})["picture"]
    assert len(lines["series"]) == 6, "a small line is seen as well as a large one"
    conn, defined = shop
    answer = {"slug": "a", "spec": {"metrics": ["spent"], "dimensions": ["account"], "grain": "month"}, "chart": chart}
    reader = Reader(conn, answer, defined, USER)
    assert len(split.split(reader, "stacked", None, "month", 6)["series"]) == 6, "somebody chose how many"


def test_the_rest_of_a_share_is_left_out_not_added_up(shop):
    p = head(shop, ["margin_percent"], ["grp"], "month", {"type": "stacked", "x": "month", "series": "grp"})["picture"]
    assert p["form"] == "lines" and (p["names"], p["shown"]) == (9, 6) and not any(s["rest"] for s in p["series"])


def test_lowest_first_shows_the_lowest(shop):
    got = head(shop, ["income", "cost"], ["grp"], chart={"type": "bar", "x": "grp", "y": "income"}, order=["income asc"])
    assert (got["top"]["label"], got["top"]["lowest"]) == ("G1", True)
    p = got["picture"]
    assert (p["form"], p["order"], p["names"], p["shown"]) == ("bars", "asc", 9, 9)
    assert [r[0] for r in p["rows"][:2]] == ["G1", "G2"]
    split = head(shop, ["income"], ["grp"], "month", {"type": "line", "x": "month", "series": "grp"}, ["income asc"])["picture"]
    assert names(split)[:6] == ["G1", "G2", "G3", "G4", "G5", "G6"]


def test_ordered_by_another_number_says_which(shop):
    got = head(shop, ["income", "margin_percent"], ["grp"], chart={"type": "bar", "x": "grp"}, order=["margin_percent asc"])
    assert got["top"] == {"label": "G1", "value": pytest.approx(-10), "lowest": True, "metric": "margin_percent",
                          "called": None, "unit": "%"}
    assert got["picture"]["by"] == "margin_percent" and got["picture"]["rows"][0][0] == "G1"
    assert names(got["picture"]) == ["margin_percent", "income"]


def test_a_difference_is_drawn_without_the_two_amounts_it_is_between(shop):
    asked = {"metrics": ["result", "income", "cost"], "dims": ["grp"], "order": ["result asc"]}
    drawn = lambda y: head(shop, **asked, chart={"type": "bar", "x": "grp", "y": y})["picture"]  # noqa: E731
    assert names(drawn("result")) == names(drawn(["result"])) == ["result"]
    assert names(drawn(["result", "income", "cost"])) == ["result", "income", "cost"], "whoever asks for all of them has them"
    assert names(head(shop, ["income", "cost"], ["grp"], chart={"type": "bar", "x": "grp", "y": "income"})["picture"]) == ["income", "cost"]


def test_an_order_of_their_own_is_kept(shop):
    p = head(shop, ["people"], ["band"], chart={"type": "bar", "x": "band"}, order=["band asc"])["picture"]
    assert [r[0] for r in p["rows"]] == ["0-30", "31-60", "61+"] and p["order"] == "own"


@pytest.mark.parametrize("top,shown", [(None, 9), (3, 3), (20, 9)])
def test_the_number_of_names_that_was_asked_for(shop, top, shown):
    p = head(shop, ["income"], ["grp"], chart={"type": "bar", "x": "grp", "top": top})["picture"]
    assert (p["shown"], p["names"], len(p["rows"])) == (shown, 9, shown)


def test_shares_of_the_whole(shop):
    got = head(shop, ["income"], ["grp"], "month", {"type": "pie", "x": "grp", "y": "income"}, period="2024-05-01")
    p = got["picture"]
    # The slices are of the period the figure is of.
    assert p["form"] == "pie" and sum(r[1] for r in p["rows"]) == got["value"] == 450 and p["rest"]
    # What is below zero is no slice.
    assert head(shop, ["result"], ["grp"], chart={"type": "pie", "x": "grp"})["picture"]["form"] == "bars"
    # It shares out the number that stands over it, whatever else a chart of the answer draws.
    of_two = head(shop, ["income", "cost"], ["grp"], chart={"type": "pie", "x": "grp", "y": ["cost"]})
    assert names(of_two["picture"]) == ["income"] and sum(r[1] for r in of_two["picture"]["rows"]) == of_two["value"]


def test_names_along_the_axis_and_split_by_others(shop):
    p = head(shop, ["income"], ["grp", "area"], chart={"type": "stacked", "x": "area", "series": "grp"})["picture"]
    assert [r[0] for r in p["rows"]] == ["S", "N"] and p["along"] == 2 and p["split"] == "grp"
    assert sum(v for r in p["rows"] for v in r[1:] if v is not None) == 450 * 30
    years = head(shop, ["income"], ["area"], "year", {"type": "grouped", "x": "area", "series": "year"})["picture"]
    assert names(years) == [D(2024, 1, 1), D(2025, 1, 1), D(2026, 1, 1)] and years["split_grain"] == "year"


def test_every_period_and_the_one_asked_about(shop):
    got = head(shop, ["income"], grain="month", period="2024-02-01")
    assert len(got["periods"]) == 30 and got["period"][:10] == "2024-02-01" and got["value"] == 450
    gone = head(shop, ["income"], ["grp"], "month", {"type": "pie", "x": "grp"}, period="2023-03-01")
    # No other month stands in for it.
    assert (gone["value"], gone["period"], gone["top"], gone["picture"]) == (None, D(2023, 3, 1), None, None)
    assert len(gone["periods"]) == 30


def test_a_month_without_rows_is_a_gap(shop):
    conn, defined = shop
    conn.execute("CREATE OR REPLACE TABLE gold.gappy AS SELECT * FROM gold.sales WHERE month <> DATE '2024-03-01'")
    metric = {**{k: v for k, v in defined.items()}}
    from dataclasses import replace

    metric["income"] = replace(defined["income"], model="gold.gappy")
    reader = Reader(conn, {"spec": {"metrics": ["income"], "dimensions": ["area"], "grain": "month"}}, metric, USER)
    assert pictures.picture(reader, "stacked")["rows"][2] == [D(2024, 3, 1), None, None]


def test_both_ends_where_both_were_asked_for(shop):
    """ "Topp 2 og bunn 3": the least are in the chart, and the note can say which are shown."""
    p = head(shop, ["income"], ["grp"], chart={"type": "bar", "x": "grp", "y": "income", "top": 2, "bottom": 3},
             order=["income desc"])["picture"]
    assert [r[0] for r in p["rows"]] == [None, "G8", "G3", "G2", "G1"]
    assert (p["names"], p["shown"], p["ends"], p["order"]) == (9, 5, [2, 3], "desc")


def test_a_list_is_cut_only_where_that_saves_room():
    shape = {"spec": {"dimensions": ["d"]}}
    assert forms.ends(shape, 15, "desc", 10) == (15, 0) and forms.ends(shape, 16, "desc", 10) == (10, 0)
    # Eight of eleven leaves out too few to be worth asking which three they are.
    assert forms.ends(shape, 11, "desc", 8) == (11, 0) and forms.ends(shape, 13, "desc", 8) == (8, 0)
    assert forms.ends(shape, 5, "desc", 3) == (5, 0) and forms.ends(shape, 6, "desc", 3) == (3, 0)
    # Weeks and age bands have an order of their own, and half of them is no answer.
    assert forms.ends(shape, 24, "own", 10) == (24, 0) and forms.ends(shape, 200, "own", 10) == (10, 0)
    assert forms.ends(shape, 38, "desc", 10, rows=5) == (5, 0)
    both = {**shape, "chart": {"top": 3, "bottom": 3}}
    assert forms.ends(both, 38, "desc", 10) == (3, 3) and forms.ends(both, 5, "desc", 10) == (5, 0)
    assert forms.cut(list("abcdefg"), (2, 1)) == ["a", "b", "g"]
    assert forms.few(list("abcdefg"), 3, "desc", [3, 3]) == ["a", "b", "g"] and forms.few(list("abcdefg"), 3, "own") == list("abcdefg")


def test_what_the_number_above_a_list_is_of(shop):
    chart = {"type": "bar", "x": "grp", "y": "income"}
    assert head(shop, ["income"], ["grp"], chart=chart)["of"] == {"kind": "all", "count": 9, "adds": True}
    assert head(shop, ["margin_percent"], ["grp"], chart=chart)["of"] == {"kind": "all", "count": 9, "adds": False}
    two = head(shop, ["income"], ["grp"], chart={**chart, "top": 2}, order=["income desc"])
    assert (two["of"]["kind"], two["of"]["count"], two["of"]["value"], two["of"]["of"]) == ("listed", 2, 30 * (90 + 80), 9)
    # The highest price of each name is no number for all of them.
    assert head(shop, ["highest"], ["grp"], chart=chart)["of"] == {"kind": "none"}
    # Over time the number is of its period, and needs no such words.
    assert head(shop, ["income"], grain="month")["of"] is None


def test_a_share_that_is_all_or_nothing():
    whole = {"range": {"min": 0, "max": 100}}
    assert [pictures.all_or_none(v, whole) for v in (100, 0, 99.6, None)] == ["all", "none", None, None]
    # A margin or a growth has no such ends.
    assert pictures.all_or_none(0, {"range": {"min": None, "max": 100}}) is None and pictures.all_or_none(100, {}) is None


def test_one_chart_has_a_second_scale_when_someone_asked_for_it(shop):
    def drawn(**look):
        return head(shop, ["income", "orders"], grain="quarter", chart={"type": "combo", "x": "quarter", "y": ["income", "orders"], **look})["picture"]
    apart, one = drawn(), drawn(look={"one_chart": True})
    assert [s["panel"] for s in apart["series"]] == [0, 1] and not any(s.get("axis") for s in apart["series"])
    assert [(s["mark"], s["panel"], s.get("axis")) for s in one["series"]] == [("column", 0, None), ("line", 0, "right")]


def test_names_stand_by_the_column_that_was_asked_for(shop):
    """ "Sorted by city": the picture follows it, and writes what it is sorted by."""
    p = head(shop, ["residents"], ["place", "city"], chart={"type": "bar", "x": "place", "y": "residents"}, order=["city asc"],
             labels={"nb": {"city": "By"}})["picture"]
    assert [r[0] for r in p["rows"]] == ["Lie, Drammen", "Aas, Oslo", "Moe, Oslo"] and p["sorted_by"] == "city" and p["order"] == "own"


def test_the_number_a_name_is_sorted_by_is_not_shown(shop):
    p = head(shop, ["visits"], ["weekday"], chart={"type": "bar", "x": "weekday", "y": "visits"}, order=["weekday asc"])["picture"]
    assert [r[0] for r in p["rows"]] == ["mandag", "tirsdag", "onsdag"]
    # "10 Salg" may be what a department is called, unless the calculation wrote the number itself.
    assert not numbered.is_numbered(["10 Salg", "20 Lager"]) and numbered.is_numbered(["10 Salg", "20 Lager"], known=True)
    assert not numbered.is_numbered(["1 mandag", "1 tirsdag"]) and not numbered.is_numbered(["1 mandag", None, "tirsdag"])
    plan = {"answer": {"spec": {"dimensions": ["place", "grp"]}}, "files": [{"path": "transform/gold/x.sql", "content": (
        "@config materialized=table, schema=gold\nSELECT name AS place, CASE WHEN n < 4 THEN '1 Topp 3' ELSE '2 Andre' END AS grp FROM silver.x")}]}
    assert numbered.in_plan(plan) == ["grp"]
    # Groups in a list of their own.
    plan["files"][0]["content"] = ("@config materialized=table, schema=silver\nSELECT v.grp, v.first FROM (VALUES "
                                   "(1, '1 Varekostnad', 4300), (1, '1 Varekostnad', 6100), (2, '2 Personal', 5000)) AS v (nr, grp, first)")
    assert numbered.in_plan(plan) == ["grp"]
    plan["files"][0]["content"] = plan["files"][0]["content"].replace("2 Personal", "Personal")
    assert numbered.in_plan(plan) == []


def test_a_group_with_a_colour_is_in_the_chart(shop):
    """The three least were marked, and cut away with the rest of the 38."""
    p = head(shop, ["amount"], ["customer", "mark"], chart={"type": "bar", "x": "customer", "y": "amount", "series": "mark"}, order=["amount desc"])["picture"]
    drawn = {s["name"]: [r[0] for r in p["rows"] if r[i] is not None] for i, s in enumerate(p["series"], 1)}
    assert drawn["Bunn 3"] == ["K03", "K02", "K01"] and drawn["Topp 3"] == ["K30", "K29", "K28"] and p["picked"]


@pytest.mark.parametrize("spec,unit,form,why", [
    ({"metrics": ["margin_percent"], "dimensions": ["grp"]}, "%", "pie", "share"),
    ({"metrics": ["income"], "dimensions": ["grp"]}, None, "pie", None),
    ({"metrics": ["income"], "dimensions": []}, None, "pie", "whole"),
    ({"metrics": ["income", "cost"], "dimensions": []}, None, "combo", "time"),
    ({"metrics": ["income"], "dimensions": [], "grain": "month"}, None, "combo", "one"),
])
def test_why_a_form_cannot_be_had(shop, spec, unit, form, why):
    assert forms.why_not({"spec": spec, "unit": unit}, form, shop[1]) == why


def test_the_chart_of_every_name_is_the_same_chart(shop, tmp_path):
    conn, defined = shop

    def every(chart, dims=("customer",), metric="amount", grain=None):
        answer = {"slug": "a", "spec": {"metrics": [metric], "dimensions": list(dims), "grain": grain}, "chart": chart}
        table = answers.read_rows(conn, answers.answer_sql(answer, defined), USER)
        p = answers.headline(conn, answer, defined, USER, table, project_dir=tmp_path)["picture"]
        return p, p.get("all")

    pie = {"type": "pie", "x": "customer", "y": "amount"}
    p, whole = every(pie)
    assert (p["form"], p["names"], p["rest"]) == ("pie", 30, True) and "all" not in whole
    assert (whole["form"], len(whole["rows"]), whole["rest"]) == ("pie", 30, False)
    assert sum(r[1] for r in whole["rows"]) == sum(r[1] for r in p["rows"]) == whole["whole"]
    p, whole = every({**pie, "kind": "donut"})
    assert (p["kind"], whole["form"]) == ("donut", "pie")
    # Over time: a colour each for all of them, and no rest.
    p, whole = every({"type": "bar", "x": "month", "y": "income", "series": "grp"}, dims=("grp",), metric="income", grain="month")
    assert p["form"] == whole["form"] == "stacked" and p["grain"] == whole["grain"] and len(p["rows"]) == len(whole["rows"])
    assert (len(whole["series"]), [s for s in whole["series"] if s["rest"]]) == (9, [])


def test_months_as_names_are_written_as_months_and_stand_by_the_calendar(shop):
    p = head(shop, ["billed"], dims=["month"], chart={"type": "bar", "x": "month", "y": "billed"})["picture"]
    assert [r[0] for r in p["rows"]][:3] == ["Jun 2026", "May 2026", "Apr 2026"] and p["order"] == "own"
    p = head(shop, ["billed"], dims=["month"], chart={"type": "bar", "x": "month", "y": "billed"},
             order=[{"field": "billed", "direction": "desc"}])["picture"]
    assert p["order"] == "desc"
    assert numbered.names([D(2026, 1, 5), None], locale="en") == {D(2026, 1, 5): "5 Jan 2026"}
    assert numbered.names(["2026-01-05 and more"], locale="en") == {}


def test_a_chart_of_what_the_names_come_to_has_a_piece_for_those_that_are_not_shown(shop):
    def drawn(kind, metric="amount", dim="customer"):
        return head(shop, [metric], dims=[dim], chart={"type": "bar", "x": dim, "y": metric, "kind": kind})["picture"]

    for kind in ("waterfall", "treemap"):
        p = drawn(kind)
        assert (p["kind"], p["rest"], p["shown"]) == (kind, True, 10) and sum(r[1] for r in p["rows"]) == p["whole"] == 465
    assert not drawn("funnel")["rest"]
    # A step can go down, and the last one still ends where all of them do.
    p = drawn("waterfall", "profit", "town")
    assert p["kind"] == "waterfall" and p["rest"] and sum(r[1] for r in p["rows"]) == 2 * (1900 - 190 - 7)
    # A square cannot be less than nothing: bars, and why.
    p = drawn("treemap", "profit", "town")
    assert (p["form"], p.get("kind"), p["not_as"], p["rest"]) == ("bars", None, "treemap", False)


def test_an_area_is_not_stacked_out_of_losses(shop):
    chart = {"type": "stacked", "x": "month", "y": "profit", "series": "town", "kind": "stacked_area"}
    p = head(shop, ["profit"], ["town"], "month", chart)["picture"]
    assert (p["form"], p["kind"]) == ("stacked", "stacked_area")
    assert pictures.as_way({**p, "rows": [[r[0], -1, *r[2:]] for r in p["rows"]]}, "stacked_area")["not_as"] == "stacked_area"


def test_a_number_put_together_per_name_and_month_shows_both(shop):
    p = head(shop, ["income"], ["grp"], "month", origin="by_hand")["picture"]
    assert (p["form"], p["split"], p["grain"]) == ("stacked", "grp", "month")


@pytest.mark.parametrize("got,nb,en", [
    ({"form": "bars", "bars": [1] * 8, "bar_count": 46, "bar_order": "desc"}, "De 8 største av 46.", "The 8 largest of 46."),
    ({"form": "bars", "bars": [1], "bar_count": 3, "bar_order": "asc"}, "Den laveste av 3.", "The lowest of 3."),
    ({"form": "bars", "bars": [1] * 5, "bar_count": 9, "bar_order": "desc", "bar_ends": [3, 2]},
     "De 3 største og de 2 minste av 9.", "The 3 largest and the 2 smallest of 9."),
    ({"form": "bars", "bars": [1] * 8, "bar_count": 8, "bar_order": "desc"}, None, None),
    ({"form": "pie", "picture": {"names": 46, "shown": 6, "order": "desc", "rest": True, "series": []}},
     "De 6 største av 46. Resten er lagt sammen som Andre.", "The 6 largest of 46. The rest are added together as Other."),
    ({"form": "stacked", "picture": {"names": 9, "shown": 6, "order": "own", "split_order": "desc", "split": "city", "ends": [1, 1],
                                     "along": 20, "along_shown": 12, "picked": False, "series": [{"rest": False}]}},
     "De 6 største av 9. Den første og den siste av 20.", "The 6 largest of 9. The first and the last of 20."),
    ({"form": "table", "table": {"rows": [1] * 8, "row_count": 46}}, "8 av 46 vises.", "8 of 46 are shown."),
    ({"form": "table", "table": {"rows": [1] * 8, "row_count": 8}, "bars": [1], "bar_count": 9}, None, None),
    ({"form": "figure", "bars": [1], "bar_count": 9}, None, None),
])
def test_the_names_left_out_are_said_the_way_the_simple_view_says_them(got, nb, en):
    from havn.engine.dashboards.naming import left_out

    assert (left_out(got, "nb"), left_out(got, "en")) == (nb, en)


def test_a_heat_map_has_a_row_per_name_and_no_row_for_the_others(shop):
    chart = {"type": "grouped", "x": "month", "y": "income", "series": "grp", "kind": "heatmap"}
    p = head(shop, ["income"], ["grp"], "month", chart)["picture"]
    assert (p["form"], p["kind"]) == ("grouped", "heatmap")
    assert len(names(p)) == p["names"] == 9 and not any(s["rest"] for s in p["series"])
    # The same numbers as columns have a colour for the largest, and one for the rest.
    columns = head(shop, ["income"], ["grp"], "month", {**chart, "kind": None})["picture"]
    assert len(names(columns)) < 9 and columns["series"][-1]["rest"]
    assert "heatmap" not in forms.ways_for({"spec": {"metrics": ["income"], "dimensions": ["grp"], "grain": None}})


def test_a_histogram_is_of_every_number_until_somebody_says_how_many():
    shape = {"spec": {"metrics": ["income"], "dimensions": ["grp"], "grain": None}}
    spread = {"widget_type": "chart", "chart_type": "histogram", "config": {}}
    assert forms.rows_of(spread, shape) == forms.MAX_ROWS
    assert forms.rows_of({**spread, "chart_type": "hbar"}, shape) is None
    assert forms.rows_of(spread, {**shape, "chart": {"top": 5}}) == 5

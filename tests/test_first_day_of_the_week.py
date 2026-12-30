"""A company's week can begin on another day than Monday, and everything counted by it follows."""

from __future__ import annotations

from datetime import date as D

import duckdb
import pytest
from test_dashboard_tiles import answer_file, c, made, ok, seen, shop  # noqa: F401 - the fixtures

from havn.engine.ai.spec import OrderTerm, QuerySpec, compile_spec
from havn.engine.dashboards import numbered, windows
from havn.engine.semantic import MetricDef, load_metrics, week_in
from havn.engine.wizard import house, rules
from havn.engine.wizard.numbers import compare
from havn.engine.wizard.saved import answers

SATURDAY = 5


@pytest.mark.parametrize("sql,day", [
    ("SELECT date_trunc('week', d) AS w", 0),
    ("SELECT date_trunc('week', d + INTERVAL 2 DAY) - INTERVAL 2 DAY", SATURDAY),
    ("SELECT DATE_TRUNC('WEEK', d + INTERVAL '1' DAY) - INTERVAL '1' DAY", 6),
    ("SELECT date_trunc('month', d)", None),
])
def test_the_day_a_calculation_begins_its_weeks_on_is_read_from_it(sql, day):
    assert week_in(sql) == day


@pytest.mark.parametrize("starts,first", [(0, D(2026, 11, 30)), (SATURDAY, D(2026, 11, 28)), (6, D(2026, 11, 29))])
def test_a_week_is_the_same_in_sql_and_in_python(starts, first):
    sql = compile_spec(QuerySpec(metrics=["m"], grain="week"), {"m": MetricDef("m", "t.days", "COUNT(*)", time_dimension="d", week_starts=starts)})
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA t; CREATE TABLE t.days AS SELECT DATE '2026-11-15' + CAST(i AS INTEGER) AS d FROM range(40) r(i)")
    found = {str(r[0])[:10] for r in conn.execute(sql).fetchall()}
    assert str(first) in found
    for day in (D(2026, 12, 2), first):
        assert compare.bucket(day, "week", starts) == first
    # A week is not cut in two where a period begins and ends.
    r = windows.on_buckets(windows.Range(D(2026, 12, 1), D(2027, 1, 1)), "week", starts)
    assert r.start.weekday() == r.end.weekday() == starts


def test_weekdays_begin_with_the_first_and_another_order_stands():
    def turned(names: list[str], by: str = "day", starts: int = SATURDAY) -> list[str]:
        got = {"columns": ["day", "n"], "rows": [[n, i] for i, n in enumerate(names)]}
        return [r[0] for r in numbered.from_the_first_day(got, [OrderTerm(by, "asc")], starts)]

    days = [f"{i + 1} {n}" for i, n in enumerate("mandag tirsdag onsdag torsdag fredag lørdag søndag".split())]
    assert turned(days)[:3] == ["6 lørdag", "7 søndag", "1 mandag"]
    for same in (turned(days, starts=0), turned(days, by="n")):
        assert same == days
    # Largest first, or from Sunday and back, is what somebody asked for.
    assert turned(days[::-1]) == days[::-1] and turned(["1 januar", "2 februar"]) == ["1 januar", "2 februar"]


@pytest.fixture
def weeks(shop, c):  # noqa: F811
    """A model with a row per day, one with a row per week from Monday, and an answer per week from each."""
    from havn.server.deps import get_shared_conn

    project = shop["project"]
    cur = get_shared_conn().cursor()
    cur.execute("CREATE OR REPLACE TABLE gold.daily AS SELECT DATE '2026-10-01' + CAST(i AS INTEGER) AS day, 1 AS n FROM range(60) r(i)")
    cur.execute("CREATE OR REPLACE TABLE gold.by_week AS SELECT CAST(date_trunc('week', day) AS DATE) AS week_start, SUM(n) AS n FROM gold.daily GROUP BY 1")
    (project / "metrics" / "w.yml").write_text(
        "metrics:\n  - {name: daily, model: gold.daily, measure: SUM(n), time_dimension: day}\n"
        "  - {name: by_week, model: gold.by_week, measure: SUM(n), time_dimension: week_start}\n")
    (project / "transform" / "gold").mkdir(parents=True, exist_ok=True)
    model = project / "transform" / "gold" / "by_week.sql"
    model.write_text("SELECT CAST(date_trunc('week', day) AS DATE) AS week_start, SUM(n) AS n FROM gold.daily GROUP BY 1")
    made_here = [answer_file("a-week", "Per week", {"metrics": ["daily"], "grain": "week"}, "gold.daily"),
                 answer_file("old-week", "Per week, made before", {"metrics": ["by_week"], "grain": "week"}, "gold.by_week")]
    for a in made_here:
        answers._write(answers._path(project, a["slug"]), a)
    yield project
    house.save(project, {"week_starts": 0})
    for a in made_here:
        answers.delete_answer(project, a["slug"])
    model.unlink()
    (project / "metrics" / "w.yml").unlink()


def test_answers_and_dashboards_follow_and_what_is_added_up_from_monday_says_so(c, weeks, shop):  # noqa: F811
    def days(slug: str) -> set[int]:
        rows = ok(c.get(f"/api/simple/answers/{slug}"))["table"]["rows"]
        return {D.fromisoformat(str(r[0])[:10]).weekday() for r in rows}

    assert days("a-week") == days("old-week") == {0}
    editor = {"Authorization": f"Bearer {shop['tokens']['ed']}"}
    ok(c.put("/api/simple/settings/house", json={"week_starts": SATURDAY}, headers=editor))
    assert c.put("/api/simple/settings/house", json={"week_starts": SATURDAY, "smallest_group": 2}, headers=editor).status_code == 403
    assert c.put("/api/simple/settings/house", json={"week_starts": 7}).status_code == 400
    # The rows of the old one are weeks from Monday. Called Saturday they would be wrong.
    assert days("a-week") == {SATURDAY} and days("old-week") == {0}
    assert [a["slug"] for a in ok(c.get("/api/simple/rules"))["other_weeks"]] == ["old-week"]
    assert "A week begins on Saturday" in rules.for_model(weeks) and "INTERVAL 2 DAY" in rules.for_model(weeks)
    tile = seen(c, made(c, "a-week"), "2026-11")["tiles"][0]
    whole = [v for _, v in tile["points"]] if tile.get("points") else [r[1] for r in tile["picture"]["rows"]]
    assert whole and set(map(float, whole)) <= {7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0} and float(whole[0]) == 7.0
    assert load_metrics(weeks)[0]["by_week"].week_starts == 0

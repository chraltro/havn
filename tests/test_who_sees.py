"""Which rows a person sees, chosen on a page and kept as row policies."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.governed_query import QueryIdentity, run_governed_query
from havn.engine.row_policies import create_row_policy, load_row_policies
from havn.engine.wizard.sources import who_sees

LIFTS, JOBS, HOURS = "landing.lifts", "landing.jobs", "landing.hours"


@pytest.fixture
def conn(tmp_path):
    from havn.engine.database import ensure_meta_table

    c = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(c)
    c.execute("CREATE SCHEMA landing")
    c.execute("CREATE TABLE landing.lifts AS SELECT CAST(i AS VARCHAR) AS lift_no, "
              "CASE i % 4 WHEN 0 THEN 'Bergen' WHEN 1 THEN 'BERGEN' WHEN 2 THEN 'Stavanger' ELSE 'Haugesund' END AS dept FROM range(40) r(i)")
    c.execute("CREATE TABLE landing.jobs AS SELECT CAST(i AS VARCHAR) AS job_no, CAST(i % 40 AS VARCHAR) AS lift_no FROM range(200) r(i)")
    c.execute("CREATE TABLE landing.hours AS SELECT CAST(i % 200 AS VARCHAR) AS job_no, 1.5 AS hours FROM range(600) r(i)")
    yield c
    c.close()


@pytest.fixture
def known(conn, tmp_path):
    return who_sees.tables(conn, tmp_path, "en")


def seen(conn, table: str, username: str = "per") -> int:
    return run_governed_query(conn, f"SELECT count(*) FROM {table}", QueryIdentity(username=username, role="viewer", attributes={}))["rows"][0][0]


def some(*values: str) -> dict:
    return {"rows": "some", "column": "dept", "values": list(values)}


def decide(conn, known, table, rule, username="per"):
    return who_sees.decide(conn, username, "viewer", table, rule, known, "kari")


@pytest.mark.parametrize("rule", [{"rows": "none"}, some("O'Hara", 'a "b"', "x, y"), {"rows": "some", "column": 'odd "name', "values": ["1"]}])
def test_a_rule_is_read_back_from_its_filter(rule):
    assert who_sees.as_rule(who_sees.as_filter(rule, {})) == rule


@pytest.mark.parametrize("filter_sql", ["true", "dept = 'Bergen'", "dept IN ('a') OR true", "NOT dept IN ('a')", "lower(dept) IN ('a')", "1 IN (1)",
                                        "lift_no IN (SELECT lift_no FROM landing.lifts)", "lift_no IN (SELECT lift_no FROM landing.lifts WHERE dept IN ('a') LIMIT 1)"])
def test_a_filter_made_elsewhere_is_no_rule(filter_sql):
    assert who_sees.as_rule(filter_sql) is None


def test_the_tables_that_belong_to_it_come_along(conn, known):
    rules = decide(conn, known, LIFTS, some("Stavanger"))
    assert {t: r["rows"] for t, r in rules.items()} == {LIFTS: "some", JOBS: "follows", HOURS: "follows"}
    assert (seen(conn, LIFTS), seen(conn, JOBS), seen(conn, HOURS)) == (10, 50, 150)
    assert seen(conn, HOURS, "lise") == 600

    decide(conn, known, LIFTS, some("Stavanger", "Haugesund"))
    assert (seen(conn, LIFTS), seen(conn, HOURS)) == (20, 300)
    decide(conn, known, LIFTS, {"rows": "all"})
    assert load_row_policies(conn) == [] and seen(conn, HOURS) == 600


def test_a_table_with_a_choice_of_its_own_keeps_it(conn, known):
    decide(conn, known, LIFTS, some("Stavanger"))
    decide(conn, known, HOURS, {"rows": "none"})
    decide(conn, known, JOBS, {"rows": "all"})
    rules = decide(conn, known, LIFTS, some("Haugesund"))
    assert {t: r["rows"] for t, r in rules.items()} == {LIFTS: "some", HOURS: "none"}
    assert (seen(conn, JOBS), seen(conn, HOURS)) == (200, 0)


def test_one_name_in_two_spellings_is_one_choice(conn, known):
    column = next(c for c in who_sees.choices(conn, LIFTS, known[LIFTS]["columns"]) if c["name"] == "dept")
    bergen = next(v for v in column["values"] if v["label"].casefold() == "bergen")
    assert len(column["values"]) == 3 and sorted(bergen["spelled"]) == ["BERGEN", "Bergen"] and bergen["rows"] == 20
    assert "lift_no" not in [c["name"] for c in who_sees.choices(conn, LIFTS, known[LIFTS]["columns"])]


def test_the_page_tells_what_is_left_and_what_was_made_elsewhere(conn, known, tmp_path):
    decide(conn, known, LIFTS, some("Stavanger"))
    create_row_policy(conn, schema_name="landing", table_name="jobs", filter_sql="job_no <> '1'", applies_to_roles=["viewer"])
    page = who_sees.page(conn, tmp_path, {"username": "per", "role": "viewer"}, "en")
    by = {t["table"]: t for t in page["tables"]}
    assert (by[LIFTS]["sees"], by[LIFTS]["of"], by[LIFTS]["values"]) == (10, 40, ["Stavanger"])
    assert by[JOBS]["elsewhere"] and by[JOBS]["rows"] == "follows" and [o["table"] for o in page["others"]] == [JOBS]
    # A rule for everybody is not this person's to change here.
    decide(conn, known, LIFTS, {"rows": "all"})
    assert [p["filter_sql"] for p in load_row_policies(conn)] == ["job_no <> '1'"]


def test_the_reader_is_told_what_part_it_is(conn, known, tmp_path):
    answer = {"models": [], "sources": [HOURS]}

    def said(empty=False, username="per"):
        return who_sees.said(conn, tmp_path, answer, {"username": username, "role": "viewer", "attributes": {}}, "en", empty)

    assert said() is None
    decide(conn, known, LIFTS, some("Stavanger"))
    before = who_sees.rights(conn, tmp_path, answer, {"username": "per", "role": "viewer"})
    assert said().endswith("dept: Stavanger.") and said(username="lise") is None
    decide(conn, known, LIFTS, some("Haugesund"))
    assert who_sees.rights(conn, tmp_path, answer, {"username": "per", "role": "viewer"}) != before
    decide(conn, known, HOURS, {"rows": "none"})
    assert "do not have access to" in said() and said(empty=True).startswith("You do not have access to these numbers")


def test_an_export_says_that_it_holds_only_a_part(conn, known, tmp_path):
    from contextlib import nullcontext
    from types import SimpleNamespace

    from havn.engine.wizard.flows import new_export

    def said(rows: int, username: str = "per"):
        data = {"script": 'rows = db.execute("SELECT h.hours FROM landing.hours h").fetchall()', "shown": {"files": [{"name": "h.xlsx", "row_count": rows}]}}
        rt = SimpleNamespace(project_dir=tmp_path, read_cursor=lambda: nullcontext(conn))
        return new_export._part_of(SimpleNamespace(data=data, rt=rt, user={"username": username, "role": "editor", "attributes": {}}, locale="en"))

    decide(conn, known, HOURS, {"rows": "none"})
    assert said(0).startswith("You do not have access to these numbers") and "do not have access to" in said(3)
    assert said(3, "lise") is None


def test_a_new_source_is_closed_to_those_who_are_limited_elsewhere(conn, known):
    from havn.together.auth import create_user

    for name, role in (("kari", "admin"), ("per", "viewer"), ("lise", "editor"), ("ola", "viewer")):
        create_user(conn, name, "long-enough", role, name.title())
    conn.execute("CREATE TABLE landing.budget AS SELECT 1 AS n")
    conn.execute("CREATE VIEW main.v AS SELECT * FROM landing.budget")

    def closed(tables: list[str], by: str = "kari") -> list[str]:
        return [u["username"] for u in who_sees.close(conn, tables, by)]

    assert closed(["landing.budget"]) == [] and seen(conn, "landing.budget") == 1, "nobody is limited"
    decide(conn, known, LIFTS, some("Stavanger"))
    decide(conn, known, HOURS, {"rows": "none"}, "lise")
    assert closed([]) == [] and closed([HOURS]) == [], "what follows from another table is a limit as well"
    assert closed(["landing.budget"], by="lise") == ["per"], "whoever loads it sees it"
    assert seen(conn, "landing.budget") == seen(conn, "main.v") == 0 and seen(conn, "landing.budget", "ola") == 1
    assert who_sees.rules_of(conn, "per", "viewer")[0]["landing.budget"]["rows"] == "none", "it is a choice on the person's page"
    decide(conn, known, "landing.budget", {"rows": "all"})
    assert seen(conn, "landing.budget") == 1

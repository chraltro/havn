"""Months that are locked: their figures stand still, and what is posted there later is said and not added."""

from __future__ import annotations

import datetime as dt

import duckdb
import pytest
from test_dashboard_tiles import c, made, ok, seen, shop  # noqa: F401 - the fixtures

from havn.engine import locked_months

LOCK = "/api/simple/settings/locked"


@pytest.fixture
def sales(c):  # noqa: F811
    """A cursor on the warehouse. The sales are as they were, and nothing is locked, afterwards."""
    from havn.server.deps import _get_shared_conn

    cur = _get_shared_conn().cursor()
    cur.execute("CREATE OR REPLACE TABLE gold.before AS SELECT * FROM gold.sales")
    yield cur
    ok(c.put(LOCK, json={"month": None}))
    cur.execute("DELETE FROM gold.sales")
    cur.execute("INSERT INTO gold.sales SELECT * FROM gold.before")
    cur.execute("DROP TABLE gold.before")


def post(cur, month: str, amount: float, customer: str = "Al") -> None:
    cur.execute("INSERT INTO gold.sales VALUES (CAST(? AS DATE), ?, ?, 0)", [f"{month}-01", customer, amount])


def page(c, slug: str) -> dict:  # noqa: F811
    return ok(c.get(f"/api/simple/answers/{slug}?locale=nb"))


def per_month(c, slug: str = "revenue") -> dict:  # noqa: F811
    table = page(c, slug)["table"]
    return {str(r[0])[:7]: r[-1] for r in table["rows"]}


def test_a_locked_month_stands_still_and_says_what_came_later(c, sales):  # noqa: F811
    before = per_month(c)
    assert ok(c.put(LOCK, json={"month": "2026-10"}))["month"] == "2026-10"
    post(sales, "2026-10", 1000)
    post(sales, "2026-11", 500)
    assert per_month(c) == {**before, "2026-11": before["2026-11"] + 500}
    said = page(c, "revenue")["answer"]["caveat"]
    assert said.startswith("Oktober 2026 er låst på ") and said.endswith("(+1 000 kr).")
    assert page(c, "owed")["answer"]["caveat"] is None
    # The model has it: a repair of the data is not hidden from the engineer.
    assert sales.execute("SELECT count(*) FROM gold.sales WHERE revenue = 1000").fetchone()[0] == 1


def test_several_months_are_named_with_what_they_differ(c, sales):  # noqa: F811
    ok(c.put(LOCK, json={"month": "2026-10"}))
    post(sales, "2026-08", 200)
    post(sales, "2026-10", -50)
    said = page(c, "revenue")["answer"]["caveat"]
    assert "august 2026 (+200 kr)" in said and "oktober 2026 (-50 kr)" in said


def test_locking_further_keeps_what_was_locked_and_unlocking_takes_the_new_figures(c, sales):  # noqa: F811
    before = per_month(c)
    ok(c.put(LOCK, json={"month": "2026-09"}))
    post(sales, "2026-09", 300)
    post(sales, "2026-10", 40)
    ok(c.put(LOCK, json={"month": "2026-10"}))
    post(sales, "2026-10", 7)
    now = per_month(c)
    assert (now["2026-09"], now["2026-10"]) == (before["2026-09"], before["2026-10"] + 40)
    ok(c.put(LOCK, json={"month": "2026-09"}))
    assert per_month(c)["2026-10"] == before["2026-10"] + 47
    ok(c.put(LOCK, json={"month": None}))
    assert per_month(c)["2026-09"] == before["2026-09"] + 300
    assert not sales.execute("SELECT 1 FROM information_schema.tables WHERE table_name LIKE 'locked_%' "
                             "AND table_name NOT IN ('locked_months', 'locked_models')").fetchall()


def test_a_dashboard_a_split_and_a_year_follow_the_lock(c, sales):  # noqa: F811
    d = made(c, "revenue", "per-customer", "per-year")
    was = seen(c, d, "2026-10")["tiles"]
    ok(c.put(LOCK, json={"month": "2026-10"}))
    post(sales, "2026-10", 1000)
    now = seen(c, d, "2026-10")["tiles"]
    assert [t["value"] for t in now[:2]] == [t["value"] for t in was[:2]]
    assert "October 2026 is locked at" in now[0]["caveat"]
    assert not seen(c, d, "2026-11")["tiles"][0]["caveat"], "nothing came later in the month that is shown"
    years = page(c, "per-year")["table"]["rows"]
    assert float(next(r[-1] for r in years if str(r[0]).startswith("2026"))) == float(sales.execute(
        "SELECT sum(revenue) FROM gold.before WHERE year(month) = 2026").fetchone()[0])


def test_the_rules_for_who_sees_what_hold_for_the_kept_rows(c, sales, shop):  # noqa: F811
    from havn.engine.masking import create_policy
    from havn.engine.row_policies import create_row_policy

    ok(c.put(LOCK, json={"month": "2026-10"}))
    cur = sales
    create_row_policy(cur, schema_name="gold", table_name="sales", filter_sql="customer <> 'Bo'", exempted_roles=["admin"])
    create_policy(cur, schema_name="gold", table_name="sales", column_name="customer", method="redact", exempted_roles=["admin"])
    try:
        got = ok(c.get("/api/simple/answers/by-customer", headers={"Authorization": f"Bearer {shop['tokens']['vi']}"}))
        assert "Bo" not in str(got["table"]["rows"])
        whole = float(cur.execute("SELECT sum(revenue) FROM gold.sales WHERE customer <> 'Bo'").fetchone()[0])
        got = ok(c.get("/api/simple/answers/revenue", headers={"Authorization": f"Bearer {shop['tokens']['vi']}"}))
        assert sum(float(r[-1]) for r in got["table"]["rows"]) == pytest.approx(whole)
    finally:
        cur.execute("DELETE FROM _havn.masking_policies")
        cur.execute("DELETE FROM _havn.row_policies")


def test_a_model_that_is_calculated_in_a_new_way_is_not_held_to_the_old_rows(c, sales):  # noqa: F811
    before = per_month(c)["2026-10"]
    ok(c.put(LOCK, json={"month": "2026-10"}))
    post(sales, "2026-10", 1000)
    sales.execute("INSERT INTO _havn.model_state (model_path, content_hash, upstream_hash, materialized_as) VALUES ('gold.sales', 'new', '', 'table')")
    try:
        assert per_month(c)["2026-10"] == before + 1000
    finally:
        sales.execute("DELETE FROM _havn.model_state WHERE model_path = 'gold.sales'")


def test_a_reader_does_not_lock_and_only_months_that_are_over(c, shop):  # noqa: F811
    reader = {"Authorization": f"Bearer {shop['tokens']['vi']}"}
    assert c.put(LOCK, json={"month": "2026-10"}, headers=reader).status_code == 403
    for month in ("2199-01", "2026-13", "x"):
        r = c.put(f"{LOCK}?locale=nb", json={"month": month})
        assert r.status_code == 400 and r.json()["field_errors"]["locked_month"] == "Velg en måned som er over."
    shown = ok(c.get("/api/simple/rules"))["locked"]
    assert shown["month"] is None and len(shown["months"]) == locked_months.MONTHS_BACK


def test_a_report_knows_whether_its_month_is_still_open():
    conn, today = duckdb.connect(), dt.date(2026, 12, 29)
    conn.execute("CREATE SCHEMA _havn; CREATE TABLE _havn.locked_months (until DATE, locked_by VARCHAR, locked_at TIMESTAMP)")
    october = {"kind": "month", "start": "2026-10-01", "end": "2026-11-01"}
    assert locked_months.still_open(conn, october, today) == "2026-10"
    assert locked_months.still_open(conn, {**october, "end": "2027-01-01"}, today) is None, "December is not over"
    conn.execute("INSERT INTO _havn.locked_months (until, locked_by, locked_at) VALUES (DATE '2026-11-01', 'kari', now())")
    assert locked_months.still_open(conn, october, today) is None
    assert locked_months.still_open(conn, {**october, "end": "2026-12-01"}, today) == "2026-11"

"""A check covers the period it is printed under, and says what it did not test."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal

import duckdb
import pytest

from havn.engine.semantic import MetricDef
from havn.engine.wizard.plans import by_period
from havn.engine.wizard.plans.reconcile import reconcile, same_amount
from havn.engine.wizard.saved import answers

METRICS = {"costs": MetricDef(name="costs", model="gold.costs", measure="SUM(amount)", time_dimension="month", dimensions=["account"])}


@pytest.fixture
def db():
    conn = duckdb.connect()
    for schema in ("bronze", "gold"):
        conn.execute(f"CREATE SCHEMA {schema}")
    conn.execute("CREATE TABLE bronze.posting (posting_date DATE, due_date DATE, account INTEGER, amount DECIMAL(18,2))")
    for month in range(1, 9):
        conn.execute("INSERT INTO bronze.posting VALUES (?, ?, 5000, ?)", [date(2026, month, 5), date(2026, month, 28), month * 100])
        conn.execute("INSERT INTO bronze.posting VALUES (?, ?, 6000, 10)", [date(2026, month, 20), date(2026, month + 1, 20)])
    conn.execute("CREATE TABLE gold.costs AS SELECT date_trunc('month', posting_date) AS month, account, SUM(amount) AS amount "
                 "FROM bronze.posting GROUP BY ALL")
    yield conn
    conn.close()


def plan(**answer):
    return {"answer": {"spec": {"metrics": ["costs"], "dimensions": [], "grain": "month"}, **answer},
            "drill": {"sql": "SELECT amount FROM bronze.posting WHERE date_trunc('month', posting_date) = $period",
                      "params": ["period"], "measure_column": "amount", "aggregate": "sum"},
            "controls": [{"id": "ledger", "label": {"nb": "Hovedboken", "en": "The ledger"}, "strict": True,
                          "sql": "SELECT SUM(amount) AS value FROM bronze.posting"}]}


def ledger(db, day=None, locale="nb", **answer):
    checks = reconcile(db, plan(**answer), METRICS, seed="x")
    shown = answers.shown_checks(db, None, checks, {**plan(**answer)["answer"], "controls": []}, {"username": "a", "role": "admin"}, locale, day)
    return next(c for c in shown if c["id"] == "control_ledger")


def test_the_check_is_about_the_month_on_the_page(db):
    assert ledger(db, date(2026, 5, 1))["detail"] == (
        "Mai 2026: begge gir 510,00. Alle 8 måneder stemmer hver for seg, januar 2026 til august 2026.")
    # Without a month the newest one.
    assert ledger(db, locale="en")["detail"].startswith("August 2026: both give 810.00.")
    assert ledger(db, period="2026-02-01")["detail"].startswith("Februar 2026")


def test_a_voucher_in_the_wrong_month_is_found_though_the_total_agrees(db):
    db.execute("UPDATE gold.costs SET amount = amount + 50 WHERE month = '2026-05-01' AND account = 5000")
    db.execute("UPDATE gold.costs SET amount = amount - 50 WHERE month = '2026-06-01' AND account = 5000")
    got = ledger(db, date(2026, 5, 1))
    assert got["status"] == "warn"
    assert "2 av 8 måneder stemmer ikke, selv om summen gjør det. Mai 2026: svaret gir 560,00, kontrollen gir 510,00." in got["detail"]


def test_what_cannot_be_divided_says_that_the_months_are_checked_together(db):
    db.execute("CREATE TABLE bronze.total AS SELECT SUM(amount) AS amount FROM bronze.posting")
    p = plan()
    p["controls"][0]["sql"] = "SELECT SUM(amount) AS value FROM bronze.total"
    got = next(c for c in reconcile(db, p, METRICS, seed="x", locale="nb") if c["id"] == "control_ledger")
    assert got["status"] == "pass" and got["detail"].startswith("Alle 8 måneder samlet: begge gir 3") and "ikke kontrollert" in got["detail"]
    # The balance of every month added up is an amount nobody has.
    p["answer"]["balance"] = True
    got = next(c for c in reconcile(db, p, METRICS, seed="x", locale="nb") if c["id"] == "control_ledger")
    assert got["detail"] == "Alle 8 måneder samlet stemmer. Hver for seg er de ikke kontrollert."


def test_the_date_can_stand_on_the_order_and_not_on_its_lines(db):
    db.execute("CREATE TABLE bronze.orders (id INTEGER, placed DATE)")
    db.execute("CREATE TABLE bronze.line (order_id INTEGER, amount DECIMAL(18,2))")
    db.execute("INSERT INTO bronze.orders SELECT row_number() OVER (), posting_date FROM bronze.posting ORDER BY posting_date")
    db.execute("INSERT INTO bronze.line SELECT o.id, p.amount FROM bronze.orders o JOIN bronze.posting p ON p.posting_date = o.placed")
    sql = "SELECT SUM(amount) AS value FROM bronze.line WHERE order_id IN (SELECT id FROM bronze.orders WHERE placed > DATE '2020-01-01')"
    by = by_period.of_control(db, sql, METRICS["costs"], "month", same_amount)
    assert by["differs"] == {} and Decimal(by["values"]["2026-05-01"]) == 510
    # What is looked up for each line has the date of its order as well, also when only its sign is asked for.
    sql = "SELECT SUM(l.amount * (SELECT abs(sign(o.id)) FROM bronze.orders AS o WHERE o.id = l.order_id)) AS value FROM bronze.line AS l"
    assert by_period.of_control(db, sql, METRICS["costs"], "month", same_amount)["values"] == by["values"]


def test_dates_about_something_else_are_no_reason_to_warn(db):
    # Last year's numbers stand under this year's months.
    db.execute("UPDATE bronze.posting SET posting_date = posting_date - INTERVAL 1 YEAR, due_date = due_date - INTERVAL 1 YEAR")
    assert by_period.of_control(db, "SELECT SUM(amount) AS value FROM bronze.posting", METRICS["costs"], "month", same_amount) is None


def test_how_many_numbers_were_worked_out_again_is_said(db, monkeypatch):
    from havn.engine.wizard.plans import reconcile as r

    def rows():
        return next(c for c in r.reconcile(db, plan(), METRICS, seed="x", locale="nb") if c["id"] == "drill_sums_match")["detail"]

    assert rows() == "Alle 8 tall er regnet ut på nytt fra radene de er laget av"
    monkeypatch.setattr(r, "DRILL_S", -1)
    monkeypatch.setattr(r, "SAMPLE_ROWS", 1)
    assert rows() == "6 av 8 tall er regnet ut på nytt fra radene bak"


@pytest.mark.parametrize("june, status", [("NULL", "pass"), ("0", "pass"), ("12", "fail")])
def test_a_month_with_nothing_booked_may_have_no_share(db, june, status):
    db.execute("CREATE TABLE bronze.sale AS SELECT DISTINCT date_trunc('month', posting_date)::DATE AS month, 1000 AS revenue FROM bronze.posting")
    db.execute("DELETE FROM bronze.posting WHERE month(posting_date) = 6")
    db.execute(f"""CREATE TABLE gold.share AS SELECT s.month, s.revenue, COALESCE(SUM(p.amount), {june}) AS cost FROM bronze.sale s
                   LEFT JOIN bronze.posting p ON date_trunc('month', p.posting_date) = s.month GROUP BY ALL""")
    share = replace(METRICS["costs"], name="share", model="gold.share", measure="100 * SUM(cost) / NULLIF(SUM(revenue), 0)", dimensions=[], time_dimension="month")
    asked = {"answer": {"spec": {"metrics": ["share"], "dimensions": [], "grain": "month"}}, "controls": [],
             "drill": {"sql": """SELECT 0 AS cost, revenue FROM bronze.sale WHERE month = $period
                                 UNION ALL SELECT amount, 0 FROM bronze.posting WHERE date_trunc('month', posting_date) = $period""",
                       "params": ["period"], "aggregate": "ratio", "measure_column": "cost", "denominator_column": "revenue", "scale": 100}}
    got = next(c for c in reconcile(db, asked, {"share": share}, seed="x", locale="nb") if c["id"] == "drill_sums_match")
    assert got["status"] == status, got

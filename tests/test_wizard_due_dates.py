"""A bill is overdue from the day after its due date."""

from __future__ import annotations

import pytest

from havn.engine.wizard.numbers import due_dates

DAY = "DATE '2026-10-31'"


@pytest.mark.parametrize("sql,early", [
    (f"SELECT SUM(CASE WHEN due_date <= {DAY} THEN owed ELSE 0 END) AS overdue FROM bronze.i", True),
    (f"SELECT SUM(CASE WHEN due_date < {DAY} THEN owed ELSE 0 END) AS overdue FROM bronze.i", False),
    (f"SELECT CASE WHEN CAST(forfallsdato AS DATE) <= CAST({DAY} AS DATE) THEN 'Forfalt' END AS forfalt FROM bronze.i", True),
    (f"SELECT SUM(CASE WHEN {DAY} >= due_date THEN 0 ELSE owed END) AS not_due FROM bronze.i", True),
    (f"SELECT SUM(CASE WHEN due_date >= {DAY} THEN owed ELSE 0 END) AS not_due FROM bronze.i", False),
    ("SELECT date_diff('day', due_date, l.measured_on) >= 0 AS is_overdue FROM bronze.i, latest l", True),
    ("SELECT date_diff('day', due_date, l.measured_on) > 0 AS is_overdue FROM bronze.i, latest l", False),
    ("WITH overdue_bills AS (SELECT owed FROM bronze.i WHERE due_date <= (SELECT MAX(invoice_date) FROM bronze.i)) SELECT * FROM overdue_bills", True),
    # What falls due before a date, or within a month, is another question.
    (f"SELECT SUM(owed) AS to_pay FROM bronze.i WHERE due_date <= {DAY}", False),
    (f"SELECT SUM(owed) AS overdue_soon FROM bronze.i WHERE due_date <= {DAY} + INTERVAL 30 DAY", False),
    ("SELECT not sql", False),
])
def test_an_overdue_bill_is_past_its_due_date(sql, early):
    assert due_dates.counts_the_due_day(sql) is early


def test_the_control_with_the_same_mistake_is_found_by_its_name():
    sql = f"SELECT SUM(owed) AS value FROM bronze.i WHERE due_date <= {DAY}"
    plan = {"files": [], "models": ["gold.owed"], "controls": [{"id": "overdue_invoices", "sql": sql}]}
    (told,) = due_dates.problems(plan, {"gold.owed": f"SELECT SUM(CASE WHEN due_date <= {DAY} THEN 1 END) AS overdue FROM bronze.i"})
    assert "gold.owed" in told and "control overdue_invoices" in told and "<" in told
    assert due_dates.problems({**plan, "controls": []}, {"gold.owed": f"SELECT 1 AS overdue FROM bronze.i WHERE due_date < {DAY}"}) == []


def test_the_ready_questions_follow_it():
    from havn.engine.wizard import library
    from havn.engine.wizard.plans.plan import sql_body

    for pb in library.playbooks().values():
        for f in pb.plan.get("files") or []:
            assert not due_dates.counts_the_due_day(sql_body(str(f.get("content") or "")), str(f["path"])), (pb.id, f["path"])

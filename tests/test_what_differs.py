"""Sales by invoice, beside books that have a sale with no invoice behind it."""

from __future__ import annotations

import duckdb

from havn.engine.wizard import library
from havn.engine.wizard.plans.reconcile import reconcile
from tests.test_wizard_reconcile import build


def _checks(more: str, locale: str = "nb") -> dict:
    conn = duckdb.connect()
    conn.execute(f"""
        CREATE SCHEMA bronze; CREATE SCHEMA silver; CREATE SCHEMA gold;
        CREATE TABLE bronze.acc_customer AS SELECT '1' AS customer_id, 'A' AS customer_name;
        CREATE TABLE bronze.acc_invoice AS SELECT CAST(n AS VARCHAR) AS invoice_id, CAST(n AS VARCHAR) AS invoice_number, '1' AS customer_id,
            DATE '2026-01-15' + INTERVAL (n) MONTH AS invoice_date, FALSE AS is_credit_note, CAST(1000 + n AS DECIMAL(18, 2)) AS amount_ex_vat
            FROM range(8) AS r(n);
        CREATE TABLE bronze.acc_ledger_posting AS SELECT 3000 AS account_number, CAST(invoice_date AS DATE) AS posting_date,
            CAST(-amount_ex_vat AS DECIMAL(18, 2)) AS amount FROM bronze.acc_invoice {more}""")
    plan = library.plan_of(library.playbook("revenue_per_month"))
    return {c["id"]: c for c in reconcile(conn, plan, build(conn, plan), seed="x", locale=locale)}


def test_a_sale_with_no_invoice_is_said_with_its_month_and_hides_nothing():
    found = _checks("UNION ALL SELECT 3000, DATE '2026-03-10', -50.00")
    assert found["control_invoiced"]["status"] == "pass"
    ledger = found["control_ledger_revenue"]
    assert ledger["status"] == "warn" and "Mars 2026: svaret gir" in ledger["detail"]
    assert "Forskjellen er 50,00. Resten av tiden er de like. Regnskapet har da salg som er ført uten faktura" in ledger["detail"]


def test_books_that_lack_a_third_of_the_sales_are_not_an_answer():
    assert _checks("WHERE invoice_date < DATE '2026-06-01'")["control_ledger_revenue"]["status"] == "fail"


def test_books_that_agree_say_so():
    assert {c["status"] for c in _checks("").values()} == {"pass"}

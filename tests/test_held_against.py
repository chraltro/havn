"""What an odd posting is shown beside: months, bills and payments, read again from the postings by the id of the finding."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.wizard.numbers import held_against

OWN = {
    "postings": "landing.posting", "voucher": "voucher", "supplier": "supplier", "customer": "customer",
    "bill": "bill", "vat": "ROUND(100 * (gross - amount) / NULLIF(amount, 0))",
}
NAMES = {1500: "Kundefordringer", 1749: "Andre forskudd", 1920: "Bank", 2400: "Leverandørgjeld", 3000: "Salg", 6300: "Leie lokale", 6800: "Kontorrekvisita"}


@pytest.fixture
def books():
    """``(add, read)``: ``add(day, voucher, lines)`` books a voucher, and ``read`` reads as the reader of a page does."""
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA landing; CREATE SCHEMA bronze")
    conn.execute("CREATE TABLE landing.posting (day DATE, voucher VARCHAR, account_number INT, amount DECIMAL(18, 2), gross DECIMAL(18, 2), "
                 "supplier VARCHAR, customer VARCHAR, bill VARCHAR, text VARCHAR)")
    conn.execute("CREATE VIEW bronze.acc_ledger_posting AS SELECT day AS posting_date, voucher AS voucher_number, account_number, amount, "
                 "customer AS customer_id, text AS description FROM landing.posting")
    conn.execute("CREATE TABLE bronze.acc_ledger_account (account_number INT, account_name VARCHAR)")
    conn.executemany("INSERT INTO bronze.acc_ledger_account VALUES (?, ?)", list(NAMES.items()))

    def add(day, voucher, lines, *, supplier=None, customer=None, bill=None, text="Bilag", vat=0):
        for account, amount in lines:
            conn.execute("INSERT INTO landing.posting VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         [day, voucher, account, amount, amount * (1 + vat / 100), supplier, customer, bill, text])

    def read(sql, params):
        got = conn.execute(sql, params)
        columns = [c[0] for c in got.description]
        return {"columns": columns, "column_types": [str(c[1]) for c in got.description], "rows": [list(r) for r in got.fetchall()]}

    return add, read


def rows(found, *names):
    got = found["others"]["got"]
    return [tuple(str(r[got["columns"].index(n)]) if n == "voucher_number" else r[got["columns"].index(n)] for n in names) for r in got["rows"]]


def test_a_month_is_beside_the_months_of_its_account(books):
    add, read = books
    for n in range(1, 13):
        if n != 8:
            add(f"2026-{n:02}-01", f"{n}-2026", [(6300, 57000 if n == 9 else 28500), (2400, -28500)])
    found = held_against.beside(["far_above_normal:6300-2026-09", "cost_missing:6300-2026-08"], "9-2026", OWN, read)
    assert found["lines"] == [(6300, 6300)] and found["others"] is None
    months = found["months"]
    assert (months["account"], months["at"]) == ("6300 Leie lokale", ["2026-08-01", "2026-09-01"])
    said = {day: float(amount) for day, amount in months["rows"]}
    assert said["2026-08-01"] == 0 and said["2026-09-01"] == 57000 and max(said) == "2026-10-01", "the month after shows whether it was made up for"


def test_an_account_that_was_never_used_has_its_empty_months(books):
    add, read = books
    add("2025-01-10", "1-2025", [(6300, 100), (1920, -100)])
    add("2026-05-20", "9-2026", [(6800, 150000), (1920, -150000)])
    months = held_against.beside(["far_above_normal:6800-2026-05"], "9-2026", OWN, read)["months"]
    assert len(months["rows"]) == held_against.MONTHS and [float(a) for _, a in months["rows"]] == [0.0] * 11 + [150000.0]


def test_a_bill_or_an_invoice_that_did_not_come(books):
    add, read = books
    for n in (1, 2, 4):
        add(f"2026-{n:02}-01", f"{n}-2026", [(6300, 500), (2400, -500)], supplier="7")
        add(f"2026-{n:02}-02", f"1{n}-2026", [(1500, 900), (3000, -900)], customer="8")
        add(f"2026-{n:02}-09", f"2{n}-2026", [(1920, 900), (1500, -900)], customer="8")
    add("2026-03-03", "3-2026", [(6300, 50), (2400, -50)], supplier="99")
    for flag, each in (("bill_missing:6300-7-2026-03", 500), ("not_invoiced:1500-8-2026-03", 900)):
        months = held_against.beside([flag], None, OWN, read)["months"]
        assert [float(a) for _, a in months["rows"]] == [each, each, 0, each] and months["at"] == ["2026-03-01"]


def test_a_line_is_beside_the_others_from_the_same_supplier(books):
    add, read = books
    for n in range(1, 10):
        add(f"2026-{n:02}-01", f"{n}-2026", [(6800 if n == 6 else 6300, 29800), (2400, -29800)], supplier="7", vat=25 if n == 6 else 0)
    add("2026-06-02", "77-2026", [(6300, 1), (2400, -1)], supplier="99")
    found = held_against.beside(["unusual_account:123-6800"], "6-2026", OWN, read)
    assert found["lines"] == [(6800, 6800)] and found["others"]["about"] == "supplier"
    assert rows(found, "voucher_number", "account_number") == [("2-2026", 6300), ("3-2026", 6300), ("4-2026", 6300), ("5-2026", 6300), ("6-2026", 6800), ("7-2026", 6300)]
    assert "vat_percent" not in found["others"]["got"]["columns"]
    found = held_against.beside(["unusual_vat:123-6800"], "6-2026", OWN, read)
    assert [v for _, v in rows(found, "voucher_number", "vat_percent")] == [0, 0, 0, 0, 25, 0]


def test_an_invoice_that_is_odd_is_beside_the_others_to_the_customer(books):
    add, read = books
    for n in (1, 2):
        add(f"2026-0{n}-01", f"{n}-2026", [(1500, 125), (3000, -100)], customer="8")
    assert held_against.beside(["unusual_vat:5-3000"], "2-2026", OWN, read)["others"]["about"] == "buyer"


def test_a_payment_is_beside_what_the_customer_had_been_invoiced(books):
    add, read = books
    add("2026-01-01", "1-2026", [(1500, 100), (3000, -100)], customer="8")
    add("2026-01-20", "2-2026", [(1920, 100), (1500, -100)], customer="8")
    add("2026-02-20", "3-2026", [(1920, 100), (1500, -100)], customer="8")
    add("2026-02-21", "4-2026", [(1500, 5), (3000, -5)], customer="9")
    found = held_against.beside(["customer_credit:3"], "3-2026", OWN, read)
    assert found["lines"] == [held_against.CLAIMS] and found["others"]["about"] == "customer"
    assert [(v, float(b)) for v, b in rows(found, "voucher_number", "balance")] == [("1-2026", 100), ("2-2026", 0), ("3-2026", -100)]


def test_a_payment_is_beside_the_bill_it_was_for(books):
    add, read = books
    add("2026-01-01", "1-2026", [(6300, 1000), (2400, -1000)], supplier="7", bill="A-1")
    add("2026-01-05", "2-2026", [(6300, 50), (2400, -50)], supplier="7", bill="A-2")
    add("2026-01-20", "3-2026", [(2400, 600), (1920, -600)], supplier="7", bill="A-1")
    found = held_against.beside(["paid_otherwise:7-a-1"], "3-2026", OWN, read)
    assert found["lines"] == [held_against.DEBTS] and [v for v, in rows(found, "voucher_number")] == ["1-2026", "3-2026"]


def test_what_was_left_on_an_account(books):
    add, read = books
    add("2026-01-01", "1-2026", [(1749, 1000), (1920, -1000)])
    add("2026-02-01", "2-2026", [(6300, 400), (1749, -400)])
    found = held_against.beside(["left_standing:1749-2026-02-01"], "2-2026", OWN, read)
    assert found["lines"] == [(1749, 1749)] and [float(b) for b, in rows(found, "balance")] == [1000, 600]


def test_where_there_is_nothing_to_hold_it_against(books):
    add, read = books
    add("2026-03-30", "111-2026", [(1920, 125), (3000, -100)])
    nothing = {"months": None, "others": None}
    assert held_against.beside(["payment_as_sale:1"], "111-2026", OWN, read) == {"lines": [held_against.SALES], **nothing}
    for flag in ("same_bill:1-2", "something_of_their_own", "", "far_above_normal:x'--2026-01", "unusual_bill:1-6300"):
        found = held_against.beside([flag], "111-2026", OWN, read)
        assert (found["months"], found["others"]) == (None, None), flag
    # A source that does not say who a posting is about, and a reader who may not read it.
    assert held_against.beside(["customer_credit:1"], "111-2026", {"postings": "landing.posting", "voucher": "voucher"}, read)["others"] is None
    assert held_against.beside(["far_above_normal:3000-2026-03"], "111-2026", OWN, lambda sql, params: None)["months"] is None

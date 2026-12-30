"""The rows behind a number say who and what each amount is about."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.wizard.numbers import row_details


@pytest.fixture
def conn():
    c = duckdb.connect()
    c.execute("CREATE SCHEMA bronze")
    c.execute("CREATE TABLE bronze.acc_customer AS SELECT * FROM (VALUES ('1', 'Aasen'), ('2', 'O''Hara')) t(customer_id, customer_name)")
    c.execute("CREATE TABLE bronze.acc_ledger_posting AS SELECT * FROM (VALUES "
              "('10-2026', 3000, '1', 'Faktura 1'), ('10-2026', 1500, '1', 'Faktura 1'), "
              "('11-2026', 5000, NULL, 'Lønn'), ('11-2026', 5400, NULL, 'Arbeidsgiveravgift'), "
              "('12-2026', 3000, '1', 'Samlefaktura'), ('12-2026', 1500, '2', 'Samlefaktura')) t(voucher_number, account_number, customer_id, description)")
    c.execute("CREATE TABLE bronze.acc_invoice AS SELECT 'F''1' AS invoice_number, '2' AS customer_id")
    yield c
    c.close()


def tell(conn, columns, rows, masked=(), locale="nb", labels=None):
    have: dict = {}
    for table, column in conn.execute("SELECT 'bronze.' || table_name, column_name FROM information_schema.columns").fetchall():
        have.setdefault(table, set()).add(column)

    def read(sql):
        cur = conn.execute(sql)
        return {"columns": [d[0] for d in cur.description], "rows": cur.fetchall(), "masked": list(masked)}

    got = {"columns": columns, "column_types": ["VARCHAR"] * len(columns), "rows": rows}
    return got, row_details.tell(got, have, read, labels or {}, locale)


def test_a_voucher_has_its_customer_and_text(conn):
    got, words = tell(conn, ["day", "voucher_number", "account_number", "amount"],
                      [["a", "10-2026", 3000, 5], ["b", "11-2026", 5400, 6], ["c", "12-2026", 3000, 7], ["d", None, 3000, 8]])
    assert got["columns"] == ["day", "voucher_number", "customer_name", "description", "account_number", "amount"]
    assert len(got["column_types"]) == 6 and words == {"customer_name": "Kunde", "description": "Tekst"}
    assert got["rows"] == [["a", "10-2026", "Aasen", "Faktura 1", 3000, 5], ["b", "11-2026", "", "Arbeidsgiveravgift", 5400, 6],
                           ["c", "12-2026", "Aasen", "Samlefaktura", 3000, 7], ["d", None, "", "", 3000, 8]]


def test_one_voucher_with_several_customers_names_none_of_them(conn):
    got, _ = tell(conn, ["voucher_number"], [["12-2026"], ["10-2026"]])
    assert got["rows"] == [["12-2026", "", "Samlefaktura"], ["10-2026", "Aasen", "Faktura 1"]]


def test_an_invoice_has_its_customer(conn):
    got, words = tell(conn, ["invoice_number", "amount"], [["F'1", 5]], locale="en", labels={"customer_name": "Client"})
    assert got["rows"] == [["F'1", "O'Hara", 5]] and words == {}


def test_what_is_hidden_or_there_already_is_left_out(conn):
    assert tell(conn, ["voucher_number"], [["10-2026"]], masked=["customer_name"])[0]["columns"] == ["voucher_number", "description"]
    assert tell(conn, ["voucher_number", "customer_name", "text"], [["10-2026", "x", "y"]])[1] == {}
    assert tell(conn, ["day", "amount"], [["a", 1]]) == ({"columns": ["day", "amount"], "column_types": ["VARCHAR"] * 2, "rows": [["a", 1]]}, {})

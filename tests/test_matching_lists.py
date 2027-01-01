"""Reading two lists out of the warehouse: which columns are meant, and the rows as they are held against each other."""

from __future__ import annotations

import datetime as dt

import duckdb
import pytest

from havn.engine.matching import lists
from havn.engine.matching.pair import apart, match

TABLES = {
    "a bank's transactions": (
        [("id", "BIGINT"), ("posted_date", "DATE"), ("description", "VARCHAR"), ("amount_currency", "DECIMAL(24,6)"),
         ("bank_statement_id", "BIGINT"), ("bank_reconciliation_match_sum", "DECIMAL(24,6)"), ("payment_id", "VARCHAR"),
         ("kid", "VARCHAR")],
        ("posted_date", "amount_currency", "kid", "description")),
    "a ledger": (
        [("id", "BIGINT"), ("voucher_number", "INTEGER"), ("date", "DATE"), ("account_number", "INTEGER"),
         ("amount", "DECIMAL(18,2)"), ("amount_vat", "DECIMAL(18,2)"), ("description", "VARCHAR"),
         ("invoice_number", "VARCHAR")],
        ("date", "amount", "invoice_number", "description")),
    "a shop's payouts": (
        [("payout_id", "VARCHAR"), ("created_at", "TIMESTAMP"), ("payout_date", "DATE"),
         ("gross_amount", "DECIMAL(18,2)"),
         ("fee_amount", "DECIMAL(18,2)"), ("net_amount", "DECIMAL(18,2)")],
        ("payout_date", "net_amount", "payout_id", None)),
    "Norwegian names": (
        [("dato", "DATE"), ("forfallsdato", "DATE"), ("beløp", "DOUBLE"), ("tekst", "VARCHAR"),
         ("ordrenummer", "VARCHAR")],
        ("dato", "beløp", "ordrenummer", "tekst")),
}


@pytest.mark.parametrize("name", TABLES)
def test_the_columns_are_known_by_name_and_type(name):
    named, want = TABLES[name]
    got = lists.columns(named)
    assert tuple(got[k] for k in ("day", "amount", "reference", "text")) == want


def test_a_table_without_money_or_days_is_no_list():
    assert lists.columns([("id", "BIGINT"), ("date", "DATE"), ("quantity", "INTEGER")]) is None
    assert lists.columns([("amount", "DECIMAL(18,2)"), ("due_date", "DATE")]) is None


@pytest.fixture
def fetch():
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.ledger AS SELECT * FROM (VALUES "
                 "(DATE '2026-11-03', 1920, 1000.10, 'Kunde'), (DATE '2026-11-04', 1920, -250.00, 'Husleie'), "
                 "(DATE '2026-11-04', 6300, 250.00, 'Husleie'), (DATE '2026-11-30', 1920, 70.00, 'It''s late')) "
                 "t(date, account, amount, text)")
    conn.execute("CREATE TABLE landing.bank AS SELECT * FROM (VALUES "
                 "(TIMESTAMP '2026-11-03 10:00', -1000.10, 'A'), (TIMESTAMP '2026-11-05 09:00', 250.00, 'B'), "
                 "(TIMESTAMP '2026-12-01 09:00', -70.00, 'C'), (TIMESTAMP '2026-11-20 09:00', 35.00, 'Gebyr')) "
                 "t(booked_at, moved, text)")
    return lambda sql, limit: {"rows": conn.execute(f"{sql} LIMIT {limit}").fetchall()}


def test_one_account_of_the_ledger_against_a_bank_that_counts_the_other_way(fetch):
    books = lists.Side("landing.ledger", "date", "amount", text="text", where=("account", "1920"))
    bank = lists.Side("landing.bank", "booked_at", "moved", text="text", opposite=True)
    assert lists.Side.from_dict(books.to_dict()) == books and lists.Side.from_dict(bank.to_dict()) == bank
    span = dt.date(2026, 11, 1), dt.date(2026, 12, 5)
    (left, said), (right, theirs) = (lists.read(s, n, *span, fetch) for s, n in ((books, "l"), (bank, "r")))
    found = apart(match(left, right), dt.date(2026, 11, 30))
    assert [theirs[r.key][0] for r in found.right] == ["Gebyr"] and not found.left
    assert [said[g.left[0].key][0] for g, _ in found.later] == ["It's late"]
    assert found.difference == 3500 + 7000


def test_more_rows_than_can_be_held_against_each_other_is_said(fetch, monkeypatch):
    monkeypatch.setattr(lists, "MOST_ROWS", 2)
    with pytest.raises(lists.TooMany):
        lists.read(lists.Side("landing.ledger", "date", "amount"), "l",
                   dt.date(2026, 1, 1), dt.date(2026, 12, 31), fetch)

"""The few lines with amounts that a number is explained with."""

from __future__ import annotations

from havn.engine.wizard import made_of

COLUMNS = ["order", "quantity", "sales", "cost", "freight", "profit"]
TYPES = ["VARCHAR", "INTEGER", "DECIMAL(18,2)", "DECIMAL(18,2)", "DOUBLE", "DOUBLE"]
ROWS = [["a", 5, 1000.0, 700.0, 50.25, 249.75], ["b", 1, 300.0, 350.0, 20.0, -70.0], ["c", 2, 80.0, 0.0, 0.0, 80.0]]


def parts(rows=ROWS, masked=()):
    return made_of.by_columns(COLUMNS, rows, "profit", made_of.candidates(COLUMNS, TYPES, "profit", list(masked)))


def test_a_result_is_its_sales_less_its_costs():
    assert parts() == [{"name": "sales", "value": 1380.0}, {"name": "cost", "value": -1050.0}, {"name": "freight", "value": -70.25}]


def test_nothing_is_said_when_one_row_does_not_add_up_or_a_part_is_hidden():
    assert parts([*ROWS, ["d", 1, 10.0, 5.0, 0.0, 6.0]]) == []
    assert parts(masked=["cost"]) == []
    assert parts(ROWS[:1]) == []


def test_a_number_from_the_ledger_is_its_largest_accounts():
    columns = ["account_name", "amount"]
    rows = [["Sales", 900], ["Wages", -300], ["Wages", -100], ["Rent", -80], ["Power", -20], ["Phone", -10], ["Bank", -5]]
    assert made_of.by_name(columns, rows, "amount") == [
        {"label": "Sales", "value": 900.0}, {"label": "Wages", "value": -400.0}, {"label": "Rent", "value": -80.0},
        {"label": "Power", "value": -20.0}, {"rest": 2, "value": -15.0}]
    assert made_of.by_name(columns, rows, "amount", ["account_name"]) == []
    assert made_of.by_name(columns, rows[:1], "amount") == []

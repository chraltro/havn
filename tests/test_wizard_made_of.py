"""The few lines with amounts that a number is explained with."""

from __future__ import annotations

from havn.engine.wizard.numbers import breakdown

COLUMNS = ["order", "quantity", "sales", "cost", "freight", "profit"]
TYPES = ["VARCHAR", "INTEGER", "DECIMAL(18,2)", "DECIMAL(18,2)", "DOUBLE", "DOUBLE"]
ROWS = [["a", 5, 1000.0, 700.0, 50.25, 249.75], ["b", 1, 300.0, 350.0, 20.0, -70.0], ["c", 2, 80.0, 0.0, 0.0, 80.0]]


def parts(rows=ROWS, masked=()):
    return breakdown.by_columns(COLUMNS, rows, "profit", breakdown.candidates(COLUMNS, TYPES, "profit", list(masked)))


def test_a_result_is_its_sales_less_its_costs():
    assert parts() == [{"name": "sales", "value": 1380.0}, {"name": "cost", "value": -1050.0}, {"name": "freight", "value": -70.25}]


def test_a_result_is_told_from_the_first_amount_and_never_backwards():
    columns = ["sales", "cost", "freight", "contribution", "shared_costs", "result"]
    rows = [[1000.0, 700.0, 50.0, 250.0, 300.0, -50.0], [300.0, 200.0, 20.0, 80.0, 90.0, -10.0], [80.0, 10.0, 5.0, 65.0, 24.0, 41.0]]
    given = breakdown.candidates(columns, ["DOUBLE"] * 6, "result")
    assert [(p["name"], p["value"]) for p in breakdown.by_columns(columns, rows, "result", given)] == [
        ("sales", 1380.0), ("cost", -910.0), ("freight", -75.0), ("shared_costs", -414.0)]
    # Not "shared costs and result": that is what is left, added to what took it.
    both = [[r[3], r[4], r[5]] for r in rows]
    assert breakdown.by_columns(["contribution", "shared_costs", "result"], both, "contribution", ["shared_costs", "result"]) == []
    assert [p["value"] for p in breakdown.by_columns(["contribution", "shared_costs", "result"], both, "result", ["contribution", "shared_costs"])] == [395.0, -414.0]


def test_nothing_is_said_when_one_row_does_not_add_up_or_a_part_is_hidden():
    assert parts([*ROWS, ["d", 1, 10.0, 5.0, 0.0, 6.0]]) == []
    assert parts(masked=["cost"]) == []
    assert parts(ROWS[:1]) == []


def test_a_number_from_the_ledger_is_its_largest_accounts():
    columns = ["account_name", "amount"]
    rows = [["Sales", 900], ["Wages", -300], ["Wages", -100], ["Rent", -80], ["Power", -20], ["Phone", -10], ["Bank", -5]]
    assert breakdown.by_name(columns, rows, "amount") == [
        {"label": "Sales", "value": 900.0}, {"label": "Wages", "value": -400.0}, {"label": "Rent", "value": -80.0},
        {"label": "Power", "value": -20.0}, {"rest": 2, "value": -15.0}]
    assert breakdown.by_name(columns, rows, "amount", ["account_name"]) == []
    assert breakdown.by_name(columns, rows[:1], "amount") == []


def test_a_part_without_a_name_has_that_of_the_control_of_its_sum():
    answer = {"controls": [{"of": "SUM(labour_cost)", "label": {"nb": "Timekost i timelisten", "en": "Cost of hours"}},
                           {"of": "SUM(sales) - SUM(cost)", "label": {"nb": "Resultat", "en": "Result"}}, {"label": {"nb": "Alt"}}]}
    assert breakdown.called_by_controls(answer, "nb") == {"labour_cost": "Timekost i timelisten"}


def test_one_kind_of_row_taken_from_another():
    columns, types = ["what", "document", "amount"], ["VARCHAR", "VARCHAR", "DOUBLE"]
    rows = [["Invoice", "1", 900.0], ["Hours", "j1", -300.5], ["Invoice", "2", -50.0], ["Hours", "j2", -99.5],
            ["Materials", "j1", -20.0], ["Materials", "j3", -5.0]]
    offered = breakdown.kinds(columns, types, rows)
    assert offered == ["what", "document"]
    assert breakdown.by_kind(columns, rows, "amount", offered) == [
        {"label": "Invoice", "value": 850.0}, {"label": "Hours", "value": -400.0},
        {"label": "Materials", "value": -25.0}]
    assert breakdown.kinds(columns, types, [*rows, ["Hours", "j4", -1.0]]) == ["what"], "six documents are no kinds"
    assert breakdown.kinds(columns, types, rows, ["what"]) == ["document"]
    assert breakdown.by_kind(columns, rows[:1], "amount", offered) == [], "nothing is taken from it"
    assert breakdown.by_kind(columns, [*rows, [None, "x", 4.0]], "amount", offered) == [], "a row of no kind"

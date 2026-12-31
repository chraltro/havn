"""Unit tests with ``then``: what an incremental model or a snapshot does with what it already has."""

from __future__ import annotations

import textwrap

import pytest

from havn.engine.unit_tests import load_unit_tests, run_unit_tests

ORDERS = "columns: {id: INTEGER, amount: INTEGER, changed: DATE}"
QUERY = "SELECT id, amount, changed FROM bronze.orders\n"


@pytest.fixture
def says(tmp_path):
    """Write a model and one test of it, and run the test."""
    (tmp_path / "project.yml").write_text("name: t\n", encoding="utf-8")

    def run(config: str, test: str, query: str = QUERY, name: str = "orders.sql"):
        for folder, file, text in [
            ("transform/silver", name, f"@config schema=silver, {config}\n\n{query}" if name.endswith(".sql") else query),
            ("tests/unit", "orders.yml", "model: silver.orders\ntests:\n  - name: it\n" + textwrap.indent(textwrap.dedent(test), "    ")),
        ]:
            (tmp_path / folder).mkdir(parents=True, exist_ok=True)
            (tmp_path / folder / file).write_text(text, encoding="utf-8")
        ran = run_unit_tests(tmp_path)
        assert not ran.load_errors, ran.load_errors
        return ran.results[0]

    run.folder = tmp_path
    return run


def test_text(first: str, then: str, expect: str) -> str:
    return f"given:\n  bronze.orders:\n    {ORDERS}\n    rows: {first}\nthen:\n{textwrap.indent(textwrap.dedent(then), '  ')}\nexpect: {expect}\n"


test_text.__test__ = False

LATE = test_text(
    "[[1, 10, 2024-01-01], [2, 20, 2024-01-02]]",
    "- add: {bronze.orders: {rows: [[1, 15, 2024-01-03]]}}",
    "{rows: [{id: 1, amount: 15}, {id: 2, amount: 20}]}",
)


@pytest.mark.parametrize("strategy", ["merge", "delete+insert"])
def test_a_late_change_replaces_the_row(says, strategy):
    got = says(f"materialized=incremental, unique_key=id, incremental_strategy={strategy}, watermark=changed", LATE)
    # The source has both versions of row 1: only the filter keeps the old one out.
    assert (got.status, got.message) == ("pass", "")


def test_a_wrong_filter_fails_and_the_message_says_after_which_load(says):
    got = says(
        'materialized=incremental, unique_key=id, incremental_filter=WHERE id > (SELECT max(id) FROM {this})', LATE)
    assert got.status == "fail", got.message
    assert got.message == "after load 2 of 2: 1 expected row(s) missing, 1 unexpected row(s)"
    assert got.missing_rows == [{"id": 1, "amount": 15}] and got.unexpected_rows == [{"id": 1, "amount": 10}]


def test_a_load_with_nothing_new_and_one_that_is_repeated_change_nothing(says):
    test = test_text("[[1, 10, 2024-01-01]]", "- expect: {rows: [{id: 1}]}\n-\n", "{rows: [{id: 1, amount: 10}]}")
    assert says("materialized=incremental, unique_key=id", test).message == ""
    twice = says("materialized=incremental, incremental_strategy=append", test)
    assert (twice.status, twice.message) == ("fail", "after load 2 of 3: 0 expected row(s) missing, 1 unexpected row(s)")


def test_the_table_can_hold_something_else_at_a_later_load(says):
    test = test_text(
        "[[1, 10, 2024-01-01], [2, 20, 2024-01-01]]",
        "- given: {bronze.orders: {columns: {id: INTEGER, amount: INTEGER, changed: DATE, city: VARCHAR}, "
        "rows: [[1, 11, 2024-01-02, Oslo]]}}",
        "{rows: [{id: 1, amount: 11, city: Oslo}, {id: 2, amount: 20, city: null}]}",
    )
    query = "SELECT * FROM bronze.orders\n"
    assert says("materialized=incremental, unique_key=id, on_schema_change=append_new_columns", test, query).status == "pass"
    got = says("materialized=incremental, unique_key=id, on_schema_change=fail", test, query)
    assert got.status == "error" and got.message.startswith("load 2 of 2 failed:")


def test_the_same_as_a_full_build_counts_rows_and_looks_at_types(says):
    query = "SELECT id, sum(amount) AS amount FROM bronze.orders GROUP BY id\n"
    test = test_text("[[1, 10, 2024-01-01], [2, 5, 2024-01-01]]",
                     "- add: {bronze.orders: {rows: [[1, 15, 2024-01-03]]}}", "{same_as_full_build: true}")
    assert says("materialized=incremental, unique_key=id", test, query).status == "pass"

    # Each load sums only what is new, so what came before is lost from the sum.
    new_only = "SELECT id, sum(amount) AS amount FROM bronze.orders WHERE changed > '2024-01-02' OR " \
               "(SELECT count(*) FROM bronze.orders) = 2 GROUP BY id\n"
    got = says("materialized=incremental, unique_key=id", test, new_only)
    assert got.status == "fail" and "not the same as a full build: " in got.message

    twice = says("materialized=incremental, incremental_strategy=append", test, query)
    assert twice.message == "after load 2 of 2: not the same as a full build: 0 row(s) missing, 2 that should not be there"


def test_a_snapshot_keeps_what_it_had(says):
    test = test_text(
        "[[1, 10, 2024-01-01]]", "- given: {bronze.orders: {rows: [{id: 1, amount: 12, changed: 2024-01-05}]}}\n-\n",
        "{rows: [{id: 1, amount: 10}, {id: 1, amount: 12}]}",
    )
    assert says("materialized=snapshot, unique_key=id", test).message == ""


def test_a_python_model_is_told_that_it_is_incremental(says):
    test = test_text("[[1, 10, 2024-01-01]]", "- add: {bronze.orders: {rows: [[2, 20, 2024-01-02]]}}",
                     "{rows: [{id: 1, how: first}, {id: 2, how: later}]}")
    query = '''
import havn

@havn.model(schema="silver", materialized="incremental", unique_key="id", depends_on=["bronze.orders"])
def orders(db, ref, is_incremental, this):
    if is_incremental:
        return ref("bronze.orders").filter(f"id > (SELECT max(id) FROM {this})").project("id, 'later' AS how")
    return ref("bronze.orders").project("id, 'first' AS how")
'''
    got = says("", test, query, name="orders.py")
    assert (got.status, got.message) == ("pass", "")


@pytest.mark.parametrize("config, why", [
    ("materialized=table", "'then' is for incremental models and snapshots, and silver.orders is a table"),
    ("materialized=incremental, incremental_strategy=microbatch, event_time=changed, batch_size=day, begin=2024-01-01",
     "a microbatch model cannot be tested with 'then'"),
])
def test_what_cannot_be_tested_so_is_said(says, config, why):
    got = says(config, LATE)
    assert got.status == "error" and why in got.message


@pytest.mark.parametrize("then, why", [
    ("{}", "'then' must be a list"),
    ("[]", "'then' must be a list"),
    ("[{adds: {}}]", "load 2 can have 'add', 'given' and 'expect', not adds"),
    ("[{add: {bronze.other: {rows: []}}}]", "load 2: bronze.other is not under 'given'"),
    ("[{add: {bronze.orders: {columns: {id: INTEGER}, rows: [[1]]}}}]", "load 2: 'columns' of bronze.orders belong under"),
    ("[{add: {bronze.orders: {rows: []}}, given: {bronze.orders: {rows: []}}}]", "is under both 'given' and 'add'"),
])
def test_a_mistake_in_the_file_is_told_with_the_load(says, then, why):
    folder = says.folder / "tests" / "unit"
    folder.mkdir(parents=True)
    (folder / "x.yml").write_text(
        f"model: silver.orders\ntests:\n  - name: it\n    given: {{bronze.orders: {{rows: [{{id: 1}}]}}}}\n"
        f"    then: {then}\n    expect: {{rows: []}}\n", encoding="utf-8")
    problems = load_unit_tests(says.folder)[1]
    assert len(problems) == 1 and why in problems[0]


def test_whole_and_broken_numbers_in_one_column_are_both_kept(says):
    test = "given:\n  bronze.orders:\n    rows: [{id: 1, amount: 1}]\nthen:\n  - add: {bronze.orders: {rows: [{id: 2, amount: 2.5}]}}\n" \
           "expect: {rows: [{id: 1, amount: 1}, {id: 2, amount: 2.5}]}\n"
    assert says("materialized=incremental, unique_key=id", test, "SELECT id, amount FROM bronze.orders\n").status == "pass"


def test_the_example_for_an_incremental_model_has_a_later_load_and_can_be_read(says):
    from havn.engine.transform import discover_all_models
    from havn.engine.unit_tests import example_for

    says("materialized=incremental, unique_key=id", LATE)
    model = discover_all_models(says.folder)[0]
    text = example_for(model, {"bronze.orders": [("id", "INTEGER"), ("amount", "INTEGER")]})
    (says.folder / "tests" / "unit" / "orders.yml").write_text(text, encoding="utf-8")
    cases, problems = load_unit_tests(says.folder)
    assert problems == [] and cases[0].to_dict()["loads"] == 2

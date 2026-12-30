"""The one line of SQL a number comes from."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from havn.engine.wizard.saved import sql_line


def model(name, query, python=None):
    return SimpleNamespace(full_name=name, query=query, python=python)


@pytest.mark.parametrize("measure,gold,line", [
    # Worked out in the metric itself.
    ("MAX(LENGTH(city))", "SELECT city FROM silver.customer", "MAX(LENGTH(city))"),
    # Worked out in the table the metric reads, or in one below it.
    ("MAX(letters)", "SELECT c.city, LENGTH(c.city) AS letters FROM silver.customer AS c", "LENGTH(city)"),
    ("MAX(letters)", "SELECT city, n AS letters FROM silver.cities", "LENGTH(city)"),
    ("MAX(letters)", "SELECT * FROM silver.star", "LENGTH(city)"),
    ("MAX(letters)", "WITH x AS (SELECT LENGTH(city) AS n FROM silver.customer) SELECT n AS letters FROM x", "LENGTH(city)"),
    ("SUM(revenue)", "SELECT o.day, SUM(o.amount) AS revenue FROM silver.o AS o JOIN silver.customer AS c USING (id) GROUP BY 1", "SUM(amount)"),
    # A column that comes as it is from the source has nothing worked out below it.
    ("SUM(amount)", "SELECT amount FROM landing.orders", "SUM(amount)"),
    ("SUM(amount)", "SELECT amount FROM silver.a, silver.b", "SUM(amount)"),
    ("SUM(amount)", "SELECT 1 AS other FROM silver.a", "SUM(amount)"),
    ("SUM(amount)", "SELECT amount FROM silver.a UNION ALL SELECT amount FROM silver.b", "SUM(amount)"),
    ("COUNT(*)", "SELECT 1 AS a FROM silver.a", "COUNT(*)"),
])
def test_the_line_is_where_the_number_is_worked_out(measure, gold, line):
    known = [model("gold.it", gold), model("silver.cities", "SELECT city, LENGTH(city) AS n FROM landing.customer"),
             model("silver.star", "SELECT city, LENGTH(city) AS letters FROM landing.customer")]
    assert sql_line.line(measure, "gold.it", known) == line


def test_a_table_in_python_or_none_leaves_the_measure_as_it_is():
    assert sql_line.line("SUM(a)", "gold.it", [model("gold.it", "", python=object())]) == "SUM(a)"
    assert sql_line.line("SUM(a)", "gold.it", []) == "SUM(a)"
    assert sql_line.line("SUM(a", "gold.it", []) == "SUM(a"


def test_tables_that_read_each_other_do_not_go_on_for_ever():
    known = [model("gold.it", "SELECT a FROM gold.that"), model("gold.that", "SELECT a FROM gold.it")]
    assert sql_line.line("SUM(a)", "gold.it", known) == "SUM(a)"

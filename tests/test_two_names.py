"""Two names that look alike, one with the sales and the other with the costs."""

from __future__ import annotations

from types import SimpleNamespace

import duckdb
import pytest

from havn.engine.semantic import MetricDef
from havn.engine.wizard.plans import two_names
from havn.engine.wizard.plans.parts import SourceMap

QUERY = "SELECT customer, sales, hours_cost FROM landing.invoice FULL JOIN landing.hours USING (customer)"
METRICS = {"earned": MetricDef(name="earned", model="gold.earned", measure="SUM(sales) - SUM(hours_cost)", dimensions=["customer"])}
ROWS = {
    "apart": [("BERGLI BYGG", 450, 0), ("Bergli Bygg AS", 0, 220), ("Nes", 10, 5)],
    "one half": [("Fjellro borettslag", 330, 0), ("Borettslaget Fjellro", 320, 70), ("Nes", 10, 5)],
    "both have both": [("BERGLI BYGG", 450, 100), ("Bergli Bygg AS", 20, 120), ("Nes", 10, 0)],
    "not alike": [("Bergli Bygg", 450, 0), ("Nes", 0, 5)],
    "two kinds of company": [("Nes AS", 450, 0), ("Nes ENK", 0, 5)],
}


def looked_at(rows: list[tuple], measure: str = METRICS["earned"].measure, one_table: bool = False) -> str | None:
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA gold")
    conn.execute("CREATE TABLE gold.earned (customer VARCHAR, sales DOUBLE, hours_cost DOUBLE)")
    conn.executemany("INSERT INTO gold.earned VALUES (?, ?, ?)", rows)
    columns = {"landing.invoice": {"customer", "sales"}, "landing.hours": {"customer", "hours_cost"}}
    query = QUERY
    if one_table:
        columns, query = {"landing.line": {"customer", "sales", "hours_cost"}}, "SELECT customer, sales, hours_cost FROM landing.line"
    sources = SourceMap({t: t for t in columns}, {t: {} for t in columns}, {"gold.earned": query}, columns)
    metrics = {"earned": MetricDef(name="earned", model="gold.earned", measure=measure, dimensions=["customer"])}
    return two_names.found(conn, SimpleNamespace(metrics=["earned"], dimensions=["customer"]), metrics, sources)


@pytest.mark.parametrize("rows, said", [("apart", True), ("one half", True), ("both have both", False), ("not alike", False),
                                        ("two kinds of company", False)])
def test_one_has_what_the_other_lacks(rows, said):
    got = looked_at(ROWS[rows])
    assert bool(got) == said
    # The model is told which part, and never who it is about.
    assert not got or "hours_cost" in got and not any(name in got for name, *_ in ROWS[rows])


def test_parts_of_one_table_belong_to_the_same_name_already():
    assert looked_at(ROWS["apart"], one_table=True) is None


def test_a_number_of_one_part_has_nothing_to_lack():
    assert looked_at(ROWS["apart"], measure="SUM(sales)") is None

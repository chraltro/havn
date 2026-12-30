"""The share of all the rows, in the line with their sums."""

from __future__ import annotations

import io
import zipfile
from decimal import Decimal

import duckdb

from havn.engine.ai.spec import QuerySpec
from havn.engine.wizard.meetings import report_file
from havn.engine.wizard.numbers import share_of_table
from havn.files import SumAbove, write_xlsx

ADMIN = {"username": "local", "role": "admin"}


def _metrics():
    from havn.engine.semantic import MetricDef

    more = {"model": "gold.sales", "dimensions": ["kind"]}
    return {"sales": MetricDef(name="sales", measure="SUM(amount)", **more), "margin": MetricDef(name="margin", measure="100 * SUM(profit) / NULLIF(SUM(amount), 0)", **more)}


def _shares(conn, got=None, **spec):
    asked = QuerySpec.from_dict({"metrics": ["sales", "margin"], "dimensions": ["kind"], **spec})
    rows = {"columns": ["kind", "sales", "margin"], "rows": [["a", 100, 10.0], ["b", 300, 50.0]], "truncated": False, **(got or {})}
    return share_of_table.shares(conn, {"slug": "a", "spec": asked.to_dict()}, _metrics(), ADMIN, asked, rows)


def test_the_share_of_all_rows_is_worked_out_and_not_added_up():
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA gold; CREATE TABLE gold.sales AS SELECT * FROM (VALUES ('a', 100, 10), ('b', 300, 150)) t(kind, amount, profit)")
    assert _shares(conn) == {"margin": 40.0}
    assert _shares(conn, limit=5000) == {"margin": 40.0}
    for less in ({"truncated": True}, {"masked": ["kind"]}, {"few": [0]}, {"rows": [["a", 100, 10.0]]}):
        assert _shares(conn, less) == {}, less
    assert _shares(conn, limit=2) == {}, "the rest of the rows are not in the table"


def test_a_sum_in_excel_is_a_formula_over_its_rows():
    table = {"columns": [{"name": "kind", "type": "VARCHAR"}, {"name": "sales", "type": "DOUBLE", "adds": True}, {"name": "margin", "type": "DOUBLE", "total": 40.0}],
             "rows": [["a", 100.1, 10.0], ["b", 300.2, 50.0]], "row_count": 2, "truncated": False}
    head, *rows = report_file._table(table, None, "nb")
    assert rows[-1] == ["Sum", SumAbove(2, Decimal("400.3")), 40.0]
    assert len(report_file._table({**table, "row_count": 9}, None, "nb")) == 3, "no sum of some of the rows"
    out = io.BytesIO()
    write_xlsx(out, {"A": (head, [*rows, [], ["more", 1, 2]])}, above=["One line"], filters=True)
    sheet = zipfile.ZipFile(out).read("xl/worksheets/sheet1.xml").decode()
    assert '<c r="B6" s="5"><f>SUM(B4:B5)</f><v>400.3</v></c>' in sheet
    assert '<autoFilter ref="A3:C5"/>' in sheet


def test_a_question_that_asks_for_subtotals_gets_them():
    got = {"columns": ["account", "kind", "cost"], "column_types": ["VARCHAR", "VARCHAR", "DOUBLE"],
           "rows": [["1", "a", 1], ["2", "a", 2], ["3", "b", 3], ["4", "b", 4]]}
    for goal in ("Kostnader gruppert med delsum", "costs with subtotals per group", "med mellomsummer"):
        assert share_of_table.subtotals({"goal": goal}, got) == "kind", goal
    assert share_of_table.subtotals({"goal": "Kostnader per konto"}, got) is None
    assert share_of_table.subtotals({"goal": "med delsum"}, {**got, "rows": got["rows"][:2]}) is None, "one group is no group"

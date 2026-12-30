"""From a number in a saved table down to the order lines, and the same line twice on one order."""

from __future__ import annotations

import datetime as dt
from functools import partial

import duckdb
import pytest

from havn.engine.wizard.numbers import drill_down, repeated_lines, rows_behind

MODELS = {
    "silver/lines": "SELECT o.order_number, o.order_date, l.product, l.product_group, l.quantity, l.line_amount FROM bronze.shop_order_line AS l "
                    "JOIN bronze.shop_order AS o USING (order_id)",
    "silver/by_month": "WITH l AS (SELECT * FROM silver.lines) SELECT product_group, CAST(date_trunc('month', order_date) AS DATE) AS sales_month, "
                       "ROUND(SUM(line_amount), 2) AS sales FROM l GROUP BY 1, 2",
    "gold/plan": "SELECT s.product_group, s.sales_month, s.sales, b.budget, s.sales - b.budget AS deviation FROM silver.by_month AS s JOIN ("
                 "SELECT product_group, month, SUM(amount) AS budget FROM bronze.budget GROUP BY ALL) AS b ON b.product_group = s.product_group AND b.month = s.sales_month",
    "gold/october": "SELECT * FROM gold.plan WHERE sales_month = DATE '2026-10-01'",
}
SOURCES = """
CREATE SCHEMA bronze; CREATE SCHEMA silver; CREATE SCHEMA gold;
CREATE TABLE bronze.shop_order AS SELECT * FROM (VALUES (1, 'N1', DATE '2026-10-03'), (2, 'N2', DATE '2026-10-20'), (3, 'N3', DATE '2026-09-30')) t(order_id, order_number, order_date);
CREATE TABLE bronze.shop_order_line AS SELECT * FROM (VALUES
    (1, 1, 'Gloves', 'Safety', 2, 100.10), (1, 2, 'Helmet', 'Safety', 1, 250.00), (2, 1, 'Gloves', 'Safety', 2, 100.10), (2, 2, 'Gloves', 'Safety', 2, 100.10),
    (2, 3, 'Drill', 'Tools', 1, 900.00), (3, 1, 'Gloves', 'Safety', 5, 250.25)) t(order_id, line_number, product, product_group, quantity, line_amount);
CREATE TABLE bronze.budget AS SELECT * FROM (VALUES ('Safety', DATE '2026-10-01', 500), ('Tools', DATE '2026-10-01', 800), ('Safety', DATE '2026-09-01', 400)) t(product_group, month, amount);
"""
DRILL = {"sql": "SELECT product_group, sales, budget, deviation FROM gold.october WHERE product_group IS NOT DISTINCT FROM $product_group",
         "params": ["product_group"], "measure_column": "sales", "aggregate": "sum"}


@pytest.fixture
def shop(tmp_path):
    conn = duckdb.connect()
    conn.execute(SOURCES)
    for name, sql in MODELS.items():
        path = tmp_path / "transform" / f"{name}.sql"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"@config materialized=table, schema={name.split('/')[0]}\n\n{sql}\n")
        conn.execute(f"CREATE TABLE {name.replace('/', '.')} AS {sql}")
    return conn, tmp_path


def _read(conn, sql, *, limit=1000, params=None):
    got = conn.execute(sql, params) if params else conn.execute(sql)
    return {"columns": [d[0] for d in got.description], "column_types": [str(d[1]) for d in got.description], "rows": [list(r) for r in got.fetchmany(limit)],
            "row_count": 0, "truncated": False}


def _under(shop, **drill):
    conn, root = shop
    return rows_behind.under(conn, root, {"drill": {**DRILL, **drill}}, partial(_read, conn), {"product_group": "Safety"}, "en")


def test_a_number_in_a_saved_table_opens_the_order_lines(shop):
    opened, saved = _under(shop)
    assert not saved
    rows = _read(shop[0], opened["sql"], params={"product_group": "Safety"})
    assert {"order_number", "order_date", "product", "quantity", "sales"} <= set(rows["columns"])
    at = {c: i for i, c in enumerate(rows["columns"])}
    assert sorted((r[at["order_number"]], r[at["product"]], float(r[at["sales"]])) for r in rows["rows"]) == [
        ("N1", "Gloves", 100.1), ("N1", "Helmet", 250.0), ("N2", "Gloves", 100.1), ("N2", "Gloves", 100.1)]


def test_each_number_opens_its_own(shop):
    opened, _ = _under(shop, measure_column="budget")
    assert [float(r[-1]) for r in _read(shop[0], opened["sql"], params={"product_group": "Safety"})["rows"]] == [500.0]
    # What is worked out of two sums is said to be so, and is no proof of itself.
    assert _under(shop, measure_column="deviation") == (None, True)
    assert _under(shop, measure_column="deviation", aggregate="ratio", denominator_column="budget") == (None, True)


def test_rows_that_do_not_add_up_to_the_number_are_not_used(shop):
    # An order that came in after the table was built.
    shop[0].execute("INSERT INTO silver.lines VALUES ('N9', DATE '2026-10-31', 'Boots', 'Safety', 1, 10)")
    assert _under(shop) == (None, True)


def test_a_query_that_has_the_rows_already_is_left_alone(shop):
    conn, root = shop
    raw = {**DRILL, "sql": "SELECT order_number, product, line_amount AS sales FROM silver.lines WHERE product_group = $product_group"}
    assert drill_down.rows(conn, root, raw) == (None, False)
    # One that shows nothing to tell its rows apart by gets the order's number.
    bare, saved = drill_down.rows(conn, root, {**DRILL, "sql": "SELECT CASE WHEN quantity > 1 THEN line_amount ELSE 0 END AS sales FROM silver.lines WHERE product_group = $product_group"})
    assert not saved and "order_number" in _read(conn, bare, params={"product_group": "Safety"})["columns"]
    assert drill_down.rows(conn, root, {**DRILL, "sql": "no sql at all ("}) == (None, False)
    assert drill_down.rows(conn, root, {**DRILL, "aggregate": "max"}) == (None, False)


def test_the_same_line_twice_is_said_and_not_corrected(shop, monkeypatch):
    from havn.engine.wizard.saved import answers

    conn, root = shop
    monkeypatch.setattr(answers, "read_rows", lambda c, sql, user, **kw: _read(c, sql))
    monkeypatch.setattr(answers, "masked_columns", lambda *_: [])
    answer = {"slug": "a", "models": ["gold.plan"], "spec": {"metrics": ["sales"]}}

    def said(start, end, locale="en"):
        return repeated_lines.said(conn, root, answer, {}, locale, start, end)

    october = (dt.date(2026, 10, 1), dt.date(2026, 11, 1))
    assert said(*october) == "Order N2 has the same line twice. Look at it."
    assert said(*october, "nb") == "Ordre N2 har samme linje to ganger. Se på den."
    assert said(dt.date(2026, 9, 1), dt.date(2026, 10, 1)) is None and said(None, None) is None
    assert float(conn.execute("SELECT SUM(sales) FROM gold.plan WHERE product_group = 'Safety' AND sales_month = DATE '2026-10-01'").fetchone()[0]) == pytest.approx(550.3)
    columns = ["order_number", "product", "quantity", "sales"]
    rows = [["N1", "Gloves", 2, 1.0], ["N2", "Gloves", 2, 1.0], ["N2", "Gloves", 2, 1.0], ["N3", "Drill", 1, 5.0], ["N3", "Drill", 1, 5.0], ["N3", "Drill", 1, 5.0]]
    assert repeated_lines.in_rows(columns, rows, "en") == "2 orders have the same line several times: N2 and N3. Look at them."
    assert repeated_lines.in_rows(columns, rows, "en", masked=["order_number"]) is None
    # Two postings alike on one voucher are two people with the same pay.
    assert repeated_lines.in_rows(["voucher_number", "amount"], [[1, 5.0], [1, 5.0]], "en") is None
    assert repeated_lines.text([f"N{i}" for i in range(7)], "en") == "7 orders have the same line twice, among them N0, N1, N2. Look at them."

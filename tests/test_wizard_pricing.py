"""What a product must cost: the price after which havn itself shows no loss, beside what it is sold for now."""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

import duckdb
import pytest

from havn.engine.semantic import MetricDef
from havn.engine.wizard import answers, pricing, replying, splitting

USER = {"username": "a", "role": "admin"}

#: A drill that was cheap last year, was put up to 600 this year, and is sold with a tenth off now and then. Orders have
#: several goods in them, so that what is sold for more also takes more of the freight.
SHOP = """
CREATE SCHEMA bronze; CREATE SCHEMA gold;
CREATE TABLE bronze.acc_ledger_posting (posting_date DATE, account_number INTEGER, amount DOUBLE);
INSERT INTO bronze.acc_ledger_posting VALUES
  ('2025-11-05', 3000, -9000), ('2025-11-30', 5000, 900), ('2026-01-05', 3000, -9000), ('2026-01-31', 5000, 2900), ('2026-02-05', 3000, -5000), ('2026-02-28', 6300, 2400);
CREATE TABLE bronze.shop_order AS SELECT *, 0.0 AS amount_ex_vat FROM (VALUES
  (0, DATE '2025-11-02', 30.0), (1, DATE '2026-01-03', 60.0), (2, DATE '2026-01-09', 40.0), (3, DATE '2026-02-02', 90.0)) t(order_id, order_date, shipping_cost);
CREATE TABLE bronze.shop_order_line AS SELECT order_id, product, quantity, CAST(list_price AS DOUBLE) AS list_price,
  CAST(quantity * list_price * (1 - off) AS DOUBLE) AS line_amount, unit_cost FROM (VALUES
  (0, 'Drill', 6, 450, 0, 380), (1, 'Drill', 4, 500, 0.1, 380), (1, 'Saw', 2, 500, 0, 200), (2, 'Glue', 9, 100, 0, 20), (3, 'Drill', 3, 600, 0, 380), (3, 'Glue', 5, 100, 0, 20)
) t(order_id, product, quantity, list_price, off, unit_cost);
CREATE VIEW gold.p AS WITH l AS (
  SELECT product, CAST(date_trunc('month', order_date) AS DATE) AS m, quantity, line_amount AS sales, quantity * unit_cost AS cost,
         shipping_cost * line_amount / SUM(line_amount) OVER (PARTITION BY order_id) AS freight
  FROM bronze.shop_order_line JOIN bronze.shop_order USING (order_id)
) SELECT product, m, SUM(quantity) AS quantity, SUM(sales) AS sales, SUM(cost) AS cost, SUM(freight) AS freight, SUM(sales * rate) AS shared
FROM l LEFT JOIN ({rate}) r ON r.month = l.m GROUP BY ALL;
"""
MADE = {"kept": "SUM(sales) - SUM(cost) - SUM(freight)", "shared": "SUM(shared)", "result": "SUM(sales) - SUM(cost) - SUM(freight) - SUM(shared)"}


@pytest.fixture(autouse=True)
def this_year(monkeypatch):
    monkeypatch.setattr(pricing, "since", lambda today: date(2026, 1, 1))


class Shop:
    """The shop and its answer about losses. ``at`` is the price every drill of this year has had, in the orders and in the books."""

    def __init__(self, at: int | None = None, start: str | None = None):
        db = self.db = duckdb.connect()
        db.execute(SHOP.replace("{rate}", splitting.rate([(5000, 7999)])))
        if at:
            mine = "product = 'Drill' AND order_id > 0"
            # As many of them, each sale with as much taken off as it had.
            new = f"line_amount * {at} * (SELECT SUM(quantity) / SUM(quantity * list_price) FROM bronze.shop_order_line WHERE {mine})"
            db.execute(f"""INSERT INTO bronze.acc_ledger_posting SELECT order_date, 3000, line_amount - {new}
                FROM bronze.shop_order_line JOIN bronze.shop_order USING (order_id) WHERE {mine}""")
            db.execute(f"UPDATE bronze.shop_order_line SET line_amount = {new} WHERE {mine}")
        self.metrics = {n: MetricDef(name=n, model="gold.p", measure=m, dimensions=["product"], time_dimension="m") for n, m in MADE.items()}
        self.answer = {
            "slug": "p", "goal": "hva taper vi penger på", "title": {"nb": "Tap"}, "labels": {"nb": {"kept": "Igjen etter innkjøp og frakt"}},
            "spec": {"metrics": list(MADE), "dimensions": ["product"], "order_by": ["result asc"], "start": start}, "chart": {"type": "table"}, "models": ["gold.p"],
            "drop": {"saves": "kept", "carries": "shared", "about": None, "split": {"month": "m", "sales": "sales", "accounts": "5000-7999", "costs": None, "own": None}}}

    def read(self):
        got = answers.read_answer(self.db, self.answer, self.metrics, USER, "nb")
        left = {r[0]: r[got["columns"].index("result")] for r in got["rows"]}
        return left["Drill"], answers.headline(self.db, self.answer, self.metrics, USER, got, "nb")["opening"]

    def drill(self) -> dict:
        row = self.read()[1]["rows"][0]
        assert row["label"] == "Drill"
        return row["detail"]

    def says(self, text: str) -> dict:
        found = replying.reply(self.db, self.answer, self.metrics, USER, text, "nb", None)
        assert found, text
        return {**found, "lines": [plain(x) for x in found["lines"]]}


def plain(text: str) -> str:
    return text.replace("\u00a0", " ")


def kroner(text: str) -> int:
    return int("".join(c for c in text if c.isdigit()))


def test_the_price_is_the_one_after_which_the_answer_shows_no_loss():
    price = Shop(start="2026-01-01").drill()["price"]
    must = kroner(price["must"])
    assert plain(price["now"]) == "600 kr", "what the newest one was sold for, and not an average"
    assert Shop(must, "2026-01-01").read()[0] >= 0 > Shop(must - 1, "2026-01-01").read()[0], "the same numbers read again, with that price in the orders and the books"
    assert price["said"].replace("\u00a0", " ") == f"Selges for 600 kr nå. Må koste {must} kr for å gå i null."
    assert "like mye rabatt" in price["note"] and plain(price["vat"]["now"]) == "750 kr"


def test_a_product_has_one_price_whatever_time_the_answer_is_of():
    assert Shop().drill()["price"] == Shop(start="2026-01-01").drill()["price"]


def test_a_price_that_is_put_up_since_is_the_answer():
    shop = Shop()
    must = kroner(shop.drill()["price"]["must"])
    shop.db.execute(f"UPDATE bronze.shop_order_line SET list_price = {must + 40}, line_amount = line_amount WHERE order_id = 3 AND product = 'Drill'")
    shop.db.execute(f"UPDATE bronze.shop_order_line SET list_price = list_price - {must + 40 - 600} * 3 / 4 WHERE order_id = 1 AND product = 'Drill'")
    price = shop.drill()["price"]
    assert price["enough"] and plain(price["said"]) == f"Dere tar {must + 40} kr nå. Da taper dere ikke penger på den."


def test_no_price_is_named_where_the_way_they_are_divided_is_not_known():
    shop = Shop()
    shop.answer["drop"]["split"]["own"] = "del på antall"
    assert shop.drill()["price"] is None and "solgt" in shop.drill()["lines"][0]
    shop.answer["drop"]["split"]["own"] = None
    shop.db.execute("CREATE TABLE gold.kept AS FROM gold.p; DROP VIEW gold.p; CREATE TABLE gold.p AS SELECT * REPLACE (shared + 10 AS shared) FROM gold.kept")
    assert shop.drill()["price"] is None, "parts that are not worked out this way"


def test_a_shop_without_orders_gets_the_price_from_the_numbers_of_the_answer():
    shop = Shop()
    shop.db.execute("CREATE TABLE gold.kept AS FROM gold.p; DROP VIEW gold.p; ALTER TABLE gold.kept RENAME TO p; DROP TABLE bronze.shop_order_line")
    price = shop.drill()["price"]
    assert price["now"] is None and price["vat"] is None and plain(price["said"]).startswith("Solgt for 514 kr i snitt.")
    shop.db.execute("ALTER TABLE gold.p DROP COLUMN quantity")
    detail = shop.drill()
    assert detail["price"] is None and "høyere pris går den i null" in plain(detail["lines"][-1]), "a percentage where nobody knows how many"


def test_what_they_must_cost_is_the_products_with_now_and_must():
    shop = Shop()
    got = shop.says("hva må de koste da")
    assert [r["label"] for r in got["rows"]] == ["Drill"] and got["rows"][0]["detail"]["price"] == shop.drill()["price"]


@pytest.mark.parametrize("text, first", [
    ("drillen koster jo 600 alt", "Ja, dere tar 600 kr nå, uten mva."), ("drillen koster 750 kr i butikken", "Ja, 750 kr med mva er 600 kr uten."),
    ("vi selger drillen for 640", "Det siste salget var 2. februar 2026, til 600 kr.")])
def test_an_objection_with_a_price_is_answered_about_that_price(text, first):
    lines, must = Shop().says(text)["lines"], plain(Shop().drill()["price"]["must"])
    assert lines[0].startswith(first) and f"Den må koste {must}" in " ".join(lines)


def test_at_a_price_that_is_high_enough_it_says_so():
    assert "Med 9 000 kr taper dere ikke penger på den." in " ".join(Shop().says("drillen koster 9 000 kr")["lines"])


@pytest.mark.parametrize("today, first", [((2026, 12, 29), (2026, 1, 1)), ((2027, 3, 31), (2026, 3, 1)), ((2027, 4, 1), (2027, 1, 1)), ((2027, 1, 1), (2026, 1, 1))])
def test_the_time_nobody_named(today, first, monkeypatch):
    monkeypatch.undo()
    assert pricing.since(date(*today)) == date(*first)


def test_whole_kroner_are_rounded_up():
    price = pricing._price(1.2, 1000, None, 7, date(2026, 1, 1))
    assert price.must == math.ceil(1200 / 7) and price.got == Decimal("142.86")

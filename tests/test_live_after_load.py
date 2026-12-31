"""An ingest script havn runs tells the live models that read its tables."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from havn.engine.live import events
from havn.engine.runner import run_script
from havn.engine.transform import run_transform

LIVE = """@config materialized=incremental, live=true, incremental_strategy={strategy}{key}, incremental_filter=WHERE _havn_seq > {{watermark}}
SELECT id, amount, _havn_seq FROM landing.orders
"""


@pytest.fixture
def shop(tmp_path):
    (tmp_path / "project.yml").write_text("name: shop\n", encoding="utf-8")
    for folder in ("ingest", "transform/silver"):
        (tmp_path / folder).mkdir(parents=True)
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    yield tmp_path, conn
    conn.close()


def model(root: Path, strategy: str = "merge", name: str = "orders") -> None:
    key = ", unique_key=id" if strategy == "merge" else ""
    (root / "transform/silver" / f"{name}.sql").write_text(LIVE.format(strategy=strategy, key=key), encoding="utf-8")


def load(shop, code: str) -> dict:
    root, conn = shop
    script = root / "ingest" / "orders.py"
    script.write_text(code, encoding="utf-8")
    return run_script(conn, script, "ingest", use_circuit_breaker=False)


def table(rows: str, name: str = "landing.orders") -> str:
    return (f'db.execute("CREATE SCHEMA IF NOT EXISTS landing")\n'
            f'db.execute("CREATE OR REPLACE TABLE {name} AS SELECT * FROM (VALUES {rows}) t(id, amount)")\n')


def heard() -> tuple[list, object]:
    got: list = []
    return got, events.subscribe(got.append)


def build(shop) -> list[tuple]:
    root, conn = shop
    run_transform(conn, root / "transform")
    return conn.execute("SELECT id, amount FROM silver.orders ORDER BY ALL").fetchall()


def test_a_first_load_can_be_read_and_the_next_rows_too(shop):
    model(shop[0])
    got, stop = heard()
    try:
        assert load(shop, table("(1, 10), (2, 20)"))["status"] == "success"
        assert build(shop) == [(1, 10), (2, 20)]
        load(shop, 'db.execute("INSERT INTO landing.orders BY NAME SELECT 3 AS id, 30 AS amount")')
    finally:
        stop()
    assert [(e.source, e.watermark, e.rows) for e in got if e.source == "landing.orders"] == [("landing.orders", 2, 2), ("landing.orders", 3, 1)]
    assert build(shop) == [(1, 10), (2, 20), (3, 30)]


def test_a_changed_row_put_in_place_of_the_old_one_is_read_again(shop):
    model(shop[0])
    code = ("from havn.connectors.loading import write_rows\n"
            "write_rows(db, 'SELECT {id} AS id, {amount} AS amount', 'landing', 'orders', append=True, key='id')\n")
    load(shop, code.format(id=1, amount=10))
    load(shop, code.format(id=2, amount=20))
    assert build(shop) == [(1, 10), (2, 20)]
    load(shop, code.format(id=1, amount=11))
    assert build(shop) == [(1, 11), (2, 20)]


def test_a_table_put_in_place_of_the_old_one_is_merged(shop):
    model(shop[0])
    load(shop, table("(1, 10), (2, 20)"))
    build(shop)
    load(shop, table("(1, 11), (2, 20), (3, 30)"))
    assert build(shop) == [(1, 11), (2, 20), (3, 30)]


def test_a_replaced_table_is_not_appended_a_second_time(shop, caplog):
    model(shop[0], "append")
    load(shop, table("(1, 10)"))
    assert build(shop) == [(1, 10)]
    got, stop = heard()
    try:
        load(shop, table("(1, 10), (2, 20)"))
    finally:
        stop()
    assert got == []
    assert "silver.orders appends what it reads" in caplog.text


def test_a_script_that_announces_its_own_rows_is_not_announced_twice(shop):
    model(shop[0])
    got, stop = heard()
    try:
        load(shop, table("(1, 10)") + "from havn.engine.live import advance_source\nadvance_source(db, 'landing.orders')\n")
    finally:
        stop()
    assert [e.rows for e in got] == [1]


def test_what_a_failed_script_loaded_first_is_announced(shop):
    model(shop[0])
    got, stop = heard()
    try:
        assert load(shop, table("(1, 10)") + "raise RuntimeError('the next table')")["status"] == "error"
    finally:
        stop()
    assert [e.source for e in got] == ["landing.orders"]


def test_the_case_of_the_name_in_the_warehouse_does_not_matter(shop):
    model(shop[0])
    load(shop, table("(1, 10)", "landing.Orders"))
    assert build(shop) == [(1, 10)]


@pytest.mark.parametrize("sql", ["", "@config materialized=table\nSELECT id FROM landing.orders\n"])
def test_a_table_no_live_model_reads_is_left_as_it_is(shop, sql):
    root, conn = shop
    if sql:
        (root / "transform/silver/orders.sql").write_text(sql, encoding="utf-8")
    load(shop, table("(1, 10)"))
    assert [c[0] for c in conn.execute("DESCRIBE landing.orders").fetchall()] == ["id", "amount"]


def test_a_second_table_nobody_has_loaded_yet_does_not_stop_the_first(shop):
    root, conn = shop
    model(root)
    (root / "transform/silver/bills.sql").write_text(
        LIVE.format(strategy="merge", key=", unique_key=id").replace("landing.orders", "landing.bills"), encoding="utf-8")
    load(shop, table("(1, 10)"))
    assert conn.execute("SELECT _havn_seq FROM landing.orders").fetchall() == [(1,)]


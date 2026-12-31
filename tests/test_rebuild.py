"""A table is built again only when what it reads has changed, and each build says why."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.database import ensure_meta_table, log_run
from havn.engine.transform import run_transform
from havn.engine.transform.inputs import remembered, why_not_compared
from havn.engine.transform.models import SQLModel

CONFIG = "@config materialized=table\n\n"


@pytest.fixture
def shop(tmp_path):
    """Orders and customers, a table on each, a view that joins them and a table on the view."""
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.orders AS SELECT 1 AS id, 10 AS amount")
    conn.execute("CREATE TABLE landing.customers AS SELECT 1 AS id, 'Kari' AS name")
    write(tmp_path, "silver.orders", CONFIG + "SELECT id, sum(amount) AS amount FROM landing.orders GROUP BY id")
    write(tmp_path, "silver.customers", CONFIG + "SELECT * FROM landing.customers")
    write(tmp_path, "silver.sales", "@config materialized=view\n\nSELECT c.name, o.amount FROM silver.orders o "
                                    "JOIN silver.customers c USING (id)")
    write(tmp_path, "gold.by_name", CONFIG + "SELECT name, sum(amount) AS total FROM silver.sales GROUP BY name")
    yield conn, tmp_path
    conn.close()


def write(project, name, sql):
    path = project / "transform" / (name.replace(".", "/") + ".sql")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sql + "\n")


def run(shop, *, parallel=False, **more):
    """The names of the models that were built."""
    conn, project = shop
    if parallel:
        conn.close()
        with duckdb.connect(str(project / "warehouse.duckdb")) as own:
            results = run_transform(own, project / "transform", parallel=True, project_dir=project,
                                    db_path=str(project / "warehouse.duckdb"), **more)
    else:
        results = run_transform(conn, project / "transform", project_dir=project, **more)
    assert set(results.values()) <= {"built", "skipped"}, results
    return {name for name, status in results.items() if status == "built"}


def load(conn, *statements):
    for statement in statements:
        conn.execute(statement)
    log_run(conn, "ingest", "load.py", "success")


def why(conn, model):
    return conn.execute(
        "SELECT reason FROM _havn.run_log WHERE run_type = 'transform' AND target = ? ORDER BY started_at DESC LIMIT 1",
        [model]).fetchone()[0]


def test_a_load_that_brought_the_same_rows_builds_nothing(shop):
    conn, _ = shop
    assert len(run(shop)) == 4
    assert why(conn, "silver.orders") == "It had not been built"
    load(conn, "CREATE OR REPLACE TABLE landing.orders AS SELECT 1 AS id, 10 AS amount")
    assert run(shop) == set()
    assert why(conn, "silver.orders") == "New data was loaded, with the same rows as before"
    # Compared once: what the load brought is dealt with.
    assert run(shop) == set()
    assert why(conn, "silver.orders") == "Nothing has changed since it was built"


def test_only_what_reads_the_changed_table_is_built(shop):
    conn, _ = shop
    run(shop)
    load(conn, "UPDATE landing.customers SET name = 'Kari N'")
    assert run(shop) == {"silver.customers", "silver.sales", "gold.by_name"}
    assert why(conn, "silver.customers") == "landing.customers changed"
    assert why(conn, "gold.by_name") == "silver.customers changed", "seen through the view"


def test_a_model_that_comes_out_the_same_stops_the_rebuild(shop):
    conn, _ = shop
    run(shop)
    load(conn, "UPDATE landing.orders SET amount = 4", "INSERT INTO landing.orders VALUES (1, 6)")
    assert "gold.by_name" not in run(shop)
    assert why(conn, "silver.orders") == "landing.orders changed"
    assert why(conn, "gold.by_name") == "New build of silver.sales, with the same rows as before"


def test_rows_nobody_logged_are_seen(shop):
    conn, _ = shop
    run(shop)
    conn.execute("INSERT INTO landing.orders VALUES (2, 5)")
    assert "silver.orders" in run(shop)
    assert why(conn, "silver.orders") == "landing.orders changed"


@pytest.mark.parametrize("change", [
    "ALTER TABLE landing.customers ADD COLUMN city VARCHAR",
    "ALTER TABLE landing.customers RENAME COLUMN name TO full_name",
    "ALTER TABLE landing.customers ALTER id TYPE BIGINT",
    "UPDATE landing.customers SET name = NULL",
    "UPDATE landing.customers SET id = 0 - id",
])
def test_any_change_of_a_table_counts(shop, change):
    conn, project = shop
    for model in ("silver/sales", "gold/by_name"):
        (project / "transform" / f"{model}.sql").unlink()
    run(shop)
    load(conn, change)
    assert run(shop) == {"silver.customers"}


def test_two_equal_rows_are_not_none(shop):
    conn, _ = shop
    conn.execute("INSERT INTO landing.orders VALUES (3, 1), (3, 1), (4, 1), (4, 1)")
    run(shop)
    load(conn, "UPDATE landing.orders SET id = 3 WHERE id = 4")
    assert "silver.orders" in run(shop)


def test_the_order_of_the_rows_is_no_change(shop):
    conn, _ = shop
    conn.execute("INSERT INTO landing.orders VALUES (2, 5), (3, 7)")
    run(shop)
    load(conn, "CREATE OR REPLACE TABLE landing.orders AS SELECT * FROM landing.orders ORDER BY id DESC")
    assert run(shop) == set()


def test_workers_decide_the_same_way(shop):
    conn, project = shop
    run(shop)
    load(conn, "UPDATE landing.customers SET name = 'Kari N'")
    assert run(shop, parallel=True) == {"silver.customers", "silver.sales", "gold.by_name"}
    with duckdb.connect(str(project / "warehouse.duckdb")) as after:
        assert why(after, "silver.customers") == "landing.customers changed"
        assert why(after, "silver.orders") == "New data was loaded, with the same rows as before"


@pytest.mark.parametrize("sql, said", [
    ("SELECT id, current_date AS seen FROM landing.orders", "it uses current_date"),
    ("SELECT id FROM landing.orders WHERE id < now()::DATE - DATE '2020-01-01'", "it uses now"),
    ("SELECT id, random() AS r FROM landing.orders", "it uses random"),
])
def test_a_query_that_can_come_out_differently_is_built(shop, sql, said):
    conn, project = shop
    write(project, "silver.late", CONFIG + sql)
    run(shop)
    load(conn)
    assert run(shop) == {"silver.late"}
    assert why(conn, "silver.late") == f"New data was loaded, and {said}"


def test_so_is_what_reads_one_through_a_view(shop):
    conn, project = shop
    write(project, "silver.recent", "@config materialized=view\n\nSELECT *, today() AS day FROM landing.orders")
    write(project, "gold.recent", CONFIG + "SELECT count(*) AS n FROM silver.recent WHERE day > DATE '2020-01-01'")
    run(shop)
    load(conn)
    assert run(shop) == {"gold.recent"}


def test_a_check_that_can_come_out_differently_counts_too(shop):
    conn, project = shop
    write(project, "silver.fresh", CONFIG + "@assert id < epoch(now())\n\nSELECT id FROM landing.orders")
    run(shop)
    load(conn)
    assert run(shop) == {"silver.fresh"}


def test_an_edited_file_and_force_need_no_comparison(shop):
    conn, project = shop
    run(shop)
    write(project, "silver.customers", CONFIG + "SELECT id, upper(name) AS name FROM landing.customers")
    assert "silver.customers" in run(shop)
    assert why(conn, "silver.customers") == "Its file changed"
    assert why(conn, "gold.by_name") == "The file of a model above it changed"
    assert len(run(shop, force=True)) == 4
    assert why(conn, "silver.orders") == "Everything was to be built again"


def test_what_a_stopped_build_read_is_not_kept(shop):
    conn, project = shop
    write(project, "silver.orders", CONFIG + "@assert amount < 100\n\nSELECT id, amount FROM landing.orders")
    run(shop)
    model = SQLModel(path=project / "x.sql", name="orders", schema="silver", full_name="silver.orders", sql="",
                     query="", materialized="table")
    before = remembered(conn, model)
    load(conn, "UPDATE landing.orders SET amount = 500")
    assert run_transform(conn, project / "transform", project_dir=project)["silver.orders"] == "assertion_failed"
    assert remembered(conn, model) == before
    load(conn, "UPDATE landing.orders SET amount = 10")
    assert "silver.orders" in run(shop), "a build that was stopped is always tried again"
    assert why(conn, "silver.orders") == "A check stopped its last build"


def test_a_macro_named_as_one_of_duckdbs_functions_is_the_projects_own(shop):
    conn, project = shop
    write(project, "silver.rounded", CONFIG + "SELECT round(amount) AS amount FROM landing.orders")
    run(shop)
    load(conn)
    assert run(shop) == set()
    conn.execute("CREATE MACRO round(x) AS x * 2")
    load(conn)
    assert run(shop) == {"silver.rounded"}


@pytest.mark.parametrize("sql", [
    "SELECT * FROM read_csv('orders.csv')",
    "SELECT * FROM 'orders.parquet'",
    "SELECT our_own_macro(id) FROM landing.orders",
    "SELECT * FROM landing.orders USING SAMPLE 10%",
    "SELECT * FROM landing.orders TABLESAMPLE 10%",
    "SELECT * FROM other.main.orders",
    "SELECT nextval('numbers') FROM landing.orders",
    "SELECT getvariable('day') FROM landing.orders",
    "SELECT uuid() FROM landing.orders",
    "SELECT age(TIMESTAMP '2020-01-01') FROM landing.orders",
    "SELECT * FROM query('SELECT 1')",
    "SELECT * FROM query_table('landing.orders')",
])
def test_what_cannot_be_compared(tmp_path, sql):
    write(tmp_path, "silver.x", CONFIG + sql)
    from havn.engine.transform import discover_models

    [model] = discover_models(tmp_path / "transform")
    assert why_not_compared(duckdb.connect(), model)


@pytest.mark.parametrize("sql", [
    "SELECT id, row_number() OVER (PARTITION BY id ORDER BY amount) AS n FROM landing.orders QUALIFY n = 1",
    "WITH a AS (SELECT * FROM landing.orders) SELECT coalesce(sum(amount) FILTER (WHERE id IN (1, 2)), 0) AS s FROM a",
    "SELECT date_trunc('month', at) AS month, 'now()' AS note, amount::DECIMAL(18, 2) AS a FROM landing.orders",
    "SELECT * EXCLUDE (id), struct_pack(a := 1) AS s, list_transform([1], lambda x: x + 1) FROM landing.orders",
    "SELECT unnest(string_split(name, ' ')) AS part, regexp_replace(name, 'a', 'b') FROM landing.orders",
    "SELECT * FROM range(10) r(i) LEFT JOIN landing.orders o ON (o.id = r.i) WHERE NOT EXISTS (SELECT 1 FROM landing.b)",
    "SELECT CASE WHEN (id = 1) THEN CAST(id AS VARCHAR) ELSE try_cast(name AS VARCHAR) END FROM landing.orders",
])
def test_what_can(tmp_path, sql):
    write(tmp_path, "silver.x", CONFIG + "@assert unique(id)\n@assert no_nulls(id)\n@assert row_count > 0\n\n" + sql)
    from havn.engine.transform import discover_models

    [model] = discover_models(tmp_path / "transform")
    assert why_not_compared(duckdb.connect(), model) is None

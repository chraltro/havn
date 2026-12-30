"""A join that stops finding its rows gives no error. The build notices the column it leaves empty, and says so."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.anomaly import lost_values
from havn.engine.transform import run_transform
from havn.engine.wizard.saved import answers

LINES = """@config materialized=table
@assert {check}

SELECT o.order_id, coalesce(i.month, o.month) AS month, o.amount - i.amount AS difference
FROM landing.orders o LEFT JOIN landing.invoices i ON i.number = o.number
"""


@pytest.fixture
def shop(tmp_path):
    (tmp_path / "project.yml").write_text(
        "name: t\ndatabase:\n  path: warehouse.duckdb\nrewind:\n  enabled: false\n", encoding="utf-8")
    (tmp_path / "transform" / "silver").mkdir(parents=True)
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.invoices AS SELECT i::VARCHAR AS number, 2 AS month, 10 AS amount FROM range(100) t(i)")
    conn.execute("CREATE TABLE landing.orders AS SELECT i AS order_id, i::VARCHAR AS number, 1 AS month, 10 AS amount FROM range(100) t(i)")

    def build(check="abs(difference) < 0.005"):
        (tmp_path / "transform" / "silver" / "lines.sql").write_text(LINES.format(check=check), encoding="utf-8")
        return run_transform(conn, tmp_path / "transform", project_dir=tmp_path, force=True)

    yield tmp_path, conn, build
    conn.close()


def _check(conn):
    return conn.execute("SELECT passed, severity, detail FROM _havn.assertion_results ORDER BY checked_at DESC LIMIT 1").fetchone()


def _notes(project, conn, user=None):
    answer = {"slug": "sales", "models": ["silver.lines"], "sources": []}
    passed = [{"id": "control_a", "label": "The ledger", "status": "pass"}]
    return answers.shown_checks(conn, project, passed, answer, user or {"username": "a", "role": "admin"}, "en")


def test_a_key_with_a_stray_blank_is_told_of_by_the_check_the_front_page_and_the_answer(shop):
    project, conn, build = shop
    build()
    assert _check(conn)[0] is True and [c["status"] for c in _notes(project, conn)] == ["pass"]

    conn.execute("UPDATE landing.orders SET number = number || ' '")
    assert build() == {"silver.lines": "built"}, "it is a warning: what is below still builds"
    passed, severity, detail = _check(conn)
    assert (passed, severity) == (False, "warn")
    assert detail == "nothing left to test: difference is empty in every row, and had values before"
    assert lost_values(conn) == [{"model": "silver.lines", "column": "difference", "share": 100.0}]
    [_, note] = _notes(project, conn)
    assert note["status"] == "warn" and "may be wrong even where the checks agree" in note["label"]
    assert note["detail"] == "difference in silver.lines is now empty in every row, and had values before"

    # Building the same wrong table again does not make it right.
    build()
    assert _check(conn)[0] is False and len(_notes(project, conn)) == 2

    conn.execute("UPDATE landing.orders SET number = trim(number)")
    build()
    assert _check(conn)[0] is True and len(_notes(project, conn)) == 1

    # And the next time it goes, it is told of again.
    conn.execute("UPDATE landing.orders SET number = number || ' '")
    build()
    assert _check(conn)[0] is False and len(_notes(project, conn)) == 2


def test_a_loss_in_a_part_of_the_rows_is_told_of_when_it_is_far_more_than_ever(shop):
    project, conn, build = shop
    for _ in range(3):
        build()
    conn.execute("UPDATE landing.orders SET number = number || ' ' WHERE order_id < 5")
    build()
    assert lost_values(conn) == [], "a few rows are what a day may bring"
    conn.execute("UPDATE landing.orders SET number = number || ' ' WHERE order_id BETWEEN 5 AND 39")
    build()
    assert lost_values(conn) == [{"model": "silver.lines", "column": "difference", "share": 40.0}]
    assert "far more rows than before" in _notes(project, conn)[1]["detail"]


def test_a_column_that_never_had_values_is_nothing_new(shop):
    project, conn, build = shop
    conn.execute("UPDATE landing.orders SET number = number || ' '")
    for _ in range(4):
        build()
    assert _check(conn)[0] is True and lost_values(conn) == []


@pytest.mark.parametrize("check", ["difference IS NULL OR difference < 1", "row_count > 0"])
def test_a_check_that_says_something_about_empty_cells_stands(shop, check):
    _, conn, build = shop
    build(check)
    conn.execute("UPDATE landing.orders SET number = number || ' '")
    build(check)
    assert _check(conn)[0] is True


def test_an_answer_further_down_says_so_and_one_that_does_not_read_it_does_not(shop):
    project, conn, build = shop
    (project / "transform" / "gold").mkdir()
    (project / "transform" / "gold" / "months.sql").write_text(
        "@config materialized=table\n\nSELECT month, count(*) AS n FROM silver.lines GROUP BY month\n", encoding="utf-8")
    (project / "transform" / "gold" / "stock.sql").write_text("@config materialized=table\n\nSELECT 1 AS n\n", encoding="utf-8")
    build()
    conn.execute("UPDATE landing.orders SET number = number || ' '")
    build()
    said = lambda *models: answers.shown_checks(conn, project, [], {"slug": "x", "models": list(models)}, {"username": "a", "role": "admin"}, "nb")  # noqa: E731
    assert [c["detail"] for c in said("gold.months")] == ["difference i silver.lines er nå tom i alle rader, og hadde verdier før"]
    assert said("gold.stock") == []


def test_a_reader_a_mask_applies_to_is_not_told_which_column(shop):
    from havn.engine.masking import create_policy

    project, conn, build = shop
    build()
    create_policy(conn, schema_name="landing", table_name="orders", column_name="amount", method="redact",
                  exempted_roles=["admin"])
    conn.execute("UPDATE landing.orders SET number = number || ' '")
    build()
    [_, note] = _notes(project, conn, {"username": "v", "role": "viewer"})
    assert set(note) == {"id", "label", "status"} and "difference" not in str(note)


def test_the_front_page_names_the_column(shop, monkeypatch):
    from fastapi.testclient import TestClient

    import havn.server.app as server_app
    from havn.server import deps

    project, conn, build = shop
    build()
    conn.execute("UPDATE landing.orders SET number = number || ' '")
    build()
    conn.close()
    monkeypatch.setattr(server_app, "PROJECT_DIR", project)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    deps.reset_shared_conn()
    deps.clear_config_cache()
    try:
        home = TestClient(server_app.app).get("/api/home").json()
    finally:
        deps.reset_shared_conn()
    titles = {a["kind"]: (a["title"], a["detail"]) for a in home["attention"]}
    assert titles["anomaly"] == ("difference lost its values in silver.lines", "difference is empty in every row, and had values before")
    assert "nothing left to test" in str(titles["assertion"])

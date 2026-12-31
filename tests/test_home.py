"""Tests for GET /api/home (the Home page's health aggregation)."""
from __future__ import annotations

import json

import duckdb
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: harbour\ndatabase:\n  path: warehouse.duckdb\n")
    for layer in ("bronze", "silver", "gold"):
        (tmp_path / "transform" / layer).mkdir(parents=True)
    (tmp_path / "transform" / "bronze" / "orders.sql").write_text(
        "@config materialized=table, schema=bronze\n"
        "@source_freshness landing.orders, max_age=6h, on=loaded_at, severity=warn\n\n"
        "SELECT * FROM landing.orders\n"
    )
    (tmp_path / "transform" / "silver" / "enriched.sql").write_text(
        "@config materialized=table, schema=silver\n"
        "@assert no_nulls(customer_id)\n"
        "@assert order_id > 0\n"
        "@assert order_id < 3, severity=warn\n\n"
        "SELECT order_id, customer_id FROM bronze.orders\n"
    )
    (tmp_path / "transform" / "gold" / "report.sql").write_text(
        "@config materialized=table, schema=gold\n\n"
        "SELECT COUNT(*) AS n FROM bronze.orders\n"
    )
    # Reads the model whose error-level check fails, so the engine blocks it.
    (tmp_path / "transform" / "gold" / "blocked.sql").write_text(
        "@config materialized=table, schema=gold\n\n"
        "SELECT * FROM silver.enriched\n"
    )
    (tmp_path / "transform" / "gold" / "broken.sql").write_text(
        "@config materialized=table, schema=gold\n\n"
        "SELECT no_such_column FROM bronze.orders\n"
    )
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA landing")
    conn.execute(
        "CREATE TABLE landing.orders AS SELECT * FROM "
        "(VALUES (1, 10), (2, NULL), (3, 30)) t(order_id, customer_id)"
    )
    conn.close()
    return tmp_path


@pytest.fixture
def client(project):
    import havn.server.app as server_app

    server_app.PROJECT_DIR = project
    return TestClient(server_app.app)


def test_home_before_build(client):
    data = client.get("/api/home").json()
    assert data["project_name"] == "harbour"
    assert data["has_data"] is True  # landing.orders exists
    assert data["tiles"]["models"] == {"total": 5, "changed": 0, "never_built": 5, "up_to_date": 0, "failing": 0, "skipped": 0}
    assert data["attention"] == []
    schemas = [layer["schema"] for layer in data["layers"]]
    assert schemas == ["landing", "bronze", "silver", "gold"]
    assert data["layers"][0]["models"][0]["status"] == "source"


def test_home_after_build(client, project):
    client.post("/api/transform", json={"force": True})

    # A late source, a broken contract and an anomaly, written the way the
    # engine writes them.
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    conn.execute(
        "INSERT INTO _havn.source_freshness (id, model_path, source_table, on_column, "
        "max_age_seconds, age_seconds, is_stale, severity, checked_at) VALUES "
        "('f1', 'bronze.orders', 'landing.orders', 'loaded_at', 21600, 93600, true, 'warn', now())"
    )
    (project / "contracts").mkdir()
    (project / "contracts" / "report.yml").write_text(
        "contracts:\n  - name: report_ok\n    model: gold.report\n    assertions: ['n > 5']\n")
    from havn.engine.database import ensure_meta_table

    ensure_meta_table(conn)
    conn.execute(
        "INSERT INTO _havn.contract_results (contract_name, model, passed, severity, detail) "
        "VALUES ('report_ok', 'gold.report', false, 'error', ?)",
        [json.dumps([{"expression": "n > 5", "passed": False, "detail": "got 3"}])],
    )
    conn.execute(
        "INSERT INTO _havn.anomaly_log (id, model_name, metric, current_value, mean_value, "
        "stddev_value, z_score, direction, message, detected_at) VALUES "
        "('a1', 'silver.enriched', 'row_count', 3, 50, 5, -9.4, 'low', 'row count 3 vs mean 50', now())"
    )
    conn.close()

    data = client.get("/api/home").json()
    tiles = data["tiles"]
    # silver.enriched fails its check, gold.broken does not build, and gold.blocked waits for the first.
    assert tiles["models"] == {"total": 5, "changed": 0, "never_built": 0, "up_to_date": 2, "failing": 2, "skipped": 1}
    assert data["failing"] == ["gold.broken", "report_ok", "silver.enriched"]
    assert tiles["checks"] == {"passed": 1, "failed": 1, "warned": 1, "not_run": 0, "contracts_failed": 1}
    assert tiles["last_run"]["status"] == "failed"
    assert tiles["warehouse"]["size_bytes"] > 0

    kinds = [(a["kind"], a["severity"], a["subject"]) for a in data["attention"]]
    # The first build was stopped, so there are no earlier rows. A warning stops nothing.
    assert [a.get("earlier_rows") for a in data["attention"] if a["kind"] == "assertion"] == [False, None]
    # Errors first (build, assertion, contract), then warnings.
    assert kinds[:3] == [
        ("build", "error", "gold.broken"),
        ("assertion", "error", "silver.enriched"),
        ("contract", "error", "gold.report"),
    ]
    assert set(kinds[3:]) == {
        ("assertion", "warn", "silver.enriched"),
        ("freshness", "warn", "landing.orders"),
        ("anomaly", "warn", "silver.enriched"),
    }
    failed_check = data["attention"][1]
    assert failed_check["path"] == "transform/silver/enriched.sql"
    # The table is not there: the build was taken back, and its rows are read from the model's query.
    assert failed_check["sql"].startswith("WITH rejected_build AS (")
    assert failed_check["sql"].endswith('SELECT * FROM rejected_build WHERE "customer_id" IS NULL')
    contract = data["attention"][2]
    assert contract["detail"] == "n > 5 got 3"
    fresh = next(a for a in data["attention"] if a["kind"] == "freshness")
    assert fresh["detail"].startswith("last load 26h ago, expected within 6h")

    assert data["runs"] and data["runs"][-1]["status"] == "failed"

    layers = {layer["schema"]: {m["name"]: m["status"] for m in layer["models"]} for layer in data["layers"]}
    assert layers["silver"]["enriched"] == "failing"
    assert layers["gold"]["broken"] == "failing"
    assert layers["gold"]["report"] == "fresh"
    assert layers["gold"]["blocked"] == "blocked"
    # Failing models sort first within a layer.
    assert data["layers"][-1]["models"][0]["status"] == "failing"


def test_home_opens_a_failed_build_at_the_line_it_named(client, project):
    from havn.engine.database import ensure_meta_table, log_run

    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    ensure_meta_table(conn)
    log_run(conn, "transform", "gold.report", "error",
            error="pre-build validation (line 3): Column 'nope' not found in table 'bronze.orders'")
    log_run(conn, "transform", "bronze.orders", "error", error="Binder Error: something else")
    conn.close()
    builds = {a["subject"]: a for a in client.get("/api/home").json()["attention"] if a["kind"] == "build"}
    assert builds["gold.report"]["line"] == 3
    assert builds["gold.report"]["path"] == "transform/gold/report.sql"
    assert builds["bronze.orders"]["line"] is None


def test_home_marks_edited_models_changed(client, project):
    client.post("/api/transform", json={"force": True})
    f = project / "transform" / "gold" / "report.sql"
    f.write_text(f.read_text().replace("COUNT(*) AS n", "COUNT(*) AS n, 1 AS extra"))
    data = client.get("/api/home").json()
    assert data["tiles"]["models"]["changed"] == 1
    gold = next(layer for layer in data["layers"] if layer["schema"] == "gold")
    assert {m["name"]: m["status"] for m in gold["models"]}["report"] == "changed"


def test_home_ignores_results_for_removed_checks(client, project):
    client.post("/api/transform", json={"force": True})
    f = project / "transform" / "silver" / "enriched.sql"
    f.write_text(f.read_text().replace("@assert no_nulls(customer_id)\n", ""))
    data = client.get("/api/home").json()
    assert not any(
        a["kind"] == "assertion" and "no_nulls" in a["detail"] for a in data["attention"]
    )


def _say_failed(project, *rows):
    from havn.engine.database import ensure_meta_table, log_run

    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    ensure_meta_table(conn)
    for run_type, target in rows:
        log_run(conn, run_type, target, "error", error="Catalog Error: something")
    conn.close()


def _builds(client):
    return {a["subject"]: a["path"] for a in client.get("/api/home").json()["attention"] if a["kind"] == "build"}


def test_home_forgets_a_failure_when_its_file_is_gone(client, project):
    for folder, name in (("ingest", "pay.py"), ("export", "send.py")):
        (project / folder).mkdir()
        (project / folder / name).write_text("print(1)\n")
    _say_failed(project, ("ingest", "pay.py"), ("export", "send.py"), ("transform", "gold.report"), ("import", "landing.budget"))
    assert _builds(client) == {
        "pay.py": "ingest/pay.py", "send.py": "export/send.py", "gold.report": "transform/gold/report.sql", "landing.budget": None}
    (project / "ingest" / "pay.py").unlink()
    (project / "transform" / "gold" / "report.sql").unlink()
    assert set(_builds(client)) == {"send.py", "landing.budget"}


def test_home_forgets_what_a_removed_model_or_contract_said(client, project):
    from havn.engine.database import ensure_meta_table

    client.post("/api/transform", json={"force": True})
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    ensure_meta_table(conn)
    conn.execute("INSERT INTO _havn.contract_results (contract_name, model, passed, severity) VALUES ('gone', 'gold.report', false, 'error')")
    conn.execute(
        "INSERT INTO _havn.source_freshness (id, model_path, source_table, on_column, max_age_seconds, age_seconds, is_stale, "
        "severity, checked_at) VALUES ('f1', 'bronze.orders', 'landing.old', 'at', 1, 2, true, 'error', now()), "
        "('f2', 'gold.gone', 'landing.orders', 'at', 1, 2, true, 'error', now())")
    conn.execute(
        "INSERT INTO _havn.anomaly_log (id, model_name, metric, current_value, mean_value, stddev_value, z_score, direction, "
        "message, detected_at) VALUES ('a1', 'gold.gone', 'row_count', 3, 50, 5, -9, 'low', 'x', now())")
    conn.close()
    data = client.get("/api/home").json()
    assert not [a for a in data["attention"] if a["kind"] in ("contract", "anomaly")]
    assert [a["subject"] for a in data["attention"] if a["kind"] == "freshness"] == ["landing.orders"]
    assert data["tiles"]["checks"]["contracts_failed"] == 0


def test_an_entry_put_away_comes_back_when_it_fails_again(client, project):
    client.post("/api/transform", json={"force": True})
    broken = next(a for a in client.get("/api/home").json()["attention"] if a["subject"] == "gold.broken")
    after = client.post("/api/home/dismiss", json={"key": broken["key"]}).json()
    assert "gold.broken" not in [a["subject"] for a in after["attention"]]
    assert [a["subject"] for a in after["dismissed"]] == ["gold.broken"]
    # It still counts as failing on the tiles and in its layer.
    gold = next(layer for layer in after["layers"] if layer["schema"] == "gold")
    assert {m["name"]: m["status"] for m in gold["models"]}["broken"] == "failing"
    back = client.post("/api/home/dismiss", json={"key": broken["key"], "dismissed": False}).json()
    assert "gold.broken" in [a["subject"] for a in back["attention"]] and back["dismissed"] == []
    client.post("/api/home/dismiss", json={"key": broken["key"]})
    client.post("/api/transform", json={"force": True})
    again = client.get("/api/home").json()
    assert "gold.broken" in [a["subject"] for a in again["attention"]] and again["dismissed"] == []
    assert client.post("/api/home/dismiss", json={"key": "nothing"}).status_code == 404


def test_home_shows_what_the_simple_view_warns_about(client, project):
    from havn.engine.wizard.saved import answers

    client.post("/api/transform", json={"force": True})
    (project / "simple" / "answers").mkdir(parents=True)
    (project / "simple" / "answers" / "freight.yml").write_text(
        "title: {en: Freight per order, nb: Frakt per ordre}\nmodels: [gold.report]\nsql: SELECT n FROM gold.report\n")
    path = answers.checks_path(project, "freight")
    path.parent.mkdir(parents=True, exist_ok=True)
    checks = [{"id": "answer_runs", "label": {"nb": "x", "en": "The answer is not empty"}, "status": "pass"},
              {"id": "sources", "label": {"nb": "Alle", "en": "Every source is checked"}, "status": "warn",
               "detail": {"nb": "ikke kontrollert", "en": "not checked against Tripletex"}}]
    path.write_text(json.dumps({"checked_at": "2026-12-28T12:46:43+00:00", "checks": checks}))
    data = client.get("/api/home").json()
    seen = [a for a in data["attention"] if a["kind"] == "answer"]
    assert [(a["title"], a["subject"], a["severity"]) for a in seen] == [("Answer: Freight per order", "freight", "warn")]
    assert seen[0]["detail"] == "Not checked against Tripletex"
    # First of the warnings, after everything that is wrong.
    warnings = [a for a in data["attention"] if a["severity"] == "warn"]
    assert warnings[0]["kind"] == "answer" and "since" not in seen[0]
    client.post("/api/home/dismiss", json={"key": seen[0]["key"]})
    path.write_text(json.dumps({"checked_at": "2026-12-29T12:46:43+00:00", "checks": checks}))
    assert not [a for a in client.get("/api/home").json()["attention"] if a["kind"] == "answer"]
    checks[0]["status"] = "fail"
    path.write_text(json.dumps({"checked_at": "2026-12-30T12:46:43+00:00", "checks": checks}))
    again = [a for a in client.get("/api/home").json()["attention"] if a["kind"] == "answer"]
    assert [(a["severity"], a["detail"]) for a in again] == [("error", "Does not hold: The answer is not empty · Not checked against Tripletex")]


def test_home_has_what_a_dashboard_shows_and_no_schedule_refreshes(client, project):
    """One entry for all the dashboards; before there is one, nothing is said."""
    mine = lambda: [a for a in client.get("/api/home").json()["attention"] if a["kind"] == "unscheduled"]  # noqa: E731
    assert mine() == []
    board = client.post("/api/dashboards", json={"name": "Orders"}).json()["id"]
    client.post(f"/api/dashboards/{board}/widgets", json={
        "widget_type": "table", "title": "n", "sql_query": "SELECT * FROM gold.report", "position": {"x": 1, "y": 1, "w": 6, "h": 3}})
    (entry,) = mine()
    assert entry["title"] == "2 tables behind the dashboards have no schedule" and entry["severity"] == "warn"
    assert "gold.report" in entry["detail"] and "bronze.orders" in entry["detail"]


def test_a_last_run_that_was_stopped_is_not_called_a_success(client, project):
    from havn.engine.database import ensure_meta_table

    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    ensure_meta_table(conn)
    conn.execute(
        "INSERT INTO _havn.run_log (run_type, target, status, started_at, pipeline_run_id) VALUES "
        "('transform', 'gold.a', 'success', now(), 'r1'), ('transform', 'gold.b', 'cancelled', now(), 'r1')")
    conn.close()
    got = client.get("/api/home").json()
    assert got["tiles"]["last_run"]["status"] == got["runs"][0]["status"] == "cancelled"

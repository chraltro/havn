"""How many rows a table holds, kept from a reader a row policy filters.

What the pages show was counted over every row when the table was built. A
viewer who reads only the rows of one region is not told how many there are
in all, and the stored profile of a table with a mask or a row policy is not
shown to them either.
"""

from __future__ import annotations

import json

import duckdb
import pytest
from fastapi.testclient import TestClient

from tests.people import forget


@pytest.fixture
def env(tmp_path):
    import havn.server.app as server_app
    from havn.engine.database import ensure_meta_table
    from havn.engine.masking import create_policy
    from havn.engine.row_policies import create_row_policy
    from havn.server import deps

    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: warehouse.duckdb\n")
    for name, body in (("v_people", "@config materialized=view, schema=gold\n@assert row_count > 5\n\n"
                                    "SELECT * FROM landing.people\n"),
                       ("plain", "@config materialized=table, schema=gold\n@assert row_count > 9\n\n"
                                 "SELECT * FROM landing.plain\n"),
                       ("late_people", "@config materialized=view, schema=gold\n\nSELECT * FROM landing.people\n"),
                       ("late_plain", "@config materialized=table, schema=gold\n\nSELECT * FROM landing.plain\n")):
        (tmp_path / "transform" / "gold").mkdir(parents=True, exist_ok=True)
        (tmp_path / "transform" / "gold" / f"{name}.sql").write_text(body)
    c = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    ensure_meta_table(c)
    c.execute("CREATE SCHEMA landing; CREATE SCHEMA gold")
    c.execute("CREATE TABLE landing.people AS SELECT * FROM (VALUES (1, 'Nord'), (2, 'Sør'), (3, 'Sør')) t(id, region)")
    c.execute("CREATE TABLE landing.orders AS SELECT i AS id, i * 100 AS amount FROM range(5) r(i)")
    c.execute("CREATE TABLE landing.plain AS SELECT i AS id FROM range(7) r(i)")
    c.execute("CREATE VIEW gold.v_people AS SELECT * FROM landing.people")
    c.execute("CREATE TABLE gold.plain AS SELECT * FROM landing.plain")
    c.execute("CREATE VIEW gold.late_people AS SELECT * FROM landing.people")
    c.execute("CREATE TABLE gold.late_plain AS SELECT * FROM landing.plain")
    create_row_policy(c, schema_name="landing", table_name="people", filter_sql="region = 'Nord'",
                      applies_to_roles=["viewer"])
    create_policy(c, schema_name="landing", table_name="orders", column_name="amount", method="null")
    stats = json.dumps({"id": 0.0})
    for model, rows in (("landing.people", 3), ("gold.v_people", 3), ("landing.orders", 5), ("gold.plain", 7)):
        c.execute("INSERT INTO _havn.model_state VALUES (?, 'h', 'u', 'table', now(), 10, ?)", [model, rows])
        c.execute("INSERT INTO _havn.model_profiles VALUES (?, ?, 2, ?, ?, now())", [model, rows, stats, stats])
        c.execute("INSERT INTO _havn.profile_history (id, model_path, row_count, column_count, null_percentages, distinct_counts, profiled_at, number_totals) VALUES (uuid()::VARCHAR, ?, ?, 2, ?, ?, now(), '{\"id\": {\"sum\": 6}}')",
                  [model, rows, stats, stats])
        c.execute("INSERT INTO _havn.anomaly_log VALUES (uuid()::VARCHAR, ?, 'row_count', ?, 1.0, 0.5, 4.0, 'up', "
                  "?, now())", [model, rows, f"{model} grew to {rows} rows"])
        for run in ("run-1", "run-2"):
            c.execute("INSERT INTO _havn.run_log (run_id, pipeline_run_id, run_type, target, status, started_at, "
                      "duration_ms, rows_affected) VALUES (uuid()::VARCHAR, ?, 'transform', ?, 'success', "
                      "now() - INTERVAL (CASE WHEN ? = 'run-1' THEN 2 ELSE 1 END) HOUR, 10, ?)", [run, model, run, rows])
    c.execute("INSERT INTO _havn.run_log (run_id, pipeline_run_id, run_type, target, status, started_at, duration_ms, "
              "rows_affected) VALUES (uuid()::VARCHAR, 'run-0', 'ingest', 'ingest/load.py', 'success', "
              "now() - INTERVAL 3 HOUR, 10, 15)")
    for kind, target in (("ingest", "ingest/load.py"), ("transform", "gold.plain"), ("export", "export/send.py")):
        c.execute("INSERT INTO _havn.run_log (run_id, pipeline_run_id, run_type, target, status, started_at, "
                  "duration_ms) VALUES (uuid()::VARCHAR, 'run-whole', ?, ?, 'success', now() - INTERVAL 8 HOUR, 10)",
                  [kind, target])
    for model, rows in (("gold.v_people", 3), ("gold.plain", 7)):
        c.execute("INSERT INTO _havn.assertion_results (id, model_path, expression, passed, detail, checked_at, severity) "
                  "VALUES (uuid()::VARCHAR, ?, ?, false, ?, now(), 'error')",
                  [model, "row_count > 5" if rows == 3 else "row_count > 9", f"got {rows} rows"])
    for model, rows in (("gold.late_people", 3), ("gold.late_plain", 7)):
        c.execute("INSERT INTO _havn.run_log (run_id, pipeline_run_id, run_type, target, status, started_at, "
                  "duration_ms, error) VALUES (uuid()::VARCHAR, 'run-00', 'transform', ?, 'error', "
                  "now() - INTERVAL 5 HOUR, 10, ?)", [model, f"Conversion Error: could not read the {rows} rows of 'Sør'"])
    c.execute("INSERT INTO _havn.slow_queries (id, query_text, duration_ms, row_count) VALUES "
              "(uuid()::VARCHAR, 'SELECT * FROM landing.people WHERE id = 4711', 9000, 3)")
    c.close()

    deps.reset_shared_conn()
    deps.clear_config_cache()
    forget()
    old_dir, old_auth = server_app.PROJECT_DIR, server_app.AUTH_ENABLED
    server_app.PROJECT_DIR = tmp_path
    server_app.AUTH_ENABLED = True
    anon = TestClient(server_app.app)
    token = anon.post("/api/auth/setup",
                      json={"username": "admin", "password": "adminpass1", "role": "admin"}).json()["token"]
    clients = {"admin": TestClient(server_app.app)}
    clients["admin"].headers["Authorization"] = f"Bearer {token}"
    made = clients["admin"].post("/api/users", json={"username": "viewer", "password": "viewerpass1", "role": "viewer"})
    assert made.status_code == 200, made.text
    token = anon.post("/api/auth/login", json={"username": "viewer", "password": "viewerpass1"}).json()["token"]
    clients["viewer"] = TestClient(server_app.app)
    clients["viewer"].headers["Authorization"] = f"Bearer {token}"
    yield clients
    deps.reset_shared_conn()
    deps.clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = old_dir, old_auth


def read(env, who, path):
    got = env[who].get(path)
    assert got.status_code == 200, got.text
    return got.json()


def by(items, key):
    return {item[key]: item for item in items}


def test_the_count_of_a_filtered_table_is_shown_to_an_admin_and_not_to_the_viewer(env):
    seen = by(read(env, "viewer", "/api/metrics/models"), "name")
    assert {name: m["row_count"] for name, m in seen.items()} == {
        "landing.people": None, "gold.v_people": None, "landing.orders": 5, "gold.plain": 7}
    whole = by(read(env, "admin", "/api/metrics/models"), "name")
    assert whole["landing.people"]["row_count"] == 3 and whole["gold.v_people"]["row_count"] == 3
    # What the viewer may count for themselves is one row.
    asked = env["viewer"].post("/api/query", json={"sql": "SELECT count(*) FROM landing.people"})
    assert asked.json()["rows"] == [[1]]


def test_sums_leave_the_filtered_tables_out(env):
    assert read(env, "viewer", "/api/metrics")["total_rows"] == 12
    assert read(env, "admin", "/api/metrics")["total_rows"] == 18
    seen, whole = read(env, "viewer", "/api/overview"), read(env, "admin", "/api/overview")
    assert by(seen["schemas"], "name")["landing"]["total_rows"] == 5
    assert by(whole["schemas"], "name")["landing"]["total_rows"] == 8
    assert by(seen["schemas"], "name")["gold"]["total_rows"] == 7
    assert seen["total_rows"] == 12 and whole["total_rows"] == 18


def test_a_run_of_several_kinds_of_step_is_a_pipeline_run(env):
    runs = by(read(env, "admin", "/api/history/runs"), "pipeline_run_id")
    assert runs["run-whole"]["run_type"] == "pipeline"
    assert runs["run-2"]["run_type"] == "transform" and runs["run-0"]["run_type"] == "ingest"


def test_run_history_keeps_the_rows_of_a_filtered_table_back(env):
    seen = by(read(env, "viewer", "/api/overview")["recent_runs"], "target")
    assert seen["landing.people"]["rows_affected"] is None and seen["gold.v_people"]["rows_affected"] is None
    assert seen["gold.plain"]["rows_affected"] == 7
    # A script loads several tables, and which is not written down: its sum is kept back too.
    assert seen["ingest/load.py"]["rows_affected"] is None
    assert by(read(env, "admin", "/api/overview")["recent_runs"], "target")["ingest/load.py"]["rows_affected"] == 15

    for row in read(env, "viewer", "/api/history"):
        assert (row["rows_affected"] is None) == (row["target"] not in ("gold.plain", "gold.late_plain", "landing.orders"))
    assert all(run["total_rows"] is None for run in read(env, "viewer", "/api/history/runs"))
    assert by(read(env, "admin", "/api/history/runs"), "pipeline_run_id")["run-2"]["total_rows"] == 18
    detail = by(read(env, "viewer", "/api/history/runs/run-2"), "target")
    assert detail["landing.people"]["rows_affected"] is None and detail["landing.orders"]["rows_affected"] == 5
    compared = by(read(env, "viewer", "/api/history/runs/run-2/comparison")["models"], "target")
    assert compared["landing.people"]["rows_affected"] is None
    assert compared["landing.people"]["prev_rows_affected"] is None
    assert compared["gold.plain"]["prev_rows_affected"] == 7


def test_the_first_page_and_the_graph(env):
    home = read(env, "viewer", "/api/home")
    models = {m["full_name"]: m for layer in home["layers"] for m in layer["models"]}
    assert models["gold.v_people"]["row_count"] is None and models["gold.plain"]["row_count"] == 7
    assert home["tiles"]["last_run"]["rows"] is None
    assert all(run["rows"] is None for run in home["runs"])
    whole = read(env, "admin", "/api/home")
    assert whole["tiles"]["last_run"]["rows"] == 18
    assert {m["full_name"]: m for layer in whole["layers"] for m in layer["models"]}["gold.v_people"]["row_count"] == 3

    graph = {n["id"]: n for n in read(env, "viewer", "/api/dag/orchestration")["nodes"] if n["kind"] == "transform"}
    assert graph["gold.v_people"]["row_count"] is None and graph["gold.plain"]["row_count"] == 7

    bench = read(env, "viewer", "/api/models/workbench?path=transform/gold/v_people.sql")
    assert bench["state"]["built"] is True and bench["state"]["row_count"] is None
    assert [run["rows_affected"] for run in bench["runs"]] == [None, None]
    assert read(env, "admin", "/api/models/workbench?path=transform/gold/v_people.sql")["state"]["row_count"] == 3


def test_a_stored_profile_is_not_shown_of_a_table_with_a_mask_or_a_row_policy(env):
    seen = by(read(env, "viewer", "/api/profiles"), "model")
    assert seen["landing.people"] == {**seen["landing.people"], "row_count": None, "null_percentages": {},
                                      "distinct_counts": {}}
    # A mask: the count stands, what was measured of the columns does not.
    assert seen["landing.orders"]["row_count"] == 5 and seen["landing.orders"]["distinct_counts"] == {}
    assert seen["gold.plain"]["row_count"] == 7 and seen["gold.plain"]["distinct_counts"] == {"id": 0.0}
    one = read(env, "viewer", "/api/profiles/gold.v_people")
    assert one["row_count"] is None and one["null_percentages"] == {}
    history = read(env, "viewer", "/api/anomalies/landing.people/history")
    assert len(history) == 1 and history[0] == {
        "row_count": None, "null_percentages": {}, "distinct_counts": {}, "profiled_at": history[0]["profiled_at"],
        "number_totals": {}}
    assert read(env, "admin", "/api/anomalies/landing.people/history")[0]["row_count"] == 3
    assert read(env, "admin", "/api/anomalies/landing.people/history")[0]["number_totals"] == {"id": {"sum": 6}}
    assert read(env, "admin", "/api/profiles/landing.people")["distinct_counts"] == {"id": 0.0}

    found = by(read(env, "viewer", "/api/anomalies"), "model")
    assert found["landing.people"]["current_value"] is None and "3" not in found["landing.people"]["message"]
    assert found["landing.orders"]["current_value"] is None
    assert found["gold.plain"]["current_value"] == 7 and found["gold.plain"]["message"] == "gold.plain grew to 7 rows"
    assert by(read(env, "admin", "/api/anomalies"), "model")["landing.people"]["current_value"] == 3


def test_one_tables_anomalies_are_listed_without_their_figures(env):
    seen = read(env, "viewer", "/api/anomalies/landing.people")
    assert len(seen) == 1 and seen[0]["current_value"] is None and seen[0]["z_score"] is None
    assert "3" not in seen[0]["message"]
    assert read(env, "viewer", "/api/anomalies/gold.plain")[0]["message"] == "gold.plain grew to 7 rows"
    assert read(env, "admin", "/api/anomalies/landing.people")[0]["current_value"] == 3


def test_what_a_check_or_a_failed_build_noted_is_kept_back(env):
    from havn.server.deps import DETAILS_KEPT_BACK

    for path in ("/api/assertions", "/api/assertions/gold.v_people"):
        seen = by(read(env, "viewer", path), "model")
        assert seen["gold.v_people"]["detail"] == DETAILS_KEPT_BACK and seen["gold.v_people"]["passed"] is False
        assert by(read(env, "admin", path), "model")["gold.v_people"]["detail"] == "got 3 rows"
    assert by(read(env, "viewer", "/api/assertions"), "model")["gold.plain"]["detail"] == "got 7 rows"

    checks = read(env, "viewer", "/api/models/workbench?path=transform/gold/v_people.sql")
    assert "got 3 rows" not in json.dumps(checks)
    assert "got 3 rows" in json.dumps(read(env, "admin", "/api/models/workbench?path=transform/gold/v_people.sql"))
    assert "got 7 rows" in json.dumps(read(env, "viewer", "/api/models/workbench?path=transform/gold/plain.sql"))

    for path in ("/api/history?limit=50", "/api/overview"):
        text = json.dumps(read(env, "viewer", path), ensure_ascii=False)
        assert "the 3 rows" not in text and "the 7 rows" in text, path
        assert "the 3 rows" in json.dumps(read(env, "admin", path), ensure_ascii=False), path


def test_the_first_page_tells_what_needs_a_look_without_the_figures(env):
    from havn.server.deps import DETAILS_KEPT_BACK

    seen = read(env, "viewer", "/api/home")["attention"]
    about = {(a["kind"], a["subject"]): a for a in seen}
    for kind, subject in (("anomaly", "landing.people"), ("anomaly", "gold.v_people"), ("assertion", "gold.v_people"),
                          ("build", "gold.late_people"), ("anomaly", "landing.orders")):
        assert about[kind, subject]["detail"] == DETAILS_KEPT_BACK, (kind, subject)
        assert about[kind, subject]["sql"] is None
    assert "7 rows" in about["anomaly", "gold.plain"]["detail"] and "got 7 rows" in about["assertion", "gold.plain"]["detail"]
    text = json.dumps(seen, ensure_ascii=False)
    assert "3 rows" not in text and "the 7 rows of 'Sør'" in text
    whole = json.dumps(read(env, "admin", "/api/home")["attention"], ensure_ascii=False)
    assert "landing.people grew to 3 rows" in whole and "got 3 rows" in whole


def test_freshness_and_the_documentation_leave_the_count_out(env):
    seen = by(read(env, "viewer", "/api/freshness"), "model")
    assert seen["landing.people"]["row_count"] is None and seen["gold.v_people"]["row_count"] is None
    assert seen["gold.plain"]["row_count"] == 7 and seen["landing.orders"]["row_count"] == 5
    assert by(read(env, "admin", "/api/freshness"), "model")["landing.people"]["row_count"] == 3

    def counts(who):
        docs = read(env, who, "/api/docs/structured")
        return {f"{schema['name']}.{table['name']}": table.get("row_count")
                for schema in docs["schemas"] for table in schema["tables"]}

    assert counts("viewer")["landing.people"] is None and counts("viewer")["gold.plain"] == 7
    assert counts("admin")["landing.people"] == 3
    assert "**Row count:** 3" not in read(env, "viewer", "/api/docs/markdown")["markdown"]
    assert "**Row count:** 7" in read(env, "viewer", "/api/docs/markdown")["markdown"]
    assert "**Row count:** 3" in read(env, "admin", "/api/docs/markdown")["markdown"]


def test_a_snapshot_is_listed_without_its_size(env, monkeypatch):
    from havn.engine import snapshots

    made = [snapshots.SnapshotInfo("run-1", model, rows, 2, "h", 4096 * rows, "sum", None, "2026-01-01")
            for model, rows in (("landing.people", 3), ("gold.plain", 7))]
    monkeypatch.setattr(snapshots, "get_all_snapshots", lambda *_a, **_k: made)
    monkeypatch.setattr(snapshots, "get_snapshots_for_run", lambda *_a, **_k: made)
    for path in ("/api/rewind/snapshots", "/api/rewind/snapshots/run-1"):
        seen = by(read(env, "viewer", path), "model_name")
        assert seen["landing.people"]["row_count"] is None and seen["landing.people"]["size_bytes"] is None
        assert seen["gold.plain"]["row_count"] == 7 and seen["gold.plain"]["size_bytes"] == 4096 * 7
        assert by(read(env, "admin", path), "model_name")["landing.people"]["row_count"] == 3


def test_the_slow_queries_of_everybody_are_for_an_administrator(env):
    assert read(env, "viewer", "/api/metrics/slow-queries") == []
    assert "4711" in read(env, "admin", "/api/metrics/slow-queries")[0]["query_text"]


def test_the_live_run_follows_the_same_rules_as_its_history(env, monkeypatch):
    """The stream replayed a failed build's error and the row counts to every reader."""
    from havn.server.deps import DETAILS_KEPT_BACK
    from havn.server.routes import pipeline

    said = "Conversion Error: could not read 'Kari Nordmann'"
    events = [
        ("model_end", {"name": name, "action": "transform", "status": "error", "row_count": rows,
                       "rows_affected": rows, "error": said})
        for name, rows in (("gold.v_people", 3), ("landing.orders", 5), ("gold.plain", 7), ("gold.never_built", 9))
    ] + [
        ("model_end", {"name": "load.py", "action": "ingest", "status": "success", "rows_affected": 15, "error": None}),
        ("validation", {"model": "gold.v_people", "severity": "error", "message": said, "line": 4}),
        ("contract_result", {"contract_name": "c", "model": "gold.v_people", "passed": False, "error": said,
                             "assertions": [{"expression": "row_count > 5", "passed": False, "detail": "got 3 rows"}]}),
        ("complete", {"operation": "transform", "status": "failed", "error": said}),
    ]
    held = [{"event": kind, "data": dict(data)} for kind, data in events]
    monkeypatch.setitem(pipeline.pipeline_state, "events", held)
    monkeypatch.setitem(pipeline.pipeline_state, "running", False)
    monkeypatch.setitem(pipeline.pipeline_state, "finished", True)

    def follow(who):
        text = env[who].get("/api/stream/events").text
        return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]

    people, orders, plain, new, load, check, contract, end = follow("viewer")
    assert people["error"] == DETAILS_KEPT_BACK and people["row_count"] is None and people["rows_affected"] is None
    assert orders["error"] == DETAILS_KEPT_BACK and orders["row_count"] == 5
    assert plain["error"] == said and plain["row_count"] == 7
    assert new["error"] == DETAILS_KEPT_BACK
    assert load["rows_affected"] is None and load["error"] is None
    assert check["message"] == DETAILS_KEPT_BACK and check["line"] == 4
    assert contract["error"] == DETAILS_KEPT_BACK and contract["assertions"][0]["detail"] == DETAILS_KEPT_BACK
    assert contract["assertions"][0]["expression"] == "row_count > 5"
    assert end["error"] == DETAILS_KEPT_BACK and end["status"] == "failed"

    assert follow("admin") == [e["data"] for e in held]
    assert held[0]["data"]["error"] == said, "the shared events were changed"


def written(env, statements):
    """Rows put in the bookkeeping, as the server itself would have written them."""
    from havn.server.deps import get_write_queue

    env["admin"].get("/api/overview")
    conn = get_write_queue().conn
    for sql, params in statements:
        conn.execute(sql, params)


SAID = "Conversion Error: could not read 'Kari Nordmann'"


def test_a_job_run_keeps_back_what_the_run_history_does(env):
    """A job's steps have the same counts and errors as the run history, and were shown to every reader."""
    from havn.server.deps import DETAILS_KEPT_BACK

    steps = [
        {"step": 1, "type": "ingest", "target": "load.py", "status": "success", "rows_affected": 15,
         "log_output": "loaded"},
        {"step": 2, "type": "transform", "target": "gold.v_people", "status": "error", "rows_affected": 3,
         "previous_row_count": 2, "error": SAID, "log_output": SAID},
        {"step": 3, "type": "transform", "target": "gold.plain", "status": "error", "rows_affected": 7, "error": SAID,
         "log_output": SAID},
    ]
    written(env, [("INSERT INTO _havn.job_runs (id, job_name, job_file, target, status, error, step_details) "
                   "VALUES ('jr', 'daily', 'daily.yml', 'gold', 'failure', ?, ?)", [SAID, json.dumps(steps)])])

    paths = ("/api/job-runs/jr", "/api/job-runs", "/api/jobs/daily/history")
    for path in paths:
        got = read(env, "viewer", path)
        run = got if isinstance(got, dict) else got[0]
        load, people, plain = run["step_details"]
        assert run["error"] == DETAILS_KEPT_BACK and run["status"] == "failure"
        assert load["rows_affected"] is None and load["log_output"] == "loaded"
        assert people["rows_affected"] is None and people["previous_row_count"] is None
        assert people["error"] == people["log_output"] == DETAILS_KEPT_BACK and people["status"] == "error"
        assert plain["rows_affected"] == 7 and plain["error"] == SAID
        whole = read(env, "admin", path)
        whole = whole if isinstance(whole, dict) else whole[0]
        assert whole["step_details"] == steps and whole["error"] == SAID


def test_contracts_alerts_and_deploys_follow_the_same_rule(env):
    from havn.server.deps import DETAILS_KEPT_BACK

    checks = json.dumps([{"expression": "row_count > 5", "passed": False, "detail": "got 3 rows"}])
    failed = json.dumps({"failed": {"gold.v_people": {"status": "error", "error": SAID},
                                    "gold.plain": {"status": "error", "error": SAID}}})
    written(env, [
        ("INSERT INTO _havn.contract_results (contract_name, model, passed, severity, detail) "
         "VALUES ('people', 'gold.v_people', false, 'error', ?::JSON)", [checks]),
        ("INSERT INTO _havn.contract_results (contract_name, model, passed, severity, detail) "
         "VALUES ('plain', 'gold.plain', false, 'error', ?::JSON)", [checks]),
        *[("INSERT INTO _havn.alert_log (alert_type, channel, target, message, status) "
           "VALUES ('pipeline_failure', 'slack', ?, ?, 'sent')", [target, SAID])
          for target in ("nightly", "gold.v_people", "gold.plain")],
    ])

    def contracts(who):
        return {r["contract_name"]: r["detail"] for r in read(env, who, "/api/contracts/history")}

    assert "got 3" not in contracts("viewer")["people"] and "row_count > 5" in contracts("viewer")["people"]
    assert "got 3" in contracts("viewer")["plain"] and "got 3" in contracts("admin")["people"]
    assert "got 3" not in read(env, "viewer", "/api/contracts/gold.v_people/history")[0]["detail"]

    alerts = by(read(env, "viewer", "/api/alerts"), "target")
    assert alerts["nightly"]["message"] == alerts["gold.v_people"]["message"] == DETAILS_KEPT_BACK
    assert alerts["gold.plain"]["message"] == SAID
    assert {a["message"] for a in read(env, "admin", "/api/alerts")} == {SAID}

    from havn.server.deps import get_write_queue
    from havn.server.routes.deploy import _deploys_shown_to

    def deploy(who):
        record = {"error": SAID, **json.loads(failed)}
        return _deploys_shown_to({"username": who, "role": who}, get_write_queue().conn, [record])[0]

    assert deploy("admin") == {"error": SAID, **json.loads(failed)}
    assert deploy("viewer")["error"] == DETAILS_KEPT_BACK
    assert deploy("viewer")["failed"]["gold.v_people"] == {"status": "error", "error": DETAILS_KEPT_BACK}
    assert deploy("viewer")["failed"]["gold.plain"]["error"] == SAID


def test_contracts_run_and_checked_by_a_filtered_viewer(env):
    import havn.server.app as server_app
    from havn.server.deps import DETAILS_KEPT_BACK

    folder = server_app.PROJECT_DIR / "contracts"
    folder.mkdir()
    (folder / "all.yml").write_text(
        "contracts:\n"
        "  - name: people\n    model: gold.v_people\n    assertions:\n      - row_count > 5\n"
        "  - name: plain\n    model: gold.plain\n    assertions:\n      - row_count > 9\n", encoding="utf-8")

    def details(who):
        out = {}
        for got in (env[who].post("/api/contracts/run").json()["results"],
                    env[who].post("/api/check").json()["contracts"]):
            for r in got:
                out.setdefault(r["contract_name"], set()).add(r["assertions"][0]["detail"])
        return out

    whole = details("admin")
    assert len(whole["people"]) >= 1 and DETAILS_KEPT_BACK not in whole["people"] | whole["plain"]
    seen = details("viewer")
    assert seen["people"] == {DETAILS_KEPT_BACK} and seen["plain"] == whole["plain"]


def test_versions_do_not_tell_how_large_a_filtered_table_is(env):
    tables = {name: {"row_count": rows, "columns": [{"name": "id", "type": "INTEGER"}]}
              for name, rows in (("landing.people", 2), ("landing.plain", 6))}
    written(env, [("INSERT INTO _havn.version_history (version_id, tables_snapshot) VALUES ('v1', ?)",
                   [json.dumps(tables)])])

    assert read(env, "viewer", "/api/versions")[0]["total_rows"] is None
    assert read(env, "admin", "/api/versions")[0]["total_rows"] == 8
    seen = read(env, "viewer", "/api/versions/v1")["tables"]
    assert seen["landing.people"]["row_count"] is None and seen["landing.plain"]["row_count"] == 6
    changes = by(read(env, "viewer", "/api/versions/v1/diff")["changes"], "table")
    assert changes["landing.people"]["rows_after"] is None and changes["landing.people"]["row_diff"] is None
    assert changes["landing.plain"]["rows_after"] == 7
    assert by(read(env, "admin", "/api/versions/v1/diff")["changes"], "table")["landing.people"]["rows_after"] == 3


def test_what_is_watched_has_no_figures(env):
    seen = read(env, "viewer", "/api/anomalies/watched")
    assert seen["enabled"] is True and seen["builds_needed"] == 4
    assert all(set(m) == {"model", "builds", "checked_at", "summed", "not_summed"} for m in seen["models"])


def test_where_a_ledger_differs_from_its_source_is_kept_from_a_filtered_reader(env):
    from datetime import date
    from decimal import Decimal

    from havn.engine import control_totals
    from havn.engine.row_policies import create_row_policy
    from havn.server.deps import get_write_queue

    env["admin"].get("/api/overview")
    c = get_write_queue().conn
    c.execute("CREATE TABLE landing.ledger AS SELECT DATE '2025-04-07' AS day, 1920 AS account, 100.00 AS amount")
    control_totals.keep(c, control_totals.Added("landing.ledger", "day", "account", "amount"), "Tripletex", date(2025, 1, 1), date(2025, 7, 1),
                        {(date(2025, 4, 1), "1920"): Decimal("4711.25")}, {"1920": "Bank"})

    def told(who) -> dict:
        (entry,) = [a for a in read(env, who, "/api/home")["attention"] if a["kind"] == "control"]
        return entry

    assert "4,711.25" in told("viewer")["detail"]
    create_row_policy(c, schema_name="landing", table_name="ledger", filter_sql="amount > 100", applies_to_roles=["viewer"])
    assert "4,711.25" in told("admin")["detail"]
    kept = told("viewer")
    assert "711" not in str(kept) and "1920" not in str(kept) and kept["sql"] is None

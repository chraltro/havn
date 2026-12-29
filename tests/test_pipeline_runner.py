"""The web UI's pipeline runner (``server/routes/pipeline.py``).

The browser starts a run with ``POST /api/stream/{name}/start``,
``POST /api/pipeline/start`` or ``POST /api/transform/start`` and reads its
progress as server-sent events. These tests drive the background thread
functions directly (the endpoints only start them on a thread) against real
temporary warehouses, and read the events off the shared buffer.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _project(tmp_path: Path, extra_yaml: str = "", files: dict | None = None) -> Path:
    """A project with one ingest script, one model reading it and one export."""
    project = tmp_path / "proj"
    project.mkdir()
    _write(
        project / "project.yml",
        "name: runner\ndatabase:\n  path: warehouse.duckdb\n" + extra_yaml,
    )
    defaults = {
        "ingest/orders.py": (
            "db.execute('CREATE SCHEMA IF NOT EXISTS landing')\n"
            "db.execute(\"CREATE OR REPLACE TABLE landing.orders AS "
            "SELECT * FROM (VALUES (1, 10.0), (2, 20.0)) t(order_id, amount)\")\n"
            "print('Loaded 2 rows')\n"
        ),
        "transform/bronze/orders.sql": (
            "@config materialized=table, schema=bronze\n\n"
            "SELECT order_id, amount FROM landing.orders\n"
        ),
        "export/report.py": (
            "n = db.execute('SELECT count(*) FROM bronze.orders').fetchone()[0]\n"
            "print(f'Exported {n} rows')\n"
        ),
    }
    for rel, text in {**defaults, **(files or {})}.items():
        if text is None:
            continue
        _write(project / rel, text)
    return project


@pytest.fixture
def run_events():
    """Run a thread function with the server pointed at ``project``; return its events."""
    import havn.server.app as server_app
    from havn.server.routes import pipeline

    def _run(project: Path, fn_name: str, *args) -> list[dict]:
        server_app.PROJECT_DIR = project
        server_app.AUTH_ENABLED = False
        with pipeline._pipeline_cond:
            pipeline._pipeline_state["events"] = []
            pipeline._pipeline_state["running"] = True
            pipeline._pipeline_state["finished"] = False
        pipeline._cancel_flag.clear()
        getattr(pipeline, fn_name)(*args)
        return list(pipeline._pipeline_state["events"])

    return _run


def _query(project: Path, sql: str, params: list | None = None):
    """Read the warehouse once the server has let go of it."""
    from havn.server import deps

    if deps._write_queue is not None:
        cur = deps._write_queue.conn.cursor()
        try:
            return cur.execute(sql, params or []).fetchall()
        finally:
            cur.close()
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        return conn.execute(sql, params or []).fetchall()
    finally:
        conn.close()


def _shape(events: list[dict]) -> list[tuple]:
    """Each event as (name, sorted field names), without the timestamp."""
    return [(e["event"], tuple(sorted(k for k in e["data"] if k != "ts"))) for e in events]


def _ends(events: list[dict]) -> dict[str, dict]:
    return {e["data"]["name"]: e["data"] for e in events if e["event"] == "model_end"}


USER = {"username": "local", "role": "admin"}


# ---------------------------------------------------------------------------
# The event contract with the browser
# ---------------------------------------------------------------------------

_MODEL_START = ("model_start", ("action", "name", "num"))
_MODEL_START_T = ("model_start", ("action", "materialized", "name", "num"))
_MODEL_END = (
    "model_end",
    ("action", "checks", "duration_ms", "error", "materialized", "name", "num", "row_count", "rows_affected", "status"),
)
_COMPLETE = ("complete", ("duration_seconds", "pipeline_run_id", "status", "stream"))


def test_selective_pipeline_event_contract(tmp_path, run_events):
    """Pinned before the runner was refactored: names, fields and order."""
    project = _project(tmp_path)
    events = run_events(
        project, "_run_selective_pipeline_thread",
        ["ingest", "transform", "export"], False, project, USER,
    )

    assert _shape(events) == [
        ("start", ("label", "operation", "pipeline_run_id", "steps", "stream", "total")),
        _MODEL_START, _MODEL_END,
        _MODEL_START_T, _MODEL_END,
        _MODEL_START, _MODEL_END,
        _COMPLETE,
    ]
    start = events[0]["data"]
    assert start["operation"] == "pipeline"
    assert start["label"] == "Pipeline (ingest+transform+export)"
    assert start["stream"] == "pipeline"
    assert start["steps"] == 3
    assert start["total"] == 3

    starts = [e["data"] for e in events if e["event"] == "model_start"]
    assert [(s["name"], s["action"], s["num"]) for s in starts] == [
        ("orders.py", "ingest", 1), ("bronze.orders", "transform", 2), ("report.py", "export", 3),
    ]
    assert starts[1]["materialized"] == "table"

    ends = [e["data"] for e in events if e["event"] == "model_end"]
    assert [(d["name"], d["action"], d["status"], d["num"]) for d in ends] == [
        ("orders.py", "ingest", "success", 1),
        ("bronze.orders", "transform", "built", 2),
        ("report.py", "export", "success", 3),
    ]
    assert ends[0]["materialized"] is None and ends[2]["materialized"] is None
    assert ends[1]["materialized"] == "table"
    assert ends[1]["row_count"] == 2
    assert ends[0]["rows_affected"] == 2
    assert all(d["error"] is None for d in ends)

    done = events[-1]["data"]
    assert done["stream"] == "pipeline"
    assert done["status"] == "success"
    assert done["pipeline_run_id"] == start["pipeline_run_id"]


def test_stream_event_contract(tmp_path, run_events):
    project = _project(
        tmp_path,
        "streams:\n  daily:\n    steps:\n"
        "      - ingest: [all]\n      - transform: [all]\n      - export: [all]\n",
    )
    from havn.config import load_project

    cfg = load_project(project)
    events = run_events(
        project, "_run_pipeline_thread",
        "daily", cfg.streams["daily"], project, str(project / "warehouse.duckdb"), False, USER,
    )
    assert _shape(events) == [
        ("start", ("label", "operation", "pipeline_run_id", "steps", "stream", "total")),
        _MODEL_START, _MODEL_END,
        _MODEL_START_T, _MODEL_END,
        _MODEL_START, _MODEL_END,
        _COMPLETE,
    ]
    start = events[0]["data"]
    assert (start["operation"], start["label"], start["stream"], start["steps"], start["total"]) == (
        "stream", "Pipeline daily", "daily", 1, 3,
    )
    done = events[-1]["data"]
    assert (done["stream"], done["status"]) == ("daily", "success")
    assert [e["data"]["status"] for e in events if e["event"] == "model_end"] == [
        "success", "built", "success",
    ]

    # The run is recorded for Job Results.
    rows = _query(project, "SELECT job_name, status, steps_completed FROM _havn.job_runs WHERE id = ?",
                  [start["pipeline_run_id"]])
    assert rows == [("stream (daily)", "success", 3)]


def test_second_run_skips_unchanged_model(tmp_path, run_events):
    project = _project(tmp_path)
    first = run_events(project, "_run_selective_pipeline_thread",
                       ["ingest", "transform"], False, project, USER)
    assert _ends(first)["bronze.orders"]["status"] == "built"
    second = run_events(project, "_run_selective_pipeline_thread",
                        ["transform"], False, project, USER)
    assert _ends(second)["bronze.orders"]["status"] == "skipped"
    assert second[-1]["data"]["status"] == "success"


# ---------------------------------------------------------------------------
# Models are built the way `havn transform` builds them
# ---------------------------------------------------------------------------


def _stream_project(tmp_path: Path, steps_yaml: str, files: dict | None = None, extra: str = "") -> Path:
    return _project(
        tmp_path, f"streams:\n  s:\n{extra}    steps:\n{steps_yaml}", files=files,
    )


def _run_stream(run_events, project: Path, name: str = "s", force: bool = False) -> list[dict]:
    from havn.config import load_project

    cfg = load_project(project)
    return run_events(
        project, "_run_pipeline_thread",
        name, cfg.streams[name], project, str(project / "warehouse.duckdb"), force, USER,
    )


def test_stream_builds_a_model_from_an_installed_package(tmp_path, run_events):
    """discover_models(transform/) never saw havn_packages/."""
    from havn.config import load_project
    from havn.engine.packages import install_packages

    pkg = tmp_path / "crm"
    _write(pkg / "havn_package.yml", "name: crm\nversion: 1.0.0\n")
    _write(pkg / "transform" / "bronze" / "contacts.sql",
           "@config materialized=table, schema=bronze\n\nSELECT 1 AS id, 'a@b.com' AS email\n")
    project = _stream_project(tmp_path, "      - ingest: [all]\n      - transform: [all]\n")
    with (project / "project.yml").open("a", encoding="utf-8") as f:
        f.write(f"packages:\n  - name: crm\n    path: {pkg.as_posix()}\n")
    results = install_packages(project, load_project(project))
    assert [r.status for r in results] == ["installed"]

    events = _run_stream(run_events, project)
    ends = _ends(events)
    assert ends["crm_bronze.contacts"]["status"] == "built"
    assert ends["bronze.orders"]["status"] == "built"
    assert events[-1]["data"]["status"] == "success"
    assert _query(project, "SELECT count(*) FROM crm_bronze.contacts") == [(1,)]

    # Hashes agree with the CLI's: `havn transform` right after finds nothing to do.
    from havn.engine.transform import run_transform
    from havn.server import deps

    cur = deps._write_queue.conn.cursor()
    try:
        cli = run_transform(cur, project / "transform", project_dir=project)
    finally:
        cur.close()
    assert set(cli.values()) == {"skipped"}, cli


def test_ui_run_records_perf_data(tmp_path, run_events):
    project = _project(tmp_path)
    events = run_events(project, "_run_selective_pipeline_thread",
                        ["ingest", "transform"], False, project, USER)
    run_id = events[0]["data"]["pipeline_run_id"]
    rows = _query(project, "SELECT status FROM _havn.model_perf "
                           "WHERE model_path = 'bronze.orders' AND pipeline_run_id = ?", [run_id])
    assert rows == [("success",)]


def test_stale_error_source_is_not_built(tmp_path, run_events):
    project = _project(tmp_path, files={
        "ingest/orders.py": (
            "db.execute('CREATE SCHEMA IF NOT EXISTS landing')\n"
            "db.execute(\"CREATE OR REPLACE TABLE landing.orders AS SELECT 1 AS order_id, "
            "1.0 AS amount, CAST('2020-01-01' AS TIMESTAMP) AS ts\")\n"
        ),
        "transform/bronze/orders.sql": (
            "@config materialized=table, schema=bronze\n"
            "@source_freshness landing.orders, max_age=1s, on=ts\n\n"
            "SELECT order_id, amount FROM landing.orders\n"
        ),
        "transform/silver/orders.sql": (
            "@config materialized=table, schema=silver\n\nSELECT * FROM bronze.orders\n"
        ),
        "export/report.py": None,
    })
    events = run_events(project, "_run_selective_pipeline_thread",
                        ["ingest", "transform"], False, project, USER)
    ends = _ends(events)
    # The browser shows a status it does not know as "Built", so a stale
    # source is reported as a skip, with the reason in `error`.
    assert ends["bronze.orders"]["status"] == "skipped"
    assert "source stale: landing.orders" in ends["bronze.orders"]["error"]
    # Sent as "skipped" with the reason, not the raw skipped_upstream_blocked.
    assert ends["silver.orders"]["status"] == "skipped"
    assert ends["silver.orders"]["error"] == "upstream blocked: bronze.orders"
    assert _query(project, "SELECT count(*) FROM information_schema.tables "
                           "WHERE table_schema IN ('bronze', 'silver')") == [(0,)]
    assert events[-1]["data"]["status"] == "success"


def test_snapshot_model_is_profiled(tmp_path, run_events):
    project = _project(tmp_path, files={
        "transform/silver/order_history.sql": (
            "@config materialized=snapshot, schema=silver, unique_key=order_id\n\n"
            "SELECT order_id, amount FROM bronze.orders\n"
        ),
        "export/report.py": None,
    })
    events = run_events(project, "_run_selective_pipeline_thread",
                        ["ingest", "transform"], False, project, USER)
    assert _ends(events)["silver.order_history"]["status"] == "built"
    assert _query(project, "SELECT row_count FROM _havn.model_profiles "
                           "WHERE model_path = 'silver.order_history'") == [(2,)]


def test_parent_built_in_this_run_rebuilds_the_child(tmp_path, run_events):
    """A parent rebuilt in this run means new inputs, though the child's SQL did not change."""
    project = _project(tmp_path, files={
        "transform/silver/orders.sql": (
            "@config materialized=table, schema=silver\n\nSELECT * FROM bronze.orders\n"
        ),
        "export/report.py": None,
    })
    run_events(project, "_run_selective_pipeline_thread", ["ingest", "transform"], False, project, USER)
    # The parent changes (an extra column); the child's SQL does not.
    _write(project / "transform" / "bronze" / "orders.sql",
           "@config materialized=table, schema=bronze\n\n"
           "SELECT order_id, amount, 1 AS v FROM landing.orders\n")
    events = run_events(project, "_run_selective_pipeline_thread", ["transform"], False, project, USER)
    ends = _ends(events)
    assert ends["bronze.orders"]["status"] == "built"
    assert ends["silver.orders"]["status"] == "built"
    assert _query(project, "SELECT count(*) FROM information_schema.columns "
                           "WHERE table_schema = 'silver' AND column_name = 'v'") == [(1,)]


def test_rewind_snapshots_are_taken_for_a_ui_run(tmp_path, run_events):
    from havn.engine.snapshots import get_runs, get_snapshots_for_run

    project = _project(tmp_path)
    run_events(project, "_run_selective_pipeline_thread", ["ingest", "transform"], False, project, USER)
    runs = get_runs(project, 10)
    assert len(runs) == 1
    assert (runs[0].status, runs[0].trigger, runs[0].models_run) == ("success", "ui", ["bronze.orders"])
    snaps = get_snapshots_for_run(project, runs[0].run_id)
    assert [s.model_name for s in snaps] == ["bronze.orders"]


# ---------------------------------------------------------------------------
# POST /api/transform/start
# ---------------------------------------------------------------------------


def test_transform_run_fails_on_error_assertion(tmp_path, run_events):
    project = _project(tmp_path, files={
        "transform/bronze/orders.sql": (
            "@config materialized=table, schema=bronze\n"
            "@assert row_count > 100\n\n"
            "SELECT order_id, amount FROM landing.orders\n"
        ),
    })
    run_events(project, "_run_selective_pipeline_thread", ["ingest"], False, project, USER)
    events = run_events(project, "_run_transform_thread", None, False, project)
    assert _ends(events)["bronze.orders"]["status"] == "assertion_failed"
    assert events[-1]["event"] == "complete"
    assert events[-1]["data"]["status"] == "failed"


def test_run_stopped_by_the_check_before_the_build_is_in_the_history(tmp_path, run_events):
    """Nothing is built, so the history is the only place the reason can be read later."""
    project = _project(tmp_path, files={
        "transform/bronze/orders.sql": (
            "@config materialized=table, schema=bronze\n\n"
            "SELECT order_id, amont FROM landing.orders\n"
        ),
    })
    run_events(project, "_run_selective_pipeline_thread", ["ingest"], False, project, USER)
    events = run_events(project, "_run_selective_pipeline_thread", ["transform"], False, project, USER)
    found = [e["data"] for e in events if e["event"] == "validation" and e["data"]["severity"] == "error"]
    assert found and found[0]["model"] == "bronze.orders"
    assert events[-1]["data"]["status"] == "failed"
    run_id = events[-1]["data"]["pipeline_run_id"]
    rows = _query(
        project,
        "SELECT run_type, target, status, error FROM _havn.run_log WHERE pipeline_run_id = ?",
        [run_id],
    )
    assert len(rows) == 1
    run_type, target, status, error = rows[0]
    assert (run_type, target, status) == ("transform", "bronze.orders", "error")
    assert error.startswith("pre-build validation (line 3): ") and "amont" in error


def test_model_below_one_the_check_refused_is_held_back_in_the_history(tmp_path, run_events):
    project = _project(tmp_path, files={
        "transform/bronze/orders.sql": (
            "@config materialized=table, schema=bronze\n\n"
            "SELECT order_id, amont FROM landing.orders\n"
        ),
        "transform/silver/orders.sql": (
            "@config materialized=table, schema=silver\n\n"
            "SELECT order_id FROM bronze.orders\n"
        ),
    })
    run_events(project, "_run_selective_pipeline_thread", ["ingest"], False, project, USER)
    events = run_events(project, "_run_selective_pipeline_thread", ["transform"], False, project, USER)
    rows = dict(
        (target, (status, error)) for target, status, error in _query(
            project,
            "SELECT target, status, error FROM _havn.run_log WHERE pipeline_run_id = ?",
            [events[-1]["data"]["pipeline_run_id"]],
        )
    )
    assert rows["bronze.orders"][0] == "error"
    assert rows["silver.orders"] == ("skipped", "upstream blocked: bronze.orders failed pre-build validation")


def test_transform_run_event_contract(tmp_path, run_events):
    """Same start / model_end / complete shapes as before, now with live progress."""
    project = _project(tmp_path)
    run_events(project, "_run_selective_pipeline_thread", ["ingest"], False, project, USER)
    events = run_events(project, "_run_transform_thread", ["bronze.orders"], True, project)
    assert _shape(events) == [
        ("start", ("label", "operation", "pipeline_run_id")),
        _MODEL_START_T,
        # `error` added deliberately, so a skip can say why.
        ("model_end", ("action", "checks", "duration_ms", "error", "name", "num", "row_count", "status")),
        ("complete", ("duration_seconds", "operation", "pipeline_run_id", "status")),
    ]
    assert events[0]["data"]["label"] == "Transform (bronze.orders) --force"
    end = events[2]["data"]
    assert (end["name"], end["action"], end["status"], end["row_count"], end["num"]) == (
        "bronze.orders", "transform", "built", 2, 1,
    )
    assert events[-1]["data"]["status"] == "success"


# ---------------------------------------------------------------------------
# A stream runs its own steps
# ---------------------------------------------------------------------------


def test_stream_runs_only_its_steps_and_targets(tmp_path, run_events):
    project = _stream_project(
        tmp_path,
        "      - ingest: [orders]\n      - transform: [bronze.orders]\n",
        files={
            "ingest/customers.py": (
                "db.execute('CREATE SCHEMA IF NOT EXISTS landing')\n"
                "db.execute('CREATE OR REPLACE TABLE landing.customers AS SELECT 1 AS id')\n"
            ),
            "transform/bronze/customers.sql": (
                "@config materialized=table, schema=bronze\n\nSELECT id FROM landing.customers\n"
            ),
        },
    )
    events = _run_stream(run_events, project)
    ends = _ends(events)
    assert set(ends) == {"orders.py", "bronze.orders"}
    assert events[0]["data"]["total"] == 2
    assert events[-1]["data"]["status"] == "success"
    assert _query(project, "SELECT count(*) FROM information_schema.tables "
                           "WHERE table_name = 'customers'") == [(0,)]


def test_stream_transform_targets_are_graph_selectors(tmp_path, run_events):
    project = _stream_project(
        tmp_path,
        "      - transform: ['+silver.orders']\n",
        files={
            "transform/silver/orders.sql": (
                "@config materialized=table, schema=silver\n\nSELECT * FROM bronze.orders\n"
            ),
            "transform/silver/other.sql": (
                "@config materialized=table, schema=silver\n\nSELECT 1 AS x\n"
            ),
        },
    )
    run_events(project, "_run_selective_pipeline_thread", ["ingest"], False, project, USER)
    events = _run_stream(run_events, project)
    assert set(_ends(events)) == {"bronze.orders", "silver.orders"}
    assert [e["data"]["name"] for e in events if e["event"] == "model_start"] == [
        "bronze.orders", "silver.orders",
    ]


def test_stream_runs_seed_steps(tmp_path, run_events):
    project = _stream_project(
        tmp_path,
        "      - seed: [all]\n      - transform: [silver.countries]\n",
        files={
            "seeds/countries.csv": "code,name\nNO,Norway\nDK,Denmark\n",
            "transform/silver/countries.sql": (
                "@config materialized=table, schema=silver\n\nSELECT code FROM seeds.countries\n"
            ),
        },
    )
    events = _run_stream(run_events, project)
    starts = [(e["data"]["name"], e["data"]["action"]) for e in events if e["event"] == "model_start"]
    assert starts == [("seeds.countries", "seed"), ("silver.countries", "transform")]
    ends = _ends(events)
    assert ends["seeds.countries"]["status"] == "built"
    assert ends["seeds.countries"]["row_count"] == 2
    assert ends["silver.countries"]["status"] == "built"
    assert events[-1]["data"]["status"] == "success"


def test_stream_retries_a_failed_step(tmp_path, run_events):
    marker = (tmp_path / "attempted").as_posix()
    project = _stream_project(
        tmp_path,
        "      - ingest: [flaky]\n",
        extra="    retries: 1\n    retry_delay: 0\n",
        files={
            "ingest/flaky.py": (
                "from pathlib import Path\n"
                f"marker = Path(r'{marker}')\n"
                "if not marker.exists():\n"
                "    marker.write_text('x')\n"
                "    raise RuntimeError('first attempt fails')\n"
                "print('ok')\n"
            ),
        },
    )
    events = _run_stream(run_events, project)
    assert _ends(events)["flaky.py"]["status"] == "success"
    assert events[-1]["data"]["status"] == "success"


def test_stream_without_retries_reports_the_failure(tmp_path, run_events):
    project = _stream_project(
        tmp_path,
        "      - ingest: [broken]\n",
        files={"ingest/broken.py": "raise RuntimeError('nope')\n"},
    )
    events = _run_stream(run_events, project)
    assert _ends(events)["broken.py"]["status"] == "error"
    assert events[-1]["data"]["status"] == "failed"
    rows = _query(project, "SELECT status, steps_failed FROM _havn.job_runs WHERE id = ?",
                  [events[0]["data"]["pipeline_run_id"]])
    assert rows == [("failure", 1)]


def test_stream_with_an_unknown_step_fails(tmp_path, run_events):
    project = _stream_project(tmp_path, "      - notify: [all]\n")
    events = _run_stream(run_events, project)
    assert [e["event"] for e in events] == ["complete"]
    assert events[0]["data"]["status"] == "failed"


# ---------------------------------------------------------------------------
# A failure stops what depends on it
# ---------------------------------------------------------------------------


def _export_marker(tmp_path: Path) -> tuple[Path, str]:
    marker = tmp_path / "exported"
    return marker, f"from pathlib import Path\nPath(r'{marker.as_posix()}').write_text('ran')\n"


def test_failed_ingest_stops_what_depends_on_it(tmp_path, run_events):
    marker, export = _export_marker(tmp_path)
    project = _project(tmp_path, files={
        "ingest/orders.py": "raise RuntimeError('source is down')\n",
        "ingest/customers.py": (
            "db.execute('CREATE SCHEMA IF NOT EXISTS landing')\n"
            "db.execute('CREATE OR REPLACE TABLE landing.customers AS SELECT 1 AS id')\n"
        ),
        "transform/bronze/customers.sql": (
            "@config materialized=table, schema=bronze\n\nSELECT id FROM landing.customers\n"
        ),
        "export/report.py": export,
    })
    events = run_events(project, "_run_selective_pipeline_thread",
                        ["ingest", "transform", "export"], False, project, USER)
    ends = _ends(events)

    assert ends["orders.py"]["status"] == "error"
    assert ends["customers.py"]["status"] == "success"
    # The independent branch still builds.
    assert ends["bronze.customers"]["status"] == "built"
    # The model reading the failed load, and the export, never run.
    for name in ("bronze.orders", "report.py"):
        assert ends[name]["status"] == "skipped"
        assert ends[name]["error"] == "upstream failed: ingest/orders.py"
    assert not marker.exists()
    assert not any(e["event"] == "model_start" and e["data"]["name"] in ("bronze.orders", "report.py")
                   for e in events)
    assert events[-1]["data"]["status"] == "failed"

    assert _query(project, "SELECT count(*) FROM information_schema.tables "
                           "WHERE table_schema = 'bronze' AND table_name = 'orders'") == [(0,)]
    assert _query(project, "SELECT count(*) FROM _havn.model_state "
                           "WHERE model_path = 'bronze.orders'") == [(0,)]
    run_id = events[0]["data"]["pipeline_run_id"]
    assert _query(project, "SELECT status, error FROM _havn.run_log "
                           "WHERE target = 'bronze.orders' AND pipeline_run_id = ?", [run_id]) == [
        ("skipped", "upstream failed: ingest/orders.py"),
    ]
    assert _query(project, "SELECT status, steps_completed, steps_failed, steps_skipped "
                           "FROM _havn.job_runs WHERE id = ?", [run_id]) == [("failure", 2, 1, 2)]


def test_failed_seed_stops_what_depends_on_it(tmp_path, run_events):
    project = _stream_project(
        tmp_path,
        "      - seed: [all]\n      - transform: [silver.countries]\n",
        files={
            "seeds/countries.csv": "code,name\nNO,Norway\n",
            "transform/silver/countries.sql": (
                "@config materialized=table, schema=silver\n\nSELECT code FROM seeds.countries\n"
            ),
        },
    )
    # A view where the seed's table goes makes loading it fail.
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA seeds")
    conn.execute("CREATE VIEW seeds.countries AS SELECT 'XX' AS code")
    conn.close()

    events = _run_stream(run_events, project)
    ends = _ends(events)
    assert ends["seeds.countries"]["status"] == "error"
    assert ends["silver.countries"]["status"] == "skipped"
    assert ends["silver.countries"]["error"] == "upstream failed: seeds.countries"
    # Nothing left to build, so no gate ran either.
    assert not any(e["event"] == "validation" for e in events)
    assert events[-1]["data"]["status"] == "failed"
    assert _query(project, "SELECT count(*) FROM information_schema.tables "
                           "WHERE table_schema = 'silver'") == [(0,)]


def test_failed_model_stops_the_export(tmp_path, run_events):
    marker, export = _export_marker(tmp_path)
    project = _project(tmp_path, files={
        # Binds, so the pre-build gate passes; fails when it runs.
        "transform/bronze/boom.sql": (
            "@config materialized=table, schema=bronze\n\nSELECT CAST('x' AS INTEGER) AS v\n"
        ),
        "export/report.py": export,
    })
    events = run_events(project, "_run_selective_pipeline_thread",
                        ["ingest", "transform", "export"], False, project, USER)
    ends = _ends(events)
    assert ends["bronze.boom"]["status"] == "error"
    assert ends["bronze.orders"]["status"] == "built"
    assert ends["report.py"]["status"] == "skipped"
    assert ends["report.py"]["error"] == "upstream failed: bronze.boom"
    assert not marker.exists()
    assert events[-1]["data"]["status"] == "failed"


_EVENTS_INGEST_FAILS = "raise RuntimeError('events source is down')\n"


def test_failed_ingest_stops_a_model_reading_a_table_no_stem_names(tmp_path, run_events):
    """bronze.events reads raw.events, which nothing ties to ingest/events.py by
    name; it must still wait for the load, and the export with it."""
    marker, export = _export_marker(tmp_path)
    project = _project(tmp_path, files={
        "ingest/events.py": _EVENTS_INGEST_FAILS,
        "transform/bronze/events.sql": (
            "@config materialized=table, schema=bronze\n\nSELECT * FROM raw.events\n"
        ),
        "transform/bronze/orders.sql": None,
        "ingest/orders.py": None,
        "export/report.py": export,
    })
    (project / "transform" / "bronze" / "orders.sql").unlink(missing_ok=True)
    (project / "ingest" / "orders.py").unlink(missing_ok=True)
    # raw.events exists from an earlier load, so the model would build from it.
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA raw")
    conn.execute("CREATE TABLE raw.events AS SELECT 1 AS id")
    conn.close()

    events = run_events(project, "_run_selective_pipeline_thread",
                        ["ingest", "transform", "export"], False, project, USER)
    ends = _ends(events)
    assert ends["events.py"]["status"] == "error"
    for name in ("bronze.events", "report.py"):
        assert ends[name]["status"] == "skipped", name
        assert ends[name]["error"] == "upstream failed: ingest/events.py"
    assert not marker.exists()
    assert _query(project, "SELECT count(*) FROM information_schema.tables "
                           "WHERE table_schema = 'bronze'") == [(0,)]
    assert events[-1]["data"]["status"] == "failed"


def test_failed_ingest_stops_the_export_when_no_model_reads_it(tmp_path, run_events):
    marker, export = _export_marker(tmp_path)
    project = _project(tmp_path, files={
        "ingest/events.py": _EVENTS_INGEST_FAILS,
        "export/report.py": export,
    })
    events = run_events(project, "_run_selective_pipeline_thread",
                        ["ingest", "transform", "export"], False, project, USER)
    ends = _ends(events)
    assert ends["events.py"]["status"] == "error"
    assert ends["bronze.orders"]["status"] == "built"  # reads landing.orders: its own script
    assert ends["report.py"]["status"] == "skipped"
    assert ends["report.py"]["error"] == "upstream failed: ingest/events.py"
    assert not marker.exists()
    assert events[-1]["data"]["status"] == "failed"


def test_model_with_an_unattributable_dependency_waits_on_every_load(tmp_path, run_events):
    project = _project(tmp_path, files={
        "ingest/events.py": _EVENTS_INGEST_FAILS,
        # landing.orders is ingest/orders.py's; ref.regions is nobody's.
        "transform/bronze/mixed.sql": (
            "@config materialized=table, schema=bronze\n\n"
            "SELECT o.order_id FROM landing.orders o CROSS JOIN ref.regions r\n"
        ),
        "export/report.py": None,
    })
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA ref")
    conn.execute("CREATE TABLE ref.regions AS SELECT 'north' AS region")
    conn.close()
    events = run_events(project, "_run_selective_pipeline_thread",
                        ["ingest", "transform"], False, project, USER)
    ends = _ends(events)
    assert ends["bronze.orders"]["status"] == "built"
    assert ends["bronze.mixed"]["status"] == "skipped"
    assert ends["bronze.mixed"]["error"] == "upstream failed: ingest/events.py"


def test_transform_run_says_why_a_model_was_skipped(tmp_path, run_events):
    project = _project(tmp_path, files={
        "ingest/orders.py": (
            "db.execute('CREATE SCHEMA IF NOT EXISTS landing')\n"
            "db.execute(\"CREATE OR REPLACE TABLE landing.orders AS SELECT 1 AS order_id, "
            "1.0 AS amount, CAST('2020-01-01' AS TIMESTAMP) AS ts\")\n"
        ),
        "transform/bronze/orders.sql": (
            "@config materialized=table, schema=bronze\n"
            "@source_freshness landing.orders, max_age=1s, on=ts\n\n"
            "SELECT order_id, amount FROM landing.orders\n"
        ),
        "transform/silver/orders.sql": (
            "@config materialized=table, schema=silver\n\nSELECT * FROM bronze.orders\n"
        ),
    })
    run_events(project, "_run_selective_pipeline_thread", ["ingest"], False, project, USER)
    events = run_events(project, "_run_transform_thread", None, False, project)
    ends = _ends(events)
    assert ends["bronze.orders"]["status"] == "skipped"
    assert "source stale: landing.orders" in ends["bronze.orders"]["error"]
    assert ends["silver.orders"]["error"] == "upstream blocked: bronze.orders"


def test_ui_run_records_lineage_for_every_model(tmp_path, run_events):
    files = {f"transform/bronze/m{i:02d}.sql": (
        f"@config materialized=table, schema=bronze\n\nSELECT {i} AS id\n"
    ) for i in range(16)}
    project = _project(tmp_path, files={**files, "transform/bronze/orders.sql": None})
    (project / "transform" / "bronze" / "orders.sql").unlink(missing_ok=True)
    events = run_events(project, "_run_transform_thread", None, True, project)
    assert {d["status"] for d in _ends(events).values()} == {"built"}
    assert _query(project, "SELECT count(*) FROM _havn.model_lineage") == [(16,)]


def test_held_back_parent_through_an_unselected_model_blocks_the_child(tmp_path, run_events):
    """build_one_model sees direct parents only; silver.b sits between and is not selected."""
    project = _stream_project(
        tmp_path,
        "      - transform: [bronze.a, gold.c]\n",
        files={
            "transform/bronze/a.sql": (
                "@config materialized=table, schema=bronze\n"
                "@source_freshness landing.orders, max_age=1s, on=ts\n\n"
                "SELECT order_id FROM landing.orders\n"
            ),
            "transform/silver/b.sql": "@config materialized=view, schema=silver\n\nSELECT * FROM bronze.a\n",
            "transform/gold/c.sql": "@config materialized=table, schema=gold\n\nSELECT * FROM silver.b\n",
            "transform/bronze/orders.sql": None,
        },
    )
    (project / "transform" / "bronze" / "orders.sql").unlink(missing_ok=True)
    # Built once, so silver.b exists and gold.c would build from stale data.
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.orders AS SELECT 1 AS order_id, "
                 "CAST('2020-01-01' AS TIMESTAMP) AS ts")
    conn.execute("CREATE SCHEMA bronze")
    conn.execute("CREATE TABLE bronze.a AS SELECT 1 AS order_id")
    conn.execute("CREATE SCHEMA silver")
    conn.execute("CREATE VIEW silver.b AS SELECT * FROM bronze.a")
    conn.close()

    events = _run_stream(run_events, project)
    ends = _ends(events)
    assert ends["bronze.a"]["status"] == "skipped"
    assert ends["gold.c"]["status"] == "skipped"
    assert ends["gold.c"]["error"] == "upstream blocked: bronze.a"
    assert _query(project, "SELECT count(*) FROM information_schema.tables "
                           "WHERE table_schema = 'gold'") == [(0,)]
    # A stale source does not fail the run.
    assert events[-1]["data"]["status"] == "success"


def test_stream_retries_a_model_that_fails_once(tmp_path, run_events):
    marker = (tmp_path / "attempted").as_posix()
    project = _stream_project(
        tmp_path,
        "      - transform: [gold.flaky]\n",
        extra="    retries: 1\n    retry_delay: 0\n",
        files={
            "transform/gold/flaky.py": (
                "from pathlib import Path\n"
                "from havn import model\n\n"
                "@model(materialized='table')\n"
                "def flaky(db):\n"
                f"    marker = Path(r'{marker}')\n"
                "    if not marker.exists():\n"
                "        marker.write_text('x')\n"
                "        raise RuntimeError('first attempt fails')\n"
                "    return db.sql('SELECT 1 AS x')\n"
            ),
        },
    )
    events = _run_stream(run_events, project)
    assert _ends(events)["gold.flaky"]["status"] == "built"
    assert events[-1]["data"]["status"] == "success"
    assert _query(project, "SELECT count(*) FROM gold.flaky") == [(1,)]


_LOG_ALERTS = "alerts:\n  channels: [log]\n"


def _alerts(project: Path) -> list[tuple]:
    return _query(project, "SELECT alert_type, target FROM _havn.alert_log ORDER BY sent_at")


def test_transform_run_alerts_like_the_cli(tmp_path, run_events):
    project = _project(tmp_path, _LOG_ALERTS, files={"export/report.py": None})
    run_events(project, "_run_selective_pipeline_thread", ["ingest"], False, project, USER)
    assert _alerts(project) == []  # nothing built: no success alert

    run_events(project, "_run_transform_thread", None, False, project)
    assert _alerts(project) == [("pipeline_success", "transform")]

    # Nothing built this time: no alert.
    run_events(project, "_run_transform_thread", None, False, project)
    assert _alerts(project) == [("pipeline_success", "transform")]

    _write(project / "transform" / "bronze" / "orders.sql",
           "@config materialized=table, schema=bronze\n\nSELECT CAST('x' AS INTEGER) AS v\n")
    run_events(project, "_run_transform_thread", None, False, project)
    assert _alerts(project)[-1] == ("pipeline_failure", "transform")


def test_selective_pipeline_run_alerts_like_the_cli(tmp_path, run_events):
    project = _project(tmp_path, _LOG_ALERTS, files={"export/report.py": None})
    run_events(project, "_run_selective_pipeline_thread", ["ingest", "transform"], False, project, USER)
    assert _alerts(project) == [("pipeline_success", "pipeline")]
    run_events(project, "_run_selective_pipeline_thread", ["transform"], False, project, USER)
    assert _alerts(project) == [("pipeline_success", "pipeline")]
    _write(project / "ingest" / "orders.py", "raise RuntimeError('down')\n")
    run_events(project, "_run_selective_pipeline_thread", ["ingest", "transform"], False, project, USER)
    assert _alerts(project)[-1] == ("pipeline_failure", "pipeline")


def test_rewind_run_is_finished_when_the_run_breaks_off(tmp_path, run_events, monkeypatch):
    from havn.engine.snapshots import get_runs
    from havn.engine.transform import orchestration

    def boom(*_args, **_kwargs):
        raise RuntimeError("anomaly detection broke")

    monkeypatch.setattr(orchestration, "detect_run_anomalies", boom)
    project = _project(tmp_path)
    events = run_events(project, "_run_selective_pipeline_thread",
                        ["ingest", "transform"], False, project, USER)
    assert events[-1]["event"] == "complete"
    assert events[-1]["data"]["status"] == "failed"
    runs = get_runs(project, 10)
    assert [r.status for r in runs] == ["failed"]


def test_a_build_says_how_the_checks_went(tmp_path, run_events):
    project = _project(tmp_path, files={
        "transform/bronze/orders.sql": (
            "@config materialized=table, schema=bronze\n@assert row_count > 0\n@assert unique(order_id)\n\n"
            "SELECT order_id, amount FROM landing.orders\n"),
        "transform/gold/few.sql": (
            "@config materialized=table, schema=gold\n@assert row_count > 5\n@assert no_nulls(order_id)\n\n"
            "SELECT order_id FROM bronze.orders\n"),
        "transform/gold/plain.sql": "@config materialized=table, schema=gold\n\nSELECT 1 AS a\n",
    })
    ends = _ends(run_events(project, "_run_selective_pipeline_thread", ["ingest", "transform"], False, project, USER))
    assert ends["bronze.orders"]["checks"] == {"passed": 2, "failed": 0}
    assert ends["gold.few"]["status"] == "assertion_failed" and ends["gold.few"]["checks"] == {"passed": 1, "failed": 1}
    assert ends["gold.plain"]["checks"] is None


def test_a_model_of_ones_own_that_is_not_built_is_named(tmp_path):
    """DuckDB suggested the raw table with nearly the same name."""
    from havn.engine.database import ensure_meta_table
    from havn.engine.governed_query import GovernedQueryError, QueryIdentity, run_governed_query
    from havn.engine.transform import run_transform

    project = _project(tmp_path, files={
        "transform/bronze/hr_employee.sql": "@config materialized=table, schema=bronze\n\nSELECT * FROM landing.hr_employees\n",
        "transform/silver/hr_month.sql": "@config materialized=table, schema=silver\n\nSELECT\n  e.id\nFROM bronze.hr_employee AS e\n",
    })
    with duckdb.connect(str(project / "warehouse.duckdb")) as conn:
        conn.execute("CREATE SCHEMA landing; CREATE TABLE landing.hr_employees AS SELECT 1 AS id")
        ensure_meta_table(conn)
        run_transform(conn, project / "transform", targets=["silver.hr_month"])
        error = conn.execute("SELECT error FROM _havn.run_log WHERE target = 'silver.hr_month' AND status = 'error'").fetchone()[0]
        assert "bronze.hr_employee is a model in this project that is not built yet" in error, error
        assert "landing.hr_employees" not in error and "LINE 5: FROM bronze.hr_employee" in error
        with pytest.raises(GovernedQueryError, match="bronze.hr_employee is a model in this project"):
            run_governed_query(conn, "SELECT * FROM bronze.hr_employee", QueryIdentity(username="a", role="admin"), project_dir=project)

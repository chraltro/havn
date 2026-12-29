"""Tests for orchestration jobs engine."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.cron import cron_matches
from havn.engine.database import ensure_meta_table
from havn.engine.orchestration import (
    Job,
    _find_job,
    delete_job,
    discover_jobs,
    ensure_job_runs_table,
    execute_job,
    get_next_run,
    mark_stale_runs_failed,
    preview_plan,
    resolve_execution_plan,
    save_job,
)


@pytest.fixture
def project(tmp_path):
    """Minimal project with orchestration/ and transform/ dirs."""
    (tmp_path / "project.yml").write_text("name: test\ndatabase:\n  path: warehouse.duckdb\n")
    (tmp_path / "orchestration").mkdir()
    (tmp_path / "transform" / "bronze").mkdir(parents=True)
    (tmp_path / "transform" / "silver").mkdir(parents=True)
    (tmp_path / "ingest").mkdir()
    (tmp_path / "export").mkdir()
    # Bronze model depends on landing.raw_orders
    (tmp_path / "transform" / "bronze" / "orders.sql").write_text(
        "-- config: materialized=table, schema=bronze\n"
        "-- depends_on: landing.raw_orders\n\n"
        "SELECT * FROM landing.raw_orders\n"
    )
    # Silver model depends on bronze.orders
    (tmp_path / "transform" / "silver" / "orders.sql").write_text(
        "-- config: materialized=table, schema=silver\n"
        "-- depends_on: bronze.orders\n\n"
        "SELECT * FROM bronze.orders WHERE 1=1\n"
    )
    # Ingest script
    (tmp_path / "ingest" / "orders.py").write_text(
        "db.execute('CREATE SCHEMA IF NOT EXISTS landing')\n"
        "db.execute('CREATE OR REPLACE TABLE landing.raw_orders AS SELECT 1 AS id')\n"
    )
    # Export script
    (tmp_path / "export" / "report.py").write_text(
        "result = db.execute('SELECT * FROM silver.orders').fetchall()\n"
    )
    return tmp_path


@pytest.fixture
def conn(project):
    c = duckdb.connect(str(project / "warehouse.duckdb"))
    ensure_meta_table(c)
    ensure_job_runs_table(c)
    c.execute("CREATE SCHEMA IF NOT EXISTS landing")
    c.execute(
        "CREATE TABLE IF NOT EXISTS landing.raw_orders AS SELECT 1 AS id, 'test' AS name"
    )
    yield c
    c.close()


def _write_job(
    project,
    name="test-job",
    target="silver.orders",
    cron="0 6 * * *",
    enabled=True,
    resolve="upstream",
):
    (project / "orchestration" / f"{name}.yml").write_text(
        f"name: {name}\n"
        f"target: {target}\n"
        f"resolve: {resolve}\n"
        f"cron: \"{cron}\"\n"
        f"enabled: {str(enabled).lower()}\n"
        f"retry: 0\n"
        f"timeout_minutes: 5\n"
    )


# --- Discovery ---


def test_discover_jobs(project):
    _write_job(project)
    jobs = discover_jobs(project)
    assert len(jobs) == 1
    assert jobs[0].name == "test-job"
    assert jobs[0].target == "silver.orders"
    assert jobs[0].enabled is True


def test_discover_skips_invalid(project):
    (project / "orchestration" / "bad.yml").write_text("not: valid: yaml: [")
    (project / "orchestration" / "missing-target.yml").write_text("name: no-target\n")
    _write_job(project)
    jobs = discover_jobs(project)
    # Only the valid one should remain
    assert len(jobs) == 1
    assert jobs[0].name == "test-job"


def test_discover_no_dir(tmp_path):
    assert discover_jobs(tmp_path) == []


def test_discover_skips_bad_cron(project):
    """Invalid cron entries are dropped from the schedules list but the job
    itself is kept (with empty schedules) so the user can see and fix it."""
    (project / "orchestration" / "badcron.yml").write_text(
        "name: badcron\ntarget: bronze.orders\ncron: \"invalid\"\n"
    )
    jobs = discover_jobs(project)
    bad = next((j for j in jobs if j.name == "badcron"), None)
    assert bad is not None
    assert bad.schedules == []
    assert bad.cron == ""


# --- Plan resolution ---


def test_resolve_model_target(project, conn):
    from havn.engine.transform.discovery import build_dag, discover_models

    models = discover_models(project / "transform")
    dag = build_dag(models)
    plan = resolve_execution_plan("silver.orders", dag, project)
    assert len(plan.steps) >= 2  # bronze.orders + silver.orders (at minimum)
    types = [s.type for s in plan.steps]
    assert "transform" in types
    # Bronze must come before silver
    targets = [s.target for s in plan.steps if s.type == "transform"]
    assert targets.index("bronze.orders") < targets.index("silver.orders")


def test_resolve_ingest_target(project, conn):
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("ingest/orders.py", dag, project)
    assert len(plan.steps) == 1
    assert plan.steps[0].type == "ingest"
    assert plan.steps[0].target == "ingest/orders.py"


def test_resolve_wildcard(project, conn):
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("bronze.*", dag, project)
    assert any(s.target == "bronze.orders" for s in plan.steps)


def test_resolve_export_target(project, conn):
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("export/report.py", dag, project)
    # Should include at least silver.orders (referenced in export script) + export itself
    assert any(s.type == "export" for s in plan.steps)


# --- Preview ---


def test_preview_plan(project, conn):
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    result = preview_plan("silver.orders", dag, project, conn=conn)
    assert "steps" in result
    assert result["total_steps"] >= 2
    assert "transform_count" in result
    assert result["transform_count"] >= 2


# --- Multi-target ---


def test_resolve_multi_target(project, conn):
    """Multiple targets should be unioned into a single plan."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan(
        ["bronze.orders", "silver.orders"], dag, project, resolve="none"
    )
    targets = [s.target for s in plan.steps if s.type == "transform"]
    assert "bronze.orders" in targets
    assert "silver.orders" in targets


def test_resolve_multi_target_with_script(project, conn):
    """Mixing script and model targets in one job."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan(
        ["ingest/orders.py", "silver.orders"], dag, project, resolve="upstream"
    )
    types = [s.type for s in plan.steps]
    assert "ingest" in types
    assert "transform" in types
    # Explicit ingest target should appear exactly once
    ingest_targets = [s.target for s in plan.steps if s.type == "ingest"]
    assert ingest_targets.count("ingest/orders.py") == 1


def test_resolve_downstream_prefix(project, conn):
    """+downstream:X should include X and everything that depends on it."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan(
        ["+downstream:bronze.orders"], dag, project, resolve="none"
    )
    targets = [s.target for s in plan.steps if s.type == "transform"]
    assert "bronze.orders" in targets
    # silver.orders depends on bronze.orders in the test fixture
    assert "silver.orders" in targets


def test_job_targets_field_populated(project):
    """Job.__post_init__ mirrors target <-> targets for backward compat."""
    from havn.engine.orchestration import Job

    j1 = Job(name="a", target="silver.x", file_path=project / ".havn/prs/a.yml")
    assert j1.targets == ["silver.x"]
    j2 = Job(name="b", target="", targets=["silver.x", "silver.y"],
             file_path=project / ".havn/prs/b.yml")
    assert j2.target == "silver.x"


def test_discover_jobs_reads_targets_list(project):
    """discover_jobs should accept YAML with a targets list."""
    (project / "orchestration" / "multi.yml").write_text(
        "name: multi\ntargets:\n  - bronze.orders\n  - silver.orders\n"
    )
    jobs = discover_jobs(project)
    multi = next((j for j in jobs if j.name == "multi"), None)
    assert multi is not None
    assert multi.targets == ["bronze.orders", "silver.orders"]
    assert multi.target == "bronze.orders"  # first element mirrored


def test_save_job_with_targets_list(project):
    """The list is written, and not its first entry once more."""
    path = save_job(project, {
        "name": "multi-save",
        "targets": ["bronze.orders", "silver.orders"],
    })
    import yaml as _yaml
    data = _yaml.safe_load(path.read_text())
    assert data["targets"] == ["bronze.orders", "silver.orders"]
    assert "target" not in data


# --- Multi-schedule + tags ---


def test_discover_jobs_reads_schedules_list(project):
    """discover_jobs should accept a schedules list and mirror to cron."""
    (project / "orchestration" / "multi-sched.yml").write_text(
        "name: multi-sched\n"
        "target: silver.orders\n"
        "schedules:\n"
        "  - 0 6 * * *\n"
        "  - 0 18 * * *\n"
    )
    jobs = discover_jobs(project)
    j = next((x for x in jobs if x.name == "multi-sched"), None)
    assert j is not None
    assert j.schedules == ["0 6 * * *", "0 18 * * *"]
    assert j.cron == "0 6 * * *"  # first mirrored for BC


def test_save_job_persists_schedules(project):
    path = save_job(project, {
        "name": "daily-twice",
        "target": "silver.orders",
        "schedules": ["0 6 * * *", "0 18 * * *"],
    })
    import yaml as _yaml
    data = _yaml.safe_load(path.read_text())
    assert data["schedules"] == ["0 6 * * *", "0 18 * * *"]
    assert "cron" not in data


def test_save_job_rejects_invalid_schedule(project):
    """Schedule validation happens on save (vs on discover where we drop it)."""
    import pytest as _pt
    with _pt.raises(ValueError, match="expected 5 fields, got 2"):
        save_job(project, {
            "name": "bad",
            "target": "silver.orders",
            "schedules": ["not valid"],
        })


def test_tags_persisted_and_discovered(project):
    save_job(project, {
        "name": "tagged",
        "target": "silver.orders",
        "tags": ["daily", "critical"],
    })
    jobs = discover_jobs(project)
    j = next((x for x in jobs if x.name == "tagged"), None)
    assert j is not None
    assert j.tags == ["daily", "critical"]


def test_get_earliest_next_run_multi_schedule():
    """Earliest next run across multiple schedules should return the soonest."""
    from havn.engine.orchestration import get_earliest_next_run
    result = get_earliest_next_run(["0 6 * * *", "* * * * *"])
    # `* * * * *` fires every minute, so earliest should be within a minute
    assert result is not None
    import datetime
    parsed = datetime.datetime.fromisoformat(result)
    delta = (parsed - datetime.datetime.now()).total_seconds()
    assert delta < 120  # within 2 minutes


def test_get_earliest_next_run_empty():
    from havn.engine.orchestration import get_earliest_next_run
    assert get_earliest_next_run([]) is None
    assert get_earliest_next_run(["invalid"]) is None


# --- Interval schedules ---


def test_parse_interval():
    from havn.engine.orchestration import parse_interval, is_interval_schedule

    assert is_interval_schedule("every 2 weeks")
    assert is_interval_schedule("every 3 days")
    assert is_interval_schedule("every 1 minute")
    assert is_interval_schedule("every 30 minutes")
    assert not is_interval_schedule("0 6 * * *")
    assert not is_interval_schedule("")
    assert not is_interval_schedule("every banana")

    import datetime
    assert parse_interval("every 2 weeks") == datetime.timedelta(days=14)
    assert parse_interval("every 3 days") == datetime.timedelta(days=3)
    assert parse_interval("every 15 minutes") == datetime.timedelta(minutes=15)
    assert parse_interval("every 1 hour") == datetime.timedelta(hours=1)
    assert parse_interval("every 2 months") == datetime.timedelta(days=60)
    assert parse_interval("bad") is None
    assert parse_interval("every 0 weeks") is None


def test_is_valid_schedule():
    from havn.engine.orchestration import is_valid_schedule

    assert is_valid_schedule("0 6 * * *")
    assert is_valid_schedule("every 2 weeks")
    assert not is_valid_schedule("")
    assert not is_valid_schedule("bad")
    assert not is_valid_schedule("0 6 * *")  # 4 fields


def test_discover_jobs_accepts_interval_schedule(project):
    (project / "orchestration" / "biweekly.yml").write_text(
        "name: biweekly\n"
        "target: silver.orders\n"
        "schedules:\n"
        "  - every 2 weeks\n"
    )
    jobs = discover_jobs(project)
    j = next((x for x in jobs if x.name == "biweekly"), None)
    assert j is not None
    assert j.schedules == ["every 2 weeks"]


def test_save_job_accepts_interval(project):
    path = save_job(project, {
        "name": "fortnightly",
        "target": "silver.orders",
        "schedules": ["every 2 weeks"],
    })
    import yaml as _yaml
    data = _yaml.safe_load(path.read_text())
    assert data["schedules"] == ["every 2 weeks"]


def test_save_job_rejects_invalid_interval(project):
    import pytest as _pt
    with _pt.raises(ValueError):
        save_job(project, {
            "name": "bad",
            "target": "silver.orders",
            "schedules": ["every banana"],
        })


def test_get_next_run_interval_no_last_fire():
    """Without a last_fire, interval next-run is now + interval."""
    from havn.engine.orchestration import get_next_run
    import datetime
    before = datetime.datetime.now()
    result = get_next_run("every 1 hour")
    assert result is not None
    parsed = datetime.datetime.fromisoformat(result)
    # Should be roughly 1 hour from now (within a few seconds)
    delta = (parsed - before).total_seconds()
    assert 3595 < delta < 3605


def test_get_next_run_interval_with_last_fire():
    """With a last_fire timestamp, next run is last_fire + interval."""
    from havn.engine.orchestration import get_next_run
    last = "2026-04-01T12:00:00"
    result = get_next_run("every 2 weeks", last_fire_iso=last)
    # 2 weeks after 2026-04-01 is 2026-04-15
    assert "2026-04-15" in result


# --- Ingest detection beyond landing.* ---


# --- dbt-style selectors ---


def test_selector_plus_prefix_means_upstream(project, conn):
    """+silver.orders should include silver.orders and all its upstream."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("+silver.orders", dag, project, resolve="none")
    targets = [s.target for s in plan.steps if s.type == "transform"]
    assert "silver.orders" in targets
    assert "bronze.orders" in targets


def test_selector_plus_suffix_means_downstream(project, conn):
    """bronze.orders+ should include bronze.orders and all downstream."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("bronze.orders+", dag, project, resolve="none")
    targets = [s.target for s in plan.steps if s.type == "transform"]
    assert "bronze.orders" in targets
    assert "silver.orders" in targets


def test_selector_both_sides(project, conn):
    """+silver.orders+ should include silver + everything upstream + everything downstream."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("+silver.orders+", dag, project, resolve="none")
    targets = [s.target for s in plan.steps if s.type == "transform"]
    assert "bronze.orders" in targets
    assert "silver.orders" in targets


def test_selector_bare_target_no_expansion_with_resolve_none(project, conn):
    """Without selector markers and resolve=none, only the literal target runs."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("silver.orders", dag, project, resolve="none")
    targets = [s.target for s in plan.steps if s.type == "transform"]
    assert targets == ["silver.orders"]


def test_selector_bare_target_bc_with_resolve_upstream(project, conn):
    """Legacy BC: bare target + resolve=upstream = auto-prefix with +."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("silver.orders", dag, project, resolve="upstream")
    targets = [s.target for s in plan.steps if s.type == "transform"]
    assert "bronze.orders" in targets
    assert "silver.orders" in targets


def test_selector_wildcard_with_downstream(project, conn):
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("bronze.*+", dag, project, resolve="none")
    targets = [s.target for s in plan.steps if s.type == "transform"]
    assert "bronze.orders" in targets
    assert "silver.orders" in targets  # downstream of bronze.orders


def test_parse_selector_helper():
    from havn.engine.orchestration import _parse_selector

    assert _parse_selector("foo") == (False, False, "foo")
    assert _parse_selector("+foo") == (True, False, "foo")
    assert _parse_selector("foo+") == (False, True, "foo")
    assert _parse_selector("+foo+") == (True, True, "foo")
    # legacy
    assert _parse_selector("+downstream:foo") == (False, True, "foo")


def test_ingest_detection_works_for_non_landing_schema(tmp_path):
    """Ingest scripts should be detected even when the source schema isn't
    'landing' — this was a bug where any other schema (raw, source, etc.)
    was silently ignored."""
    from havn.engine.transform.discovery import build_dag, discover_models

    (tmp_path / "transform" / "bronze").mkdir(parents=True)
    (tmp_path / "ingest").mkdir()
    # A bronze model that depends on raw.customers (NOT landing.*)
    (tmp_path / "transform" / "bronze" / "customers.sql").write_text(
        "-- config: materialized=table, schema=bronze\n"
        "-- depends_on: raw.customers\n\n"
        "SELECT * FROM raw.customers\n"
    )
    (tmp_path / "ingest" / "sync_customers.py").write_text(
        "db.execute('CREATE SCHEMA IF NOT EXISTS raw')\n"
        "db.execute('CREATE OR REPLACE TABLE raw.customers AS SELECT 1 AS id')\n"
    )
    dag = build_dag(discover_models(tmp_path / "transform"))
    plan = resolve_execution_plan("bronze.customers", dag, tmp_path)
    ingest_targets = [s.target for s in plan.steps if s.type == "ingest"]
    assert "ingest/sync_customers.py" in ingest_targets


# --- Execution ---


def test_execute_job(project, conn):
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    job = Job(
        name="test",
        target="silver.orders",
        file_path=project / "orchestration" / "test.yml",
    )
    plan = resolve_execution_plan(job.target, dag, project, conn=conn)
    result = execute_job(job, plan, conn, project, trigger="manual")
    assert result.status in ("success", "failure")
    assert result.steps_total == len(plan.steps)
    # Check DB row
    rows = conn.execute(
        "SELECT * FROM _havn.job_runs WHERE job_name = 'test'"
    ).fetchall()
    assert len(rows) >= 1


def test_execute_job_success(project, conn):
    """A complete transform should succeed when upstream landing data exists."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    job = Job(
        name="test-success",
        target="silver.orders",
        file_path=project / "orchestration" / "test-success.yml",
    )
    plan = resolve_execution_plan(job.target, dag, project, conn=conn)
    result = execute_job(job, plan, conn, project, trigger="manual")
    assert result.status == "success"
    assert result.steps_failed == 0


def _transform_job(project, conn, target="bronze.orders", full_refresh=False):
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    job = Job(
        name="t", target=target, resolve="none", full_refresh=full_refresh,
        file_path=project / "orchestration" / "t.yml",
    )
    return job, resolve_execution_plan(job.target, dag, project, conn=conn, resolve="none")


def test_execute_job_runs_assertions_and_skips_unchanged(project, conn):
    """Jobs build models as `havn transform` does: assertions run, and a
    second run with nothing changed builds nothing unless forced."""
    sql = project / "transform" / "bronze" / "orders.sql"
    sql.write_text("@assert row_count > 0\n" + sql.read_text())
    job, plan = _transform_job(project, conn)

    first = execute_job(job, plan, conn, project)
    assert first.status == "success" and first.steps_completed == 1
    assert conn.execute(
        "SELECT count(*) FROM _havn.assertion_results WHERE model_path = 'bronze.orders'"
    ).fetchone()[0] == 1

    second = execute_job(job, plan, conn, project)
    assert second.status == "success"
    assert (second.steps_completed, second.steps_skipped) == (0, 1)

    forced = execute_job(job, plan, conn, project, force=True)
    assert (forced.steps_completed, forced.steps_skipped) == (1, 0)


def test_execute_job_failed_assertion_blocks_downstream(project, conn):
    sql = project / "transform" / "bronze" / "orders.sql"
    sql.write_text("@assert row_count > 100\n" + sql.read_text())
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    job = Job(name="b", target="bronze.orders", targets=["bronze.orders", "silver.orders"], resolve="none",
              file_path=project / "orchestration" / "b.yml")
    plan = resolve_execution_plan(job.targets, dag, project, conn=conn, resolve="none")

    result = execute_job(job, plan, conn, project)
    by_target = {d["target"]: d for d in result.step_details}
    assert result.status == "failure"
    assert by_target["bronze.orders"]["status"] == "error"
    assert "row_count > 100" in by_target["bronze.orders"]["error"]
    assert by_target["silver.orders"]["status"] == "skipped"


# --- Save/Delete ---


def test_save_and_delete_job(project):
    path = save_job(
        project,
        {"name": "New Job", "target": "gold.revenue", "cron": "0 6 * * 1"},
    )
    assert path.exists()
    assert path.suffix == ".yml"
    assert delete_job(project, "new-job")
    assert not path.exists()


def test_find_job(project):
    _write_job(project, name="findable-job")
    job = _find_job(project, "findable-job")
    assert job is not None
    assert job.name == "findable-job"


# --- Next run ---


def test_get_next_run():
    result = get_next_run("* * * * *")  # every minute
    assert result is not None


def test_get_next_run_invalid():
    assert get_next_run("") is None
    assert get_next_run("bad") is None
    assert get_next_run("1 2 3") is None


def test_cron_zero_step_is_safe():
    """`*/0` must not raise ZeroDivisionError — should evaluate to False."""
    import datetime
    # Build a dummy datetime and run the matcher directly; the key is it
    # doesn't raise.
    now = datetime.datetime(2026, 4, 5, 12, 0)
    assert cron_matches("*/0 * * * *", now) is False
    # get_next_run should return None instead of looping forever or raising
    assert get_next_run("*/0 * * * *") is None


def test_cron_weekday_is_posix():
    """Weekday uses POSIX convention: 0=Sunday, 1=Monday, ..., 6=Saturday."""
    import datetime
    # 2026-04-06 is a Monday. In POSIX cron that's weekday 1.
    monday = datetime.datetime(2026, 4, 6, 9, 0)
    assert cron_matches("0 9 * * 1", monday) is True
    # Python's weekday() for monday == 0, but with POSIX conversion it's 1
    assert cron_matches("0 9 * * 0", monday) is False
    # 2026-04-05 is a Sunday, POSIX weekday 0
    sunday = datetime.datetime(2026, 4, 5, 9, 0)
    assert cron_matches("0 9 * * 0", sunday) is True


# --- resolve=none ---


def test_resolve_none_model_target(project, conn):
    """resolve='none' should include only the literal target, not upstream."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("silver.orders", dag, project, resolve="none")
    transform_targets = [s.target for s in plan.steps if s.type == "transform"]
    assert transform_targets == ["silver.orders"]
    # No ingest steps should be added either
    assert all(s.type != "ingest" for s in plan.steps)


def test_resolve_none_wildcard(project, conn):
    """resolve='none' with wildcard should include matching models but no upstream."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("silver.*", dag, project, resolve="none")
    transform_targets = sorted(s.target for s in plan.steps if s.type == "transform")
    assert transform_targets == ["silver.orders"]
    # bronze.orders should NOT be included even though silver.orders depends on it
    assert "bronze.orders" not in transform_targets


def test_resolve_upstream_default_includes_deps(project, conn):
    """The default resolve='upstream' includes transitive deps."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("silver.orders", dag, project)
    transform_targets = [s.target for s in plan.steps if s.type == "transform"]
    assert "bronze.orders" in transform_targets
    assert "silver.orders" in transform_targets


# --- Wildcard edge cases ---


def test_wildcard_no_matches_returns_empty_plan(project, conn):
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("nonexistent_schema.*", dag, project)
    assert len(plan.steps) == 0


# --- Export target with no detected deps ---


def test_export_no_deps_does_not_rebuild_warehouse(project, conn):
    """An export script with no detectable model refs should NOT rebuild everything."""
    # Write an export script that doesn't reference any model by FQN
    (project / "export" / "opaque.py").write_text(
        "# No model references here\nprint('done')\n"
    )
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    plan = resolve_execution_plan("export/opaque.py", dag, project)
    transform_targets = [s.target for s in plan.steps if s.type == "transform"]
    # Previous buggy behavior: all models would be included. Fixed: none are.
    assert transform_targets == []
    export_targets = [s.target for s in plan.steps if s.type == "export"]
    assert export_targets == ["export/opaque.py"]


# --- Path traversal ---


def test_save_job_rejects_traversal(project):
    import pytest as _pytest

    with _pytest.raises(ValueError):
        save_job(project, {"name": "bad", "target": "ingest/../../../etc/passwd"})


def test_resolve_rejects_traversal_target(project):
    from havn.engine.transform.discovery import build_dag, discover_models
    import pytest as _pytest

    dag = build_dag(discover_models(project / "transform"))
    with _pytest.raises(ValueError):
        resolve_execution_plan("ingest/../../escape.py", dag, project)


# --- Skipped steps counted correctly ---


def test_skipped_steps_counted(project, conn):
    """Failed upstream should cause downstream to be skipped AND counted."""
    from havn.engine.transform.discovery import build_dag, discover_models

    # Make bronze.orders fail by pointing it at a nonexistent landing table
    (project / "transform" / "bronze" / "orders.sql").write_text(
        "-- config: materialized=table, schema=bronze\n"
        "-- depends_on: landing.does_not_exist\n\n"
        "SELECT * FROM landing.does_not_exist\n"
    )

    dag = build_dag(discover_models(project / "transform"))
    job = Job(
        name="skiptest",
        target="silver.orders",
        file_path=project / "orchestration" / "skiptest.yml",
    )
    plan = resolve_execution_plan(job.target, dag, project, conn=conn)
    result = execute_job(job, plan, conn, project, trigger="manual")

    # bronze.orders should fail, silver.orders should be skipped
    assert result.steps_failed >= 1
    assert result.steps_skipped >= 1
    # Totals add up
    total_accounted = result.steps_completed + result.steps_failed + result.steps_skipped
    assert total_accounted == result.steps_total
    # Status is failure, not success
    assert result.status == "failure"


# --- Stale run cleanup ---


def test_mark_stale_runs_failed(conn):
    """mark_stale_runs_failed should mark stale 'running' rows as failed."""
    # Insert a running row with a started_at from 2 hours ago
    conn.execute(
        "INSERT INTO _havn.job_runs (id, job_name, job_file, target, status, "
        "steps_total, started_at) "
        "VALUES ('stale-run', 'old-job', 'old.yml', 'silver.orders', 'running', "
        "5, current_timestamp - INTERVAL '2 hours')"
    )
    # Also a fresh running row that should NOT be touched
    conn.execute(
        "INSERT INTO _havn.job_runs (id, job_name, job_file, target, status, "
        "steps_total) "
        "VALUES ('fresh-run', 'new-job', 'new.yml', 'silver.orders', 'running', 5)"
    )
    mark_stale_runs_failed(conn)
    stale = conn.execute(
        "SELECT status, error FROM _havn.job_runs WHERE id = 'stale-run'"
    ).fetchone()
    assert stale[0] == "failure"
    assert "restarted" in (stale[1] or "").lower()
    fresh = conn.execute(
        "SELECT status FROM _havn.job_runs WHERE id = 'fresh-run'"
    ).fetchone()
    assert fresh[0] == "running"


# --- Cancel after completion preserves success status ---


def test_cancel_does_not_overwrite_completed_job(project, conn):
    """A successfully-completed run should not be overwritten to cancelled."""
    from havn.engine.transform.discovery import build_dag, discover_models

    dag = build_dag(discover_models(project / "transform"))
    job = Job(
        name="racey",
        target="bronze.orders",
        file_path=project / "orchestration" / "racey.yml",
    )
    plan = resolve_execution_plan(job.target, dag, project, conn=conn)
    result = execute_job(job, plan, conn, project, trigger="manual")
    assert result.status == "success"
    # Now try to cancel the already-completed run
    conn.execute(
        "UPDATE _havn.job_runs SET status = 'cancelled' "
        "WHERE id = ? AND status = 'running'",
        [result.run_id],
    )
    row = conn.execute(
        "SELECT status FROM _havn.job_runs WHERE id = ?", [result.run_id]
    ).fetchone()
    # Status remains 'success' because the WHERE clause filtered it out
    assert row[0] == "success"


# --- API Tests ---


@pytest.fixture
def api_project(project):
    """Project with a job file for API testing."""
    _write_job(project)
    c = duckdb.connect(str(project / "warehouse.duckdb"))
    ensure_meta_table(c)
    ensure_job_runs_table(c)
    c.execute("CREATE SCHEMA IF NOT EXISTS landing")
    c.execute("CREATE TABLE IF NOT EXISTS landing.raw_orders AS SELECT 1 AS id")
    c.close()
    return project


@pytest.fixture
def client(api_project):
    import havn.server.app as server_app
    from fastapi.testclient import TestClient

    from havn.server.deps import reset_shared_conn

    reset_shared_conn()
    server_app.PROJECT_DIR = api_project
    server_app.AUTH_ENABLED = False
    yield TestClient(server_app.app)
    reset_shared_conn()


def test_api_list_jobs(client):
    resp = client.get("/api/jobs")
    assert resp.status_code == 200
    jobs = resp.json()
    assert len(jobs) == 1
    assert jobs[0]["name"] == "test-job"


def test_api_get_job(client):
    resp = client.get("/api/jobs/test-job")
    assert resp.status_code == 200
    data = resp.json()
    assert "plan" in data
    assert data["plan"]["total_steps"] >= 1


def test_api_get_plan(client):
    resp = client.get("/api/jobs/test-job/plan")
    assert resp.status_code == 200
    plan = resp.json()
    assert "steps" in plan


def test_api_create_job(client):
    resp = client.post(
        "/api/jobs",
        json={"name": "new-api-job", "target": "bronze.orders"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "created"


def test_api_update_job(client):
    resp = client.patch("/api/jobs/test-job", json={"enabled": False})
    assert resp.status_code == 200


def test_api_delete_job(client):
    # Create then delete
    client.post("/api/jobs", json={"name": "to-delete", "target": "bronze.orders"})
    resp = client.delete("/api/jobs/to-delete")
    assert resp.status_code == 200


def test_api_list_job_runs(client):
    resp = client.get("/api/job-runs")
    assert resp.status_code == 200


def test_api_job_not_found(client):
    resp = client.get("/api/jobs/nonexistent")
    assert resp.status_code == 404


def test_api_create_job_rejects_traversal(client):
    resp = client.post(
        "/api/jobs",
        json={"name": "evil", "target": "ingest/../../etc/passwd"},
    )
    assert resp.status_code == 422  # Pydantic validation error


# --- Scheduler integration ---


def test_scheduler_runs_a_job_once_per_fire(project):
    """A job's cron schedule is dispatched once per fire, under its own key."""
    import datetime

    from havn.engine.schedule_time import as_instant
    from havn.engine.scheduler import ScheduleSpec, SchedulerThread

    thread = SchedulerThread(project)
    dispatched = []
    thread._dispatch = lambda spec, expr, inst, now, **k: dispatched.append((spec.key, inst))
    spec = ScheduleSpec("job", "test-job", ("* * * * *",), "skip", False, None)
    t0 = as_instant(datetime.datetime(2026, 4, 6, 9, 0, 5))
    thread._started_at = t0
    thread._evaluate(spec, t0)
    thread._evaluate(spec, t0 + datetime.timedelta(seconds=30))   # same minute
    thread._evaluate(spec, t0 + datetime.timedelta(seconds=60))   # next minute
    assert dispatched == [
        ("job:test-job", t0.replace(second=0)),
        ("job:test-job", t0.replace(second=0) + datetime.timedelta(minutes=1)),
    ]


def test_scheduler_cron_zero_step_is_safe(project):
    """The loop must not raise or dispatch on `*/0`."""
    import datetime

    from havn.engine.schedule_time import as_instant
    from havn.engine.scheduler import ScheduleSpec, SchedulerThread

    thread = SchedulerThread(project)
    dispatched = []
    thread._dispatch = lambda *a, **k: dispatched.append(a)
    now = as_instant(datetime.datetime(2026, 4, 6, 9, 0, 5))
    thread._started_at = now
    thread._evaluate(ScheduleSpec("job", "x", ("*/0 * * * *",), "skip", False, None), now)
    assert dispatched == []


# --- Cron validation / next run (shared engine.cron parser) ---


def test_is_valid_schedule_rejects_bad_cron_fields():
    from havn.engine.orchestration import is_valid_schedule

    assert not is_valid_schedule("a b c d e")
    assert not is_valid_schedule("99 * * * *")
    assert not is_valid_schedule("0 0 * * 9")
    assert is_valid_schedule("0 9 * * MON-FRI")
    assert is_valid_schedule("5/15 * * * *")
    assert is_valid_schedule("every 1 day")


def test_discover_jobs_drops_invalid_cron_field(project):
    (project / "orchestration" / "bad.yml").write_text(
        "name: bad\ntarget: silver.orders\nschedules:\n  - '61 * * * *'\n  - '0 6 * * 1'\n"
    )
    job = next(j for j in discover_jobs(project) if j.name == "bad")
    assert job.schedules == ["0 6 * * 1"]


def test_get_next_run_weekly_and_monthly_are_found():
    import datetime

    for expr in ("0 6 * * 1", "0 0 1 * *", "0 0 1 1 *"):
        nxt = get_next_run(expr)
        assert nxt is not None, expr
        assert datetime.datetime.fromisoformat(nxt) > datetime.datetime.now()


def test_matches_cron_day_step_anchored_at_one():
    import datetime

    assert cron_matches("0 0 */2 * *", datetime.datetime(2026, 4, 1))
    assert not cron_matches("0 0 */2 * *", datetime.datetime(2026, 4, 2))


# --- Job timeout reaches script steps ---


def test_job_timeout_bounds_a_running_script(project, conn, monkeypatch):
    """The job budget is the step timeout: a hung ingest is stopped when the
    job runs out of time, not after run_script's 2-hour default."""
    import time

    from havn.engine import script_supervisor

    monkeypatch.setattr(script_supervisor, "SCRIPT_POLL_INTERVAL_SECONDS", 0.05)
    monkeypatch.setattr(script_supervisor, "SCRIPT_STOP_GRACE_SECONDS", 2)
    (project / "ingest" / "slow.py").write_text(
        "import time\nfor _ in range(1000):\n    time.sleep(0.01)\n"
    )
    from havn.engine.orchestration import ExecutionPlan, ExecutionStep

    job = Job(name="slow", target="ingest/slow.py", file_path=project / "orchestration" / "slow.yml")
    job.timeout_minutes = 0.01  # 0.6s
    plan = ExecutionPlan(steps=[
        ExecutionStep(step=1, type="ingest", target="ingest/slow.py"),
        ExecutionStep(step=2, type="ingest", target="ingest/orders.py"),
    ])
    t0 = time.perf_counter()
    result = execute_job(job, plan, conn, project)
    assert time.perf_counter() - t0 < 5
    assert result.status == "timeout"
    assert len(result.step_details) == 1  # the second step never started
    assert "timed out" in result.step_details[0]["error"]


# --- full_refresh ---


def test_job_full_refresh_default_rebuilds_unchanged(project, conn):
    """A job rebuilds every model by default, as jobs always did, so models
    reading sources change detection cannot see stay fresh."""
    job, plan = _transform_job(project, conn, full_refresh=True)
    assert Job(name="x", target="a").full_refresh is True
    execute_job(job, plan, conn, project)
    again = execute_job(job, plan, conn, project)
    assert (again.steps_completed, again.steps_skipped) == (1, 0)


def test_job_full_refresh_parsed_and_saved(project):
    (project / "orchestration" / "quick.yml").write_text(
        "name: quick\ntarget: silver.orders\nfull_refresh: false\n"
    )
    (project / "orchestration" / "full.yml").write_text("name: full\ntarget: silver.orders\n")
    jobs = {j.name: j for j in discover_jobs(project)}
    assert jobs["quick"].full_refresh is False
    assert jobs["full"].full_refresh is True

    path = save_job(project, {"name": "saved-quick", "targets": ["silver.orders"], "full_refresh": False})
    assert "full_refresh: false" in path.read_text()
    path = save_job(project, {"name": "saved-full", "targets": ["silver.orders"], "full_refresh": True})
    assert "full_refresh" not in path.read_text()  # the default is not written


def test_scaffold_incremental_job_skips_unchanged():
    import yaml

    from havn.templates import SAMPLE_INCREMENTAL_JOB

    assert yaml.safe_load(SAMPLE_INCREMENTAL_JOB)["full_refresh"] is False


def test_a_second_file_with_the_same_job_name_is_reported(project):
    (project / "orchestration").mkdir(exist_ok=True)
    for file, target in (("x_one.yml", "gold.a"), ("x_two.yml", "gold.b")):
        (project / "orchestration" / file).write_text(f"name: twin\ntarget: {target}\n")
    problems = []
    twins = [j for j in discover_jobs(project, problems) if j.name == "twin"]
    assert [j.target for j in twins] == ["gold.a"]
    assert [(f.name, reason) for f, reason in problems] == [
        ("x_two.yml", "the job name 'twin' is taken by orchestration/x_one.yml")]


def test_a_job_file_says_each_thing_once_and_nothing_empty(project):
    """A file somebody approves in a review has what was chosen, and no more."""
    path = save_job(project, {"name": "quiet", "targets": ["bronze.orders"], "schedules": ["0 6 * * *"], "resolve": "none", "tags": [],
                              "notify": [], "description": "", "enabled": True, "retry_delay": 10, "timeout_minutes": 60})
    assert path.read_text() == "name: quiet\ntargets:\n- bronze.orders\nschedules:\n- 0 6 * * *\nresolve: none\n"


def test_what_a_file_says_already_stays_in_it(project):
    path = project / "orchestration" / "own.yml"
    path.parent.mkdir(exist_ok=True)
    path.write_text("name: own\ntarget: bronze.orders\ntimeout_minutes: 60  # as agreed\ncron: 0 6 * * *\nschedules: [0 7 * * *]\n")
    save_job(project, {"name": "own", "targets": ["bronze.orders"], "timeout_minutes": 60, "schedules": ["0 7 * * *"]})
    text = path.read_text()
    assert "# as agreed" in text and "cron" not in text and "target:" not in text
    assert _find_job(project, "own").schedules == ["0 7 * * *"]


def test_the_unit_tests_are_a_step_of_the_run(project, conn):
    from havn.engine.transform import build_dag, discover_models

    tests = project / "tests" / "unit"
    tests.mkdir(parents=True)
    (tests / "orders.yml").write_text(
        "model: bronze.orders\ntests:\n- name: counts\n  given:\n    landing.raw_orders:\n      rows:\n      - {id: 1}\n  expect:\n  - {id: 1}\n")
    path = save_job(project, {"name": "tested", "targets": ["bronze.orders"], "resolve": "none"})
    job = _find_job(project, path.stem)
    plan = resolve_execution_plan("bronze.orders", build_dag(discover_models(project / "transform")), project, conn=conn)
    result = execute_job(job, plan, conn, project)
    first = result.step_details[0]
    assert (first["step"], first["type"], first["target"]) == (0, "test", "unit tests")
    assert "bronze.orders: counts" in first["log_output"]
    # It counts in no total: a test that fails holds its model back.
    assert result.steps_total == len(plan.steps) == result.steps_completed

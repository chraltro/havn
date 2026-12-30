"""A model whose unit test fails is not built, on any path, and its table stays as it was."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.engine.orchestration import Job, discover_jobs, execute_job, resolve_execution_plan, save_job
from havn.engine.transform import build_dag, discover_all_models, run_transform

RIGHT = "@config materialized=table, schema=silver\n\nSELECT id, yearly / 12 AS monthly FROM landing.pay\n"
WRONG = RIGHT.replace("/ 12", "/ 10")
TEST = """\
model: silver.pay
tests:
  - name: a twelfth a month
    given:
      landing.pay:
        rows: [{id: 1, yearly: 120.0}]
    expect:
      rows: [{id: 1, monthly: 10.0}]
"""
STREAM = "streams:\n  all:\n    steps:\n      - transform: [all]\n"


@pytest.fixture
def project(tmp_path) -> Path:
    """Built once from the right SQL. The SQL is then wrong and there is new data."""
    root = tmp_path / "p"
    for rel, text in {
        "project.yml": "name: p\ndatabase:\n  path: warehouse.duckdb\n" + STREAM,
        "transform/silver/pay.sql": RIGHT,
        "transform/gold/total.sql": "@config materialized=table, schema=gold\n\nSELECT sum(monthly) AS total FROM silver.pay\n",
        "transform/gold/heads.sql": "@config materialized=table, schema=gold\n\nSELECT count(*) AS n FROM landing.pay\n",
        "tests/unit/pay.yml": TEST,
    }.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    with duckdb.connect(str(root / "warehouse.duckdb")) as conn:
        conn.execute("CREATE SCHEMA landing")
        conn.execute("CREATE TABLE landing.pay AS SELECT 1 AS id, 1200.0 AS yearly")
        ensure_meta_table(conn)
        assert set(run_transform(conn, root / "transform").values()) == {"built"}
        conn.execute("INSERT INTO landing.pay VALUES (2, 2400.0)")
    (root / "transform/silver/pay.sql").write_text(WRONG)
    return root


def _numbers(project: Path) -> tuple:
    with duckdb.connect(str(project / "warehouse.duckdb")) as conn:
        return tuple(conn.execute(q).fetchall() for q in (
            "SELECT * FROM silver.pay ORDER BY 1", "SELECT * FROM gold.total", "SELECT * FROM gold.heads"))


def _run_job(project: Path, **settings):
    job = Job(name="j", target="silver.pay+", targets=["silver.pay+", "gold.heads"],
              file_path=project / "orchestration/j.yml", **settings)
    with duckdb.connect(str(project / "warehouse.duckdb")) as conn:
        plan = resolve_execution_plan(job.targets, build_dag(discover_all_models(project)), project, conn=conn)
        return execute_job(job, plan, conn, project)


def test_a_job_keeps_yesterdays_tables_and_fails(project):
    result = _run_job(project, retry=2, retry_delay=0)
    assert result.status == "failure"
    assert (result.steps_failed, result.steps_skipped, result.steps_completed) == (1, 1, 1)
    failed = next(d for d in result.step_details if d["target"] == "silver.pay")
    assert failed["error"].startswith("unit test 'a twelfth a month' failed")
    # What the test covers and what reads it stay; the rest of the job is fresh.
    assert _numbers(project) == ([(1, 100.0)], [(100.0,)], [(2,)])
    with duckdb.connect(str(project / "warehouse.duckdb")) as conn:
        assert conn.execute(
            "SELECT count(*) FROM _havn.run_log WHERE target = 'silver.pay' AND error LIKE 'unit test%'").fetchone() == (1,)


def test_a_job_builds_anyway_when_somebody_chose_that(project):
    assert _run_job(project, unit_tests=False).status == "success"
    assert _numbers(project)[1] == [(360.0,)]


@pytest.mark.parametrize("parallel", [False, True])
def test_a_transform_is_held_back_the_same_way(project, parallel):
    db = project / "warehouse.duckdb"
    with duckdb.connect(str(db)) as conn:
        results = run_transform(conn, project / "transform", force=True, parallel=parallel, db_path=str(db))
    assert results == {"silver.pay": "error", "gold.total": "skipped_upstream_blocked", "gold.heads": "built"}
    assert _numbers(project) == ([(1, 100.0)], [(100.0,)], [(2,)])


@pytest.mark.parametrize("stream_says, ok", [("", False), ("    unit_tests: false\n", True)])
def test_a_stream_fails_and_can_be_told_not_to_ask(project, stream_says, ok):
    from havn.config import load_project
    from havn.engine.stream_runner import run_stream

    (project / "project.yml").write_text(
        "name: p\ndatabase:\n  path: warehouse.duckdb\n" + STREAM + stream_says)
    assert run_stream(load_project(project), project, "all").ok is ok
    assert (_numbers(project)[1] == [(100.0,)]) is not ok


def test_the_project_can_turn_it_off(project):
    with (project / "project.yml").open("a") as f:
        f.write("quality:\n  unit_tests_before_build: false\n")
    assert _run_job(project).status == "success"
    assert _run_job(project, unit_tests=True).status == "failure"


def test_a_file_that_cannot_be_read_holds_back_the_model_it_names(project):
    (project / "transform/silver/pay.sql").write_text(RIGHT)
    (project / "tests/unit/pay.yml").write_text("model: silver.pay\ntests: nothing\n")
    result = _run_job(project)
    assert result.status == "failure"
    assert "cannot be read" in next(d for d in result.step_details if d["target"] == "silver.pay")["error"]
    (project / "tests/unit/pay.yml").write_text(": : :\n- [")
    assert _run_job(project).status == "success"


def test_a_live_model_is_not_refreshed_while_its_test_fails(project):
    from havn.engine.live.runner import LiveRunner

    (project / "transform/silver/pay.sql").write_text(WRONG.replace("schema=silver", "schema=silver, live=true"))
    runner = LiveRunner(project, executor=None)
    runner._load_models(force=True)
    assert set(runner._denied) == {"silver.pay"}


def test_a_change_with_a_failing_test_is_not_called_checked(project):
    from havn.together.pr.build import failing_tests

    assert failing_tests(project, None) == [
        "Unit test 'a twelfth a month' of silver.pay failed: 1 expected row(s) missing, 1 unexpected row(s)"]
    (project / "tests/unit/other.yml").write_text(": : :\n- [")
    assert len(failing_tests(project, None)) == 2


def test_the_choice_of_a_job_is_kept_in_its_file(project):
    save_job(project, {"name": "night", "targets": ["gold.total"], "unit_tests": False})
    save_job(project, {"name": "day", "targets": ["gold.total"], "unit_tests": None})
    assert {j.name: j.unit_tests for j in discover_jobs(project)} == {"night": False, "day": None}
    assert "unit_tests" not in (project / "orchestration/day.yml").read_text()


def test_the_run_itself_says_why_it_failed(project):
    _run_job(project)
    with duckdb.connect(str(project / "warehouse.duckdb")) as conn:
        assert conn.execute("SELECT error FROM _havn.job_runs").fetchone()[0].startswith(
            "silver.pay: unit test 'a twelfth a month' failed")

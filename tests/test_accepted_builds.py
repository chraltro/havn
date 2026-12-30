"""Nobody reads a build before its checks have passed, and a rejected one leaves what was there."""
from __future__ import annotations

import threading

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.engine.run_origin import started
from havn.engine.transform import accept as accept_module
from havn.engine.transform import discover_models, failing_rows_sql, run_transform
from havn.engine.transform.discovery import blocked_models

TABLE = "@config materialized=table, schema=gold\n@assert unique(id)\n\nSELECT id FROM landing.src\n"
GOOD, BAD = "(1), (2)", "(1), (1), (2)"

both = pytest.mark.parametrize("parallel", [False, True], ids=["sequential", "parallel"])


class Project:
    def __init__(self, root):
        self.path = str(root / "warehouse.duckdb")
        self.conn = duckdb.connect(self.path)
        ensure_meta_table(self.conn)
        self.conn.execute("CREATE SCHEMA landing")
        self.models = root / "transform"
        (self.models / "gold").mkdir(parents=True)
        self.src(GOOD)

    def src(self, rows):
        self.conn.execute(f"CREATE OR REPLACE TABLE landing.src AS SELECT * FROM (VALUES {rows}) t(id)")

    def write(self, text, name="ids.sql"):
        (self.models / "gold" / name).write_text(text)

    def run(self, parallel=False):
        return run_transform(self.conn, self.models, force=True, parallel=parallel, db_path=self.path)["gold.ids"]

    def read(self, sql="SELECT id FROM gold.ids ORDER BY ALL"):
        """What somebody else sees."""
        with duckdb.connect(self.path) as other:
            return [r[0] for r in other.execute(sql).fetchall()]


@pytest.fixture
def project(tmp_path):
    p = Project(tmp_path)
    p.write(TABLE)
    yield p
    p.conn.close()


@both
def test_a_rejected_build_leaves_the_last_accepted_rows(project, parallel):
    assert project.run(parallel) == "built"
    project.src(BAD)
    for _ in range(2):
        assert project.run(parallel) == "assertion_failed"
        assert project.read() == [1, 2]
        assert blocked_models(project.conn) == {"gold.ids"}
    # What is written down is about the attempt, and the state about the version people read.
    assert project.read("SELECT passed FROM _havn.assertion_results ORDER BY checked_at") == [True, False, False]
    assert project.read("SELECT status FROM _havn.run_log ORDER BY started_at") == ["success", "error", "error"]
    assert project.read("SELECT row_count FROM _havn.model_state") == [2]
    project.src("(1), (2), (3)")
    assert project.run(parallel) == "built"
    assert project.read() == [1, 2, 3]
    assert not blocked_models(project.conn)


@both
def test_a_first_build_that_is_rejected_leaves_no_table(project, parallel):
    project.src(BAD)
    assert project.run(parallel) == "assertion_failed"
    assert project.read("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'gold'") == [0]


@both
def test_a_warning_is_let_through(project, parallel):
    project.write(TABLE.replace("unique(id)", "unique(id), severity=warn"))
    project.src(BAD)
    assert project.run(parallel) == "built"
    assert project.read() == [1, 1, 2]


def test_readers_see_the_old_rows_until_the_checks_are_done(project, monkeypatch):
    project.run()
    project.src("(7)")
    seen = []
    check = accept_module.run_assertions
    monkeypatch.setattr(accept_module, "run_assertions", lambda *a: seen.append(project.read()) or check(*a))
    assert project.run() == "built"
    assert seen == [[1, 2]]
    assert project.read() == [7]


@both
@pytest.mark.parametrize("severity, status, rows", [("warn", "built", [7]), ("error", "assertion_failed", [1, 2])])
def test_a_check_that_cannot_run_silences_no_other(project, parallel, severity, status, rows):
    project.run()
    project.src("(7)")
    project.write(f"@config materialized=table, schema=gold\n@assert no_nulls(gone), severity={severity}\n"
                  "@assert unique(id)\n\nSELECT id FROM landing.src\n")
    assert project.run(parallel) == status
    assert project.read() == rows
    last = project.conn.execute("SELECT expression, passed, detail FROM _havn.assertion_results "
                                "ORDER BY checked_at DESC, expression LIMIT 2").fetchall()
    said = {expression: (passed, detail) for expression, passed, detail in last}
    assert said["unique(id)"][0] is True
    assert said["no_nulls(gone)"][0] is False and "gone" in said["no_nulls(gone)"][1]


def test_a_check_with_a_macro_that_adds_up(project):
    project.conn.execute("CREATE MACRO total(x) AS sum(x)")
    project.write(TABLE.replace("unique(id)", "total(id) = 3"))
    assert project.run() == "built"
    project.src("(7)")
    assert project.run() == "assertion_failed"
    assert project.read() == [1, 2]


@both
def test_an_incremental_keeps_what_it_had(project, parallel):
    project.write("@config materialized=incremental, schema=gold, incremental_strategy=append\n"
                  "@assert unique(id)\n\nSELECT id FROM landing.src\n")
    assert project.run(parallel) == "built"
    for _ in range(2):  # the same rows once more, so every id is there twice
        assert project.run(parallel) == "assertion_failed"
        assert project.read() == [1, 2]


@both
def test_a_python_model_runs_outside_the_transaction(project, parallel):
    (project.models / "gold" / "ids.sql").unlink()
    project.write("from havn import model\n\n\n@model(schema='gold', materialized='table', grain='id')\n"
                  "def ids(db):\n    db.execute('BEGIN')\n    rows = db.execute('SELECT id FROM landing.src').to_arrow_table()\n"
                  "    db.execute('COMMIT')\n    return rows\n", "ids.py")
    assert project.run(parallel) == "built"
    project.src(BAD)
    assert project.run(parallel) == "assertion_failed"
    assert project.read() == [1, 2]


def test_a_run_stopped_in_its_checks_leaves_the_accepted_rows(project, monkeypatch):
    project.run()
    project.src("(7)")
    stop = threading.Event()

    def stopped(conn, model, cannot_run):
        stop.set()
        raise duckdb.InterruptException("INTERRUPT Error: Interrupted!")

    monkeypatch.setattr(accept_module, "run_assertions", stopped)
    with started(cancel=stop):
        assert project.run() == "cancelled"
    assert project.read() == [1, 2]


def test_the_failing_rows_are_those_of_the_rejected_build(project):
    project.run()
    project.src(BAD)
    project.run()
    ids = discover_models(project.models)[0]
    assert project.read(failing_rows_sql(ids, "unique(id)")) == []
    assert project.read(failing_rows_sql(ids, "unique(id)", rejected=True)) == [1, 1]
    ids.materialized = "incremental"
    assert failing_rows_sql(ids, "unique(id)", rejected=True) is None

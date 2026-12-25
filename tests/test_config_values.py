"""Settings with a fixed set of values: a typo fails validation and the build."""

from __future__ import annotations

import duckdb
import pytest
from typer.testing import CliRunner

from havn.cli import app
from havn.engine.transform import discover_models, run_transform, validate_models

CASES = [
    ("materialized=incremetal", "Unknown materialization 'incremetal'", "incremental",
     "ephemeral, incremental, snapshot, table, view"),
    ("materialized=incremental, unique_key=id, incremental_strategy=mrege",
     "Unknown incremental_strategy 'mrege'", "merge", "append, delete+insert, merge, microbatch"),
    ("materialized=incremental, unique_key=id, on_schema_change=ignroe",
     "Unknown on_schema_change policy 'ignroe'", "ignore",
     "append_new_columns, fail, ignore, sync_all_columns"),
    ("materialized=snapshot, unique_key=id, strategy=chekc",
     "Unknown snapshot strategy 'chekc'", "check", "check, timestamp"),
    ("materialized=snapshot, unique_key=id, hard_deletes=invalidated",
     "Unknown hard_deletes policy 'invalidated'", "invalidate", "ignore, invalidate, new_record"),
    ("materialized=incremental, incremental_strategy=microbatch, event_time=at, "
     "begin=2024-01-01, batch_size=dya",
     "Unknown batch_size 'dya'", "day", "day, hour, month, year"),
]


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: test\ndatabase:\n  path: warehouse.duckdb\n")
    for folder in ("ingest", "export", "transform/bronze", "transform/silver", "transform/gold"):
        (tmp_path / folder).mkdir(parents=True)
    return tmp_path


def _model(project, name: str, header: str, query: str = "SELECT 1 AS id") -> None:
    (project / "transform" / "gold" / f"{name}.sql").write_text(f"@config {header}, schema=gold\n\n{query}\n")


def _assert_message(text: str, what: str, close: str, allowed: str) -> None:
    text = " ".join(text.split())
    assert what in text
    assert f"Did you mean '{close}'?" in text
    assert f"Supported: {allowed}." in text


@pytest.mark.parametrize("header, what, close, allowed", CASES)
def test_validate_names_the_values_and_the_closest(project, header, what, close, allowed):
    _model(project, "m", header)
    result = CliRunner().invoke(app, ["validate", "--project", str(project), "--no-bind"])
    assert result.exit_code == 1, result.output
    _assert_message(result.output, what, close, allowed)


@pytest.mark.parametrize("header, what, close, allowed", CASES)
def test_the_build_fails_and_writes_nothing(project, header, what, close, allowed):
    _model(project, "m", header)
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        assert run_transform(conn, project / "transform") == {"gold.m": "error"}
        error = conn.execute("SELECT error FROM _havn.run_log WHERE target = 'gold.m'").fetchone()[0]
        _assert_message(error, what, close, allowed)
        assert not conn.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = 'gold'"
        ).fetchall()
    finally:
        conn.close()


@pytest.mark.parametrize("parallel", [False, True])
def test_the_rest_of_the_run_goes_on_and_descendants_are_blocked(project, parallel):
    _model(project, "bad", "materialized=incremental, unique_key=id, incremental_strategy=mrege")
    _model(project, "fine", "materialized=table")
    _model(project, "child", "materialized=table", "SELECT * FROM gold.bad")
    db_path = str(project / "warehouse.duckdb")
    conn = duckdb.connect(db_path)
    try:
        results = run_transform(conn, project / "transform", parallel=parallel, db_path=db_path)
    finally:
        conn.close()
    assert results == {"gold.bad": "error", "gold.fine": "built", "gold.child": "skipped_upstream_blocked"}


def test_a_model_built_before_is_not_skipped_as_unchanged(project, monkeypatch):
    """A warehouse from before the check holds a build of the same text."""
    from havn.engine.transform import execution, orchestration

    _model(project, "m", "materialized=table, on_schema_change=ignroe")
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        with monkeypatch.context() as m:
            m.setattr(orchestration, "check_config_values", lambda model: None)
            m.setattr(execution, "check_config_values", lambda model: None)
            assert run_transform(conn, project / "transform") == {"gold.m": "built"}
            assert run_transform(conn, project / "transform") == {"gold.m": "skipped"}
        assert run_transform(conn, project / "transform") == {"gold.m": "error"}
    finally:
        conn.close()


@pytest.mark.parametrize("arguments, what, close", [
    ("materialized='incremental', unique_key='id', incremental_strategy='mrege'",
     "Unknown incremental_strategy 'mrege'", "merge"),
    ("materialized='incremetal'", "Unknown materialization 'incremetal'", "incremental"),
])
def test_python_models_too(project, arguments, what, close):
    (project / "transform" / "gold" / "p.py").write_text(
        f"from havn import model\n\n@model({arguments})\ndef p(db):\n    return db.sql('SELECT 1 AS id')\n"
    )
    result = CliRunner().invoke(app, ["validate", "--project", str(project), "--no-bind"])
    assert result.exit_code == 1, result.output
    text = " ".join(result.output.split())
    assert what in text and f"Did you mean '{close}'?" in text
    conn = duckdb.connect(str(project / "warehouse.duckdb"))
    try:
        assert run_transform(conn, project / "transform") == {"gold.p": "error"}
    finally:
        conn.close()


def test_every_known_value_passes(project):
    from havn.engine.sql_analysis import HARD_DELETE_POLICIES, ON_SCHEMA_CHANGE_POLICIES

    for policy in ON_SCHEMA_CHANGE_POLICIES:
        _model(project, f"s_{policy}", f"materialized=incremental, unique_key=id, on_schema_change={policy}")
    for policy in HARD_DELETE_POLICIES:
        _model(project, f"h_{policy}", f"materialized=snapshot, unique_key=id, hard_deletes={policy}")
    for strategy in ("delete+insert", "merge", "append"):
        _model(project, f"i_{strategy.replace('+', '_')}",
               f"materialized=incremental, unique_key=id, incremental_strategy={strategy}")
    models = discover_models(project / "transform")
    assert not [e for e in validate_models(None, models) if e.message.startswith("Unknown")]

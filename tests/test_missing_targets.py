"""A job, a stream or a check that names something the project does not have says so."""

from __future__ import annotations

import duckdb
import pytest
from typer.testing import CliRunner

from havn.cli import app


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text(
        "name: t\ndatabase:\n  path: w.duckdb\nstreams:\n"
        "  good:\n    steps:\n      - ingest: [load]\n      - transform: [gold.a, 'gold.*', 'tag:none']\n"
        "  bad:\n    steps:\n      - ingest: [load, lod]\n      - transform: [gold.a]\n"
    )
    for folder in ("ingest", "transform/gold", "orchestration", "contracts"):
        (tmp_path / folder).mkdir(parents=True)
    (tmp_path / "ingest/load.py").write_text("db.execute('CREATE OR REPLACE TABLE loaded AS SELECT 1 AS n')\n")
    (tmp_path / "transform/gold/a.sql").write_text("SELECT 1 AS n\n")
    (tmp_path / "orchestration/night.yml").write_text(
        "name: night\ntargets: [gold.a, gold.typo, ingest/gone.py, 'tag:none']\nresolve: none\n")
    return tmp_path


def havn(project, *args):
    result = CliRunner().invoke(app, [*args, "-p", str(project)])
    return result.exit_code, " ".join(result.output.split())


def test_a_job_runs_what_is_there_and_is_a_failure(project):
    code, out = havn(project, "jobs", "run", "night")
    assert code == 1 and "gold.typo" in out and "ingest/gone.py" in out and "tag:none" not in out
    conn = duckdb.connect(str(project / "w.duckdb"))
    assert conn.execute("SELECT n FROM gold.a").fetchall() == [(1,)]
    assert conn.execute("SELECT status, error FROM _havn.job_runs").fetchall() == [
        ("failure", "there is no file ingest/gone.py; no model is named gold.typo")]


def test_a_stream_is_refused_before_anything_runs(project):
    code, out = havn(project, "stream", "bad")
    assert code == 1 and "no ingest target named lod" in out
    assert havn(project, "stream", "good")[0] == 0


def test_validate_reports_them(project):
    (project / "orchestration/other.yml").write_text("name: night\ntargets: [gold.a]\n")
    (project / "orchestration/broken.yml").write_text("name: [\n")
    code, out = havn(project, "validate")
    assert code == 1
    for part in ("Stream 'bad': there is no ingest target named 'lod'", "orchestration/night.yml: no model is named gold.typo",
                 "orchestration/night.yml: there is no file ingest/gone.py", "'night' is taken by orchestration/night.yml",
                 "orchestration/broken.yml: not valid YAML"):
        assert part in out, out
    assert "Stream 'good'" not in out


@pytest.mark.parametrize("command", [("check", "gold.nope"), ("test", "--model", "gold.nope"), ("contracts", "nope")])
def test_checking_something_that_is_not_there_is_an_error(project, command):
    assert havn(project, "transform")[0] == 0
    code, out = havn(project, *command)
    assert code == 1 and "nope" in out and "Traceback" not in out


def test_a_contract_file_with_a_typo_fails(project):
    (project / "contracts/orders.yml").write_text("contracts:\n  - name: x\n   model: gold.a\n")
    assert havn(project, "transform")[0] == 0
    for command in ("contracts", "check"):
        code, out = havn(project, command)
        assert code == 1 and "contracts/orders.yml cannot be read" in out, out

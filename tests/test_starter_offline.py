"""The `havn init` starter project builds cleanly on its offline sample data.

Behind a firewall (and on every first run without network) the ingest
notebook falls back to built-in sample earthquakes. That data has to exercise
every model: gold.region_risk keeps only regions with two or more events, so
a sample with one event per region left it empty and failing its own
`row_count > 0` assertion.
"""
from __future__ import annotations

import duckdb
from typer.testing import CliRunner

from havn.cli import app
from havn.textio import read_project_text


def test_starter_project_builds_offline(tmp_path, monkeypatch):
    runner = CliRunner()
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["init", "demo"])
    assert result.exit_code == 0, result.output
    project = tmp_path / "demo"
    monkeypatch.chdir(project)

    # A proxy nobody listens on makes the USGS fetch fail fast, as offline.
    for var in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.setenv(var, "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)

    # urlopen caches a global opener the first time it is called, and that
    # opener captured the proxy environment as it was then. Any earlier test
    # in the session that reached the network leaves it cached, so the dead
    # proxy above would be ignored and the real feed would load. Drop it so
    # the next urlopen rebuilds against the env set here.
    import urllib.request

    monkeypatch.setattr(urllib.request, "_opener", None)

    result = runner.invoke(app, ["run", "ingest/earthquakes.dpnb"])
    assert result.exit_code == 0, result.output

    result = runner.invoke(app, ["transform"])
    assert result.exit_code == 0, result.output

    conn = duckdb.connect(str(project / "warehouse.duckdb"), read_only=True)
    try:
        assert conn.execute("SELECT count(*) FROM landing.earthquakes").fetchone()[0] == 25
        assert conn.execute("SELECT count(*) FROM gold.region_risk").fetchone()[0] >= 3
        # The starter's Python model built from the same sample.
        assert conn.execute("SELECT count(*) FROM gold.magnitude_frequency").fetchone()[0] >= 3
        failed = conn.execute(
            "SELECT model_path, expression, detail FROM _havn.assertion_results WHERE NOT passed"
        ).fetchall()
        assert failed == []
        errors = conn.execute(
            "SELECT target, error FROM _havn.run_log WHERE status = 'error'"
        ).fetchall()
        assert errors == []
    finally:
        conn.close()


def test_starter_python_model_is_a_dag_node(tmp_path, monkeypatch):
    """The starter's one Python model is discovered, ordered after its ref()
    upstream and read cleanly, without anything being run."""
    from havn.engine.transform import build_dag, discover_all_models
    from havn.engine.transform.python_models import python_validation_errors

    runner = CliRunner()
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "demo"]).exit_code == 0
    models = build_dag(discover_all_models(tmp_path / "demo"))
    names = [m.full_name for m in models]
    py = next(m for m in models if m.full_name == "gold.magnitude_frequency")
    assert py.is_python and py.depends_on == ["silver.earthquake_events"]
    assert names.index("silver.earthquake_events") < names.index("gold.magnitude_frequency")
    assert python_validation_errors(py) == []


def test_starter_models_set_no_ignored_incremental_keys(tmp_path, monkeypatch):
    """A table is rebuilt in full, so incremental_strategy on one does
    nothing. The starter must not teach it as if it did."""
    import re

    runner = CliRunner()
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "demo"]).exit_code == 0
    for sql in (tmp_path / "demo" / "transform").rglob("*.sql"):
        for line in read_project_text(sql).splitlines():
            if line.startswith("@config") and re.search(r"materialized=(table|view)\b", line):
                assert "incremental_strategy" not in line, f"{sql.name}: {line}"


def test_agent_instruction_templates_show_a_real_incremental_model():
    from havn import templates

    for text in (
        templates.CLAUDE_MD_TEMPLATE,
        templates.CURSORRULES_TEMPLATE,
        templates.COPILOT_INSTRUCTIONS_TEMPLATE,
    ):
        assert "materialized=incremental" in text
        assert "materialized=table, schema=silver, incremental_strategy" not in text
        assert "microbatch" in text


def test_starter_events_model_declares_a_key_for_havn_diff(tmp_path, monkeypatch):
    """`havn diff` matches rows of a SQL model by `-- havn:primary_key`;
    without it a changed value shows up as one removed and one added row."""
    runner = CliRunner()
    monkeypatch.chdir(tmp_path)
    assert runner.invoke(app, ["init", "demo"]).exit_code == 0
    sql = read_project_text(tmp_path / "demo" / "transform" / "silver" / "earthquake_events.sql")
    assert "-- havn:primary_key = event_id" in sql

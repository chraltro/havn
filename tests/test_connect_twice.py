"""Setting up a connection never takes the place of another unasked."""

from __future__ import annotations

import pytest
import yaml
from typer.testing import CliRunner

from havn.cli import app


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    (tmp_path / "ingest").mkdir()
    for name in ("sales", "costs"):
        (tmp_path / f"{name}.csv").write_text(f"{name}\n1\n")
    return tmp_path


def connect(project, *args):
    result = CliRunner().invoke(app, ["connect", *args, "-p", str(project)])
    return result.exit_code, " ".join(result.output.split())


def test_a_name_is_made_from_the_file(project):
    assert connect(project, "csv", "--path", str(project / "sales.csv"))[0] == 0
    assert connect(project, "csv", "--path", str(project / "costs.csv"))[0] == 0
    assert sorted(yaml.safe_load((project / "project.yml").read_text())["connections"]) == ["csv_costs", "csv_sales"]


def test_the_same_name_needs_overwrite(project):
    connect(project, "csv", "--name", "files", "--path", str(project / "sales.csv"))
    script = project / "ingest" / "connector_files.py"
    before = script.read_text()
    code, out = connect(project, "csv", "--name", "files", "--path", str(project / "costs.csv"))
    assert code == 1 and "already a connection named 'files'" in out and "--overwrite" in out
    assert script.read_text() == before
    assert connect(project, "csv", "--name", "files", "--path", str(project / "costs.csv"), "--overwrite")[0] == 0
    assert "costs.csv" in script.read_text()


def test_two_names_that_would_share_a_script(project):
    assert connect(project, "csv", "--name", "kjøp", "--path", str(project / "sales.csv"))[0] == 0
    code, out = connect(project, "csv", "--name", "kjåp", "--path", str(project / "costs.csv"), "--overwrite")
    assert code == 1 and "too close to 'kjøp'" in out


def test_a_schedule_that_is_no_schedule(project):
    code, out = connect(project, "csv", "--path", str(project / "sales.csv"), "--schedule", "bogus")
    assert code == 1 and "not a valid cron expression" in out
    assert not list((project / "ingest").iterdir())


def test_a_setting_the_connector_does_not_have(project):
    code, out = connect(project, "csv", "--path", str(project / "sales.csv"), "--host", "db.example.com")
    assert code == 1 and "no setting named host" in out
    (project / "budget.csv").write_text("konto;sum\n1;2\n")
    code, out = connect(project, "spreadsheet", "--path", str(project / "budget.csv"), "--test")
    assert code == 0, out


def test_the_api_answers_409_and_replaces_when_told(project, monkeypatch):
    from fastapi.testclient import TestClient

    import havn.server.app as server

    monkeypatch.setattr(server, "PROJECT_DIR", project)
    client = TestClient(server.app)
    body = {"connector_type": "csv", "connection_name": "files", "config": {"path": str(project / "sales.csv")}}
    assert client.post("/api/connectors/setup", json=body).status_code == 200
    assert client.post("/api/connectors/setup", json=body).status_code == 409
    assert client.post("/api/connectors/setup", json={**body, "replace": True}).status_code == 200


def test_two_connections_do_not_fill_the_same_table(project):
    (project / "other").mkdir()
    (project / "other" / "sales.csv").write_text("sales\n2\n")
    assert connect(project, "csv", "--name", "a", "--path", str(project / "sales.csv"))[0] == 0
    code, out = connect(project, "csv", "--name", "b", "--path", str(project / "other" / "sales.csv"))
    assert code == 1 and "landing.sales is filled by the connection 'a' already" in out
    assert not (project / "ingest" / "connector_b.py").exists()
    assert connect(project, "csv", "--name", "b", "--path", str(project / "other" / "sales.csv"), "--schema", "other")[0] == 0
    # Its own table is no obstacle to setting it up again.
    assert connect(project, "csv", "--name", "a", "--path", str(project / "sales.csv"), "--overwrite")[0] == 0


def test_every_script_tells_which_tables_it_fills():
    from test_connector_injection import GENERATED, ORDINARY

    from havn.engine.connector import _filled, _tables_in, get_connector

    named = {"stripe": "stripe_charges", "hubspot": "hubspot_contacts", "shopify": "shopify_orders"}
    for kind in GENERATED:
        connector, table = get_connector(kind), named.get(kind, "customers")
        script = connector.generate_script(_filled(connector, dict(ORDINARY[kind])), [table], "raw")
        assert _tables_in(script, here=True) == ([table], "raw"), kind
    for kind in ("tripletex", "demo_accounting", "demo_webshop"):
        connector = get_connector(kind)
        tables = [r.name for r in connector.discover(_filled(connector, {}))]
        script = connector.generate_script(_filled(connector, {}), tables, "raw")
        assert len(tables) > 1 and _tables_in(script) == (tables, "raw"), kind

"""Who sees it when a model changes: what reads it after the last model."""

import json

import duckdb
import pytest
import yaml

from havn.config import load_project
from havn.engine.database import ensure_meta_table
from havn.engine.used_by import in_words, used_by


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase: {path: warehouse.duckdb}\n")
    (tmp_path / "exposures.yml").write_text(
        "exposures:\n  - {name: Bank portal, url: 'https://bank.example', depends_on: [gold.sales]}\n")
    for name, sql in {"silver.orders": "SELECT 1 AS id, 5 AS amount", "gold.sales": "SELECT sum(amount) AS amount FROM silver.orders",
                      "gold.other": "SELECT 1 AS n"}.items():
        schema, table = name.split(".")
        (tmp_path / "transform" / schema).mkdir(parents=True, exist_ok=True)
        (tmp_path / "transform" / schema / f"{table}.sql").write_text(f"@config materialized=table\n\n{sql}\n")
    files = {
        "metrics/m.yml": yaml.safe_dump({"metrics": [{"name": "turnover", "label": "Turnover", "model": "gold.sales", "measure": "SUM(amount)"}]}),
        "simple/answers/per-order.yml": yaml.safe_dump({"title": {"en": "Per order", "nb": "Per ordre"}, "spec": {}, "models": ["silver.orders"]}),
        "export/bank.py": 'rows = db.execute("SELECT * FROM gold.sales")\n',
        "export/none.py": "# nothing about gold here\n",
        "notebooks/look.dpnb": json.dumps({"cells": [{"id": "a", "type": "sql", "source": "SELECT * FROM GOLD.SALES"}]}),
    }
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text)
    with duckdb.connect(str(tmp_path / "warehouse.duckdb")) as conn:
        ensure_meta_table(conn)
        from havn.engine.dashboards import store
        from havn.engine.reports import create_report

        board = store.create(conn, "Management report", user="jonas")
        store.create(conn, "Something else", user="jonas")
        conn.execute("INSERT INTO _havn.dashboard_widgets (id, dashboard_id, widget_type, title, sql_query, source, source_ref, position) VALUES "
                     "('w1', ?, 'kpi', '', '', 'metric', 'turnover', '{}'), ('w2', ?, 'table', '', 'SELECT * FROM silver.orders', 'sql', NULL, '{}')",
                     [board, board])
        create_report(conn, {"name": "Every Monday", "dashboard_id": board, "recipients": {"email": ["a@example.com"]},
                             "formats": ["pdf"], "schedule": "0 6 * * 1"}, "jonas")
    return tmp_path


def _uses(project, *names, **more):
    with duckdb.connect(str(project / "warehouse.duckdb")) as conn:
        found = used_by(project, load_project(project), conn, names, **more)
    return found["downstream"], [(u["kind"], u["name"], u["through"]) for u in found["uses"]]


def test_everything_that_reads_a_model_is_named(project):
    downstream, uses = _uses(project, "gold.sales")
    assert downstream == []
    assert uses == [("dashboard", "Management report", None), ("report", "Every Monday", None), ("metric", "Turnover", None),
                    ("export", "bank.py", None), ("notebook", "look.dpnb", None), ("exposure", "Bank portal", None)]
    assert _uses(project, "gold.other") == ([], [])
    with duckdb.connect(str(project / "warehouse.duckdb")) as conn:
        found = used_by(project, load_project(project), conn, ["gold.sales"])["uses"]
    assert [u["path"] for u in found if "path" in u] == ["metrics/m.yml", "export/bank.py", "notebooks/look.dpnb"]
    assert all((project / u["path"]).is_file() for u in found if "path" in u)


def test_what_reads_a_model_further_down_is_named_with_the_way_there(project):
    downstream, uses = _uses(project, "Silver.Orders")
    assert downstream == ["gold.sales"]
    assert ("answer", "Per order", None) in uses and ("metric", "Turnover", "gold.sales") in uses
    # Read both ways, it is nearest that counts.
    assert ("dashboard", "Management report", None) in uses
    assert in_words([{"kind": "metric"}, {"kind": "dashboard"}, {"kind": "metric"}]) == "1 dashboard, 2 metrics"


def test_the_api_and_the_command_line_tell_the_same(project, monkeypatch):
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    import havn.server.app as server_app
    from havn.cli import app
    from havn.server.deps import reset_shared_conn

    said = CliRunner().invoke(app, ["impact", "silver.orders", "--project", str(project)])
    assert said.exit_code == 0, said.output
    assert "gold.sales" in said.output and "metric: Turnover" in said.output and "answer: Per order" in said.output

    reset_shared_conn()
    monkeypatch.setattr(server_app, "PROJECT_DIR", project)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", True)
    client = TestClient(server_app.app)
    from havn.together.auth import create_user

    with duckdb.connect(str(project / "warehouse.duckdb")) as conn:
        tokens = {}
        for role in ("editor", "viewer"):
            create_user(conn, role, f"{role}-passord-2026", role=role)
    for role in ("editor", "viewer"):
        tokens[role] = client.post("/api/auth/login", json={"username": role, "password": f"{role}-passord-2026"}).json()["token"]

    def kinds(role, path):
        got = client.get(path, headers={"Authorization": f"Bearer {tokens[role]}"})
        assert got.status_code == 200, got.text
        return {u["kind"] for u in got.json()["uses"]}

    try:
        assert client.get("/api/used-by?table=gold.sales").status_code == 401
        everything = {"dashboard", "report", "metric", "export", "notebook", "exposure"}
        assert kinds("editor", "/api/used-by?table=gold.sales&table=gold.other") == everything
        # Reports are for those who may change them.
        assert kinds("viewer", "/api/used-by?table=gold.sales") == kinds("viewer", "/api/impact/gold.sales") == everything - {"report"}
    finally:
        reset_shared_conn()

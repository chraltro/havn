"""An amount never gets another currency than the books have."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import havn.server.app as server_app
from havn.engine.currency import project_currency, with_currency
from havn.engine.report_charts.text import format_number
from havn.server.deps import clear_config_cache, reset_shared_conn


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t # mine\ndatabase:\n  path: w.duckdb\n")
    reset_shared_conn()
    clear_config_cache()
    server_app.PROJECT_DIR, server_app.AUTH_ENABLED = tmp_path, False
    return tmp_path


def connected(root, *names):
    path = root / ".havn/wizard/connections.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({n: {"connector": n, "script": f"ingest/{n}.py", "tables": [n]} for n in names}))


def test_it_is_the_setting_or_that_of_the_accounts(project):
    assert project_currency(project) is None
    connected(project, "tripletex", "stripe")
    assert project_currency(project) == "NOK"
    (project / "project.yml").write_text("name: t\ncurrency: sek\n")
    assert project_currency(project) == "SEK"
    (project / "project.yml").write_text("name: t\ncurrency: kroner\n")
    assert project_currency(project) == "NOK"


def test_only_a_number_shown_as_money_gets_one():
    assert with_currency({"numberFormat": "currency"}, "NOK")["currency"] == "NOK"
    assert with_currency({"kpiValueFormat": "currency", "currency": "EUR"}, "NOK")["currency"] == "EUR"
    assert "currency" not in with_currency({"numberFormat": "plain"}, "NOK")
    assert "currency" not in with_currency({"numberFormat": "currency"}, None)
    assert format_number(1250, "currency", None, None, "en") == "1,250"
    assert format_number(1250, "currency", None, "NOK", "en") == "NOK\u00a01,250"


def test_a_widget_the_simple_view_and_a_report_say_the_same(project):
    from havn.config import load_project
    from havn.engine.database import open_warehouse
    from havn.engine.governed_query import QueryIdentity
    from havn.engine.reports import collect_report_data

    api = TestClient(server_app.app)
    open_warehouse(load_project(project), project).close()
    dash = api.post("/api/dashboards", json={"name": "d"}).json()["id"]
    w = api.post(f"/api/dashboards/{dash}/widgets", json={
        "widget_type": "chart", "chart_type": "bar", "title": "w", "sql_query": "SELECT 'a' AS k, 1250 AS amount",
        "config": {"numberFormat": "currency"}, "position": {"x": 1, "y": 1, "w": 4, "h": 4}}).json()["id"]
    ask = lambda: api.post(f"/api/dashboards/{dash}/widgets/{w}/query", json={}).json()  # noqa: E731
    assert ask()["currency"] is None
    assert api.put("/api/config/currency", json={"currency": "nok"}).json() == {"set": "NOK", "used": "NOK"}
    assert "# mine" in (project / "project.yml").read_text()
    assert ask()["currency"] == "NOK"  # and not what was kept from before
    assert api.put("/api/config/currency", json={"currency": "kroner"}).status_code == 422
    reset_shared_conn()
    conn = open_warehouse(load_project(project), project)
    try:
        from havn.engine.dashboards.queries import load_dashboard
        from havn.engine.dashboards.tiles import DashboardRun

        who = QueryIdentity(username="local", role="admin", source="test")
        view = DashboardRun(conn, load_dashboard(conn, dash), who, load_project(project)).view()
        assert view["tiles"][0]["config"]["currency"] == "NOK"
        report = {"name": "r", "dashboard_id": dash, "widget_ids": []}
        data = collect_report_data(conn, report, who, load_project(project))
        assert data["widgets"][0]["config"]["currency"] == "NOK"
    finally:
        conn.close()

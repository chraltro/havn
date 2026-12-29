"""Dashboards saved before answers and metrics could be shown on one.

``fixtures/saved_dashboards.json`` was written by the release before that: one
dashboard with every widget type and every chart type, with filters, a
parameter and pages, and what each endpoint gave for it. All of it must load,
query, copy, publish and render the same.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

SAVED = json.loads((Path(__file__).parent / "fixtures" / "saved_dashboards.json").read_text(encoding="utf-8"))
OLD_COLUMNS = {
    "dashboards": ("id", "name", "description", "layout", "filters", "settings", "created_by", "updated_by", "is_template"),
    "dashboard_widgets": ("id", "dashboard_id", "widget_type", "chart_type", "title", "sql_query", "config", "position",
                          "filters", "cache_ttl", "sort_order"),
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A warehouse as the earlier release left it: migrated up to 3, with the rows as they were stored."""
    from havn.engine import migrations

    (tmp_path / "project.yml").write_text(
        "name: saved\ndatabase:\n  path: warehouse.duckdb\nsharing:\n  public_links: true\n")
    for d in ("transform/bronze", "ingest", "export"):
        (tmp_path / d).mkdir(parents=True)
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    for sql in SAVED["setup"]:
        conn.execute(sql)
    with monkeypatch.context() as earlier:
        earlier.setattr(migrations, "MIGRATIONS", tuple(m for m in migrations.MIGRATIONS if m.version <= 3))
        migrations.apply_migrations(conn)
    for table, columns in OLD_COLUMNS.items():
        for row in SAVED["stored"][table]:
            conn.execute(f"INSERT INTO _havn.{table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                         [row[c] for c in columns])
    conn.close()
    migrations.forget_database(str(tmp_path / "warehouse.duckdb"))
    return tmp_path


@pytest.fixture
def client(project):
    import havn.server.app as server_app
    from havn.server.deps import reset_shared_conn

    reset_shared_conn()
    server_app.PROJECT_DIR = project
    server_app.AUTH_ENABLED = False
    yield TestClient(server_app.app)
    reset_shared_conn()


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def without(d: dict, *keys: str) -> dict:
    return {k: v for k, v in d.items() if k not in keys}


def by_title(widgets: list[dict], results: dict) -> dict:
    """Results per widget title without what may differ between two runs or was added since."""
    return {w["title"]: {k: results[w["id"]].get(k) for k in ("columns", "rows", "row_count")}
            | {"failed": bool(results[w["id"]].get("error"))} for w in widgets if w["id"] in results}


DASHBOARD = SAVED["stored"]["dashboards"][0]["id"]
STAMPS = ("created_at", "updated_at")


def test_every_type_is_in_the_saved_dashboard():
    kinds = {(w["widget_type"], w["chart_type"]) for w in SAVED["export"]["widgets"]}
    assert {k for k, _ in kinds} == {"chart", "kpi", "table", "text", "image", "divider", "filter"}
    assert len({c for k, c in kinds if k == "chart"}) == 25


def test_it_loads_as_it_was(client):
    d = ok(client.get(f"/api/dashboards/{DASHBOARD}"))
    was = SAVED["export"]["dashboard"]
    assert (d["arranged"], d["theme"], d["on_no_page"], d["starts"]) == (True, None, [], {})
    assert without(d, "widgets", "arranged", "starts", "theme", "on_no_page", "steps", "look", *STAMPS) == without(was, *STAMPS)
    assert [without(w, "created_at", "source", "source_ref") for w in d["widgets"]] == [
        without(w, "created_at") for w in SAVED["export"]["widgets"]]
    assert {(w["source"], w["source_ref"]) for w in d["widgets"]} == {("sql", None)}


@pytest.mark.parametrize("n", range(len(SAVED["results"])))
def test_every_widget_gives_the_same_rows(client, n):
    seen = SAVED["results"][n]
    got = ok(client.post(f"/api/dashboards/{DASHBOARD}/query-batch", json=seen["body"]))["results"]
    assert got.keys() == seen["results"].keys()
    widgets = SAVED["export"]["widgets"]
    assert by_title(widgets, got) == by_title(widgets, seen["results"])
    for w in widgets:
        if w["id"] in got and not got[w["id"]].get("error"):
            one = ok(client.post(f"/api/dashboards/{DASHBOARD}/widgets/{w['id']}/query", json=seen["body"]))
            assert (one["columns"], one["rows"]) == (got[w["id"]]["columns"], got[w["id"]]["rows"])


@pytest.mark.parametrize("way", ["clone", "import", "import of today's export"])
def test_a_copy_gives_the_same(client, way):
    if way == "clone":
        new = ok(client.post(f"/api/dashboards/{DASHBOARD}/clone?name=Copy"))
    else:
        exported = SAVED["export"] if way == "import" else ok(client.get(f"/api/dashboards/{DASHBOARD}/export"))
        new = ok(client.post("/api/dashboards/import", json={k: exported[k] for k in ("dashboard", "widgets")}))
    assert new["id"] != DASHBOARD and new["widget_count"] == len(SAVED["export"]["widgets"])
    d = ok(client.get(f"/api/dashboards/{new['id']}"))
    was = SAVED["export"]["dashboard"]
    assert {k: d[k] for k in ("filters", "settings", "layout")} == {k: was[k] for k in ("filters", "settings", "layout")}
    seen = SAVED["results"][1]
    got = ok(client.post(f"/api/dashboards/{new['id']}/query-batch", json=seen["body"]))["results"]
    assert by_title(d["widgets"], got) == by_title(SAVED["export"]["widgets"], seen["results"])


@pytest.mark.parametrize("mode", ["public", "signed_in"])
def test_it_publishes_the_same(client, mode):
    share = ok(client.post(f"/api/dashboards/{DASHBOARD}/shares", json={
        "mode": mode, **({"view_as_role": "viewer"} if mode == "public" else {})}))
    key = share.get("token") or share["id"]
    was = SAVED["published"]
    page = ok(client.get(f"/api/published/{key}"))["dashboard"]
    assert (page["arranged"], page["theme"], page["starts"]) == (True, None, {})
    assert without(page, "widgets", "arranged", "starts", "theme") == without(was["dashboard"], "widgets")
    assert [{k: w[k] for k in v} for w, v in zip(page["widgets"], was["dashboard"]["widgets"], strict=True)] == \
        was["dashboard"]["widgets"]
    got = ok(client.post(f"/api/published/{key}/query", json=was["body"]))["results"]
    assert by_title(page["widgets"], got) == by_title(page["widgets"], was["results"])


def test_the_report_reads_the_same(client, monkeypatch):
    from havn.engine import report_render, reports
    from havn.engine.governed_query import QueryIdentity
    from havn.server.deps import _get_config, _get_shared_conn

    # The words were saved from a report whose charts are tables, as they are where matplotlib is not installed.
    monkeypatch.setattr(report_render, "charts_available", lambda *a: False)
    ok(client.get("/api/dashboards"))
    conn = _get_shared_conn().cursor()
    report = {"id": "r", "name": "Weekly", "dashboard_id": DASHBOARD, "filters": {}, "parameters": {}, "formats": ["csv"]}
    data = reports.collect_report_data(conn, report, QueryIdentity("local", "admin", "report"), _get_config())
    data["generated_at"], data["freshness"] = "2025-12-31T08:00:00", {"as_of": None}
    out = reports.render_report(conn, report, data, None)
    # A filter on the page has nothing to say on paper, and was a heading with nothing under it.
    # How many characters an error of the database underlines differs from one version of it to the next.
    def said(text: str) -> list[str]:
        return re.sub(r"\^+", "^", text).split()

    assert said(out.text) == said(SAVED["report"]["text"].replace("Region filter", ""))
    assert [a[0] for a in out.attachments] == SAVED["report"]["attachments"]
    pdf = reports.render_report(conn, {**report, "formats": ["pdf"]}, data, None).attachments
    assert [a[2][:4] for a in pdf] == [b"%PDF"]

    def words(html: str) -> list[str]:
        return said(re.sub(r"<[^>]+>", " ", re.sub(r"<style.*?</style>", "", html, flags=re.S)))

    assert words(out.html) == words(re.sub(r"Region filter</div><div[^>]*>No rows", "", SAVED["report"]["html"]))

"""A dashboard with filters on masked data: what its SQL is bound to, and who may frame the page."""

from __future__ import annotations

import duckdb
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text(
        "name: test\n"
        "database:\n  path: warehouse.duckdb\n"
        "sharing:\n  embed:\n    allowed_origins:\n"
        "      - https://intranet.example.com\n"
        "      - 'https://evil.example.com; script-src *'\n",
        encoding="utf-8",
    )
    (tmp_path / "transform").mkdir()
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA landing")
    conn.execute(
        "CREATE TABLE landing.customers AS SELECT i AS id, 'user' || i || '@example.com' AS email, "
        "CASE WHEN i % 2 = 0 THEN 'north' ELSE 'south' END AS region, i * 10 AS revenue, "
        "DATE '2024-01-01' + CAST(i AS INTEGER) AS signup_date FROM range(1, 21) t(i)"
    )
    from havn.engine.database import ensure_meta_table
    from havn.engine.masking import create_policy
    from tests.people import authenticate, create_user

    tokens = {}
    for name, role in (("ada", "admin"), ("eve", "editor"), ("vic", "viewer")):
        create_user(conn, name, "pw-" + name, role)
        tokens[name] = authenticate(conn, name, "pw-" + name)
    ensure_meta_table(conn)
    create_policy(conn, schema_name="landing", table_name="customers", column_name="email",
                  method="redact", exempted_roles=["admin"])
    conn.close()
    (tmp_path / "tokens").write_text("\n".join(f"{k}={v}" for k, v in tokens.items()), encoding="utf-8")
    return tmp_path


@pytest.fixture
def client(project):
    import havn.server.app as server_app
    from havn.server.deps import clear_config_cache, reset_shared_conn
    from tests.people import forget

    reset_shared_conn()
    forget()
    clear_config_cache()
    server_app.PROJECT_DIR = project
    server_app.AUTH_ENABLED = True
    c = TestClient(server_app.app)
    yield c
    server_app.AUTH_ENABLED = False
    reset_shared_conn()


def _tokens(project):
    return dict(line.split("=", 1) for line in (project / "tokens").read_text(encoding="utf-8").splitlines())


def _h(project, who):
    return {"Authorization": f"Bearer {_tokens(project)[who]}"}


@pytest.fixture
def dashboard(client, project):
    admin = _h(project, "ada")
    d = client.post("/api/dashboards", json={"name": "Customers"}, headers=admin).json()
    did = d["id"]
    client.put(f"/api/dashboards/{did}", headers=admin, json={
        "filters": [
            {"id": "f_region", "label": "Region", "type": "dropdown", "column": "region",
             "options_sql": "SELECT DISTINCT region FROM landing.customers ORDER BY 1"},
            {"id": "f_rev", "label": "Revenue", "type": "number_range", "column": "revenue"},
            {"id": "f_signup", "label": "Signup", "type": "date_range", "column": "signup_date"},
            {"id": "f_multi", "label": "Regions", "type": "multi_select", "column": "region"},
        ],
        "settings": {"parameters": [{"name": "min_id", "label": "Min id", "type": "number", "default": 0}]},
    })
    emails = client.post(f"/api/dashboards/{did}/widgets", headers=admin, json={
        "widget_type": "table", "title": "Emails",
        "sql_query": "SELECT id, email, region, revenue FROM landing.customers WHERE id > ${min_id} ORDER BY id",
        "position": {"x": 1, "y": 1, "w": 12, "h": 6},
    }).json()["id"]
    kpi = client.post(f"/api/dashboards/{did}/widgets", headers=admin, json={
        "widget_type": "kpi", "title": "Revenue",
        "sql_query": "SELECT SUM(revenue) AS total FROM landing.customers",
        "position": {"x": 13, "y": 1, "w": 6, "h": 3},
    }).json()["id"]
    text = client.post(f"/api/dashboards/{did}/widgets", headers=admin, json={
        "widget_type": "text", "title": "Note", "sql_query": "Numbers are **gross**.",
        "position": {"x": 13, "y": 4, "w": 6, "h": 3},
    }).json()["id"]
    return {"id": did, "emails": emails, "kpi": kpi, "text": text}


def _public(client, project, dashboard, **kw):
    body = {"mode": "public", "view_as_role": "viewer", **kw}
    r = client.post(f"/api/dashboards/{dashboard['id']}/shares", json=body, headers=_h(project, "ada"))
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------------------
# Engine-level
# ---------------------------------------------------------------------------


def test_build_widget_sql_binds_everything():
    from havn.engine.dashboard_queries import build_widget_sql

    sql, params = build_widget_sql(
        "SELECT region, SUM(x) FROM t WHERE y > ${lo} GROUP BY 1",
        {"region": ["a", "b'"], "bad name": "z"},
        {"lo": "1; DROP TABLE t"},
        {"region": "multi_select"},
    )
    assert "DROP" not in sql and "b'" not in sql
    assert "$p_lo" in sql and '"region" IN ($f0_0, $f0_1)' in sql
    assert sql.index("WHERE") < sql.index("GROUP BY")
    assert params == {"p_lo": "1; DROP TABLE t", "f0_0": "a", "f0_1": "b'"}


@pytest.mark.parametrize("kind,value,found", [
    ("dropdown", "\u2205", [3]), ("multi_select", ["\u2205"], [3]), ("multi_select", ["\u2205", "north"], [1, 3]),
    ("dropdown", "north", [1]), ("multi_select", ["north", "south"], [1, 2]),
])
def test_a_list_can_be_set_to_the_rows_without_a_value(kind, value, found):
    from havn.engine.dashboards.queries import build_widget_sql
    from havn.engine.dashboards.relations import condition

    conn = duckdb.connect()
    conn.execute("CREATE TABLE t AS SELECT * FROM (VALUES (1, 'north'), (2, 'south'), (3, NULL)) v(id, region)")
    sql, params = build_widget_sql("SELECT id FROM t WHERE id > 0 OR id < 9 ORDER BY id", {"region": value}, {}, {"region": kind})
    assert [r[0] for r in conn.execute(sql, params).fetchall()] == found
    assert [r[0] for r in conn.execute(f"SELECT id FROM t WHERE {condition('region', kind, value)} ORDER BY id").fetchall()] == found


def test_embed_origins_are_sanitised():
    from havn.engine.embed import embed_snippet, frame_ancestors_policy

    assert frame_ancestors_policy(["https://a.example.com/", "javascript:alert(1)", "https://b.com 'unsafe-inline'"]) == \
        "frame-ancestors 'self' https://a.example.com"
    snippet = embed_snippet('https://h/p/abc"><script>', "T")
    assert "<script>" not in snippet and "embed=1" in snippet

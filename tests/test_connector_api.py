"""Tests for the connector API endpoints."""


import duckdb
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def project(tmp_path):
    """Create a minimal test project."""
    (tmp_path / "project.yml").write_text(
        "name: test\n"
        "database:\n"
        "  path: warehouse.duckdb\n"
        "connections: {}\n"
        "streams:\n"
        "  full-refresh:\n"
        "    description: test\n"
        "    steps:\n"
        "      - ingest: [all]\n"
    )
    (tmp_path / "transform" / "bronze").mkdir(parents=True)
    (tmp_path / "ingest").mkdir()
    (tmp_path / ".env").write_text("")

    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
    conn.close()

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


def test_list_available_connectors(client):
    """GET /api/connectors/available should return all connector types."""
    resp = client.get("/api/connectors/available")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    names = {c["name"] for c in data}
    assert "postgres" in names
    assert "csv" in names
    assert "stripe" in names
    assert "webhook" in names
    assert len(names) >= 10


def test_list_configured_empty(client):
    """GET /api/connectors should return empty list for fresh project."""
    resp = client.get("/api/connectors")
    assert resp.status_code == 200
    assert resp.json() == []


def test_test_connector_csv(client, project):
    """POST /api/connectors/test should validate CSV file exists."""
    csv_file = project / "data.csv"
    csv_file.write_text("id,name\n1,Alice\n")

    resp = client.post("/api/connectors/test", json={
        "connector_type": "csv",
        "config": {"path": str(csv_file)},
    })
    assert resp.status_code == 200
    assert resp.json()["success"] is True


def test_test_connector_csv_missing(client):
    """POST /api/connectors/test should fail for missing file."""
    resp = client.post("/api/connectors/test", json={
        "connector_type": "csv",
        "config": {"path": "/nonexistent/file.csv"},
    })
    assert resp.status_code == 200
    assert resp.json()["success"] is False


def test_test_connector_unknown_type(client):
    """POST /api/connectors/test should return 400 for unknown type."""
    resp = client.post("/api/connectors/test", json={
        "connector_type": "nonexistent",
        "config": {},
    })
    assert resp.status_code == 400


def test_discover_connector(client):
    """POST /api/connectors/discover should return resources."""
    resp = client.post("/api/connectors/discover", json={
        "connector_type": "webhook",
        "config": {"table_name": "events"},
    })
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["name"] == "events"


def test_setup_connector(client, project):
    """POST /api/connectors/setup should create a connector."""
    csv_file = project / "test.csv"
    csv_file.write_text("x,y\n1,2\n")

    resp = client.post("/api/connectors/setup", json={
        "connector_type": "csv",
        "connection_name": "test_csv",
        "config": {"path": str(csv_file)},
        "target_schema": "landing",
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert data["connection_name"] == "test_csv"

    # Verify script was created
    assert (project / "ingest" / "connector_test_csv.py").exists()

    # Verify it shows up in configured list
    resp = client.get("/api/connectors")
    assert resp.status_code == 200
    names = [c["name"] for c in resp.json()]
    assert "test_csv" in names


def test_health_is_filed_under_the_path_the_list_gives(client, project):
    """A connector that has run must not read as never synced: both answers name its script the same way."""
    (project / "test.csv").write_text("x,y\n1,2\n")
    assert client.get("/api/connectors/health").json() == []
    client.post("/api/connectors/setup", json={
        "connector_type": "csv", "connection_name": "test_csv",
        "config": {"path": str(project / "test.csv")}, "target_schema": "landing",
    })
    assert client.post("/api/connectors/sync/test_csv").status_code == 200
    listed = {c["name"]: c["script_path"] for c in client.get("/api/connectors").json()}
    health = {h["target"]: h["status"] for h in client.get("/api/connectors/health").json()}
    assert health == {listed["test_csv"]: "success"}


def test_remove_connector(client, project):
    """DELETE /api/connectors/{name} should remove a connector."""
    csv_file = project / "rm.csv"
    csv_file.write_text("a\n1\n")

    client.post("/api/connectors/setup", json={
        "connector_type": "csv",
        "connection_name": "removable",
        "config": {"path": str(csv_file)},
    })

    resp = client.delete("/api/connectors/removable")
    assert resp.status_code == 200
    assert resp.json()["status"] == "success"
    assert not (project / "ingest" / "connector_removable.py").exists()


def test_remove_nonexistent(client):
    """DELETE /api/connectors/{name} should return 404."""
    resp = client.delete("/api/connectors/nonexistent")
    assert resp.status_code == 404


def test_webhook_endpoint(client, project, monkeypatch):
    """POST /api/webhook/{name} should store data when authenticated."""
    monkeypatch.setenv("HAVN_WEBHOOK_SECRET", "test-secret-123")
    resp = client.post(
        "/api/webhook/test_events",
        json={"event": "signup", "user_id": 42},
        headers={"X-Havn-Webhook-Secret": "test-secret-123"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "received"
    assert "test_events_inbox" in data["table"]

    # Verify data was stored (use API to avoid DuckDB file lock conflicts)
    resp2 = client.post("/api/query", json={"sql": "SELECT COUNT(*) FROM landing.test_events_inbox"})
    assert resp2.status_code == 200
    assert resp2.json()["rows"][0][0] == 1


def test_webhook_rejected_without_secret(client, project):
    """POST /api/webhook/{name} must require auth when no env var set."""
    resp = client.post(
        "/api/webhook/test_events",
        json={"event": "signup"},
    )
    assert resp.status_code == 401


def test_webhook_rejected_wrong_secret(client, project, monkeypatch):
    """Wrong secret should be rejected."""
    monkeypatch.setenv("HAVN_WEBHOOK_SECRET", "real-secret")
    resp = client.post(
        "/api/webhook/test_events",
        json={"event": "signup"},
        headers={"X-Havn-Webhook-Secret": "wrong-secret"},
    )
    assert resp.status_code == 401


def test_webhook_open_mode(client, project, monkeypatch):
    """HAVN_WEBHOOK_OPEN=true allows unauthenticated webhooks (dev only)."""
    monkeypatch.setenv("HAVN_WEBHOOK_OPEN", "true")
    monkeypatch.delenv("HAVN_WEBHOOK_SECRET", raising=False)
    resp = client.post(
        "/api/webhook/open_test",
        json={"event": "ping"},
    )
    assert resp.status_code == 200


def test_regenerate_connector(client, project):
    """POST /api/connectors/regenerate/{name} should rewrite the ingest script."""
    csv_file = project / "regen.csv"
    csv_file.write_text("a,b\n1,2\n")

    # Set up a connector first
    client.post("/api/connectors/setup", json={
        "connector_type": "csv",
        "connection_name": "regen_api",
        "config": {"path": str(csv_file)},
        "target_schema": "landing",
    })

    script_path = project / "ingest" / "connector_regen_api.py"
    assert script_path.exists()

    # Regenerate
    resp = client.post("/api/connectors/regenerate/regen_api", json={})
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    assert data["connector_type"] == "csv"
    assert script_path.exists()


def test_regenerate_nonexistent(client):
    """POST /api/connectors/regenerate/{name} should return 400 for unknown."""
    resp = client.post("/api/connectors/regenerate/nonexistent", json={})
    assert resp.status_code == 400


def test_webhook_rejects_bad_name(client):
    """POST /api/webhook/{name} should reject names with injection attempts."""
    resp = client.post(
        "/api/webhook/; DROP TABLE--",
        json={"event": "test"},
    )
    assert resp.status_code == 400


# --- Secrets in the list ---


def _builtin_connectors():
    from havn.engine.connector import CONNECTORS, _ensure_connectors_loaded

    _ensure_connectors_loaded()
    return sorted((n, c) for n, c in CONNECTORS.items() if c.__module__.startswith("havn.connectors."))


def test_no_builtin_connector_returns_a_secret(client, project):
    """Every parameter a connector calls secret, given as clear text and through .env."""
    import yaml

    connectors = _builtin_connectors()
    assert len(connectors) >= 17
    config = yaml.safe_load((project / "project.yml").read_text())
    config["connections"], env = {}, []
    for name, cls in connectors:
        for how in ("clear", "env"):
            params = {"type": name}
            for p in cls.params:
                value = f"LEAK-{how}-{name}-{p.name}" if p.secret else f"plain-{p.name}"
                if p.secret and how == "env":
                    var = f"LEAK_{name}_{p.name}".upper().replace("-", "_")
                    env.append(f"{var}={value}")
                    value = "${" + var + "}"
                params[p.name] = value
            config["connections"][f"{name}_{how}".replace("-", "_")] = params
    (project / "project.yml").write_text(yaml.safe_dump(config))
    (project / ".env").write_text("\n".join(env) + "\n")

    resp = client.get("/api/connectors")
    assert resp.status_code == 200
    assert "LEAK" not in resp.text
    listed = {c["name"]: c["params"] for c in resp.json()}
    assert len(listed) == 2 * len(connectors)
    for name, cls in connectors:
        params = listed[f"{name}_clear".replace("-", "_")]
        for p in cls.params:
            if p.secret:
                assert params[p.name] == "***", (name, p.name)
            elif p.name != "headers":
                assert params[p.name] == f"plain-{p.name}", (name, p.name)


def test_undeclared_secrets_are_masked(client, project):
    import yaml

    leaks = {
        "api_token": "LEAK1", "clientSecret": "LEAK2", "private_key": "LEAK3", "PASSWORD": "LEAK4",
        "bearer": "LEAK5", "sas_token": "LEAK6", "account_key": 12345678, "ssl": {"key_password": "LEAK7"},
        "url": "https://user:LEAK8@example.com/v1?api_key=LEAK9&page=1",
        "dsn": "Server=db;User Id=app;Password=LEAK10;", "git": "https://LEAK11@example.com/x",
        "odd": "postgres://app:LEAK/12@db/crm", "headers": {"X-Custom": "LEAK13", "Accept": "text/csv"},
        "extra": '{"token": "LEAK14", "page": 2}', "replicas": [{"password": "LEAK15", "host": "r1"}],
    }
    plain = {"host": "db.example.com", "port": 5432, "primary_key": "id", "author": "kari", "password": ""}
    config = yaml.safe_load((project / "project.yml").read_text())
    config["connections"] = {
        "of_no_known_type": {"type": "something_else", **leaks, **plain},
        "rest": {"type": "rest_api", "url": "https://x.example.com", "pagination_key": "next",
                 "headers": '{"X-Api-Key": "LEAK16"}'},
    }
    (project / "project.yml").write_text(yaml.safe_dump(config))
    resp = client.get("/api/connectors")
    assert "LEAK" not in resp.text and "12345678" not in resp.text
    listed = {c["name"]: c["params"] for c in resp.json()}
    params = listed["of_no_known_type"]
    assert {k: params[k] for k in plain} == plain
    assert params["url"] == "https://user:***@example.com/v1?api_key=***&page=1"
    assert params["dsn"] == "Server=db;User Id=app;Password=***;"
    assert params["headers"] == {"X-Custom": "***", "Accept": "text/csv"}
    assert params["replicas"] == [{"password": "***", "host": "r1"}]
    assert listed["rest"]["pagination_key"] == "next"

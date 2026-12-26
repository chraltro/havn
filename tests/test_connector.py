"""Tests for the data connector framework."""

from __future__ import annotations

from pathlib import Path

import duckdb
import yaml

# Register all connectors
import havn.connectors  # noqa: F401
import pytest

from havn.engine.connector import (
    BaseConnector,
    DiscoveredResource,
    ParamSpec,
    get_connector,
    list_configured_connectors,
    list_connectors,
    regenerate_connector,
    register_connector,
    remove_connector,
    setup_connector,
    validate_identifier,
)


# ---------------------------------------------------------------------------
# Identifier validation tests
# ---------------------------------------------------------------------------


def test_validate_identifier_valid():
    """Valid SQL identifiers should pass."""
    assert validate_identifier("landing") == "landing"
    assert validate_identifier("my_table") == "my_table"
    assert validate_identifier("_private") == "_private"
    assert validate_identifier("Table123") == "Table123"


def test_validate_identifier_invalid():
    """SQL injection attempts should be rejected."""
    with pytest.raises(ValueError):
        validate_identifier("")
    with pytest.raises(ValueError):
        validate_identifier("bobby; DROP TABLE--")
    with pytest.raises(ValueError):
        validate_identifier("table name")
    with pytest.raises(ValueError):
        validate_identifier("123starts_with_digit")
    with pytest.raises(ValueError):
        validate_identifier("table'name")


def test_setup_rejects_bad_table_names(tmp_path):
    """setup_connector should sanitize table names with unsafe characters."""
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    (project_dir / "ingest").mkdir()
    (project_dir / "project.yml").write_text("name: test\ndatabase:\n  path: w.duckdb\nconnections: {}\n")
    (project_dir / ".env").write_text("")

    result = setup_connector(
        project_dir=project_dir,
        connector_type="webhook",
        connection_name="test",
        config={"table_name": "events"},
        tables=["valid_table", "bad;table--"],
        target_schema="landing",
    )
    # Tables get sanitized: "bad;table--" -> "bad_table"
    assert result["status"] == "success"
    assert "bad_table" in result["tables"]
    assert "valid_table" in result["tables"]


def test_setup_rejects_bad_schema(tmp_path):
    """setup_connector should reject schemas with injection attempts."""
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    (project_dir / "ingest").mkdir()
    (project_dir / "project.yml").write_text("name: test\ndatabase:\n  path: w.duckdb\nconnections: {}\n")
    (project_dir / ".env").write_text("")

    result = setup_connector(
        project_dir=project_dir,
        connector_type="webhook",
        connection_name="test",
        config={"table_name": "events"},
        target_schema="landing; DROP TABLE--",
    )
    assert result["status"] == "error"
    assert "Invalid" in result["error"]


# ---------------------------------------------------------------------------
# Registry tests
# ---------------------------------------------------------------------------


def test_list_connectors():
    """All 11 built-in connectors should be registered."""
    available = list_connectors()
    names = {c["name"] for c in available}
    assert "postgres" in names
    assert "mysql" in names
    assert "rest_api" in names
    assert "google_sheets" in names
    assert "csv" in names
    assert "s3_gcs" in names
    assert "stripe" in names
    assert "hubspot" in names
    assert "shopify" in names
    assert "webhook" in names
    assert "databricks" in names
    assert len(names) >= 11


def test_get_connector():
    """get_connector should return an instance of the right connector."""
    connector = get_connector("postgres")
    assert connector.name == "postgres"
    assert connector.display_name == "PostgreSQL"
    assert isinstance(connector.params, list)
    assert len(connector.params) > 0


def test_get_unknown_connector():
    """get_connector should raise ValueError for unknown types."""
    try:
        get_connector("nonexistent_db")
        assert False, "Should have raised ValueError"
    except ValueError as e:
        assert "nonexistent_db" in str(e)


def test_register_custom_connector(monkeypatch):
    """Custom connectors can be registered with the decorator."""
    from havn.engine import connector

    monkeypatch.setattr(connector, "CONNECTORS", dict(connector.CONNECTORS))

    @register_connector
    class TestCustomConnector(BaseConnector):
        name = "_test_custom"
        display_name = "Test Custom"
        description = "A test connector"
        params = [ParamSpec("url", "Test URL")]

        def test_connection(self, config):
            return {"success": True}

        def discover(self, config):
            return [DiscoveredResource(name="test_table")]

        def generate_script(self, config, tables, target_schema="landing"):
            return '# custom script\nprint("hello")\n'

    c = get_connector("_test_custom")
    assert c.display_name == "Test Custom"
    assert c.test_connection({})["success"] is True
    assert len(c.discover({})) == 1
    script = c.generate_script({}, ["test_table"])
    assert "hello" in script


# ---------------------------------------------------------------------------
# Connector metadata tests
# ---------------------------------------------------------------------------


def test_connector_metadata():
    """Each connector should have name, display_name, description, params."""
    for info in list_connectors():
        assert info["name"], f"Missing name for connector"
        assert info["display_name"], f"Missing display_name for {info['name']}"
        assert info["description"], f"Missing description for {info['name']}"
        assert isinstance(info["params"], list)


def test_connector_params_have_specs():
    """Each connector's params should have name and description."""
    for info in list_connectors():
        for p in info["params"]:
            assert "name" in p, f"Param missing name in {info['name']}"
            assert "description" in p, f"Param missing description in {info['name']}"
            assert "required" in p
            assert "secret" in p


# ---------------------------------------------------------------------------
# CSV connector tests (can run without external services)
# ---------------------------------------------------------------------------


def test_csv_connector_test_local_file(tmp_path):
    """CSV connector should validate that a local file exists."""
    csv_file = tmp_path / "data.csv"
    csv_file.write_text("id,name\n1,Alice\n2,Bob\n")

    connector = get_connector("csv")
    result = connector.test_connection({"path": str(csv_file)})
    assert result["success"] is True


def test_csv_connector_test_missing_file():
    """CSV connector should fail for a nonexistent file."""
    connector = get_connector("csv")
    result = connector.test_connection({"path": "/nonexistent/file.csv"})
    assert result["success"] is False


def test_csv_connector_discover(tmp_path):
    """CSV connector should derive table name from filename."""
    connector = get_connector("csv")
    resources = connector.discover({"path": str(tmp_path / "my-data.csv")})
    assert len(resources) == 1
    assert resources[0].name == "my_data"


def test_csv_connector_generate_script(tmp_path):
    """CSV connector should generate a valid ingest script."""
    csv_file = tmp_path / "sales.csv"
    csv_file.write_text("id,amount\n1,100\n2,200\n")

    connector = get_connector("csv")
    script = connector.generate_script(
        {"path": str(csv_file)},
        ["sales"],
        "landing",
    )
    assert "landing" in script
    assert "sales" in script
    assert "read_csv" in script


def test_csv_connector_script_execution(tmp_path):
    """Generated CSV script should run and load data into DuckDB."""
    # Create test CSV
    csv_file = tmp_path / "test_data.csv"
    csv_file.write_text("id,name,value\n1,Alice,100\n2,Bob,200\n3,Carol,300\n")

    # Generate script
    connector = get_connector("csv")
    script = connector.generate_script(
        {"path": str(csv_file)},
        ["test_data"],
        "landing",
    )

    # Write and run the script
    script_path = tmp_path / "ingest_csv.py"
    script_path.write_text(script)

    db_path = tmp_path / "test.duckdb"
    conn = duckdb.connect(str(db_path))

    from havn.engine.runner import run_script

    result = run_script(conn, script_path, "ingest")
    assert result["status"] == "success"

    # Verify data was loaded
    rows = conn.execute("SELECT COUNT(*) FROM landing.test_data").fetchone()
    assert rows[0] == 3

    names = conn.execute(
        "SELECT name FROM landing.test_data ORDER BY id"
    ).fetchall()
    assert [r[0] for r in names] == ["Alice", "Bob", "Carol"]

    conn.close()


# ---------------------------------------------------------------------------
# REST API connector tests
# ---------------------------------------------------------------------------


def test_rest_api_connector_discover():
    """REST API connector should return configured table name."""
    connector = get_connector("rest_api")
    resources = connector.discover({"table_name": "my_api_data"})
    assert len(resources) == 1
    assert resources[0].name == "my_api_data"


@pytest.mark.parametrize("header", ["Authorization", "X-Api-Key"])
def test_a_key_does_not_follow_a_redirect_to_another_host(header):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from havn.engine.streaming import api_poll

    keys: list = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                self.send_response(302)
                self.send_header("Location", f"http://localhost:{self.server.server_port}/there")
                return self.end_headers()
            keys.append(self.headers.get(header))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'[{"id": 1}]')

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    connector = get_connector("rest_api")
    config = {"url": f"{base}/", "auth_header": "a key", "key_header": header}
    try:
        assert connector.inspect(config)["success"] and connector.test_connection(config)["success"]
        api_poll._fetch_once(config["url"], "GET", api_poll._build_headers(config), 5)
        db = duckdb.connect()
        exec(compile(connector.generate_script(config, ["t"]), "s", "exec"), {"db": db})  # noqa: S102 - the script under test
        assert db.execute("SELECT id FROM landing.t").fetchall() == [(1,)]
        assert keys == [None] * 4
        connector.inspect({**config, "url": f"{base}/there"})
        assert keys[-1] == "a key"
    finally:
        server.shutdown()
        server.server_close()


def test_rest_api_connector_generate_script():
    """REST API connector should generate a script with the URL."""
    connector = get_connector("rest_api")
    script = connector.generate_script(
        {"url": "https://api.example.com/v1/data", "table_name": "api_data"},
        ["api_data"],
        "landing",
    )
    assert "https://api.example.com/v1/data" in script
    assert "landing" in script
    assert "api_data" in script


# ---------------------------------------------------------------------------
# Google Sheets connector tests
# ---------------------------------------------------------------------------


def test_google_sheets_connector_discover():
    """Google Sheets connector should derive table name from sheet name."""
    connector = get_connector("google_sheets")
    resources = connector.discover({"spreadsheet_id": "abc123", "sheet_name": "Sales Data"})
    assert len(resources) == 1
    assert resources[0].name == "sales_data"


def test_google_sheets_connector_generate_script():
    """Google Sheets connector should embed spreadsheet_id in script."""
    connector = get_connector("google_sheets")
    script = connector.generate_script(
        {"spreadsheet_id": "abc123", "sheet_name": "Sheet1"},
        ["sheet1"],
        "landing",
    )
    assert "abc123" in script
    assert "landing" in script


# ---------------------------------------------------------------------------
# Webhook connector tests
# ---------------------------------------------------------------------------


def test_webhook_connector_test():
    """Webhook connector should validate table_name is provided."""
    connector = get_connector("webhook")
    assert connector.test_connection({"table_name": "events"})["success"] is True
    assert connector.test_connection({})["success"] is False


def test_webhook_connector_generate_script():
    """Webhook connector should generate inbox processing script."""
    connector = get_connector("webhook")
    script = connector.generate_script(
        {"table_name": "events"},
        ["events"],
        "landing",
    )
    assert "events_inbox" in script
    assert "landing" in script


# ---------------------------------------------------------------------------
# Stripe connector tests
# ---------------------------------------------------------------------------


def test_stripe_connector_discover():
    """Stripe connector should discover configured resources."""
    connector = get_connector("stripe")
    resources = connector.discover({"resources": "charges,customers"})
    names = [r.name for r in resources]
    assert "stripe_charges" in names
    assert "stripe_customers" in names
    assert len(names) == 2


def test_stripe_connector_generate_script():
    """Stripe connector script should contain pagination logic."""
    connector = get_connector("stripe")
    script = connector.generate_script(
        {"api_key": "${STRIPE_API_KEY}", "resources": "charges"},
        ["stripe_charges"],
        "landing",
    )
    assert "stripe.com" in script
    assert "has_more" in script
    assert "STRIPE_API_KEY" in script


# ---------------------------------------------------------------------------
# HubSpot connector tests
# ---------------------------------------------------------------------------


def test_hubspot_connector_discover():
    """HubSpot connector should discover configured objects."""
    connector = get_connector("hubspot")
    resources = connector.discover({"objects": "contacts,deals"})
    names = [r.name for r in resources]
    assert "hubspot_contacts" in names
    assert "hubspot_deals" in names


# ---------------------------------------------------------------------------
# Shopify connector tests
# ---------------------------------------------------------------------------


def test_shopify_connector_discover():
    """Shopify connector should discover configured resources."""
    connector = get_connector("shopify")
    resources = connector.discover({"resources": "orders,products"})
    names = [r.name for r in resources]
    assert "shopify_orders" in names
    assert "shopify_products" in names


def test_shopify_connector_generate_script():
    """Shopify connector script should use correct store URL."""
    connector = get_connector("shopify")
    script = connector.generate_script(
        {"store": "my-store", "access_token": "${SHOPIFY_TOKEN}", "resources": "orders"},
        ["shopify_orders"],
        "landing",
    )
    assert "my-store" in script
    assert "myshopify.com" in script


# ---------------------------------------------------------------------------
# Postgres connector tests
# ---------------------------------------------------------------------------


def test_postgres_connector_generate_script():
    """Postgres connector should generate DuckDB postgres extension script."""
    connector = get_connector("postgres")
    script = connector.generate_script(
        {
            "host": "db.example.com",
            "port": 5432,
            "database": "mydb",
            "user": "admin",
            "password": "${PG_PASS}",
            "schema": "public",
        },
        ["users", "orders"],
        "landing",
    )
    assert "INSTALL postgres" in script
    assert "db.example.com" in script
    assert "mydb" in script
    assert '"users"' in script
    assert '"orders"' in script


# ---------------------------------------------------------------------------
# MySQL connector tests
# ---------------------------------------------------------------------------


def test_mysql_connector_generate_script():
    """MySQL connector should generate DuckDB mysql extension script."""
    connector = get_connector("mysql")
    script = connector.generate_script(
        {
            "host": "mysql.example.com",
            "port": 3306,
            "database": "shop",
            "user": "root",
            "password": "${MYSQL_PASS}",
        },
        ["products", "categories"],
        "landing",
    )
    assert "INSTALL mysql" in script
    assert "mysql.example.com" in script
    assert '"products"' in script


# ---------------------------------------------------------------------------
# S3/GCS connector tests
# ---------------------------------------------------------------------------


def test_s3_connector_generate_script():
    """S3 connector should set up httpfs and credentials."""
    connector = get_connector("s3_gcs")
    script = connector.generate_script(
        {
            "path": "s3://my-bucket/data/*.parquet",
            "aws_access_key_id": "${AWS_KEY}",
            "aws_secret_access_key": "${AWS_SECRET}",
            "aws_region": "us-west-2",
        },
        ["data"],
        "landing",
    )
    assert "INSTALL httpfs" in script
    assert "s3://my-bucket" in script
    assert "us-west-2" in script
    assert "read_parquet" in script


# ---------------------------------------------------------------------------
# Full setup flow tests (project.yml integration)
# ---------------------------------------------------------------------------


def _scaffold_project(tmp_path: Path) -> Path:
    """Create a minimal project structure."""
    project_dir = tmp_path / "test_project"
    project_dir.mkdir()
    (project_dir / "ingest").mkdir()
    (project_dir / "transform" / "bronze").mkdir(parents=True)
    (project_dir / "project.yml").write_text(
        "name: test\ndatabase:\n  path: warehouse.duckdb\nconnections: {}\nstreams:\n  full-refresh:\n    description: test\n    steps:\n      - ingest: [all]\n"
    )
    (project_dir / ".env").write_text("")
    return project_dir


def test_setup_connector_csv(tmp_path):
    """setup_connector should create script, update project.yml, set secrets."""
    project_dir = _scaffold_project(tmp_path)

    # Create a CSV file to connect
    csv_file = project_dir / "data.csv"
    csv_file.write_text("id,name\n1,Alice\n2,Bob\n")

    result = setup_connector(
        project_dir=project_dir,
        connector_type="csv",
        connection_name="test_csv",
        config={"path": str(csv_file)},
        target_schema="landing",
    )

    assert result["status"] == "success"
    assert result["connection_name"] == "test_csv"

    # Script was created
    script_path = project_dir / "ingest" / "connector_test_csv.py"
    assert script_path.exists()
    script_content = script_path.read_text()
    assert "read_csv" in script_content

    # project.yml was updated
    yml = yaml.safe_load((project_dir / "project.yml").read_text())
    assert "test_csv" in yml["connections"]
    assert yml["connections"]["test_csv"]["type"] == "csv"
    assert "sync-test_csv" in yml["streams"]


def test_setup_connector_webhook(tmp_path):
    """setup_connector should work for webhook (no external service needed)."""
    project_dir = _scaffold_project(tmp_path)

    result = setup_connector(
        project_dir=project_dir,
        connector_type="webhook",
        connection_name="my_webhook",
        config={"table_name": "events"},
        target_schema="landing",
    )

    assert result["status"] == "success"
    script_path = project_dir / "ingest" / "connector_my_webhook.py"
    assert script_path.exists()


def test_remove_connector(tmp_path):
    """remove_connector should delete script and config."""
    project_dir = _scaffold_project(tmp_path)

    # Set up first
    csv_file = project_dir / "data.csv"
    csv_file.write_text("id\n1\n")
    setup_connector(
        project_dir=project_dir,
        connector_type="csv",
        connection_name="removable",
        config={"path": str(csv_file)},
    )

    # Verify setup worked
    assert (project_dir / "ingest" / "connector_removable.py").exists()

    # Now remove
    result = remove_connector(project_dir, "removable")
    assert result["status"] == "success"
    assert not (project_dir / "ingest" / "connector_removable.py").exists()

    yml = yaml.safe_load((project_dir / "project.yml").read_text())
    assert "removable" not in yml.get("connections", {})


def test_list_configured_connectors(tmp_path):
    """list_configured_connectors should show configured connections."""
    project_dir = _scaffold_project(tmp_path)

    csv_file = project_dir / "data.csv"
    csv_file.write_text("id\n1\n")
    setup_connector(
        project_dir=project_dir,
        connector_type="csv",
        connection_name="my_csv",
        config={"path": str(csv_file)},
    )

    connectors = list_configured_connectors(project_dir)
    assert len(connectors) >= 1
    names = [c["name"] for c in connectors]
    assert "my_csv" in names
    csv_entry = next(c for c in connectors if c["name"] == "my_csv")
    assert csv_entry["type"] == "csv"
    assert csv_entry["has_script"] is True


def test_setup_connector_with_secrets(tmp_path):
    """setup_connector should store secret params in .env.

    Uses webhook connector (no external service needed) with a secret param.
    """
    project_dir = _scaffold_project(tmp_path)

    result = setup_connector(
        project_dir=project_dir,
        connector_type="webhook",
        connection_name="secure_hook",
        config={"table_name": "events", "secret": "my_secret_value"},
        target_schema="landing",
    )

    assert result["status"] == "success"

    # Check .env has the secret
    env_content = (project_dir / ".env").read_text()
    assert "SECURE_HOOK_SECRET" in env_content
    assert "my_secret_value" in env_content

    # project.yml should reference the env var, not the raw secret
    yml = yaml.safe_load((project_dir / "project.yml").read_text())
    hook_conn = yml["connections"]["secure_hook"]
    assert "${SECURE_HOOK_SECRET}" in str(hook_conn.get("secret", ""))


# ---------------------------------------------------------------------------
# Generated script execution test (end-to-end with DuckDB)
# ---------------------------------------------------------------------------


def test_full_csv_pipeline(tmp_path):
    """Full end-to-end: setup CSV connector, run script, verify data."""
    project_dir = _scaffold_project(tmp_path)

    # Create test data
    csv_file = project_dir / "customers.csv"
    csv_file.write_text(
        "customer_id,name,email,amount\n"
        "1,Alice,alice@example.com,150.00\n"
        "2,Bob,bob@example.com,200.50\n"
        "3,Carol,carol@example.com,75.25\n"
    )

    # Setup connector
    result = setup_connector(
        project_dir=project_dir,
        connector_type="csv",
        connection_name="customers",
        config={"path": str(csv_file)},
        tables=["customers"],
        target_schema="landing",
    )
    assert result["status"] == "success"

    # Run the generated ingest script
    script_path = project_dir / "ingest" / "connector_customers.py"
    db_path = project_dir / "warehouse.duckdb"
    conn = duckdb.connect(str(db_path))

    from havn.engine.runner import run_script

    run_result = run_script(conn, script_path, "ingest")
    assert run_result["status"] == "success"

    # Verify data
    count = conn.execute("SELECT COUNT(*) FROM landing.customers").fetchone()[0]
    assert count == 3

    total = conn.execute("SELECT SUM(amount) FROM landing.customers").fetchone()[0]
    assert abs(total - 425.75) < 0.01

    conn.close()


# ---------------------------------------------------------------------------
# Regeneration tests
# ---------------------------------------------------------------------------


def test_regenerate_connector(tmp_path):
    """regenerate_connector should rewrite the ingest script."""
    project_dir = _scaffold_project(tmp_path)

    # Create a CSV file and set up the connector
    csv_file = project_dir / "data.csv"
    csv_file.write_text("id,name\n1,Alice\n")

    result = setup_connector(
        project_dir=project_dir,
        connector_type="csv",
        connection_name="regen_test",
        config={"path": str(csv_file)},
        target_schema="landing",
    )
    assert result["status"] == "success"

    script_path = project_dir / "ingest" / "connector_regen_test.py"
    original_mtime = script_path.stat().st_mtime

    # Regenerate
    import time
    time.sleep(0.05)  # ensure mtime differs
    regen_result = regenerate_connector(project_dir, "regen_test")
    assert regen_result["status"] == "success"
    assert regen_result["connector_type"] == "csv"
    assert script_path.exists()

    # Script was rewritten (mtime changed)
    new_mtime = script_path.stat().st_mtime
    assert new_mtime > original_mtime


def test_regenerate_nonexistent_connector(tmp_path):
    """regenerate_connector should return error for unknown connection."""
    project_dir = _scaffold_project(tmp_path)

    result = regenerate_connector(project_dir, "nonexistent")
    assert result["status"] == "error"
    assert "not found" in result["error"]


def test_regenerate_preserves_config(tmp_path):
    """regenerate_connector should use config from project.yml."""
    project_dir = _scaffold_project(tmp_path)

    csv_file = project_dir / "data.csv"
    csv_file.write_text("x,y\n1,2\n")

    setup_connector(
        project_dir=project_dir,
        connector_type="csv",
        connection_name="cfg_test",
        config={"path": str(csv_file)},
        target_schema="landing",
    )

    # Regenerate
    regen_result = regenerate_connector(project_dir, "cfg_test")
    assert regen_result["status"] == "success"

    # Script should still reference the CSV path (backslashes are escaped in the script)
    script_content = (project_dir / "ingest" / "connector_cfg_test.py").read_text()
    escaped_path = str(csv_file).replace("\\", "\\\\")
    assert escaped_path in script_content


# ---------------------------------------------------------------------------
# Hardening tests: retry logic, per-table error handling, incremental sync
# ---------------------------------------------------------------------------


class TestPostgresHardening:
    """Test PostgreSQL connector hardening features."""

    def test_generated_script_has_retry(self):
        """Generated script should include _attach_with_retry."""
        connector = get_connector("postgres")
        script = connector.generate_script(
            {"host": "db.example.com", "database": "mydb", "user": "admin",
             "password": "${PG_PASS}", "schema": "public"},
            ["users", "orders"],
            "landing",
        )
        assert "_attach_with_retry" in script
        assert "max_retries" in script
        assert "time.sleep" in script

    def test_generated_script_has_error_handling(self):
        """Generated script should handle per-table errors."""
        connector = get_connector("postgres")
        script = connector.generate_script(
            {"host": "db.example.com", "database": "mydb", "user": "admin",
             "password": "${PG_PASS}", "schema": "public"},
            ["users", "orders"],
            "landing",
        )
        assert "errors = []" in script
        assert "errors.append" in script
        assert "ERROR syncing" in script

    def test_generated_script_incremental(self):
        """With cdc_column, script should use high-watermark sync."""
        connector = get_connector("postgres")
        script = connector.generate_script(
            {"host": "db.example.com", "database": "mydb", "user": "admin",
             "password": "${PG_PASS}", "schema": "public",
             "cdc_column": "updated_at"},
            ["users"],
            "landing",
        )
        assert "Incremental sync" in script
        assert "get_watermark" in script
        assert "update_watermark" in script
        assert "updated_at" in script

    def test_incremental_rejects_bad_cdc_column(self):
        """cdc_column with injection characters should be rejected."""
        connector = get_connector("postgres")
        with pytest.raises(ValueError, match="Invalid"):
            connector.generate_script(
                {"host": "h", "database": "d", "user": "u", "password": "p",
                 "schema": "public", "cdc_column": "col; DROP TABLE--"},
                ["users"],
                "landing",
            )

    def test_cdc_column_param_exists(self):
        """Postgres connector should have cdc_column param."""
        connector = get_connector("postgres")
        param_names = [p.name for p in connector.params]
        assert "cdc_column" in param_names


class TestMySQLHardening:
    """Test MySQL connector hardening features."""

    def test_generated_script_has_retry(self):
        """Generated script should include _attach_with_retry."""
        connector = get_connector("mysql")
        script = connector.generate_script(
            {"host": "db.example.com", "database": "shop", "user": "root",
             "password": "${MYSQL_PASS}"},
            ["products"],
            "landing",
        )
        assert "_attach_with_retry" in script
        assert "max_retries" in script

    def test_generated_script_has_error_handling(self):
        """Generated script should handle per-table errors."""
        connector = get_connector("mysql")
        script = connector.generate_script(
            {"host": "db.example.com", "database": "shop", "user": "root",
             "password": "${MYSQL_PASS}"},
            ["products", "categories"],
            "landing",
        )
        assert "errors = []" in script
        assert "errors.append" in script

    def test_generated_script_incremental(self):
        """With cdc_column, script should use high-watermark sync."""
        connector = get_connector("mysql")
        script = connector.generate_script(
            {"host": "db.example.com", "database": "shop", "user": "root",
             "password": "${MYSQL_PASS}", "cdc_column": "modified_at"},
            ["products"],
            "landing",
        )
        assert "Incremental sync" in script
        assert "get_watermark" in script
        assert "modified_at" in script

    def test_cdc_column_param_exists(self):
        """MySQL connector should have cdc_column param."""
        connector = get_connector("mysql")
        param_names = [p.name for p in connector.params]
        assert "cdc_column" in param_names


class TestRESTAPIHardening:
    """Test REST API connector hardening features."""

    def test_generated_script_has_retry(self):
        """Generated script should include _fetch_with_retry."""
        connector = get_connector("rest_api")
        script = connector.generate_script(
            {"url": "https://api.example.com/data", "table_name": "data"},
            ["data"],
            "landing",
        )
        assert "_fetch_with_retry" in script
        assert "max_retries" in script
        assert "429" in script  # rate limit handling
        assert "500" in script or "5xx" in script or ">= 500" in script

    def test_generated_script_retries_network_errors(self):
        """Generated script should retry on OSError / TimeoutError."""
        connector = get_connector("rest_api")
        script = connector.generate_script(
            {"url": "https://api.example.com/data", "table_name": "data"},
            ["data"],
            "landing",
        )
        assert "OSError" in script or "TimeoutError" in script
        assert "Network error" in script

    def test_generated_script_incremental_since(self):
        """With since_param, script should track watermark for incremental."""
        connector = get_connector("rest_api")
        script = connector.generate_script(
            {"url": "https://api.example.com/data", "table_name": "data",
             "since_param": "updated_after"},
            ["data"],
            "landing",
        )
        assert "updated_after" in script
        assert "get_watermark" in script
        assert "update_watermark" in script
        assert "Incremental fetch" in script

    def test_generated_script_pagination_uses_retry(self):
        """Paginated scripts should use _fetch_with_retry for page requests."""
        connector = get_connector("rest_api")
        script = connector.generate_script(
            {"url": "https://api.example.com/data", "table_name": "data",
             "pagination_key": "next"},
            ["data"],
            "landing",
        )
        assert "Pagination support" in script
        assert "_fetch_with_retry" in script

    def test_since_param_exists(self):
        """REST API connector should have since_param."""
        connector = get_connector("rest_api")
        param_names = [p.name for p in connector.params]
        assert "since_param" in param_names

    def test_response_format_param_exists(self):
        """REST API connector should have response_format param."""
        connector = get_connector("rest_api")
        param_names = [p.name for p in connector.params]
        assert "response_format" in param_names

    def test_generated_script_parquet_format(self):
        """With response_format=parquet, script should use read_parquet."""
        connector = get_connector("rest_api")
        script = connector.generate_script(
            {"url": "https://api.example.com/data.parquet", "table_name": "data",
             "response_format": "parquet"},
            ["data"],
            "landing",
        )
        assert "read_parquet" in script
        assert "_download_with_retry" in script
        assert "PARQUET" in script
        assert ".parquet" in script
        # Should NOT contain JSON-specific logic
        assert "json_path" not in script
        assert "_extract" not in script

    def test_generated_script_csv_format(self):
        """With response_format=csv, script should use read_csv."""
        connector = get_connector("rest_api")
        script = connector.generate_script(
            {"url": "https://api.example.com/export.csv", "table_name": "export",
             "response_format": "csv"},
            ["export"],
            "landing",
        )
        assert "read_csv" in script
        assert "_download_with_retry" in script
        assert "CSV" in script
        assert ".csv" in script

    def test_generated_script_json_format_default(self):
        """Default (json) format should still use read_json and _extract."""
        connector = get_connector("rest_api")
        script = connector.generate_script(
            {"url": "https://api.example.com/data", "table_name": "data"},
            ["data"],
            "landing",
        )
        assert "read_json" in script
        assert "_fetch_with_retry" in script
        assert "_extract" in script

    def test_binary_format_has_retry(self):
        """Binary format scripts should include retry logic."""
        connector = get_connector("rest_api")
        script = connector.generate_script(
            {"url": "https://api.example.com/data.parquet", "table_name": "data",
             "response_format": "parquet"},
            ["data"],
            "landing",
        )
        assert "max_retries" in script
        assert "429" in script
        assert "OSError" in script or "TimeoutError" in script


# ---------------------------------------------------------------------------
# Databricks connector tests
# ---------------------------------------------------------------------------


def test_databricks_connector_exists():
    """Databricks connector should be registered."""
    connector = get_connector("databricks")
    assert connector.name == "databricks"
    assert connector.display_name == "Databricks"


def test_databricks_connector_params():
    """Databricks connector should have expected params."""
    connector = get_connector("databricks")
    param_names = [p.name for p in connector.params]
    assert "host" in param_names
    assert "http_path" in param_names
    assert "access_token" in param_names
    assert "catalog" in param_names
    assert "schema" in param_names
    assert "cdc_column" in param_names


def test_databricks_connector_test_missing_params():
    """Databricks test_connection should fail with missing params."""
    connector = get_connector("databricks")
    result = connector.test_connection({})
    assert result["success"] is False
    assert "required" in result["error"]


def test_databricks_connector_generate_script():
    """Databricks connector should generate a valid ingest script."""
    connector = get_connector("databricks")
    script = connector.generate_script(
        {
            "host": "adb-123.4.azuredatabricks.net",
            "http_path": "/sql/1.0/warehouses/abc123",
            "access_token": "${DATABRICKS_TOKEN}",
            "catalog": "main",
            "schema": "analytics",
        },
        ["customers", "orders"],
        "landing",
    )
    assert "adb-123.4.azuredatabricks.net" in script
    assert "/sql/1.0/warehouses/abc123" in script
    assert "DATABRICKS_TOKEN" in script
    assert '"customers"' in script
    assert '"orders"' in script
    assert "main" in script
    assert "analytics" in script
    assert "_connect_with_retry" in script
    assert "arrow" in script.lower()


def test_databricks_connector_generate_script_incremental():
    """With cdc_column, Databricks script should use high-watermark sync."""
    connector = get_connector("databricks")
    script = connector.generate_script(
        {
            "host": "adb-123.4.azuredatabricks.net",
            "http_path": "/sql/1.0/warehouses/abc123",
            "access_token": "${DATABRICKS_TOKEN}",
            "catalog": "main",
            "schema": "analytics",
            "cdc_column": "updated_at",
        },
        ["customers"],
        "landing",
    )
    assert "Incremental sync" in script
    assert "get_watermark" in script
    assert "update_watermark" in script
    assert "updated_at" in script


def test_databricks_connector_generate_script_has_retry():
    """Generated Databricks script should include retry logic."""
    connector = get_connector("databricks")
    script = connector.generate_script(
        {
            "host": "adb-123.4.azuredatabricks.net",
            "http_path": "/sql/1.0/warehouses/abc123",
            "access_token": "${DATABRICKS_TOKEN}",
        },
        ["data"],
        "landing",
    )
    assert "_connect_with_retry" in script
    assert "max_retries" in script
    assert "time.sleep" in script


def test_databricks_connector_generate_script_has_error_handling():
    """Generated Databricks script should handle per-table errors."""
    connector = get_connector("databricks")
    script = connector.generate_script(
        {
            "host": "adb-123.4.azuredatabricks.net",
            "http_path": "/sql/1.0/warehouses/abc123",
            "access_token": "${DATABRICKS_TOKEN}",
        },
        ["users", "orders"],
        "landing",
    )
    assert "errors = []" in script
    assert "errors.append" in script
    assert "ERROR syncing" in script


def test_databricks_connector_rejects_bad_cdc_column():
    """cdc_column with injection characters should be rejected."""
    connector = get_connector("databricks")
    with pytest.raises(ValueError, match="Invalid"):
        connector.generate_script(
            {
                "host": "h",
                "http_path": "/p",
                "access_token": "t",
                "cdc_column": "col; DROP TABLE--",
            },
            ["users"],
            "landing",
        )


def test_an_outside_connector_does_not_hide_the_built_in_ones():
    """The built-ins loaded only into an empty registry, so registering one first left just that one."""
    import subprocess
    import sys

    code = """
from havn.engine.connector import BaseConnector, get_connector, list_connectors, register_connector

class Mine(BaseConnector):
    name, display_name, description = "mine", "Mine", ""
    test_connection = discover = generate_script = lambda self, *a, **k: None

class MyCsv(Mine):
    name = "csv"

register_connector(Mine)
register_connector(MyCsv)
names = {c["name"] for c in list_connectors()}
assert {"mine", "csv", "postgres", "shopify", "tripletex"} <= names, names
assert type(get_connector("csv")) is MyCsv
assert get_connector("postgres").name == "postgres"
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr

"""``policies.deny``: which mentions count, and what `havn validate` says about dead entries."""

from __future__ import annotations

import duckdb
import pytest
from typer.testing import CliRunner

from havn.cli import app
from havn.config import DenyRule, load_project
from havn.engine.sql_analysis import parse_sql
from havn.engine.transform.deny import violated_rules

runner = CliRunner()


class _Model:
    schema = "gold"

    def __init__(self, sql):
        self.ast = parse_sql(sql)
        assert self.ast is not None, sql


def _broken(sql, column="silver.customers.national_id"):
    return bool(violated_rules(_Model(sql), [DenyRule(column=column, forbid_in_schemas=["gold"])]))


@pytest.mark.parametrize("sql", [
    "SELECT national_id FROM silver.customers",
    "SELECT c.national_id FROM silver.customers c JOIN silver.staff s ON s.id = c.id",
    "SELECT customers.national_id FROM silver.customers",
    "SELECT silver.customers.national_id FROM silver.customers",
    "SELECT id FROM silver.customers WHERE national_id IS NOT NULL",
    'SELECT "National_ID" FROM Silver.Customers',
    "FROM silver.customers SELECT md5(national_id) AS h",
    # Either table can have it: the denied one is assumed.
    "SELECT national_id FROM silver.customers JOIN silver.staff USING (id)",
    # Passed on by a star.
    "WITH c AS (SELECT * FROM silver.customers) SELECT national_id FROM c",
    "WITH c AS (SELECT * FROM silver.customers), d AS (SELECT * FROM c) SELECT d.national_id FROM d, silver.staff s",
    "SELECT national_id FROM (SELECT x.* FROM silver.customers x)",
    "SELECT q.national_id FROM (SELECT * FROM silver.customers) q",
    # The same alias in two scopes.
    "WITH a AS (SELECT c.national_id AS n FROM silver.customers c) SELECT c.id, a.n FROM silver.cities c, a",
    # Correlated.
    "SELECT id FROM silver.customers c WHERE EXISTS (SELECT 1 FROM silver.staff s WHERE s.id = c.national_id)",
    "SELECT id FROM silver.customers WHERE EXISTS (SELECT 1 FROM silver.staff s WHERE s.x = national_id)",
    "SELECT c.id, l.n FROM silver.customers c, LATERAL (SELECT c.national_id AS n) l",
    "PIVOT silver.customers ON national_id USING count(*)",
    "SELECT 1 AS a UNION ALL SELECT national_id FROM silver.customers",
])
def test_uses_the_column_of_the_table(sql):
    assert _broken(sql)
    assert _broken(sql, "customers.national_id")
    assert _broken(sql, "national_id")


@pytest.mark.parametrize("sql", [
    "SELECT national_id FROM silver.staff",
    "SELECT s.national_id FROM silver.customers c JOIN silver.staff s ON s.id = c.id",
    "WITH s AS (SELECT national_id, id FROM silver.staff) "
    "SELECT s.national_id FROM s JOIN silver.customers c ON s.id = c.id",
    "SELECT s.national_id FROM (SELECT * FROM silver.staff) s JOIN silver.customers c ON s.id = c.id",
    "SELECT c.id, s.national_id FROM silver.customers c JOIN (SELECT id, national_id FROM silver.staff) s USING (id)",
])
def test_the_same_column_of_another_table_is_allowed(sql):
    assert not _broken(sql)
    assert not _broken(sql, "customers.national_id")
    assert _broken(sql, "national_id")


@pytest.mark.parametrize("sql", [
    "SELECT id FROM silver.customers",
    "SELECT * EXCLUDE (national_id) FROM silver.customers",
])
def test_not_used_at_all(sql):
    assert not _broken(sql)
    assert not _broken(sql, "national_id")


def test_a_table_name_alone_covers_every_schema_and_a_schema_only_its_own():
    sql = "SELECT national_id FROM bronze.customers"
    assert _broken(sql, "customers.national_id")
    assert not _broken(sql, "silver.customers.national_id")


# --- In a project ---


def _project(tmp_path, deny: str, gold: str = "SELECT id FROM silver.customers"):
    (tmp_path / "project.yml").write_text(
        f"name: t\ndatabase:\n  path: warehouse.duckdb\npolicies:\n  deny:\n{deny}")
    for schema in ("silver", "gold"):
        (tmp_path / "transform" / schema).mkdir(parents=True)
    (tmp_path / "transform" / "silver" / "customers.sql").write_text(
        "@config materialized=table\nSELECT * FROM landing.customers\n")
    (tmp_path / "transform" / "silver" / "staff.sql").write_text(
        "@config materialized=table\nSELECT 1 AS id, 's' AS national_id\n")
    (tmp_path / "transform" / "gold" / "people.sql").write_text(f"@config materialized=table\n{gold}\n")
    conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    conn.execute("CREATE SCHEMA landing; CREATE TABLE landing.customers AS SELECT 1 AS id, 'x' AS national_id")
    conn.close()
    return tmp_path


RULE = "    - column: silver.customers.national_id\n      forbid_in_schemas: [gold]\n      reason: stays in silver\n"


def _run(command, project):
    result = runner.invoke(app, [command, "--project", str(project)], env={"COLUMNS": "400"})
    return result.exit_code, " ".join(result.output.split())


def _tables(project):
    conn = duckdb.connect(str(project / "warehouse.duckdb"), read_only=True)
    try:
        return {r[0] for r in conn.execute(
            "SELECT table_schema || '.' || table_name FROM information_schema.tables").fetchall()}
    finally:
        conn.close()


def test_a_model_that_uses_the_column_is_not_built(tmp_path):
    project = _project(tmp_path, RULE, "SELECT id, national_id FROM silver.customers")
    code, out = _run("transform", project)
    assert "stays in silver" in out
    assert "gold.people" not in _tables(project) and "silver.customers" in _tables(project)
    code, out = _run("check", project)
    assert code == 1 and "silver.customers.national_id" in out


def test_a_model_that_uses_the_same_name_from_another_table_is_built(tmp_path):
    project = _project(tmp_path, RULE, "SELECT id, national_id FROM silver.staff")
    code, out = _run("transform", project)
    assert code == 0, out
    assert "gold.people" in _tables(project)
    assert _run("check", project)[0] == 0


@pytest.mark.parametrize("deny, expected", [
    (RULE, None),
    ("    - column: national_id\n      forbid_in_schemas: gold\n", None),
    # Never built, but its SELECT * may have it.
    ("    - column: customers.national_id\n      forbid_in_schemas: [gold]\n", None),
    ("    - column: natoinal_id\n      forbid_in_schemas: [gold]\n", "'natoinal_id' matches no column"),
    ("    - column: silver.customer.national_id\n      forbid_in_schemas: [gold]\n",
     "there is no table 'silver.customer'"),
    ("    - column: silver.staff.ssn\n      forbid_in_schemas: [gold]\n", "'silver.staff' has no column 'ssn'"),
    ("    - column: landing.customers.ssn\n      forbid_in_schemas: [gold]\n",
     "'landing.customers' has no column 'ssn'"),
    ("    - column: national_id\n      forbid_in_schemas: [glod]\n", "forbidden in glod, and there is no such schema"),
    ("    - column: national_id\n", "has no forbid_in_schemas"),
    ("    - national_id\n", "has no forbid_in_schemas"),
    ("    - reason: x\n      forbid_in_schemas: [gold]\n", "an entry has no column"),
])
def test_validate_warns_about_an_entry_that_matches_nothing(tmp_path, deny, expected):
    project = _project(tmp_path, deny)
    code, out = _run("validate", project)
    assert code == 0, out
    assert ("policies.deny" in out) == (expected is not None), out
    if expected:
        assert expected in out


def test_a_single_schema_may_be_written_without_brackets(tmp_path):
    project = _project(tmp_path, "    - column: national_id\n      forbid_in_schemas: gold\n",
                       "SELECT national_id FROM silver.customers")
    assert load_project(project).policies.deny[0].forbid_in_schemas == ["gold"]
    _run("transform", project)
    assert "gold.people" not in _tables(project)


def test_the_check_endpoint_reports_a_violation(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    import havn.server.app as server_app
    from havn.server import deps

    project = _project(tmp_path, RULE, "SELECT id, national_id FROM silver.customers")
    monkeypatch.setattr(server_app, "PROJECT_DIR", project)
    monkeypatch.setattr(server_app, "AUTH_ENABLED", False)
    deps.reset_shared_conn()
    deps._clear_config_cache()
    try:
        body = TestClient(server_app.app).post("/api/check").json()
    finally:
        deps.reset_shared_conn()
        deps._clear_config_cache()
    [error] = [e for e in body["errors"] if "Policy violation" in e["message"]]
    assert error["model"] == "gold.people" and error["severity"] == "error"
    assert "stays in silver" in error["message"] and body["passed"] is False

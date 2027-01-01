"""One connection for a folder or a pattern, the columns before loading, and types somebody chose."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.connector import discover_connector, edit_connector, preview_connector, setup_connector, tables_in
from havn.engine.runner import run_script


@pytest.fixture
def project(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    pay = tmp_path / "data" / "payroll"
    pay.mkdir(parents=True)
    (pay / "employees.csv").write_text("employee_id,zip\n1,1150\n2,2250\n")
    (pay / "payslips.csv").write_text("employee_id,pay_month\n1,2025-01-01\n")
    (pay / "notes.md").write_text("not data")
    return tmp_path


def load(project, name="payroll"):
    with duckdb.connect(str(project / "w.duckdb")) as conn:
        got = run_script(conn, project / "ingest" / f"connector_{name}.py", "ingest")
        assert got["status"] == "success", got
        return got["log_output"], {
            f"{s}.{t}": conn.execute(f"SELECT * FROM {s}.{t} ORDER BY 1").fetchall() for s, t in conn.execute(
                "SELECT table_schema, table_name FROM information_schema.tables WHERE table_schema = 'landing'").fetchall()}


@pytest.mark.parametrize("path", ["data/payroll", "data/payroll/", "data/payroll/*.csv"])
def test_a_folder_or_a_pattern_is_one_source_with_a_table_for_each_file(project, path):
    found = discover_connector("csv", {"path": path}, project)
    assert [(r["name"], r["description"]) for r in found] == [
        ("employees", "data/payroll/employees.csv"), ("payslips", "data/payroll/payslips.csv")]
    made = setup_connector(project, "csv", "payroll", {"path": path})
    assert made["status"] == "success", made
    script = (project / made["script_path"]).read_text()
    assert tables_in(script) == (["employees", "payslips"], "landing")
    said, tables = load(project)
    assert set(tables) == {"landing.employees", "landing.payslips"}
    assert "Not loaded" not in said
    (project / "data" / "payroll" / "bonus.csv").write_text("a\n1\n")
    assert "Not loaded: bonus.csv" in load(project)[0]


def test_the_files_go_into_one_table_when_it_has_a_name(project):
    folder = project / "data" / "orders"
    folder.mkdir()
    (folder / "2025-01.csv").write_text("id,amount\n1,10.5\n")
    (folder / "2025-02.csv").write_text("amount,id,note\n20,2,late\n")
    assert setup_connector(project, "csv", "orders", {"path": "data/orders", "table_name": "orders"})["status"] == "success"
    assert load(project, "orders")[1]["landing.orders"] == [(1, 10.5, None), (2, 20.0, "late")]
    # Another month is there at the next load, without anybody doing anything.
    (folder / "2025-03.csv").write_text("id,amount\n3,30\n")
    assert len(load(project, "orders")[1]["landing.orders"]) == 3


def test_the_columns_are_shown_first_and_a_type_can_be_chosen(project):
    config = {"path": "data/payroll"}
    before = preview_connector("csv", config, "employees", project)
    assert [c["type"] for c in before["columns"]] == ["BIGINT", "BIGINT"]
    config["types"] = "employees.zip: VARCHAR, payslips.pay_month: VARCHAR"
    after = preview_connector("csv", config, "employees", project)
    assert after["columns"][1] == {"name": "zip", "type": "VARCHAR"} and after["rows"][0][1] == "1150"
    assert setup_connector(project, "csv", "payroll", config)["status"] == "success"
    tables = load(project)[1]
    assert tables["landing.employees"] == [(1, "1150"), (2, "2250")]
    assert tables["landing.payslips"] == [(1, "2025-01-01")]


@pytest.mark.parametrize("types, says", [
    ("zip", "column and a type"), ("zip: VARCHAR); DROP TABLE x; --", "column and a type"),
    ("postcode: VARCHAR", "has no column postcode"), ("zip: DATE", "BIGINT|1150"),
])
def test_a_type_that_cannot_be_used_is_said_before_anything_is_made(project, types, says):
    with pytest.raises(ValueError, match=says):
        preview_connector("csv", {"path": "data/payroll/employees.csv", "types": types}, "employees", project)


def test_parquet_and_a_chosen_type(project):
    duckdb.connect().sql("SELECT 1 AS id, 2.50 AS price").write_parquet(str(project / "data" / "p.parquet"))
    config = {"path": "data/p.parquet", "types": "price: DECIMAL(10,1)"}
    assert setup_connector(project, "csv", "p", config)["status"] == "success"
    assert tables_in((project / "ingest" / "connector_p.py").read_text()) == (["p"], "landing")
    assert str(load(project, "p")[1]["landing.p"][0][1]) == "2.5"


def test_an_empty_folder_and_a_pattern_without_files_are_refused(project):
    (project / "empty").mkdir()
    for path in ("empty", "data/*.csv", "data/*/x.csv"):
        assert setup_connector(project, "csv", "none", {"path": path})["status"] == "error"


def test_the_settings_can_be_changed_afterwards(project):
    assert setup_connector(project, "csv", "payroll", {"path": "data/payroll"}, tables=["employees"])["tables"] == ["employees"]
    assert edit_connector(project, "payroll", {"types": "employees.zip: VARCHAR"})["status"] == "success"
    said, tables = load(project)
    assert tables == {"landing.employees": [(1, "1150"), (2, "2250")]}
    assert "Not loaded: payslips.csv" in said

"""Dropping a table from the query page: administrators only, and havn's own tables never."""

from __future__ import annotations

import pytest

from havn.engine.run_gate import gate_for
from tests.test_no_python import api  # noqa: F401 - fixture


@pytest.fixture
def people(api):  # noqa: F811
    from havn.server.deps import _get_shared_conn

    _get_shared_conn().cursor().execute(
        "CREATE SCHEMA scratch; CREATE TABLE scratch.try_1 AS SELECT 1 AS a; CREATE VIEW scratch.look AS SELECT 1 AS a")
    folder = api["root"] / "transform/gold"
    folder.mkdir(parents=True)
    (folder / "depts.sql").write_text("@config materialized=table, schema=gold\n\nSELECT dept FROM landing.hr\n")
    return api


def _there(people) -> set[str]:
    return {f"{t['schema']}.{t['name']}" for t in people["admin"].get("/api/tables").json()}


def test_an_administrator_drops_a_table_and_a_view(people):
    for name, view in (("try_1", False), ("look", True)):
        assert people["admin"].get(f"/api/tables/scratch/{name}/drop").json()["is_view"] is view
        assert people["admin"].delete(f"/api/tables/scratch/{name}").status_code == 200
        assert f"scratch.{name}" not in _there(people)
        assert people["admin"].delete(f"/api/tables/scratch/{name}").status_code == 404
    log = people["admin"].get("/api/audit", params={"action": "table_drop"}).json()
    assert "scratch.try_1" in str(log)


@pytest.mark.parametrize("who", ["sql", "python"])
def test_nobody_else_can(people, who):
    assert people[who].get("/api/tables/scratch/try_1/drop").status_code == 403
    assert people[who].delete("/api/tables/scratch/try_1").status_code == 403
    assert "scratch.try_1" in _there(people)


@pytest.mark.parametrize("path", ["_havn/users", "_HAVN/users", "information_schema/tables", "main/ducklake_table",
                                  'scratch/try_1"; DROP SCHEMA scratch CASCADE; --'])
def test_what_is_not_a_table_of_the_project_stays(people, path):
    assert people["admin"].delete(f"/api/tables/{path}").status_code in (400, 404)
    assert "scratch.try_1" in _there(people)
    assert people["admin"].get("/api/users").status_code == 200


def test_it_says_what_reads_the_table_and_a_mask_outlives_it(people):
    about = people["admin"].get("/api/tables/landing/hr/drop").json()
    assert about["read_by"] == ["gold.depts"] and about["built_by"] is None
    assert people["admin"].delete("/api/tables/landing/hr").status_code == 200
    masks = people["admin"].get("/api/masking/policies").json()
    assert [m["column_name"] for m in masks] == ["salary"]


def test_a_dropped_model_is_built_again(people):
    build = lambda: people["admin"].post("/api/transform", json={"targets": ["gold.depts"]})  # noqa: E731
    assert build().status_code == 200 and "gold.depts" in _there(people)
    assert people["admin"].get("/api/tables/gold/depts/drop").json()["built_by"] == "transform/gold/depts.sql"
    assert people["admin"].delete("/api/tables/gold/depts").status_code == 200
    assert "gold.depts" not in _there(people)
    assert build().status_code == 200 and "gold.depts" in _there(people)


def test_not_while_something_runs(people):
    ticket = gate_for(people["root"]).try_exclusive("a build")
    try:
        assert people["admin"].delete("/api/tables/scratch/try_1").status_code == 409
    finally:
        ticket.release()
    assert "scratch.try_1" in _there(people)


def test_the_query_box_itself_stays_read_only(people):
    for sql in ("DROP TABLE scratch.try_1", "CREATE TABLE scratch.x AS SELECT 1", "SELECT 1; DROP TABLE scratch.try_1"):
        assert people["admin"].post("/api/query", json={"sql": sql}).status_code in (400, 403)
    assert "scratch.try_1" in _there(people)

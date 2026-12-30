"""Masks that leave out named people, and masks and row rules as a file."""

from __future__ import annotations

import duckdb
import pytest
from typer.testing import CliRunner

from havn.cli import app
from havn.engine import access_file
from havn.engine.database import ensure_meta_table
from havn.engine.governance.catalog import get_snapshot
from havn.engine.governance.inheritance import merge_masks
from havn.engine.governance.viewer import Viewer
from havn.engine.masking import create_policy, load_policies, update_policy
from havn.engine.row_policies import create_row_policy, load_row_policies


@pytest.fixture
def conn():
    c = duckdb.connect(":memory:")
    ensure_meta_table(c)
    c.execute("CREATE SCHEMA gold; CREATE TABLE gold.people AS SELECT 'Kari' AS name, 100 AS salary, 'no' AS country")
    yield c
    c.close()


def masked_for(conn, *who, **more) -> set[str]:
    return {m["column_name"] for m in get_snapshot(conn, None).for_viewer(Viewer(*who, **more)).masks}


def test_a_mask_leaves_out_one_person_and_not_the_others_of_the_role(conn):
    p = create_policy(conn, schema_name="gold", table_name="people", column_name="salary", method="null", exempted_users=["ida"])
    assert masked_for(conn, "ida", "editor") == set()
    assert masked_for(conn, "ola", "editor") == {"salary"} == masked_for(conn, "ida", "editor", agent=True)
    update_policy(conn, p["id"], exempted_users=[])
    assert masked_for(conn, "ida", "editor") == {"salary"}
    with pytest.raises(ValueError):
        update_policy(conn, p["id"], exempted_users=["a; drop"])


def test_a_column_made_of_two_masked_ones_is_shown_only_to_somebody_both_leave_out(conn):
    a = create_policy(conn, schema_name="gold", table_name="people", column_name="salary", method="null", exempted_roles=["editor"])
    b = create_policy(conn, schema_name="gold", table_name="people", column_name="name", method="null", exempted_users=["ida", "per"])
    both = merge_masks([a, b], ("gold", "sum"), "x", [["gold.people", "salary"], ["gold.people", "name"]], {})
    assert (both["exempted_roles"], both["exempted_users"]) == ([], [])
    from havn.engine.masking import is_exempt

    assert is_exempt(both, "editor", "ida")
    assert not is_exempt(both, "viewer", "ida") and not is_exempt(both, "editor", "ola") and not is_exempt(both, "admin", "per")


def test_the_file_says_what_the_warehouse_says_and_back(conn, tmp_path):
    create_policy(conn, schema_name="gold", table_name="people", column_name="name", method="partial",
                  method_config={"show_first": 1}, condition_column="country", condition_value="no", exempted_users=["ida"])
    create_policy(conn, schema_name="gold", table_name="people", column_name="salary", method="null", origin="simple_view")
    create_row_policy(conn, schema_name="gold", table_name="people", filter_sql="country = 'no'", name="Norway",
                      applies_to_roles=["viewer"], exempted_roles=[], enabled=False)
    text = access_file.text_of(conn)
    wanted = access_file.read(text)
    assert not any(access_file.changes(conn, wanted).values())

    other = duckdb.connect(":memory:")
    ensure_meta_table(other)
    other.execute("CREATE SCHEMA gold; CREATE TABLE gold.people (name TEXT, salary INT, country TEXT)")
    access_file.apply(other, access_file.changes(other, wanted), remove=False, by="cli")
    assert access_file.text_of(other) == text
    assert {p["origin"] for p in load_policies(other)} == {None, "simple_view"}


def test_what_the_file_does_not_name_stays_unless_it_is_asked_for(conn):
    create_policy(conn, schema_name="gold", table_name="people", column_name="salary", method="null")
    found = access_file.changes(conn, access_file.read("masks: []"))
    access_file.apply(conn, found, remove=False, by="cli")
    assert len(load_policies(conn)) == 1
    access_file.apply(conn, found, remove=True, by="cli")
    assert load_policies(conn) == []


def test_a_file_with_one_fault_changes_nothing(conn):
    wanted = access_file.read(
        "masks:\n- {column: gold.people.salary, method: 'null', exempt: {}}\nrows:\n- {table: gold.people, filter: 'nope = 1', exempt: {}}\n")
    with pytest.raises(ValueError):
        access_file.apply(conn, access_file.changes(conn, wanted), remove=False, by="cli")
    assert load_policies(conn) == [] and load_row_policies(conn) == []


@pytest.mark.parametrize("text, says", [
    ("masks: [{column: gold.people.salary, method: 'null'}]", "exempt is missing"),
    ("masks: [{column: people.salary, method: 'null', exempt: {}}]", "schema.table.column"),
    ("masks: [{column: a.b.c, method: hide, exempt: {}}]", "unknown method"),
    ("masks: [{column: a.b.c, method: redact, exempt: {role: [admin]}}]", "roles and people"),
    ("masks: [{column: a.b.c, method: redact, exempt: {}, execpt: 1}]", "unknown field execpt"),
    ("mask: []", "two lists"),
    ("a: [", "not valid YAML"),
])
def test_what_is_wrong_with_a_file_is_said(text, says):
    with pytest.raises(access_file.AccessFileError, match=says):
        access_file.read(text)


def test_the_commands(tmp_path):
    (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: w.duckdb\n")
    with duckdb.connect(str(tmp_path / "w.duckdb")) as c:
        ensure_meta_table(c)
        c.execute("CREATE SCHEMA gold; CREATE TABLE gold.people AS SELECT 'Kari' AS name, 100 AS salary")

    def havn(*words, answer=None):
        return CliRunner().invoke(app, [*words, "--project", str(tmp_path)], input=answer)

    r = havn("mask", "add", "--schema", "gold", "--table", "people", "--column", "salary", "--method", "null", "--exempt", "admin,ida")
    assert r.exit_code == 0, r.output
    listed = havn("mask", "list").output
    assert "gold.people.salary" in listed and "admin, ida" in listed
    assert havn("access", "export").exit_code == 0
    file = tmp_path / "access.yml"
    file.write_text(file.read_text().replace("- ida", "- per"))
    assert havn("access", "apply", answer="n\n").exit_code == 1
    assert "admin, ida" in havn("mask", "list").output
    r = havn("access", "apply", "--yes")
    assert r.exit_code == 0 and "change" in r.output, r.output
    listed = havn("mask", "list").output
    assert "admin, per" in listed
    with duckdb.connect(str(tmp_path / "w.duckdb")) as c:
        start = load_policies(c)[0]["id"][:8]
    assert "nobody" in havn("mask", "exempt", "--id", start, "--exempt", "nobody").output
    assert havn("mask", "remove", "--id", "zz").exit_code == 1
    assert havn("mask", "remove", "--id", start).exit_code == 0
    assert "No masking policies" in havn("mask", "list").output

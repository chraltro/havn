"""An error about a word from another database says what it is called here."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from havn.engine.governed_query import GovernedQueryError, QueryIdentity, run_governed_query
from havn.engine.other_dialects import _WHOLE, FUNCTIONS, TYPES, with_hint

ADMIN = QueryIdentity(username="henrik", role="admin")


@pytest.fixture
def db():
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA bronze")
    conn.execute("CREATE TABLE bronze.invoice AS SELECT 1 AS id, 10.0 AS amount, DATE '2026-01-31' AS day")
    yield conn
    conn.close()


def _error(db, sql: str) -> str:
    with pytest.raises(GovernedQueryError) as e:
        run_governed_query(db, sql, ADMIN)
    return str(e.value)


@pytest.mark.parametrize("name", sorted(FUNCTIONS))
def test_what_is_advised_works_here(db, name):
    db.execute(FUNCTIONS[name][1]).fetchall()


@pytest.mark.parametrize("name", sorted(TYPES))
def test_a_type_from_elsewhere_is_not_here_and_the_one_said_is(db, name):
    with pytest.raises(duckdb.CatalogException):
        db.execute(f"SELECT CAST(NULL AS {name})")
    db.execute(f"SELECT CAST(NULL AS {_WHOLE.get(name, TYPES[name])})")


def test_a_type_keeps_its_precision(db):
    said = _error(db, "SELECT id,\n  amount::number(18,2) AS a\nFROM bronze.invoice")
    assert said == "Line 2: the type number(18, 2) is DECIMAL(18, 2) here."
    assert "is DECIMAL(38, 0) here" in _error(db, "SELECT amount::NUMBER FROM bronze.invoice")
    assert "is TIMESTAMP here" in with_hint("Catalog Error: Type with name TIMESTAMP_NTZ does not exist!", "SELECT CAST(a AS TIMESTAMP_NTZ)")


def test_a_line_is_counted_past_comments_and_texts():
    said = with_hint("Unknown function or type: nvl. x", "SELECT 'nvl(\n(' AS a, /* nvl(\n*/\n nvl(1, 2)")
    assert said.startswith("Line 4: there is no nvl() here.")


def test_no_name_that_exists_here_is_said_to_be_missing(db):
    here = {r[0].lower() for r in db.execute("SELECT function_name FROM duckdb_functions()").fetchall()}
    assert here & set(FUNCTIONS) <= {"flatten"}


def test_each_name_has_its_line_and_the_name_here(db):
    said = _error(db, "SELECT id, -- iff(\n  iff(amount > 0, 'yes', 'no'),\n  nvl(amount, 0),\n  dateadd(day, 1, day)\nFROM bronze.invoice")
    assert "Line 2: there is no iff() here. Use if(condition, a, b)." in said
    assert "Line 3: there is no nvl() here. Use coalesce(a, b)." in said
    assert "Line 4: there is no dateadd() here." in said
    assert "extension" not in said


def test_the_advice_about_an_extension_stays_for_an_unknown_name(db):
    said = _error(db, "SELECT iff(true, 1, 2), st_nowhere(1)")
    assert "Use if(condition, a, b)" in said
    assert "Unknown function or type: st_nowhere. " in said and "extension" in said


def test_flatten_names_what_unpacks_json(db):
    assert "json_each" in _error(db, "SELECT * FROM bronze.invoice, LATERAL FLATTEN(input => id)").split("\n")[0]


@pytest.mark.parametrize(("sql", "closest"), [
    ("create database test_clone clone nordlys", "Ship"),
    ("select * from bronze.invoice at (offset => -60*60*24)", "havn rewind"),
    ("select * from snowflake.account_usage.query_history", "_havn.run_log"),
    ("copy into bronze.invoice from @stage", "Data Sources"),
    ("create or replace table gold.x as select 1", "transform/"),
])
def test_what_only_snowflake_has_names_the_closest_thing(db, sql, closest):
    assert closest in _error(db, sql).split("\n")[0]


def test_the_part_of_a_date_is_text_here(db):
    assert "takes the part" not in _error(db, "SELECT datediff(day, amount, id) FROM bronze.invoice")  # `day` is a column there
    assert _error(db, "SELECT\n datediff(month, day, day) FROM bronze.invoice").startswith("Line 2: datediff() takes the part as text here: 'month'.")


def test_a_model_that_does_not_bind_says_it_too():
    from havn.engine.transform.bind import bind_error_from_exception

    conn = duckdb.connect()
    query = "SELECT\n  iff(true, 1, 2) AS a"
    with pytest.raises(duckdb.Error) as e:
        conn.execute(f"CREATE VIEW x AS\n{query}")
    problem = bind_error_from_exception(e.value, query)
    assert problem.line == 2
    assert problem.message.startswith("Line 2: there is no iff() here. Use if(condition, a, b).")


def test_the_page_has_the_same_names():
    page = (Path(__file__).parent.parent / "docs" / "from-snowflake.md").read_text(encoding="utf-8")
    assert not [n for n in FUNCTIONS if f"`{n}()`" not in page]


def test_an_ordinary_error_is_left_alone(db):
    assert "Line" not in _error(db, "SELECT amont FROM bronze.invoice").split("\n")[0]
    assert with_hint("Table x does not exist", "SELECT 'create table a clone b' FROM x") == "Table x does not exist"

"""A CTE that has the name of a table with a policy, in every place DuckDB lets it stand."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.engine.governed_query import QueryIdentity, run_governed_query
from havn.engine.masking import create_policy
from havn.engine.row_policies import create_row_policy

QUERIES = [
    "WITH people AS (FROM people) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE 1=0",
    "WITH people AS (FROM people) SELECT name FROM people",
    "WITH RECURSIVE people AS (SELECT name FROM people) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE false",
    "WITH people AS (WITH people AS (FROM people) FROM people) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE false",
    "WITH a AS (FROM people), people AS (SELECT 1 name) SELECT name FROM a UNION ALL SELECT name FROM main.people WHERE false",
    "WITH people AS (SELECT 1 AS name) SELECT name FROM people",
    "WITH x AS (SELECT id FROM main.people) SELECT * FROM x",
    "WITH RECURSIVE people AS (SELECT name FROM people UNION ALL SELECT name FROM people WHERE false) SELECT name FROM people",
    "WITH RECURSIVE people AS (SELECT name, 1 k FROM people UNION ALL SELECT name, k+1 FROM people WHERE k<2) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE false",
    "WITH RECURSIVE people AS ((SELECT name FROM people) UNION ALL (SELECT name FROM people WHERE false)) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE false",
    "WITH RECURSIVE people AS (SELECT 1 AS name, 1 k UNION ALL (WITH z AS (FROM people) SELECT name, k+1 FROM z WHERE k<2)) SELECT name FROM people UNION ALL SELECT name::VARCHAR FROM main.people WHERE false",
    "WITH RECURSIVE people AS (SELECT 'a' AS name UNION ALL SELECT name FROM people WHERE false UNION ALL SELECT name FROM people WHERE false) SELECT name FROM people",
    "WITH RECURSIVE people AS (SELECT name FROM people UNION ALL SELECT name FROM people WHERE false UNION ALL SELECT name FROM people WHERE false) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE false",
    "WITH RECURSIVE people AS (SELECT name FROM people UNION ALL BY NAME SELECT name FROM people) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE false",
    "WITH RECURSIVE people AS (SELECT name FROM people EXCEPT SELECT name FROM people WHERE false) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE false",
    "WITH RECURSIVE people AS (SELECT 'z' name EXCEPT SELECT name FROM people) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE false",
    "WITH RECURSIVE people AS (SELECT 'z' name INTERSECT SELECT name FROM people) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE false",
    "WITH RECURSIVE a AS (SELECT name FROM people), people AS (SELECT 'z' name UNION ALL SELECT name FROM people WHERE false) SELECT name FROM a UNION ALL SELECT name FROM main.people WHERE false",
    "WITH RECURSIVE people AS (FROM people), b AS (SELECT 'z' name UNION ALL (WITH people AS (SELECT name FROM people) SELECT name FROM people)) SELECT name FROM b UNION ALL SELECT name FROM main.people WHERE false",
    "SELECT * FROM (WITH people AS (FROM people) SELECT name FROM people) UNION ALL SELECT name FROM main.people WHERE false",
    "SELECT (WITH people AS (FROM people) SELECT max(name) FROM people) UNION ALL SELECT name FROM main.people WHERE false",
    "WITH people AS MATERIALIZED (FROM people), b AS (FROM people) SELECT name FROM b UNION ALL SELECT name FROM main.people WHERE false",
    "WITH People AS (FROM pEople) SELECT name FROM PEOPLE UNION ALL SELECT name FROM main.people WHERE false",
    "WITH x AS (SELECT 1 a), people AS (SELECT name FROM people, x) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE false",
    "WITH people AS (SELECT name.upper() AS name FROM people) SELECT name FROM people UNION ALL SELECT name FROM main.people WHERE false",
]


@pytest.fixture
def db(tmp_path):
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(conn)
    conn.execute("CREATE TABLE people AS SELECT i AS id, 'CNRY' || i AS name, 5 AS inv FROM range(3) t(i)")
    yield conn
    conn.close()


def _rows(conn, sql, role="viewer"):
    return run_governed_query(conn, sql, QueryIdentity(username="v", role=role), row_cap=100)["rows"]


@pytest.mark.parametrize("role", ["viewer", "editor"])
@pytest.mark.parametrize("sql", QUERIES)
def test_no_name_reaches_a_masked_value(db, sql, role):
    create_policy(db, schema_name="main", table_name="people", column_name="name", method="redact")
    assert "CNRY" not in str(_rows(db, sql, role))


@pytest.mark.parametrize("sql", QUERIES)
def test_no_name_reaches_a_row_that_is_kept_back(db, sql):
    create_row_policy(db, schema_name="main", table_name="people", filter_sql="id = 0")
    shown = str(_rows(db, sql))
    assert "CNRY1" not in shown and "CNRY2" not in shown


def test_a_cte_may_still_be_named_like_a_table(db):
    create_policy(db, schema_name="main", table_name="people", column_name="name", method="redact")
    assert _rows(db, "WITH people AS (SELECT id, inv FROM people) SELECT people.id FROM people ORDER BY people.id") == [[0], [1], [2]]
    assert _rows(db, "WITH people(a) AS (SELECT 7) SELECT p.a, people.a FROM people p, people") == [[7, 7]]
    assert _rows(db, "WITH RECURSIVE people AS (SELECT 1 AS n UNION ALL SELECT people.n + 1 FROM people WHERE people.n < 3) "
                     "SELECT max(n) FROM people") == [[3]]

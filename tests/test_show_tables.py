"""SHOW TABLES lists the tables of every schema, and no more than the reader may see."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.engine.governed_query import QueryIdentity, run_governed_query
from havn.engine.listings import spell_out_tables


@pytest.fixture
def conn(tmp_path):
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA gold; CREATE SCHEMA silver; CREATE TABLE gold.a (x INT); CREATE VIEW silver.b AS SELECT 1 AS y")
    yield conn
    conn.close()


@pytest.mark.parametrize("sql", ["SHOW TABLES", "show tables;", "-- all of them\nshow  Tables ; "])
@pytest.mark.parametrize("role", ["admin", "viewer"])
def test_it_lists_every_schema(conn, sql, role):
    got = run_governed_query(conn, sql, QueryIdentity(username="x", role=role, source="test"))
    assert got["columns"] == ["schema", "name", "type"]
    assert got["rows"] == [["gold", "a", "table"], ["silver", "b", "view"]]


def test_other_text_is_left_alone():
    for sql in ("SHOW ALL TABLES", "SHOW TABLES FROM gold", "SELECT 'show tables'", "DESCRIBE gold.a", "SELECT 1 -- show tables"):
        assert spell_out_tables(sql) == sql

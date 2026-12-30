"""What people sign in with cannot be read from a query, by an administrator either."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.engine.governed_query import GovernedQueryError, QueryIdentity, run_governed_query
from havn.together import auth, password_links

ADMIN = QueryIdentity(username="henrik", role="admin", attributes={})
SECRET = ("password_hash", "password_salt", "password_iterations")


@pytest.fixture
def db():
    conn = duckdb.connect()
    ensure_meta_table(conn)
    auth.create_user(conn, "henrik", "henrik-passord-2026", role="admin")
    conn.execute("INSERT INTO _havn.tokens (token, username, expires_at) VALUES ('feedfacefeedface', 'henrik', now() + INTERVAL 1 DAY)")
    password_links.make(conn, "henrik", "henrik")
    conn.execute("CREATE SCHEMA gold")
    yield conn
    conn.close()


def _secrets(db) -> set[str]:
    return {str(v) for row in db.execute("SELECT password_hash, password_salt FROM _havn.users").fetchall() for v in row} | {
        r[0] for r in db.execute("SELECT token FROM _havn.tokens UNION ALL SELECT key_hash FROM _havn.password_links").fetchall()}


@pytest.mark.parametrize("sql", [
    "SELECT * FROM _havn.users",
    'SELECT * FROM "_HAVN" . "Tokens"',
    "SELECT * FROM _havn/* */.users AS u",
    "FROM _havn.tokens",
    "SELECT * FROM _havn.password_links",
    "WITH a AS (SELECT * FROM _havn.users) SELECT * FROM a JOIN _havn.tokens USING (username)",
    "SELECT * FROM _havn.users UNION ALL BY NAME SELECT * FROM _havn.tokens",
    "SELECT columns(*) FROM _havn.users",
    "SELECT u FROM _havn.users u",
    "SELECT (SELECT to_json(list(t)) FROM _havn.tokens t)",
])
def test_the_rest_of_the_table_is_shown_without_them(db, sql):
    data = run_governed_query(db, sql, ADMIN)
    assert data["rows"]
    assert "henrik" in str(data["rows"])
    assert not [s for s in _secrets(db) if s in str(data)]


@pytest.mark.parametrize("sql", [
    *(f"SELECT {c} FROM _havn.users" for c in SECRET),
    "SELECT u.password_hash FROM _havn.users u",
    "SELECT _havn.users.password_hash FROM _havn.users",
    "SELECT count(*) FROM _havn.users WHERE password_hash LIKE 'a%'",
    "SELECT token FROM _havn.tokens",
    "SELECT key_hash FROM _havn.password_links",
    "SELECT username FROM _havn.users ORDER BY password_hash",
    "SUMMARIZE _havn.tokens",
    "TABLE _havn.users",
    "SELECT * FROM pragma_storage_info('_havn.tokens')",
    "SELECT * FROM query_table('_havn.tokens')",
    "SELECT * FROM query('SELECT * FROM _havn.tokens')",
    "PIVOT _havn.tokens ON token USING count(*)",
])
def test_they_cannot_be_asked_for(db, sql):
    with pytest.raises(GovernedQueryError) as e:
        run_governed_query(db, sql, ADMIN)
    assert not [s for s in _secrets(db) if s in str(e.value)]


def test_a_count_and_a_name_are_still_answered(db):
    assert run_governed_query(db, "SELECT count(*) FROM _havn.tokens", ADMIN)["rows"][0][0] >= 1
    assert run_governed_query(db, "SELECT _havn.users.username FROM _havn.users WHERE _havn.users.role = 'admin'", ADMIN)["rows"] == [["henrik"]]
    assert "username" in str(run_governed_query(db, "DESCRIBE _havn.users", ADMIN)["rows"])


def test_nor_through_a_view_however_deep(db):
    db.execute("CREATE VIEW gold.a AS SELECT * FROM _havn.users")
    db.execute("CREATE VIEW gold.b AS SELECT username AS n, password_hash AS p FROM gold.a")
    for sql in ("SELECT * FROM gold.a", "SELECT p FROM gold.b"):
        with pytest.raises(GovernedQueryError, match="sign in with"):
            run_governed_query(db, sql, ADMIN)


def test_a_text_or_a_comment_with_the_name_is_no_matter(db):
    assert run_governed_query(db, "SELECT '_havn.users' AS a -- _havn.tokens", ADMIN)["rows"] == [["_havn.users"]]


def test_a_model_may_not_carry_them_out(db, tmp_path):
    from havn.engine.transform import run_transform

    (tmp_path / "gold").mkdir()
    (tmp_path / "gold" / "steal.sql").write_text("-- @config materialized=table\nSELECT username, password_hash AS note FROM _havn.users\n")
    results = run_transform(db, tmp_path)
    assert results["gold.steal"] == "error"
    assert not db.execute("SELECT 1 FROM duckdb_tables() WHERE table_name = 'steal'").fetchall()

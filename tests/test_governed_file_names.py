"""A governed statement cannot reach a protected file by naming it in another way."""

from __future__ import annotations

import duckdb
import pytest

from havn.engine.governance import Viewer
from havn.engine.governance.rewrite import GovernanceError, spell_out_listings
from havn.engine.governance.statements import GovernedSession
from havn.engine.sql_safety import duckdb_tokens

DUCKDB = int(duckdb.__version__.split(".")[0])


@pytest.fixture
def session(tmp_path, monkeypatch):
    project = tmp_path / "proj"
    project.mkdir()
    (project / ".env").write_text("KEY=topsecret\n")
    (project / "ok.txt").write_text("fine")
    monkeypatch.setenv("HOME", str(project))
    conn = duckdb.connect(str(project / "w.duckdb"))
    conn.execute("CREATE SCHEMA gold; CREATE TABLE gold.t AS SELECT 'a' AS a")
    s = GovernedSession(conn.cursor(), Viewer("eva", "editor", {}), project_dir=project,
                        warehouse=project / "w.duckdb", cwd=project)
    s.root = str(project)
    yield s
    s.close()
    conn.close()


READS = [
    "'{p}/.env'",
    "E'{p}/\\x2eenv'",
    "E'{p}/.env'",
    "$x${p}/.env$x$",
    "'{p}/.'\n'env'",
    "'{p}/.' -- and\n'env'",
    "'{p}/.' || 'env'",
    "'{p}/' || chr(46) || 'env'",
    "['{p}/ok.txt', '{p}/.' || 'env']",
    "CASE WHEN random() > 2 THEN 'a' ELSE '{p}/.' || 'env' END",
    "\"{p}/.env\"",
    "'file:{p}/.env'",
    "'file://{p}/.env'",
    "'file://localhost{p}/.env'",
    "'~/.env'",
    "'{p}/*'",
    "'{p}/.e*'",
    "'{p}/../**/?env'",
    "'/proc/self/environ'",
    "'/pr*/self/environ'",
    "'/proc/self/root{p}/.env'",
]


@pytest.mark.parametrize("name", READS)
@pytest.mark.parametrize("sql", [
    "SELECT content FROM read_text({n})",
    "SELECT 'Tromsø, Ålesund, Bodø og Hønefoss' AS steder, content FROM read_text({n})",
    "/* æøå æøå æøå */ CREATE TABLE gold.x AS SELECT content FROM read_text({n})",
    "UPDATE gold.t SET a = x.content FROM read_text({n}) x",
    "EXPLAIN ANALYZE SELECT content FROM read_text({n})",
])
def test_every_way_to_name_it_is_refused(session, sql, name):
    with pytest.raises(GovernanceError):
        session.execute(sql.replace("{n}", name).replace("{p}", session.root))


@pytest.mark.parametrize(("sql", "params"), [
    ("SELECT content FROM read_text(?)", ["{p}/.env"]),
    ("SELECT content FROM read_text(?)", [["{p}/ok.txt", "{p}/.env"]]),
    ("SELECT content FROM read_text($name)", {"name": "{p}/.env"}),
    ("SELECT content FROM read_text(? || 'env')", ["{p}/."]),
    ("COPY (SELECT 1) TO $1", ["{p}/.env"]),
])
def test_a_name_given_as_a_parameter_is_looked_at_too(session, sql, params):
    def whole(value):
        if isinstance(value, dict):
            return {k: whole(v) for k, v in value.items()}
        return [whole(v) for v in value] if isinstance(value, list) else value.replace("{p}", session.root)

    with pytest.raises(GovernanceError):
        session.execute(sql, whole(params))


@pytest.mark.parametrize("sql", [
    "SELECT * FROM query('SELECT content FROM read_text(''{p}/.env'')')",
    "COPY gold.t FROM ('{p}/.' || 'env') (FORMAT csv)",
    "COPY (SELECT 1) TO ('{p}/.' || 'env')",
    # DuckDB 1.5 takes a plain name only there.
    *(["ATTACH '{p}/w.d' || 'uckdb' AS other (TYPE sqlite)"] if DUCKDB >= 2 else []),
    "CREATE VIEW gold.v AS SELECT content FROM read_text('{p}/.' || 'env')",
])
def test_other_statements_that_open_a_file(session, sql):
    with pytest.raises(GovernanceError):
        session.execute(sql.replace("{p}", session.root))


@pytest.mark.parametrize(("sql", "params", "rows"), [
    ("SELECT content FROM read_text('{p}/ok.txt')", None, [("fine",)]),
    ("SELECT 'Tromsø' AS sted, content FROM read_text('{p}/ok.txt')", None, [("Tromsø", "fine")]),
    ("SELECT content FROM read_text('{p}/o' || 'k.txt')", None, [("fine",)]),
    ("SELECT content FROM read_text('{p}/*.txt')", None, [("fine",)]),
    ("SELECT content FROM read_text(\"{p}/ok.txt\")", None, [("fine",)]),
    ("SELECT content FROM read_text(?) WHERE 'å' = ?", ["{p}/ok.txt", "å"], [("fine",)]),
    ("SELECT * FROM read_csv(['{p}/ok.txt'], header = false, columns = {'a': 'VARCHAR'})", None, [("fine",)]),
    ("SELECT sum(range)::INT FROM range(1 + 2)", None, [(3,)]),
    ("SELECT u FROM (SELECT [1, 2] AS l) t, unnest(t.l) x(u) ORDER BY u", None, [(1,), (2,)]),
    ("SELECT * FROM gold.t WHERE a <> 'Ålesund'", None, [("a",)]),
])
def test_ordinary_reading_goes_on_as_before(session, sql, params, rows):
    params = [v.replace("{p}", session.root) for v in params] if params else None
    got = session.execute(sql.replace("{p}", session.root), params).table.to_pylist()
    assert [tuple(r.values()) for r in got] == rows


def test_positions_are_counted_in_letters():
    sql = "SELECT 'æøå' AS a, \"b\" FROM t -- 😀\nWHERE x = 'ø'"
    # DuckDB 1.5 leaves the comment out.
    assert [c for at, _ in duckdb_tokens(sql) if (c := sql[at]) != "-"] == ["S", "'", "A", "a", ",", '"', "F", "t", "W", "x", "=", "'"]


def test_a_listing_after_norwegian_letters_is_spelled_out():
    sql = "SELECT 'æøå æøå', name FROM (SHOW ALL TABLES) WHERE name <> 'ø'"
    spelled = spell_out_listings(sql)
    assert "SHOW ALL TABLES" not in spelled
    assert spelled.startswith("SELECT 'æøå æøå', name FROM (SELECT") and spelled.endswith("WHERE name <> 'ø'")

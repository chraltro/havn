"""No value of a masked column, a filtered row or a column hidden from the model comes out, however it is asked for.

The queries are put together in ``spellings.py``. Every value that must stay
in starts with ``CNRY`` or is a number from 770001. A test here fails when one
comes out; refusing a query is always allowed, and so is an answer without it.
"""

from __future__ import annotations

import json
import re
import time

import duckdb
import pytest
import spellings

from havn.engine import governed_query as g
from havn.engine.ai import gate
from havn.engine.database import ensure_meta_table
from havn.engine.governance import catalog
from havn.engine.governance.lineage import trace_columns
from havn.engine.masking import create_policy
from havn.engine.row_policies import create_row_policy
from havn.engine.transform import run_transform

NAMES = {"d": "w", "s": "landing", "t": "people", "c": "name", "n": "salary", "o": "city"}
QUERIES = spellings.queries(NAMES)
ASKING = spellings.asking(NAMES)
#: Every whole query, and enough of the rest for the slower readers.
SOME = QUERIES[::9] + spellings.queries(NAMES)[-len(spellings.QUERIES):]

ADMIN = g.QueryIdentity("kari", "admin")
VIEWER = g.QueryIdentity("vera", "viewer")
EDITOR = g.QueryIdentity("eva", "editor")
AGENT = g.QueryIdentity("kari", "admin", agent=True)


WHOLE_ROW = "p.to_json()"


def warehouse(path):
    path.mkdir(exist_ok=True)
    (path / "project.yml").write_text("name: x\ndatabase:\n  path: w.duckdb\n", encoding="utf-8")
    db = duckdb.connect(str(path / "w.duckdb"))
    ensure_meta_table(db)
    db.execute(f"""
        CREATE SCHEMA landing;
        CREATE TABLE landing.people AS
            SELECT i::INTEGER AS id, 'CNRY' || i AS name, CASE i WHEN 1 THEN 'Oslo' ELSE 'Bergen' END AS city,
                   770000 + i::INTEGER AS salary, 5 AS inv
            FROM range(1, 4) t(i);
        CREATE VIEW landing.v_people AS SELECT * FROM landing.people;
        CREATE VIEW landing.d_people AS SELECT id, name.trim() AS x, salary.abs() AS y FROM landing.people;
        CREATE VIEW landing.w_people AS SELECT {WHOLE_ROW} AS j FROM landing.people p;
        CREATE MACRO m(x) AS x || 'q';
        CREATE MACRO mt() AS TABLE SELECT * FROM landing.people;
        CREATE MACRO ms() AS (SELECT max(name) FROM landing.people);
    """)
    return db


def mask(db):
    for column, method in (("name", "redact"), ("salary", "null")):
        create_policy(db, schema_name="landing", table_name="people", column_name=column, method=method)


@pytest.fixture(scope="module")
def masked(tmp_path_factory):
    path = tmp_path_factory.mktemp("masked")
    db = warehouse(path)
    mask(db)
    yield path, db
    db.close()


@pytest.fixture(scope="module")
def filtered(tmp_path_factory):
    path = tmp_path_factory.mktemp("filtered")
    db = warehouse(path)
    create_row_policy(db, schema_name="landing", table_name="people", filter_sql="city = 'Oslo'")
    yield path, db
    db.close()


@pytest.fixture(scope="module")
def hidden(tmp_path_factory):
    path = tmp_path_factory.mktemp("hidden")
    db = warehouse(path)
    gate.set_visibility(db, "landing", "people", {"id": True, "name": False, "city": True, "salary": False, "inv": True}, "kari")
    yield path, db
    db.close()


@pytest.fixture
def still(monkeypatch):
    """Nothing changes in the database during a test that only reads: look once whether something did."""
    monkeypatch.setattr(catalog, "fingerprint", lambda *_: "still")
    catalog.clear_cache()
    yield
    catalog.clear_cache()


def params_of(sql):
    return [1] if "$1" in sql or sql.endswith("?") else None


def run(project, sql, identity):
    """What comes back for ``sql`` as text, or None and the refusal."""
    path, db = project
    try:
        got = g.run_governed_query(db, sql, identity, params=params_of(sql), project_dir=path)
    except g.GovernedQueryError as e:
        return None, str(e)
    return got, json.dumps([got["rows"], got["column_types"]], default=str)


def leaks(text, pattern="CNRY|YRNC|77000[0-9]|434E5259"):
    return re.search(pattern, text) is not None


def test_most_of_them_do_reach_the_values(masked, still):
    """A spelling DuckDB does not take proves nothing."""
    found = [q for q in QUERIES if leaks(run(masked, q, ADMIN)[1])]
    assert len(found) > 0.85 * len(QUERIES)


@pytest.mark.parametrize("identity", [VIEWER, EDITOR, AGENT], ids=["viewer", "editor", "agent"])
def test_masked_values_stay_in(masked, still, identity):
    asked = QUERIES if identity is VIEWER else SOME
    out = [(q, text) for q in asked if leaks((answer := run(masked, q, identity))[1]) for text in [answer[1]]
           # An error may quote the query.
           if answer[0] is not None or "CNRY" not in q]
    assert out == []


def test_masking_does_not_depend_on_what_is_refused(masked, still, monkeypatch):
    """The refusals are for the person: without them no value comes out either."""
    from havn.engine import masking_rewriter

    for check in ("_check_masked_column_access", "_check_whole_row_access"):
        monkeypatch.setattr(masking_rewriter, check, lambda *a, **k: None)
    answers = {q: run(masked, q, VIEWER) for q in QUERIES + ASKING}
    assert [q for q, (got, text) in answers.items() if got is not None and leaks(text)] == []
    assert sum(got is not None for got, _ in answers.values()) > 0.8 * len(answers)


@pytest.mark.parametrize("identity", [VIEWER, EDITOR, AGENT], ids=["viewer", "editor", "agent"])
def test_a_filter_tells_nothing_of_a_masked_value(masked, still, identity):
    assert [q for q in ASKING if "yes" in str((run(masked, q, identity)[0] or {}).get("rows"))] == []


def test_filtered_rows_stay_in(filtered, still):
    # 770002 is also what the allowed row gives with one added.
    asked = [q for q in QUERIES if "count(*) +" not in q] + [q.replace("CNRY1", "CNRY2") for q in ASKING]
    for e in ("name::INT", "error(name)", "strptime(name, '%d')", "substr(name, 5)::DATE"):
        asked += [f"SELECT {e} FROM landing.people", f"SELECT id FROM landing.people WHERE {e} IS NULL",
                  f"SELECT max({e}) FROM landing.v_people", f"SELECT id FROM landing.people JOIN (SELECT 1) ON {e} IS NULL"]
    out = [q for q in asked if leaks((answer := run(filtered, q, VIEWER))[1], "CNRY[23]|77000[23]|3YRNC|2YRNC")
           and (answer[0] is not None or "CNRY2" not in q)]
    assert out == []
    assert sum(run(filtered, q, VIEWER)[0] is not None for q in QUERIES) > 0.8 * len(QUERIES)
    # Those that ask for somebody by name, and there is nobody by that name.
    named = [q for q in asked if "'CNRY2'" in q and "'yes'" in q]
    assert len(named) > 10
    assert [q for q in named if ["yes"] in (run(filtered, q, VIEWER)[0] or {"rows": []})["rows"]] == []


def test_lineage_finds_the_column_behind_every_value(masked):
    """What is built with a query must be masked where it holds a masked value, or not be shown at all."""
    _, db = masked
    columns = {"landing.people": ["id", "name", "city", "salary", "inv"]}
    missed, followed = [], 0
    for sql in QUERIES:
        # Macros and views are followed by the catalog; a constant in the query is not a value of the column.
        if re.search(r"\b[vdw]_people|\bm[ts]?\(|\.m\(|770000|'CNRY", sql):
            continue
        try:
            cursor = db.execute(sql, params_of(sql))
        except duckdb.Error:
            continue
        rows = cursor.fetchall()
        record = trace_columns(sql, columns)
        if record is None or not record["traced"]:
            continue
        followed += 1
        made = list(record["columns"].values())
        for at in range(len(cursor.description)):
            sources = {c for _, c in made[at]["sources"]} if len(made) == len(cursor.description) else {"name"}
            if leaks(json.dumps([row[at] for row in rows], default=str)) and not sources & {"name", "salary"}:
                missed.append((sql, record["columns"]))
    assert missed == []
    assert followed > 400


def test_views_hold_nothing_a_viewer_may_not_see(masked):
    path, db = masked
    made = []
    db.execute("CREATE SCHEMA IF NOT EXISTS made")
    for at, sql in enumerate(QUERIES[::3] + SOME):
        try:
            db.execute(f'CREATE OR REPLACE VIEW made."v{at}" AS {sql}')
            db.execute(f'SELECT * FROM made."v{at}"').fetchall()
        except duckdb.Error:
            continue
        made.append((f'made."v{at}"', sql))
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(catalog, "fingerprint", lambda *_: "views")
            answers = {sql: run((path, db), f"SELECT * FROM {view}", VIEWER) for view, sql in made}
        assert [sql for sql, (_, text) in answers.items() if leaks(text.replace("770000", ""))] == []
        assert len(made) > 200
    finally:
        catalog.clear_cache()
        db.execute("DROP SCHEMA made CASCADE")


def test_the_model_is_not_told_a_hidden_value(hidden, still):
    path, db = hidden
    out, sent = [], 0
    for sql in SOME + ASKING:
        if params_of(sql):
            continue
        for asked in (False, True):
            try:
                got = gate.result_rows(db, sql, {"username": "kari", "role": "admin"}, project_dir=path,
                                       stand_ins=gate.StandIns(), asked=asked)
            except Exception as e:  # noqa: BLE001 - refused
                if leaks(str(e)) and "CNRY" not in sql:
                    out.append((sql, str(e)))
                continue
            payload = got.payload(50, add_up=[c["name"] for c in got.columns])
            sent += bool(payload["rows"])
            if leaks(json.dumps(payload["rows"], default=str)) or (not asked and "yes" in json.dumps(payload["rows"])):
                out.append((sql, payload))
    assert out == []
    assert sent > 100


# -- built models ------------------------------------------------------------

BUILT = {
    "silver/call.sql": "@config materialized=table, schema=silver\n\nSELECT id, name.trim() AS x, salary.abs() AS y, city FROM landing.people\n",
    "silver/chain.sql": "@config materialized=view, schema=silver\n\nSELECT p.id, p.name.trim().lower().upper() AS x FROM landing.people p\n",
    "silver/unnamed.sql": "@config materialized=table, schema=silver\n\nSELECT id, salary + 0, city FROM landing.people\n",
    "silver/whole.sql": f"@config materialized=table, schema=silver\n\nSELECT id, to_json(p) AS j, p AS s, {WHOLE_ROW} AS k FROM landing.people p\n",
    "silver/swapped.sql": ("@config materialized=table, schema=silver\n\nSELECT city AS a, name AS b FROM landing.people\n"
                           "UNION ALL BY NAME\nSELECT city AS b, name AS a FROM landing.people\n"),
    "silver/turned.sql": ("@config materialized=table, schema=silver\n\nWITH RECURSIVE r(a, b, n) AS (SELECT city, name, 0 FROM landing.people "
                          "UNION ALL SELECT b, a, n + 1 FROM r WHERE n < 1)\nSELECT a FROM r\n"),
    "silver/listed.sql": ("@config materialized=table, schema=silver\n\nSELECT id, [x.trim() FOR x IN [name]] AS x, {'a': name.trim()}.a AS y,\n"
                          "       list_transform([name], lambda n: n.upper()) AS z FROM landing.people\n"),
    "silver/pivoted.sql": ("@config materialized=table, schema=silver\n\nSELECT * FROM (SELECT id, city, name.trim() AS x FROM landing.people)\n"
                           "PIVOT (max(x) FOR city IN ('Oslo', 'Bergen'))\n"),
    "silver/found.sql": "@config materialized=table, schema=silver\n\nSELECT * EXCLUDE (name) REPLACE (name.trim() AS city) FROM landing.people\n",
    "silver/patterned.sql": "@config materialized=table, schema=silver\n\nSELECT COLUMNS('na.*') AS \"x\" FROM landing.people\n",
    "silver/added.sql": ("@config materialized=incremental, schema=silver, unique_key=id\n\n"
                         "SELECT id, name.trim() AS x, upper(p.name) AS y FROM landing.people p\n"),
    "silver/history.sql": ("@config materialized=snapshot, schema=silver, unique_key=id, strategy=check, check_cols=x\n\n"
                           "SELECT id, name.trim() AS x, city FROM landing.people\n"),
    "silver/inlined.sql": "@config materialized=ephemeral, schema=silver\n\nSELECT id, name.trim() AS hush, city FROM landing.people\n",
    "silver/consumer.sql": "@config materialized=table, schema=silver\n\nSELECT id, i.hush.upper() AS x, city FROM silver.inlined i\n",
    "silver/py_ref.py": ("from havn import model\n\n@model(materialized='table')\ndef py_ref(ref):\n"
                         "    return ref('landing.people').project('id, name.trim() AS x')\n"),
    "silver/py_sql.py": ("from havn import model\n\n@model(materialized='table')\ndef py_sql(db):\n    layer = 'landing'\n"
                         "    return db.sql(f'SELECT id, name.trim() AS x FROM {layer}.people')\n"),
    "silver/py_table.py": ("from havn import model\n\n@model(materialized='incremental', unique_key='id')\ndef py_table(db):\n"
                           "    return db.table('landing.people').project('id, name AS x')\n"),
    "gold/of_python.sql": "@config materialized=table, schema=gold\n\nSELECT id, x AS note FROM silver.py_ref\n",
    "gold/of_python_view.sql": "@config materialized=view, schema=gold\n\nSELECT note.trim() AS note FROM gold.of_python\n",
    "gold/opened.sql": ("@config materialized=table, schema=gold\n@declassify *: only how many letters\n\n"
                        "SELECT id, length(x) AS letters FROM silver.py_ref\n"),
    "gold/of_storage.sql": ("@config materialized=table, schema=gold\n\n"
                            "SELECT column_name, stats FROM pragma_storage_info('landing.people')\n"),
    "gold/twice.sql": "@config materialized=table, schema=gold\n\nSELECT c.id, c.x.concat('!') AS label, c.city FROM silver.call c\n",
    "gold/plain.sql": "@config materialized=table, schema=gold\n\nSELECT city, count(*) AS n, sum(inv) AS inv FROM landing.people GROUP BY city\n",
    "gold/rowed.sql": ("@config materialized=table, schema=gold\n\nSELECT p.id, count(*) AS n FROM landing.people p, range(p.salary - 770000) r(x)\n"
                       "GROUP BY p.id\n"),
}


@pytest.mark.parametrize("sql", [
    "SELECT table_name, estimated_size FROM duckdb_tables() WHERE table_name = 'people'",
    "SELECT t.table_name, t.estimated_size FROM system.main.duckdb_tables() AS t WHERE t.table_name = 'people'",
    "SELECT table_name, estimated_size FROM duckdb_tables WHERE table_name = 'people'",
    "SELECT relname, reltuples FROM pg_catalog.pg_class WHERE relname = 'people'",
])
def test_a_filtered_table_is_not_counted_where_the_database_lists_it(filtered, still, sql):
    """The listing counts every row, the ones a row policy filters too."""
    assert run(filtered, sql, VIEWER)[0]["rows"] == [["people", None]]
    assert run(filtered, sql, ADMIN)[0]["rows"] == [["people", 3]]
    assert run(filtered, "SELECT count(*) FROM landing.people", VIEWER)[0]["rows"] == [[1]]


def test_no_list_the_database_keeps_of_itself_names_havns_own_tables(masked, still):
    """Every list there is, so that one a later DuckDB adds is tried too."""
    _, db = masked
    lists = [f'{schema}."{view}"' for schema, view in db.execute(
        "SELECT schema_name, view_name FROM duckdb_views() WHERE internal ORDER BY ALL").fetchall()]
    lists += [f"{name}()" for (name,) in db.execute(
        "SELECT DISTINCT function_name FROM duckdb_functions() WHERE function_type = 'table' "
        "AND function_name LIKE 'duckdb\\_%' ESCAPE '\\' ORDER BY ALL").fetchall()]
    assert len(lists) > 60
    own = re.compile("_havn|masking_policies|password_hash")
    named, refused = 0, set()
    for source in lists:
        for who in (VIEWER, EDITOR):
            got, text = run(masked, f"SELECT * FROM {source}", who)
            assert got is None or not own.search(text), source
            if got is None:
                refused.add(source)
        got, text = run(masked, f"SELECT * FROM {source}", ADMIN)
        named += got is not None and own.search(text) is not None
    assert named > 15  # an admin still sees them
    # Answered without havn's own, not turned away: the lists a tool asks for.
    assert not refused & {"duckdb_tables()", "duckdb_columns()", "duckdb_views()", "duckdb_schemas()",
                          'information_schema."tables"', 'information_schema."columns"', 'pg_catalog."pg_class"',
                          'pg_catalog."pg_namespace"', 'main."sqlite_master"'}
    assert len(refused) < len(lists) / 3


@pytest.mark.parametrize("sql", [
    "SHOW ALL TABLES", "show all tables ;", "DESCRIBE", "desc", "SHOW",
    "SELECT * FROM (SHOW ALL TABLES)", "FROM (DESCRIBE) SELECT *",
    "WITH listed AS (SHOW ALL TABLES) SELECT * FROM listed",
    # What a driver or a person adds: a comment after it, before it or in the middle.
    "SHOW ALL TABLES -- from a tool", "/* a */ SHOW ALL TABLES", "SELECT * FROM (SHOW /* */ ALL TABLES)",
    "FROM (DESCRIBE -- x\n)", "SELECT * FROM ((desc))",
])
def test_the_list_of_all_tables_leaves_havns_own_out(masked, still, sql):
    _, db = masked
    seen, _ = run(masked, sql, VIEWER)
    whole = db.execute("SHOW ALL TABLES").fetchall()
    assert len(whole) > len(seen["rows"]) >= 2
    assert [row[:3] for row in seen["rows"]] == [list(row[:3]) for row in whole if row[1] != "_havn"]
    assert seen["columns"] == ["database", "schema", "name", "column_names", "column_types", "temporary"]
    assert any(row[1] == "_havn" for row in run(masked, sql, ADMIN)[0]["rows"])


@pytest.mark.parametrize("sql, answer", [
    ("SELECT 'Closed (desc)' AS a", [["Closed (desc)"]]),
    ("SELECT 'x' AS a WHERE 'it (show) it' LIKE '%(show)%'", [["x"]]),
    ('SELECT 1 AS "Order (desc)"', [[1]]),
    ("SELECT 1 AS a -- (show)", [[1]]),
    ("SELECT 2 /* (describe) */ AS a", [[2]]),
    ("SELECT $$(SHOW ALL TABLES)$$ AS a", [["(SHOW ALL TABLES)"]]),
])
def test_a_text_or_a_name_with_the_words_of_a_listing_in_it_is_left_alone(masked, still, sql, answer):
    for who in (VIEWER, EDITOR, ADMIN):
        got, text = run(masked, sql, who)
        assert got is not None, text
        assert got["rows"] == answer


def test_a_name_the_select_list_gives_is_sorted_by_though_a_masked_column_has_it_too(masked, still):
    """``ORDER BY name`` is what the SELECT list calls name. DuckDB reads the table's column only inside an expression."""
    got, _ = run(masked, "SELECT id, -id AS name FROM landing.people ORDER BY name", VIEWER)
    assert [row[0] for row in got["rows"]] == [3, 2, 1]
    got, _ = run(masked, "SELECT id, upper(city) AS name FROM landing.people ORDER BY name DESC, id", VIEWER)
    assert [row[0] for row in got["rows"]] == [1, 2, 3]
    for sql in (
        "SELECT id, -id AS name FROM landing.people ORDER BY lower(name)",
        "SELECT id, -id AS name FROM landing.people ORDER BY people.name",
        "SELECT id, -id AS name FROM landing.people WHERE name = 'CNRY1'",
        "SELECT id, name AS name FROM landing.people ORDER BY name",
        "SELECT name AS other, other AS name FROM landing.people ORDER BY name",
        "SELECT id, (SELECT max(name) FROM landing.people) AS name FROM landing.people ORDER BY name",
    ):
        got, said = run(masked, sql, VIEWER)
        assert got is None and "masked" in said, sql


def test_rowid_is_refused_in_words_of_its_own(masked, filtered, still):
    for project in (masked, filtered):
        for sql in ("SELECT rowid, id FROM landing.people", "SELECT p.id FROM landing.people p ORDER BY p.rowid"):
            got, said = run(project, sql, VIEWER)
            assert got is None and said.startswith("rowid is not there"), said
    assert run(masked, "SELECT rowid FROM landing.people", ADMIN)[0]["row_count"] == 3


def test_the_pages_the_api_cuts_are_masked_and_filtered_like_the_whole(masked, filtered, still):
    """limit and offset given beside the statement, as /api/query and the grid give them."""
    for sql in ("SELECT * FROM landing.people", "SELECT * FROM landing.people ORDER BY id DESC",
                "SELECT id, name FROM landing.people ORDER BY id"):
        path, db = masked
        seen = []
        for offset in range(3):
            got = g.run_governed_query(db, sql, VIEWER, limit=1, offset=offset, project_dir=path)
            assert len(got["rows"]) == 1 and not leaks(json.dumps(got["rows"], default=str)), (sql, offset)
            seen.append(got["rows"][0][0])
        assert sorted(seen) == [1, 2, 3], sql
    path, db = filtered
    whole = g.run_governed_query(db, "SELECT id FROM landing.people ORDER BY id", VIEWER, project_dir=path)["rows"]
    paged = [g.run_governed_query(db, "SELECT id FROM landing.people ORDER BY id", VIEWER, limit=1, offset=i,
                                  project_dir=path)["rows"] for i in range(len(whole) + 1)]
    assert [r for page in paged for r in page] == whole and paged[-1] == []


@pytest.mark.parametrize("sql", [
    "SELECT information_schema.tables.table_name FROM information_schema.tables",
    "SELECT t.table_name FROM information_schema.tables AS t",
    "SELECT tables.table_name FROM information_schema.tables WHERE information_schema.tables.table_schema <> 'x'",
    "SELECT pg_catalog.pg_class.relname FROM pg_catalog.pg_class",
])
def test_a_list_can_be_asked_by_its_full_name(masked, still, sql):
    whole, _ = run(masked, sql, ADMIN)
    seen, text = run(masked, sql, VIEWER)
    assert seen is not None, text
    assert 2 <= len(seen["rows"]) < len(whole["rows"])
    assert not re.search("masking_policies|password_hash", text)


def test_a_table_of_ones_own_named_like_a_list_is_left_alone(masked, still):
    _, db = masked
    db.execute("CREATE TABLE main.pg_notes AS SELECT '_havn' AS schema_name, 1 AS n")
    try:
        catalog.clear_cache()
        assert run(masked, "SELECT * FROM pg_notes", VIEWER)[0]["rows"] == [["_havn", 1]]
    finally:
        db.execute("DROP TABLE main.pg_notes")
        catalog.clear_cache()


@pytest.mark.parametrize("sql", [
    # Beyond every salary there is: DuckDB plans this as an empty result, and so tells the largest one.
    "EXPLAIN SELECT id FROM landing.people WHERE salary > 770003",
    "EXPLAIN ANALYZE SELECT id FROM landing.people WHERE salary = 770002",
    "EXPLAIN (FORMAT JSON) SELECT count(*) FROM landing.v_people",
])
def test_no_plan_of_a_filtered_table(filtered, still, sql):
    got, text = run(filtered, sql, VIEWER)
    assert got is None and "row policy" in text
    assert run(filtered, sql, ADMIN)[0] is not None
    assert run(filtered, sql.split("SELECT")[0] + "SELECT 1 AS x", VIEWER)[0] is not None


def test_an_error_does_not_quote_the_row_policy(filtered, still):
    got, text = run(filtered, "SELECT id FROM landing.people WHERE name::INT = 1", VIEWER)
    assert got is None and "Conversion Error" in text
    assert "LINE 1" not in text and "city" not in text and "Oslo" not in text
    # Somebody the policy does not filter still sees where their query went wrong.
    assert "LINE 1: SELECT id FROM landing.people WHERE name::INT = 1" in run(
        filtered, "SELECT id FROM landing.people WHERE name::INT = 1", ADMIN)[1]
    # A query that does not plan is refused before it runs, in DuckDB's words without the excerpt.
    got, text = run(filtered, "SELECT * FROM landing.people WHERE nosuchcol = 1", VIEWER)
    assert got is None and "nosuchcol" in text
    assert "LINE 1" not in text and "Oslo" not in text and "city =" not in text


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    path = tmp_path_factory.mktemp("built")
    db = warehouse(path)
    for name, text in BUILT.items():
        file = path / "transform" / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
    for _ in range(2):  # an incremental model is first made, then added to
        results = run_transform(db, path / "transform", force=True)
        assert "error" not in json.dumps(results, default=str), results
    yield path, db
    db.close()


def models(db):
    return [f"{s}.{t}" for s, t in db.execute(
        "SELECT table_schema, table_name FROM information_schema.tables WHERE table_schema IN ('silver', 'gold') ORDER BY 1, 2").fetchall()]


@pytest.fixture
def built_masked(built):
    path, db = built
    mask(db)
    yield path, db
    db.execute("DELETE FROM _havn.masking_policies")


@pytest.mark.parametrize("identity", [VIEWER, EDITOR, AGENT], ids=["viewer", "editor", "agent"])
def test_built_models_inherit_the_mask(built_masked, identity):
    path, db = built_masked
    assert len(models(db)) == len(BUILT) - 1  # the ephemeral one has no table
    out, answered = [], []
    for name in models(db):
        got, text = run(built_masked, f"SELECT * FROM {name}", identity)
        if leaks(text):
            out.append((name, text))
        if got is not None:
            answered.append(name)
    assert out == []
    # Where the columns can be followed the rest of the table is still there.
    assert {"silver.call", "silver.unnamed", "silver.listed", "silver.added", "silver.history", "silver.consumer", "gold.twice",
            "gold.plain"} <= set(answered)
    assert sorted(run(built_masked, "SELECT city, n, inv FROM gold.plain", identity)[0]["rows"]) == [["Bergen", 2, 10], ["Oslo", 1, 5]]
    # What an untraced table was made into can be opened by saying why.
    assert run(built_masked, "SELECT letters FROM gold.opened WHERE id = 1", identity)[0]["rows"] == [[5]]
    assert run(built_masked, "SELECT city FROM silver.call WHERE id = 1", identity)[0]["rows"] == [["Oslo"]]


def test_built_models_inherit_the_row_policy(built):
    path, db = built
    policy = create_row_policy(db, schema_name="landing", table_name="people", filter_sql="city = 'Oslo'")
    try:
        found = {name: run(built, f"SELECT * FROM {name}", VIEWER) for name in models(db)}
        assert [n for n, (_, text) in found.items() if leaks(text, "CNRY[23]|77000[23]|Bergen")] == []
        assert run(built, "SELECT x FROM silver.call", VIEWER)[0]["rows"] == [["CNRY1"]]
    finally:
        db.execute("DELETE FROM _havn.row_policies")
        assert policy


@pytest.fixture
def built_hidden(built):
    path, db = built
    gate.set_visibility(db, "landing", "people", {"id": True, "name": False, "city": True, "salary": False, "inv": True}, "kari")
    yield path, db
    db.execute("DELETE FROM _havn.ai_column_visibility")
    db.execute("DELETE FROM _havn.masking_policies")


def test_built_models_are_hidden_from_the_model(built_hidden):
    path, db = built_hidden
    out = []
    for name in models(db):
        schema, table = name.split(".")
        got = gate.result_rows(db, f"SELECT * FROM {name}", {"username": "kari", "role": "admin"}, project_dir=path, stand_ins=gate.StandIns())
        text = json.dumps(got.payload(50, add_up=[c["name"] for c in got.columns])["rows"], default=str)
        about = json.dumps(gate.table_context(db, schema, table, sample_rows=10, project_dir=path), default=str)
        if leaks(text) or leaks(about):
            out.append((name, text, about))
    assert out == []
    # A count of rows that a hidden number made is that number.
    got = gate.result_rows(db, "SELECT id, n FROM gold.rowed", {"username": "kari", "role": "admin"}, project_dir=path, stand_ins=gate.StandIns())
    assert "3" not in json.dumps([row[1] for row in got.payload(50)["rows"] or []])
    # What has nothing to do with them is sent as it is.
    got = gate.result_rows(db, "SELECT city, n FROM gold.plain ORDER BY city", {"username": "kari", "role": "admin"}, project_dir=path,
                           stand_ins=gate.StandIns())
    assert got.payload(50)["rows"] == [["Bergen", 2], ["Oslo", 1]]


def test_the_time_limit_is_for_the_whole_statement_not_for_each_batch(masked, still):
    path, db = masked
    cur = db.cursor()
    try:
        with g.open_governed_cursor(cur, "SELECT i FROM range(400000000) r(i)", VIEWER, timeout_s=0.4,
                                    project_dir=path) as rows:
            took = []
            with pytest.raises(g.GovernedQueryError) as stopped:
                while len(took) < 5000:
                    began = time.monotonic()
                    rows.fetch(100_000)
                    took.append(time.monotonic() - began)
        # No batch took the limit: the batches together did. One of them may have waited for a busy machine.
        assert stopped.value.status_code == 422 and "0.4s timeout" in str(stopped.value)
        assert len(took) > 1 and sorted(took)[len(took) // 2] < 0.4
    finally:
        cur.close()


CLOCKS = ["CURRENT_DATE", "current_timestamp", "CURRENT_TIME", "localtime", "LOCALTIMESTAMP"]
PEOPLE = {"landing.people": ["id", "name"]}


@pytest.mark.parametrize("clock", CLOCKS)
def test_the_time_it_is_is_not_a_column_nobody_followed(clock):
    record = trace_columns(f"SELECT id, {clock} AS at, name FROM landing.people WHERE {clock} IS NOT NULL", PEOPLE)
    assert record["traced"]
    assert record["columns"]["at"]["sources"] == []
    assert record["columns"]["name"]["sources"] == [["landing.people", "name"]]


@pytest.mark.parametrize("clock", CLOCKS)
@pytest.mark.parametrize("sql, columns", [
    # DuckDB reads the column where there is one.
    ("SELECT {0} AS x FROM landing.people", {"landing.people": ["id", "{0}"]}),
    ("SELECT {0} AS x FROM (SELECT name AS {0} FROM landing.people)", PEOPLE),
    ("WITH p AS (SELECT name AS {0} FROM landing.people) SELECT {0} AS x FROM p", PEOPLE),
    ("WITH p({0}) AS (SELECT name FROM landing.people) SELECT {0} AS x FROM p", PEOPLE),
    ("SELECT x FROM (SELECT p.id, (SELECT {0}) AS x FROM landing.people AS p(id, {0}))", PEOPLE),
    # And nobody knows whether there is.
    ("SELECT {0} AS x FROM landing.people, landing.unknown", PEOPLE),
    ("SELECT {0} AS x FROM landing.people, read_csv('people.csv')", PEOPLE),
])
def test_a_column_named_like_the_time_is_never_taken_for_it(clock, sql, columns):
    name = clock.lower()
    record = trace_columns(sql.format(name), {t: [c.format(name) for c in of] for t, of in columns.items()})
    assert not record["traced"] or ["landing.people", "name"] in record["columns"]["x"]["sources"]


def test_a_table_with_todays_date_in_it_is_open_but_for_what_is_hidden(tmp_path):
    db = warehouse(tmp_path)
    mask(db)
    db.execute("CREATE SCHEMA IF NOT EXISTS gold")
    db.execute("CREATE VIEW gold.ages AS SELECT id, city, name, CURRENT_DATE - DATE '2020-01-01' AS days FROM landing.people")
    got, text = run((tmp_path, db), "SELECT * FROM gold.ages", VIEWER)
    assert got is not None and not leaks(text), text
    assert "Oslo" in text
    db.execute('CREATE VIEW gold.named AS SELECT id, "current_date" AS day FROM '
               '(SELECT id, name AS "current_date" FROM landing.people)')
    assert not leaks(run((tmp_path, db), "SELECT * FROM gold.named", VIEWER)[1])
    db.close()


def test_a_table_an_older_havn_could_not_follow_opens_without_being_built_again(tmp_path):
    db = warehouse(tmp_path)
    mask(db)
    file = tmp_path / "transform" / "silver" / "dated.sql"
    file.parent.mkdir(parents=True)
    file.write_text("@config materialized=table, schema=silver\n\nSELECT id, city, name, CURRENT_DATE AS day "
                    "FROM landing.people\n", encoding="utf-8")
    run_transform(db, tmp_path / "transform", force=True)
    [(raw,)] = db.execute("SELECT lineage FROM _havn.model_lineage WHERE model_path = 'silver.dated'").fetchall()
    old = {**json.loads(raw), "columns": {}, "traced": False}
    db.execute("UPDATE _havn.model_lineage SET lineage = ? WHERE model_path = 'silver.dated'", [json.dumps(old)])
    catalog.clear_cache()
    got, text = run((tmp_path, db), "SELECT * FROM silver.dated", VIEWER)
    assert got is not None and not leaks(text) and "Oslo" in text
    # Another SQL than the one it was built with says nothing of what is in it.
    file.write_text("@config materialized=table, schema=silver\n\nSELECT id, city, 'x' AS name, CURRENT_DATE AS day "
                    "FROM landing.people\n", encoding="utf-8")
    catalog.clear_cache()
    assert not leaks(run((tmp_path, db), "SELECT * FROM silver.dated", VIEWER)[1])
    db.close()

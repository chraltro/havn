"""Tests for the SQL transformation engine."""

import textwrap
from pathlib import Path

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.engine.sql_analysis import (
    parse_config as _parse_config,
)
from havn.engine.sql_analysis import (
    parse_depends as _parse_depends,
)
from havn.engine.sql_analysis import (
    strip_config_comments as _strip_config_comments,
)
from havn.engine.transform import (
    SQLModel,
    build_dag,
    discover_models,
    run_transform,
)


def test_parse_config():
    sql = "-- config: materialized=table, schema=gold\nSELECT 1"
    config = _parse_config(sql)
    assert config == {"materialized": "table", "schema": "gold"}


def test_parse_config_empty():
    assert _parse_config("SELECT 1") == {}


def test_parse_depends():
    sql = "-- depends_on: bronze.customers, bronze.orders\nSELECT 1"
    deps = _parse_depends(sql)
    assert deps == ["bronze.customers", "bronze.orders"]


def test_parse_depends_empty():
    assert _parse_depends("SELECT 1") == []


def test_strip_config_comments():
    sql = "-- config: materialized=view\n-- depends_on: landing.x\n\nSELECT 1"
    query = _strip_config_comments(sql)
    assert query.strip() == "SELECT 1"


def test_content_hash_ignores_blanked_directive_lines():
    """Blanking directives in place must not change any model's hash.

    Otherwise every already-built model in every project would rebuild once
    on upgrade: the queries are the same SQL, only the header's worth of
    leading blank lines differs.
    """
    # What discovery produced before directives were blanked in place...
    before = _make_model(query="SELECT id\nFROM bronze.src\n")
    # ...and what it produces now, for the same file.
    after = _make_model(query="\n\nSELECT id\nFROM bronze.src\n")
    assert before.content_hash == after.content_hash

    # A directive between the SQL lines blanks to an empty line, which the
    # whitespace normalization already absorbs.
    mid_file = _make_model(query="SELECT id\n\nFROM bronze.src\n")
    assert mid_file.content_hash == before.content_hash


def test_content_hash_still_tracks_real_query_changes():
    a = _make_model(query="SELECT id FROM bronze.src")
    b = _make_model(query="SELECT id, name FROM bronze.src")
    assert a.content_hash != b.content_hash


def test_discover_models(tmp_path):
    bronze = tmp_path / "transform" / "bronze"
    bronze.mkdir(parents=True)
    (bronze / "customers.sql").write_text(
        "-- config: materialized=view, schema=bronze\n"
        "-- depends_on: landing.customers\n\n"
        "SELECT * FROM landing.customers\n"
    )
    models = discover_models(tmp_path / "transform")
    assert len(models) == 1
    m = models[0]
    assert m.name == "customers"
    assert m.schema == "bronze"
    assert m.full_name == "bronze.customers"
    assert m.materialized == "view"
    assert m.depends_on == ["landing.customers"]


def test_discover_models_convention(tmp_path):
    """Folder name becomes schema when no config override."""
    silver = tmp_path / "transform" / "silver"
    silver.mkdir(parents=True)
    (silver / "test_model.sql").write_text("SELECT 1 AS x\n")
    models = discover_models(tmp_path / "transform")
    assert len(models) == 1
    assert models[0].schema == "silver"
    assert models[0].materialized == "view"  # default


def test_build_dag():
    models = [
        SQLModel(
            path=Path("a.sql"), name="a", schema="bronze", full_name="bronze.a",
            sql="", query="SELECT 1", materialized="view", depends_on=[],
        ),
        SQLModel(
            path=Path("b.sql"), name="b", schema="silver", full_name="silver.b",
            sql="", query="SELECT 1", materialized="view", depends_on=["bronze.a"],
        ),
        SQLModel(
            path=Path("c.sql"), name="c", schema="gold", full_name="gold.c",
            sql="", query="SELECT 1", materialized="table", depends_on=["silver.b"],
        ),
    ]
    ordered = build_dag(models)
    names = [m.full_name for m in ordered]
    assert names.index("bronze.a") < names.index("silver.b")
    assert names.index("silver.b") < names.index("gold.c")


def test_run_transform_end_to_end(tmp_path):
    """Full end-to-end: create landing data, discover models, run transform."""
    # Create a DuckDB database with landing data
    db_path = tmp_path / "test.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
    conn.execute("CREATE TABLE landing.users AS SELECT 1 AS id, 'Alice' AS name")

    # Create transform SQL
    bronze = tmp_path / "transform" / "bronze"
    bronze.mkdir(parents=True)
    (bronze / "users.sql").write_text(
        "-- config: materialized=view, schema=bronze\n"
        "-- depends_on: landing.users\n\n"
        "SELECT id, UPPER(name) AS name FROM landing.users\n"
    )

    gold = tmp_path / "transform" / "gold"
    gold.mkdir(parents=True)
    (gold / "dim_users.sql").write_text(
        "-- config: materialized=table, schema=gold\n"
        "-- depends_on: bronze.users\n\n"
        "SELECT id, name, 'active' AS status FROM bronze.users\n"
    )

    # Run transform
    results = run_transform(conn, tmp_path / "transform", force=True)
    assert results["bronze.users"] == "built"
    assert results["gold.dim_users"] == "built"

    # Verify data
    row = conn.execute("SELECT * FROM gold.dim_users").fetchone()
    assert row == (1, "ALICE", "active")

    # Run again — should skip (no changes)
    results2 = run_transform(conn, tmp_path / "transform")
    assert results2["bronze.users"] == "skipped"
    assert results2["gold.dim_users"] == "skipped"

    conn.close()


def test_change_detection(tmp_path):
    """Changing a SQL file should trigger a rebuild."""
    db_path = tmp_path / "test.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
    conn.execute("CREATE TABLE landing.data AS SELECT 1 AS val")

    bronze = tmp_path / "transform" / "bronze"
    bronze.mkdir(parents=True)
    sql_file = bronze / "data.sql"
    sql_file.write_text(
        "-- config: materialized=view, schema=bronze\n"
        "-- depends_on: landing.data\n\n"
        "SELECT val FROM landing.data\n"
    )

    # First run
    results = run_transform(conn, tmp_path / "transform")
    assert results["bronze.data"] == "built"

    # No change — skip
    results = run_transform(conn, tmp_path / "transform")
    assert results["bronze.data"] == "skipped"

    # Modify SQL
    sql_file.write_text(
        "-- config: materialized=view, schema=bronze\n"
        "-- depends_on: landing.data\n\n"
        "SELECT val, val * 2 AS doubled FROM landing.data\n"
    )

    # Should rebuild
    results = run_transform(conn, tmp_path / "transform")
    assert results["bronze.data"] == "built"


def test_content_hash_reflects_incremental_config(tmp_path):
    """Changing only @config incremental settings must change content_hash so
    change detection rebuilds the model (not just changes to the query body)."""
    from havn.engine.transform.models import SQLModel

    def make(**cfg):
        return SQLModel(
            path=tmp_path / "m.sql",
            name="m",
            schema="silver",
            full_name="silver.m",
            sql="SELECT 1",
            query="SELECT 1",
            materialized="incremental",
            **cfg,
        )

    base = make(unique_key="id", incremental_strategy="delete+insert")
    # Same query body, different merge strategy -> must hash differently.
    changed_strategy = make(unique_key="id", incremental_strategy="merge")
    assert base.content_hash != changed_strategy.content_hash

    # Changing the unique key must also change the hash.
    changed_key = make(unique_key="pk", incremental_strategy="delete+insert")
    assert base.content_hash != changed_key.content_hash

    # Adding a watermark / partition_by / incremental_filter each matters.
    assert make(watermark="updated_at").content_hash != make().content_hash
    assert make(partition_by="dt").content_hash != make().content_hash
    assert make(incremental_filter="WHERE x > 1").content_hash != make().content_hash

    # Identical config -> identical hash (stable, no spurious rebuilds).
    assert base.content_hash == make(
        unique_key="id", incremental_strategy="delete+insert"
    ).content_hash


def test_transform_nonexistent_target(tmp_path):
    """Targeting a model that doesn't exist should return empty results."""
    db_path = tmp_path / "test.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
    conn.execute("CREATE TABLE landing.data AS SELECT 1 AS val")

    bronze = tmp_path / "transform" / "bronze"
    bronze.mkdir(parents=True)
    (bronze / "data.sql").write_text(
        "-- config: materialized=view, schema=bronze\n"
        "-- depends_on: landing.data\n\n"
        "SELECT val FROM landing.data\n"
    )

    # Target a model that doesn't exist
    results = run_transform(conn, tmp_path / "transform", targets=["nonexistent"])
    assert results == {}

    # Target an existing model by full_name should work
    results = run_transform(conn, tmp_path / "transform", targets=["bronze.data"], force=True)
    assert results["bronze.data"] == "built"

    conn.close()

    conn.close()


def _chain_project(tmp_path):
    """A landing -> bronze -> silver chain, plus a connection to build it in."""
    db_path = tmp_path / "test.duckdb"
    conn = duckdb.connect(str(db_path))
    ensure_meta_table(conn)
    conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
    conn.execute("CREATE TABLE landing.src AS SELECT 1 AS id, 'a' AS name")

    transform_dir = tmp_path / "transform"
    (transform_dir / "bronze").mkdir(parents=True)
    (transform_dir / "silver").mkdir(parents=True)
    (transform_dir / "bronze" / "src.sql").write_text(textwrap.dedent("""\
        @config materialized=table, schema=bronze

        SELECT id, name FROM landing.src
    """))
    (transform_dir / "silver" / "enriched.sql").write_text(textwrap.dedent("""\
        @config materialized=table, schema=silver

        SELECT id, upper(name) AS name FROM bronze.src
    """))
    return conn, transform_dir, str(db_path)


def _upstream_hash(conn, model_path):
    row = conn.execute(
        "SELECT upstream_hash FROM _havn.model_state WHERE model_path = ?",
        [model_path],
    ).fetchone()
    return row[0] if row else None


def test_targeted_run_preserves_upstream_hash(tmp_path):
    """A targeted run must hash against the whole DAG, not the selection.

    Filtering the model list before building the DAG left
    ``compute_upstream_hash`` with no upstreams to hash, so it stored
    sha256("") and the next full run rebuilt an unchanged model.
    """
    conn, transform_dir, _ = _chain_project(tmp_path)
    try:
        results = run_transform(conn, transform_dir)
        assert results["silver.enriched"] == "built"
        before = _upstream_hash(conn, "silver.enriched")
        assert before

        # Nothing changed, so the targeted run should skip -- and must not
        # rewrite the stored upstream hash either way.
        results = run_transform(conn, transform_dir, targets=["silver.enriched"])
        assert results == {"silver.enriched": "skipped"}
        assert _upstream_hash(conn, "silver.enriched") == before

        # Forcing the targeted rebuild rewrites state; the hash must survive.
        run_transform(conn, transform_dir, targets=["silver.enriched"], force=True)
        assert _upstream_hash(conn, "silver.enriched") == before

        # The next full run has nothing to do.
        results = run_transform(conn, transform_dir)
        assert results == {"bronze.src": "skipped", "silver.enriched": "skipped"}
    finally:
        conn.close()


def test_targeted_run_preserves_upstream_hash_parallel(tmp_path):
    """Same contract on the parallel path, which hands workers the model map."""
    conn, transform_dir, db_path = _chain_project(tmp_path)
    try:
        run_transform(conn, transform_dir, parallel=True, db_path=db_path)
        before = _upstream_hash(conn, "silver.enriched")
        assert before

        run_transform(
            conn, transform_dir, targets=["silver.enriched"],
            force=True, parallel=True, db_path=db_path,
        )
        assert _upstream_hash(conn, "silver.enriched") == before

        results = run_transform(conn, transform_dir, parallel=True, db_path=db_path)
        assert results == {"bronze.src": "skipped", "silver.enriched": "skipped"}
    finally:
        conn.close()


def test_upstream_change_still_rebuilds_downstream(tmp_path):
    """Hashing the full DAG must not blunt real change propagation."""
    conn, transform_dir, _ = _chain_project(tmp_path)
    try:
        run_transform(conn, transform_dir)
        (transform_dir / "bronze" / "src.sql").write_text(textwrap.dedent("""\
            @config materialized=table, schema=bronze

            SELECT id, name, 1 AS version FROM landing.src
        """))
        results = run_transform(conn, transform_dir)
        assert results["bronze.src"] == "built"
        assert results["silver.enriched"] == "built"
    finally:
        conn.close()


# --- Cached AST ---------------------------------------------------------


def _make_model(query="SELECT id FROM bronze.src", **kwargs):
    defaults = dict(
        path=Path("m.sql"), name="m", schema="silver", full_name="silver.m",
        sql="", query=query, materialized="view", depends_on=["bronze.src"],
    )
    defaults.update(kwargs)
    return SQLModel(**defaults)


def test_model_ast_is_cached():
    model = _make_model()
    assert model.ast is not None
    assert model.ast is model.ast


def test_model_ast_stays_out_of_equality_and_hash():
    """The AST must not leak into dataclass equality or the content hash."""
    a = _make_model()
    b = _make_model()
    _ = a.ast  # populate one side's cache only
    assert a == b
    assert a.content_hash == b.content_hash


def test_model_ast_none_for_unparseable_sql():
    model = _make_model(query="THIS IS NOT VALID SQL AT ALL")
    assert model.ast is None
    assert model.parse_error


def test_duplicate_model_names_are_rejected(tmp_path):
    """Two files producing one name used to make build_dag drop one silently."""
    from havn.engine.transform.discovery import DuplicateModelError

    transform_dir = tmp_path / "transform"
    (transform_dir / "bronze").mkdir(parents=True)
    (transform_dir / "silver").mkdir(parents=True)
    (transform_dir / "bronze" / "orders.sql").write_text(
        "@config materialized=table, schema=gold\n\nSELECT 1 AS id\n"
    )
    (transform_dir / "silver" / "orders.sql").write_text(
        "@config materialized=table, schema=gold\n\nSELECT 2 AS id\n"
    )

    with pytest.raises(DuplicateModelError) as exc:
        discover_models(transform_dir)

    message = str(exc.value)
    assert "gold.orders" in message
    assert str(transform_dir / "bronze" / "orders.sql") in message
    assert str(transform_dir / "silver" / "orders.sql") in message


def test_same_name_in_different_schemas_is_fine(tmp_path):
    transform_dir = tmp_path / "transform"
    (transform_dir / "bronze").mkdir(parents=True)
    (transform_dir / "silver").mkdir(parents=True)
    (transform_dir / "bronze" / "orders.sql").write_text("SELECT 1 AS id\n")
    (transform_dir / "silver" / "orders.sql").write_text("SELECT 2 AS id\n")

    names = {m.full_name for m in discover_models(transform_dir)}
    assert names == {"bronze.orders", "silver.orders"}


def test_duplicate_model_error_is_a_value_error(tmp_path):
    """Callers already catching ValueError from discovery keep working."""
    from havn.engine.transform.discovery import DuplicateModelError

    assert issubclass(DuplicateModelError, ValueError)


def test_sql_parsed_once_per_pass(tmp_path, monkeypatch):
    """Discovery, validation and lineage share one parse per model.

    Each of them used to call ``sqlglot.parse_one`` on the same SQL.
    """
    import sqlglot

    from havn.engine.transform import extract_column_lineage, validate_models

    bronze = tmp_path / "transform" / "bronze"
    bronze.mkdir(parents=True)
    (bronze / "src.sql").write_text(
        "@config materialized=view, schema=bronze\n\n"
        "SELECT id, name FROM landing.src\n"
    )

    # sqlglot imports its duckdb dialect lazily, and that module parses a
    # dozen helper expressions at import time. Load it before counting, or
    # those land in `calls` and the count measures sqlglot, not havn.
    sqlglot.parse_one("SELECT 1", dialect="duckdb")

    calls = []
    real_parse_one = sqlglot.parse_one

    def counting_parse_one(sql, *args, **kwargs):
        calls.append(sql)
        return real_parse_one(sql, *args, **kwargs)

    monkeypatch.setattr(sqlglot, "parse_one", counting_parse_one)

    models = discover_models(tmp_path / "transform")
    assert len(models) == 1
    validate_models(None, models)
    extract_column_lineage(models[0])

    # Only parses of the model's own SQL count. sqlglot also parses bare
    # identifiers out of the schema mapping while qualifying, which is its
    # business, not a second parse of the model.
    model_parses = [sql for sql in calls if "landing.src" in str(sql)]
    assert len(model_parses) == 1, calls


# ---------------------------------------------------------------------------
# Name case, hash normalisation, macro fingerprints
# ---------------------------------------------------------------------------


def test_mixed_case_file_names_keep_their_edges(tmp_path):
    """`Customers.sql` and `FROM silver.Customers` must be one node.

    The file name kept its case while auto-extracted refs were lowercased,
    so the edge was lost and gold.report was ordered first.
    """
    t = tmp_path / "transform"
    (t / "silver").mkdir(parents=True)
    (t / "gold").mkdir()
    (t / "silver" / "Customers.sql").write_text("SELECT 1 AS id\n")
    (t / "gold" / "report.sql").write_text("SELECT * FROM silver.Customers\n")
    models = discover_models(t)
    assert {m.full_name for m in models} == {"silver.customers", "gold.report"}
    assert [m.full_name for m in build_dag(models)] == ["silver.customers", "gold.report"]


def test_depends_on_is_case_insensitive(tmp_path):
    t = tmp_path / "transform"
    (t / "silver").mkdir(parents=True)
    (t / "silver" / "a.sql").write_text(
        "@config materialized=table\n@depends_on Silver.Z\n"
        "SELECT * FROM query_table('silver.z')\n"
    )
    (t / "silver" / "z.sql").write_text("@config materialized=table\nSELECT 1 AS x\n")
    models = discover_models(t)
    assert [m.depends_on for m in models if m.name == "a"] == [["silver.z"]]
    assert [m.full_name for m in build_dag(models)] == ["silver.z", "silver.a"]


def test_whitespace_inside_a_literal_changes_the_hash():
    from havn.engine.transform.models import hash_content

    assert hash_content("SELECT 'a  b' AS v") != hash_content("SELECT 'a b' AS v")
    assert hash_content('SELECT 1 AS "my  col"') != hash_content('SELECT 1 AS "my col"')
    # Outside quotes (comments included) whitespace still does not matter.
    assert hash_content("SELECT  1\n\tFROM t -- it's  x\n") == hash_content("SELECT 1 FROM t -- it's x")


@pytest.mark.parametrize("sql", [
    "SELECT  a,\n  b FROM t WHERE x = 'one two'",
    "-- customer's orders\nSELECT\n    'x' AS y\n  FROM   t",
    "/* multi\n   line */ SELECT \"Col A\" FROM t WHERE s = 'it''s'",
])
def test_hash_is_unchanged_for_queries_without_whitespace_runs_in_literals(sql):
    """Upgrading must not rebuild every model: the old rule collapsed all
    whitespace, and the new one agrees whenever literals hold single spaces."""
    import hashlib
    import re

    from havn.engine.transform.models import hash_content

    old = hashlib.sha256(re.sub(r"\s+", " ", sql.strip()).encode()).hexdigest()[:16]
    assert hash_content(sql) == old


def test_literal_whitespace_edit_rebuilds(tmp_path):
    transform_dir = tmp_path / "transform"
    (transform_dir / "silver").mkdir(parents=True)
    db = duckdb.connect(str(tmp_path / "w.duckdb"))
    (transform_dir / "silver" / "m.sql").write_text("@config materialized=table\nSELECT 'a  b' AS v")
    run_transform(db, transform_dir)
    (transform_dir / "silver" / "m.sql").write_text("@config materialized=table\nSELECT 'a b' AS v")
    assert run_transform(db, transform_dir)["silver.m"] == "built"
    assert db.execute("SELECT v FROM silver.m").fetchone() == ("a b",)


def test_macro_edit_rebuilds_only_the_models_that_call_it(tmp_path):
    from havn.engine.transform import discover_all_models

    (tmp_path / "project.yml").write_text("name: t\n")
    (tmp_path / "macros").mkdir()
    macro_file = tmp_path / "macros" / "m.py"
    macro_file.write_text("def tax(x: float) -> float:\n    return x * 1.25\n")
    t = tmp_path / "transform"
    (t / "gold").mkdir(parents=True)
    (t / "gold" / "taxed.sql").write_text("@config materialized=table\nSELECT tax(100.0) AS v\n")
    (t / "gold" / "plain.sql").write_text("@config materialized=table\nSELECT 1 AS v\n")

    def hashes():
        return {m.full_name: m.content_hash for m in discover_all_models(tmp_path)}

    before = hashes()
    # Stable across discoveries, or every run would rebuild.
    assert hashes() == before
    # A model calling no macro keeps exactly the hash it had without macros/.
    assert before["gold.plain"] == next(
        m.content_hash for m in discover_models(t) if m.name == "plain"
    )

    macro_file.write_text("def tax(x: float) -> float:\n    return x * 1.10\n")
    after = hashes()
    assert after["gold.taxed"] != before["gold.taxed"]
    assert after["gold.plain"] == before["gold.plain"]


def test_macro_fingerprint_is_per_function_and_not_transitive(tmp_path):
    """Editing one macro rebuilds only its callers; descendants of a caller
    are not marked modified (they follow in the same run via _parent_built),
    and a model calling a different macro in the same file is untouched."""
    from havn.engine.transform import discover_all_models
    from havn.engine.transform.discovery import compute_upstream_hash

    (tmp_path / "project.yml").write_text("name: t\n")
    (tmp_path / "macros").mkdir()
    macro_file = tmp_path / "macros" / "m.py"
    body = (
        "from havn import macro\n\nRATE = 1.25\n\n"
        "@macro\ndef tax(x: float) -> float:\n    return x * RATE\n\n"
        "@macro\ndef double(x: float) -> float:\n    return x * {k}\n"
    )
    macro_file.write_text(body.format(k=2))
    t = tmp_path / "transform"
    (t / "silver").mkdir(parents=True)
    (t / "gold").mkdir()
    (t / "silver" / "taxed.sql").write_text("@config materialized=table\nSELECT tax(100.0) AS v\n")
    (t / "silver" / "doubled.sql").write_text("@config materialized=table\nSELECT double(1.0) AS v\n")
    (t / "gold" / "report.sql").write_text("@config materialized=table\nSELECT * FROM silver.doubled\n")

    def hashes():
        models = build_dag(discover_all_models(tmp_path))
        by_name = {m.full_name: m for m in models}
        for m in models:
            m.upstream_hash = compute_upstream_hash(m, by_name)
        return {m.full_name: (m.content_hash, m.upstream_hash) for m in models}

    before = hashes()
    macro_file.write_text(body.format(k=3))
    after = hashes()
    assert after["silver.doubled"][0] != before["silver.doubled"][0]
    assert after["silver.taxed"] == before["silver.taxed"]
    assert after["gold.report"] == before["gold.report"]

    # A shared constant counts for the function that uses it.
    macro_file.write_text(body.format(k=3).replace("RATE = 1.25", "RATE = 1.1"))
    again = hashes()
    assert again["silver.taxed"][0] != after["silver.taxed"][0]
    assert again["silver.doubled"] == after["silver.doubled"]

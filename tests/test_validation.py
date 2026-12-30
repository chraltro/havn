"""Tests for compile-time SQL validation and impact analysis."""

from __future__ import annotations

import textwrap
from pathlib import Path

import duckdb
import pytest

from havn.engine.transform import (
    SQLModel,
    discover_models,
    impact_analysis,
    validate_models,
)


class TestValidation:
    def test_validate_valid_models(self, db, transform_dir):
        db.execute("CREATE TABLE landing.data AS SELECT 1 AS id, 'test' AS name")
        (transform_dir / "bronze" / "data.sql").write_text(textwrap.dedent("""\
            -- config: materialized=table, schema=bronze
            -- depends_on: landing.data

            SELECT id, name FROM landing.data
        """))
        models = discover_models(transform_dir)
        errors = validate_models(db, models)
        assert len(errors) == 0

    def test_a_directive_behind_a_comment_is_pointed_out(self, transform_dir):
        (transform_dir / "bronze" / "people.sql").write_text(textwrap.dedent("""\
            @config materialized=table
            -- @pii email
            --@assert row_count > 0
            -- @pii phone
            -- reach me @config or @pii in the chat
            SELECT 'a@b.no' AS email
        """))
        found = validate_models(None, discover_models(transform_dir))
        assert [(e.severity, e.message.split("`")[1]) for e in found] == [("warning", "-- @pii"), ("warning", "-- @assert")]

    def test_validate_bad_sql(self, transform_dir):
        (transform_dir / "bronze" / "bad.sql").write_text(textwrap.dedent("""\
            -- config: materialized=table, schema=bronze

            SELECTT id FRUM landing.data WHEREE
        """))
        models = discover_models(transform_dir)
        errors = validate_models(None, models)
        parse_errors = [e for e in errors if "parse error" in e.message.lower()]
        assert len(parse_errors) >= 1

    def test_validate_missing_table(self, db, transform_dir):
        (transform_dir / "bronze" / "missing.sql").write_text(textwrap.dedent("""\
            -- config: materialized=table, schema=bronze
            -- depends_on: landing.nonexistent

            SELECT id FROM landing.nonexistent
        """))
        models = discover_models(transform_dir)
        errors = validate_models(db, models)
        table_errors = [e for e in errors if "does not exist" in e.message]
        assert len(table_errors) >= 1

    def test_validate_bad_column(self, db, transform_dir):
        """Qualified column reference to a non-existent column should be caught."""
        db.execute("CREATE TABLE landing.users AS SELECT 1 AS id, 'alice' AS name")
        (transform_dir / "bronze" / "users.sql").write_text(textwrap.dedent("""\
            -- config: materialized=table, schema=bronze
            -- depends_on: landing.users

            SELECT u.id, u.nonexistent_column FROM landing.users u
        """))
        models = discover_models(transform_dir)
        errors = validate_models(db, models)
        col_errors = [e for e in errors if "not found" in e.message.lower()]
        assert len(col_errors) >= 1

    def test_validate_no_false_positive_on_cte_columns(self, db, transform_dir):
        """CTE-internal columns must not be looked up against source tables."""
        db.execute("CREATE TABLE landing.txns AS SELECT 1 AS account_id, 100.0 AS value_nok")
        (transform_dir / "silver" / "flows.sql").write_text(textwrap.dedent("""\
            -- config: materialized=table, schema=silver
            -- depends_on: landing.txns

            WITH flows AS (
                SELECT account_id, SUM(value_nok) AS inflow_nok
                FROM landing.txns
                GROUP BY 1
            )
            SELECT f.account_id, f.inflow_nok FROM flows f
        """))
        models = discover_models(transform_dir)
        errors = validate_models(db, models)
        # No "Column 'inflow_nok' not found" errors should fire — it is a CTE column.
        bad = [e for e in errors if "inflow_nok" in e.message and "not found" in e.message.lower()]
        assert bad == [], bad

    def test_validate_no_false_positive_on_star_alias(self, db, transform_dir):
        """`SELECT b.*` must not be flagged as a missing '*' column."""
        db.execute("CREATE TABLE landing.events AS SELECT 1 AS id, 'x' AS kind")
        (transform_dir / "bronze" / "passthrough.sql").write_text(textwrap.dedent("""\
            -- config: materialized=view, schema=bronze
            -- depends_on: landing.events

            SELECT b.* FROM landing.events b
        """))
        models = discover_models(transform_dir)
        errors = validate_models(db, models)
        bad = [e for e in errors if "'*'" in e.message]
        assert bad == [], bad

    def test_validate_cte_column_typo_still_caught(self, db, transform_dir):
        """When a CTE's columns are inferable, referencing a missing one errors."""
        db.execute("CREATE TABLE landing.txns AS SELECT 1 AS account_id, 100.0 AS value_nok")
        (transform_dir / "silver" / "flows_typo.sql").write_text(textwrap.dedent("""\
            -- config: materialized=table, schema=silver
            -- depends_on: landing.txns

            WITH flows AS (
                SELECT account_id, SUM(value_nok) AS inflow_nok
                FROM landing.txns
                GROUP BY 1
            )
            SELECT f.account_id, f.inflowww_nok FROM flows f
        """))
        models = discover_models(transform_dir)
        errors = validate_models(db, models)
        bad = [
            e for e in errors
            if "inflowww_nok" in e.message and "not found" in e.message.lower()
        ]
        assert len(bad) >= 1, errors

    def test_validate_select_star_in_cte_not_falsely_flagged(self, db, transform_dir):
        """A CTE with `SELECT *` exposes columns we can't enumerate; downstream
        column refs against that CTE must not error."""
        db.execute("CREATE TABLE landing.events AS SELECT 1 AS id, 'x' AS kind")
        (transform_dir / "silver" / "passthrough.sql").write_text(textwrap.dedent("""\
            -- config: materialized=table, schema=silver
            -- depends_on: landing.events

            WITH all_events AS (
                SELECT * FROM landing.events
            )
            SELECT a.id, a.kind, a.something_we_cant_verify FROM all_events a
        """))
        models = discover_models(transform_dir)
        errors = validate_models(db, models)
        # We don't know the CTE's column list (SELECT *), so we must not
        # falsely flag any downstream column ref as missing.
        bad = [e for e in errors if "not found" in e.message.lower()]
        assert bad == [], bad

    def test_validate_recursive_cte_does_not_loop(self, db, transform_dir):
        """A WITH RECURSIVE CTE must not crash or infinite-loop the validator."""
        (transform_dir / "silver" / "recursive.sql").write_text(textwrap.dedent("""\
            -- config: materialized=table, schema=silver

            WITH RECURSIVE counter(n) AS (
                SELECT 1
                UNION ALL
                SELECT n + 1 FROM counter WHERE n < 5
            )
            SELECT n FROM counter
        """))
        models = discover_models(transform_dir)
        # Just verify it doesn't blow up; the result may be empty or have
        # warnings but the validator itself must terminate.
        validate_models(db, models)

    def test_validate_model_references_other_model(self, db, transform_dir):
        """Referencing another model (not yet built) should not error."""
        (transform_dir / "bronze" / "a.sql").write_text(textwrap.dedent("""\
            -- config: materialized=table, schema=bronze

            SELECT 1 AS id
        """))
        (transform_dir / "silver" / "b.sql").write_text(textwrap.dedent("""\
            -- config: materialized=table, schema=silver
            -- depends_on: bronze.a

            SELECT id FROM bronze.a
        """))
        models = discover_models(transform_dir)
        errors = validate_models(db, models)
        # bronze.a is a known model name, so it should not error
        table_errors = [e for e in errors if "bronze.a" in e.message and "does not exist" in e.message]
        assert len(table_errors) == 0

    def test_validate_no_connection(self, transform_dir):
        """Validation without a connection should still check SQL parsing."""
        (transform_dir / "bronze" / "ok.sql").write_text("SELECT 1 AS id\n")
        models = discover_models(transform_dir)
        errors = validate_models(None, models)
        assert len(errors) == 0


    def test_validate_depends_on_missing_from_dag_and_catalog(self, db, transform_dir):
        """depends_on references that don't exist in DAG or catalog should error."""
        (transform_dir / "bronze" / "orphan.sql").write_text(textwrap.dedent("""\
            -- config: materialized=table, schema=bronze
            -- depends_on: staging.ghost_table

            SELECT 1 AS id
        """))
        models = discover_models(transform_dir)
        errors = validate_models(db, models)
        dep_errors = [e for e in errors if "ghost_table" in e.message and e.severity == "error"]
        assert len(dep_errors) >= 1

    @pytest.mark.parametrize("strategy", ["delete+insert", "merge"])
    def test_validate_incremental_no_unique_key_and_no_filter_is_an_error(self, strategy):
        """Nothing to replace by and nothing that bounds the read: every run adds every row again."""
        model = SQLModel(
            path=Path("inc.sql"), name="inc", schema="silver", full_name="silver.inc",
            sql="", query="SELECT 1 AS id", materialized="incremental",
            depends_on=[], incremental_strategy=strategy, unique_key=None,
        )
        found = [e for e in validate_models(None, [model]) if "unique_key" in e.message]
        assert [e.severity for e in found] == ["error"]

    @pytest.mark.parametrize("strategy", ["delete+insert", "merge"])
    def test_validate_incremental_no_unique_key_with_a_watermark_warns(self, strategy):
        model = SQLModel(
            path=Path("inc.sql"), name="inc", schema="silver", full_name="silver.inc",
            sql="", query="SELECT 1 AS id", materialized="incremental",
            depends_on=[], incremental_strategy=strategy, unique_key=None, watermark="id",
        )
        found = [e for e in validate_models(None, [model]) if "unique_key" in e.message]
        assert [e.severity for e in found] == ["warning"]

    def test_validate_incremental_with_unique_key_ok(self):
        """Incremental model with unique_key set should not warn."""
        model = SQLModel(
            path=Path("inc.sql"), name="inc", schema="silver", full_name="silver.inc",
            sql="", query="SELECT 1 AS id", materialized="incremental",
            depends_on=[], incremental_strategy="delete+insert", unique_key="id",
        )
        errors = validate_models(None, [model])
        warnings = [e for e in errors if "unique_key" in e.message]
        assert len(warnings) == 0

    def test_validate_incremental_append_no_unique_key_ok(self):
        """Incremental model with append strategy needs no unique_key."""
        model = SQLModel(
            path=Path("inc.sql"), name="inc", schema="silver", full_name="silver.inc",
            sql="", query="SELECT 1 AS id", materialized="incremental",
            depends_on=[], incremental_strategy="append", unique_key=None,
        )
        errors = validate_models(None, [model])
        warnings = [e for e in errors if "unique_key" in e.message]
        assert len(warnings) == 0

    def test_validate_model_writes_to_landing_schema_errors(self):
        """Model targeting a landing schema should produce an error."""
        model = SQLModel(
            path=Path("bad.sql"), name="bad", schema="landing", full_name="landing.bad",
            sql="", query="SELECT 1 AS id", materialized="table", depends_on=[],
        )
        errors = validate_models(None, [model])
        landing_errors = [e for e in errors if e.severity == "error" and "landing" in e.message]
        assert len(landing_errors) >= 1

    def test_validate_model_writes_to_custom_landing_schema_errors(self):
        """Model targeting a custom landing schema should error."""
        model = SQLModel(
            path=Path("bad.sql"), name="bad", schema="raw_data", full_name="raw_data.bad",
            sql="", query="SELECT 1 AS id", materialized="table", depends_on=[],
        )
        errors = validate_models(None, [model], landing_schemas={"raw_data"})
        landing_errors = [e for e in errors if e.severity == "error" and "raw_data" in e.message]
        assert len(landing_errors) >= 1

    def test_validate_model_in_bronze_schema_ok(self):
        """Model in bronze schema should not trigger landing-schema error."""
        model = SQLModel(
            path=Path("ok.sql"), name="ok", schema="bronze", full_name="bronze.ok",
            sql="", query="SELECT 1 AS id", materialized="table", depends_on=[],
        )
        errors = validate_models(None, [model])
        landing_errors = [e for e in errors if "landing" in e.message.lower() and "overwrite" in e.message.lower()]
        assert len(landing_errors) == 0


class TestImpactAnalysis:
    def test_basic_impact(self):
        models = [
            SQLModel(
                path=Path("a.sql"), name="a", schema="bronze", full_name="bronze.a",
                sql="", query="SELECT 1", materialized="table", depends_on=[],
            ),
            SQLModel(
                path=Path("b.sql"), name="b", schema="silver", full_name="silver.b",
                sql="", query="SELECT 1", materialized="table",
                depends_on=["bronze.a"],
            ),
            SQLModel(
                path=Path("c.sql"), name="c", schema="gold", full_name="gold.c",
                sql="", query="SELECT 1", materialized="table",
                depends_on=["silver.b"],
            ),
        ]
        result = impact_analysis(models, "bronze.a")
        assert "silver.b" in result["downstream_models"]
        assert "gold.c" in result["downstream_models"]
        assert len(result["downstream_models"]) == 2

    def test_impact_no_downstream(self):
        models = [
            SQLModel(
                path=Path("a.sql"), name="a", schema="gold", full_name="gold.a",
                sql="", query="SELECT 1", materialized="table", depends_on=[],
            ),
        ]
        result = impact_analysis(models, "gold.a")
        assert result["downstream_models"] == []

    def test_impact_chain(self):
        models = [
            SQLModel(path=Path("a.sql"), name="a", schema="bronze", full_name="bronze.a",
                     sql="", query="SELECT 1", materialized="table", depends_on=[]),
            SQLModel(path=Path("b.sql"), name="b", schema="silver", full_name="silver.b",
                     sql="", query="SELECT 1", materialized="table", depends_on=["bronze.a"]),
            SQLModel(path=Path("c.sql"), name="c", schema="gold", full_name="gold.c",
                     sql="", query="SELECT 1", materialized="table", depends_on=["silver.b"]),
        ]
        result = impact_analysis(models, "bronze.a")
        chain = result["impact_chain"]
        assert "bronze.a" in chain
        assert "silver.b" in chain["bronze.a"]
        assert "silver.b" in chain
        assert "gold.c" in chain["silver.b"]

    def test_impact_with_column(self, db):
        db.execute("CREATE SCHEMA IF NOT EXISTS bronze")
        db.execute("CREATE TABLE bronze.src AS SELECT 1 AS id, 'x' AS name")

        models = [
            SQLModel(path=Path("a.sql"), name="src", schema="bronze", full_name="bronze.src",
                     sql="", query="SELECT 1 AS id, 'x' AS name", materialized="table", depends_on=[]),
            SQLModel(path=Path("b.sql"), name="users", schema="silver", full_name="silver.users",
                     sql="", query="SELECT s.id, s.name FROM bronze.src s",
                     materialized="table", depends_on=["bronze.src"]),
        ]
        result = impact_analysis(models, "bronze.src", column="name", conn=db)
        assert result["column"] == "name"
        affected = result["affected_columns"]
        assert any(a["model"] == "silver.users" and a["column"] == "name" for a in affected)

    def test_projection_hits_are_labelled_select(self, db):
        """Every hit carries the clause it was found in."""
        db.execute("CREATE SCHEMA IF NOT EXISTS bronze")
        db.execute("CREATE TABLE bronze.src AS SELECT 1 AS id, 'x' AS name")

        models = [
            SQLModel(path=Path("a.sql"), name="src", schema="bronze", full_name="bronze.src",
                     sql="", query="SELECT 1 AS id, 'x' AS name", materialized="table", depends_on=[]),
            SQLModel(path=Path("b.sql"), name="users", schema="silver", full_name="silver.users",
                     sql="", query="SELECT s.name AS label FROM bronze.src s",
                     materialized="table", depends_on=["bronze.src"]),
        ]
        result = impact_analysis(models, "bronze.src", column="name", conn=db)
        assert result["affected_columns"] == [
            {"model": "silver.users", "column": "label", "clause": "select"}
        ]

    def _filter_models(self, db, downstream_query: str):
        db.execute("CREATE SCHEMA IF NOT EXISTS bronze")
        db.execute(
            "CREATE TABLE bronze.src AS SELECT 1 AS id, 'x' AS name, 'eu' AS region"
        )
        db.execute("CREATE TABLE bronze.other AS SELECT 1 AS id, 'x' AS name")
        return [
            SQLModel(path=Path("a.sql"), name="src", schema="bronze", full_name="bronze.src",
                     sql="", query="SELECT 1 AS id, 'x' AS name, 'eu' AS region",
                     materialized="table", depends_on=[]),
            SQLModel(path=Path("o.sql"), name="other", schema="bronze", full_name="bronze.other",
                     sql="", query="SELECT 1 AS id, 'x' AS name",
                     materialized="table", depends_on=[]),
            SQLModel(path=Path("b.sql"), name="users", schema="silver", full_name="silver.users",
                     sql="", query=downstream_query, materialized="table",
                     depends_on=["bronze.src", "bronze.other"]),
        ]

    def test_where_only_column_is_affected(self, db):
        """A column that only ever appears in a WHERE still shows up."""
        models = self._filter_models(
            db, "SELECT s.id FROM bronze.src s WHERE s.name = 'x'"
        )
        result = impact_analysis(models, "bronze.src", column="name", conn=db)
        assert result["affected_columns"] == [
            {"model": "silver.users", "column": "name", "clause": "where"}
        ]

    def test_join_only_column_is_affected(self, db):
        """A join key that feeds no output column is still an impact."""
        models = self._filter_models(
            db,
            "SELECT s.id FROM bronze.src s "
            "JOIN bronze.other o ON s.name = o.name",
        )
        result = impact_analysis(models, "bronze.src", column="name", conn=db)
        assert result["affected_columns"] == [
            {"model": "silver.users", "column": "name", "clause": "join"}
        ]

    def test_group_by_only_column_is_affected(self, db):
        """Grouping on a column counts, even when it is not projected."""
        models = self._filter_models(
            db,
            "SELECT COUNT(*) AS n FROM bronze.src s GROUP BY s.region",
        )
        result = impact_analysis(models, "bronze.src", column="region", conn=db)
        assert result["affected_columns"] == [
            {"model": "silver.users", "column": "region", "clause": "group"}
        ]

    def test_repeated_mentions_in_one_clause_report_once(self, db):
        """Three mentions in the same WHERE are one reason, not three."""
        models = self._filter_models(
            db,
            "SELECT s.id FROM bronze.src s "
            "WHERE s.name = 'x' OR s.name = 'y' OR s.name = 'z'",
        )
        result = impact_analysis(models, "bronze.src", column="name", conn=db)
        assert len(result["affected_columns"]) == 1

    def test_unrelated_column_is_not_affected(self, db):
        """A filter on another table's column of the same name is not a hit."""
        models = self._filter_models(
            db, "SELECT s.id FROM bronze.src s, bronze.other o WHERE o.name = 'x'"
        )
        result = impact_analysis(models, "bronze.src", column="name", conn=db)
        assert result["affected_columns"] == []

    def test_impact_diamond_dependency(self):
        """Diamond dependency: A -> B, A -> C, B -> D, C -> D."""
        models = [
            SQLModel(path=Path("a.sql"), name="a", schema="bronze", full_name="bronze.a",
                     sql="", query="SELECT 1", materialized="table", depends_on=[]),
            SQLModel(path=Path("b.sql"), name="b", schema="silver", full_name="silver.b",
                     sql="", query="SELECT 1", materialized="table", depends_on=["bronze.a"]),
            SQLModel(path=Path("c.sql"), name="c", schema="silver", full_name="silver.c",
                     sql="", query="SELECT 1", materialized="table", depends_on=["bronze.a"]),
            SQLModel(path=Path("d.sql"), name="d", schema="gold", full_name="gold.d",
                     sql="", query="SELECT 1", materialized="table",
                     depends_on=["silver.b", "silver.c"]),
        ]
        result = impact_analysis(models, "bronze.a")
        assert set(result["downstream_models"]) == {"silver.b", "silver.c", "gold.d"}


class TestConfigKeyValidation:
    """Unknown `@config` keys used to be dropped without a word."""

    def _discover(self, tmp_path, header):
        gold = tmp_path / "transform" / "gold"
        gold.mkdir(parents=True)
        (gold / "m.sql").write_text(f"{header}\n\nSELECT 1 AS id\n")
        return discover_models(tmp_path / "transform")

    def test_unknown_key_is_an_error_with_a_suggestion(self, tmp_path):
        models = self._discover(tmp_path, "@config materialised=table, schema=gold")
        errors = validate_models(None, models)
        unknown = [e for e in errors if "Unknown @config key" in e.message]
        assert len(unknown) == 1
        assert unknown[0].severity == "error"
        assert "'materialised'" in unknown[0].message
        assert "Did you mean 'materialized'?" in unknown[0].message

    def test_unknown_key_without_a_near_match(self, tmp_path):
        models = self._discover(tmp_path, "@config schema=gold, cluster_by=region")
        errors = validate_models(None, models)
        unknown = [e for e in errors if "Unknown @config key" in e.message]
        assert len(unknown) == 1
        assert "'cluster_by'" in unknown[0].message
        assert "Did you mean" not in unknown[0].message
        assert "Known keys:" in unknown[0].message

    def test_known_keys_pass(self, tmp_path):
        models = self._discover(
            tmp_path,
            "@config materialized=incremental, schema=gold, unique_key=id, "
            "incremental_strategy=merge, partition_by=id, watermark=id, "
            "on_schema_change=sync_all_columns",
        )
        errors = validate_models(None, models)
        assert not [e for e in errors if "@config" in e.message]
        assert not [e for e in errors if "materialization" in e.message]

    def test_legacy_header_is_validated_too(self, tmp_path):
        models = self._discover(tmp_path, "-- config: materialised=table, schema=gold")
        errors = validate_models(None, models)
        assert [e for e in errors if "Unknown @config key" in e.message]

    def test_unknown_materialization_is_an_error(self, tmp_path):
        models = self._discover(tmp_path, "@config materialized=tabel, schema=gold")
        errors = validate_models(None, models)
        bad = [e for e in errors if "Unknown materialization" in e.message]
        assert len(bad) == 1
        assert bad[0].severity == "error"
        assert "Did you mean 'table'?" in bad[0].message

    def test_unsupported_materialization_without_a_near_match(self, tmp_path):
        models = self._discover(tmp_path, "@config materialized=parquet, schema=gold")
        errors = validate_models(None, models)
        bad = [e for e in errors if "Unknown materialization" in e.message]
        assert len(bad) == 1
        assert (
            "Supported: ephemeral, incremental, snapshot, table, view."
            in bad[0].message
        )

    def test_snapshot_is_a_supported_materialization(self, tmp_path):
        models = self._discover(
            tmp_path, "@config materialized=snapshot, unique_key=id, schema=gold"
        )
        errors = validate_models(None, models)
        assert not [e for e in errors if "Unknown materialization" in e.message]

    def test_ephemeral_is_a_supported_materialization(self, tmp_path):
        models = self._discover(tmp_path, "@config materialized=ephemeral, schema=gold")
        errors = validate_models(None, models)
        assert not [e for e in errors if "Unknown materialization" in e.message]

    def test_incremental_keys_on_a_table_warn_and_do_not_fail(self, tmp_path):
        models = self._discover(
            tmp_path,
            "@config materialized=table, schema=gold, "
            "incremental_strategy=delete+insert, unique_key=id",
        )
        errors = validate_models(None, models)
        ignored = [e for e in errors if "no effect unless materialized=incremental" in e.message]
        assert [e.severity for e in ignored] == ["warning"]
        assert "incremental_strategy" in ignored[0].message
        assert "'table'" in ignored[0].message
        # unique_key stays quiet: snapshots, live models and Python-model diffs read it.
        assert not [e for e in errors if "unique_key" in e.message]
        assert not [e for e in errors if e.severity == "error"]

    @pytest.mark.parametrize("header", [
        "@config materialized=view, schema=gold, incremental_filter=id > 0",
        "@config materialized=table, schema=gold, partition_by=id",
        "@config materialized=table, schema=gold, watermark=id",
    ])
    def test_each_ignored_incremental_key_is_named(self, tmp_path, header):
        key = header.split(", ")[-1].split("=")[0]
        errors = validate_models(None, self._discover(tmp_path, header))
        ignored = [e for e in errors if "no effect unless materialized=incremental" in e.message]
        assert len(ignored) == 1 and f"{key}=" in ignored[0].message
        assert ignored[0].severity == "warning"

    @pytest.mark.parametrize("header", [
        "@config materialized=incremental, schema=gold, unique_key=id, incremental_strategy=merge",
        "@config materialized=snapshot, schema=gold, unique_key=id",
    ])
    def test_keys_that_are_read_do_not_warn(self, tmp_path, header):
        errors = validate_models(None, self._discover(tmp_path, header))
        assert not [e for e in errors if "no effect unless" in e.message]

class TestAmbiguousColumnScope:
    """An unqualified column is ambiguous only where it is actually ambiguous."""

    CATALOG = {
        "silver.a": {"person_key", "amount"},
        "silver.b": {"person_key", "note"},
    }

    def _validate(self, tmp_path, sql):
        from havn.engine.transform.analysis import validate_models
        from havn.engine.transform.models import SQLModel

        model = SQLModel(
            path=tmp_path / "target.sql",
            name="target",
            schema="gold",
            full_name="gold.target",
            sql=sql,
            query=sql,
            materialized="table",
            depends_on=["silver.a", "silver.b"],
        )
        return validate_models(
            None,
            [model],
            known_tables=set(self.CATALOG),
            source_columns=self.CATALOG,
        )

    def test_cte_over_one_table_is_not_ambiguous(self, tmp_path):
        """person_key is in both upstreams but each CTE reads only one.

        The checker used to compare every unqualified column against the
        model's whole dependency list, so a column that resolves cleanly
        inside its own CTE was reported ambiguous -- once per mention.
        """
        sql = (
            "WITH left_side AS (SELECT person_key, amount FROM silver.a), "
            "right_side AS (SELECT person_key, note FROM silver.b) "
            "SELECT l.person_key, l.amount, r.note "
            "FROM left_side l JOIN right_side r ON l.person_key = r.person_key"
        )
        ambiguous = [e for e in self._validate(tmp_path, sql) if "Ambiguous" in e.message]
        assert ambiguous == []

    def test_a_column_a_join_makes_one_of_is_not_ambiguous(self, tmp_path):
        for join in ("JOIN silver.b USING (person_key)", "NATURAL JOIN silver.b"):
            assert [e.message for e in self._validate(tmp_path, f"SELECT person_key, amount, note FROM silver.a {join}") if "Ambiguous" in e.message] == []

    def test_genuinely_ambiguous_column_is_reported_once(self, tmp_path):
        """A join of two tables sharing the column still warns -- exactly once."""
        sql = (
            "SELECT person_key, amount, note "
            "FROM silver.a JOIN silver.b ON silver.a.amount = silver.b.note "
            "ORDER BY person_key"
        )
        ambiguous = [
            e for e in self._validate(tmp_path, sql)
            if "Ambiguous column 'person_key'" in e.message
        ]
        assert len(ambiguous) == 1
        assert "silver.a, silver.b" in ambiguous[0].message


class TestTheSameAliasTwice:
    """``p`` may be one table in one CTE and another in the next."""

    SQL = (
        "@config materialized=table\n\n"
        "WITH paid AS (SELECT p.id, p.amount AS total FROM landing.payment AS p),\n"
        "late AS (SELECT p.id, p.{late} FROM paid AS p)\n"
        "SELECT p.id, p.total, s.n FROM late AS p\n"
        "INNER JOIN (SELECT p.id, COUNT(*) AS n FROM landing.payment AS p GROUP BY ALL) AS s ON p.id = s.id\n"
    )

    def _errors(self, tmp_path, late, conn):
        folder = tmp_path / "transform" / "gold"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "late.sql").write_text(self.SQL.format(late=late))
        return [e.message for e in validate_models(conn, discover_models(tmp_path / "transform"))]

    def test_each_is_checked_against_its_own(self, tmp_path):
        conn = duckdb.connect()
        conn.execute("CREATE SCHEMA landing; CREATE TABLE landing.payment (id INTEGER, amount INTEGER)")
        assert self._errors(tmp_path, "total", conn) == []
        # In ``paid`` but not in the payments, and the other way round.
        assert "Column 'amount' not found in CTE 'paid'" in self._errors(tmp_path, "amount", conn)


def test_a_column_added_upstream_in_the_same_edit_is_not_missing(tmp_path):
    folder = tmp_path / "transform" / "silver"
    folder.mkdir(parents=True)
    (folder / "up.sql").write_text("@config materialized=table\n\nSELECT 1 AS a, 2 AS b\n")
    down = folder / "down.sql"
    conn = duckdb.connect()
    conn.execute("CREATE SCHEMA silver; CREATE TABLE silver.up AS SELECT 1 AS a")
    down.write_text("@config materialized=table\n\nSELECT u.a, u.b FROM silver.up AS u\n")
    assert validate_models(conn, discover_models(tmp_path / "transform")) == []
    down.write_text("@config materialized=table\n\nSELECT u.a, u.c FROM silver.up AS u\n")
    assert [e.message for e in validate_models(conn, discover_models(tmp_path / "transform"))] == [
        "Column 'c' not found in table 'silver.up'"]

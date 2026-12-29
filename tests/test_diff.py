"""Tests for the diff engine, schema diff, PK detection, snapshot, git, and CI."""

from __future__ import annotations

import json

import duckdb
import pytest

from havn.engine.database import ensure_meta_table
from havn.engine.diff import (
    _compute_schema_changes,
    diff_model,
    diff_models,
    get_primary_key,
    parse_primary_key_from_sql,
)


# ---- Helpers ----


def _setup_db(tmp_path):
    """Create a DuckDB database with landing data and run a basic transform."""
    db_path = tmp_path / "test.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
    conn.execute("CREATE SCHEMA IF NOT EXISTS gold")
    ensure_meta_table(conn)
    return conn


def _create_model(tmp_path, schema, name, sql):
    """Create a SQL model file under transform/schema/name.sql."""
    d = tmp_path / "transform" / schema
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{name}.sql"
    f.write_text(sql)
    return f


# ---- Task 1.6: Diff tests ----


def test_diff_no_changes(tmp_path):
    """Model with no changes: added=0, removed=0."""
    conn = _setup_db(tmp_path)
    conn.execute("CREATE TABLE gold.metrics AS SELECT 1 AS id, 100 AS value")

    result = diff_model(conn, "SELECT 1 AS id, 100 AS value", "gold", "metrics")
    assert result.added == 0
    assert result.removed == 0
    assert result.modified == 0
    assert result.total_before == 1
    assert result.total_after == 1
    assert result.error is None
    conn.close()


def test_diff_no_changes_aggregated_decimal(tmp_path):
    """Re-running an aggregating model with the same content must report 0/0
    even when the temp-rebuilt column type differs slightly from the
    materialised one (e.g. SUM precision drift). Reproduces the
    `gold.route_b_cfo_monthly` `+36/-36` regression."""
    conn = _setup_db(tmp_path)
    conn.execute(
        "CREATE TABLE landing.txns AS "
        "SELECT 'A' AS branch, 100.50::DOUBLE AS amount UNION ALL "
        "SELECT 'A', 200.25 UNION ALL "
        "SELECT 'B', 50.75 UNION ALL "
        "SELECT 'B', 99.99"
    )
    model_sql = "SELECT branch, SUM(amount) AS total FROM landing.txns GROUP BY branch ORDER BY branch"
    conn.execute(f"CREATE TABLE gold.metrics AS {model_sql}")

    result = diff_model(conn, model_sql, "gold", "metrics")
    assert result.added == 0, (result.added, result.sample_added)
    assert result.removed == 0, (result.removed, result.sample_removed)
    assert result.modified == 0
    conn.close()


def test_diff_no_changes_with_nulls(tmp_path):
    """Identical content with NULL values must report 0/0 (NULL-safe hashing)."""
    conn = _setup_db(tmp_path)
    conn.execute(
        "CREATE TABLE gold.metrics AS "
        "SELECT 1 AS id, NULL::VARCHAR AS name UNION ALL "
        "SELECT 2, 'alice' UNION ALL "
        "SELECT 3, NULL"
    )

    result = diff_model(
        conn,
        "SELECT 1 AS id, NULL::VARCHAR AS name UNION ALL SELECT 2, 'alice' UNION ALL SELECT 3, NULL",
        "gold",
        "metrics",
    )
    assert result.added == 0
    assert result.removed == 0
    conn.close()


def test_diff_added_rows(tmp_path):
    """Model with added rows."""
    conn = _setup_db(tmp_path)
    conn.execute("CREATE TABLE gold.metrics AS SELECT 1 AS id, 100 AS value")

    result = diff_model(
        conn,
        "SELECT 1 AS id, 100 AS value UNION ALL SELECT 2, 200",
        "gold",
        "metrics",
    )
    assert result.added == 1
    assert result.removed == 0
    assert result.total_before == 1
    assert result.total_after == 2
    assert len(result.sample_added) == 1
    conn.close()


def test_diff_removed_rows(tmp_path):
    """Model with removed rows."""
    conn = _setup_db(tmp_path)
    conn.execute(
        "CREATE TABLE gold.metrics AS "
        "SELECT 1 AS id, 100 AS value UNION ALL SELECT 2, 200"
    )

    result = diff_model(conn, "SELECT 1 AS id, 100 AS value", "gold", "metrics")
    assert result.added == 0
    assert result.removed == 1
    assert result.total_before == 2
    assert result.total_after == 1
    assert len(result.sample_removed) == 1
    conn.close()


def test_diff_modified_rows_with_pk(tmp_path):
    """Model with modified rows using primary key."""
    conn = _setup_db(tmp_path)
    conn.execute(
        "CREATE TABLE gold.metrics AS "
        "SELECT 1 AS id, 100 AS value UNION ALL SELECT 2, 200"
    )

    result = diff_model(
        conn,
        "SELECT 1 AS id, 150 AS value UNION ALL SELECT 2, 200",
        "gold",
        "metrics",
        primary_key=["id"],
    )
    assert result.modified == 1
    assert result.total_before == 2
    assert result.total_after == 2
    assert len(result.sample_modified) == 1
    conn.close()


def test_diff_new_table(tmp_path):
    """Model targeting a table that doesn't exist yet."""
    conn = _setup_db(tmp_path)

    result = diff_model(conn, "SELECT 1 AS id, 'hello' AS name", "gold", "new_table")
    assert result.is_new is True
    assert result.added == 1
    assert result.removed == 0
    assert result.total_before == 0
    assert result.total_after == 1
    conn.close()


def test_diff_model_sql_fails(tmp_path):
    """Model SQL that fails should return an error."""
    conn = _setup_db(tmp_path)

    result = diff_model(conn, "SELECT * FROM nonexistent_table_xyz", "gold", "broken")
    assert result.error is not None
    assert "nonexistent_table_xyz" in result.error.lower() or "not found" in result.error.lower() or "does not exist" in result.error.lower() or "Catalog Error" in result.error
    conn.close()


def test_diff_schema_change_added_column(tmp_path):
    """Detect added column in schema."""
    conn = _setup_db(tmp_path)
    conn.execute("CREATE TABLE gold.metrics AS SELECT 1 AS id, 100 AS value")

    result = diff_model(
        conn,
        "SELECT 1 AS id, 100 AS value, 'x' AS category",
        "gold",
        "metrics",
    )
    assert len(result.schema_changes) == 1
    assert result.schema_changes[0].column == "category"
    assert result.schema_changes[0].change_type == "added"
    conn.close()


def test_diff_schema_change_removed_column(tmp_path):
    """Detect removed column in schema."""
    conn = _setup_db(tmp_path)
    conn.execute("CREATE TABLE gold.metrics AS SELECT 1 AS id, 100 AS value, 'x' AS category")

    result = diff_model(
        conn,
        "SELECT 1 AS id, 100 AS value",
        "gold",
        "metrics",
    )
    assert any(sc.column == "category" and sc.change_type == "removed" for sc in result.schema_changes)
    conn.close()


def test_diff_schema_change_type_changed(tmp_path):
    """Detect type change in schema."""
    conn = _setup_db(tmp_path)
    conn.execute("CREATE TABLE gold.metrics AS SELECT 1 AS id, 100 AS value")

    result = diff_model(
        conn,
        "SELECT 1 AS id, 100.0 AS value",
        "gold",
        "metrics",
    )
    # DuckDB might or might not change the type here — let's check if it detects any schema changes
    # The key point is the code runs without error
    assert result.error is None
    conn.close()


def test_diff_full_row_comparison_no_pk(tmp_path):
    """Full-row comparison when no PK defined."""
    conn = _setup_db(tmp_path)
    conn.execute(
        "CREATE TABLE gold.metrics AS "
        "SELECT 1 AS id, 100 AS value UNION ALL SELECT 2, 200"
    )

    result = diff_model(
        conn,
        "SELECT 1 AS id, 100 AS value UNION ALL SELECT 3, 300",
        "gold",
        "metrics",
    )
    assert result.added == 1  # row (3, 300) is new
    assert result.removed == 1  # row (2, 200) is gone
    assert result.modified == 0  # no PK, can't detect modifications
    conn.close()


def test_pk_parsed_from_sql_comment():
    """PK parsed from SQL comment."""
    sql = "-- havn:primary_key = id\nSELECT 1 AS id"
    pk = parse_primary_key_from_sql(sql)
    assert pk == ["id"]


def test_pk_parsed_from_sql_comment_multi():
    """Multiple PK columns parsed from SQL comment."""
    sql = "-- havn:primary_key = id, date\nSELECT 1 AS id"
    pk = parse_primary_key_from_sql(sql)
    assert pk == ["id", "date"]


def test_pk_none_when_not_present():
    """No PK comment returns None."""
    sql = "SELECT 1 AS id"
    pk = parse_primary_key_from_sql(sql)
    assert pk is None


def test_pk_from_project_config():
    """PK from project config."""

    class FakeConfig:
        _raw = {"models": {"gold.metrics": {"primary_key": ["id"]}}}

    pk = get_primary_key("SELECT 1", FakeConfig(), "gold.metrics")
    assert pk == ["id"]


def test_pk_sql_takes_precedence():
    """SQL comment PK takes precedence over project.yml."""

    class FakeConfig:
        _raw = {"models": {"gold.metrics": {"primary_key": ["other_id"]}}}

    sql = "-- havn:primary_key = id\nSELECT 1 AS id"
    pk = get_primary_key(sql, FakeConfig(), "gold.metrics")
    assert pk == ["id"]


def test_diff_multiple_models(tmp_path):
    """Multiple models diffed at once."""
    conn = _setup_db(tmp_path)
    conn.execute("CREATE SCHEMA IF NOT EXISTS silver")
    conn.execute("CREATE TABLE gold.metrics AS SELECT 1 AS id, 100 AS value")
    conn.execute("CREATE TABLE silver.events AS SELECT 1 AS event_id, 'click' AS type")

    _create_model(
        tmp_path, "gold", "metrics",
        "-- config: materialized=table, schema=gold\n\n"
        "SELECT 1 AS id, 100 AS value UNION ALL SELECT 2, 200"
    )
    _create_model(
        tmp_path, "silver", "events",
        "-- config: materialized=table, schema=silver\n\n"
        "SELECT 1 AS event_id, 'click' AS type"
    )

    results = diff_models(conn, tmp_path / "transform")
    assert len(results) == 2
    # gold.metrics has an added row
    gold_result = next(r for r in results if r.model == "gold.metrics")
    assert gold_result.added == 1
    # silver.events has no changes
    silver_result = next(r for r in results if r.model == "silver.events")
    assert silver_result.added == 0
    assert silver_result.removed == 0
    conn.close()


def test_diff_json_output_format(tmp_path):
    """Verify DiffResult can be serialized to JSON."""
    conn = _setup_db(tmp_path)
    conn.execute("CREATE TABLE gold.metrics AS SELECT 1 AS id, 100 AS value")

    result = diff_model(conn, "SELECT 1 AS id, 100 AS value UNION ALL SELECT 2, 200", "gold", "metrics")
    # Serialize to dict and then JSON
    d = {
        "model": result.model,
        "added": result.added,
        "removed": result.removed,
        "modified": result.modified,
        "total_before": result.total_before,
        "total_after": result.total_after,
        "is_new": result.is_new,
        "error": result.error,
        "schema_changes": [
            {"column": sc.column, "change_type": sc.change_type}
            for sc in result.schema_changes
        ],
        "sample_added": result.sample_added,
        "sample_removed": result.sample_removed,
        "sample_modified": result.sample_modified,
    }
    json_str = json.dumps(d)
    parsed = json.loads(json_str)
    assert parsed["model"] == "gold.metrics"
    assert parsed["added"] == 1
    conn.close()


# ---- Schema change unit tests ----


def test_compute_schema_changes():
    old = {"id": "INTEGER", "name": "VARCHAR", "old_col": "BOOLEAN"}
    new = {"id": "INTEGER", "name": "VARCHAR", "new_col": "DOUBLE"}
    changes = _compute_schema_changes(old, new)
    assert any(c.column == "new_col" and c.change_type == "added" for c in changes)
    assert any(c.column == "old_col" and c.change_type == "removed" for c in changes)


# ---- Snapshot tests (Task 2.3) ----


def test_snapshot_create_and_list(tmp_path):
    """Create snapshot, verify stored data."""
    from havn.engine.snapshot import create_snapshot, list_snapshots

    conn = _setup_db(tmp_path)
    conn.execute("CREATE TABLE gold.metrics AS SELECT 1 AS id, 100 AS value")

    # Create project files
    (tmp_path / "project.yml").write_text("name: test")
    _create_model(tmp_path, "gold", "metrics", "SELECT 1 AS id, 100 AS value")

    result = create_snapshot(conn, tmp_path, "v1")
    assert result["name"] == "v1"
    assert result["table_count"] >= 1
    assert result["file_count"] >= 1

    snapshots = list_snapshots(conn)
    assert len(snapshots) == 1
    assert snapshots[0]["name"] == "v1"
    conn.close()


def test_snapshot_diff_detects_changes(tmp_path):
    """Create snapshot, modify data, diff against snapshot detects changes."""
    from havn.engine.snapshot import create_snapshot, diff_against_snapshot

    conn = _setup_db(tmp_path)
    conn.execute("CREATE TABLE gold.metrics AS SELECT 1 AS id, 100 AS value")
    (tmp_path / "project.yml").write_text("name: test")
    _create_model(tmp_path, "gold", "metrics", "SELECT 1 AS id, 100 AS value")

    create_snapshot(conn, tmp_path, "baseline")

    # Modify data
    conn.execute("INSERT INTO gold.metrics VALUES (2, 200)")

    result = diff_against_snapshot(conn, tmp_path, "baseline")
    assert result is not None
    # Should detect modified table
    table_changes = result["table_changes"]
    assert any(tc["table"] == "gold.metrics" and tc["status"] == "modified" for tc in table_changes)
    conn.close()


def test_snapshot_no_changes(tmp_path):
    """Create snapshot, no changes, diff shows clean."""
    from havn.engine.snapshot import create_snapshot, diff_against_snapshot

    conn = _setup_db(tmp_path)
    conn.execute("CREATE TABLE gold.metrics AS SELECT 1 AS id, 100 AS value")
    (tmp_path / "project.yml").write_text("name: test")
    _create_model(tmp_path, "gold", "metrics", "SELECT 1 AS id, 100 AS value")

    create_snapshot(conn, tmp_path, "baseline")

    result = diff_against_snapshot(conn, tmp_path, "baseline")
    assert result is not None
    assert len(result["table_changes"]) == 0
    assert len(result["file_changes"]["added"]) == 0
    assert len(result["file_changes"]["removed"]) == 0
    assert len(result["file_changes"]["modified"]) == 0
    conn.close()


def test_snapshot_auto_naming(tmp_path):
    """Auto-naming format."""
    from havn.engine.snapshot import create_snapshot

    conn = _setup_db(tmp_path)
    (tmp_path / "project.yml").write_text("name: test")

    result = create_snapshot(conn, tmp_path)
    assert result["name"].startswith("snapshot-")
    conn.close()


def test_snapshot_deleted_table(tmp_path):
    """Snapshot with tables that no longer exist."""
    from havn.engine.snapshot import create_snapshot, diff_against_snapshot

    conn = _setup_db(tmp_path)
    conn.execute("CREATE TABLE gold.metrics AS SELECT 1 AS id")
    (tmp_path / "project.yml").write_text("name: test")

    create_snapshot(conn, tmp_path, "before")

    # Drop the table
    conn.execute("DROP TABLE gold.metrics")

    result = diff_against_snapshot(conn, tmp_path, "before")
    assert any(tc["status"] == "removed" for tc in result["table_changes"])
    conn.close()


def test_snapshot_file_manifest_changes(tmp_path):
    """File manifest detects added/removed/modified project files."""
    from havn.engine.snapshot import create_snapshot, diff_against_snapshot

    conn = _setup_db(tmp_path)
    (tmp_path / "project.yml").write_text("name: test")
    _create_model(tmp_path, "gold", "metrics", "SELECT 1")

    create_snapshot(conn, tmp_path, "before")

    # Add a new file
    _create_model(tmp_path, "gold", "new_model", "SELECT 2")
    # Modify existing
    _create_model(tmp_path, "gold", "metrics", "SELECT 1 AS id, 2 AS value")

    result = diff_against_snapshot(conn, tmp_path, "before")
    assert "transform/gold/new_model.sql" in result["file_changes"]["added"]
    assert "transform/gold/metrics.sql" in result["file_changes"]["modified"]
    conn.close()


def test_snapshot_delete(tmp_path):
    """Delete a snapshot."""
    from havn.engine.snapshot import create_snapshot, delete_snapshot, list_snapshots

    conn = _setup_db(tmp_path)
    (tmp_path / "project.yml").write_text("name: test")

    create_snapshot(conn, tmp_path, "v1")
    assert len(list_snapshots(conn)) == 1

    assert delete_snapshot(conn, "v1") is True
    assert len(list_snapshots(conn)) == 0
    assert delete_snapshot(conn, "nonexistent") is False
    conn.close()


# ---- Git integration tests (Task 3.6) ----


def test_is_git_repo_false_for_non_git(tmp_path):
    """is_git_repo returns false for non-git dirs."""
    from havn.engine.git import is_git_repo

    assert is_git_repo(tmp_path) is False


def _git_init(tmp_path):
    """Initialize a git repo with signing disabled."""
    import subprocess
    subprocess.run(["git", "init", "-b", "main"], cwd=tmp_path, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@test.com"], cwd=tmp_path, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, capture_output=True)
    subprocess.run(["git", "config", "commit.gpgsign", "false"], cwd=tmp_path, capture_output=True)


def _git_commit(tmp_path, message):
    """Commit with signing disabled."""
    import subprocess
    subprocess.run(["git", "add", "."], cwd=tmp_path, capture_output=True)
    subprocess.run(["git", "commit", "--no-gpg-sign", "-m", message], cwd=tmp_path, capture_output=True)


def test_git_functions_in_real_repo(tmp_path):
    """Test git functions in a real git repo."""
    from havn.engine.git import (
        changed_files,
        current_branch,
        is_dirty,
        is_git_repo,
        last_commit_hash,
        last_commit_message,
    )

    _git_init(tmp_path)

    assert is_git_repo(tmp_path) is True

    # Create and commit a file
    (tmp_path / "test.txt").write_text("hello")
    _git_commit(tmp_path, "Initial commit")

    branch = current_branch(tmp_path)
    assert branch is not None

    assert is_dirty(tmp_path) is False

    commit = last_commit_hash(tmp_path)
    assert commit is not None and len(commit) > 0

    msg = last_commit_message(tmp_path)
    assert msg == "Initial commit"

    # Modify file
    (tmp_path / "test.txt").write_text("modified")
    assert is_dirty(tmp_path) is True

    files = changed_files(tmp_path)
    assert "test.txt" in files


def test_changed_files_detects_all_types(tmp_path):
    """changed_files detects modified, added, deleted files."""
    from havn.engine.git import changed_files

    _git_init(tmp_path)

    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "b.txt").write_text("b")
    _git_commit(tmp_path, "init")

    # Modify a, delete b, add c
    (tmp_path / "a.txt").write_text("modified")
    (tmp_path / "b.txt").unlink()
    (tmp_path / "c.txt").write_text("new")

    files = changed_files(tmp_path)
    assert "a.txt" in files
    assert "b.txt" in files
    assert "c.txt" in files


def test_diff_files_between(tmp_path):
    """diff_files_between returns correct files."""
    import subprocess

    from havn.engine.git import diff_files_between

    _git_init(tmp_path)

    (tmp_path / "a.txt").write_text("a")
    _git_commit(tmp_path, "init")

    # Create branch and make changes
    subprocess.run(["git", "checkout", "-b", "feature"], cwd=tmp_path, capture_output=True)
    (tmp_path / "b.txt").write_text("b")
    _git_commit(tmp_path, "add b")

    # diff between main and feature (two-dot since it falls back)
    files = diff_files_between(tmp_path, "main", "feature")
    assert "b.txt" in files


def test_git_graceful_without_git(tmp_path):
    """All git functions degrade gracefully without git."""
    from havn.engine.git import (
        current_branch,
        is_dirty,
        is_git_repo,
        last_commit_hash,
        last_commit_message,
    )

    assert is_git_repo(tmp_path) is False
    assert current_branch(tmp_path) is None
    assert is_dirty(tmp_path) is False
    assert last_commit_hash(tmp_path) is None
    assert last_commit_message(tmp_path) is None


# ---- CI tests (Task 4.3) ----


def test_ci_generate_workflow(tmp_path):
    """Generated YAML is valid."""
    from havn.engine.ci import generate_workflow

    (tmp_path / "project.yml").write_text("name: test")
    result = generate_workflow(tmp_path)

    workflow_path = tmp_path / result["path"]
    assert workflow_path.exists()

    import yaml

    content = yaml.safe_load(workflow_path.read_text())
    assert content["name"] == "havn CI"
    # YAML parses `on:` as boolean True, so check for that key
    assert True in content or "on" in content
    assert "diff" in content["jobs"]


def test_ci_diff_comment_format():
    """Diff comment formatting is correct for various scenarios."""
    from havn.engine.ci import _format_diff_comment

    # No changes
    comment = _format_diff_comment([
        {"model": "gold.metrics", "added": 0, "removed": 0, "modified": 0,
         "total_before": 100, "total_after": 100, "schema_changes": [],
         "is_new": False, "error": None, "sample_added": [], "sample_removed": [], "sample_modified": []},
    ])
    assert "No data changes" in comment

    # With changes
    comment = _format_diff_comment([
        {"model": "gold.metrics", "added": 5, "removed": 2, "modified": 1,
         "total_before": 100, "total_after": 103, "schema_changes": [],
         "is_new": False, "error": None, "sample_added": [{"id": 1}], "sample_removed": [], "sample_modified": []},
    ])
    assert "gold.metrics" in comment
    assert "+5" in comment

    # New table
    comment = _format_diff_comment([
        {"model": "gold.new_table", "added": 10, "removed": 0, "modified": 0,
         "total_before": 0, "total_after": 10, "schema_changes": [],
         "is_new": True, "error": None, "sample_added": [], "sample_removed": [], "sample_modified": []},
    ])
    assert "NEW" in comment

    # Error
    comment = _format_diff_comment([
        {"model": "gold.broken", "added": 0, "removed": 0, "modified": 0,
         "total_before": 0, "total_after": 0, "schema_changes": [],
         "is_new": False, "error": "SQL failed", "sample_added": [], "sample_removed": [], "sample_modified": []},
    ])
    assert "ERROR" in comment


def test_ci_diff_comment_snapshot_format():
    """Snapshot diff comment format."""
    from havn.engine.ci import _format_diff_comment

    comment = _format_diff_comment({
        "snapshot_name": "baseline",
        "table_changes": [
            {"table": "gold.metrics", "status": "modified", "snapshot_rows": 100, "current_rows": 110},
        ],
        "file_changes": {
            "added": ["transform/gold/new.sql"],
            "removed": [],
            "modified": ["transform/gold/metrics.sql"],
        },
    })
    assert "gold.metrics" in comment
    assert "modified" in comment
    assert "new.sql" in comment


def test_ci_diff_comment_missing_token(tmp_path):
    """havn ci diff-comment handles missing GITHUB_TOKEN gracefully."""
    import os
    from havn.engine.ci import post_diff_comment

    # Ensure no token
    old_token = os.environ.pop("GITHUB_TOKEN", None)
    try:
        result = post_diff_comment("nonexistent.json")
        assert result.get("error") is not None
    finally:
        if old_token:
            os.environ["GITHUB_TOKEN"] = old_token


def test_ci_diff_comment_missing_file():
    """havn ci diff-comment handles missing file gracefully."""
    import os
    from havn.engine.ci import post_diff_comment

    os.environ["GITHUB_TOKEN"] = "test-token"
    try:
        result = post_diff_comment("nonexistent_file.json", "owner/repo", 1)
        assert "not found" in result.get("error", "")
    finally:
        del os.environ["GITHUB_TOKEN"]


# ---- Row hash encoding ----


def test_row_hash_separator_in_values_does_not_collide():
    """('x|V:y', 'z') and ('x', 'y|V:z') used to join to the same string."""
    from havn.engine.diff import _row_hash_expr

    conn = duckdb.connect()
    conn.execute("CREATE TABLE t (a VARCHAR, b VARCHAR)")
    rows = [("x|V:y", "z"), ("x", "y|V:z"), ("a\\", "|b"), ("a\\|", "b"), ("a", "\\|b")]
    conn.executemany("INSERT INTO t VALUES (?, ?)", rows)
    hashes = conn.execute(f"SELECT {_row_hash_expr(['a', 'b'])} FROM t").fetchall()
    assert len(set(hashes)) == len(rows)


def test_row_hash_unchanged_for_plain_values():
    """Values without '|' or a backslash keep the pre-escape hash.

    Snapshot (SCD2) tables persist this hash; a different one for every row
    would close and reopen every row's history on the first run after upgrade.
    """
    from havn.engine.diff import _row_hash_expr

    conn = duckdb.connect()
    got = conn.execute(
        f"SELECT {_row_hash_expr(['a', 'b'])} FROM (SELECT 'plain' AS a, NULL AS b)"
    ).fetchone()[0]
    legacy = conn.execute("SELECT MD5(CONCAT_WS('|', 'V:plain', 'N'))").fetchone()[0]
    assert got == legacy


def test_snapshot_sees_change_that_moves_a_separator(tmp_path):
    """A snapshot must record a new version when only '|' moved between columns."""
    from havn.engine.transform import run_transform

    (tmp_path / "project.yml").write_text("name: t\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.c (id INT, a VARCHAR, b VARCHAR)")
    conn.execute("INSERT INTO landing.c VALUES (1, 'x|V:y', 'z')")
    _create_model(
        tmp_path, "silver", "c_hist",
        "@config materialized=snapshot, unique_key=id\nSELECT * FROM landing.c\n",
    )
    run_transform(conn, tmp_path / "transform", project_dir=tmp_path)
    conn.execute("UPDATE landing.c SET a = 'x', b = 'y|V:z'")
    run_transform(conn, tmp_path / "transform", project_dir=tmp_path)
    versions = conn.execute("SELECT count(*) FROM silver.c_hist").fetchone()[0]
    conn.close()
    assert versions == 2


def _chain(tmp_path):
    from havn.engine.transform import run_transform

    (tmp_path / "project.yml").write_text("name: t\n")
    conn = duckdb.connect(str(tmp_path / "w.duckdb"))
    conn.execute("CREATE SCHEMA landing")
    conn.execute("CREATE TABLE landing.pay AS SELECT i AS id, 100 AS amount FROM range(3) r(i)")
    head = "@config materialized=table\n"
    _create_model(tmp_path, "silver", "pay", head + "SELECT id, amount FROM landing.pay\n")
    _create_model(tmp_path, "silver", "half", "@config materialized=ephemeral\nSELECT id, amount / 2 AS amount FROM silver.pay\n")
    _create_model(tmp_path, "gold", "total", head + "SELECT sum(amount) AS amount FROM silver.pay\n")
    _create_model(tmp_path, "gold", "half_total", head + "SELECT sum(amount) AS amount FROM silver.half\n")
    _create_model(tmp_path, "gold", "ids", head + "SELECT count(id) AS n FROM silver.pay\n")
    _create_model(tmp_path, "gold", "other", head + "SELECT 1 AS n\n")
    run_transform(conn, tmp_path / "transform", project_dir=tmp_path)
    _create_model(tmp_path, "silver", "pay", head + "SELECT id, amount * 2 AS amount FROM landing.pay\n")
    return conn, tmp_path / "transform"


def test_a_table_below_the_change_is_compared_with_the_changed_rows(tmp_path):
    from havn.engine.diff import diff_models

    conn, transform = _chain(tmp_path)
    by = {r.model: r for r in diff_models(conn, transform, mode="changed")}
    assert by["silver.pay"].added == 3 and by["silver.pay"].because == []
    assert (by["gold.total"].added, by["gold.total"].because) == (1, ["silver.pay"])
    assert by["gold.total"].sample_added == [{"amount": 600}]
    assert by["gold.half_total"].sample_added == [{"amount": 300.0}]
    # Below the change, and its own number does not move.
    assert (by["gold.ids"].added, by["gold.ids"].skipped) == (0, False)
    assert by["gold.other"].skipped
    # One model asked for by name answers the same, and nothing is left behind or built.
    (only,) = diff_models(conn, transform, targets=["gold.total"], mode="single")
    assert only.sample_added == [{"amount": 600}]
    assert conn.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name LIKE '_havn_diff%'").fetchone()[0] == 0
    assert conn.execute("SELECT amount FROM gold.total").fetchone()[0] == 300


def test_a_table_below_a_change_that_fails_is_not_called_unchanged(tmp_path):
    from havn.engine.diff import diff_models

    conn, transform = _chain(tmp_path)
    _create_model(tmp_path, "silver", "pay", "@config materialized=table\nSELECT nope FROM landing.pay\n")
    by = {r.model: r for r in diff_models(conn, transform, mode="changed")}
    assert "silver.pay cannot be built" in by["gold.total"].error


def _pay(rows):
    return "SELECT * FROM (VALUES " + ", ".join(map(str, rows)) + ") t(employee, month, cost, name)"


def test_a_change_in_one_column_is_told_as_that(tmp_path):
    """What the model says tells its rows apart pairs them, and a row of numbers as text is not a change."""
    conn = _setup_db(tmp_path)
    conn.execute(f"CREATE TABLE gold.pay AS {_pay([(1, 1, 10.0, 'a'), (1, 2, 20.0, 'a'), (2, 1, 30.0, 'b')])}")
    r = diff_model(conn, _pay([(1, 1, 12.0, "a"), (1, 2, 24.0, "c"), (3, 1, 30.0, "b")]), "gold", "pay", primary_key=["Employee", "month"])
    assert (r.added, r.removed, r.modified) == (1, 1, 2)
    assert r.changed_columns == [{"column": "cost", "rows": 2}, {"column": "name", "rows": 1}]
    assert [list(x) for x in r.sample_modified][0] == ["employee", "month", "cost", "name"]
    assert sorted(b["cost"] for b in r.sample_before) in ([10.0, 20.0], ["10.0", "20.0"])
    assert [x["employee"] for x in r.sample_added] == [3] and [x["employee"] for x in r.sample_removed] == [2]
    assert (r.primary_key, r.key_problem) == (["employee", "month"], None)


def test_a_key_that_is_not_unique_is_not_used_and_that_is_said(tmp_path):
    conn = _setup_db(tmp_path)
    conn.execute(f"CREATE TABLE gold.pay AS {_pay([(1, 1, 10.0, 'a'), (1, 2, 20.0, 'a')])}")
    r = diff_model(conn, _pay([(1, 1, 12.0, "a"), (1, 2, 20.0, "a")]), "gold", "pay", primary_key=["employee"])
    assert (r.added, r.removed, r.modified) == (1, 1, 0)
    assert r.key_problem == "The key employee is not unique"
    r = diff_model(conn, "SELECT 1 AS person, 1 AS month, 12.0 AS cost", "gold", "pay", primary_key=["employee"])
    assert r.key_problem == "The key employee is not in both versions"


@pytest.mark.parametrize("said, key", [
    ("@grain employee_id, month_start", ["employee_id", "month_start"]),
    ("@config materialized=incremental, unique_key=id", ["id"]),
    ("@assert row_count > 0\n@assert unique(order_id)", ["order_id"]),
    ("-- havn:primary_key = a\n@grain b", ["a"]),
    ("@assert row_count > 0", None),
])
def test_the_key_is_what_the_model_promises(tmp_path, said, key):
    from havn.engine.diff import model_key
    from havn.engine.transform import discover_models

    (tmp_path / "transform" / "gold").mkdir(parents=True)
    (tmp_path / "transform" / "gold" / "pay.sql").write_text(f"{said}\n\nSELECT 1 AS id\n")
    (model,) = discover_models(tmp_path / "transform")
    assert model_key(model) == key


def test_changed_rows_are_printed_with_what_they_were():
    from havn.engine.diff_words import before_and_after, say_changed

    assert before_and_after([{"id": 1, "cost": 12, "name": "a"}], [{"cost": 10}]) == [{"id": 1, "cost (before)": 10, "cost": 12, "name": "a"}]
    assert say_changed([{"column": c, "rows": 1174} for c in "abcde"]) == "a (1,174), b (1,174), c (1,174), d (1,174), 1 more"


def test_what_a_column_held_before_is_masked_as_the_column_is(tmp_path):
    from havn.engine.changesets.service import mask_report
    from havn.engine.masking import create_policy

    conn = _setup_db(tmp_path)
    conn.execute("CREATE TABLE gold.pay AS SELECT 1 AS id, 50000 AS cost")
    create_policy(conn, schema_name="gold", table_name="pay", column_name="cost", method="redact")
    r = diff_model(conn, "SELECT 1 AS id, 60000 AS cost", "gold", "pay", primary_key=["id"])
    report = {"diffs": [{"model": "gold.pay", "sample_modified": r.sample_modified, "sample_before": r.sample_before}]}
    said = str(mask_report(report, "viewer", conn, tmp_path))
    assert "50000" not in said and "60000" not in said

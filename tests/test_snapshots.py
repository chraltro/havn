"""Tests for Pipeline Rewind snapshot engine."""

import duckdb
import pytest

from havn.engine.snapshots import (
    RewindConfig,
    _compute_checksum,
    _compute_schema_hash,
    _ensure_meta_db,
    capture_snapshot,
    finish_run,
    get_all_snapshots,
    get_downstream_models,
    get_runs,
    get_snapshot_sample,
    get_snapshots_for_run,
    restore_snapshot,
    restore_with_cascade,
    run_gc,
    start_run,
)


@pytest.fixture
def project(tmp_path):
    """Create a minimal project directory with a warehouse DB."""
    # Create project.yml
    (tmp_path / "project.yml").write_text("name: test\ndatabase:\n  path: warehouse.duckdb\n")

    # Create warehouse with test data
    db_path = tmp_path / "warehouse.duckdb"
    conn = duckdb.connect(str(db_path))
    conn.execute("CREATE SCHEMA IF NOT EXISTS bronze")
    conn.execute("CREATE TABLE bronze.customers AS SELECT 1 AS id, 'Alice' AS name UNION ALL SELECT 2, 'Bob'")
    conn.execute("CREATE SCHEMA IF NOT EXISTS silver")
    conn.execute("CREATE TABLE silver.orders AS SELECT 1 AS order_id, 1 AS customer_id, 100 AS amount")
    conn.close()

    return tmp_path


@pytest.fixture
def warehouse_conn(project):
    """Get a DuckDB connection to the test warehouse."""
    db_path = project / "warehouse.duckdb"
    conn = duckdb.connect(str(db_path))
    yield conn
    conn.close()


class TestRunManagement:
    def test_start_and_finish_run(self, project):
        run_id = start_run(project, trigger="manual")
        assert run_id
        assert len(run_id) == 36  # UUID format

        finish_run(project, run_id, "success", ["bronze.customers"])

        runs = get_runs(project)
        assert len(runs) == 1
        assert runs[0].run_id == run_id
        assert runs[0].status == "success"
        assert runs[0].trigger == "manual"
        assert runs[0].models_run == ["bronze.customers"]
        assert runs[0].finished_at is not None

    def test_multiple_runs(self, project):
        r1 = start_run(project, trigger="manual")
        finish_run(project, r1, "success", ["a"])

        r2 = start_run(project, trigger="scheduled")
        finish_run(project, r2, "failed", ["b"])

        runs = get_runs(project)
        assert len(runs) == 2
        # Most recent first
        assert runs[0].run_id == r2
        assert runs[1].run_id == r1


class TestSnapshotCapture:
    def test_capture_creates_parquet(self, project, warehouse_conn):
        run_id = start_run(project)
        result = capture_snapshot(project, warehouse_conn, "bronze.customers", run_id, 2)
        assert result is True

        # Check parquet file exists
        snap_dir = project / ".havn" / "snapshots" / "bronze" / "customers"
        parquet_files = list(snap_dir.glob("*.parquet"))
        assert len(parquet_files) == 1
        assert run_id in parquet_files[0].name

    def test_capture_stores_metadata(self, project, warehouse_conn):
        run_id = start_run(project)
        capture_snapshot(project, warehouse_conn, "bronze.customers", run_id, 2)

        snapshots = get_snapshots_for_run(project, run_id)
        assert len(snapshots) == 1
        s = snapshots[0]
        assert s.model_name == "bronze.customers"
        assert s.row_count == 2
        assert s.col_count == 2
        assert s.schema_hash != ""
        assert s.checksum != ""
        assert s.file_path is not None
        assert s.size_bytes > 0

    def test_capture_dedup(self, project, warehouse_conn):
        """Identical snapshots should reuse the same file."""
        r1 = start_run(project)
        capture_snapshot(project, warehouse_conn, "bronze.customers", r1, 2)

        r2 = start_run(project)
        result = capture_snapshot(project, warehouse_conn, "bronze.customers", r2, 2)
        assert result is False  # Deduped

        s1 = get_snapshots_for_run(project, r1)
        s2 = get_snapshots_for_run(project, r2)
        assert s1[0].file_path == s2[0].file_path
        assert s1[0].checksum == s2[0].checksum

    def test_capture_no_dedup(self, project, warehouse_conn):
        """Changed data should create a new file."""
        r1 = start_run(project)
        capture_snapshot(project, warehouse_conn, "bronze.customers", r1, 2)

        # Modify data
        warehouse_conn.execute("INSERT INTO bronze.customers VALUES (3, 'Charlie')")

        r2 = start_run(project)
        result = capture_snapshot(project, warehouse_conn, "bronze.customers", r2, 3)
        assert result is True  # New file

        s1 = get_snapshots_for_run(project, r1)
        s2 = get_snapshots_for_run(project, r2)
        assert s1[0].file_path != s2[0].file_path

    def test_capture_disabled(self, project, warehouse_conn):
        run_id = start_run(project)
        config = RewindConfig(enabled=False)
        result = capture_snapshot(project, warehouse_conn, "bronze.customers", run_id, 2, config)
        assert result is False

    def test_capture_excluded_model(self, project, warehouse_conn):
        run_id = start_run(project)
        config = RewindConfig(exclude=["bronze.customers"])
        result = capture_snapshot(project, warehouse_conn, "bronze.customers", run_id, 2, config)
        assert result is False


class TestSnapshotSample:
    def test_get_sample(self, project, warehouse_conn):
        run_id = start_run(project)
        capture_snapshot(project, warehouse_conn, "bronze.customers", run_id, 2)

        result = get_snapshot_sample(project, run_id, "bronze.customers")
        assert "columns" in result
        assert "rows" in result
        assert len(result["columns"]) == 2
        assert len(result["rows"]) == 2
        assert "id" in result["columns"]
        assert "name" in result["columns"]

    def test_sample_missing_snapshot(self, project):
        result = get_snapshot_sample(project, "nonexistent", "bronze.customers")
        assert "error" in result


class TestRestore:
    def test_restore_snapshot(self, project, warehouse_conn):
        run_id = start_run(project)
        capture_snapshot(project, warehouse_conn, "bronze.customers", run_id, 2)

        # Modify the live table
        warehouse_conn.execute("DELETE FROM bronze.customers WHERE id = 1")
        count = warehouse_conn.execute("SELECT COUNT(*) FROM bronze.customers").fetchone()[0]
        assert count == 1

        # Restore
        result = restore_snapshot(project, warehouse_conn, run_id, "bronze.customers")
        assert result["status"] == "success"

        # Verify restored
        count = warehouse_conn.execute("SELECT COUNT(*) FROM bronze.customers").fetchone()[0]
        assert count == 2

    def test_restore_expired_snapshot(self, project, warehouse_conn):
        run_id = start_run(project)
        capture_snapshot(project, warehouse_conn, "bronze.customers", run_id, 2)

        # Null out the file_path to simulate expiry
        meta_conn = _ensure_meta_db(project)
        meta_conn.execute(
            "UPDATE snapshots SET file_path = NULL WHERE run_id = ?", [run_id]
        )
        meta_conn.close()

        result = restore_snapshot(project, warehouse_conn, run_id, "bronze.customers")
        assert result["status"] == "error"
        assert "expired" in result["message"].lower() or "Expired" in result["message"]

    def test_restore_nonexistent(self, project, warehouse_conn):
        result = restore_snapshot(project, warehouse_conn, "fake-id", "bronze.customers")
        assert result["status"] == "error"


class TestGarbageCollection:
    def test_gc_no_expired(self, project, warehouse_conn):
        run_id = start_run(project)
        capture_snapshot(project, warehouse_conn, "bronze.customers", run_id, 2)

        config = RewindConfig(retention="7d")
        deleted = run_gc(project, config)
        assert deleted == 0

    def test_gc_with_expired(self, project, warehouse_conn):
        run_id = start_run(project)
        capture_snapshot(project, warehouse_conn, "bronze.customers", run_id, 2)

        # Manually set created_at to the past
        meta_conn = _ensure_meta_db(project)
        meta_conn.execute(
            "UPDATE snapshots SET created_at = current_timestamp - INTERVAL '30 days'"
        )
        meta_conn.execute(
            "UPDATE runs SET started_at = current_timestamp - INTERVAL '30 days'"
        )
        meta_conn.close()

        config = RewindConfig(retention="7d")
        deleted = run_gc(project, config)
        assert deleted >= 1

        # Metadata should still exist but file_path nulled
        snapshots = get_snapshots_for_run(project, run_id)
        assert len(snapshots) == 1
        assert snapshots[0].file_path is None

    def test_gc_storage_cap(self, project, warehouse_conn):
        # Create multiple snapshots
        for i in range(3):
            warehouse_conn.execute(f"INSERT INTO bronze.customers VALUES ({10 + i}, 'User{i}')")
            run_id = start_run(project)
            capture_snapshot(
                project, warehouse_conn, "bronze.customers", run_id,
                warehouse_conn.execute("SELECT COUNT(*) FROM bronze.customers").fetchone()[0],
                RewindConfig(dedup=False),  # Force unique files
            )

        # Set a tiny storage cap (1 byte = delete everything)
        config = RewindConfig(max_storage=0.000000001)
        deleted = run_gc(project, config)
        assert deleted >= 1


class TestChecksums:
    def test_compute_checksum(self, project, warehouse_conn):
        cs = _compute_checksum(warehouse_conn, "bronze.customers")
        assert cs != ""
        assert len(cs) == 16

    def test_checksum_changes_with_data(self, project, warehouse_conn):
        cs1 = _compute_checksum(warehouse_conn, "bronze.customers")
        warehouse_conn.execute("INSERT INTO bronze.customers VALUES (3, 'Charlie')")
        cs2 = _compute_checksum(warehouse_conn, "bronze.customers")
        assert cs1 != cs2

    def test_schema_hash(self, project, warehouse_conn):
        hash_val, col_count = _compute_schema_hash(warehouse_conn, "bronze.customers")
        assert hash_val != ""
        assert col_count == 2


class TestGetAllSnapshots:
    def test_all_snapshots(self, project, warehouse_conn):
        r1 = start_run(project)
        capture_snapshot(project, warehouse_conn, "bronze.customers", r1, 2)
        finish_run(project, r1, "success", ["bronze.customers"])

        r2 = start_run(project)
        capture_snapshot(project, warehouse_conn, "silver.orders", r2, 1)
        finish_run(project, r2, "success", ["silver.orders"])

        all_snaps = get_all_snapshots(project)
        assert len(all_snaps) == 2
        model_names = {s.model_name for s in all_snaps}
        assert "bronze.customers" in model_names
        assert "silver.orders" in model_names


class TestDownstreamModels:
    def test_get_downstream(self, tmp_path):
        """Test finding downstream dependencies."""
        transform_dir = tmp_path / "transform"
        bronze = transform_dir / "bronze"
        silver = transform_dir / "silver"
        bronze.mkdir(parents=True)
        silver.mkdir(parents=True)

        (bronze / "customers.sql").write_text(
            "-- config: materialized=table, schema=bronze\n"
            "-- depends_on: landing.raw\n\n"
            "SELECT * FROM landing.raw\n"
        )
        (silver / "dim_customer.sql").write_text(
            "-- config: materialized=table, schema=silver\n"
            "-- depends_on: bronze.customers\n\n"
            "SELECT * FROM bronze.customers\n"
        )

        downstream = get_downstream_models("bronze.customers", transform_dir)
        assert "silver.dim_customer" in downstream

    def test_no_downstream(self, tmp_path):
        transform_dir = tmp_path / "transform"
        gold = transform_dir / "gold"
        gold.mkdir(parents=True)

        (gold / "final.sql").write_text(
            "-- config: materialized=table, schema=gold\n"
            "-- depends_on: silver.x\n\n"
            "SELECT 1\n"
        )

        downstream = get_downstream_models("gold.final", transform_dir)
        assert downstream == []


class TestRewindConfig:
    def test_retention_days(self):
        c = RewindConfig(retention="7d")
        assert c.retention_seconds == 7 * 86400

    def test_retention_hours(self):
        c = RewindConfig(retention="24h")
        assert c.retention_seconds == 24 * 3600

    def test_retention_numeric(self):
        c = RewindConfig(retention="14")
        assert c.retention_seconds == 14 * 86400

    def test_defaults(self):
        c = RewindConfig()
        assert c.enabled is True
        assert c.dedup is True
        assert c.max_storage is None
        assert c.exclude == []


BIG = 123456789012345678901234567890  # a DOUBLE has 17 digits


class TestTypesAndViews:
    def _restore_after(self, project, conn, model, create, change):
        """Record what ``create`` made, change it, restore it."""
        conn.execute(create)
        run_id = start_run(project)
        rows = conn.execute(f"SELECT count(*) FROM {model}").fetchone()[0]
        assert capture_snapshot(project, conn, model, run_id, rows)
        conn.execute(change)
        result = restore_snapshot(project, conn, run_id, model)
        assert result["status"] == "success", result
        return result

    def test_whole_number_totals_keep_type_and_digits(self, project, warehouse_conn):
        self._restore_after(
            project, warehouse_conn, "silver.totals",
            f"""CREATE TABLE silver.totals AS SELECT 'a' AS k, sum(x) AS total, [sum(x)] AS parts,
                {{'t': sum(x), 'HUGEINT': 1}} AS s FROM (SELECT {BIG}::HUGEINT AS x)""",
            "UPDATE silver.totals SET total = 0",
        )
        row = warehouse_conn.execute(
            "SELECT typeof(total), total, typeof(parts), parts, typeof(s), s FROM silver.totals").fetchone()
        assert row == ("HUGEINT", BIG, "HUGEINT[]", [BIG], "STRUCT(t HUGEINT, HUGEINT INTEGER)",
                       {"t": BIG, "HUGEINT": 1})

    def test_other_types_parquet_does_not_have(self, project, warehouse_conn):
        top = 2**127 - 1  # 39 digits, more than a DECIMAL holds
        create = f"""CREATE TABLE silver.odd AS SELECT {top}::HUGEINT AS h, 'HUGEINT'::ENUM('x', 'HUGEINT') AS e,
            INTERVAL '3 days 1 microsecond' AS i, '101'::BIT AS b, 'x' AS "it's q", 1.50::DECIMAL(9,2) AS d,
            NULL AS n, '{{}}'::JSON AS j"""
        warehouse_conn.execute(create)
        read = ("SELECT * REPLACE (i::VARCHAR AS i), typeof(h), typeof(e), typeof(i), typeof(b), typeof(d), typeof(j) "
                "FROM silver.odd")
        before = warehouse_conn.execute(read).fetchall()
        warehouse_conn.execute("DROP TABLE silver.odd")
        self._restore_after(project, warehouse_conn, "silver.odd", create, "DROP TABLE silver.odd")
        assert warehouse_conn.execute(read).fetchall() == before
        assert before[0][0] == top

    def test_a_file_from_before_gets_the_type_of_the_table(self, project, warehouse_conn):
        warehouse_conn.execute("CREATE TABLE silver.old AS SELECT 7::HUGEINT AS total")
        run_id = start_run(project)
        assert capture_snapshot(project, warehouse_conn, "silver.old", run_id, 1)
        path = project / ".havn/snapshots/silver/old" / f"{run_id}.parquet"
        warehouse_conn.execute(f"COPY silver.old TO '{path}' (FORMAT PARQUET)")
        assert restore_snapshot(project, warehouse_conn, run_id, "silver.old")["status"] == "success"
        assert warehouse_conn.execute("SELECT typeof(total), total FROM silver.old").fetchone() == ("HUGEINT", 7)
        # And it is not used again for a build with the same data.
        assert capture_snapshot(project, warehouse_conn, "silver.old", start_run(project), 1)

    def test_restore_a_view(self, project, warehouse_conn):
        result = self._restore_after(
            project, warehouse_conn, "silver.v",
            "CREATE VIEW silver.v AS SELECT id, name FROM bronze.customers",
            "UPDATE bronze.customers SET name = 'changed'",
        )
        assert "until the model is built again" in result["message"]
        assert sorted(warehouse_conn.execute("SELECT * FROM silver.v").fetchall()) == [(1, "Alice"), (2, "Bob")]
        assert warehouse_conn.execute("SELECT name FROM bronze.customers LIMIT 1").fetchone() == ("changed",)

    def test_a_view_stays_when_the_file_cannot_be_read(self, project, warehouse_conn):
        warehouse_conn.execute("CREATE VIEW silver.v AS SELECT 1 AS a")
        run_id = start_run(project)
        assert capture_snapshot(project, warehouse_conn, "silver.v", run_id, 1)
        (project / ".havn/snapshots/silver/v" / f"{run_id}.parquet").write_bytes(b"not parquet")
        with pytest.raises(duckdb.Error):
            restore_snapshot(project, warehouse_conn, run_id, "silver.v")
        assert warehouse_conn.execute("SELECT a FROM silver.v").fetchone() == (1,)

    @pytest.mark.parametrize("kind", ["TABLE", "VIEW"])
    def test_a_change_in_any_column_is_recorded(self, project, warehouse_conn, kind):
        """The first column and the number of rows are the same in both builds."""
        warehouse_conn.execute("CREATE TABLE bronze.src AS SELECT 1 AS id, 10 AS amount")
        runs = []
        for amount in (10, 20):
            warehouse_conn.execute(f"UPDATE bronze.src SET amount = {amount}")
            warehouse_conn.execute(f"CREATE OR REPLACE {kind} silver.m AS SELECT * FROM bronze.src")
            runs.append(start_run(project))
            assert capture_snapshot(project, warehouse_conn, "silver.m", runs[-1], 1)
        assert [get_snapshot_sample(project, r, "silver.m")["rows"] for r in runs] == [[["1", "10"]], [["1", "20"]]]

    def test_a_restored_view_becomes_a_view_again(self, tmp_path):
        """Through the API's cascade and a real build, with nothing else changed."""
        from havn.config import load_project
        from havn.engine.snapshots import restore_with_cascade
        from havn.engine.transform import run_transform

        (tmp_path / "project.yml").write_text("name: t\ndatabase:\n  path: warehouse.duckdb\n")
        for rel, sql in {
            "silver/v.sql": "@config materialized=view\nSELECT k, sum(n) AS total FROM landing.t GROUP BY k",
            "gold/g.sql": "@config materialized=table\nSELECT total * 2 AS twice FROM silver.v",
        }.items():
            path = tmp_path / "transform" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(sql + "\n")
        conn = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
        try:
            conn.execute("CREATE SCHEMA landing; CREATE TABLE landing.t AS SELECT 'a' AS k, 5 AS n")
            run_id = start_run(tmp_path)
            config = load_project(tmp_path)

            def build(**kwargs):
                return run_transform(conn, tmp_path / "transform", project_dir=tmp_path,
                                     rewind_config=config.rewind, **kwargs)

            build(run_id=run_id)
            conn.execute("UPDATE landing.t SET n = 100")
            result = restore_with_cascade(tmp_path, conn, run_id, "silver.v", tmp_path / "transform",
                                          db_config=config.database)
            assert result["status"] == "success", result
            assert result["cascade_results"] == {"gold.g": "built"}
            assert conn.execute("SELECT twice FROM gold.g").fetchone() == (10,)
            assert conn.execute("SELECT typeof(total) FROM silver.v").fetchone() == ("HUGEINT",)

            assert build()["silver.v"] == "built"
            assert conn.execute("SELECT table_type FROM information_schema.tables WHERE table_name = 'v'"
                                ).fetchone() == ("VIEW",)
            assert conn.execute("SELECT total FROM silver.v").fetchone() == (100,)
        finally:
            conn.close()


def test_a_run_an_earlier_version_recorded_as_unchanged_is_refused(project, warehouse_conn):
    """Its file is another run's, and only the first column was compared."""
    first, second = start_run(project), start_run(project)
    file = project / ".havn" / "snapshots" / "bronze" / "customers" / f"{first}.parquet"
    file.parent.mkdir(parents=True)
    # As written before the column types were stored in the file.
    warehouse_conn.execute(f"COPY bronze.customers TO '{file}' (FORMAT PARQUET)")
    meta = _ensure_meta_db(project)
    for run in (first, second):
        meta.execute(
            "INSERT INTO snapshots (run_id, model_name, row_count, checksum, file_path) VALUES (?, ?, 1, 'x', ?)",
            [run, "bronze.customers", file.relative_to(project).as_posix()],
        )
    rows = warehouse_conn.execute("FROM bronze.customers ORDER BY ALL").fetchall()
    warehouse_conn.execute("CREATE OR REPLACE TABLE bronze.customers AS SELECT 'now' AS v")

    for restore in (restore_snapshot, lambda *a: restore_with_cascade(*a, project / "transform")):
        refused = restore(project, warehouse_conn, second, "bronze.customers")
        assert refused["status"] == "error" and refused["message"].startswith("Nothing was restored.")
        assert f"Use run {first[:8]} " in refused["message"]
        assert warehouse_conn.execute("FROM bronze.customers").fetchall() == [("now",)]
    sample = get_snapshot_sample(project, second, "bronze.customers")
    assert sample["rows"] == [] and first[:8] in sample["error"]

    # The run that wrote the file has its own data, and a restore of it works.
    assert restore_snapshot(project, warehouse_conn, first, "bronze.customers")["status"] == "success"
    assert warehouse_conn.execute("FROM bronze.customers ORDER BY ALL").fetchall() == rows

    meta.execute("UPDATE snapshots SET file_path = NULL WHERE run_id = ?", [first])
    assert "Use run" not in restore_snapshot(project, warehouse_conn, second, "bronze.customers")["message"]
    meta.close()

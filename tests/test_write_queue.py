"""The server's write queue and the read pool beside it."""

from __future__ import annotations

import logging
import sys

import duckdb
import pytest

from havn.config import DatabaseConfig
from havn.engine.backends import create_backend
from havn.engine.write_queue import WriteQueue, create_read_pool


@pytest.fixture
def backend(tmp_path):
    return create_backend(DatabaseConfig(path="warehouse.duckdb"), project_dir=tmp_path)


def test_duckdb_refuses_a_read_only_connection_beside_the_write_connection(backend, tmp_path):
    """Why the read pool shares the write connection: while this process
    holds the file open for writing, DuckDB will not open it read-only."""
    wq = WriteQueue(backend)
    try:
        with pytest.raises(duckdb.ConnectionException, match="different configuration"):
            duckdb.connect(str(tmp_path / "warehouse.duckdb"), read_only=True)
    finally:
        wq.close()


def test_read_pool_reads_through_the_write_connection_without_trying_another(
    backend, monkeypatch, caplog
):
    # Outside Windows the pool used to try read-only connections first, fail
    # every time and log a warning on each server start.
    monkeypatch.setattr(sys, "platform", "linux")
    wq = WriteQueue(backend)
    try:
        wq.conn.execute("CREATE TABLE t AS SELECT 42 AS x")
        with caplog.at_level(logging.DEBUG, logger="havn.server"):
            pool = create_read_pool(backend, wq.conn)
        assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == []
        with pool.connection() as cur:
            assert cur.execute("SELECT x FROM t").fetchone() == (42,)
    finally:
        wq.close()

"""The server's write queue and the read pool beside it."""

from __future__ import annotations

import logging
import threading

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
    wq = WriteQueue(backend)
    try:
        wq.conn.execute("CREATE TABLE t AS SELECT 42 AS x")

        def second_connection(*args, **kwargs):
            raise AssertionError("the read pool opened a second connection")

        monkeypatch.setattr(backend, "connect", second_connection)
        with caplog.at_level(logging.DEBUG, logger="havn.server"):
            pool = create_read_pool(backend, wq.conn)
        assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == []
        with pool.connection() as cur:
            assert cur.execute("SELECT x FROM t").fetchone() == (42,)
    finally:
        wq.close()


def _blocked_job(wq: WriteQueue):
    inside = threading.Event()
    leave = threading.Event()

    def busy(conn):
        inside.set()
        leave.wait(timeout=30)
        return 1

    future = wq.submit(busy)
    assert inside.wait(timeout=5)
    return future, leave


def test_close_can_leave_the_connection_to_a_worker_still_running(backend, caplog):
    wq = WriteQueue(backend)
    future, leave = _blocked_job(wq)
    with caplog.at_level(logging.WARNING, logger="havn.server"):
        assert wq.close(timeout=0.2, keep_open_if_running=True) is False
    assert any("leaving its connection open" in r.getMessage() for r in caplog.records)
    assert wq.conn.execute("SELECT 1").fetchone() == (1,)
    leave.set()
    assert future.result(timeout=10) == 1
    wq._thread.join(timeout=10)
    assert not wq._thread.is_alive()
    wq.conn.close()


def test_close_by_default_closes_after_the_timeout(backend, caplog):
    wq = WriteQueue(backend)
    future, leave = _blocked_job(wq)
    try:
        with caplog.at_level(logging.WARNING, logger="havn.server"):
            assert wq.close(timeout=0.2) is True
        assert any("did not exit within timeout" in r.getMessage() for r in caplog.records)
        with pytest.raises(duckdb.ConnectionException):
            wq.conn.execute("SELECT 1")
    finally:
        leave.set()
    assert future.result(timeout=10) == 1

"""Tests for the webhook staging + flush worker."""

from __future__ import annotations

import time

import duckdb
import pytest

from havn.engine.streaming.webhook import (
    STAGING_TABLE,
    FlushWorker,
    WebhookFlushError,
    WebhookStaging,
    append_event,
)


@pytest.fixture()
def conn(tmp_path):
    path = tmp_path / "wh.duckdb"
    c = duckdb.connect(str(path))
    try:
        yield c
    finally:
        c.close()


def test_staging_table_created_idempotently(conn):
    WebhookStaging.ensure(conn)
    WebhookStaging.ensure(conn)
    rows = conn.execute(
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE table_schema='_havn' AND table_name='webhook_staging'"
    ).fetchone()
    assert rows[0] == 1


def test_append_and_backlog(conn):
    append_event(conn, "orders", {"id": 1, "total": 9.99})
    append_event(conn, "orders", {"id": 2, "total": 19.99})
    assert WebhookStaging.backlog(conn) == 2


def test_flush_moves_rows_to_landing(tmp_path):
    path = str(tmp_path / "wh.duckdb")
    prep = duckdb.connect(path)
    try:
        append_event(prep, "payments", {"amount": 10})
        append_event(prep, "payments", {"amount": 20})
    finally:
        prep.close()

    worker = FlushWorker(connection_factory=lambda: duckdb.connect(path), flush_interval=0.1)
    flushed = worker.flush_once()
    assert flushed == 2

    verify = duckdb.connect(path)
    try:
        rows = verify.execute("SELECT count(*) FROM landing.payments").fetchone()[0]
        assert rows == 2
        backlog = verify.execute(
            f"SELECT count(*) FROM {STAGING_TABLE} WHERE flushed=false"
        ).fetchone()[0]
        assert backlog == 0
    finally:
        verify.close()


def test_flush_noop_when_empty(tmp_path):
    path = str(tmp_path / "wh.duckdb")
    # Initialize staging table.
    bootstrap = duckdb.connect(path)
    try:
        WebhookStaging.ensure(bootstrap)
    finally:
        bootstrap.close()

    worker = FlushWorker(connection_factory=lambda: duckdb.connect(path))
    assert worker.flush_once() == 0


def test_purge_flushed_drops_old_rows(tmp_path):
    path = str(tmp_path / "wh.duckdb")
    prep = duckdb.connect(path)
    try:
        append_event(prep, "ev", {"a": 1})
    finally:
        prep.close()

    worker = FlushWorker(connection_factory=lambda: duckdb.connect(path))
    worker.flush_once()
    assert worker.purge_flushed(older_than_seconds=0) == 1

    verify = duckdb.connect(path)
    try:
        remaining = verify.execute(
            f"SELECT count(*) FROM {STAGING_TABLE}"
        ).fetchone()[0]
        assert remaining == 0
    finally:
        verify.close()


def _staged(path) -> list[tuple]:
    c = duckdb.connect(path)
    try:
        return c.execute(
            f"SELECT payload->>'$.n', flushed FROM {STAGING_TABLE} ORDER BY 1"
        ).fetchall()
    finally:
        c.close()


def test_purge_keeps_events_that_are_not_flushed(tmp_path):
    path = str(tmp_path / "wh.duckdb")
    prep = duckdb.connect(path)
    try:
        for n in ("flushed_old", "flushed_new", "waiting_old", "waiting_new"):
            append_event(prep, "ev", {"n": n})
        prep.execute(f"UPDATE {STAGING_TABLE} SET flushed = true WHERE payload->>'$.n' LIKE 'flushed%'")
        prep.execute(
            f"UPDATE {STAGING_TABLE} SET received_at = received_at - INTERVAL 30 DAY "
            "WHERE payload->>'$.n' LIKE '%old'"
        )
    finally:
        prep.close()

    worker = FlushWorker(connection_factory=lambda: duckdb.connect(path))
    assert worker.purge_flushed() == 1
    assert _staged(path) == [("flushed_new", True), ("waiting_new", False), ("waiting_old", False)]


def test_an_event_whose_flush_fails_is_kept(tmp_path):
    """The landing table cannot take the event, so the flag is never set."""
    path = str(tmp_path / "wh.duckdb")
    prep = duckdb.connect(path)
    try:
        prep.execute("CREATE SCHEMA landing")
        prep.execute("CREATE TABLE landing.ev (something_else INTEGER)")
        append_event(prep, "ev", {"n": "1"})
        prep.execute(f"UPDATE {STAGING_TABLE} SET received_at = received_at - INTERVAL 30 DAY")
    finally:
        prep.close()

    worker = FlushWorker(connection_factory=lambda: duckdb.connect(path))
    with pytest.raises(WebhookFlushError, match="landing.ev"):
        worker.flush_once()
    assert worker.purge_flushed(older_than_seconds=0) == 0
    assert _staged(path) == [("1", False)]


def test_the_worker_purges_after_it_flushes(tmp_path):
    path = str(tmp_path / "wh.duckdb")
    shared = duckdb.connect(path)
    try:
        append_event(shared, "ev", {"n": "old"})
        append_event(shared, "ev", {"n": "new"})
        shared.execute(
            f"UPDATE {STAGING_TABLE} SET received_at = received_at - INTERVAL 2 HOUR "
            "WHERE payload->>'$.n' = 'old'"
        )
        worker = FlushWorker(shared_conn=shared, flush_interval=0.05)
        worker.start()
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                left = shared.cursor().execute(f"SELECT payload->>'$.n' FROM {STAGING_TABLE}").fetchall()
                if left == [("new",)]:
                    break
                time.sleep(0.05)
        finally:
            worker.stop()
        assert left == [("new",)]
        landed = shared.execute("SELECT payload->>'$.n' FROM landing.ev ORDER BY 1").fetchall()
        assert landed == [("new",), ("old",)]
    finally:
        shared.close()


def test_rejects_bad_source_identifier(conn):
    import pytest as _pytest

    with _pytest.raises(ValueError):
        append_event(conn, "drop table; --", {"hi": "there"})


def test_one_source_that_cannot_be_written_does_not_hold_back_the_others(tmp_path):
    path = str(tmp_path / "wh.duckdb")
    prep = duckdb.connect(path)
    prep.execute("CREATE SCHEMA landing")
    prep.execute("CREATE TABLE landing.a (something_else INTEGER)")
    for source in ("a", "b", "c"):
        append_event(prep, source, {"n": source})
    prep.close()

    worker = FlushWorker(connection_factory=lambda: duckdb.connect(path))
    with pytest.raises(WebhookFlushError, match="landing.a"):
        worker.flush_once()
    assert worker.stats.rows_flushed == 2
    with duckdb.connect(path) as conn:
        assert WebhookStaging.backlog(conn) == 1
        assert conn.execute("SELECT count(*) FROM landing.c").fetchall() == [(1,)]

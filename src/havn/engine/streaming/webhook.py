"""Webhook staging + flush worker.

The existing webhook route at ``/api/webhook/{name}`` inserts each POST into
``landing.<name>_inbox`` directly. That works for light loads but:

- every POST is its own DuckDB write (no batching),
- DuckLake users lose the benefit of data-inlining tuning per table,
- the write queue serializes every insert across the whole warehouse.

This module adds a staging layer: webhook rows land in ``_havn.webhook_staging``
(a single hot table), a background worker drains it every ``flush_interval``
seconds, and batches into the target landing table. On DuckLake the worker
respects per-table ``inlining_row_limit`` (up to ~500 rows per insert) so
streaming writes stay in the Postgres catalog until a CHECKPOINT.

Each flushed batch is a live source commit: the rows are stamped with
``_havn_seq`` and ``landing.<source>`` is announced as advanced
(:func:`havn.engine.live.sources.advance_source`), so live models reading it
refresh within seconds of the flush.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable

import duckdb

from havn.engine.utils import validate_identifier

logger = logging.getLogger("havn.streaming.webhook")

STAGING_TABLE = "_havn.webhook_staging"

#: How long a flushed event stays in the staging table, and how often the
#: worker deletes the ones past that, in seconds.
KEEP_FLUSHED = 3600
PURGE_INTERVAL = 600


# ---------------------------------------------------------------------------
# Staging table DDL
# ---------------------------------------------------------------------------


class WebhookFlushError(RuntimeError):
    """Some sources' events could not be written. They stay in staging."""


class WebhookStaging:
    """Helpers for the single staging table shared by all webhooks."""

    @staticmethod
    def ensure(conn: duckdb.DuckDBPyConnection) -> None:
        """Make sure the staging table exists (defined in :mod:`havn.engine.migrations`)."""
        from havn.engine.database import ensure_meta_table

        ensure_meta_table(conn)

    @staticmethod
    def backlog(conn: duckdb.DuckDBPyConnection) -> int:
        row = conn.execute(
            f"SELECT COUNT(*) FROM {STAGING_TABLE} WHERE flushed = false"
        ).fetchone()
        return int(row[0]) if row else 0


def append_event(
    conn: duckdb.DuckDBPyConnection,
    source: str,
    payload: dict | list | str,
) -> None:
    """Append a single webhook event to the staging table.

    Called from the FastAPI webhook handler under the write-queue lock.
    """
    validate_identifier(source, "webhook source")
    WebhookStaging.ensure(conn)
    if isinstance(payload, (dict, list)):
        payload_str = json.dumps(payload)
    else:
        payload_str = str(payload)
    conn.execute(
        f"INSERT INTO {STAGING_TABLE} (source, payload) VALUES (?, ?::JSON)",
        [source, payload_str],
    )


# ---------------------------------------------------------------------------
# FlushWorker
# ---------------------------------------------------------------------------


@dataclass
class FlushStats:
    flushes: int = 0
    rows_flushed: int = 0
    errors: int = 0
    last_error: str | None = None


class FlushWorker:
    """Background thread that drains ``webhook_staging`` into landing tables.

    Usage::

        worker = FlushWorker(connection_factory=lambda: backend.connect())
        worker.start()
        ...
        worker.stop()

    ``connection_factory`` must return a fresh write-capable DuckDB connection
    each call. The worker closes its connection on stop.
    """

    def __init__(
        self,
        *,
        connection_factory: Callable[[], duckdb.DuckDBPyConnection] | None = None,
        shared_conn: duckdb.DuckDBPyConnection | None = None,
        flush_interval: float = 15.0,
        batch_size: int = 500,
    ) -> None:
        if connection_factory is None and shared_conn is None:
            raise ValueError("one of connection_factory or shared_conn is required")
        self._factory = connection_factory
        self._shared = shared_conn
        self._interval = flush_interval
        self._batch_size = batch_size
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._next_purge = 0.0  # on the monotonic clock; 0 means at the first pass
        self.stats = FlushStats()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="havn-webhook-flush", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def _run(self) -> None:
        # Wait one interval before the first flush so callers (and tests) have
        # a chance to observe a non-zero backlog after staging an event.
        # Without this, the worker drained the backlog synchronously on start
        # and any GET /api/streaming/webhook/status fired moments later
        # observed an already-empty queue, making test_status_reports_backlog
        # racy.
        self._stop.wait(self._interval)
        while not self._stop.is_set():
            try:
                self.flush_once()
            except Exception as e:
                self.stats.errors += 1
                self.stats.last_error = str(e)[:500]
                logger.warning("flush loop error: %s", e)
            self._purge_when_due()
            self._stop.wait(self._interval)

    def _purge_when_due(self) -> None:
        """Delete old flushed events, at most once per ``PURGE_INTERVAL``."""
        if time.monotonic() < self._next_purge:
            return
        self._next_purge = time.monotonic() + PURGE_INTERVAL
        try:
            deleted = self.purge_flushed(KEEP_FLUSHED)
            if deleted:
                logger.debug("deleted %d flushed webhook events", deleted)
        except Exception as e:
            logger.warning("could not delete flushed webhook events: %s", e)

    def flush_once(self) -> int:
        """Drain one batch. Returns rows flushed this call."""
        from havn.engine.observability import ROWS_PROCESSED, STREAMING_EVENTS
        from havn.engine.resource_manager import get_resource_manager

        manager = get_resource_manager()
        conn, owns = self._acquire_conn()
        try:
            WebhookStaging.ensure(conn)

            with manager.acquire_sync("streaming", "webhook-flush", conn=conn):
                sources = conn.execute(
                    f"SELECT source, COUNT(*) AS n FROM {STAGING_TABLE} "
                    f"WHERE flushed = false GROUP BY source"
                ).fetchall()
                if not sources:
                    return 0

                total = 0
                failed: list[str] = []
                for source, _ in sources:
                    # One that cannot be written must not hold back the others.
                    try:
                        flushed = self._flush_source(conn, source)
                    except Exception as e:
                        logger.warning("Webhook %s: its events could not be written: %s", source, e)
                        failed.append(f"landing.{source}: {e}")
                        continue
                    total += flushed
                    if flushed:
                        STREAMING_EVENTS.labels(source=source, status="flushed").inc(flushed)
                        ROWS_PROCESSED.labels(category="streaming").inc(flushed)

                self.stats.flushes += 1
                self.stats.rows_flushed += total
                if failed:
                    raise WebhookFlushError("; ".join(failed))
                return total
        finally:
            if owns:
                try:
                    conn.close()
                except Exception:
                    pass

    def _acquire_conn(self) -> tuple[duckdb.DuckDBPyConnection, bool]:
        """Return (conn, owns_it). When ``owns_it`` is True the caller must close it.

        With a shared connection the worker takes a cursor of it: a cursor has
        its own transaction state, so the flush's transaction can never pick
        up statements another thread runs on the shared connection meanwhile.
        """
        if self._shared is not None:
            from havn.engine.write_queue import cursor_for

            return cursor_for(self._shared), True
        assert self._factory is not None  # guarded in __init__
        return self._factory(), True

    def _flush_source(self, conn: duckdb.DuckDBPyConnection, source: str) -> int:
        """Move one batch for a single source into ``landing.<source>``."""
        validate_identifier(source, "webhook source")
        target = f"landing.{source}"

        conn.execute("CREATE SCHEMA IF NOT EXISTS landing")
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {target} (
                id VARCHAR,
                received_at TIMESTAMP,
                payload JSON
            )
            """
        )

        # Pull up to batch_size IDs we're about to flush.
        ids = [
            r[0]
            for r in conn.execute(
                f"SELECT id FROM {STAGING_TABLE} "
                f"WHERE flushed = false AND source = ? "
                f"ORDER BY received_at LIMIT ?",
                [source, self._batch_size],
            ).fetchall()
        ]
        if not ids:
            return 0

        placeholders = ",".join(["?"] * len(ids))
        conn.execute(
            f"""
            INSERT INTO {target} (id, received_at, payload)
            SELECT id, received_at, payload FROM {STAGING_TABLE}
            WHERE id IN ({placeholders})
            """,
            ids,
        )
        conn.execute(
            f"UPDATE {STAGING_TABLE} SET flushed = true WHERE id IN ({placeholders})",
            ids,
        )
        # The batch is committed: stamp it and tell the live runner.
        try:
            from havn.engine.live.sources import advance_source

            advance_source(conn, target)
        except Exception as e:
            logger.warning("live advance for %s failed: %s", target, e)
        return len(ids)

    def purge_flushed(self, older_than_seconds: int = KEEP_FLUSHED) -> int:
        """Delete flushed events older than ``older_than_seconds``; return how many.

        ``flushed`` is set by a statement of its own, after the one that wrote
        the event to its landing table has committed. An event with the flag
        is therefore in landing; one whose flush failed or is still running
        does not have it, and stays whatever its age.
        """
        conn, owns = self._acquire_conn()
        try:
            WebhookStaging.ensure(conn)
            row = conn.execute(
                f"""
                DELETE FROM {STAGING_TABLE}
                WHERE flushed = true
                  AND received_at < current_timestamp - INTERVAL '1 second' * ?
                """,
                [older_than_seconds],
            ).fetchone()
            return int(row[0]) if row else 0
        finally:
            if owns:
                try:
                    conn.close()
                except Exception:
                    pass

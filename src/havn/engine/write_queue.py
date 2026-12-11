"""Write queue and read pool for DuckDB connection management.

The server opens the warehouse once. This module provides:

- **WriteQueue**: Serial write executor.  All mutations go through a
  single dedicated connection on a background thread, preventing
  concurrent write contention.
- **SharedConnPool**: Read cursors from that same connection. A second,
  read-only connection to the warehouse is not possible: DuckDB refuses to
  open a database file with a different configuration than a connection
  this process already holds, on every platform, and a DuckLake catalog
  can be attached once per process.
"""

from __future__ import annotations

import concurrent.futures
import logging
import queue
import threading
import weakref
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator

import duckdb

from havn.engine.backends.base import WarehouseBackend

logger = logging.getLogger("havn.server")


class WriteQueueFullError(Exception):
    """Raised when the write queue is at capacity."""
    pass


class WriteQueue:
    """Serial write executor.  All mutations go through here.

    The queue has a bounded depth (``maxsize``).  When full, ``submit``
    waits briefly before raising :class:`WriteQueueFullError` so the
    caller gets a clear "server busy" signal instead of hanging.
    """

    def __init__(
        self,
        backend: WarehouseBackend,
        maxsize: int = 50,
    ):
        self._backend = backend
        self._queue: queue.Queue = queue.Queue(maxsize=maxsize)
        self._conn = backend.connect(read_only=False)
        self._thread = threading.Thread(target=self._run, daemon=True, name="havn-write-queue")
        self._thread.start()

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                self._queue.task_done()
                break
            func, args, kwargs, future = item
            try:
                try:
                    result = func(self._conn, *args, **kwargs)
                except Exception as e:
                    try:
                        future.set_exception(e)
                    except (concurrent.futures.InvalidStateError, Exception):
                        logger.exception("Write worker: failed to deliver exception to future")
                else:
                    try:
                        future.set_result(result)
                    except (concurrent.futures.InvalidStateError, Exception):
                        logger.exception("Write worker: failed to deliver result to future")
            except BaseException:
                logger.exception("Write worker: unhandled error processing task")
            finally:
                self._queue.task_done()

    @property
    def busy(self) -> bool:
        """Whether a submitted operation is waiting or running."""
        return self._queue.unfinished_tasks > 0

    @property
    def conn(self) -> duckdb.DuckDBPyConnection:
        """The underlying write connection (for init/setup only)."""
        return self._conn

    def submit(
        self,
        func: Any,
        *args: Any,
        _queue_timeout: float = 5.0,
        **kwargs: Any,
    ) -> concurrent.futures.Future:
        """Submit a write operation to the queue.

        Parameters
        ----------
        func : callable(conn, *args, **kwargs)
            The function to execute.  Receives the write connection as
            the first argument.
        _queue_timeout : seconds to wait for queue space before raising
            WriteQueueFullError.

        Returns a Future whose ``.result(timeout=...)`` delivers the
        return value.
        """
        future: concurrent.futures.Future = concurrent.futures.Future()
        try:
            self._queue.put((func, args, kwargs, future), timeout=_queue_timeout)
        except queue.Full:
            raise WriteQueueFullError(
                "Write queue is full. A long-running operation is in progress. "
                "Try again in a few seconds."
            )
        return future

    def execute(self, sql: str, params: list | None = None, timeout: float = 30) -> Any:
        """Convenience: submit a single SQL statement and wait for the result."""
        def _exec(conn: duckdb.DuckDBPyConnection, sql: str, params: list | None) -> Any:
            return conn.execute(sql, params or [])
        return self.submit(_exec, sql, params).result(timeout=timeout)

    def cursor(self) -> duckdb.DuckDBPyConnection:
        """Return a cursor from the write connection.

        Routes the cursor through :func:`cursor_for` so the warehouse
        catalog is selected on DuckLake — without this, every cursor
        starts on ``memory`` and reads/writes against the wrong catalog
        (e.g. an empty ``memory._havn``).
        """
        return cursor_for(self._conn)

    def close(self, timeout: float = 5.0, *, keep_open_if_running: bool = False) -> bool:
        """Shut down the queue and close the connection; True once closed.

        With ``keep_open_if_running``, a worker still running after
        ``timeout`` seconds keeps the connection and False is returned:
        closing it under a running statement can crash the process.
        Otherwise the connection is closed regardless.
        """
        try:
            self._queue.put(None, timeout=2)
        except queue.Full:
            logger.warning("Write queue is full during shutdown; dropping sentinel")
        self._thread.join(timeout=timeout)
        if self._thread.is_alive():
            if keep_open_if_running:
                logger.warning("Write queue worker did not exit within timeout; leaving its connection open")
                return False
            logger.warning("Write queue worker did not exit within timeout")
        try:
            tag_default_catalog(self._conn, None)
        except Exception:
            pass
        try:
            self._conn.close()
        except Exception:
            pass
        return True


# ---------------------------------------------------------------------------
# Read pool
# ---------------------------------------------------------------------------


def _default_catalog_for(backend: WarehouseBackend) -> str | None:
    """Return the catalog name a fresh cursor must ``USE`` to resolve
    unqualified ``schema.table`` references against this backend.

    DuckDB cursors do not inherit the parent connection's ``USE`` state;
    every cursor starts on ``memory``. On DuckLake the real data lives in
    the attached ``warehouse`` catalog, so cursors must re-enter it or
    every query fails with ``Table ... does not exist``. For plain DuckDB
    the cursor's default catalog (the opened file) is already correct.
    """
    return "warehouse" if backend.name == "ducklake" else None


_conn_default_catalog: "weakref.WeakKeyDictionary[duckdb.DuckDBPyConnection, str]" = (
    weakref.WeakKeyDictionary()
)
_cursor_for_lock = threading.Lock()


def cursor_for(conn: duckdb.DuckDBPyConnection) -> duckdb.DuckDBPyConnection:
    """Return a cursor with the warehouse catalog selected if needed.

    Tracks the per-connection catalog tag via WeakKeyDictionary so that
    garbage-collected connections do not leak entries and recycled
    ``id()`` values do not produce stale routing decisions.
    """
    cur = conn.cursor()
    try:
        cat = _conn_default_catalog.get(conn)
    except TypeError:
        cat = None
    if not cat:
        try:
            cats = [r[0] for r in cur.execute(
                "SELECT database_name FROM duckdb_databases()"
            ).fetchall()]
            if "warehouse" in cats:
                cat = "warehouse"
                try:
                    _conn_default_catalog[conn] = cat
                except TypeError:
                    pass
        except Exception:
            pass
    if cat:
        cur.execute(f"USE {cat}")
    return cur


def tag_default_catalog(
    conn: duckdb.DuckDBPyConnection, catalog: str | None
) -> None:
    """Mark a connection so :func:`cursor_for` knows which catalog to USE.

    WeakKeyDictionary keys auto-evict when the connection is collected,
    so closed connections do not leak.
    """
    if catalog is None:
        try:
            _conn_default_catalog.pop(conn, None)
        except TypeError:
            pass
    else:
        try:
            _conn_default_catalog[conn] = catalog
        except TypeError:
            pass


class SharedConnPool:
    """Read cursors from the shared write connection."""

    def __init__(self, shared_conn: duckdb.DuckDBPyConnection, default_catalog: str | None = None):
        self._conn = shared_conn
        self._default_catalog = default_catalog

    @contextmanager
    def connection(self) -> Generator[duckdb.DuckDBPyConnection, None, None]:
        cursor = self._conn.cursor()
        if self._default_catalog:
            cursor.execute(f"USE {self._default_catalog}")
        try:
            yield cursor
        finally:
            cursor.close()

    def close(self) -> None:
        pass  # shared conn is owned by the WriteQueue


def create_read_pool(
    backend: WarehouseBackend,
    shared_conn: duckdb.DuckDBPyConnection,
) -> SharedConnPool:
    """Create the read pool for ``backend``: cursors of ``shared_conn``."""
    return SharedConnPool(shared_conn, _default_catalog_for(backend))

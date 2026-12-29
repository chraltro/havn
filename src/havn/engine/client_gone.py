"""Stopping what a request reads when nobody waits for the answer any more.

Somebody presses Cancel, closes the tab or gives up on a slow page, and the
connection to the server ends. The server notices (server/disconnect.py) and
tells the reads of that request, which stop. Builds and scripts go on: they are
stopped where they are started.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

import duckdb

logger = logging.getLogger("havn.server")


class Reads:
    """The queries one request is running."""

    def __init__(self) -> None:
        self.gone = False
        self._lock = threading.Lock()
        self._conns: list[duckdb.DuckDBPyConnection] = []

    def stop(self) -> None:
        with self._lock:
            self.gone = True
            for conn in self._conns:
                try:
                    conn.interrupt()
                except duckdb.Error:
                    logger.debug("A read could not be interrupted", exc_info=True)


#: The reads of the request being answered; None outside one.
current_reads: ContextVar[Reads | None] = ContextVar("havn_current_reads", default=None)


def gone() -> bool:
    """Whether whoever asked has left."""
    reads = current_reads.get()
    return reads is not None and reads.gone


@contextmanager
def stopped_when_gone(conn: duckdb.DuckDBPyConnection) -> Iterator[None]:
    """Interrupt ``conn`` when the request this runs for loses its reader."""
    reads = current_reads.get()
    if reads is None:
        yield
        return
    with reads._lock:
        reads._conns.append(conn)
    try:
        yield
    finally:
        with reads._lock:
            reads._conns.remove(conn)

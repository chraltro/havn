"""Telling a log who did what.

havn by itself has one person and keeps no such log. A part that brings more
people (:mod:`havn.parts`) has a class of its own in place of :class:`NoLog`.
"""

from __future__ import annotations

import getpass
import hashlib
import logging

import duckdb

from havn import parts

logger = logging.getLogger("havn.audit")

#: The longest text one entry keeps of a user name, a resource or a detail.
MAX_FIELD = 2000


def query_text(sql: str, limit: int = MAX_FIELD) -> str:
    """A statement as the audit log keeps it: without comments, runs of blanks as one, and not too long.

    The log kept the first 500 characters as sent, so a long comment or a run
    of blanks in front left an entry that named no table. What is cut off is
    told by a hash of the whole statement.
    """
    out: list[str] = []
    i, n, blank = 0, len(sql), False
    while i < n:
        ch = sql[i]
        if ch in ("'", '"'):
            end = i + 1
            while end < n:
                if sql[end] == ch:
                    if end + 1 < n and sql[end + 1] == ch:
                        end += 2
                        continue
                    break
                end += 1
            if blank and out:
                out.append(" ")
            out.append(sql[i:end + 1])
            i, blank = end + 1, False
        elif sql.startswith("--", i):
            end = sql.find("\n", i)
            i, blank = (n if end < 0 else end), True
        elif sql.startswith("/*", i):
            depth, i = 1, i + 2
            while i < n and depth:
                if sql.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif sql.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            blank = True
        elif ch.isspace():
            i, blank = i + 1, True
        else:
            if blank and out:
                out.append(" ")
            out.append(ch)
            i, blank = i + 1, False
    text = "".join(out)
    if len(text) <= limit:
        return text

    mark = f" ... [{len(sql)} characters, sha256 {hashlib.sha256(sql.encode('utf-8', 'replace')).hexdigest()[:16]}]"
    return text[:limit - len(mark)] + mark


class NoLog:
    def write(self, conn: duckdb.DuckDBPyConnection, user: str, action: str, resource: str,
              detail: str | None = None, ip_address: str | None = None) -> None:
        """One thing somebody did."""

    def last(self, conn: duckdb.DuckDBPyConnection, action: str) -> dict[str, dict]:
        """``{resource: {"user", "timestamp"}}`` for the last time each was done."""
        return {}


_NOWHERE = NoLog()


def log_audit(
    conn: duckdb.DuckDBPyConnection,
    user: str,
    action: str,
    resource: str,
    detail: str | None = None,
    ip_address: str | None = None,
) -> None:
    """Write down that ``user`` ("anonymous" when nobody signed in) did ``action`` to ``resource``."""
    (parts.the("log") or _NOWHERE).write(conn, user, action, resource, detail, ip_address)


def last_done(conn: duckdb.DuckDBPyConnection, action: str) -> dict[str, dict]:
    """Who did ``action`` last to each resource, and when. Empty without a log."""
    return (parts.the("log") or _NOWHERE).last(conn, action)


def log_from_command_line(conn: duckdb.DuckDBPyConnection, action: str, resource: str, detail: str | None = None) -> None:
    """The same entry as the server writes, for a command that opens the warehouse itself."""
    try:
        who = getpass.getuser()
    except (OSError, KeyError, ImportError):
        who = "somebody"
    try:
        log_audit(conn, user=f"{who} (command line)", action=action, resource=resource, detail=detail)
    except duckdb.Error:
        logger.warning("Could not write to the audit log", exc_info=True)

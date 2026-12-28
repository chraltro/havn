"""Migration 8: passwords taken out of the messages already in the log.

A database that could not be reached had its whole connection string repeated
in the error, password included, and the run log kept it. New messages are
redacted when they are written (:func:`havn.engine.secrets.redact`).
"""

from __future__ import annotations

import duckdb

from havn.engine.secrets import redact

from ._0001_baseline import existing_columns

_MESSAGES = ("error", "last_error", "log_output", "message")


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    for table, columns in existing_columns(conn).items():
        for column in columns & set(_MESSAGES):
            told = conn.execute(
                f'SELECT DISTINCT "{column}" FROM _havn."{table}" '
                f"WHERE regexp_matches(\"{column}\", '(?i)(password|passwd|pwd)=|://[^\\s/@]+:[^\\s/@]+@')"
            ).fetchall()
            for (text,) in told:
                clean = redact(text)
                if clean != text:
                    conn.execute(f'UPDATE _havn."{table}" SET "{column}" = ? WHERE "{column}" = ?', [clean, text])

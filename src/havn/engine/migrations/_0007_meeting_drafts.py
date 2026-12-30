"""Migration 7: drafts by the language model beside the words of a meeting report.

``meeting_reports.drafts`` holds, as JSON, the texts nobody has taken over yet
and the figures each was written from (:mod:`havn.engine.wizard.meetings.meeting_text`).
A hidden name in one is a stand-in, never the name.
``meeting_schedules.locale`` is the language the scheduled ones are written in,
NULL for a schedule made before this.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    have = existing_columns(conn)
    for table, column in (("meeting_reports", "drafts"), ("meeting_schedules", "locale")):
        if column not in have.get(table, set()):
            conn.execute(f"ALTER TABLE _havn.{table} ADD COLUMN {column} VARCHAR")

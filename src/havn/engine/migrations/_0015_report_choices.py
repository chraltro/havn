"""Migration 15: what is shown in each part of a meeting report, and every version it was prepared in.

``meeting_reports.choices`` holds, as JSON, what a person chose about how the
report looks (:mod:`havn.engine.wizard.meetings.report_layout`), NULL for the usual.
``meeting_report_versions`` keeps the content of each time it was prepared.
What was prepared before this is version 1.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import existing_columns


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    if "choices" not in existing_columns(conn).get("meeting_reports", set()):
        conn.execute("ALTER TABLE _havn.meeting_reports ADD COLUMN choices VARCHAR")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS _havn.meeting_report_versions ("
        "report_id VARCHAR NOT NULL, version INTEGER NOT NULL, content VARCHAR NOT NULL, prepared_at TIMESTAMP NOT NULL, "
        "prepared_by VARCHAR)")
    conn.execute(
        "INSERT INTO _havn.meeting_report_versions "
        "SELECT id, 1, content, prepared_at, prepared_by FROM _havn.meeting_reports r "
        "WHERE content IS NOT NULL AND prepared_at IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM _havn.meeting_report_versions v WHERE v.report_id = r.id)")

"""Migration 4: the meeting reports of the simple view.

``meeting_reports`` holds one row per report: what it contains, the words a
person wrote on it, and, once it is prepared, its frozen content.
``meeting_report_links`` holds the share links of prepared reports, with the
SHA-256 of each key and never the key. ``meeting_schedules`` says which
reports are drafted by a job, and what goes into them.

They are here and not in project files because they hold a company's figures,
and project files are often committed to git.

Read and written by :mod:`havn.engine.meeting_store`. Times are UTC.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import Table, create_statement

TABLES = (
    Table(
        "meeting_reports",
        (
            "id VARCHAR PRIMARY KEY",
            "title VARCHAR NOT NULL",
            "company VARCHAR NOT NULL",
            "period_kind VARCHAR NOT NULL",
            "period_start DATE NOT NULL",
            "period_end DATE NOT NULL",
            "answers VARCHAR NOT NULL",
            "summary VARCHAR NOT NULL DEFAULT ''",
            "comments VARCHAR NOT NULL DEFAULT '{}'",
            "state VARCHAR NOT NULL",
            "content VARCHAR",
            "prepared_at TIMESTAMP",
            "prepared_by VARCHAR",
            "schedule_id VARCHAR",
            "refresh_status VARCHAR",
            "refresh_at TIMESTAMP",
            "created_by VARCHAR NOT NULL",
            "created_at TIMESTAMP NOT NULL",
            "updated_at TIMESTAMP NOT NULL",
        ),
    ),
    Table(
        "meeting_report_links",
        (
            "id VARCHAR PRIMARY KEY",
            "report_id VARCHAR NOT NULL",
            "token_hash VARCHAR NOT NULL",
            "token_hint VARCHAR NOT NULL",
            "expires_at TIMESTAMP NOT NULL",
            "revoked_at TIMESTAMP",
            "revoked_by VARCHAR",
            "created_by VARCHAR NOT NULL",
            "created_at TIMESTAMP NOT NULL",
            "last_viewed_at TIMESTAMP",
            "view_count BIGINT NOT NULL DEFAULT 0",
        ),
    ),
    Table(
        "meeting_schedules",
        (
            "id VARCHAR PRIMARY KEY",
            "title VARCHAR NOT NULL",
            "company VARCHAR NOT NULL",
            "period_kind VARCHAR NOT NULL",
            "answers VARCHAR NOT NULL",
            "day INTEGER NOT NULL",
            "hour INTEGER NOT NULL",
            "job VARCHAR NOT NULL",
            "created_by VARCHAR NOT NULL",
            "created_at TIMESTAMP NOT NULL",
        ),
    ),
)


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute("CREATE SCHEMA IF NOT EXISTS _havn")
    for table in TABLES:
        conn.execute(create_statement(table, ctx.is_lake))

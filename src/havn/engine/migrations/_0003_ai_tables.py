"""Migration 3: the tables of the AI gate.

``ai_column_visibility`` holds the user's decision, per column, on whether a
language model may see that column's values. ``ai_calls`` meters every
language model call the simple view makes, per workspace and month.

Both are read and written by :mod:`havn.engine.ai.gate` and
:mod:`havn.engine.wizard.llm`. Names are stored lower case.
"""

from __future__ import annotations

import duckdb

from ._0001_baseline import Table, create_statement

TABLES = (
    Table(
        "ai_column_visibility",
        (
            "schema_name VARCHAR NOT NULL",
            "table_name VARCHAR NOT NULL",
            "column_name VARCHAR NOT NULL",
            "visible BOOLEAN NOT NULL",
            "reason VARCHAR",
            "decided_by VARCHAR NOT NULL",
            "decided_at TIMESTAMP NOT NULL DEFAULT current_timestamp",
        ),
        constraints=("PRIMARY KEY (schema_name, table_name, column_name)",),
    ),
    Table(
        "ai_calls",
        (
            "id VARCHAR PRIMARY KEY",
            "called_at TIMESTAMP NOT NULL DEFAULT current_timestamp",
            "username VARCHAR",
            "session_id VARCHAR",
            "purpose VARCHAR NOT NULL",
            "provider VARCHAR NOT NULL",
            "model VARCHAR NOT NULL",
            "input_tokens BIGINT",
            "output_tokens BIGINT",
            "estimated BOOLEAN NOT NULL DEFAULT false",
            "prompt_sha256 VARCHAR NOT NULL",
            "columns_sent VARCHAR",
            "ok BOOLEAN NOT NULL",
            "error VARCHAR",
        ),
    ),
)


def up(conn: duckdb.DuckDBPyConnection, ctx) -> None:
    conn.execute("CREATE SCHEMA IF NOT EXISTS _havn")
    for table in TABLES:
        conn.execute(create_statement(table, ctx.is_lake))

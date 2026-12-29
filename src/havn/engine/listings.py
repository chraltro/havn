"""``SHOW TABLES`` for a warehouse where every table is in a schema.

DuckDB lists the tables of the schema ``main``. A havn project has its tables
in landing, bronze, silver and gold, so the answer was always empty.
"""

from __future__ import annotations

import re

_TABLES = (
    'SELECT table_schema AS "schema", table_name AS "name", '
    "CASE table_type WHEN 'VIEW' THEN 'view' ELSE 'table' END AS \"type\" "
    "FROM information_schema.tables WHERE table_catalog = current_database() "
    "AND table_schema NOT IN ('_havn', 'information_schema', 'pg_catalog') ORDER BY 1, 2"
)
_WORDS = re.compile(r"\s*show\s+tables\s*;*\s*", re.IGNORECASE)


def spell_out_tables(sql: str) -> str:
    """``SHOW TABLES`` as a SELECT of the tables in every schema; any other text as it is."""
    if len(sql) > 10_000 or "show" not in sql.lower():
        return sql
    from havn.engine.sql_safety import strip_sql_comments_and_strings

    return _TABLES if _WORDS.fullmatch(strip_sql_comments_and_strings(sql)) else sql

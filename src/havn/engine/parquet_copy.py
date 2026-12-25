"""Copies of tables as Parquet files that come back with the same types.

Parquet has no type for some of DuckDB's: a ``HUGEINT`` (what ``SUM`` of whole
numbers gives) is written as ``DOUBLE``, which also rounds it. Such columns are
written as a type that keeps the value, and the table's own column types are
stored in the file, so that :func:`select_copy` can cast them back.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

import duckdb

from havn.engine.utils import quote_identifier

logger = logging.getLogger("havn.parquet_copy")

_TYPES_KEY = "havn_columns"
# Quoted parts of a type (ENUM values, STRUCT field names) are matched first
# and left as they are. A type ends the entry it is in; a field called HUGEINT
# has its type after it.
_TYPE_TOKENS = re.compile(
    r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"|\b(?:U?HUGEINT|INTERVAL)\b(?=[,)\[]|$)"
)

# DuckDB types that a DuckLake table cannot have; Parquet stores them as text.
_DUCKDB_ONLY = re.compile(r"\bENUM\((?:'(?:[^']|'')*'(?:,\s*)?)+\)|\b(?:BIT|BIGNUM)\b(?=[,)\[]|$)")

Columns = list[tuple[str, str]]


def table_columns(conn: duckdb.DuckDBPyConnection, schema: str, name: str) -> Columns:
    """``[(column, type), ...]`` of a table or view, in order."""
    return conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_catalog = current_database() "
        "AND table_schema = ? AND table_name = ? ORDER BY ordinal_position",
        [schema, name],
    ).fetchall()


def _file_type(data_type: str, whole: str) -> str:
    """The type to write, with ``whole`` in place of the 128-bit whole numbers."""
    def swap(m: re.Match) -> str:
        token = m.group(0)
        if token[0] in "'\"":
            return token
        return "VARCHAR" if token == "INTERVAL" else whole

    return _TYPE_TOKENS.sub(swap, data_type)


def _literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def write_copy(
    conn: duckdb.DuckDBPyConnection, schema: str, name: str, path: Path, *, compression: str = "SNAPPY",
) -> None:
    """Write a table or view to ``path``."""
    columns = table_columns(conn, schema, name)
    types = _literal(json.dumps([[c, t] for c, t in columns]))

    def copy(whole: str) -> None:
        select = ", ".join(
            quote_identifier(c) if (as_type := _file_type(t, whole)) == t
            else f"CAST({quote_identifier(c)} AS {as_type}) AS {quote_identifier(c)}"
            for c, t in columns
        )
        conn.execute(
            f"COPY (SELECT {select} FROM {quote_identifier(schema)}.{quote_identifier(name)}) "
            f"TO {_literal(str(path))} (FORMAT PARQUET, COMPRESSION {compression}, "
            f"KV_METADATA {{{_TYPES_KEY}: {types}}})"
        )

    try:
        copy("DECIMAL(38, 0)")
    except (duckdb.ConversionException, duckdb.OutOfRangeException):
        copy("VARCHAR")  # a value of 39 digits


def stored_types(conn: duckdb.DuckDBPyConnection, path: Path) -> Columns | None:
    """The column types recorded in a file by :func:`write_copy`, None in one without them."""
    try:
        row = conn.execute(
            f"SELECT value FROM parquet_kv_metadata({_literal(str(path))}) WHERE key = ?::BLOB", [_TYPES_KEY],
        ).fetchone()
        return [(str(c), str(t)) for c, t in json.loads(bytes(row[0]))] if row else None
    except (duckdb.Error, ValueError, TypeError) as e:
        logger.debug("No column types in %s: %s", path, e)
        return None


def select_copy(
    conn: duckdb.DuckDBPyConnection, path: Path, columns: Columns | None = None, *, to_ducklake: bool = False,
) -> str:
    """The SELECT that reads a file back with the types the table had.

    ``columns`` are the types to use for a file written before they were
    stored in it; without them such a file is read as it is.
    ``to_ducklake`` leaves the types a DuckLake table cannot have as text.
    """
    source = f"read_parquet({_literal(str(path))})"
    wanted = stored_types(conn, path) or columns or []
    in_file = [(r[0], r[1]) for r in conn.execute(f"DESCRIBE SELECT * FROM {source}").fetchall()]
    if to_ducklake:
        wanted = [(c, _DUCKDB_ONLY.sub("VARCHAR", t)) for c, t in wanted]
    if [c for c, _ in wanted] != [c for c, _ in in_file]:
        return f"SELECT * FROM {source}"
    select = ", ".join(
        # A UNION is a STRUCT in the file and has no cast back, and "NULL" is
        # the type of a column that never had a value.
        quote_identifier(c) if t == found or "UNION(" in t or '"NULL"' in t
        else f"CAST({quote_identifier(c)} AS {t}) AS {quote_identifier(c)}"
        for (c, t), (_, found) in zip(wanted, in_file)
    )
    return f"SELECT {select} FROM {source}"

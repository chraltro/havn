"""What a table was built from, so that the next run can tell whether anything of it has changed.

Before a table is built, each table it reads gets a version: how many rows it has, its columns, and a sum over the
hash of every row. The versions are kept with the build. When they are the same at the next run, building again would
give the same table.

That only holds for a query that gives the same rows for the same input. One that asks what day it is, reads a file or
calls a function havn does not know is never compared, and neither is a Python model. Those are built whenever
something may have changed.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator

import duckdb
import sqlglot
from sqlglot import exp

from havn.engine.database import is_ducklake_connection, meta_column_exists
from havn.engine.utils import in_transaction, quote_path

from .models import SQLModel

#: A table with more rows than this is not read through to compare it.
LARGEST = 50_000_000
#: Answers that depend on when, where or how often they are asked for.
_MOVING = re.compile(
    r"now|today|ago|age|random|setseed|uuid(v\d)?|gen_random_uuid|nextval|currval|getvariable|user|stats|"
    r"query|query_table|"
    r"(get_|session_|txid_|inet_|pg_|has_)\w+|current_\w+|localtime\w*|transaction_timestamp|in_search_path|\w*sleep\w*"
)
_MOVING_WORD = re.compile(r"current_\w+|localtime\w*|session_user")
#: What stands before a parenthesis and is syntax, or a check havn has a name for.
_SYNTAX = frozenset({
    "cast", "try_cast", "coalesce", "columns", "extract", "exclude", "replace", "rename", "grouping", "grouping_id",
    "ifnull", "in", "any", "all", "some", "exists", "over", "filter", "values", "as", "on", "using", "and", "or", "not",
    "when", "then", "else", "case", "within", "group", "by", "partition", "from", "join", "where", "having", "select",
    "distinct", "with", "union", "intersect", "except", "between", "like", "ilike", "is", "decimal", "numeric",
    "varchar", "char", "struct", "pivot", "unpivot", "for", "sets", "rollup", "cube", "qualify", "interval", "lateral",
    "no_nulls", "unique", "accepted_values",
})
_TABLE_FUNCTIONS = frozenset({"unnest", "range", "generate_series", "json_each", "json_tree"})
_steady: frozenset[str] = frozenset()


def _steady_functions(conn: duckdb.DuckDBPyConnection) -> frozenset[str]:
    """DuckDB's own functions that give the same answer to the same question."""
    global _steady
    if not _steady:
        names = conn.execute(
            "SELECT lower(function_name) FROM duckdb_functions() WHERE internal "
            "AND function_type IN ('scalar', 'aggregate', 'window', 'macro') GROUP BY ALL "
            "HAVING bool_and(coalesce(stability, '') <> 'VOLATILE')"
        ).fetchall()
        _steady = frozenset(n for (n,) in names if not _MOVING.fullmatch(n)) | _TABLE_FUNCTIONS | _SYNTAX
    return _steady


def _unsteady_word(conn: duckdb.DuckDBPyConnection, sql: str, names: set[str]) -> str | None:
    """The first word of ``sql`` that may give another answer next time. ``names`` are what it calls its own tables."""
    own = conn.execute("SELECT lower(function_name) FROM duckdb_functions() WHERE NOT internal").fetchall()
    steady = (_steady_functions(conn) | {n for n in names if not _MOVING.fullmatch(n)}) - {n for (n,) in own}
    tokens = sqlglot.tokenize(sql, read="duckdb")
    for token, after in zip(tokens, [*tokens[1:], None], strict=True):
        word = token.text.lower()
        if token.token_type == sqlglot.TokenType.STRING:
            continue
        called = after is not None and after.token_type == sqlglot.TokenType.L_PAREN and word.isidentifier()
        if _MOVING_WORD.fullmatch(word) or (called and word not in steady):
            return word
    return None


def _odd_table(model: SQLModel) -> str | None:
    """Something the query reads that is not among the tables the model is known to depend on."""
    if model.ast is None or next(model.ast.find_all(exp.TableSample), None) is not None:
        return "its query"
    named = {cte.alias_or_name.lower() for cte in model.ast.find_all(exp.CTE)}
    for table in model.ast.find_all(exp.Table):
        name = f"{table.db}.{table.name}".lower().lstrip(".")
        if table.catalog or not (isinstance(table.this, exp.Func) or name in named or name in model.depends_on):
            return name or "its query"
    return None


def why_not_compared(conn: duckdb.DuckDBPyConnection, model: SQLModel) -> str | None:
    """What makes ``model`` one that can come out differently from the same input, or None."""
    if model.is_python:
        return "it is a Python model"
    if model.source_freshness:
        return "it checks how old its source is"
    names = {a.name.lower() for a in model.ast.find_all(exp.TableAlias)} if model.ast is not None else set()
    try:
        for sql in (model.query, *model.assertions):
            word = _unsteady_word(conn, sql, names)
            if word:
                return f"it uses {word}"
        odd = _odd_table(model)
    except sqlglot.errors.SqlglotError:
        odd = "its query"
    return f"{odd} cannot be followed" if odd else None


def _tables(conn: duckdb.DuckDBPyConnection, model: SQLModel, model_map: dict[str, SQLModel]) -> Iterator[str]:
    """The tables ``model`` gets its rows from, looking through views. Raises ValueError when they cannot be told."""
    why = why_not_compared(conn, model)
    if why:
        raise ValueError(why)
    for name in model.depends_on:
        parent = model_map.get(name)
        if parent is not None and parent.materialized in ("view", "ephemeral"):
            yield from _tables(conn, parent, model_map)
        else:
            yield name


def _path_of(conn: duckdb.DuckDBPyConnection, name: str) -> str:
    schema, _, table = name.partition(".")
    found = conn.execute(
        "SELECT table_schema, table_name FROM information_schema.tables WHERE table_catalog = current_database() "
        "AND lower(table_schema) = ? AND lower(table_name) = ? AND table_type = 'BASE TABLE'", [schema, table],
    ).fetchall()
    if len(found) != 1:
        raise ValueError(f"{name} is not a table")
    return quote_path(*found[0])


def row_count(conn: duckdb.DuckDBPyConnection, name: str) -> int:
    """How many rows the table ``name`` has. Raises ValueError when there is no such table."""
    [(rows,)] = conn.execute(f"SELECT count(*) FROM {_path_of(conn, name)}").fetchall()
    return rows


def _version(conn: duckdb.DuckDBPyConnection, name: str) -> str:
    path, rows = _path_of(conn, name), row_count(conn, name)
    if rows > LARGEST:
        raise ValueError(f"{name} has more than {LARGEST:,} rows")
    [(content,)] = conn.execute(f"SELECT sum(hash(havn_row)::HUGEINT) FROM {path} AS havn_row").fetchall()
    columns = [r[:2] for r in conn.execute(f"DESCRIBE {path}").fetchall()]
    return f"{rows}:{hashlib.sha256(repr(columns).encode()).hexdigest()[:16]}:{content}"


def versions(
    conn: duckdb.DuckDBPyConnection, model: SQLModel, model_map: dict[str, SQLModel],
) -> tuple[dict[str, str], str | None]:
    """``({table: version}, None)`` for what ``model`` reads now, or ``({}, why it cannot be compared)``."""
    if is_ducklake_connection(conn) or in_transaction(conn):
        return {}, "this warehouse is not compared"
    try:
        read = {name: _version(conn, name) for name in sorted(set(_tables(conn, model, model_map)))}
    except (ValueError, duckdb.Error) as e:
        return {}, str(e)
    return read, None if read else "it reads no table"


def remembered(conn: duckdb.DuckDBPyConnection, model: SQLModel) -> dict[str, str]:
    """The versions ``model`` was built from. Empty when that is not known."""
    if not meta_column_exists(conn, "model_inputs"):
        return {}
    return dict(conn.execute(
        "SELECT source, version FROM _havn.model_inputs WHERE model_path = ?", [model.full_name]).fetchall())


def remember(conn: duckdb.DuckDBPyConnection, model: SQLModel, read: dict[str, str]) -> None:
    """Keep what ``model`` was built from, in the transaction the build is in."""
    if not meta_column_exists(conn, "model_inputs"):
        return
    conn.execute("DELETE FROM _havn.model_inputs WHERE model_path = ?", [model.full_name])
    for source, version in read.items():
        conn.execute("INSERT INTO _havn.model_inputs VALUES (?, ?, ?)", [model.full_name, source, version])

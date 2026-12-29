"""The files a governed statement names, however it names them.

A path can be written in more ways than one: with escapes, in pieces that
DuckDB joins, as an expression, as a parameter, as ``file:`` or from ``~``.
What is checked here is the name DuckDB ends up with, and an expression is
replaced by its value, so that the name that was checked is the one opened.
"""

from __future__ import annotations

import glob as _glob
import os
import re
import threading
from collections.abc import Iterable
from itertools import islice
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import duckdb
import sqlglot
from sqlglot import exp

from .rewrite import GovernanceError
from .trace import function_name

WAREHOUSE = "That path is part of the warehouse and is not available to you."
_PROTECTED_SUFFIXES = (".duckdb", ".duckdb.wal", ".duckdb.tmp", ".ddb", ".wal")
_PROTECTED_SEGMENTS = (".havn", "_backups")
#: What the system tells of a running program, the server's own environment among it.
_PROCESS = re.compile(r"^/proc/(?:\d+|self|thread-self)(?:/|$)")
_MOST_FILES = 20_000

#: Table functions that open no file, whatever they are given.
_NO_FILE = frozenset({
    "range", "generate_series", "unnest", "json_each", "json_tree", "repeat", "repeat_row",
    "summary", "test_all_types", "test_vector_types",
})
#: What an argument may be made of and still be read as it stands.
_PLAIN = (exp.Literal, exp.Array, exp.Struct, exp.Map, exp.Boolean, exp.Null, exp.Neg, exp.Paren,
          exp.PropertyEQ, exp.Identifier, exp.Tuple)

_local = threading.local()


def _calculator() -> duckdb.DuckDBPyConnection:
    """A database with nothing in it that can open nothing, to work out a text."""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = duckdb.connect(":memory:")
        conn.execute("SET enable_external_access = false")
        conn.execute("SET python_enable_replacements = false")
        conn.execute("SET lock_configuration = true")
        _local.conn = conn
    return conn


def _value(sql: str) -> Any:
    return _calculator().execute(f"SELECT {sql}").fetchall()[0][0]


def texts(value: Any) -> list[str]:
    """Every text in ``value``, inside lists and structs too."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [t for pair in value.items() for v in pair for t in texts(v)]
    if isinstance(value, (list, tuple, set)):
        return [t for v in value for t in texts(v)]
    return [str(value)] if isinstance(value, os.PathLike) else []


def string_literals(sql: str) -> list[str]:
    """Every string constant and double-quoted identifier in ``sql``, as DuckDB reads it."""
    from havn.engine.sql_safety import duckdb_tokens

    try:
        tokens = duckdb_tokens(sql)
    except Exception:
        return re.findall(r"'((?:[^']|'')*)'", sql) + re.findall(r'"((?:[^"]|"")*)"', sql)
    out: list[str] = []
    run: list[str] = []

    def joined() -> None:
        if len(run) > 1:  # constants on lines after each other are one text
            out.extend(_read_constant("\n".join(run)))
        run.clear()

    for k, (offset, kind) in enumerate(tokens):
        if kind == duckdb.token_type.comment:
            continue
        end = tokens[k + 1][0] if k + 1 < len(tokens) else len(sql)
        text = sql[offset:end].strip()
        if kind == duckdb.token_type.string_const:
            out.extend(_read_constant(text))
            run.append(text)
            continue
        joined()
        if text.startswith('"'):
            out.append(text[1:-1].replace('""', '"') if text.endswith('"') and len(text) > 1 else text.strip('"'))
    joined()
    return out


def without_comments(sql: str) -> str:
    from havn.engine.sql_safety import duckdb_tokens

    tokens = duckdb_tokens(sql)
    ends = [offset for offset, _ in tokens[1:]] + [len(sql)]
    return "".join(" " if kind == duckdb.token_type.comment else sql[offset:end]
                   for (offset, kind), end in zip(tokens, ends))


def _read_constant(text: str) -> list[str]:
    if re.fullmatch(r"'(?:[^']|'')*'", text):
        return [text[1:-1].replace("''", "'")]
    try:
        return texts(_value(text))
    except duckdb.Error:
        return [text.strip("'$")]


def fixed_names(sql: str, params: Any) -> tuple[str, list[str]]:
    """``sql`` with every file name that is worked out written as its value, and the names it was given as parameters.

    Refuses a name that cannot be told before the statement runs.
    """
    if "(" not in sql and not params:
        return sql, []
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except (sqlglot.errors.SqlglotError, RecursionError):
        return sql, []  # what cannot be read is refused where it is governed
    if isinstance(tree, exp.Command):
        if str(tree.this).upper() != "EXPLAIN":
            return sql, []
        from havn.engine.sql_safety import _explain_target

        wrapped = _explain_target(sql) or ""
        fixed, names = fixed_names(wrapped, params)
        return sql[:len(sql) - len(wrapped)] + fixed, names
    names: list[str] = []
    changed = False
    for arg in _file_arguments(tree):
        if isinstance(arg, exp.Column) and not arg.table:
            names.append(arg.name)  # read_csv("sales.csv"): DuckDB takes the name as a text
            continue
        kinds = [n for n in arg.walk() if not isinstance(n, _PLAIN)]
        if not kinds:
            continue
        if all(isinstance(n, (exp.Placeholder, exp.Parameter)) for n in kinds):
            names += texts(params)
            continue
        if any(isinstance(n, (exp.Placeholder, exp.Parameter)) for n in kinds):
            _refuse_unknown()
        try:
            value = _value(arg.sql(dialect="duckdb"))
        except duckdb.Error:
            _refuse_unknown()
        names += texts(value)
        if isinstance(value, str) or (isinstance(value, list) and all(isinstance(v, str) for v in value)):
            arg.replace(exp.convert(value))
            changed = True
        elif texts(value):
            _refuse_unknown()
    return (tree.sql(dialect="duckdb") if changed else sql), names


def _refuse_unknown() -> None:
    raise GovernanceError(
        "The name of a file has to be known before the statement runs. Write it out as text, "
        "or work it out in Python first."
    )


def _file_arguments(tree: exp.Expression) -> list[exp.Expression]:
    found: list[exp.Expression] = []
    for node in tree.find_all(exp.Table, exp.Lateral):
        call = node.this
        if not isinstance(call, exp.Func):
            continue
        name = function_name(call).lower()
        if name in ("query", "query_table"):
            raise GovernanceError(f"{name}() is not available in governed sessions. Write the query itself.")
        if name in _NO_FILE or name.startswith(("duckdb_", "pragma_")):
            continue
        for value in call.args.values():
            for arg in value if isinstance(value, list) else [value]:
                if isinstance(arg, (exp.EQ, exp.PropertyEQ, exp.Kwarg)):
                    arg = arg.expression  # a named argument: read_csv(..., delim = ',')
                if isinstance(arg, exp.Expression):
                    found.append(arg)
    for copy in tree.find_all(exp.Copy):
        found += [f for f in copy.args.get("files") or [] if isinstance(f, exp.Expression)]
    return found


def check_names(
    names: Iterable[str], protected: list[Path], cwd: Path | None = None, message: str = WAREHOUSE,
) -> None:
    """Refuse a name that leads to the warehouse, its WAL, snapshots or backups."""
    # A name that is not whole is looked for from the project folder and from where the server
    # runs: the database reads it from the second, whatever the first is.
    bases = list(dict.fromkeys([Path(cwd or os.getcwd()), Path(os.getcwd())]))
    prot = [str(p).replace("\\", "/").lower() for p in protected]
    for name in names:
        for text in _spellings(name.strip()):
            norm = text.replace("\\", "/").lower()
            if any(norm.endswith(s) or (s + "/") in norm for s in _PROTECTED_SUFFIXES):
                raise GovernanceError("Reading or attaching DuckDB database files is not available to you.")
            if any(f"/{seg}/" in f"/{norm}/" or norm.startswith(seg) for seg in _PROTECTED_SEGMENTS):
                raise GovernanceError("Pipeline Rewind snapshots and backups are not available to you.")
            for start in [None] if os.path.isabs(text) else bases:
                whole = text if start is None else str(start / text)
                for path in [whole, *(_reached(whole, protected, message) if re.search(r"[*?\[]", whole) else ())]:
                    try:
                        resolved = str(Path(path).resolve()).replace("\\", "/").lower()
                    except (OSError, ValueError, RuntimeError):
                        continue
                    if _PROCESS.match(resolved) or _PROCESS.match(os.path.normpath(path)):
                        raise GovernanceError("What the system tells of running programs is not available to you.")
                    if any(resolved == root or resolved.startswith(root + "/") for root in prot):
                        raise GovernanceError(message)


def _spellings(text: str) -> list[str]:
    """The paths ``text`` may stand for. None for an address on the network."""
    if m := re.match(r"file:(?://(?:localhost)?(?=/))?", text, re.IGNORECASE):
        text = text[m.end():]
        found = [text, unquote(text)]
    elif "://" in text:
        return []
    else:
        found = [text]
    found += [os.path.expanduser(t) for t in found if t.startswith("~")]
    return [t for t in dict.fromkeys(found) if t and "\0" not in t]


def _reached(pattern: str, protected: list[Path], message: str) -> list[str]:
    """What a pattern leads to: any file through a link, and what is protected by its own name.

    The database's ``*`` also takes names that begin with a dot, which Python's does not.
    """
    parts = Path(os.path.normpath(pattern)).parts
    first = next((k for k, part in enumerate(parts) if re.search(r"[*?\[]", part)), len(parts))
    start = Path(*parts[:first]) if first else Path()
    try:
        rest, start = parts[first:], start.resolve()
    except (OSError, RuntimeError):
        rest = parts[first:]
    if start == Path(start.anchor) and rest and _segment(rest[0], "proc"):
        raise GovernanceError(message)
    for root in protected:
        files = [root]
        if root.is_dir():
            files += [Path(d) / f for d, _, fs in islice(os.walk(root), _MOST_FILES) for f in fs]
        for file in files:
            if file.is_relative_to(start) and _matches(rest, file.relative_to(start).parts):
                raise GovernanceError(message)
    found = list(islice(_glob.iglob(pattern, recursive=True), _MOST_FILES + 1))
    if len(found) > _MOST_FILES:
        raise GovernanceError("That pattern matches too many files to look through. Name a folder further in.")
    return found


def _segment(pattern: str, name: str) -> bool:
    import fnmatch

    return pattern == "**" or fnmatch.fnmatchcase(name.lower(), pattern.lower())


def _matches(pattern: tuple[str, ...], names: tuple[str, ...]) -> bool:
    if not pattern:
        return not names
    if pattern[0] == "**":
        return any(_matches(pattern[1:], names[k:]) for k in range(len(names) + 1))
    return bool(names) and _segment(pattern[0], names[0]) and _matches(pattern[1:], names[1:])

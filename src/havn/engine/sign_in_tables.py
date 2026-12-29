"""What people sign in with is read by nobody, administrators included.

``_havn.users``, ``_havn.tokens`` and ``_havn.password_links`` can be queried by an administrator, without the columns a
password, a token or the key of a link is checked against. Those are scrambled, but a scrambled password can be guessed at in peace by whoever has it.
"""

from __future__ import annotations

import re

import duckdb
import sqlglot
from sqlglot import exp

#: The columns that are left out, for each table in ``_havn``.
KEPT_BACK = {
    "users": ("password_hash", "password_salt", "password_iterations"),
    "tokens": ("token",),
    "password_links": ("key_hash",),
}
_NAMES = "|".join(KEPT_BACK)
_READS = re.compile(rf'(?<![\w"])"?_havn"?\s*\.\s*(?:"(?:{_NAMES})"|(?:{_NAMES})\b)', re.IGNORECASE)
# Functions that take a table's name as text and show the lowest and highest values in it.
_BY_NAME = re.compile(rf"\b(?:pragma_)?(?:storage|metadata)_info\s*\([^)]*\b(?:{_NAMES})\b", re.IGNORECASE)
_CANNOT = "havn cannot tell what this query would show of the tables people sign in with. Write it as a plain SELECT."


class SignInTableError(ValueError):
    """The query would show what people sign in with."""


def mentions(sql: str) -> bool:
    """Whether ``sql`` reads one of the tables."""
    from havn.engine.sql_safety import strip_sql_comments_and_strings

    # The quick look first: nearly no query has the word.
    return "_havn" in sql.lower() and _READS.search(strip_sql_comments_and_strings(sql)) is not None


def _through_a_view(conn: duckdb.DuckDBPyConnection, sql: str) -> str | None:
    """The view ``sql`` names that reads one of the tables, itself or through another view."""
    views = conn.execute("SELECT view_name, sql FROM duckdb_views() WHERE NOT internal").fetchall()
    found = {name for name, body in views if mentions(body or "")}
    while found and (more := {name for name, body in views if name not in found and _names(body or "", found)}):
        found |= more
    return next((name for name in sorted(found) if _names(sql, {name})), None)


def _names(sql: str, names: set[str]) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", sql, re.IGNORECASE) for n in names)


def without_secrets(conn: duckdb.DuckDBPyConnection, sql: str) -> str:
    """``sql`` with the tables people sign in with read without the secret columns.

    Raises :class:`SignInTableError` when that cannot be done.
    """
    if view := _through_a_view(conn, sql):
        raise SignInTableError(f"{view} reads the tables people sign in with, so it is not shown.")
    if _BY_NAME.search(sql):
        raise SignInTableError(_CANNOT)
    if not mentions(sql):
        return sql
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError as e:
        raise SignInTableError(_CANNOT) from e
    if isinstance(tree, exp.Describe):  # names and types of columns only
        return sql
    if not isinstance(tree, exp.Query):
        raise SignInTableError(_CANNOT)
    used: dict[str, exp.Expression] = {}
    for table in list(tree.find_all(exp.Table)):
        name = table.name.lower()
        if table.db.lower() != "_havn" or name not in KEPT_BACK:
            continue
        used[name] = sqlglot.parse_one(f"SELECT * EXCLUDE ({', '.join(KEPT_BACK[name])}) FROM _havn.{name}", read="duckdb")
        table.set("this", exp.to_identifier(f"_havn_{name}_shown"))
        table.set("db", None)
        table.set("catalog", None)
        if not table.args.get("alias"):
            table.set("alias", exp.TableAlias(this=exp.to_identifier(name)))
        for column in tree.find_all(exp.Column):
            if column.table.lower() == name and column.db.lower() == "_havn":
                column.set("db", None)
                column.set("catalog", None)
    for name, shown in used.items():
        tree = tree.with_(f"_havn_{name}_shown", as_=shown, append=True)
        # First, so that the query's own WITH can read it.
        ctes = tree.args.get("with_") or tree.args["with"]
        ctes.set("expressions", [ctes.expressions[-1], *ctes.expressions[:-1]])
    changed = tree.sql(dialect="duckdb")
    # Outside the lists above nothing may read the tables, or the query is not run.
    rest = changed
    for shown in used.values():
        rest = rest.replace(shown.sql(dialect="duckdb"), "", 1)
    if mentions(rest):
        raise SignInTableError(_CANNOT)
    return changed

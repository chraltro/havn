"""Pre-query governance: masking plus row-level security, verified by the plan.

:func:`govern_query` is the one function every read path calls. It

1. resolves every relation the query names the way DuckDB will (quoting,
   case, ``catalog.table`` spellings, unqualified names) and rewrites the
   references as ``schema.name`` so the rest of the pipeline sees one
   spelling;
2. refuses what it cannot follow: ``_havn`` for non-admins, a view or model
   whose lineage could not be traced while it reads masked columns, a SQL
   macro whose body reads a governed table, a dynamic ``PIVOT`` over one,
   storage-statistics functions;
3. applies column masking, with explicit and lineage-inherited policies:
   every reference to a relation with a masked column becomes ``(SELECT *
   REPLACE (<mask> AS col) FROM t) AS t`` (:mod:`.source`);
4. applies row policies the same way: every view whose body reads a
   row-protected table is inlined, and every reference to a row-protected
   table becomes ``(SELECT * FROM t WHERE <filter>) AS t``. A built table the
   filter cannot follow, because it added the rows up without the column the
   filter reads, is worked out again from the filtered tables. Aliases, CTEs, subqueries, joins, set operations, LATERAL, correlated subqueries and
   every way DuckDB has to name a column all work on what comes out of that;
5. checks that DuckDB's own parser finds no more governed tables in the
   result than were wrapped, and asks for the plan (``EXPLAIN``) to see that
   none of them is scanned more often than the rewritten query accounts for.
   That is the backstop for anything step 1 did not see: a path DuckDB
   resolves that the rewriter does not know about shows up as an extra
   table or scan, and the query is refused.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import duckdb
import sqlglot
from sqlglot import exp

from havn.engine.masking_rewriter import MaskedColumnAccessError
from havn.engine.sign_in_tables import SignInTableError, without_secrets

from .catalog import (
    INTERNAL_SCHEMA,
    CatalogInfo,
    Key,
    ViewerPolicies,
    called_functions,
    get_snapshot,
    is_cte_reference,
)
from .source import read_through, shorten_columns, write_targets
from .trace import function_name, spell_out
from .viewer import Viewer, viewer_from_user

logger = logging.getLogger("havn.governance")


class GovernanceError(MaskedColumnAccessError):
    """A query was refused because governance could not be applied to it.

    Subclasses MaskedColumnAccessError so every caller that already turns a
    masking refusal into a 403 handles this the same way.
    """


class NotPlanned(GovernanceError):
    """The query reads a governed table and does not plan at all: a column that is not there, or a mistake in the SQL."""


# Table functions that read storage-level statistics (per-segment min/max
# values), which would expose a masked column's values or a filtered
# table's rows without scanning it.
_STATS_FUNCTIONS = frozenset({
    "pragma_storage_info", "storage_info", "pragma_metadata_info",
})
# The same for an expression: ``stats(col)`` is worked out from what the
# storage knows of the whole column, before any filter.
_COLUMN_STATS_FUNCTIONS = frozenset({"stats"})

#: Where the database says how many rows a table holds: the column that says it, and the ones that name the table.
_ROW_COUNTS = {
    "duckdb_tables": ("estimated_size", "(lower(schema_name), lower(table_name))"),
    "pg_class": ("reltuples", "lower(relname)"),
}

#: Where the database describes its own tables.
_ABOUT_TYPES = frozenset({"information_schema", "pg_catalog", "sqlite_master", "sqlite_schema"})

#: The columns by which the database's own lists say which schema a row is about: by its
#: name, by the number of the schema, or by the number of the table.
_SCHEMA_NAMED = ("schema_name", "table_schema", "schemaname", "nspname", "constraint_schema",
                 "sequence_schema", "specific_schema", "routine_schema")
_SCHEMA_NUMBERED = ("relnamespace", "connamespace", "typnamespace", "pronamespace")
_TABLE_NUMBERED = ("attrelid", "adrelid", "indrelid", "conrelid")

#: SHOW ALL TABLES and its short forms as a SELECT, which can be read through like any other.
_ALL_TABLES = (
    'SELECT database_name AS "database", schema_name AS "schema", table_name AS "name", '
    "list(column_name ORDER BY column_index) AS column_names, "
    "list(data_type ORDER BY column_index) AS column_types, "
    "database_name = 'temp' AS \"temporary\" "
    "FROM duckdb_columns() WHERE NOT internal GROUP BY ALL ORDER BY ALL"
)
_LISTINGS = (["show", "all", "tables"], ["describe"], ["desc"], ["show"])
_columns_of: dict[str, tuple[str, ...]] = {}

_EXPLAIN_RE = re.compile(
    r"^\s*explain(?![A-Za-z0-9_])\s*(?:analy[sz]e(?![A-Za-z0-9_])\s*)?(?:\([^()]*\)\s*)?",
    re.IGNORECASE,
)


def made_from(sql: str, columns: list[str], masks, conn) -> dict[str, str]:
    """``{result column: method}`` of the ``columns`` of ``sql`` that are made from a column in ``masks``."""
    from .lineage import load_model_lineage, trace_columns, with_inlined
    from havn.engine.sql_analysis import fetch_column_catalog

    by_column = {(f"{p['schema_name']}.{p['table_name']}".lower(), p["column_name"].lower()): p["method"] for p in masks}
    by_name = {column: method for (_, column), method in by_column.items()}
    try:
        record = trace_columns(sql, with_inlined(fetch_column_catalog(conn), load_model_lineage(conn)))
    except Exception as e:  # noqa: BLE001 - a sign beside the result, not the mask itself
        logger.debug("Masked columns not named: %s", e)
        record = None
    made = list(record["columns"].values()) if record and record["traced"] else []
    if len(made) != len(columns):
        return {c: by_name[c.lower()] for c in columns if c.lower() in by_name}
    found = {c: next((by_column[s] for s in map(tuple, entry["sources"]) if s in by_column), None)
             for c, entry in zip(columns, made)}
    return {c: method for c, method in found.items() if method}


@dataclass
class GovernedQuery:
    """The SQL to run for a viewer, and what still has to happen to the result."""

    sql: str
    viewer: Viewer
    rewritten: bool = False
    handled_ids: set[str] = field(default_factory=set)
    masks: list[dict] = field(default_factory=list)
    masking_rewritten: bool = False
    #: The query reads a table that a row policy filters for this viewer.
    filtered: bool = False
    #: The query as it was asked, every table with its schema; empty when nothing in it is masked.
    asked: str = ""

    def hidden(self, columns: list[str], conn) -> dict[str, str]:
        """``{result column: method}`` of the columns made from something this viewer sees masked."""
        return made_from(self.asked, columns, self.masks, conn) if self.masks else {}

    @property
    def needs_post_mask(self) -> bool:
        """Whether some active policy may still need the post-query pass."""
        if not self.masks:
            return False
        return any(p["id"] not in self.handled_ids for p in self.masks)

    def post_mask(self, columns: list[str], rows: list[list[Any]], conn) -> list[list[Any]]:
        """Mask result rows by column name for policies the rewrite did not handle."""
        if not self.masks or not rows:
            return rows
        from havn.engine.masking import apply_masking

        return apply_masking(
            columns, rows, self.viewer.role, conn,
            skip_policy_ids=self.handled_ids if self.masking_rewritten else None,
            policies=self.masks,
        )


def viewer_policies(
    conn: duckdb.DuckDBPyConnection,
    viewer: Viewer | dict | None,
    project_dir: Path | None = None,
) -> ViewerPolicies:
    v = viewer_from_user(viewer)
    return get_snapshot(conn, project_dir, simple_view=v.simple_view, on_page=v.on_page).for_viewer(v)


def is_governed(conn, viewer, project_dir: Path | None = None) -> bool:
    """Whether any masking or row policy applies to ``viewer``."""
    v = viewer_from_user(viewer)
    try:
        return viewer_policies(conn, v, project_dir).subject_to_policies
    except Exception:
        logger.warning("Could not evaluate governance for %s", v.username, exc_info=True)
        # Fail closed for non-admins: treat them as governed.
        return not v.is_admin


def _refuse(message: str) -> None:
    raise GovernanceError(message)


def split_explain(sql: str) -> tuple[str, str]:
    """``("EXPLAIN ANALYZE ", "SELECT ...")`` for an EXPLAIN, else ``("", sql)``."""
    prefix = ""
    rest = sql
    while True:
        m = _EXPLAIN_RE.match(rest)
        if not m or m.end() == 0:
            break
        prefix += rest[: m.end()]
        rest = rest[m.end():]
    return prefix, rest


def _mentions(sql: str, names: set[str]) -> bool:
    from havn.engine.sql_safety import strip_sql_comments_and_strings

    cleaned = strip_sql_comments_and_strings(sql)
    for ident in re.findall(r'"([^"]*)"|([A-Za-z_][A-Za-z0-9_$]*)', cleaned):
        word = (ident[0] or ident[1]).lower()
        if word in names:
            return True
    return False


# ---------------------------------------------------------------------------
# Reference checks
# ---------------------------------------------------------------------------


def _check_references(
    tree: exp.Expression,
    vp: ViewerPolicies,
    catalog: CatalogInfo,
    targets: set[int],
) -> None:
    governed = vp.governed_base_tables()
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            fname = (table.this.name if hasattr(table.this, "name") else "") or ""
            if fname.lower() in _STATS_FUNCTIONS:
                _refuse(f"{fname}() reads storage statistics and is not available to you.")
            continue
        if is_cte_reference(table):
            continue
        key = catalog.resolve(table)
        if not isinstance(key, tuple):
            continue
        if key[0] in vp.blocked_schemas and id(table) not in targets:
            _refuse(f"The {INTERNAL_SCHEMA} schema holds havn's own metadata and is admin-only.")
        if key in vp.opaque:
            _refuse(f"{key[0]}.{key[1]} cannot be governed for you: {vp.opaque[key]}.")
        if catalog.is_view(key):
            reach = set(catalog.closure(key))
            blocked = {k for k in reach if k[0] in vp.blocked_schemas}
            if blocked:
                _refuse(
                    f"The view {key[0]}.{key[1]} reads {INTERNAL_SCHEMA} metadata, which is admin-only."
                )
            opaque = sorted(k for k in reach if k in vp.opaque)
            if opaque:
                k = opaque[0]
                _refuse(f"{key[0]}.{key[1]} reads {k[0]}.{k[1]}, which cannot be governed for you: {vp.opaque[k]}.")
            view = catalog.views[key]
            if view.query is None and reach & governed:
                _refuse(f"The view {key[0]}.{key[1]} could not be analysed, and it reads governed data.")
    for name in called_functions(tree):
        if name in _STATS_FUNCTIONS or (name in _COLUMN_STATS_FUNCTIONS and _reaches(tree, vp, catalog, governed)):
            _refuse(f"{name}() reads storage statistics and is not available to you.")
        macro = catalog.macros.get(name)
        if macro is None:
            continue
        if not macro.parsed or set(catalog.macro_closure(name)) & governed:
            _refuse(
                f"The macro {name}() reads governed data, which masking and row "
                "policies cannot follow into a macro body."
            )
    if isinstance(tree, exp.Pivot) and _reaches(tree, vp, catalog, governed):
        _refuse(
            "A PIVOT statement over governed data cannot be governed. Use "
            "PIVOT ... ON col IN (...) inside a SELECT, or aggregate with FILTER."
        )


def _check_types(tree: exp.Expression | None, vp: ViewerPolicies) -> None:
    """Refuse a question about types while a masked column is an ENUM: the type is the list of its values."""
    listed = sorted(
        ".".join(at) for at in vp.snapshot.catalog.listed
        if any(at == (p["schema_name"].lower(), p["table_name"].lower(), p["column_name"].lower()) for p in vp.masks)
    )
    if not listed:
        return
    plain = tree is not None and not isinstance(tree, (exp.Command, exp.Describe, exp.Show))
    if plain and not any(t.this == exp.DataType.Type.USERDEFINED for t in tree.find_all(exp.DataType)) and not any(
        (t.db or t.name).lower() in _ABOUT_TYPES or t.name.lower().startswith("duckdb_")
        if isinstance(t.this, exp.Identifier) else t.this.name.lower().startswith(("duckdb_", "pragma_"))
        for t in tree.find_all(exp.Table)
    ):
        return
    _refuse(f"The type of {listed[0]}, which is masked, lists its values, so types are not shown to you. "
            "Name the columns you want in a SELECT.")


def _reaches(tree: exp.Expression, vp: ViewerPolicies, catalog: CatalogInfo, governed: set[Key]) -> bool:
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier) or is_cte_reference(table):
            continue
        key = catalog.resolve(table)
        if isinstance(key, tuple) and set(catalog.closure(key)) & governed:
            return True
    return False


# ---------------------------------------------------------------------------
# Row-level security
# ---------------------------------------------------------------------------


def _filter_condition(policies: list[dict], viewer: Viewer) -> exp.Expression:
    from havn.engine.row_policies import render_filter

    parts: list[exp.Expression] = []
    for p in policies:
        if p.get("deny"):
            parts.append(exp.false())
            continue
        try:
            parts.append(exp.Paren(this=render_filter(p["filter_sql"], p.get("read_for") or viewer)))
        except ValueError:
            parts.append(exp.false())
    cond = parts[0]
    for part in parts[1:]:
        cond = exp.and_(cond, part)
    return cond


def _filtered(source: exp.Expression, condition: exp.Expression) -> exp.Select:
    return exp.Select(expressions=[exp.Star()]).from_(source, copy=False).where(condition, copy=False)


def apply_row_security(
    tree: exp.Expression,
    vp: ViewerPolicies,
    catalog: CatalogInfo,
    *,
    search: tuple[str, ...] = ("main",),
    targets: set[int] | None = None,
    skip: frozenset[str] = frozenset(),
    depth: int = 0,
) -> exp.Expression:
    """Inline views that read row-protected tables and wrap protected tables."""
    if depth > 16:
        _refuse("Views nest too deeply to apply row policies.")
    if not vp.rows:
        return tree
    targets = targets or set()
    viewer = vp.viewer
    for table in list(tree.find_all(exp.Table)):
        if not isinstance(table.this, exp.Identifier) or id(table) in targets:
            continue
        if is_cte_reference(table):
            continue
        if not table.db and not table.catalog and (table.name or "").lower() in skip:
            continue
        key = catalog.resolve(table, search=search)
        if not isinstance(key, tuple):
            continue
        if catalog.is_view(key) and vp.reaches_rls(key):
            view = catalog.views[key]
            if view.query is None:
                _refuse(f"The view {key[0]}.{key[1]} could not be analysed to apply row policies.")
            body = sqlglot.parse_one(view.query, read="duckdb")
            body = apply_row_security(body, vp, catalog, depth=depth + 1)
            named = exp.TableAlias(this=exp.to_identifier(key[1], quoted=True),
                                   columns=[exp.to_identifier(c, quoted=True) for c in view.columns] or None)
            inside = exp.Select(expressions=[exp.Star()]).from_(exp.Subquery(this=body, alias=named), copy=False)
            if key in vp.rows:  # an explicit policy on the view itself
                inside = inside.where(_filter_condition(vp.rows[key], viewer), copy=False)
            _read_through(table, lambda _bare, inside=inside: inside)
        elif (query := vp.worked_out(key)) is not None:
            body = apply_row_security(sqlglot.parse_one(query[0], read="duckdb"), vp, catalog, depth=depth + 1)
            named = exp.TableAlias(this=exp.to_identifier(key[1], quoted=True))
            inside = exp.Select(expressions=[exp.Star()]).from_(exp.Subquery(this=body, alias=named), copy=False)
            if query[1]:  # an explicit policy on the table itself
                inside = inside.where(_filter_condition(query[1], viewer), copy=False)
            _read_through(table, lambda _bare, inside=inside: inside)
        elif key in vp.rows:
            _read_through(table, lambda bare, key=key: _filtered(bare, _filter_condition(vp.rows[key], viewer)))
    return tree


def only_rows_of(conn: duckdb.DuckDBPyConnection, sql: str, viewer: Viewer | dict | None, project_dir: Path | None = None) -> str:
    """``sql`` over the rows ``viewer`` may see, with the values as they are.

    For what havn counts for itself about somebody's page. The result may hold
    masked values and is not for the viewer.
    """
    vp = viewer_policies(conn, viewer, project_dir)
    if not vp.rows:
        return sql
    tree = sqlglot.parse_one(sql, read="duckdb")
    vp.snapshot.catalog.canonicalize(tree)
    return apply_row_security(tree, vp, vp.snapshot.catalog).sql(dialect="duckdb")


def hide_row_counts(tree: exp.Expression, vp: ViewerPolicies, catalog: CatalogInfo) -> None:
    """Leave a table's row count empty where the database lists it, for the tables a row policy filters.

    ``duckdb_tables()`` and ``pg_class`` count every row, the filtered ones too.
    """
    by_name = sorted({key[1] for key in vp.rows})
    for table in list(tree.find_all(exp.Table)):
        called = not isinstance(table.this, exp.Identifier)
        name = (function_name(table.this) if called else table.name or "").lower()
        if name not in _ROW_COUNTS or is_cte_reference(table):
            continue
        if not called and isinstance(key := catalog.resolve(table), tuple) and catalog.exists(key):
            continue  # somebody's own table by that name
        if called and table.args.get("alias") is None:
            table.set("alias", exp.TableAlias(this=exp.to_identifier(name)))  # the name a call goes by
        count, named = _ROW_COUNTS[name]
        keys = [f"({_text(k[0])}, {_text(k[1])})" for k in sorted(vp.rows)] if name == "duckdb_tables" else [_text(n) for n in by_name]
        query = sqlglot.parse_one(
            f"SELECT * REPLACE (CASE WHEN {named} IN ({', '.join(keys)}) THEN NULL ELSE {count} END AS {count}) FROM t",
            read="duckdb",
        )
        _read_through(table, lambda bare, query=query: query.from_(bare, append=False, copy=False))


def spell_out_listings(body: str) -> str:
    """``body`` with SHOW ALL TABLES and its short forms written as the SELECT they stand for.

    On their own or in brackets, which is how DuckDB takes them inside a query. Read word by
    word as the database reads it, so that a text or a name with such words in it is left alone
    and a comment between them changes nothing.
    """
    from havn.engine.sql_safety import duckdb_tokens

    try:
        tokens = duckdb_tokens(body)
    except Exception:
        return body
    words: list[tuple[int, str]] = []  # where each word or sign starts, and what it is
    for offset, kind in tokens:
        if kind == duckdb.token_type.comment:
            continue
        if kind == duckdb.token_type.operator:
            words.append((offset, body[offset]))
        elif (word := re.match(r"[A-Za-z_]+\b", body[offset:])) and kind != duckdb.token_type.string_const:
            words.append((offset, word.group(0).lower()))
        else:
            words.append((offset, ""))
    said = [word for _, word in words]
    while said and said[-1] == ";":
        said.pop()
    if said in _LISTINGS:
        return _ALL_TABLES
    out, at, k = [], 0, 0
    while k < len(words):
        length = next((len(form) for form in _LISTINGS
                       if said[k:k + len(form) + 2] == ["(", *form, ")"]), 0)
        if length:
            out += [body[at:words[k][0] + 1], _ALL_TABLES]
            at = words[k + length + 1][0]
            k += length + 1
        k += 1
    return "".join(out) + body[at:] if out else body


def hide_schemas(tree: exp.Expression, schemas: set[str], catalog: CatalogInfo, conn) -> None:
    """Leave ``schemas`` out of what the database lists of itself: its tables, columns, schemas and the rest."""
    hidden = ", ".join(_text(name.lower()) for name in sorted(schemas))
    if not hidden:
        return
    numbers = f"SELECT oid FROM duckdb_schemas() WHERE lower(schema_name) IN ({hidden})"
    tables = (f"SELECT table_oid FROM duckdb_tables() WHERE lower(schema_name) IN ({hidden}) "
              f"UNION ALL SELECT view_oid FROM duckdb_views() WHERE lower(schema_name) IN ({hidden})")
    wrapped: set[tuple[str, str]] = set()
    for table in list(tree.find_all(exp.Table)):
        called = not isinstance(table.this, exp.Identifier)
        name = (function_name(table.this) if called else table.name or "").lower()
        if called:
            if not name.startswith("duckdb_") or table.this.expressions:
                continue
        elif is_cte_reference(table):
            continue
        elif (table.db or "").lower() not in _ABOUT_TYPES and not name.startswith(("duckdb_", "sqlite_", "pg_")):
            continue
        elif isinstance(key := catalog.resolve(table), tuple) and catalog.exists(key):
            continue  # somebody's own table by that name
        columns = _listed_columns(conn, table)
        named = [c for c in _SCHEMA_NAMED if c in columns]
        if named:
            keep = " AND ".join(f"({c} IS NULL OR lower({c}) NOT IN ({hidden}))" for c in named)
        elif numbered := [c for c in _SCHEMA_NUMBERED if c in columns]:
            keep = " AND ".join(f"({c} IS NULL OR {c} NOT IN ({numbers}))" for c in numbered)
        elif numbered := [c for c in _TABLE_NUMBERED if c in columns]:
            keep = " AND ".join(f"({c} IS NULL OR {c} NOT IN ({tables}))" for c in numbered)
        elif "sql" in columns and "tbl_name" in columns:
            # SQLite's list names no schema: the statement that made the thing does.
            made_in = "|".join(re.escape(name.lower()) for name in sorted(schemas))
            keep = f"""("sql" IS NULL OR NOT regexp_matches("sql", '(?i)^CREATE\\s[^(]*?"?({made_in})"?\\.'))"""
        else:
            continue
        if called and table.args.get("alias") is None:
            table.set("alias", exp.TableAlias(this=exp.to_identifier(name)))  # the name a call goes by
        query = sqlglot.parse_one(f"SELECT * FROM t WHERE {keep}", read="duckdb")
        if not called:
            wrapped.add(((table.db or "").lower(), name))
        _read_through(table, lambda bare, query=query: query.from_(bare, append=False, copy=False))
    shorten_columns(tree, wrapped)


def _listed_columns(conn, table: exp.Table) -> tuple[str, ...]:
    """The columns of one of the database's own lists. They are the same for as long as the process runs."""
    bare = table.copy()
    bare.set("alias", None)
    source = bare.sql(dialect="duckdb")
    if source.lower() not in _columns_of:
        try:
            rows = conn.execute(f"DESCRIBE SELECT * FROM {source}").fetchall()
        except duckdb.Error as e:
            if isinstance(e, duckdb.CatalogException):
                return ()  # no such list: the query fails on that by itself
            _refuse("This query reads a list the database keeps of itself, and it could not be looked at. Try again.")
        _columns_of[source.lower()] = tuple(str(r[0]).lower() for r in rows)
    return _columns_of[source.lower()]


def _text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _read_through(table: exp.Table, build: Callable[[exp.Table], exp.Query]) -> None:
    try:
        read_through(table, build)
    except ValueError as e:
        _refuse(f"This query reads {table.db}.{table.name} in a way row policies cannot follow: {e}.")


def _names_from_target(stmt: exp.Expression, target: exp.Table) -> set[str | None]:
    """Every name in ``stmt`` that could be a column of the table it writes to, and None for the row as a whole.

    The target cannot be read through its masks, so any use of a name counts,
    however it is written.
    """
    row = {target.name.lower(), target.alias.lower()}
    names: set[str | None] = set()
    for node in stmt.walk():
        if isinstance(node, (exp.Star, exp.Columns)) and not isinstance(node.parent, exp.Count):
            names.add(None)
        elif isinstance(node, exp.Identifier) and not node.find_ancestor(exp.Table, exp.TableAlias):
            whole = node.name.lower() in row and not (isinstance(node.parent, exp.Column) and node.arg_key != "this")
            names.add(None if whole else node.name.lower())
    return names


def _restrict_dml_target(tree: exp.Expression, vp: ViewerPolicies, catalog: CatalogInfo) -> None:
    """UPDATE/DELETE on a row-protected table touch only the rows the viewer sees."""
    stmt = tree
    # INSERT ... ON CONFLICT DO UPDATE can read the row that was there.
    rereads = isinstance(stmt, exp.Insert) and stmt.args.get("conflict") is not None
    if not rereads and not isinstance(stmt, (exp.Update, exp.Delete, exp.Merge)):
        return
    target = stmt.this.this if isinstance(stmt.this, exp.Schema) else stmt.this
    if not isinstance(target, exp.Table):
        return
    key = catalog.resolve(target)
    if not isinstance(key, tuple):
        return
    masked_cols = {
        p["column_name"].lower() for p in vp.masks
        if (p["schema_name"].lower(), p["table_name"].lower()) == key
    }
    if masked_cols:
        used = _names_from_target(stmt, target)
        if None in used or used & masked_cols:
            named = ", ".join(sorted(used & masked_cols)) or "the whole row"
            _refuse(
                f"This statement reads masked columns of {key[0]}.{key[1]} "
                f"({named}), which would copy their raw values."
            )
    if key not in vp.rows:
        return
    if rereads:
        _refuse(f"INSERT with ON CONFLICT into {key[0]}.{key[1]}, which has row policies, is not available to you.")
    if isinstance(stmt, exp.Merge):
        _refuse(f"MERGE into {key[0]}.{key[1]}, which has row policies, is not available to you.")
    cond = _filter_condition(vp.rows[key], vp.viewer)
    qualifier = target.alias or target.name

    def qualify(n: exp.Expression) -> exp.Expression:
        # Top-level filter columns only: a subquery's columns are its own.
        if isinstance(n, exp.Column) and not n.table and n.find_ancestor(exp.Select) is None:
            return exp.column(n.name, table=qualifier, quoted=True)
        return n

    cond = cond.transform(qualify)
    where = stmt.args.get("where")
    if where is not None:
        stmt.set("where", exp.Where(this=exp.and_(exp.Paren(this=where.this), cond)))
    else:
        stmt.set("where", exp.Where(this=cond))


# ---------------------------------------------------------------------------
# Plan verification
# ---------------------------------------------------------------------------


def _scanned(node: Any) -> str | None:
    """The table at the end of a chain of plan nodes with one child each."""
    while isinstance(node, dict):
        table = (node.get("extra_info") or {}).get("Table")
        children = node.get("children") or []
        if table or len(children) != 1:
            return table if isinstance(table, str) and not children else None
        node = children[0]
    return None


def _reads_twice(node: dict) -> str | None:
    """The table a join reads twice to answer one reference, or None.

    DuckDB answers ``SELECT * FROM t LIMIT 100 OFFSET 0`` by finding the row
    ids first and then reading those rows, as a semi join of ``t`` with itself.
    """
    info, children = node.get("extra_info") or {}, node.get("children") or []
    if info.get("Join Type") != "SEMI" or info.get("Conditions") != "rowid = rowid" or len(children) != 2:
        return None
    first, second = (_scanned(c) for c in children)
    return first if first and first == second else None


def plan_scans(conn: duckdb.DuckDBPyConnection, sql: str, params: Any = None) -> Counter:
    """Base tables in DuckDB's plan for ``sql``, with how often each is scanned."""
    # Nobody but the optimizer joins on row ids in a query that does not name them.
    own_joins = "rowid" not in sql.lower()
    rows = conn.execute("EXPLAIN (FORMAT JSON) " + sql, params).fetchall() if params else \
        conn.execute("EXPLAIN (FORMAT JSON) " + sql).fetchall()
    out: Counter = Counter()

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        info = node.get("extra_info")
        if isinstance(info, dict):
            table = info.get("Table")
            if isinstance(table, str) and table:
                out[table.lower()] += 1
            if own_joins and (twice := _reads_twice(node)):
                out[twice.lower()] -= 1
        for child in node.get("children", []) or []:
            walk(child)

    for row in rows:
        try:
            walk(json.loads(row[1]))
        except (TypeError, ValueError, IndexError):
            continue
    return out


def allowed_scans(tree: exp.Expression, catalog: CatalogInfo, skip: frozenset[str] = frozenset()) -> Counter:
    allowed: Counter = Counter()
    for key, n in catalog.reference_counts(tree).items():
        for base, m in catalog.closure(key).items():
            allowed[base] += n * m
    for name in called_functions(tree):
        for base, m in catalog.macro_closure(name).items():
            allowed[base] += m
    return allowed


def _tables_seen(sql: str) -> Counter | None:
    """``(catalog, schema, name)`` of every table reference DuckDB's parser finds in ``sql``, or None."""
    from havn.engine.sql_safety import parse_tree

    tree = parse_tree(sql)
    if tree is None:
        return None
    found: Counter = Counter()
    stack: list = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            if node.get("type") == "BASE_TABLE":
                found[tuple(str(node.get(k) or "").lower() for k in ("catalog_name", "schema_name", "table_name"))] += 1
            stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
    return found


def verify_references(sql: str, tree: exp.Expression, governed: set[Key]) -> None:
    """Refuse ``sql`` when DuckDB reads a governed name in it more often than ``tree``, which was wrapped, does."""
    found = _tables_seen(sql)
    if found is None:
        return
    known = Counter((t.catalog.lower(), t.db.lower(), t.name.lower()) for t in tree.find_all(exp.Table)
                    if isinstance(t.this, exp.Identifier))
    names = {name for _schema, name in governed}
    for ref, count in found.items():
        if ref[2] in names and count > known.get(ref, 0):
            _refuse(f"This query reads {ref[2]} in a way governance could not follow, so it was refused.")


def verify_plan(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    tree: exp.Expression | None,
    vp: ViewerPolicies,
    catalog: CatalogInfo,
    params: Any = None,
    skip: frozenset[str] = frozenset(),
) -> None:
    governed = vp.governed_base_tables()
    if not governed:
        return
    try:
        scans = plan_scans(conn, sql, params)
    except duckdb.Error as e:
        # The statement does not plan (a syntax or binder error the run will
        # report, or a statement kind EXPLAIN does not cover). Without a plan
        # nothing is verified, so refuse anything that reaches governed data.
        if tree is None or _reaches(tree, vp, catalog, governed) or called_functions(tree) & set(catalog.macros):
            # Without the excerpt DuckDB adds: it quotes the rewritten SQL, with
            # the row policy's filter or the mask's expression in it.
            said = re.split(r"\n+LINE \d+: ", str(e), maxsplit=1)[0].rstrip()
            if re.search(r'column (named )?"rowid"', said):
                _refuse("rowid is not there on a table with a mask or a row policy. Use a column of the table.")
            raise NotPlanned(f"Query could not be verified for governance: {said}") from None
        return
    allowed = allowed_scans(tree, catalog, skip) if tree is not None else Counter()
    for fq, count in scans.items():
        cat, _, rest = fq.partition(".")
        schema, _, name = rest.partition(".")
        if cat != catalog.current_db or not name:
            continue
        key = (schema, name)
        if key in governed and count > allowed.get(key, 0):
            _refuse(
                f"This query reads {schema}.{name} in a way governance could not "
                "follow (through a function, macro or construct the rewriter does "
                "not see), so it was refused."
            )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def govern_query(
    sql: str,
    viewer: Viewer | dict | None,
    conn: duckdb.DuckDBPyConnection,
    *,
    project_dir: Path | None = None,
    params: Any = None,
    registered: frozenset[str] = frozenset(),
    allow_writes: bool = False,
) -> GovernedQuery:
    """Rewrite ``sql`` so it returns only what ``viewer`` may see.

    Raises GovernanceError (a MaskedColumnAccessError) when the query cannot
    be governed. ``registered`` names DataFrames registered on the
    connection (they shadow catalog tables). ``allow_writes`` admits DML/DDL
    statements, governing the data they read (governed Python and the SQL
    statement API); read-only surfaces validate read-only-ness separately.
    """
    v = viewer_from_user(viewer)
    if v.sees_internal:
        prefix, body = split_explain(sql)
        try:
            sql = prefix + without_secrets(conn, body)
        except SignInTableError as e:
            _refuse(str(e))
    vp = viewer_policies(conn, v, project_dir)
    if vp.unrestricted:
        return GovernedQuery(sql=sql, viewer=v)
    catalog = vp.snapshot.catalog
    prefix, body = split_explain(sql)
    if vp.blocked_schemas and (spelled := spell_out_listings(body)) != body:
        body = spelled
        sql = prefix + body

    try:
        tree = sqlglot.parse_one(body, read="duckdb")
    except sqlglot.errors.SqlglotError:
        tree = None
    if tree is None or isinstance(tree, exp.Command):
        names = {k[1] for k in vp.governed_base_tables()} | {k[1] for k in vp.masked}
        names |= {k[1] for k in catalog.views}  # any view may hide a governed read
        names |= set(vp.blocked_schemas)
        if _mentions(body, names):
            _refuse(
                "This query reads governed data but could not be analysed. "
                "Rewrite it as a plain SELECT."
            )
        _check_types(tree, vp)
        if not isinstance(tree, exp.Command):
            verify_plan(conn, body, None, vp, catalog, params)
        return GovernedQuery(sql=sql, viewer=v, masks=vp.masks, asked=body)
    _check_types(tree, vp)
    if isinstance(tree, (exp.Describe, exp.Show)):
        return GovernedQuery(sql=sql, viewer=v)

    is_query = isinstance(tree, (exp.Query, exp.Summarize, exp.Pivot, exp.Values))
    if not is_query and not allow_writes:
        _refuse("Only queries can be governed on this surface.")

    if any(isinstance(d.expression, exp.Func) for d in tree.find_all(exp.Dot)):
        tree = spell_out(tree)  # so that the checks below know name.trim() for a use of the column
    catalog.canonicalize(tree, skip=registered)
    targets = write_targets(tree)
    _check_references(tree, vp, catalog, targets)
    _restrict_dml_target(tree, vp, catalog)

    canonical = tree.sql(dialect="duckdb")
    masked_sql = canonical
    # Only the policies of relations this query can reach: the checks match
    # unqualified columns by name, and a policy on a table the query never
    # reads has no business with a same-named column. A table of an attached
    # database counts by its schema and name (deferred reads are one).
    reach: set[Key] = {(t.db.lower(), t.name.lower()) for t in tree.find_all(exp.Table)
                       if t.db and catalog.resolve(t) == "external"}
    for key in catalog.reference_counts(tree):
        reach.add(key)
        reach |= set(catalog.closure(key))
    for name in called_functions(tree):
        reach |= set(catalog.macro_closure(name))
    masks = [p for p in vp.masks if (p["schema_name"].lower(), p["table_name"].lower()) in reach]
    if masks:
        from havn.engine.masking_rewriter import rewrite_query_with_masking

        masked_sql, _, _ = rewrite_query_with_masking(canonical, v.role, conn, policies=masks)

    final_tree = sqlglot.parse_one(masked_sql, read="duckdb")
    targets = write_targets(final_tree)
    filtered = any(key in vp.rows or vp.reaches_rls(key) for key in reach)
    if filtered and prefix:
        # DuckDB plans from what it knows of the whole table: a filter beyond a
        # column's largest value plans as an empty result, and a scan under the
        # policy's own join counts rows before the policy is applied.
        _refuse(
            "This query reads a table with a row policy, and its plan would tell of rows "
            "the policy filters. The query itself runs as usual."
        )
    if vp.rows:
        final_tree = apply_row_security(final_tree, vp, catalog, targets=targets, skip=registered)
        shorten_columns(final_tree, set(vp.rows) | {k for k in catalog.views if vp.reaches_rls(k)})
        hide_row_counts(final_tree, vp, catalog)
    hide_schemas(final_tree, vp.blocked_schemas, catalog, conn)
    final_sql = final_tree.sql(dialect="duckdb")
    if vp.masked or vp.rows:
        verify_references(final_sql, final_tree, vp.masked | set(vp.rows) | vp.governed_base_tables())
    verify_plan(conn, final_sql, final_tree, vp, catalog, params, skip=registered)
    return GovernedQuery(
        sql=prefix + final_sql,
        viewer=v,
        rewritten=final_sql != body,
        # What a view or a built table took from a masked column has a policy of its own.
        handled_ids={p["id"] for p in masks},
        masks=masks,
        masking_rewritten=bool(masks),
        filtered=filtered,
        asked=canonical if masks else "",
    )


def run_governed(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    viewer: Viewer | dict | None,
    *,
    project_dir: Path | None = None,
    params: Any = None,
    limit: int | None = None,
    serialize: Callable[[Any], Any] | None = None,
) -> dict:
    """Govern, execute and post-mask one read. Returns ``{columns, rows, column_types}``."""
    gq = govern_query(sql, viewer, conn, project_dir=project_dir, params=params)
    result = conn.execute(gq.sql, params) if params else conn.execute(gq.sql)
    columns = [d[0] for d in result.description] if result.description else []
    types = [str(d[1]) for d in result.description] if result.description else []
    raw = result.fetchmany(limit) if limit else result.fetchall()
    ser = serialize or (lambda x: x)
    rows = [[ser(val) for val in row] for row in raw]
    rows = gq.post_mask(columns, rows, conn)
    return {"columns": columns, "rows": rows, "column_types": types}

"""The relations, views and SQL macros of the warehouse, with names resolved as DuckDB resolves them."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.tokens import TokenType

from .lineage import READS_ANYTHING
from .trace import CLOCK, fully_read, function_name, spell_out

Key = tuple[str, str]  # (schema, name), lowercased, current database only


@dataclass
class ViewInfo:
    key: Key
    sql: str
    query: str | None  # canonical body (tables schema-qualified), or None if unparseable
    columns: list[str]  # CREATE VIEW v (a, b) column list, if any
    refs: Counter = field(default_factory=Counter)  # direct relation refs in the body
    macro_calls: set[str] = field(default_factory=set)


@dataclass
class MacroInfo:
    name: str
    kind: str  # "macro" or "table_macro"
    refs: Counter = field(default_factory=Counter)
    macro_calls: set[str] = field(default_factory=set)
    parsed: bool = True


class CatalogInfo:
    """Schemas, relations, views and macros of the current database."""

    def __init__(self) -> None:
        self.current_db = ""
        self.schemas: set[str] = set()
        self.catalogs: set[str] = set()
        self.tables: set[Key] = set()
        self.views: dict[Key, ViewInfo] = {}
        self.macros: dict[str, MacroInfo] = {}
        #: ``(schema, table, column)`` of the columns whose type is a list of values (ENUM).
        self.listed: set[tuple[str, str, str]] = set()
        #: Names DuckDB has for the time it is that a column somewhere has as well.
        self.clock_names: set[str] = set()
        self._names: dict[str, set[Key]] = {}

    # -- loading ---------------------------------------------------------

    @classmethod
    def load(cls, conn: duckdb.DuckDBPyConnection) -> CatalogInfo:
        info = cls()
        info.current_db = str(conn.execute("SELECT current_database()").fetchone()[0]).lower()
        try:
            info.catalogs = {
                str(r[0]).lower() for r in conn.execute(
                    "SELECT database_name FROM duckdb_databases()"
                ).fetchall()
            }
        except duckdb.Error:
            info.catalogs = {info.current_db}
        info.schemas = {
            str(r[0]).lower() for r in conn.execute(
                "SELECT schema_name FROM duckdb_schemas() WHERE database_name = current_database()"
            ).fetchall()
        }
        for schema, name in conn.execute(
            "SELECT schema_name, table_name FROM duckdb_tables() "
            "WHERE database_name = current_database() AND NOT temporary"
        ).fetchall():
            key = (str(schema).lower(), str(name).lower())
            info.tables.add(key)
        info.listed = {
            (str(s).lower(), str(t).lower(), str(c).lower()) for s, t, c in conn.execute(
                "SELECT schema_name, table_name, column_name FROM duckdb_columns() "
                "WHERE database_name = current_database() AND data_type LIKE '%ENUM(%'"
            ).fetchall()
        }
        info.clock_names = {str(r[0]).lower() for r in conn.execute("SELECT DISTINCT column_name FROM duckdb_columns()")
                            .fetchall()} & CLOCK.keys()
        view_rows = conn.execute(
            "SELECT schema_name, view_name, sql FROM duckdb_views() "
            "WHERE database_name = current_database() AND NOT internal AND NOT temporary"
        ).fetchall()
        for schema, name, sql in view_rows:
            key = (str(schema).lower(), str(name).lower())
            info.views[key] = ViewInfo(key=key, sql=sql or "", query=None, columns=[])
        for key in list(info.tables) + list(info.views):
            info._names.setdefault(key[1], set()).add(key)
        try:
            macro_rows = conn.execute(
                "SELECT function_name, function_type, macro_definition, schema_name "
                "FROM duckdb_functions() WHERE function_type IN ('macro', 'table_macro') "
                "AND NOT internal"
            ).fetchall()
        except duckdb.Error:
            macro_rows = []
        for name, kind, definition, schema in macro_rows:
            info._load_macro(str(name).lower(), str(kind), definition or "", str(schema or "main").lower())
        for view in info.views.values():
            info._load_view(view)
        return info

    def _load_view(self, view: ViewInfo) -> None:
        try:
            parsed = sqlglot.parse_one(view.sql, read="duckdb")
        except sqlglot.errors.SqlglotError:
            parsed = None
        if not isinstance(parsed, exp.Create) or not isinstance(parsed.expression, exp.Query):
            view.query = None
            return
        target = parsed.this
        if isinstance(target, exp.Schema):
            view.columns = [c.name.lower() for c in target.expressions if isinstance(c, exp.Identifier) or hasattr(c, "name")]
        body = spell_out(parsed.expression)
        text = _view_body(view.sql)
        if text is None or not fully_read(text, body, self.clock_names):
            view.query = None
            return
        search = (view.key[0], "main")
        self.canonicalize(body, search=search)
        view.query = body.sql(dialect="duckdb")
        view.refs = self.reference_counts(body)
        view.macro_calls = called_functions(body)

    def _load_macro(self, name: str, kind: str, definition: str, schema: str) -> None:
        info = MacroInfo(name=name, kind=kind)
        text = definition.strip()
        try:
            parsed = sqlglot.parse_one(text if kind == "table_macro" else f"SELECT {text}", read="duckdb")
        except sqlglot.errors.SqlglotError:
            parsed = None
        if parsed is None:
            info.parsed = False
        else:
            for table in parsed.find_all(exp.Table):
                if not isinstance(table.this, exp.Identifier):
                    continue
                for key in self._conservative_keys(table, schema):
                    info.refs[key] += 1
            info.macro_calls = called_functions(parsed)
            info.parsed = not info.macro_calls & READS_ANYTHING
        self.macros[name] = info

    def _conservative_keys(self, table: exp.Table, schema: str) -> set[Key]:
        """Every relation an unqualified macro reference could bind to."""
        name = (table.name or "").lower()
        db = (table.db or "").lower()
        if db:
            key = self.resolve(table, search=(schema, "main"))
            return {key} if isinstance(key, tuple) else set()
        return set(self._names.get(name, set())) or {(schema, name)}

    # -- resolution ------------------------------------------------------

    def exists(self, key: Key) -> bool:
        return key in self.tables or key in self.views

    def is_view(self, key: Key) -> bool:
        return key in self.views

    def resolve(self, table: exp.Table, search: tuple[str, ...] = ("main",)) -> Key | str | None:
        """Which relation ``table`` names.

        Returns a ``(schema, name)`` key in the current database, the string
        ``"external"`` for another catalog (an ATTACHed source, ``system``,
        ``temp``), or None for an unqualified name that is not a relation
        here (a CTE the caller missed, a registered DataFrame, a replacement
        scan).
        """
        name = (table.name or "").lower()
        db = (table.db or "").lower()
        cat = (table.catalog or "").lower()
        if not name:
            return None
        if cat:
            if cat != self.current_db:
                return "external"
            return (db or "main", name)
        if db:
            if db in self.schemas:
                return (db, name)
            if db == self.current_db:
                return ("main", name)
            if db in self.catalogs:
                return "external"
            return (db, name)  # an unknown schema: the binder will refuse it
        for schema in search:
            if (schema, name) in self.tables or (schema, name) in self.views:
                return (schema, name)
        return None

    def canonicalize(
        self,
        tree: exp.Expression,
        search: tuple[str, ...] = ("main",),
        skip: frozenset[str] = frozenset(),
    ) -> None:
        """Rewrite every relation reference in ``tree`` as ``schema.name``.

        An alias is added where the original spelling was the only way the
        query's columns could refer to the relation (``FROM customers`` keeps
        ``customers.x`` working as ``FROM main.customers AS customers``).
        Three-part column references to a re-spelled relation are shortened
        to its alias. A CTE named like a relation gets another name. Names in
        ``skip`` (registered DataFrames) are left alone.
        """
        _rename_shadowing(tree, {name for _schema, name in [*self.tables, *self.views]})
        respelled: dict[tuple[str, str, str], str] = {}
        for table in list(tree.find_all(exp.Table)):
            if not isinstance(table.this, exp.Identifier):
                continue
            if is_cte_reference(table):
                continue
            if not table.db and not table.catalog and (table.name or "").lower() in skip:
                continue
            key = self.resolve(table, search=search)
            if not isinstance(key, tuple):
                continue
            original = ((table.catalog or "").lower(), (table.db or "").lower(), (table.name or "").lower())
            if original == ("", key[0], key[1]):
                continue
            alias = table.alias
            if not alias:
                alias = table.name
                table.set("alias", exp.TableAlias(this=exp.to_identifier(alias)))
            respelled[original] = alias
            table.set("catalog", None)
            table.set("db", exp.to_identifier(key[0]))
            table.set("this", exp.to_identifier(key[1]))
        if not respelled:
            return
        for column in tree.find_all(exp.Column):
            if not column.args.get("db"):
                continue
            original = (
                (column.text("catalog") or "").lower(),
                (column.text("db") or "").lower(),
                (column.table or "").lower(),
            )
            alias = respelled.get(original)
            if alias is not None:
                column.set("catalog", None)
                column.set("db", None)
                column.set("table", exp.to_identifier(alias))

    def reference_counts(self, tree: exp.Expression, search: tuple[str, ...] = ("main",)) -> Counter:
        """Relation keys referenced in ``tree``, counted once per time a scan
        of them can appear in a plan (a CTE body counts once per use)."""
        counts: Counter = Counter()
        cte_uses = _cte_use_counts(tree)
        for table in tree.find_all(exp.Table):
            if not isinstance(table.this, exp.Identifier) or is_cte_reference(table):
                continue
            key = self.resolve(table, search=search)
            if isinstance(key, tuple):
                counts[key] += _multiplicity(table, cte_uses)
        return counts

    def closure(self, key: Key, _seen: frozenset = frozenset()) -> Counter:
        """Base tables a relation reads, with multiplicity (views expanded)."""
        if key in _seen:
            return Counter()
        view = self.views.get(key)
        if view is None:
            return Counter({key: 1})
        out: Counter = Counter()
        for ref, n in view.refs.items():
            for base, m in self.closure(ref, _seen | {key}).items():
                out[base] += n * m
        for name in view.macro_calls:
            for base, m in self.macro_closure(name, _seen | {key}).items():
                out[base] += m
        return out

    def views_in(self, key: Key) -> set[Key]:
        """The views read on the way to the base tables of ``key``, itself among them when it is one."""
        found: set[Key] = set()
        left = [key]
        while left:
            at = left.pop()
            if at in self.views and at not in found:
                found.add(at)
                left += self.views[at].refs
        return found

    def macro_closure(self, name: str, _seen: frozenset = frozenset()) -> Counter:
        macro = self.macros.get(name)
        if macro is None or ("macro", name) in _seen:
            return Counter()
        seen = _seen | {("macro", name)}
        out: Counter = Counter()
        for ref, n in macro.refs.items():
            for base, m in self.closure(ref, seen).items():
                out[base] += n * m
        for inner in macro.macro_calls:
            for base, m in self.macro_closure(inner, seen).items():
                out[base] += m
        return out


def _view_body(sql: str) -> str | None:
    """The query of a ``CREATE VIEW name (columns) AS query``."""
    depth = 0
    for token in sqlglot.tokenize(sql, read="duckdb"):
        depth += {TokenType.L_PAREN: 1, TokenType.R_PAREN: -1}.get(token.token_type, 0)
        if token.token_type == TokenType.ALIAS and depth == 0:
            return sql[token.end + 1:].strip().rstrip(";")
    return None


def called_functions(tree: exp.Expression) -> set[str]:
    """Lowercased names of the functions ``tree`` calls."""
    return {name for f in tree.find_all(exp.Func) if (name := function_name(f))}


def is_cte_reference(table: exp.Table) -> bool:
    """Whether an unqualified ``table`` names a CTE visible where it stands."""
    return not (table.db or table.catalog) and _cte_of(table) is not None


def _cte_of(table: exp.Table) -> exp.CTE | None:
    """The CTE that DuckDB reads for the unqualified name, or None when it reads a relation of the database.

    A CTE sees the ones before it, not itself and not those after it, so
    ``WITH people AS (FROM people)`` reads the table. The one exception is the
    second half of a recursive UNION.
    """
    name = (table.name or "").lower()
    path: list[exp.Expression] = [table]
    node = table.parent
    while node is not None:
        with_ = node.args.get("with_") or node.args.get("with")
        if isinstance(with_, exp.With):
            for cte in with_.expressions:
                own = any(cte is step for step in path)
                if (cte.alias or "").lower() == name and (not own or _is_recursion(with_, cte, path)):
                    return cte
                if own:
                    break
        path.append(node)
        node = node.parent
    return None


def _is_recursion(with_: exp.With, cte: exp.CTE, path: list[exp.Expression]) -> bool:
    body = cte.this
    return (bool(with_.args.get("recursive")) and isinstance(body, exp.Union) and not body.args.get("by_name")
            and any(body.expression is step for step in path))


def _rename_shadowing(tree: exp.Expression, taken: set[str]) -> None:
    """Give a CTE named like a relation of the database a name of its own.

    A reference taken for the CTE then finds the CTE or nothing. It can never
    read the relation, whatever DuckDB makes of the name.
    """
    found = [(table, cte) for table in tree.find_all(exp.Table)
             if isinstance(table.this, exp.Identifier) and not table.db and not table.catalog
             and (table.name or "").lower() in taken and (cte := _cte_of(table)) is not None]
    names: dict[int, str] = {}
    for cte in tree.find_all(exp.CTE):
        if (cte.alias or "").lower() in taken:
            names[id(cte)] = f"havn_cte_{len(names)}_{cte.alias}"
    for table, cte in found:
        if not table.alias:
            given = table.args.get("alias")
            columns = given.columns if given is not None else None
            table.set("alias", exp.TableAlias(this=exp.to_identifier(table.name, quoted=True), columns=columns or None))
        table.set("this", exp.to_identifier(names[id(cte)], quoted=True))
    for cte in tree.find_all(exp.CTE):
        if id(cte) in names:
            cte.args["alias"].set("this", exp.to_identifier(names[id(cte)], quoted=True))


def _cte_use_counts(tree: exp.Expression) -> dict[int, int]:
    """id(CTE) -> how many times it is referenced (at least 1)."""
    uses: dict[int, int] = {}
    for table in tree.find_all(exp.Table):
        if table.db or table.catalog or not isinstance(table.this, exp.Identifier):
            continue
        cte = _cte_of(table)
        if cte is not None and not _inside(table, cte):
            uses[id(cte)] = uses.get(id(cte), 0) + 1
    return uses


def _inside(node: exp.Expression, ancestor: exp.Expression) -> bool:
    cur = node.parent
    while cur is not None:
        if cur is ancestor:
            return True
        cur = cur.parent
    return False


def _multiplicity(table: exp.Table, cte_uses: dict[int, int]) -> int:
    m = 1
    node = table.parent
    while node is not None:
        if isinstance(node, exp.CTE):
            m *= max(1, cte_uses.get(id(node), 1))
        node = node.parent
    return m


def key_of(name: Any) -> Key:
    schema, _, table = str(name).lower().partition(".")
    return schema, table

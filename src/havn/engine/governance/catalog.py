"""The warehouse as governance sees it: relations, views, macros, policies.

Two layers:

* :class:`CatalogInfo` is a snapshot of the DuckDB catalog -- which schemas,
  tables and views exist, each view's body, each SQL macro's body -- with
  name resolution that matches DuckDB's (an unqualified name inside a view
  binds in the view's own schema first).

* :class:`GovernanceSnapshot` adds the policies: explicit masking and row
  policies, plus the ones *inherited* through column lineage. A column
  derived from a masked column is masked the same way unless its model
  declassifies it; a model that reads a row-protected table carries the row
  filter if it passes the filter's columns through unchanged, and shows a
  policy's subjects nothing if it does not (unless it declares
  ``@declassify rows``). Classification tags (``@pii``) propagate the same
  way, for reporting.

Snapshots are viewer-independent and cached on a fingerprint of everything
they are computed from; :meth:`GovernanceSnapshot.for_viewer` narrows one to
what applies to a given viewer.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp

from .lineage import READS_ANYTHING
from .trace import fully_read, function_name, spell_out
from .viewer import Viewer

logger = logging.getLogger("havn.governance")

Key = tuple[str, str]  # (schema, name), lowercased, current database only

# Schemas no non-admin may read: password hashes, tokens, other users'
# cached dashboard results and audit trails live there.
INTERNAL_SCHEMA = "_havn"

# Strongest first: when a column derives from several masked columns with
# different methods, it takes the strongest.
_METHOD_STRENGTH = [
    "null", "redact", "stand_in", "hash", "consistent_hash", "credit_card", "partial",
    "email", "phone", "first_initial", "ip_address", "truncate", "range",
    "date_shift", "noise",
]


def _method_rank(method: str) -> int:
    try:
        return _METHOD_STRENGTH.index(method)
    except ValueError:
        return len(_METHOD_STRENGTH)


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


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
        self._names: dict[str, set[Key]] = {}

    # -- loading ---------------------------------------------------------

    @classmethod
    def load(cls, conn: duckdb.DuckDBPyConnection) -> "CatalogInfo":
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
        if text is None or not fully_read(text, body):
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
    from sqlglot.tokens import TokenType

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


# ---------------------------------------------------------------------------
# Policies and inheritance
# ---------------------------------------------------------------------------


#: The methods that still hide a value after something was done to it (``Tracer.value``). ``salary || '0000'`` in
#: steps of 10000 is the salary itself.
_FITS = {
    "joined": frozenset({"redact", "hash", "consistent_hash", "first_initial"}),
    "summed": frozenset({"redact", "hash", "consistent_hash", "noise"}),
}
_ALWAYS_THE_SAME = {"noise": "null", "date_shift": "null"}


def _cover(policy: dict, entry: dict, origins: list[list[str]]) -> dict:
    """``policy`` as it holds for a column made of masked ones: as it is when the column holds their value.

    A column worked out from them (``salary > 900000``) shows the same in every row, the empty ones too.
    Any other way, each row answers the question the author asked. The stand-ins of the simple view's pages
    are left as they are: there what each comes to must stay right, and who may write such a model is asked
    when it is saved (:mod:`.authoring`).
    """
    if policy["method"] in ("null", "stand_in"):
        return policy
    held = entry.get("value")
    if held is None and entry.get("passthrough"):
        held = {"of": [entry["passthrough"]], "done": []}
    if held is not None and sorted(held["of"]) and all(s in origins for s in held["of"]) and all(s in held["of"] for s in origins) \
            and all(policy["method"] in _FITS.get(done, (policy["method"],)) for done in held["done"]):
        return policy
    return {**policy, "method": _ALWAYS_THE_SAME.get(policy["method"], "redact"), "method_config": {"always": True}}


def _merge_masks(sources: list[dict], key: Key, column: str, origins: list[list[str]], entry: dict) -> dict:
    """One inherited masking policy from the policies of a column's sources."""
    strongest = _cover(min(sources, key=lambda p: (_method_rank(p["method"]), str(p["id"]))), entry, origins)
    each = []
    for p in sources:
        each += p.get("exempt_from_each") or [(list(p.get("exempted_roles") or []), list(p.get("exempted_users") or []))]
    exempt, people = (set.intersection(*(set(one[i]) for one in each)) for i in (0, 1))
    return {
        "id": f"inherited:{key[0]}.{key[1]}.{column}",
        "schema_name": key[0],
        "table_name": key[1],
        "column_name": column,
        "method": strongest["method"],
        "method_config": strongest.get("method_config"),
        "condition_column": None,
        "condition_value": None,
        "exempted_roles": sorted(exempt),
        "exempted_users": sorted(people),
        "exempt_from_each": each,
        "origin": strongest.get("origin") if len({p.get("origin") for p in sources}) == 1 else None,
        "inherited_from": [f"{t}.{c}" for t, c in origins],
        "source_policy_ids": sorted({str(p.get("source_policy_ids", [p["id"]])[0]) for p in sources}),
    }


def _rename_filter(filter_sql: str, mapping: dict[str, str]) -> str:
    from havn.engine.row_policies import parse_filter

    node = parse_filter(filter_sql).copy()
    outer = None

    def transform(n: exp.Expression) -> exp.Expression:
        if isinstance(n, exp.Column) and not n.table:
            new = mapping.get(n.name.lower())
            if new and n.find_ancestor(exp.Select) is outer:
                return exp.column(new, quoted=True)
        return n

    return node.transform(transform).sql(dialect="duckdb")


@dataclass
class GovernanceSnapshot:
    """Explicit plus inherited policies for the whole warehouse."""

    catalog: CatalogInfo
    masks: list[dict]
    row_policies: list[dict]
    classifications: dict[Key, dict[str, dict]]
    opaque: dict[Key, str]  # relation -> why masking cannot follow it
    lineage: dict[Key, dict]
    declassified: dict[Key, dict[str, str]]
    notes: list[dict]
    #: The tables about persons that somebody hid a column of from everybody (only ``on_page``).
    about_people: set[Key] = field(default_factory=set)
    #: The query of each table that can be worked out again as it was built, for :meth:`ViewerPolicies.worked_out`.
    queries: dict[Key, str] = field(default_factory=dict)

    def shows_nothing(self, policy: dict) -> bool:
        """Whether ``policy`` leaves its subjects without a row of its table: it cannot follow, nor can the table be worked out again."""
        return bool(policy.get("deny")) and (policy["schema_name"].lower(), policy["table_name"].lower()) not in self.queries

    # -- per viewer ------------------------------------------------------

    def behind(self, key: Key) -> set[Key]:
        """``key`` and everything it was made from, through built tables and views."""
        found: set[Key] = set()
        left = [key]
        while left:
            at = left.pop()
            if at not in found:
                found.add(at)
                left += (self.lineage.get(at) or {}).get("_reads_keys", [])
                left += self.catalog.closure(at)
        return found

    def for_viewer(self, viewer: Viewer) -> "ViewerPolicies":
        from havn.engine.masking import is_exempt
        from havn.engine.row_policies import policy_applies

        # Whoever applies a mask later asks for the role again, so a mask that holds here names nobody exempt.
        # An agent is never left out.
        held = self.masks if viewer.agent else [p for p in self.masks if not is_exempt(p, viewer.role, viewer.username)]
        masks = [{**p, "exempted_roles": [], "exempted_users": [], "exempt_from_each": None} for p in held]
        rows: dict[Key, list[dict]] = {}
        for p in self.row_policies:
            key = (p["schema_name"].lower(), p["table_name"].lower())
            if p.get("inherited_from") and self.catalog.is_view(key):
                continue  # enforced on what the view reads (inlined)
            if policy_applies(p, viewer):
                rows.setdefault(key, []).append(p)
            if viewer.behalf and policy_applies(p, viewer.behalf):
                rows.setdefault(key, []).append({**p, "read_for": viewer.behalf})
        masked = {(p["schema_name"].lower(), p["table_name"].lower()) for p in masks}
        masked_base: set[Key] = set()
        for key in masked:
            masked_base |= set(self.catalog.closure(key))
        opaque = {}
        for key, reason in self.opaque.items():
            reach = self.behind(key)
            if reach & masked_base or key in masked or (
                    (masks or rows) and any((self.lineage.get(k) or {}).get("_reads_anything") for k in reach)):
                opaque[key] = reason
        return ViewerPolicies(
            viewer=viewer,
            snapshot=self,
            masks=masks,
            rows=rows,
            masked=masked,
            opaque=opaque,
            blocked_schemas=set() if viewer.sees_internal else {INTERNAL_SCHEMA},
        )


@dataclass
class ViewerPolicies:
    viewer: Viewer
    snapshot: GovernanceSnapshot
    masks: list[dict]
    rows: dict[Key, list[dict]]
    masked: set[Key]
    opaque: dict[Key, str]
    blocked_schemas: set[str]

    @property
    def subject_to_policies(self) -> bool:
        """Whether any masking or row policy applies to this viewer."""
        return bool(self.masks or self.rows)

    @property
    def unrestricted(self) -> bool:
        return not (self.masks or self.rows or self.blocked_schemas)

    def governed_base_tables(self) -> set[Key]:
        """Base tables whose scans must be accounted for in a plan."""
        cat = self.snapshot.catalog
        out: set[Key] = set(self.rows)
        for key in self.masked | set(self.rows):
            out |= set(cat.closure(key))
        for schema in self.blocked_schemas:
            out |= {k for k in cat.tables if k[0] == schema}
        return out

    def reaches_rls(self, key: Key) -> bool:
        catalog = self.snapshot.catalog
        return any(k in self.rows for k in {*catalog.closure(key), *catalog.views_in(key)})

    def worked_out(self, key: Key) -> tuple[str, list[dict]] | None:
        """How to work ``key`` out from the rows this viewer may see, and the policies of its own to apply after.

        For a built table that a policy cannot follow, because the table has
        added the rows up without the column the policy reads. None when a
        filter on the table will do, or when its query is not known.
        """
        if not any(p.get("deny") or p.get("same_for_all") for p in self.rows.get(key, ())) or key not in self.snapshot.queries:
            return None
        return self.snapshot.queries[key], [p for p in self.rows[key] if not p.get("inherited_from")]


# ---------------------------------------------------------------------------
# Computing a snapshot
# ---------------------------------------------------------------------------


_cache: dict[tuple, tuple[str, GovernanceSnapshot]] = {}
_cache_lock = threading.Lock()


def _fingerprint_part(conn: duckdb.DuckDBPyConnection, sql: str) -> str:
    try:
        row = conn.execute(sql).fetchone()
        return str(row[0]) if row else ""
    except duckdb.Error:
        return "-"


def fingerprint(conn: duckdb.DuckDBPyConnection, project_dir: Path | None) -> str:
    parts = [
        _fingerprint_part(conn, "SELECT current_database()"),
        _fingerprint_part(conn, "SELECT md5(string_agg(CAST(p AS VARCHAR), '|' ORDER BY id)) FROM _havn.masking_policies p"),
        _fingerprint_part(conn, "SELECT md5(string_agg(CAST(p AS VARCHAR), '|' ORDER BY id)) FROM _havn.row_policies p"),
        _fingerprint_part(conn, "SELECT md5(string_agg(model_path || coalesce(content_hash, '') || CAST(built_at AS VARCHAR), '|' ORDER BY model_path)) FROM _havn.model_lineage"),
        _fingerprint_part(conn, "SELECT md5(string_agg(schema_name || '.' || view_name || sql, '|' ORDER BY schema_name, view_name)) FROM duckdb_views() WHERE database_name = current_database() AND NOT internal"),
        _fingerprint_part(conn, "SELECT md5(string_agg(schema_name || '.' || table_name || sql, '|' ORDER BY schema_name, table_name)) FROM duckdb_tables() WHERE database_name = current_database()"),
        _fingerprint_part(conn, "SELECT md5(string_agg(function_name || coalesce(macro_definition, ''), '|' ORDER BY function_name)) FROM duckdb_functions() WHERE function_type IN ('macro', 'table_macro') AND NOT internal"),
    ]
    if project_dir is not None:
        parts.append(_directive_fingerprint(project_dir))
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def _sql_files(project_dir: Path) -> list[Path]:
    files: list[Path] = []
    transform = project_dir / "transform"
    if transform.is_dir():
        files.extend(transform.rglob("*.sql"))
    packages = project_dir / "havn_packages"
    if packages.is_dir():
        files.extend(packages.rglob("*.sql"))
    return sorted(files)


def _directive_fingerprint(project_dir: Path) -> str:
    h = hashlib.sha256()
    for f in _sql_files(project_dir):
        try:
            st = f.stat()
        except OSError:
            continue
        h.update(f"{f}:{st.st_mtime_ns}:{st.st_size}\n".encode())
    return h.hexdigest()


def _project_models(project_dir: Path | None) -> dict[str, Any]:
    if project_dir is None:
        return {}
    try:
        from havn.engine.transform import discover_all_models

        return {m.full_name.lower(): m for m in discover_all_models(project_dir)}
    except Exception as e:
        logger.debug("Governance could not discover models: %s", e)
        return {}


_pinned: ContextVar[dict[tuple[str, str], str] | None] = ContextVar("havn_governance_pinned", default=None)


@contextmanager
def pinned() -> Iterator[None]:
    """Read the rules once for everything inside.

    A page that runs twenty queries would otherwise fingerprint the catalog
    twenty times. Only for work that reads: a change made inside is not seen
    until the block ends.
    """
    if _pinned.get() is not None:
        yield
        return
    token = _pinned.set({})
    try:
        yield
    finally:
        _pinned.reset(token)


#: How long one reading of the rules may serve the request that made it.
REQUEST_PIN_S = 2.0

_request_pin: ContextVar[dict[tuple[str, str, str], tuple[float, str]] | None] = ContextVar(
    "havn_governance_request_pin", default=None)


@contextmanager
def pinned_for_request() -> Iterator[None]:
    """Read the rules once for an answer that only reads.

    Unlike :func:`pinned` it lapses on its own, since a response can go on for
    as long as somebody listens, and it is kept per warehouse file: a page
    that compares two branches reads the rules of each.
    """
    token = _request_pin.set({})
    try:
        yield
    finally:
        _request_pin.reset(token)


def current_fingerprint(conn: duckdb.DuckDBPyConnection, project_dir: Path | None) -> str:
    """The fingerprint, read once inside :func:`pinned`."""
    return _current_fingerprint(conn, project_dir, _fingerprint_part(conn, "SELECT current_database()"))


def _current_fingerprint(conn: duckdb.DuckDBPyConnection, project_dir: Path | None, database: str) -> str:
    held = _pinned.get()
    if held is None:
        return _for_request(conn, project_dir, database)
    key = (str(project_dir) if project_dir else "", database)
    if key not in held:
        held[key] = fingerprint(conn, project_dir)
    return held[key]


def _for_request(conn: duckdb.DuckDBPyConnection, project_dir: Path | None, database: str) -> str:
    held = _request_pin.get()
    file = "" if held is None else _fingerprint_part(
        conn, "SELECT path FROM duckdb_databases() WHERE database_name = current_database()")
    if file in ("", "-", "None"):  # in memory, where two warehouses can go by one name
        return fingerprint(conn, project_dir)
    key = (str(project_dir) if project_dir else "", database, file)
    hit = held.get(key)
    if hit is None or time.monotonic() - hit[0] > REQUEST_PIN_S:
        hit = held[key] = (time.monotonic(), fingerprint(conn, project_dir))
    return hit[1]


def get_snapshot(
    conn: duckdb.DuckDBPyConnection,
    project_dir: Path | None = None,
    *,
    simple_view: bool = False,
    on_page: bool = False,
) -> GovernanceSnapshot:
    """The (cached) governance snapshot for this warehouse and project.

    ``simple_view`` leaves out the masks made in the simple view, and with
    them everything inherited from one (:class:`~.viewer.Viewer`). ``on_page``
    keeps the ones that hide a column from everybody, for every role: on the
    simple view's pages, and in a link whoever it is read as.
    """
    database = _fingerprint_part(conn, "SELECT current_database()")
    fp = _current_fingerprint(conn, project_dir, database)
    cache_key = (str(project_dir) if project_dir else "", database, simple_view, on_page)
    with _cache_lock:
        hit = _cache.get(cache_key)
        if hit is not None and hit[0] == fp:
            return hit[1]
    snapshot = compute_snapshot(conn, project_dir, simple_view=simple_view, on_page=on_page)
    with _cache_lock:
        if len(_cache) > 16:
            _cache.clear()
        _cache[cache_key] = (fp, snapshot)
    return snapshot


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


#: What havn adds to a snapshot model's rows that says nothing of their values.
_SNAPSHOT_COLUMNS = frozenset({"valid_from", "valid_to", "is_current", "is_deleted"})


def _as_built(record: dict, actual: list[str], column_catalog: dict[str, list[str]]) -> dict[str, dict]:
    """The record's columns under the names the relation has, and an entry for every column it does not explain.

    DuckDB names an expression without an alias after its text. A column an
    older version of the model left behind, or one havn added, can hold
    anything the model reads.
    """
    columns = dict(record.get("columns") or {})
    missing = [c for c in actual if c not in columns]
    if record.get("materialized") == "snapshot":
        missing = [c for c in missing if c not in _SNAPSHOT_COLUMNS]
    unnamed = [c for c in columns if c.startswith("_col_") and c not in actual]
    if missing and len(missing) == len(unnamed):
        given = dict(zip(unnamed, missing))
        return {given.get(c, c): entry for c, entry in columns.items()}
    everything = [[t, c.lower()] for t in record.get("reads", []) for c in column_catalog.get(str(t).lower(), [])]
    for c in missing:
        columns[c] = {"sources": everything, "passthrough": None, "unresolved": True}
    return columns


def _query_as_built(model: Any, record: dict | None, lineage: dict[Key, dict], catalog: CatalogInfo, columns: list[str]) -> str | None:
    """The query that gives the table ``model`` built, or None when running it now could give something else.

    Only a plain table in SQL whose file is the one it was built from. The
    others hold more than their query gives (an incremental model, a
    snapshot), or read what no policy is applied to.
    """
    key = (model.schema.lower(), model.name.lower())
    mine = lineage.get(key) or {}
    if (record is None or model.is_python or model.materialized != "table" or record.get("materialized") != "table"
            or record.get("content_hash") != model.content_hash or not mine.get("traced", True) or mine.get("_reads_anything")
            or [c.lower() for c in mine.get("columns") or {}] != columns
            or len(mine.get("_reads_keys", [])) != len(mine.get("reads", []))
            or not all(catalog.exists(k) for k in mine["_reads_keys"])):
        return None
    try:
        tree = sqlglot.parse_one(model.query, read="duckdb")
        if not isinstance(tree, exp.Query) or tree.find(exp.Pivot, exp.TableSample) or called_functions(tree) & set(catalog.macros):
            return None
        catalog.canonicalize(tree, search=("main",))
        return tree.sql(dialect="duckdb")
    except sqlglot.errors.SqlglotError:
        return None


def compute_snapshot(conn: duckdb.DuckDBPyConnection, project_dir: Path | None, *, simple_view: bool = False,
                     on_page: bool = False) -> GovernanceSnapshot:
    from havn.engine.masking import SIMPLE_VIEW, STAND_IN, load_policies
    from havn.engine.row_policies import filter_columns, load_row_policies
    from havn.engine.sql_analysis import fetch_column_catalog

    from .lineage import VERSION, load_model_lineage, named_in_code, trace_columns, with_inlined

    catalog = CatalogInfo.load(conn)
    explicit_masks = load_policies(conn)
    own = [p for p in explicit_masks if p["origin"] == SIMPLE_VIEW]
    about_people: set[Key] = set()
    if own and (simple_view or on_page):
        nobody = []
        if on_page:
            from havn.engine.ai.gate import hidden_from_everybody, is_about_people

            nobody = hidden_from_everybody(conn, own)
            about_people = {key for key in {(p["schema_name"].lower(), p["table_name"].lower()) for p in nobody} if is_about_people(conn, *key)}
        kept, ids = [] if simple_view else own, {p["id"] for p in nobody}
        explicit_masks = [p for p in kept if p["id"] not in ids] + [
            {**p, "exempted_roles": [], "exempted_users": [], "method": STAND_IN if p["method"] == "redact" else p["method"]} for p in nobody
        ] + [p for p in explicit_masks if p["origin"] != SIMPLE_VIEW]
    explicit_rows = load_row_policies(conn)
    persisted = load_model_lineage(conn)
    models = _project_models(project_dir)
    column_catalog = with_inlined(fetch_column_catalog(conn), persisted)

    # -- what each relation was made from ---------------------------------
    lineage: dict[Key, dict] = {}
    for key, view in catalog.views.items():
        if view.query is None:
            lineage[key] = {"columns": {}, "reads": [], "traced": False, "kind": "view"}
            continue
        record = trace_columns(view.query, column_catalog) or {"columns": {}, "reads": [], "traced": False}
        if view.columns:
            # CREATE VIEW v (a, b): the body's projections are renamed in order.
            renamed: dict[str, dict] = {}
            for new, (_old, entry) in zip(view.columns, record["columns"].items()):
                renamed[new] = entry
            record["columns"] = renamed
        record["kind"] = "view"
        lineage[key] = record
    # An ephemeral model has no table: its consumers read what is behind it, through its record.
    inlined = {tuple(name.split(".", 1)) for name, record in persisted.items() if record.get("materialized") == "ephemeral"}
    for key in sorted(catalog.tables | (inlined - set(catalog.views))):
        name = f"{key[0]}.{key[1]}"
        record = persisted.get(name)
        model = models.get(name)
        if record is not None and record.get("v") != VERSION:
            # Written by an older havn, which could miss a column. The model's file says the same only if it is the same.
            stale, record = record, None
            if model is None or model.content_hash != stale["content_hash"]:
                model, record = None, {**stale, "columns": {}, "traced": False}
        if record is None and model is not None:
            try:
                tree = sqlglot.parse_one(model.query, read="duckdb")
                known = fully_read(model.query, spell_out(tree))
                catalog.canonicalize(tree, search=("main",))
                record = trace_columns(tree.sql(dialect="duckdb"), column_catalog, list(model.depends_on)) if known else None
            except Exception:
                record = None
            record = record or {"columns": {}, "traced": False}
            record["reads"] = sorted(set(record.get("reads", [])) | {d.lower() for d in model.depends_on}
                                     | named_in_code(model, column_catalog))
            record["materialized"] = model.materialized
        if record is not None:
            record = dict(record)
            record["kind"] = "table"
            lineage[key] = record

    for key, record in lineage.items():
        name = f"{key[0]}.{key[1]}"
        calls = set(record.get("calls") or []) | (catalog.views[key].macro_calls if key in catalog.views else set())
        record["_reads_anything"] = bool(calls & READS_ANYTHING) or any(m in catalog.macros and not catalog.macros[m].parsed for m in calls)
        if record["_reads_anything"]:
            record["traced"] = False
        behind = {base for m in calls for base in catalog.macro_closure(m)}
        if behind:  # a SQL macro that reads a table brings values no column lineage shows
            record["reads"] = sorted({*record.get("reads", []), *(".".join(b) for b in behind)})
            record["traced"] = False
        keys: list[Key] = []
        for ref in record.get("reads", []):
            schema, _, table = str(ref).lower().partition(".")
            if table and (catalog.exists((schema, table)) or (schema, table) in lineage):
                keys.append((schema, table))
        record["_reads_keys"] = keys
        if record.get("traced", True) and key not in inlined:
            record["columns"] = _as_built(record, [c.lower() for c in column_catalog.get(name, [])], column_catalog)

    queries: dict[Key, str] = {}
    if explicit_rows:
        for name, model in models.items():
            at = (model.schema.lower(), model.name.lower())
            if at in catalog.tables and (query := _query_as_built(
                    model, persisted.get(name), lineage, catalog, [c.lower() for c in column_catalog.get(name, [])])):
                queries[at] = query

    declassified: dict[Key, dict[str, str]] = {}
    pii_directives: dict[Key, list[str]] = {}
    for name, model in models.items():
        schema, _, rel = name.partition(".")
        if model.declassified:
            declassified[(schema, rel)] = dict(model.declassified)
        if model.pii:
            pii_directives[(schema, rel)] = list(model.pii)

    # -- topological order --------------------------------------------------
    order: list[Key] = []
    state: dict[Key, int] = {}

    def visit(key: Key) -> None:
        if state.get(key) == 2:
            return
        if state.get(key) == 1:
            return  # a cycle (should not happen): break it
        state[key] = 1
        for up in lineage.get(key, {}).get("_reads_keys", []):
            if up != key:
                visit(up)
        state[key] = 2
        order.append(key)

    for key in sorted(set(catalog.tables) | set(catalog.views) | set(lineage)):
        visit(key)

    explicit_mask_at: dict[tuple[str, str, str], dict] = {}
    for p in explicit_masks:
        explicit_mask_at[(p["schema_name"].lower(), p["table_name"].lower(), p["column_name"].lower())] = p
    eff_mask: dict[tuple[str, str, str], dict] = {}  # column -> effective policy
    eff_class: dict[tuple[str, str, str], dict] = {}
    inherited_masks: list[dict] = []
    rows_at: dict[Key, list[dict]] = {}
    for p in explicit_rows:
        rows_at.setdefault((p["schema_name"].lower(), p["table_name"].lower()), []).append(p)
    inherited_rows: list[dict] = []
    opaque: dict[Key, str] = {}
    notes: list[dict] = []

    for (s, t, c), p in explicit_mask_at.items():
        eff_mask[(s, t, c)] = p
        eff_class[(s, t, c)] = {
            "classification": "pii", "source": "policy", "method": p["method"],
            "from": [], "policy_id": p["id"],
        }

    for key in order:
        record = lineage.get(key)
        declass = declassified.get(key, {})
        for col in pii_directives.get(key, []):
            eff_class.setdefault((key[0], key[1], col), {
                "classification": "pii", "source": "directive", "method": None, "from": [],
            })
        if record is None:
            continue
        reads = record.get("_reads_keys", [])
        reads_masked = any(
            (r[0], r[1]) == (s, t) for r in reads for (s, t, _c) in eff_mask
        )
        reads_classified = any(
            (r[0], r[1]) == (s, t) for r in reads for (s, t, _c) in eff_class
        )
        if record.get("_reads_anything"):
            reads_masked, reads_classified = bool(eff_mask or rows_at), bool(eff_class)
        if not record.get("traced", True) and "*" not in declass and (reads_masked or reads_classified):
            if reads_masked:
                opaque[key] = (
                    f"the column lineage of {key[0]}.{key[1]} could not be traced, so the "
                    "masking of the columns it reads cannot follow it"
                )
            notes.append({
                "relation": f"{key[0]}.{key[1]}", "kind": "untraced",
                "message": "column lineage could not be traced; classifications do not follow it",
            })
        unseen = sorted({str(t) for col, entry in (record.get("columns") or {}).items() if col not in declass
                         for t, _c in entry.get("sources", []) if tuple(str(t).split(".", 1)) in opaque})
        if unseen and "*" not in declass:
            opaque.setdefault(key, f"it is made from {unseen[0]}, whose column lineage could not be traced")
        for col, entry in (record.get("columns") or {}).items():
            ckey = (key[0], key[1], col)
            if col in declass or "*" in declass:
                origin = [s for s in entry.get("sources", []) if (s[0].partition(".")[0], s[0].partition(".")[2], s[1]) in eff_class]
                if origin:
                    notes.append({
                        "relation": f"{key[0]}.{key[1]}", "column": col, "kind": "declassified",
                        "message": declass.get(col) or declass.get("*") or "",
                        "from": [f"{a}.{b}" for a, b in origin],
                    })
                continue
            src_masks: list[dict] = []
            src_classes: list[dict] = []
            origins: list[list[str]] = []
            masked_from: list[list[str]] = []
            # How many people there are is no hidden value. Only the simple view reads it so.
            tells = not (on_page and entry.get("count"))
            for table, scol in entry.get("sources", []):
                skey = (str(table).partition(".")[0], str(table).partition(".")[2], str(scol).lower())
                if skey in eff_mask and (tells or eff_mask[skey].get("origin") != SIMPLE_VIEW):
                    src_masks.append(eff_mask[skey])
                    origins.append([table, scol])
                    masked_from.append([table, scol])
                if skey in eff_class:
                    src_classes.append(eff_class[skey])
                    if [table, scol] not in origins:
                        origins.append([table, scol])
            if ckey not in eff_mask and src_masks:
                inherited = _merge_masks(src_masks, key, col, masked_from, entry)
                eff_mask[ckey] = inherited
                inherited_masks.append(inherited)
            if ckey not in eff_class and src_classes:
                eff_class[ckey] = {
                    "classification": "pii",
                    "source": "inherited",
                    "method": eff_mask[ckey]["method"] if ckey in eff_mask else None,
                    "from": [f"{a}.{b}" for a, b in origins],
                }

        # Row policies carried from what this relation reads.
        if "*rows" in declass:
            if any(rows_at.get(r) for r in reads):
                notes.append({
                    "relation": f"{key[0]}.{key[1]}", "kind": "rows_declassified",
                    "message": declass["*rows"],
                })
            continue
        seen_ids: set[str] = set()
        for up in reads:
            for p in rows_at.get(up, []):
                if not p.get("follow_lineage", True) or p["id"] in seen_ids:
                    continue
                seen_ids.add(p["id"])
                needed = filter_columns(p["filter_sql"])
                mapping: dict[str, str] = {}
                for col, entry in (record.get("columns") or {}).items():
                    through = entry.get("passthrough")
                    if through and str(through[0]).lower() == f"{up[0]}.{up[1]}" and str(through[1]).lower() in needed:
                        mapping.setdefault(str(through[1]).lower(), col)
                base_id = p.get("source_policy_id", p["id"])
                inherited = {
                    **p,
                    "id": f"inherited:{base_id}@{key[0]}.{key[1]}",
                    "source_policy_id": base_id,
                    "schema_name": key[0],
                    "table_name": key[1],
                    "inherited_from": f"{up[0]}.{up[1]}",
                }
                if needed and all(c in mapping for c in needed):
                    try:
                        inherited["filter_sql"] = _rename_filter(p["filter_sql"], mapping)
                        inherited["deny"] = False
                    except Exception:
                        inherited["filter_sql"] = "FALSE"
                        inherited["deny"] = True
                elif not needed:
                    # Nothing of the rows is asked, as in a filter that is false: a table that only looks
                    # something up in the other one has rows left when it is worked out again.
                    inherited["deny"], inherited["same_for_all"] = bool(p.get("deny")), True
                else:
                    missing = sorted(c for c in needed if c not in mapping)
                    inherited["filter_sql"] = "FALSE"
                    inherited["deny"] = True
                    inherited["deny_reason"] = (
                        f"{key[0]}.{key[1]} reads {up[0]}.{up[1]} but does not pass "
                        f"{', '.join(missing)} through unchanged"
                    )
                rows_at.setdefault(key, []).append(inherited)
                inherited_rows.append(inherited)

    classifications: dict[Key, dict[str, dict]] = {}
    for (s, t, c), info in eff_class.items():
        entry = dict(info)
        if (s, t, c) in eff_mask:
            entry["method"] = eff_mask[(s, t, c)]["method"]
            entry["masked"] = True
        else:
            entry["masked"] = False
        classifications.setdefault((s, t), {})[c] = entry

    return GovernanceSnapshot(
        catalog=catalog,
        masks=list(explicit_masks) + [p for p in inherited_masks if catalog.exists((p["schema_name"], p["table_name"]))],
        row_policies=list(explicit_rows) + [p for p in inherited_rows if catalog.exists((p["schema_name"], p["table_name"]))],
        classifications=classifications,
        opaque=opaque,
        lineage=lineage,
        declassified=declassified,
        notes=notes,
        about_people=about_people,
        queries=queries,
    )


def mask_reach(snapshot: GovernanceSnapshot, policy: dict) -> dict[str, list[str]]:
    """Where a masking policy works beyond its own column.

    ``covers``: the columns in models built on it that are masked with it.
    ``closed``: relations made from its table whose columns could not be
    traced, so those the mask holds for are refused them.
    """
    start = f"{policy['schema_name']}.{policy['table_name']}.{policy['column_name']}".lower()
    inherited = [p for p in snapshot.masks if p.get("inherited_from")]
    found: set[str] = {start}
    grew = True
    while grew:
        grew = False
        for p in inherited:
            name = f"{p['schema_name']}.{p['table_name']}.{p['column_name']}".lower()
            if name not in found and any(str(origin).lower() in found for origin in p["inherited_from"]):
                found.add(name)
                grew = True
    table = (policy["schema_name"].lower(), policy["table_name"].lower())
    closed = [key for key in snapshot.opaque if key != table and table in snapshot.behind(key)]
    return {"covers": sorted(found - {start}), "closed": sorted(f"{s}.{t}" for s, t in closed)}


def describe(snapshot: GovernanceSnapshot) -> dict:
    """A JSON-friendly summary for the UI and CLI."""
    tables = []
    for (s, t), cols in sorted(snapshot.classifications.items()):
        tables.append({
            "relation": f"{s}.{t}",
            "columns": [{"column": c, **info} for c, info in sorted(cols.items())],
        })
    rows = []
    for p in snapshot.row_policies:
        rows.append({
            "id": p["id"],
            "relation": f"{p['schema_name']}.{p['table_name']}",
            "name": p.get("name", ""),
            "filter_sql": p["filter_sql"],
            "inherited_from": p.get("inherited_from"),
            "source_policy_id": p.get("source_policy_id"),
            "deny": (nothing := snapshot.shows_nothing(p)),
            "deny_reason": p.get("deny_reason") if nothing else None,
            "worked_out": bool(p.get("deny")) and not nothing,
            "applies_to_roles": p.get("applies_to_roles", []),
            "applies_to_users": p.get("applies_to_users", []),
            "exempted_roles": p.get("exempted_roles", []),
            "exempted_users": p.get("exempted_users", []),
            "enabled": p.get("enabled", True),
        })
    return {
        "classifications": tables,
        "row_policies": rows,
        "opaque": [{"relation": f"{s}.{t}", "reason": r} for (s, t), r in sorted(snapshot.opaque.items())],
        "notes": snapshot.notes,
        "inherited_masks": [p for p in snapshot.masks if str(p["id"]).startswith("inherited:")],
    }


def dumps(value: Any) -> str:
    return json.dumps(value, default=str)

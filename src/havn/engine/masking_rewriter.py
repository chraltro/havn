"""Pre-query SQL rewriting for column-level masking.

Rewrites SQL *before* execution so that a table with a masked column is read
through its masks (:mod:`havn.engine.governance.source`): no spelling of a
column reaches the value.  Refuses what would give a meaningless answer, such
as a filter on a masked column.
"""

from __future__ import annotations

import logging
import secrets
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp

from havn.engine.masking import STAND_IN, is_exempt, load_policies
from havn.engine.utils import quote_identifier

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# SQL expression builders -- one per masking method
# ---------------------------------------------------------------------------
# Each builder receives the column SQL string, the policy's ``method_config``
# and the column's type, and returns a DuckDB SQL expression. They run on
# every row of the table, so none of them may raise: a cast that fails puts
# the raw value in the error message.


def _text(col: str) -> str:
    return f"CAST({col} AS VARCHAR)"


def _literal(value: Any) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _unless_null(col: str, masked: str) -> str:
    return f"CASE WHEN {col} IS NULL THEN NULL ELSE {masked} END"


def _sql_hash(col: str, cfg: dict, col_type: str = "") -> str:
    return f"LEFT(SHA256({_text(col)})::VARCHAR, 8)"


def _sql_redact(col: str, cfg: dict, col_type: str = "") -> str:
    return "'***'" if cfg.get("always") else _unless_null(col, "'***'")


#: Never shown and never stored, so that nobody can work out what a stand-in is of by trying names.
_STAND_IN_KEY = secrets.token_hex(16)


def _sql_stand_in(col: str, cfg: dict, col_type: str = "") -> str:
    if col_type.upper() != "VARCHAR":
        return "NULL"  # worked out from a hidden text: a length, an age, a yes or no
    return _unless_null(col, f"'*** ' || LEFT(MD5('{_STAND_IN_KEY}' || {_text(col)}), 8)")


def _sql_null(col: str, cfg: dict, col_type: str = "") -> str:
    return "NULL"


def _sql_partial(col: str, cfg: dict, col_type: str = "") -> str:
    show_first = max(0, int(cfg.get("show_first", 0)))
    show_last = max(0, int(cfg.get("show_last", 0)))
    c = _text(col)
    if show_first == 0 and show_last == 0:
        return f"REPEAT('*', LENGTH({c}))"
    parts = []
    if show_first:
        parts.append(f"LEFT({c}, {show_first})")
    parts.append(
        f"REPEAT('*', GREATEST(LENGTH({c}) - {show_first + show_last}, 0))"
    )
    if show_last:
        parts.append(f"RIGHT({c}, {show_last})")
    return " || ".join(parts)


def _sql_email(col: str, cfg: dict, col_type: str = "") -> str:
    c = _text(col)
    return _unless_null(col, (
        f"CASE WHEN {c} LIKE '%@%' "
        f"THEN '***@' || SPLIT_PART({c}, '@', -1) "
        f"ELSE '***' END"
    ))


def _sql_phone(col: str, cfg: dict, col_type: str = "") -> str:
    show_last = int(cfg.get("show_last", 4))
    return f"'***' || RIGHT({_text(col)}, {show_last})"


def _sql_credit_card(col: str, cfg: dict, col_type: str = "") -> str:
    show_last = max(0, int(cfg.get("show_last", 4)))
    c = f"REGEXP_REPLACE({_text(col)}, '[^0-9]', '', 'g')"
    return (
        f"CASE WHEN LENGTH({c}) <= {show_last} THEN REPEAT('*', {show_last}) "
        f"ELSE REPEAT('*', LENGTH({c}) - {show_last}) || RIGHT({c}, {show_last}) END"
    ) if show_last else f"REPEAT('*', LENGTH({c}))"


def _sql_first_initial(col: str, cfg: dict, col_type: str = "") -> str:
    c = f"TRIM({_text(col)})"
    return _unless_null(col, (
        f"CASE WHEN {c} = '' THEN '***' "
        f"ELSE UPPER(RTRIM(REGEXP_REPLACE({c}, '(\\S)\\S*\\s*', '\\1. ', 'g'))) END"
    ))


def _sql_ip_address(col: str, cfg: dict, col_type: str = "") -> str:
    keep_octets = max(0, min(int(cfg.get("keep_octets", 2)), 3))
    c = _text(col)
    parts = [f"SPLIT_PART({c}, '.', {i})" if i <= keep_octets else "'x'" for i in range(1, 5)]
    kept = " || '.' || ".join(parts)
    return _unless_null(col, (
        f"CASE WHEN LENGTH({c}) - LENGTH(REPLACE({c}, '.', '')) = 3 THEN {kept} ELSE 'x.x.x.x' END"
    ))


def _sql_range(col: str, cfg: dict, col_type: str = "") -> str:
    bucket = int(cfg.get("bucket_size", 10000))
    lower = f"FLOOR(TRY_CAST({col} AS DOUBLE) / {bucket}) * {bucket}"
    return _unless_null(col, (
        f"COALESCE(TRY_CAST({lower} AS HUGEINT)::VARCHAR || '-' || "
        f"TRY_CAST({lower} + {bucket} AS HUGEINT)::VARCHAR, '***')"
    ))


def _shift(col: str, cfg: dict, width: int) -> str:
    """A number below ``width`` that is always the same for the same value."""
    return f"CAST(HASH({_text(col)} || {_literal(cfg.get('seed_key', ''))}) % {width} AS INTEGER)"


def _sql_noise(col: str, cfg: dict, col_type: str = "") -> str:
    scale = 1_000_000
    width = int(float(cfg.get("percentage", 10.0)) * 2 * scale / 100)
    if width < 2:
        raise ValueError("the percentage is too small to mask anything")
    noisy = f"TRY_CAST({col} AS DOUBLE) * (1.0 + ({_shift(col, cfg, width)} - {width // 2}) / {scale}.0)"
    return f"TRY_CAST(ROUND({noisy}) AS HUGEINT)" if "INT" in col_type.upper() else f"ROUND({noisy}, 2)"


def _sql_date_shift(col: str, cfg: dict, col_type: str = "") -> str:
    max_days = max(0, int(cfg.get("max_days", 30)))
    days = f"({_shift(col, cfg, max_days * 2 + 1)} - {max_days})"
    if col_type.upper().startswith("TIMESTAMP"):
        return f"{col} + TO_DAYS({days})"
    return f"TRY_CAST({col} AS DATE) + {days}"


def _sql_truncate(col: str, cfg: dict, col_type: str = "") -> str:
    length = int(cfg.get("length", 3))
    c = _text(col)
    return (
        f"CASE WHEN LENGTH({c}) <= {length} THEN {c} "
        f"ELSE LEFT({c}, {length}) || '...' END"
    )


def _sql_consistent_hash(col: str, cfg: dict, col_type: str = "") -> str:
    length = int(cfg.get("length", 8))
    return f"{_literal(cfg.get('prefix', ''))} || LEFT(SHA256({_text(col)})::VARCHAR, {length})"


_SQL_BUILDERS: dict[str, Any] = {
    "hash": _sql_hash,
    "redact": _sql_redact,
    STAND_IN: _sql_stand_in,
    "null": _sql_null,
    "partial": _sql_partial,
    "email": _sql_email,
    "phone": _sql_phone,
    "credit_card": _sql_credit_card,
    "first_initial": _sql_first_initial,
    "ip_address": _sql_ip_address,
    "range": _sql_range,
    "noise": _sql_noise,
    "date_shift": _sql_date_shift,
    "truncate": _sql_truncate,
    "consistent_hash": _sql_consistent_hash,
}

#: Methods whose result is not text.
_KEEPS_TYPE = frozenset({"null", STAND_IN, "noise", "date_shift"})


# ---------------------------------------------------------------------------
# AST rewriting
# ---------------------------------------------------------------------------


def _build_alias_map(parsed: exp.Expression) -> dict[str, str]:
    """Build table alias -> schema.table FQN map from the AST."""
    alias_map: dict[str, str] = {}
    for table in parsed.find_all(exp.Table):
        schema = (table.db or "").lower()
        name = (table.name or "").lower()
        if not name:
            continue
        fqn = f"{schema}.{name}" if schema else name
        alias = (table.alias or "").lower()
        if alias:
            alias_map[alias] = fqn
        alias_map[fqn] = fqn
        # Also map bare table name when schema is present
        if schema:
            alias_map[name] = fqn
    return alias_map


def _collect_cte_names(parsed: exp.Expression) -> set[str]:
    """Collect CTE alias names so we can skip them as table refs."""
    names: set[str] = set()
    for cte in parsed.find_all(exp.CTE):
        if cte.alias:
            names.add(cte.alias.lower())
    return names


def _policy_lookup(
    policies: list[dict],
) -> dict[tuple[str, str, str], dict]:
    """Build (schema, table, column) -> policy lookup."""
    lookup: dict[tuple[str, str, str], dict] = {}
    for p in policies:
        key = (
            p["schema_name"].lower(),
            p["table_name"].lower(),
            p["column_name"].lower(),
        )
        lookup[key] = p
    return lookup


def _resolve_column_table(
    column: exp.Column,
    alias_map: dict[str, str],
    cte_names: set[str],
) -> str | None:
    """Resolve a column's table reference to a schema.table FQN.

    Returns None if the table cannot be resolved (e.g. it's a CTE
    or there's no table qualifier).
    """
    table_ref = (column.table or "").lower()
    if not table_ref:
        return None
    if table_ref in cte_names:
        return None
    return alias_map.get(table_ref)


def _match_policy(
    fqn: str | None,
    col_name: str,
    lookup: dict[tuple[str, str, str], dict],
) -> dict | None:
    """Find the masking policy for a column, given its resolved table ref.

    Handles three cases so a masked column can't slip through:
      * ``schema.table`` FQN  -> exact (schema, table, column) match.
      * bare ``table`` name (no schema in the SQL, e.g. ``FROM customers c``)
        -> match any policy on that table name and column, regardless of
        schema. Over-masking across a same-named table in another schema is
        the safe direction; leaking unmasked PII is not.
      * no table qualifier at all -> match by column name only (best effort).
    """
    if fqn and "." in fqn:
        schema, table = fqn.split(".", 1)
        return lookup.get((schema, table, col_name))
    if fqn:  # bare table name, no schema resolved
        for (s, t, c), p in lookup.items():
            if t == fqn and c == col_name:
                return p
        return None
    # Unqualified column reference.
    for (s, t, c), p in lookup.items():
        if c == col_name:
            return p
    return None


def _mask_sql(column: str, policy: dict, columns: dict[str, str]) -> str:
    """What stands for ``column`` in a read of its table. ``columns`` are the table's, with their types.

    A method that is not known, or whose settings make no sense, hides the
    value altogether. So does a condition on a column the table does not have.
    """
    col = quote_identifier(column)
    try:
        masked = _SQL_BUILDERS[policy["method"]](col, policy.get("method_config") or {}, columns[column])
    except Exception:
        logger.warning("The mask on %s.%s.%s could not be built, so the column reads as empty",
                       policy["schema_name"], policy["table_name"], column, exc_info=True)
        return "NULL"
    condition = (policy.get("condition_column") or "").lower()
    given = next((c for c in columns if c.lower() == condition), None)
    if given is None:
        return masked
    test = quote_identifier(given)
    raw = col if policy["method"] in _KEEPS_TYPE else _text(col)
    return (
        f"CASE WHEN LOWER(CAST({test} AS VARCHAR)) = LOWER({_literal(policy.get('condition_value') or '')}) "
        f"THEN {masked} ELSE {raw} END"
    )


def _table_columns(conn: duckdb.DuckDBPyConnection, schema: str, table: str, catalog: str = "") -> dict[str, str]:
    """``{column: type}`` of a table, in order."""
    where, params = "table_catalog = current_database()", []
    if catalog:
        where, params = "lower(table_catalog) = lower(?)", [catalog]
    if schema:
        where += " AND lower(table_schema) = lower(?)"
        params.append(schema)
    rows = conn.execute(
        f"SELECT column_name, data_type FROM information_schema.columns "
        f"WHERE {where} AND lower(table_name) = lower(?) ORDER BY ordinal_position",
        [*params, table],
    ).fetchall()
    return {str(c): str(t) for c, t in rows}


class MaskedColumnAccessError(Exception):
    """Raised when a query filters or sorts on a masked column."""
    pass


def _check_masked_column_access(
    parsed: exp.Expression,
    alias_map: dict[str, str],
    cte_names: set[str],
    lookup: dict[tuple[str, str, str], dict],
) -> None:
    """Raise MaskedColumnAccessError if WHERE/HAVING/JOIN ON/ORDER BY
    reference masked columns.

    Non-exempt users must not filter, sort, or join on masked columns
    because that allows confirmation/enumeration of hidden values. A
    stand-in can be sorted by, counted, looked for by itself and asked
    whether it is there: that tells nothing of the value.
    """
    # Clauses to check: WHERE, HAVING, JOIN ON conditions, ORDER BY
    nodes_to_check: list[exp.Expression] = []

    def masked(node: exp.Expression) -> bool:
        return any(
            not isinstance(c.this, exp.Star)
            and _match_policy(_resolve_column_table(c, alias_map, cte_names), c.name.lower(), lookup) is not None
            for c in node.find_all(exp.Column)
        )

    for select in parsed.find_all(exp.Select):
        where = select.find(exp.Where)
        if where:
            nodes_to_check.append(where)
        having = select.find(exp.Having)
        if having:
            nodes_to_check.append(having)
        # ORDER BY
        order = select.find(exp.Order)
        if order is None:
            continue
        own = select.args.get("order")
        if order is not own:
            nodes_to_check.append(order)
            continue
        # A bare name in ORDER BY that the SELECT list gives to something is that
        # something, whatever the table calls a column: ``SELECT upper(city) AS name
        # ... ORDER BY name`` sorts by the city. Only the bare name: inside an
        # expression DuckDB reads the table's column again. And not when what it
        # is given to reads another name of the list, which may be the column
        # under a second name.
        given = {
            e.alias.lower(): e.this for e in select.expressions if isinstance(e, exp.Alias) and e.alias
        }
        for term in own.expressions:
            key = term.this if isinstance(term, exp.Ordered) else term
            named = given.get(key.name.lower()) if isinstance(key, exp.Column) and not key.table else None
            if (
                named is not None
                and not masked(named)
                and not named.find(exp.Star, exp.Subquery)
                and not any(not c.table and c.name.lower() in given for c in named.find_all(exp.Column))
            ):
                continue
            nodes_to_check.append(term)

    # JOIN ON conditions
    for join in parsed.find_all(exp.Join):
        on_clause = join.args.get("on")
        if on_clause:
            nodes_to_check.append(on_clause)

    def tells_nothing(column: exp.Column, node: exp.Expression) -> bool:
        above = column.parent
        if isinstance(above, exp.Distinct):
            above = above.parent
        if isinstance(above, exp.Count) or isinstance(node, (exp.Order, exp.Ordered)):
            return True
        if isinstance(above, exp.Is) and isinstance(above.expression, exp.Null):
            return True
        other = above.expression if above is not None and above.args.get("this") is column else getattr(above, "this", None)
        return isinstance(above, exp.EQ) and isinstance(other, (exp.Placeholder, exp.Parameter))

    for node in nodes_to_check:
        for column in node.find_all(exp.Column):
            if isinstance(column.this, exp.Star):
                continue
            col_name = column.name.lower()
            fqn = _resolve_column_table(column, alias_map, cte_names)

            policy = _match_policy(fqn, col_name, lookup)
            if policy is not None and not (policy["method"] == STAND_IN and tells_nothing(column, node)):
                raise MaskedColumnAccessError(
                    f"Column '{col_name}' is masked. "
                    f"Filtering, sorting, or joining on masked columns "
                    f"is not allowed for your role."
                )


_WHOLE_ROW_MESSAGE = (
    "This query reads a table with masked columns through {what}, which "
    "masking cannot follow. Select the columns by name, or use * / alias.*, "
    "instead."
)


def _policied_tables(lookup: dict[tuple[str, str, str], dict]) -> set[tuple[str, str]]:
    return {(s, t) for (s, t, _c) in lookup}


def _references_policied_table(
    parsed: exp.Expression,
    cte_names: set[str],
    policied: set[tuple[str, str]],
) -> bool:
    policied_names = {t for (_s, t) in policied}
    for table in parsed.find_all(exp.Table):
        name = (table.name or "").lower()
        schema = (table.db or "").lower()
        if not name or (not schema and name in cte_names):
            continue
        if schema and (schema, name) in policied:
            return True
        if not schema and name in policied_names:
            return True
    return False


def _check_whole_row_access(parsed: exp.Expression, scope: _Scope) -> None:
    """Raise MaskedColumnAccessError for any whole-row or column-set read.

    Masking works per named column: the rewriter replaces a column reference
    with its mask, and the post-query pass masks result columns by name. A
    reference that carries a row's columns inside one value (``to_json(p)``,
    ``SELECT p``, ``row(p.*)``, ``struct_pack(*)``) or produces columns the
    rewriter never sees by name (``COLUMNS(...)``, PIVOT/UNPIVOT, SUMMARIZE)
    slips past both. Only called when the query touches a policied table, and
    any relation counts: a subquery or CTE over the table carries the raw
    column just the same.
    """
    def _deny(what: str) -> None:
        raise MaskedColumnAccessError(_WHOLE_ROW_MESSAGE.format(what=what))

    if isinstance(parsed, exp.Summarize) or parsed.find(exp.Summarize):
        _deny("SUMMARIZE")
    if parsed.find(exp.Pivot):
        _deny("PIVOT/UNPIVOT")
    if parsed.find(exp.Columns):
        _deny("COLUMNS(...)")

    # A star is fine as a select-list item (expanded or masked by name) and
    # inside COUNT(*); anywhere else it packs the row into one value.
    for star in parsed.find_all(exp.Star):
        node = star.parent if isinstance(star.parent, exp.Column) else None
        item = node if node is not None else star
        parent = item.parent
        if isinstance(parent, exp.Select) and item in parent.expressions:
            continue
        if isinstance(parent, exp.Count) and parent.this is item:
            continue
        _deny(f"{item.sql(dialect='duckdb')} inside an expression")

    # A bare name is a row reference only when DuckDB would bind it to a
    # relation: no relation in scope has a column of that name.
    qualified_tables = {
        ((t.db or "").lower(), (t.name or "").lower())
        for t in parsed.find_all(exp.Table) if t.db
    }
    for column in parsed.find_all(exp.Column):
        if isinstance(column.this, exp.Star) or column.find_ancestor(exp.Star):
            continue
        name = column.name.lower()
        qualifier = (column.table or "").lower()
        relations = scope.visible_relations(column)
        if not qualifier:
            if name in relations and not scope.is_visible_column(name, relations):
                _deny(f"row reference '{column.name}'")
        elif (qualifier, name) in qualified_tables:
            cols = relations.get(qualifier)
            if not (cols and name in cols):
                _deny(f"row reference '{column.sql(dialect='duckdb')}'")

    # The rewriter masks select-list expressions only, so a masked column used
    # inside a FROM item (``unnest([p.ssn]) u(v)``) would come out raw.
    masked_names = {c for (_s, _t, c) in scope.lookup}
    for column in parsed.find_all(exp.Column):
        if isinstance(column.this, exp.Star) or column.name.lower() not in masked_names:
            continue
        node = column
        while node.parent is not None and not isinstance(node.parent, exp.Select):
            if isinstance(node.parent, (exp.From, exp.Join)) and node is node.parent.this:
                _deny(f"the masked column '{column.name}' inside a FROM item")
            node = node.parent

    _check_renamed_output(parsed, scope, _deny)


def _check_renamed_output(parsed: exp.Expression, scope: _Scope, deny) -> None:
    """Refuse shapes that move a masked column's value under another name.

    The value is masked where the table is read, so none of these would show
    it. They are refused because the reader would take ``***`` under a new
    name for the value: alias column lists, ``* RENAME``/``* REPLACE``, a star
    in a later UNION branch (the first branch names the columns), and a star
    that emits the masked column twice (DuckDB renames the second copy
    ``ssn_1``).
    """
    for alias in parsed.find_all(exp.TableAlias):
        if not alias.columns:
            continue
        source = alias.parent
        body = source.this if isinstance(source, exp.CTE) else source
        if body is not None and scope.contains_policied(body):
            deny(f"the column alias list '{alias.sql(dialect='duckdb')}'")

    for star in parsed.find_all(exp.Star):
        if (star.args.get("rename") or star.args.get("replace")) and scope.contains_policied(
            star.find_ancestor(exp.Select) or parsed
        ):
            deny("* RENAME / * REPLACE")

    for setop in parsed.find_all(exp.SetOperation):
        branch = setop.expression
        if branch is not None and scope.has_star_over_policied(branch):
            deny("a * in a later UNION/EXCEPT/INTERSECT branch")

    masked_names = {c for (_s, _t, c) in scope.lookup}
    for select in parsed.find_all(exp.Select):
        emitted: list[str] = []
        for item in select.expressions:
            if isinstance(item, exp.Star):
                for src in scope.sources(select):
                    emitted.extend(scope.source_columns(src) or ())
            elif isinstance(item, exp.Column) and isinstance(item.this, exp.Star):
                src = scope.source_by_name(select, (item.table or "").lower())
                if src is not None:
                    emitted.extend(scope.source_columns(src) or ())
            else:
                emitted.append((item.alias_or_name or "").lower())
        for name in masked_names:
            if emitted.count(name) > 1 and scope.has_star_over_policied(select):
                deny(f"two copies of the masked column '{name}'")


class _Scope:
    """Just enough name resolution to tell a column from a relation."""

    def __init__(
        self,
        parsed: exp.Expression,
        conn: duckdb.DuckDBPyConnection,
        lookup: dict[tuple[str, str, str], dict],
    ) -> None:
        self.conn = conn
        self.lookup = lookup
        self.policied = _policied_tables(lookup)
        self.ctes: dict[str, exp.CTE] = {}
        for cte in parsed.find_all(exp.CTE):
            if cte.alias:
                self.ctes[cte.alias.lower()] = cte
        self._catalog: dict[tuple[str, str], set[str] | None] = {}
        self._busy: set[int] = set()

    # -- sources ---------------------------------------------------------

    @staticmethod
    def sources(select: exp.Select) -> list[exp.Expression]:
        out: list[exp.Expression] = []
        frm = select.args.get("from_") or select.args.get("from")
        if frm is not None and frm.this is not None:
            out.append(frm.this)
        for join in select.args.get("joins") or []:
            if join.this is not None:
                out.append(join.this)
        return out

    @staticmethod
    def source_name(src: exp.Expression) -> str:
        alias = src.args.get("alias")
        if isinstance(alias, exp.TableAlias) and alias.name:
            return alias.name.lower()
        if isinstance(src, exp.Table):
            return (src.name or "").lower()
        return ""

    def source_by_name(self, select: exp.Select, name: str) -> exp.Expression | None:
        for src in self.sources(select):
            if self.source_name(src) == name:
                return src
        return None

    def _cte_for(self, src: exp.Expression) -> exp.CTE | None:
        if isinstance(src, exp.Table) and not src.db:
            return self.ctes.get((src.name or "").lower())
        return None

    # -- columns ---------------------------------------------------------

    def _catalog_columns(self, schema: str, table: str) -> set[str] | None:
        key = (schema, table)
        if key not in self._catalog:
            sql = (
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_catalog = current_database() AND table_name = ?"
            )
            params = [table]
            if schema:
                sql += " AND table_schema = ?"
                params.append(schema)
            try:
                rows = self.conn.execute(sql, params).fetchall()
                self._catalog[key] = {r[0].lower() for r in rows} if rows else None
            except Exception:
                self._catalog[key] = None
        return self._catalog[key]

    def source_columns(self, src: exp.Expression) -> set[str] | None:
        """Output column names of a FROM item, or None when unknown."""
        alias = src.args.get("alias")
        if isinstance(alias, exp.TableAlias) and alias.columns:
            return {c.name.lower() for c in alias.columns}
        if id(src) in self._busy:
            return None
        self._busy.add(id(src))
        try:
            cte = self._cte_for(src)
            if cte is not None:
                if cte.args.get("alias") is not None and cte.args["alias"].columns:
                    return {c.name.lower() for c in cte.args["alias"].columns}
                return self.query_columns(cte.this)
            if isinstance(src, exp.Table) and isinstance(src.this, exp.Identifier):
                return self._catalog_columns((src.db or "").lower(), (src.name or "").lower())
            if isinstance(src, (exp.Subquery, exp.Lateral)):
                return self.query_columns(src.this)
            return None
        finally:
            self._busy.discard(id(src))

    def query_columns(self, query: exp.Expression | None) -> set[str] | None:
        while isinstance(query, (exp.Subquery, exp.Paren)):
            query = query.this
        while isinstance(query, exp.SetOperation):
            query = query.this
        if not isinstance(query, exp.Select):
            return None
        cols: set[str] = set()
        for item in query.expressions:
            if isinstance(item, exp.Star):
                for src in self.sources(query):
                    cols |= self.source_columns(src) or set()
            elif isinstance(item, exp.Column) and isinstance(item.this, exp.Star):
                src = self.source_by_name(query, (item.table or "").lower())
                if src is not None:
                    cols |= self.source_columns(src) or set()
            elif item.alias_or_name:
                cols.add(item.alias_or_name.lower())
        return cols

    def visible_relations(self, node: exp.Expression) -> dict[str, set[str] | None]:
        """Relation name -> its columns, for every SELECT enclosing ``node``."""
        out: dict[str, set[str] | None] = {}
        select = node.find_ancestor(exp.Select)
        while select is not None:
            for src in self.sources(select):
                name = self.source_name(src)
                if name and name not in out:
                    out[name] = self.source_columns(src)
            select = select.find_ancestor(exp.Select)
        return out

    @staticmethod
    def is_visible_column(name: str, relations: dict[str, set[str] | None]) -> bool:
        return any(cols and name in cols for cols in relations.values())

    # -- policied reach --------------------------------------------------

    def _is_policied_table(self, table: exp.Table) -> bool:
        name = (table.name or "").lower()
        schema = (table.db or "").lower()
        if not name:
            return False
        if schema:
            return (schema, name) in self.policied
        if name in self.ctes:
            return False
        return any(t == name for (_s, t) in self.policied)

    def contains_policied(self, node: exp.Expression) -> bool:
        """Whether ``node`` reads a policied table, directly or through a CTE."""
        if id(node) in self._busy:
            return False
        self._busy.add(id(node))
        try:
            tables = [node] if isinstance(node, exp.Table) else list(node.find_all(exp.Table))
            for table in tables:
                if self._is_policied_table(table):
                    return True
                cte = self._cte_for(table)
                if cte is not None and cte.this is not None and self.contains_policied(cte.this):
                    return True
            return False
        finally:
            self._busy.discard(id(node))

    def has_star_over_policied(self, node: exp.Expression) -> bool:
        """Whether a select-list star inside ``node`` expands a policied source."""
        selects = [node] if isinstance(node, exp.Select) else []
        selects += [s for s in node.find_all(exp.Select) if s is not node]
        for select in selects:
            for item in select.expressions:
                if isinstance(item, exp.Star):
                    if any(self.contains_policied(s) for s in self.sources(select)):
                        return True
                elif isinstance(item, exp.Column) and isinstance(item.this, exp.Star):
                    src = self.source_by_name(select, (item.table or "").lower())
                    if src is not None and self.contains_policied(src):
                        return True
        return False


def _mentions_policied_table(sql: str, policied: set[tuple[str, str]]) -> bool:
    """Textual fallback for SQL sqlglot cannot analyse: does any identifier
    outside strings and comments name a policied table?"""
    import re

    from havn.engine.sql_safety import strip_sql_comments_and_strings

    names = {t for (_s, t) in policied}
    cleaned = strip_sql_comments_and_strings(sql)
    for ident in re.findall(r'"([^"]*)"|([A-Za-z_][A-Za-z0-9_$]*)', cleaned):
        word = (ident[0] or ident[1]).lower()
        if word in names:
            return True
    return False


def rewrite_query_with_masking(
    sql: str,
    user_role: str,
    conn: duckdb.DuckDBPyConnection,
    policies: list[dict] | None = None,
) -> tuple[str, bool, set[str]]:
    """Rewrite ``sql`` so that every table with a masked column is read through its masks.

    Parameters
    ----------
    sql : the original SQL query
    user_role : the requesting user's role (for exemption checks)
    conn : DuckDB connection (for loading policies and the tables' columns)
    policies : the policies to enforce. Defaults to ``_havn.masking_policies``;
        the governance layer passes explicit plus lineage-inherited ones.

    Returns
    -------
    (rewritten_sql, was_rewritten, handled_policy_ids)
        *was_rewritten*: True if a table is read through a mask.
        *handled_policy_ids*: the policies applied in the SQL. Pass these as
        ``skip_policy_ids`` to ``apply_masking`` so they are not double-masked.

    Raises
    ------
    MaskedColumnAccessError
        If the query filters, sorts, or joins on a masked column, or reads
        one in a shape that is refused. That the values stay hidden does not
        rest on these checks (:mod:`havn.engine.governance.source`): they tell
        the person what is wrong where the answer would mean nothing.
    """
    # Load policies and filter by role exemption
    if policies is None:
        policies = load_policies(conn)
    active_policies = [
        p for p in policies if not is_exempt(p, user_role)
    ]
    if not active_policies:
        return sql, False, set()

    lookup = _policy_lookup(active_policies)
    policied = _policied_tables(lookup)

    # Parse
    try:
        parsed = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        parsed = None
    if parsed is None or isinstance(parsed, exp.Command):
        # Post-query masking matches result columns by name, which is only
        # safe when we know the query's shape. EXPLAIN returns a plan, not
        # rows, so it keeps working.
        is_explain = (
            isinstance(parsed, exp.Command)
            and str(parsed.this).strip().upper() == "EXPLAIN"
        )
        if not is_explain and _mentions_policied_table(sql, policied):
            raise MaskedColumnAccessError(
                "This query reads a table with masked columns but could not be "
                "analysed for masking. Rewrite it as a plain SELECT."
            )
        logger.debug("SQLGlot parse failed, falling back to post-query masking")
        return sql, False, set()

    alias_map = _build_alias_map(parsed)
    cte_names = _collect_cte_names(parsed)

    # Deny queries that filter/sort/join on masked columns
    _check_masked_column_access(parsed, alias_map, cte_names, lookup)
    if _references_policied_table(parsed, cte_names, policied):
        _check_whole_row_access(parsed, _Scope(parsed, conn, lookup))

    from havn.engine.governance.catalog import is_cte_reference
    from havn.engine.governance.source import mask_sources

    def policy_of(table: exp.Table) -> dict[str, dict]:
        # Without a schema (the search path decides), any table of that name
        # counts: masking too much is the safe direction.
        schema, name = table.db.lower(), table.name.lower()
        return {c: p for (s, t, c), p in lookup.items() if t == name and (s == schema or not schema)}

    try:
        handled = mask_sources(
            parsed, policy_of,
            lambda table: _table_columns(conn, table.db, table.name, table.catalog),
            _mask_sql, skip=is_cte_reference,
        )
    except ValueError as e:
        raise MaskedColumnAccessError(f"This query reads a table with masked columns in a way masking cannot follow: {e}.") from None
    if not handled:
        return sql, False, set()
    return parsed.sql(dialect="duckdb"), True, handled

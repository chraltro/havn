"""Where a query mentions a column, and which table that column belongs to."""

from __future__ import annotations

from dataclasses import dataclass

from sqlglot import exp

from .lineage import table_fqn
from .refs import parse_sql

# --- Column reference index ---


@dataclass(frozen=True)
class ColumnRef:
    """One mention of a column in a query, with where it is written.

    Lineage answers "which source column feeds this output column"; it says
    nothing about a column a model only filters, joins or groups on. Renaming
    a column has to find those too, and has to know where they are, which is
    what this carries: ``start`` and ``end`` are character offsets into the
    query, so an edit is a splice.
    """

    table: str
    """Resolved ``schema.table``, a CTE name, or "" when it cannot be resolved."""

    column: str
    line: int
    """1-based line the identifier ends on, as sqlglot records it."""

    col: int
    """1-based column of the identifier's last character."""

    start: int
    """Character offset of the identifier's first character."""

    end: int
    """Character offset of the identifier's last character."""

    clause: str
    """select, where, join, group, order, having, qualify or window."""


_CLAUSE_TYPES: tuple[tuple[type[exp.Expression], str], ...] = (
    (exp.Where, "where"),
    (exp.Join, "join"),
    (exp.Group, "group"),
    (exp.Having, "having"),
    (exp.Qualify, "qualify"),
    (exp.Order, "order"),
)


def _clause_of(column: exp.Column) -> str:
    """Which clause a column sits in.

    A window's own PARTITION BY / ORDER BY reports ``window`` rather than
    ``order``: it is the window that owns those columns.
    """
    node: exp.Expression | None = column.parent
    while node is not None and not isinstance(node, exp.Select):
        if isinstance(node, exp.Window):
            return "window"
        node = node.parent

    node = column.parent
    while node is not None:
        if isinstance(node, exp.Select):
            return "select"
        for clause_type, name in _CLAUSE_TYPES:
            if isinstance(node, clause_type):
                return name
        node = node.parent
    return "select"


def _select_sources(parsed: exp.Expression, cte_names: set[str]) -> dict[int, list[str]]:
    """``{id(select): [real tables it reads]}`` for unqualified-column attribution."""
    sources: dict[int, list[str]] = {}
    for table in parsed.find_all(exp.Table):
        select = table.find_ancestor(exp.Select)
        if select is None:
            continue
        name = (table.name or "").lower()
        if not (table.db or "") and name in cte_names:
            continue
        fqn = table_fqn(table)
        if not fqn:
            continue
        bucket = sources.setdefault(id(select), [])
        if fqn not in bucket:
            bucket.append(fqn)
    return sources


def relation_of(column: exp.Column, elsewhere: dict[str, str]) -> str:
    """What the ``p`` in ``p.amount`` stands for where the column is written, or "" without one.

    The same alias may mean one table in one CTE and another in the next, so
    the SELECT the column sits in is asked first, then the ones around it.
    Gives ``schema.table``, a CTE's name or a subquery's alias. An alias that
    none of them has is looked up in ``elsewhere``.
    """
    qualifier = (column.table or "").lower()
    if not qualifier:
        return ""
    select = column.find_ancestor(exp.Select)
    while select is not None:
        first = select.args.get("from_")
        for source in (first, *(select.args.get("joins") or []), *(select.args.get("laterals") or [])):
            read = source.this if isinstance(source, (exp.From, exp.Join)) else source
            if read is None or read.alias_or_name.lower() != qualifier:
                continue
            if isinstance(read, exp.Table):
                return table_fqn(read).lower() or read.name.lower()
            return qualifier
        select = select.find_ancestor(exp.Select)
    return elsewhere.get(qualifier, qualifier)


def relation_aliases(
    parsed: exp.Expression,
) -> tuple[dict[str, str], dict[str, str], set[str]]:
    """Every name ``parsed`` can use for a relation, and what each one means.

    Returns ``(tables, ctes, cte_names)``. ``tables`` maps a table's alias, its
    bare name and its fully qualified name onto ``schema.table``; ``ctes`` maps
    a CTE's name and any alias it is used under onto the CTE's name;
    ``cte_names`` is the set of CTE names, which is what tells a two-part-less
    table reference apart from a CTE reference.

    Every key is lower-cased. A rename walk needs the same mapping the
    reference index builds, so it lives here rather than being rebuilt from a
    second copy of the rules.
    """
    cte_names = {
        (cte.alias or "").lower() for cte in parsed.find_all(exp.CTE) if cte.alias
    }
    cte_names.discard("")

    tables: dict[str, str] = {}
    ctes: dict[str, str] = {}
    for table in parsed.find_all(exp.Table):
        name = (table.name or "").lower()
        alias = (table.alias or "").lower()
        if not (table.db or "") and name in cte_names:
            ctes[name] = name
            if alias:
                ctes[alias] = name
            continue
        fqn = table_fqn(table)
        if not fqn:
            continue
        if alias:
            tables[alias] = fqn
        tables[name] = fqn
        tables[fqn] = fqn
    return tables, ctes, cte_names


def extract_column_references(
    query: str,
    depends_on: list[str] | None = None,
    schema: dict[str, list[tuple[str, str]]] | None = None,
    ast: exp.Expression | None = None,
) -> list[ColumnRef]:
    """Every column mention in ``query``, in source order, with its position.

    This is the walk validation already does over ``exp.Column``, but it keeps
    the positions and the clause instead of throwing them away. Impact
    analysis reads it to notice a downstream model that only filters on a
    column; a rename will need the offsets.

    Positions come from the unqualified AST, so they point into ``query`` as
    written. Qualification is deliberately not run here: it rewrites the tree,
    and the offsets would stop matching the user's text.

    Args:
        query: The SQL to index (config comments should be stripped).
        depends_on: Upstream ``schema.table`` dependencies, used to attribute
            an unqualified column when the query's own scope does not.
        schema: ``{"schema.table": [(column, type), ...]}``, used to attribute
            an unqualified column to the one source that has it.
        ast: Pre-parsed AST for ``query``. Never mutated.

    Returns:
        A ColumnRef per mention, ordered by position in the query.
    """
    parsed = ast if ast is not None else parse_sql(query)
    if parsed is None:
        return []

    alias_map, cte_alias_map, cte_names = relation_aliases(parsed)

    columns_by_table = {
        fqn.lower(): {column.lower() for column, _ in columns}
        for fqn, columns in (schema or {}).items()
    }
    select_sources = _select_sources(parsed, cte_names)
    depends_on = depends_on or []

    references: list[ColumnRef] = []
    for column in parsed.find_all(exp.Column):
        name = (column.name or "").lower()
        if not name or name == "*":
            continue

        if column.table:
            table = relation_of(column, {**alias_map, **cte_alias_map})
        else:
            table = _attribute_unqualified(
                column, name, select_sources, columns_by_table, depends_on
            )

        meta = getattr(column.this, "meta", None) or {}
        references.append(
            ColumnRef(
                table=table,
                column=name,
                line=int(meta.get("line", 0)),
                col=int(meta.get("col", 0)),
                start=int(meta.get("start", 0)),
                end=int(meta.get("end", 0)),
                clause=_clause_of(column),
            )
        )

    references.sort(key=lambda ref: (ref.start, ref.end))
    return references


def _attribute_unqualified(
    column: exp.Column,
    name: str,
    select_sources: dict[int, list[str]],
    columns_by_table: dict[str, set[str]],
    depends_on: list[str],
) -> str:
    """The table an unqualified column belongs to, or "" when it is a guess."""
    select = column.find_ancestor(exp.Select)
    in_scope = select_sources.get(id(select), []) if select is not None else []

    if len(in_scope) == 1:
        return in_scope[0]

    candidates = in_scope or [dep.lower() for dep in depends_on]
    matches = [fqn for fqn in candidates if name in columns_by_table.get(fqn, set())]
    return matches[0] if len(matches) == 1 else ""

"""From a number in a saved table down to the rows it was added up from.

The rows behind a number are read by a query of the answer's own. Where that query reads a table that is itself a sum,
such as sales per product group and month, it finds one row with the number on it, and the number would be its own
proof. :func:`rows` follows the number down through the project's models to the sum it comes from, and gives a query
for what was added up: order lines, or postings with a voucher number.

What comes out is only ever used when it adds up to the number (:mod:`.behind`).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from havn.engine.wizard import warehouse

logger = logging.getLogger("havn.wizard.below")

#: How far down is looked, and how many columns a row is told by.
_STEPS, _COLUMNS = 8, 9
#: What tells one row from another for a person, in the order it is read.
_TOLD_BY = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"(^|_)(order|invoice|voucher|document|ordre|faktura|bilag)s?_?(number|no|nr|nummer)$", r"(date|dato|_day)$|^day$",
    r"^(account|konto)_?(number|nr|nummer)$|^account$", r"(customer|supplier|vendor|kunde|leverandor)\w*_?(name|navn)$|^(customer|kunde)$", r"^(product|produkt|item|vare)(_?(name|navn))?$",
    r"(description|text|tekst|beskrivelse)$", r"^(quantity|antall|qty)$", r"(group|gruppe|category|kategori)$"))
_NOT_THESE = re.compile(r"(loaded|synced|updated|created|due|paid)_?(at|date|on)?$|_loaded_at$|^_", re.IGNORECASE)


class _Saved(Exception):
    """The number is added up further down, in a way that cannot be followed to its rows."""


class _Search:
    def __init__(self, queries: dict[str, str], schema: dict[str, dict[str, dict[str, str]]]) -> None:
        self.queries, self.schema = queries, schema

    # -- reading a query ----------------------------------------------------

    def _tree(self, sql: Any):
        """The query with every column under the name of its table, and nothing left to guess."""
        import sqlglot
        from sqlglot import exp
        from sqlglot.optimizer.qualify import qualify

        tree = sqlglot.parse_one(sql.strip().rstrip(";"), read="duckdb") if isinstance(sql, str) else sql.copy()
        if not isinstance(tree, exp.Select):
            return None
        return qualify(tree, dialect="duckdb", schema=self.schema, validate_qualify_columns=False, identify=True)

    def _sources(self, tree) -> dict[str, Any]:
        """``{alias: relation name, or the query it stands for}``."""
        from sqlglot import exp

        held = tree.args.get("with_") or tree.args.get("with")
        ctes = {c.alias.lower(): c.this for c in (held.expressions if held else [])}
        out: dict[str, Any] = {}
        start = tree.args.get("from_") or tree.args.get("from")
        for item in [start.this if start else None, *(j.this for j in tree.args.get("joins") or [])]:
            if isinstance(item, exp.Table):
                name = item.name.lower()
                if not item.db and name in ctes:
                    inner = ctes[name].copy()
                    if held:
                        # Those before it are what it may read from.
                        before = list(ctes)[: list(ctes).index(name)]
                        if before:
                            inner.set("with_" if "with_" in inner.arg_types else "with", exp.With(expressions=[c.copy() for c in held.expressions if c.alias.lower() in before]))
                    out[item.alias_or_name.lower()] = inner
                else:
                    out[item.alias_or_name.lower()] = f"{item.db}.{item.name}".lower()
            elif isinstance(item, exp.Subquery):
                out[item.alias_or_name.lower()] = item.this
        return out

    def told(self, own):
        """``own`` with what tells its rows apart, where the tables it reads have the number of an order or a voucher and it shows none."""
        from sqlglot import exp

        from havn.engine.wizard.behind import NUMBERED

        tree = self._tree(own)
        if tree is None or tree.args.get("group") or tree.args.get("distinct") or any(_sums(e) for e in tree.expressions):
            return None
        shown = {e.alias_or_name.lower() for e in tree.expressions}
        more = [(alias, name) for alias, name in self._told_by(self._sources(tree)) if name not in shown]
        if not any(NUMBERED.search(name) for _, name in more):
            return None
        tree.set("expressions", [*(exp.alias_(exp.column(name, alias, quoted=True), name, quoted=True) for alias, name in more), *tree.expressions])
        return tree

    # -- following the number -----------------------------------------------

    def down(self, source: Any, measure: str, chosen, steps: int = _STEPS):
        """A query for the rows ``measure`` of ``source`` is added up from, or None where it is not added up below.

        ``chosen`` is a query for the rows of ``source`` it is about, or None for all of them.
        """
        from sqlglot import exp

        sql = self.queries.get(source) if isinstance(source, str) else source
        if sql is None or (isinstance(source, str) and source.split(".")[0] in ("landing", "bronze")):
            return None
        tree = self._tree(sql) if steps else None
        if tree is None:
            return None
        said = {p.alias_or_name.lower(): (p.this if isinstance(p, exp.Alias) else p) for p in tree.expressions}
        number = said.get(measure.lower())
        if number is None:
            return None
        sources = self._sources(tree)
        if tree.args.get("group") or (_sums(number) and not number.find(exp.Window)):
            keys = {name: e for name, e in said.items() if not _sums(e)}
            return self._opened(tree, sources, self._added(number), keys, chosen, measure, steps)
        plain = _bare(number)
        if not isinstance(plain, exp.Column):
            # Worked out from several numbers. It is saved if one of them is.
            if any(self._is_sum(sources.get(c.table.lower()), c.name, steps - 1) for c in _amounts(number)):
                raise _Saved
            return None
        under = sources.get(plain.table.lower())
        return None if under is None else self.down(under, plain.name, self._rows_of(tree, plain.table, said, chosen), steps - 1)

    def _is_sum(self, source: Any, column: str, steps: int) -> bool:
        try:
            return source is not None and self.down(source, column, None, steps) is not None
        except _Saved:
            return True

    def _added(self, number):
        """What is added up in ``number``: sums, and sums with a sign or taken from each other."""
        from sqlglot import exp

        kept = (exp.Sum, exp.Add, exp.Sub, exp.Neg, exp.Paren, exp.Cast, exp.TryCast, exp.Coalesce, exp.Round, exp.Literal, exp.DataType, exp.DataTypeParam, exp.Filter)

        def one(node):
            if isinstance(node, exp.Filter):
                if not isinstance(node.this, exp.Sum):
                    raise _Saved
                return exp.Case(ifs=[exp.If(this=node.expression.this.copy(), true=_nought(node.this.this.copy()))], default=exp.Literal.number(0))
            if isinstance(node, exp.Sum):
                if isinstance(node.this, exp.Distinct):
                    raise _Saved
                return _nought(node.this.copy())
            if not isinstance(node, kept) or isinstance(node, exp.Literal):
                raise _Saved
            if isinstance(node, (exp.Cast, exp.TryCast, exp.Coalesce, exp.Round)):
                # Rounded or named another type once it is added up, which its parts are not.
                return one(node.this)
            out = node.copy()
            for arg in ("this", "expression"):
                if node.args.get(arg) is not None:
                    out.set(arg, one(node.args[arg]))
            return out

        return one(number)

    def _rows_of(self, tree, alias: str, said: dict, chosen):
        """The rows of one of the tables of ``tree`` that end up in the ones that were chosen."""
        from sqlglot import exp

        return self._narrowed(tree, said, chosen, [exp.Column(this=exp.Star(), table=exp.to_identifier(alias, quoted=True))])

    def _narrowed(self, tree, keys: dict, chosen, columns: list):
        """``tree`` without its sums, with ``columns`` alone, for the rows whose ``keys`` were chosen."""
        from sqlglot import exp

        out = tree.copy()
        for arg in ("group", "having", "order", "limit", "distinct", "qualify"):
            out.set(arg, None)
        out.set("expressions", columns)
        if chosen is not None and keys:
            same = [exp.NullSafeEQ(this=exp.column(name, "chosen", quoted=True), expression=exp.paren(e.copy())) for name, e in keys.items() if not e.find(exp.Window)]
            found = exp.select(exp.Literal.number(1)).from_(chosen.copy().subquery("chosen")).where(exp.and_(*same) if same else exp.true())
            out = out.where(exp.Exists(this=found))
        return out

    def _opened(self, tree, sources: dict, added, keys: dict, chosen, measure: str, steps: int):
        from sqlglot import exp

        inner = _bare(added)
        if isinstance(inner, exp.Column) and (under := sources.get(inner.table.lower())) is not None:
            deeper = self.down(under, inner.name, self._narrowed(tree, keys, chosen, [exp.Column(this=exp.Star(), table=exp.to_identifier(inner.table, quoted=True))]), steps - 1)
            if deeper is not None:
                return deeper
        told = self._told_by(sources)
        if not told:
            raise _Saved
        columns = [exp.alias_(exp.column(name, alias, quoted=True), name, quoted=True) for alias, name in told if name != measure.lower()]
        return self._narrowed(tree, keys, chosen, [*columns, exp.alias_(added.copy(), measure, quoted=True)])

    def _told_by(self, sources: dict) -> list[tuple[str, str]]:
        """``(alias, column)`` of what tells one row from another, each word once."""
        out: dict[str, str] = {}
        held = []
        for alias, source in sources.items():
            if isinstance(source, str):
                schema, _, table = source.partition(".")
                held += [(alias, c) for c in self.schema.get(schema, {}).get(table, {})]
            else:
                tree = self._tree(source)
                held += [(alias, p.alias_or_name.lower()) for p in tree.expressions] if tree is not None else []
        for pattern in _TOLD_BY:
            for alias, name in held:
                if pattern.search(name) and not _NOT_THESE.search(name) and name not in out and len(out) < _COLUMNS:
                    out[name] = alias
        return [(alias, name) for name, alias in out.items()]


def _sums(node) -> bool:
    """Whether ``node`` adds rows up itself, and not in a query of its own within it."""
    from sqlglot import exp

    return any(isinstance(n, exp.AggFunc) for n in node.walk(prune=lambda n: isinstance(n, (exp.Subquery, exp.Select))))


def _amounts(node) -> list:
    """The columns ``node`` is worked out from, without those that only decide whether a row counts."""
    from sqlglot import exp

    if isinstance(node, exp.Column):
        return [node]
    if isinstance(node, exp.If):
        return [c for part in (node.args.get("true"), node.args.get("false")) if part is not None for c in _amounts(part)]
    return [c for part in node.iter_expressions() for c in _amounts(part)]


def _bare(node):
    """``node`` without what only names its type or puts 0 where there is nothing."""
    from sqlglot import exp

    while isinstance(node, (exp.Paren, exp.Cast, exp.TryCast, exp.Coalesce, exp.Round)):
        node = node.this
    return node


def _nought(node):
    from sqlglot import exp

    return node if isinstance(node, exp.Literal) else exp.func("COALESCE", node, exp.Literal.number(0))


def _schema(conn) -> dict[str, dict[str, dict[str, str]]]:
    out: dict[str, dict[str, dict[str, str]]] = {}
    for schema, table, column, kind in warehouse.every_column(conn):
        out.setdefault(schema.lower(), {}).setdefault(table.lower(), {})[column.lower()] = kind
    return out


def rows(conn, project_dir: Path, drill: dict, schema: Callable[[Any], dict] = _schema) -> tuple[str | None, bool]:
    """``(sql, saved)``: a query for the rows the number is added up from, and whether the drill's own only reads a sum.

    ``(None, False)`` where the drill's own query has the rows already, and ``(None, True)`` where they are not to be
    found from the calculation.
    """
    from havn.engine.wizard.as_it_stood import _parsed, _queries
    from havn.engine.wizard.behind import NUMBERED

    if drill.get("aggregate") not in ("sum", "ratio") or not drill.get("measure_column") or not drill.get("sql"):
        return None, False
    try:
        own = _parsed(str(drill["sql"]))
        if any(NUMBERED.search(name) for name in own.named_selects):
            # An order or a voucher on every row: there is nothing below them.
            return None, False
        search = _Search(_queries(Path(project_dir)), schema(conn))
        found = search.down(own, str(drill["measure_column"]), None)
        if found is None:
            better = search.told(own)
            return (better.sql(dialect="duckdb") if better is not None else None), False
    except _Saved:
        return None, True
    except Exception as e:  # noqa: BLE001 - the rows of the answer's own query are still there
        logger.info("The rows under a saved table could not be found: %s", type(e).__name__, exc_info=True)
        return None, False
    if found is None:
        return None, False
    return (found.sql(dialect="duckdb"), True) if drill["aggregate"] == "sum" else (None, True)

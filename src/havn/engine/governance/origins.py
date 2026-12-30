"""What the columns of a query are made of, and what its rows were chosen by.

:mod:`havn.engine.governance.lineage` answers which source columns feed an
output column. Whoever decides whether a result may leave the machine needs
three things more, and an answer that errs on the side of "cannot tell":

* whether an output column still *is* the source value (a name, trimmed or
  picked with ``ANY_VALUE``) or something worked out from it (a ``CASE`` on
  the name),
* which columns decided which rows are there: ``COUNT(*)`` is made of no
  column at all, yet ``COUNT(*) ... WHERE name = 'Kari'`` says whether Kari is
  in the table,
* whether every part of the query was understood. A function that reads
  something of its own, a pivot, a star that cannot be expanded: ``known`` is
  False then, and the caller treats the result as made of anything.

Names only: nothing here reads a row.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from sqlglot import exp

from .trace import Origin, Source, Tracer, function_name, joins_of, resolve

logger = logging.getLogger("havn.governance")

#: Functions in FROM that make rows out of their arguments and nothing else.
_ROW_MAKERS = frozenset({"range", "generate_series", "unnest"})
#: Built-in functions whose result does not come from their arguments.
OUTSIDE = frozenset({
    "getvariable", "current_setting", "getenv", "current_query", "currval", "nextval", "query", "query_table",
    "txid_current", "stats", "getmacro", "write_log", "parse_duckdb_log_message",
})


@dataclass
class Origins:
    """Lineage of one query: its outputs in order, what its rows were chosen by, and what it reads."""

    outputs: list[tuple[str, Origin]] = field(default_factory=list)
    conditions: frozenset[Source] = frozenset()
    #: The two sides of every "these columns must be equal".
    equal: list[tuple[frozenset[Source], frozenset[Source]]] = field(default_factory=list)
    reads: frozenset[str] = frozenset()
    known: bool = True


_NOT_KNOWN = Origins(known=False)


def trace(tree: exp.Expression, columns: dict[str, list[str]], is_plain_function: Callable[[str], bool]) -> Origins:
    """Follow ``tree``, whose tables are schema-qualified (``CatalogInfo.canonicalize``).

    ``columns`` is ``{"schema.table": [column, ...]}``. ``is_plain_function``
    says whether a function sqlglot does not know works on its arguments only.
    """

    def plain(node: exp.Func) -> bool:
        name = function_name(node)
        if name in OUTSIDE:
            return False
        return is_plain_function(name) if isinstance(node, (exp.Anonymous, exp.AnonymousAggFunc)) else True

    if names_own_type(tree):
        return _NOT_KNOWN
    found = resolve(tree, columns)
    if found is None:
        return _NOT_KNOWN
    try:
        return OriginTracer(found[0], columns, plain).run(found[1])
    except Exception as e:  # noqa: BLE001 - not followed is an answer here
        logger.debug("Could not follow a query: %s", e)
        return _NOT_KNOWN


def names_own_type(tree: exp.Expression) -> bool:
    """Whether ``tree`` names a type somebody made here.

    It can be a list of values: ``enum_range(NULL::landing.mood)`` needs no table.
    """
    return any(t.this == exp.DataType.Type.USERDEFINED for t in tree.find_all(exp.DataType))


class OriginTracer(Tracer):
    def run(self, tree: exp.Expression) -> Origins:
        reads: set[str] = set()
        known = True
        for table in tree.find_all(exp.Table):
            if isinstance(table.this, exp.Identifier):
                if table.catalog:
                    known = False
                elif table.db:
                    reads.add(f"{table.db}.{table.name}".lower())
            elif function_name(table.this) not in _ROW_MAKERS:
                known = False
        if any(str(j.args.get("method") or "").upper() == "NATURAL" for j in tree.find_all(exp.Join)):
            known = False
        # How many rows unnest() makes of one says something about what it was given.
        chosen = set((rows := self.row_making()).sources)
        known = known and rows.known
        self.equal: list[tuple[frozenset[Source], frozenset[Source]]] = []
        for scope in self.root.traverse():
            for origin in self.conditions(scope):
                known = known and origin.known
                chosen |= origin.sources
        outputs = list(zip(self.names(self.root.expression), self.outputs(self.root)))
        return Origins(outputs=outputs, conditions=frozenset(chosen), equal=self.equal, reads=frozenset(reads), known=known)

    # -- what the rows were chosen by ----------------------------------------

    def conditions(self, scope: Any) -> Iterable[Origin]:
        """What decided which rows ``scope`` has, as far as it says something about a value.

        A value that must be there, and grouping or sorting by a column as it
        is say nothing that the output does not. Two columns that must be
        equal go to ``self.equal``: a join of two hidden names is not a
        question about the name, one of a hidden and a visible column is.
        """
        node = scope.expression
        if isinstance(node, (exp.Except, exp.Intersect)):
            for side in scope.union_scopes:
                yield from (self.output(side, i) for i in range(len(side.expression.selects)))
        if not isinstance(node, exp.Select):
            return
        tests = [node.args[k].this for k in ("where", "having", "qualify") if node.args.get(k)]
        for join in joins_of(node):
            if join.args.get("on"):
                tests.append(join.args["on"])
            if join.args.get("using"):  # qualify turns it into ON when it knows both sides
                yield Origin(known=False)
        for test in tests:
            for one in (test.flatten() if isinstance(test, exp.And) else [test]):
                self.note_equal(scope, one)
                if not self.says_nothing(scope, one):
                    yield self.expression(scope, one)
        by: list[exp.Expression] = []
        if group := node.args.get("group"):
            by += list(group.find_all(exp.Column)) if sets(group) else list(group.expressions)
        if order := node.args.get("order"):
            by += [o.this for o in order.expressions]
        if (distinct := node.args.get("distinct")) and distinct.args.get("on"):
            on = distinct.args["on"]
            by += list(on.expressions) or [on]
        for key in ("limit", "offset"):
            if node.args.get(key):
                by.append(node.args[key])
        for one in by:
            if not self.keeps(scope, one):
                yield self.expression(scope, one)

    def note_equal(self, scope: Any, test: exp.Expression) -> None:
        test = test.unnest()
        other = test.args.get("query") if isinstance(test, exp.In) else test.expression if isinstance(test, exp.EQ) else None
        if other is not None:
            self.equal.append((self.expression(scope, test.this).sources, self.expression(scope, other).sources))

    def says_nothing(self, scope: Any, test: exp.Expression) -> bool:
        test = test.unnest()
        if isinstance(test, exp.Not):
            test = test.this.unnest()
            return isinstance(test, exp.Is) and isinstance(test.expression, exp.Null) and self.keeps(scope, test.this)
        if isinstance(test, exp.Is):
            return isinstance(test.expression, exp.Null) and self.keeps(scope, test.this)
        if isinstance(test, exp.EQ):
            return all(self.keeps(scope, s) and not self.expression(scope, s).constant for s in (test.this, test.expression))
        return False


def sets(group: exp.Group) -> bool:
    return any(group.args.get(k) for k in ("cube", "rollup", "grouping_sets", "totals"))


def calls(sql: str, name: str) -> bool:
    """Whether ``sql`` calls ``name``, however it is written."""
    return bool(re.search(rf'(?<!\w)"?{re.escape(name)}"?\s*\(', sql, re.IGNORECASE))


def reaches_outside(tree: exp.Expression, own: Iterable[str] = ()) -> bool:
    """Whether ``tree`` reads something that is not a table of this database: a setting, a file, another database.

    ``own`` names the functions somebody defined here, which may stand in FROM.
    """
    allowed = _ROW_MAKERS | {f.lower() for f in own}
    for table in tree.find_all(exp.Table):
        if table.catalog or (not isinstance(table.this, exp.Identifier) and function_name(table.this) not in allowed):
            return True
    return any(function_name(f) in OUTSIDE for f in tree.find_all(exp.Func))

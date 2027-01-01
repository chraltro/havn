"""What each output column of a query is made of, erring on "cannot tell".

Masking follows a column into the tables built from it
(:mod:`havn.engine.governance.lineage`) and the AI gate decides on it whether
a result may leave the machine (:mod:`havn.engine.governance.origins`). Both
are only as good as the list of columns this module gives them, so it says
which part of a query it understood, and leaves nothing out in silence:

* DuckDB lets a function be called on a column (``email.lower()``,
  ``c.email.trim().upper()``), which sqlglot reads as a path of names. These
  are put in the ordinary form first (:func:`spell_out`).
* The names DuckDB's own parser finds must all be columns here
  (:func:`fully_read`).
* The name of a table standing for its whole row (``to_json(c)``) is made of
  every column of it. A name that cannot be placed makes the output unknown.

Names only: nothing here reads a row.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from sqlglot import exp
from sqlglot.optimizer import build_scope, qualify
from sqlglot.optimizer.scope import walk_in_scope

from havn.engine.sql_analysis import mapping_schema
from havn.engine.sql_safety import parse_tree

logger = logging.getLogger("havn.governance")

Source = tuple[str, str]  # ("schema.table", "column"), lowercased

#: Schemas DuckDB keeps its own functions in.
_FUNCTION_SCHEMAS = frozenset({"main", "system", "pg_catalog"})
#: What leaves a value a value: the result is one of the inputs, or the inputs put together.
_KEEPS_ONE = (exp.Cast, exp.TryCast, exp.Paren, exp.Alias, exp.Trim, exp.Lower, exp.Upper, exp.Max, exp.Min, exp.AnyValue,
              exp.First, exp.Last, exp.ArgMax, exp.ArgMin, exp.IgnoreNulls, exp.RespectNulls)
_KEEPS_SOME = (exp.Coalesce, exp.Concat, exp.ConcatWs, exp.DPipe)
#: What holds a value as it is, so that a mask made for the value fits: see :meth:`Tracer.value`.
_HOLDS_IT = (exp.Cast, exp.Paren, exp.Alias, exp.Trim, exp.Lower, exp.Upper, exp.Max, exp.Min, exp.AnyValue, exp.First, exp.Last,
             exp.ArgMax, exp.ArgMin, exp.Avg, exp.Median, exp.Quantile, exp.PercentileCont, exp.PercentileDisc, exp.Window,
             exp.FirstValue, exp.LastValue, exp.IgnoreNulls, exp.RespectNulls)
#: What makes several rows out of one, by the size or the length of what it is given.
_ROW_MAKING = (exp.Explode, exp.Unnest, exp.GenerateSeries)
_ROW_MAKING_NAMES = frozenset({"unnest", "range", "generate_series", "generate_subscripts", "json_each", "json_tree",
                               "repeat", "repeat_row", "regexp_split_to_table"})


@dataclass(frozen=True)
class Origin:
    """What one expression is made of."""

    sources: frozenset[Source] = frozenset()
    #: False when a part of it could not be followed.
    known: bool = True
    #: Whether it holds the source value itself, so that it can stand as a label.
    keeps: bool = False
    #: Whether a constant written in the query is part of it.
    constant: bool = False


UNKNOWN = Origin(known=False)


# ---------------------------------------------------------------------------
# One spelling
# ---------------------------------------------------------------------------


def spell_out(tree: exp.Expression) -> exp.Expression:
    """``name.trim()`` as ``trim(name)``, and every other call written after what it works on.

    Changes ``tree``, and returns it. What is left of a path that does not end
    in a call is a column, or a field of one, as sqlglot has it elsewhere.
    """
    for dot in list(tree.find_all(exp.Dot)):
        if isinstance(dot.parent, exp.Dot) and dot.arg_key == "this":
            continue
        new = _operand(dot)
        if dot is tree:
            tree = new
        elif new is not dot:
            dot.replace(new)
    return tree


def _operand(node: exp.Expression) -> exp.Expression:
    """``node`` with columns where sqlglot has bare names: it turns every column before a call into one."""
    if isinstance(node, exp.Identifier):
        return node if _is_parameter(node) else exp.Column(this=node.copy())
    if not isinstance(node, exp.Dot):
        for name in list(node.find_all(exp.Identifier)):
            if not _names_something(name) and not _is_parameter(name):
                name.replace(exp.Column(this=name.copy()))
        for inner in list(node.find_all(exp.Dot)):
            if not (isinstance(inner.parent, exp.Dot) and inner.arg_key == "this"):
                inner.replace(_operand(inner))
        return node
    left, right = node.this, node.expression
    if isinstance(right, exp.Func):
        if isinstance(left, exp.Identifier) and left.name.lower() in _FUNCTION_SCHEMAS:
            return right.copy()
        given = [a for v in right.args.values() for a in (v if isinstance(v, list) else [v]) if isinstance(a, exp.Expression)]
        if isinstance(right, exp.Anonymous):
            given = right.expressions
        name = str(right.name if isinstance(right, exp.Anonymous) else right.sql_name())
        return _call(name, [_operand(left), *(_operand(a) for a in given)])
    path = _path(node)
    if path is None or len(path) > 4:
        return exp.Dot(this=_operand(left), expression=right.copy())
    if _is_parameter(path[0]):
        return node
    parts = dict(zip(("this", "table", "db", "catalog"), (p.copy() for p in reversed(path))))
    return exp.Column(**parts)


def _call(name: str, args: list[exp.Expression]) -> exp.Expression:
    args = [a.copy() for a in args]
    try:
        return exp.func(name, *args, dialect="duckdb")
    except Exception:  # noqa: BLE001 - a form sqlglot has no class for
        return exp.Anonymous(this=name, expressions=args)


def _path(node: exp.Expression) -> list[exp.Identifier] | None:
    """The names of ``a.b.c``, or None when something else is in it."""
    if isinstance(node, exp.Identifier):
        return [node]
    if isinstance(node, exp.Dot) and isinstance(node.expression, exp.Identifier):
        before = _path(node.this)
        return None if before is None else [*before, node.expression]
    return None


def _is_parameter(name: exp.Identifier) -> bool:
    """Whether ``name`` is the parameter of a lambda, or a use of it."""
    node = name.parent
    while node is not None:
        if isinstance(node, exp.Lambda) and any(name.name.lower() == p.name.lower() for p in node.expressions):
            return True
        node = node.parent
    return False


#: Where a bare name is the name of something, and not a value: (what holds it, as what). None is any part of it.
_NAMES: dict[type, set[str] | None] = {
    exp.Column: None, exp.Table: None, exp.TableAlias: None, exp.CTE: {"alias"}, exp.Alias: {"alias"}, exp.Aliases: {"expressions"},
    exp.PropertyEQ: {"this"}, exp.Join: {"using"}, exp.Window: {"alias", "this"}, exp.WindowSpec: None, exp.Subquery: {"alias"},
    exp.Anonymous: {"this"}, exp.AnonymousAggFunc: {"this"}, exp.DataType: None, exp.Cast: {"to"}, exp.Dot: {"expression"},
    exp.Collate: {"expression"}, exp.ColumnDef: {"this"}, exp.PivotAlias: {"alias"}, exp.Schema: {"expressions"},
    exp.Lambda: {"expressions"}, exp.Kwarg: {"this"}, exp.PivotAny: None,
}


def _names_something(name: exp.Identifier) -> bool:
    parts = _NAMES.get(type(name.parent), set())
    return parts is None or name.arg_key in parts


#: What DuckDB reads as a column when there is one of that name, and otherwise as the time it is.
#: An older sqlglot has no word of its own for some of them, and they are then columns to it as well.
CLOCK = {name: getattr(exp, kind) for name, kind in (
    ("current_date", "CurrentDate"), ("current_timestamp", "CurrentTimestamp"), ("current_time", "CurrentTime"),
    ("localtime", "Localtime"), ("localtimestamp", "Localtimestamp")) if hasattr(exp, kind)}


def column_names(tree: exp.Expression, columns: dict[str, list[str]]) -> set[str] | None:
    """The names of the columns in the tables ``tree`` reads. None when those of one of them are not known.

    ``columns`` is ``{"schema.table": [column, ...]}``.
    """
    own = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    known: dict[str, set[str]] = {}
    for key, names in columns.items():
        for name in (key.lower(), key.lower().rpartition(".")[2]):
            known.setdefault(name, set()).update(str(c).lower() for c in names)
    found: set[str] = set()
    for table in tree.find_all(exp.Table):
        name = f"{table.db}.{table.name}".lower() if table.db else table.name.lower()
        if name in own:
            continue
        if not isinstance(table.this, exp.Identifier) or not known.get(name):
            return None
        found |= known[name]
    return found


def _told_by_the_clock(tree: exp.Expression, columns: set[str]) -> Counter:
    """How often ``tree`` asks for the time under a name that nothing it reads, and nothing in it, is called."""
    named = columns | {i.name.lower() for i in tree.find_all(exp.Identifier)}
    return Counter({name: sum(1 for _ in tree.find_all(kind)) for name, kind in CLOCK.items() if name not in named})


def _names_in(found: Any) -> Counter:
    """The names DuckDB's parser takes for columns, from the tree it writes out."""
    theirs: dict[tuple, str] = {}
    stack: list = [found]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
            if isinstance(node.get("column_names"), list):
                name = str(node["column_names"][-1])
            elif isinstance(node.get("function_name"), str) and node.get("schema"):
                # name.trim() is the function trim in the schema name, until it is bound.
                name = "" if str(node["schema"]).lower() in _FUNCTION_SCHEMAS else str(node["schema"])
            else:
                continue
            # A CASE on a column repeats it for every branch, from one place in the text.
            theirs[(node.get("query_location"), name.lower())] = name.lower()
    return Counter(n for n in theirs.values() if n)


def fully_read(sql: str, tree: exp.Expression, columns: set[str] | None = None) -> bool:
    """Whether every column DuckDB's parser finds in ``sql`` is one in ``tree``, which :func:`spell_out` has been over.

    ``columns`` are the names of the columns there are in what it reads (:func:`column_names`). Without them nobody
    can tell whether ``CURRENT_DATE`` is the day or a column of that name.

    True as well when DuckDB does not write its tree out (a statement other
    than SELECT): there is nothing to compare with then.
    """
    try:
        found = parse_tree(sql)
    except RecursionError:
        return False
    if found is None:
        return True
    ours = Counter(c.name.lower() for c in tree.find_all(exp.Column))
    ours.update(i.name.lower() for i in tree.find_all(exp.Identifier) if isinstance(i.parent, (exp.Dot, exp.Lambda)) or _is_parameter(i))
    missing = _names_in(found) - ours
    # "elem" is what DuckDB calls the item of a list comprehension with an IF.
    missing.pop("elem", None)
    if columns is not None:
        missing -= _told_by_the_clock(tree, columns)
    if missing:
        logger.debug("DuckDB reads names that were not followed: %s", ", ".join(missing))
    return not missing


# ---------------------------------------------------------------------------
# Tracing
# ---------------------------------------------------------------------------


def resolve(tree: exp.Expression, columns: dict[str, list[str]], reads: Iterable[str] = ()) -> tuple[Any, exp.Expression] | None:
    """The scopes of ``tree`` with every column qualified, and the qualified tree. None when it cannot be done.

    ``columns`` is ``{"schema.table": [column, ...]}``.
    """
    if not isinstance(tree, exp.Query) or tree.find(exp.Pivot, exp.Columns, exp.Command, exp.Summarize):
        return None
    tree = spell_out(tree.copy())
    _bind_comprehensions(tree)
    try:
        qualified = qualify.qualify(
            tree, dialect="duckdb", schema=mapping_schema(tree, list(reads), columns, None), infer_schema=True,
            validate_qualify_columns=False, quote_identifiers=False, identify=False)
        _line_up(qualified)
        _own_names(qualified)
        root = build_scope(qualified)
    except Exception as e:  # noqa: BLE001 - not followed is an answer here
        logger.debug("Could not qualify a query: %s", e)
        return None
    if root is None or not isinstance(root.expression, exp.Query):
        return None
    return root, qualified


def _bind_comprehensions(tree: exp.Expression) -> None:
    """The variable of ``[f(x) for x in list]`` as a lambda's: it is what the list is made of."""
    for each in tree.find_all(exp.Comprehension):
        names = {i.name.lower() for i in each.expression.find_all(exp.Identifier)}
        if isinstance(each.args.get("position"), exp.Expression):
            names |= {i.name.lower() for i in each.args["position"].find_all(exp.Identifier)}
        variable = exp.Lambda(this=exp.null(), expressions=[exp.to_identifier(n) for n in sorted(names)])
        for part in (each.this, each.args.get("condition")):
            if part is None:
                continue
            for column in [c for c in part.find_all(exp.Column) if (c.parts[0].name.lower() in names)]:
                inside = exp.Lambda(this=column.parts[0].copy(), expressions=[e.copy() for e in variable.expressions])
                column.replace(inside)
        each.set("expression", variable)
        each.set("position", None)


def _line_up(tree: exp.Expression) -> None:
    """Put the columns of every ``UNION BY NAME`` in the same order in both branches: outputs are followed by position."""
    for both in reversed(list(tree.find_all(exp.SetOperation))):
        if not both.args.get("by_name"):
            continue
        left, right = ([s.alias_or_name.lower() for s in side.selects] for side in (both.this, both.expression))
        if len(set(left)) != len(left) or len(set(right)) != len(right) or "*" in left + right or "" in left + right:
            raise ValueError("a UNION BY NAME whose columns are not known")
        order = left + [n for n in right if n not in left]
        for side, names in ((both.this, left), (both.expression, right)):
            _reorder(side, [names.index(n) if n in names else None for n in order], order)
        both.set("by_name", False)


def _own_names(tree: exp.Expression) -> None:
    """``h.salary`` inside ``LATERAL (... h ...) AS t`` as it was: sqlglot makes ``t.h.salary`` of it, and ``t`` is not there yet."""
    for lateral in tree.find_all(exp.Lateral):
        for dot in list(lateral.this.find_all(exp.Dot)):
            column = dot.this
            if isinstance(column, exp.Column) and column.table == lateral.alias and isinstance(dot.expression, exp.Identifier):
                dot.replace(exp.Column(this=dot.expression.copy(), table=column.this.copy()))


def joins_of(select: exp.Expression) -> list[exp.Join]:
    """The joins of a query, also those in brackets: ``FROM (a JOIN b ON ...)``."""
    return [part for part in walk_in_scope(select) if isinstance(part, exp.Join)]


def _reorder(query: exp.Expression, places: list[int | None], names: list[str]) -> None:
    query = query.unnest() if isinstance(query, exp.Subquery) else query
    if isinstance(query, exp.SetOperation):
        _reorder(query.this, places, names)
        _reorder(query.expression, places, names)
        return
    given = list(query.expressions)
    query.set("expressions", [exp.alias_(exp.null(), n) if p is None else given[p] for p, n in zip(places, names)])


class Tracer:
    """Follows the outputs of a query's scopes down to columns of tables."""

    def __init__(self, root: Any, columns: dict[str, list[str]], is_plain_function: Callable[[exp.Func], bool]) -> None:
        self.root = root
        self.columns = {k: {c.lower() for c in v} for k, v in columns.items()}
        #: Whether a function works on its arguments only.
        self.is_plain_function = is_plain_function
        self.active: set[tuple[int, int]] = set()
        self.memo: dict[tuple[int, int], Origin] = {}
        self.values: dict[tuple[int, int], tuple[frozenset[Source], frozenset[str]] | None] = {}
        #: What the columns of a recursive query are known to be made of so far.
        self.guess: dict[tuple[int, int], Origin] = {}
        self.guessed = False
        # What a recursive query calls by its own name is the whole of it. sqlglot has the first branch there.
        self.whole = {id(s.expression.this): s for s in root.traverse()
                      if isinstance(s.expression, exp.SetOperation) and isinstance(s.expression.parent, exp.CTE)}

    @staticmethod
    def names(query: exp.Expression) -> list[str]:
        return [(s.alias_or_name or f"_col_{i}").lower() for i, s in enumerate(query.selects)]

    def output(self, scope: Any, index: int) -> Origin:
        """Output column ``index`` of a scope."""
        key = (id(scope), index)
        if key in self.memo:
            return self.memo[key]
        if key in self.active:
            # A recursive query reads itself: what is known of the column so far, until nothing is added any more.
            self.guessed = True
            return self.guess.get(key, Origin(keeps=True))
        if self.active:
            return self._compute(scope, index, key)
        while True:
            before, kept, self.guessed = dict(self.guess), dict(self.memo), False
            found = self._compute(scope, index, key)
            if not self.guessed or self.guess == before:
                return found
            self.memo = kept

    def _compute(self, scope: Any, index: int, key: tuple[int, int]) -> Origin:
        self.active.add(key)
        try:
            if isinstance(scope.expression, exp.SetOperation):
                found = _together([self.output(s, index) for s in scope.union_scopes], keeps=all)
                if len(scope.union_scopes) < 2:
                    found = UNKNOWN
            else:
                selects = scope.expression.selects
                found = self.expression(scope, selects[index]) if index < len(selects) else UNKNOWN
        finally:
            self.active.discard(key)
        self.guess[key] = self.memo[key] = found
        return found

    def outputs(self, scope: Any) -> list[Origin]:
        return [self.output(scope, i) for i in range(len(scope.expression.selects))]

    def _source(self, scope: Any, name: str) -> tuple[Any, Any]:
        """The scope and what stands under ``name`` in FROM there, or in a query around it."""
        while scope is not None:
            if name in scope.sources:
                source = scope.sources[name]
                return scope, source if isinstance(source, exp.Table) else self.whole.get(id(source.expression), source)
            scope = scope.parent if scope.can_be_correlated else None
        return None, None

    def column(self, scope: Any, column: exp.Column) -> Origin:
        name = column.name.lower()
        if not column.table:
            if isinstance(scope.expression, exp.Select) and column.find_ancestor(exp.Order, exp.Select) is \
                    scope.expression.args.get("order"):
                # ORDER BY an output of the same query, by its name.
                names = self.names(scope.expression)
                if name in names:
                    return self.output(scope, names.index(name))
            at, source = self._source(scope, name)
            return self.row(at, source) if source is not None else self.shared(scope, name)
        at, source = self._source(scope, column.table)
        if source is None:
            return UNKNOWN
        if isinstance(source, exp.Table):
            if not isinstance(source.this, exp.Identifier):  # range(...), with whatever its arguments are made of
                return self.arguments(at, source.this)
            fqn = f"{source.db}.{source.name}".lower()
            if source.db and name in self.columns.get(fqn, ()):
                return Origin(sources=frozenset({(fqn, name)}), keeps=True)
            return UNKNOWN
        inside = source.expression
        if isinstance(inside, exp.UDTF):
            return self.arguments(source, inside)
        names = self.outer_names(column.table, source) or self.names(inside)
        if names.count(name) != 1:
            return UNKNOWN
        return self.output(source, names.index(name))

    def shared(self, scope: Any, name: str) -> Origin:
        """A column a join has in common (NATURAL, or USING among several): it is that of each side that has it."""
        found = []
        for table, (_, source) in scope.selected_sources.items():
            if isinstance(source, exp.Table):
                has = isinstance(source.this, exp.Identifier) and self.columns.get(f"{source.db}.{source.name}".lower())
                if not has:
                    return UNKNOWN  # it may be there, unseen
            else:
                has = self.outer_names(table, source) or self.names(source.expression)
            if name in has:
                found.append(self.column(scope, exp.column(name, table=table)))
        return _together(found, keeps=all) if found else UNKNOWN

    def row(self, scope: Any, source: Any) -> Origin:
        """The name of a table where a value stands: its whole row."""
        if isinstance(source, exp.Table):
            if not isinstance(source.this, exp.Identifier):
                return self.arguments(scope, source.this)
            fqn = f"{source.db}.{source.name}".lower()
            columns = self.columns.get(fqn)
            return Origin(sources=frozenset((fqn, c) for c in columns)) if source.db and columns else UNKNOWN
        if isinstance(source.expression, exp.UDTF):
            return self.arguments(source, source.expression)
        return _together(self.outputs(source), keeps=lambda _: False)

    def star(self, scope: Any, column: exp.Column) -> Origin:
        """``t.*`` inside a value: the row, whatever is left out of it."""
        at, source = self._source(scope, column.table)
        return self.row(at, source) if source is not None else UNKNOWN

    def arguments(self, scope: Any, function: exp.Expression) -> Origin:
        if isinstance(function, exp.Func) and not self.is_plain_function(function):
            return UNKNOWN
        parts = [self.expression(scope, a) for a in function.iter_expressions() if not isinstance(a, exp.TableAlias)]
        return _together(parts, keeps=lambda _: False, constant=True)

    @staticmethod
    def outer_names(table: str, source: Any) -> list[str]:
        """The names ``AS t(a, b)`` gives a subquery's columns."""
        given = [str(c).lower() for c in source.outer_columns or []]
        if not given and isinstance(source.expression.parent, exp.CTE):
            given = [c.name.lower() for c in source.expression.parent.args["alias"].columns]
        return given if given and len(given) == len(source.expression.selects) else []

    def expression(self, scope: Any, node: exp.Expression) -> Origin:
        """Everything ``node`` is made of, with the queries inside it."""
        parts: list[Origin] = []
        known, constant = True, False
        nested = {id(s.expression): s for s in scope.subquery_scopes if s is not None}
        for part in walk_in_scope(node):
            if isinstance(part, exp.Column):
                parts.append(self.column(scope, part) if not isinstance(part.this, exp.Star) else self.star(scope, part))
            elif isinstance(part, exp.Query):
                inner = nested.get(id(part)) or nested.get(id(part.unnest()))
                if inner is None:
                    known = False
                else:
                    parts += self.outputs(inner)
            elif isinstance(part, exp.Window) and part.args.get("alias"):  # OVER w: what w sorts and splits by
                parts += [self.expression(scope, w) for w in scope.expression.args.get("windows") or [] if w is not part]
            elif isinstance(part, exp.Identifier):
                known = known and (_names_something(part) or _is_parameter(part))
            elif isinstance(part, exp.Star):
                known = known and isinstance(part.parent, (exp.Count, exp.Column))
            elif isinstance(part, (exp.Literal, exp.Boolean, exp.Placeholder)):
                constant = True
            elif isinstance(part, (exp.Parameter, exp.SessionParameter, exp.PositionalColumn, exp.TableColumn, exp.Columns)):
                known = False
            elif isinstance(part, exp.Func) and not self.is_plain_function(part):
                known = False
        whole = _together(parts, keeps=lambda _: False, constant=constant)
        return Origin(whole.sources, whole.known and known, known and self.keeps(scope, node), whole.constant)

    def keeps(self, scope: Any, node: exp.Expression) -> bool:
        if isinstance(node, exp.Column):
            return self.column(scope, node).keeps
        if isinstance(node, exp.Distinct):
            return len(node.expressions) == 1 and self.keeps(scope, node.expressions[0])
        if isinstance(node, exp.Subquery):
            inner = next((s for s in scope.subquery_scopes if s is not None and s.expression is node.unnest()), None)
            return inner is not None and len(inner.expression.selects) == 1 and self.output(inner, 0).keeps
        if isinstance(node, _KEEPS_ONE):
            return isinstance(node.this, exp.Expression) and self.keeps(scope, node.this)
        if isinstance(node, _KEEPS_SOME):
            given = [n for n in node.iter_expressions() if not isinstance(n, exp.Literal)]
            return bool(given) and all(self.keeps(scope, n) for n in given)
        return False

    def value(self, scope: Any, node: exp.Expression) -> tuple[frozenset[Source], frozenset[str]] | None:
        """The columns whose value ``node`` holds, and what was done to it that not every mask can still be put on.

        None for what is worked out from them. ``CASE WHEN salary > 900000 THEN 1 END`` is no salary, and which rows
        are empty answers the question in it. ``"joined"``, ``"summed"`` and ``"filled"`` (a value of the query's own
        where there was none) are the things done.
        """
        done: set[str] = set()
        if isinstance(node, exp.Column):
            return self._column_value(scope, node)
        if isinstance(node, exp.Null):
            return frozenset(), frozenset()
        if isinstance(node, exp.Nullif) and _says_nothing(node.expression):
            given = [node.this]
        elif isinstance(node, exp.Trim) and node.expression or isinstance(node, exp.TryCast):
            return None
        elif isinstance(node, (*_HOLDS_IT, exp.Sum)):
            given = [node.this]
            done |= {"summed"} if isinstance(node, exp.Sum) else set()
        elif isinstance(node, exp.Coalesce):
            given = [n for n in node.iter_expressions() if not isinstance(n, exp.Literal)]
            done |= {"filled"} if len(given) < len(list(node.iter_expressions())) else set()
        elif isinstance(node, _KEEPS_SOME):
            given = [n for n in node.iter_expressions() if not _says_nothing(n)]
            done.add("joined")
        else:
            return None
        parts = [self.value(scope, n) if isinstance(n, exp.Expression) else None for n in given]
        if not parts or None in parts:
            return None
        return frozenset().union(*(p[0] for p in parts)), frozenset(done).union(*(p[1] for p in parts))

    def _column_value(self, scope: Any, node: exp.Column) -> tuple[frozenset[Source], frozenset[str]] | None:
        if isinstance(node.this, exp.Star) or not column_is_plain(node):
            return None
        _, source = self._source(scope, node.table)
        if source is None:
            return None
        if isinstance(source, exp.Table):
            found = self.column(scope, node)
            return (found.sources, frozenset()) if found.known and found.keeps else None
        names = self.outer_names(node.table, source) or self.names(source.expression)
        name = node.name.lower()
        return self.output_value(source, names.index(name)) if names.count(name) == 1 else None

    def output_value(self, scope: Any, index: int) -> tuple[frozenset[Source], frozenset[str]] | None:
        """:meth:`value` of output column ``index`` of a scope."""
        key = (id(scope), index)
        if key in self.values:
            return self.values[key]
        self.values[key] = None  # what a recursive query makes of itself is worked out
        if isinstance(scope.expression, exp.SetOperation):
            parts = [self.output_value(s, index) for s in scope.union_scopes]
            if len(parts) > 1 and None not in parts:
                self.values[key] = tuple(frozenset().union(*(p[i] for p in parts)) for i in (0, 1))
        elif index < len(scope.expression.selects):
            self.values[key] = self.value(scope, scope.expression.selects[index])
        return self.values[key]

    def passed_on(self, scope: Any, node: exp.Expression) -> Source | None:
        """The table column ``node`` is, unchanged, or None."""
        node = node.this if isinstance(node, exp.Alias) else node
        if not isinstance(node, exp.Column) or isinstance(node.this, exp.Star) or not column_is_plain(node):
            return None
        at, source = self._source(scope, node.table)
        if source is None:
            return None
        if isinstance(source, exp.Table):
            return next(iter(self.column(scope, node).sources), None) if isinstance(source.this, exp.Identifier) else None
        inside = source.expression
        if not isinstance(inside, exp.Select):
            return None
        names = self.outer_names(node.table, source) or self.names(inside)
        name = node.name.lower()
        return self.passed_on(source, inside.selects[names.index(name)]) if names.count(name) == 1 else None

    def counts(self, scope: Any, node: exp.Expression) -> bool:
        """Whether ``node`` is how many there are of something, and nothing else: ``COUNT(DISTINCT name)`` names nobody.

        A count with a condition inside it, ``COUNT(CASE WHEN name = 'Kari' ...)``, says something of the value.
        """
        while isinstance(node, (exp.Alias, exp.Paren, exp.Cast, exp.TryCast)):
            node = node.this
        if isinstance(node, exp.Count):
            given = node.this.expressions if isinstance(node.this, exp.Distinct) else [node.this]
            return bool(given) and all(isinstance(g, exp.Star) or (isinstance(g, exp.Column) and not isinstance(g.this, exp.Star))
                                       for g in given) and not node.expressions
        if not isinstance(node, exp.Column) or isinstance(node.this, exp.Star) or not column_is_plain(node):
            return False
        _, source = self._source(scope, node.table)
        inside = getattr(source, "expression", None)
        if source is None or isinstance(source, exp.Table) or not isinstance(inside, exp.Select):
            return False
        names, name = self.outer_names(node.table, source) or self.names(inside), node.name.lower()
        return names.count(name) == 1 and self.counts(source, inside.selects[names.index(name)])

    def row_making(self) -> Origin:
        """What decides how many rows one row becomes, anywhere in the query: the arguments of ``unnest`` and its like.

        ``range(salary)`` gives as many rows as the salary, and COUNT(*) says how many.
        """
        found: list[Origin] = []
        for scope in self.root.traverse():
            for source in scope.sources.values():
                if isinstance(source, exp.Table) and not isinstance(source.this, exp.Identifier):
                    found.append(self.arguments(scope, source.this))
                elif not isinstance(source, exp.Table) and isinstance(source.expression, exp.UDTF):
                    found.append(self.arguments(source, source.expression))
            if isinstance(scope.expression, exp.Select):
                for select in scope.expression.selects:
                    for part in select.find_all(exp.Func, exp.UDTF):
                        if isinstance(part, _ROW_MAKING) or function_name(part) in _ROW_MAKING_NAMES:
                            found.append(self.expression(scope, part))
        return _together(found, keeps=lambda _: False)


def _says_nothing(node: Any) -> bool:
    """Whether ``node`` is a text without a letter or a digit, such as what stands between two names."""
    return isinstance(node, exp.Literal) and node.is_string and not re.search(r"\w", node.name)


def column_is_plain(column: exp.Column) -> bool:
    return bool(column.table) and not column.args.get("db")


def function_name(node: Any) -> str:
    if isinstance(node, (exp.Anonymous, exp.AnonymousAggFunc)):
        return str(node.name or node.this).lower()
    if isinstance(node, exp.GenerateSeries):
        return "generate_series"
    return node.sql_name().lower() if isinstance(node, exp.Func) else ""


def _together(parts: list[Origin], *, keeps: Callable[[list[bool]], bool], constant: bool = False) -> Origin:
    return Origin(
        sources=frozenset().union(*(p.sources for p in parts)),
        known=all(p.known for p in parts),
        keeps=bool(parts) and keeps([p.keeps for p in parts]),
        constant=constant or any(p.constant for p in parts),
    )

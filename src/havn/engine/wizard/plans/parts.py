"""What a number is put together from: the sums in its formula, and the sources behind each.

A number over two sources cannot be recomputed from either of them alone. A
control then checks one part of it (``of``, such as ``SUM(revenue)``), and
the formula over the checked parts has to give the number shown. This
module reads the SQL only; :mod:`.reconcile` runs the queries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, build_scope, traverse_scope

from havn.engine.sql_analysis import extract_column_lineage
from havn.engine.wizard import library, warehouse
from havn.engine.wizard.copy import pick
from havn.engine.wizard.sources.tables import plain_name

SOURCE_SCHEMAS = ("bronze", "landing")


def expression(text: str) -> exp.Expression | None:
    """One SQL expression with its names in lower case, or None when it is not one."""
    try:
        tree = sqlglot.parse_one(f"SELECT {text}", read="duckdb")
    except sqlglot.errors.SqlglotError:
        return None
    if not isinstance(tree, exp.Select) or len(tree.expressions) != 1:
        return None
    out = tree.expressions[0]
    for name in out.find_all(exp.Identifier):
        name.set("this", str(name.this).lower())
    return out.unnest()


def _is_aggregate(node: exp.Expression) -> bool:
    return isinstance(node, exp.AggFunc) or (isinstance(node, exp.Filter) and isinstance(node.this, exp.AggFunc))


def aggregates(tree: exp.Expression) -> list[exp.Expression]:
    """The aggregates of an expression, outermost only, each once."""
    out: list[exp.Expression] = []

    def visit(node: exp.Expression) -> None:
        if _is_aggregate(node):
            if node not in out:
                out.append(node)
            return
        for child in node.iter_expressions():
            visit(child)

    visit(tree)
    return out


def columns_in(tree: exp.Expression) -> list[str]:
    return list(dict.fromkeys(c.name.lower() for c in tree.find_all(exp.Column)))


def bare_columns(tree: exp.Expression) -> list[str]:
    """Columns that stand outside every aggregate."""
    inside = {id(c) for a in aggregates(tree) for c in a.find_all(exp.Column)}
    return [c.name.lower() for c in tree.find_all(exp.Column) if id(c) not in inside]


def is_ratio(tree: exp.Expression) -> bool:
    """Whether the expression is one sum over another, or an average: never an amount."""
    if any(isinstance(a, exp.Avg) or isinstance(a.this, exp.Avg) for a in aggregates(tree)):
        return True
    return any(_has_aggregate(d.expression) for d in tree.find_all(exp.Div))


def share_of(measure: str) -> str | None:
    """What ``measure`` is a share of, as SQL: "SUM(sales)" for a margin; None when it is no share."""
    tree = expression(measure)
    for node in tree.walk() if tree is not None else ():
        if isinstance(node, exp.Div) and _has_aggregate(node.expression):
            of = node.expression
            while isinstance(of, (exp.Nullif, exp.Paren, exp.Case)):
                of = of.args["ifs"][0].args["true"] if isinstance(of, exp.Case) else of.this
            return of.sql(dialect="duckdb")
    return None


def is_sum(measure: str) -> bool:
    """Whether the number for a whole is the sum of the numbers for its parts: sums and counts of rows,
    added, subtracted or times a fixed number."""
    tree = expression(measure)
    return tree is not None and adds(tree)


def adds(node: exp.Expression) -> bool:
    """`is_sum` of an expression that is read already."""
    node = node.unnest()
    if isinstance(node, exp.Filter):
        return adds(node.this)
    if isinstance(node, (exp.Sum, exp.Count)):
        return node.find(exp.Distinct) is None
    if isinstance(node, (exp.Add, exp.Sub)):
        return adds(node.this) and adds(node.expression)
    if isinstance(node, exp.Mul):
        return (adds(node.this) and _is_fixed(node.expression)) or (_is_fixed(node.this) and adds(node.expression))
    if isinstance(node, exp.Div):
        return adds(node.this) and _is_fixed(node.expression)
    # Rounding and an empty sum written as 0 do not change what the number is.
    return isinstance(node, (exp.Neg, exp.Cast, exp.Round, exp.Coalesce)) and adds(node.this)


def is_difference(measure: str) -> bool:
    """Whether the number is one amount less another, such as what is sold now less what was sold a year ago."""
    node = expression(measure)
    while isinstance(node, (exp.Paren, exp.Cast, exp.Round, exp.Coalesce, exp.Sum, exp.Filter)):
        node = node.this
    return isinstance(node, exp.Sub)


def _is_fixed(tree: exp.Expression) -> bool:
    return tree.find(exp.Column) is None and not _has_aggregate(tree)


def _has_aggregate(tree: exp.Expression) -> bool:
    return any(_is_aggregate(n) for n in tree.walk())


def may_be_ratio(sql: str) -> bool:
    """Whether a control's query can give a ratio: it divides by something other than a number, or averages."""
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return True
    return tree.find(exp.Avg) is not None or any(d.expression.find(exp.Column, exp.AggFunc, exp.Subquery)
                                                 for d in tree.find_all(exp.Div))


@dataclass
class Cover:
    """A metric's formula with its controlled parts taken out."""

    formula: exp.Expression
    #: Which of the given parts the formula uses.
    used: set[int] = field(default_factory=set)
    #: Aggregates no control speaks for.
    left: list[exp.Expression] = field(default_factory=list)

    def sql(self, values: dict[int, Any]) -> str:
        """``SELECT`` of the formula with each part's value in its place."""

        def put(node: exp.Expression) -> exp.Expression:
            if not isinstance(node, exp.Placeholder):
                return node
            value = values[int(str(node.this)[1:])]
            return exp.cast(exp.Literal.string(str(value)) if value is not None else exp.null(), "DOUBLE")

        return "SELECT " + self.formula.copy().transform(put).sql(dialect="duckdb")


def cover(measure: str, parts: list[str]) -> Cover | None:
    """Find each of ``parts`` in ``measure``: the largest piece that equals one is taken for it."""
    tree = expression(measure)
    known = [expression(p) for p in parts]
    if tree is None:
        return None
    out = Cover(tree)

    def swap(node: exp.Expression) -> exp.Expression:
        bare = node.unnest() if isinstance(node, exp.Paren) else node
        for i, part in enumerate(known):
            if part is not None and bare == part:
                # Two controls may speak for the same part, each from its own source.
                out.used |= {j for j, other in enumerate(known) if other == part}
                return exp.Placeholder(this=f"p{i}")
        if _is_aggregate(node):
            if node not in out.left:
                out.left.append(node.copy())
            return node
        for key, value in list(node.args.items()):
            if isinstance(value, exp.Expression):
                node.set(key, swap(value))
            elif isinstance(value, list):
                node.set(key, [swap(v) if isinstance(v, exp.Expression) else v for v in value])
        return node

    out.formula = swap(tree.copy())
    return out


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


@dataclass
class SourceMap:
    """Which source each table comes from, and which sources a model's column is calculated from.

    A source is a connection with all its tables, or a landing table no
    connection loads (an uploaded file).
    """

    #: ``schema.table`` of bronze and landing relations → the source's key.
    source_of: dict[str, str] = field(default_factory=dict)
    #: The source's key → ``{nb, en}``.
    names: dict[str, dict] = field(default_factory=dict)
    #: Silver and gold models → their SELECT.
    queries: dict[str, str] = field(default_factory=dict)
    #: ``schema.table`` → column names, for what is built.
    columns: dict[str, set[str]] = field(default_factory=dict)

    def with_plan(self, plan: dict) -> SourceMap:
        """The same, with the plan's own models in it."""
        from havn.engine.wizard.plans.plan import model_name, sql_body

        own = {model_name(str(f.get("path") or "")): sql_body(str(f.get("content") or ""))
               for f in plan.get("files") or [] if isinstance(f, dict)}
        own.pop(None, None)
        return SourceMap(self.source_of, self.names, {**self.queries, **own}, self.columns)

    def _outputs(self, relation: str) -> list[str]:
        from havn.engine.wizard.plans.plan import selected_names

        if relation in self.columns:
            return sorted(self.columns[relation])
        return selected_names(self.queries.get(relation, ""))

    def _reads(self, relation: str) -> set[str]:
        from havn.engine.wizard.plans.plan import table_refs

        return table_refs(self.queries[relation])[0] if relation in self.queries else set()

    def of_relation(self, relation: str, _seen: frozenset = frozenset()) -> set[str]:
        """Every source behind a table or model."""
        if relation in self.source_of:
            return {self.source_of[relation]}
        if relation in _seen:
            return set()
        return {s for r in self._reads(relation) for s in self.of_relation(r, _seen | {relation})}

    def of_column(self, relation: str, column: str, _seen: frozenset = frozenset()) -> set[str]:
        """The sources whose values a model's column is calculated from. Empty for a count of rows."""
        if relation in self.source_of:
            return {self.source_of[relation]}
        if relation not in self.queries or (relation, column) in _seen:
            return set()
        reads = sorted(self._reads(relation))
        found = extract_column_lineage(self.queries[relation], reads,
                                       column_catalog={r: self._outputs(r) for r in reads})
        leaves = {k.lower(): v for k, v in found.items()}.get(column.lower()) or []
        out: set[str] = set()
        for leaf in leaves:
            table, name = str(leaf["source_table"]).lower(), str(leaf["source_column"]).lower()
            out |= self.of_relation(table) if name == "*" else self.of_column(table, name, _seen | {(relation, column)})
        return out

    def origins(self, relation: str, column: str, _seen: frozenset = frozenset()) -> set[tuple[str, str]]:
        """The columns of the sources' own tables a model's column is calculated from."""
        if relation in self.source_of:
            return {(relation, column)}
        if relation not in self.queries or (relation, column) in _seen:
            return set()
        reads = sorted(self._reads(relation))
        found = extract_column_lineage(self.queries[relation], reads, column_catalog={r: self._outputs(r) for r in reads})
        leaves = {k.lower(): v for k, v in found.items()}.get(column.lower()) or []
        return {o for leaf in leaves if leaf["source_column"] != "*"
                for o in self.origins(str(leaf["source_table"]).lower(), str(leaf["source_column"]).lower(), _seen | {(relation, column)})}

    def of_expression(self, relation: str, tree: exp.Expression) -> set[str]:
        """The sources behind an aggregate. A count of rows rests on everything the model reads."""
        found = {s for c in columns_in(tree) for s in self.of_column(relation, c)}
        return found or self.of_relation(relation)

    def counts_rows(self, relation: str, tree: exp.Expression, _seen: frozenset = frozenset()) -> bool:
        """Whether an aggregate is a count of rows and nothing else: ``COUNT(*)``, or the sum of a column that is one."""
        if isinstance(tree, exp.Count) and isinstance(tree.this, (exp.Star, exp.Literal)):
            return True
        column = tree.this if isinstance(tree, exp.Sum) else tree
        if not isinstance(column, exp.Column) or relation not in self.queries or relation in _seen:
            return False
        try:
            select = sqlglot.parse_one(self.queries[relation], read="duckdb")
        except sqlglot.errors.SqlglotError:
            return False
        if not isinstance(select, exp.Select) or select.args.get("with") or select.args.get("with_"):
            return False
        made = next((e.unalias() for e in select.expressions if e.alias_or_name.lower() == column.name.lower()), None)
        reads = self._reads(relation)
        # What is passed on as it is has its meaning where it was made.
        return made is not None and self.counts_rows(next(iter(reads)) if len(reads) == 1 else "", made, _seen | {relation})

    def joins_sources(self, relation: str) -> set[str]:
        """The sources a model joins with each other; empty when it does not."""
        try:
            tree = sqlglot.parse_one(self.queries.get(relation, ""), read="duckdb")
        except sqlglot.errors.SqlglotError:
            return set()
        sides = [frozenset(self.of_relation(r)) for r in self._reads(relation)]
        together = {s for side in sides for s in side}
        if len(set(sides)) < 2 or len(together) < 2:
            return set()
        if any(i.args.get("query") for i in tree.find_all(exp.In)) or tree.find(exp.Exists) is not None:
            return together
        # A cross join of two totals pairs no rows, so there is nothing to miss, whatever else the model joins.
        return {s for scope in traverse_scope(tree) for pair in self._pairs(scope) if len(pair) > 1 for s in pair}

    def _pairs(self, scope: Scope) -> list[set[str]]:
        """Per join with a condition in ``scope``: the sources of the tables the condition is about."""
        out = []
        for join in scope.expression.args.get("joins") or []:
            on = join.args.get("on")
            if not on and not join.args.get("using"):
                continue
            named = {c.table for c in on.find_all(exp.Column)} if on else {""}
            sides = [side for name, (_, side) in scope.selected_sources.items() if "" in named or name in named]
            out.append({s for side in sides for s in self._behind(side)})
        return out

    def _behind(self, side: Scope | exp.Table, _seen: frozenset = frozenset()) -> set[str]:
        if isinstance(side, exp.Table):
            return self.of_relation(f"{side.db}.{side.name}".lower())
        if id(side) in _seen:
            return set()
        inner = [*(one for _, one in side.selected_sources.values()), *side.union_scopes]
        return {s for one in inner for s in self._behind(one, _seen | {id(side)})}

    def base_column(self, side: Scope | exp.Table, column: str, depth: int = 0) -> tuple[str, str, str | None] | None:
        """The table and column a column is taken from as it is, and the period it is cut to on the way.

        None for anything calculated, and where it can come from more than one place.
        """
        if depth > 12:
            return None
        if isinstance(side, exp.Table):
            table = f"{side.db}.{side.name}".lower()
            if table in self.source_of:
                return (table, column.lower(), None) if column.lower() in self.columns.get(table, set()) else None
            try:
                found = build_scope(sqlglot.parse_one(self.queries.get(table, ""), read="duckdb"))
            except sqlglot.errors.SqlglotError:
                found = None
            return self.base_column(found, column, depth + 1) if found else None
        if not isinstance(side.expression, exp.Select):
            return None
        chosen = next((s for s in side.expression.selects if s.alias_or_name.lower() == column.lower()), None)
        if chosen is None:
            return None
        period, value = None, chosen.unalias()
        while not isinstance(value, exp.Column):
            if isinstance(value, (exp.DateTrunc, exp.TimestampTrunc)):
                unit = value.args.get("unit")
                period, value = str(getattr(unit, "name", unit)).lower(), value.this
            elif isinstance(value, (exp.Paren, exp.AnyValue, exp.Cast)):
                value = value.this
            elif isinstance(value, exp.Trim) and not value.args.get("expression"):
                period, value = period or "trim", value.this
            else:
                return None
        got = self.column_of(side, value, depth + 1)
        return got and (got[0], got[1], period or got[2])

    def column_of(self, scope: Scope, column: exp.Column, depth: int = 0) -> tuple[str, str, str | None] | None:
        """:meth:`base_column` of a column as it is written in ``scope``."""
        read = {name: side for name, (_, side) in scope.selected_sources.items()}
        side = read.get(column.table) if column.table else next(iter(read.values())) if len(read) == 1 else None
        return self.base_column(side, column.name, depth) if side is not None else None

    def links_of(self, relation: str) -> list[tuple[dict, bool]]:
        """How the rows of two sources a model joins find each other, where its SQL says it as plain column = column.

        Each with whether a row without a match is left out of the model.
        """
        try:
            tree = sqlglot.parse_one(self.queries.get(relation, ""), read="duckdb")
        except sqlglot.errors.SqlglotError:
            return []
        if tree.find(exp.Exists) or any(i.args.get("query") for i in tree.find_all(exp.In)):
            return []
        found: dict[tuple, bool] = {}
        for scope in traverse_scope(tree):
            joins = [j for j in scope.expression.args.get("joins") or [] if j.args.get("on") or j.args.get("using")]
            for join, pair in zip(joins, self._pairs(scope)):
                if len(pair) > 1 and (sides := self._joined_on(scope, join)):
                    found[sides] = found.get(sides, False) or not join.side
        links = ((_as_link(left, right), loses) for (left, right), loses in found.items())
        return [(link, loses) for link, loses in links if link]

    def _joined_on(self, scope: Scope, join: exp.Join) -> tuple | None:
        """The columns of two sources' own tables a join compares, that of the joined table last."""
        on = join.args.get("on")
        if not isinstance(on, exp.EQ):
            return None
        sides = [_bare(c) for c in (on.left, on.right)]
        if not all(c for c, _ in sides):
            return None
        at = [(self.column_of(scope, c), step) for c, step in sorted(sides, key=lambda s: s[0].table == join.alias_or_name)]
        left, right = ((c[0], c[1], c[2] or step) if c else None for c, step in at)
        return (left, right) if left and right and self.source_of.get(left[0]) != self.source_of.get(right[0]) else None

    def planned(self, source: str) -> bool:
        """Whether a source holds a budget or a forecast, by the name it was given."""
        return _sounds_planned(source, *(self.names.get(source) or {}).values())

    def name(self, source: str, locale: str) -> str:
        return str(pick(self.names.get(source), locale) or source)


def _bare(value: exp.Expression) -> tuple[exp.Column | None, str | None]:
    """The column of one side of a join, without what makes a number text, and "trim" where the blanks are taken off."""
    step = None
    while isinstance(value, (exp.Cast, exp.Paren, exp.Trim)):
        if isinstance(value, exp.Trim):
            if value.args.get("expression"):
                return None, None
            step = "trim"
        value = value.this
    return (value, step) if isinstance(value, exp.Column) else (None, None)


def _as_link(left: tuple, right: tuple) -> dict | None:
    """A link as a plan writes it, of two ``(table, column, step)``."""
    steps = {left[2], right[2]} - {None}
    if len(steps - {"trim"}) > 1 or steps - {"trim", "day", "week", "month", "quarter", "year"}:
        return None
    step = next(iter(steps - {"trim"}), None) or next(iter(steps), None)
    return {"left": left[0], "left_column": left[1], "left_amount": None, "right": right[0], "right_column": right[1],
            "right_amount": None, "normalise": [step] if step else None}


#: Names of files and tables with planned amounts, in Norwegian and English.
_PLANNED = re.compile(r"bud(sj|g)ett?|prognose|forecast", re.IGNORECASE)


def _sounds_planned(*names: Any) -> bool:
    return any(_PLANNED.search(str(n)) for n in names)


def is_planned(project_dir: Path | None, relation: str) -> bool:
    """As :meth:`SourceMap.planned`, for a table with no map at hand."""
    from havn.engine.wizard.flows.new_source import connections

    table = relation.rpartition(".")[2]
    labels = [e.get("label") for e in (connections(project_dir) if project_dir else {}).values()
              if table in [str(x).lower() for x in e.get("tables") or []]]
    return _sounds_planned(relation, *labels)


def combined(plan: dict, sources: SourceMap) -> dict[str, list[str]]:
    """The sources whose amounts the answer's first metric adds to each other, or shows in percent of
    each other, each with the columns it adds up.

    Empty when none are. Whether one source's amounts are part of the other's
    cannot be read from names, and it decides what the number is: the sum, or
    what the whole is that a share is of. Kroner per hour, or sales less
    costs, count nothing twice wherever the parts are from.
    """
    from havn.engine.wizard.plans.plan import first_metric, in_words

    metric = first_metric(plan)
    tree = expression(metric.measure) if metric else None
    if tree is None:
        return {}
    known, model = sources.with_plan(plan), metric.model.lower()
    out: dict[str, list[str]] = {}
    for part in aggregates(tree):
        for column in columns_in(part):
            for source in sorted(known.of_column(model, column)):
                if column not in out.setdefault(source, []):
                    out[source].append(column)
    # What was planned is never the same money as what happened.
    out = {source: columns for source, columns in out.items() if not known.planned(source)}
    if len(out) < 2:
        return {}
    answer = plan.get("answer") or {}
    units = answer.get("units") if isinstance(answer.get("units"), dict) else {}
    added = _Added(known).sources(model, tree, share="%" in in_words(units.get(metric.name, answer.get("unit"))))
    return {source: columns for source, columns in out.items() if source in added}


@dataclass(frozen=True)
class _Term:
    """Something added to the rest (``sign`` 1) or taken from it (-1), and the sources it is from."""

    sign: int
    sources: frozenset[str]


class _Added:
    """Which sources are added to each other, read from a metric's formula down through the models' SQL.

    A column whose SQL is not understood counts as adding up everything it
    reads, so the user is asked rather than not.
    """

    def __init__(self, known: SourceMap) -> None:
        self.known = known
        self.found: set[str] = set()
        self._done: dict[tuple[str, str], list[_Term]] = {}

    def sources(self, model: str, measure: exp.Expression, *, share: bool) -> set[str]:
        def column(c: exp.Column) -> list[_Term]:
            return self._column(model, c.name.lower())

        self._sum(self._terms(measure, column))
        for ratio in measure.find_all(exp.Div) if share else ():
            whole = {s for t in self._terms(ratio.expression, column) for s in t.sources}
            for part in self._terms(ratio.this, column):
                if whole and part.sign > 0 and part.sources and not part.sources & whole:
                    self.found |= part.sources | whole
        return self.found

    def _sum(self, terms: list[_Term]) -> list[_Term]:
        """``terms`` are added together. Those from different sources that pull the same way may hold the same money."""
        kept = [t for t in terms if t.sources]
        for i, a in enumerate(kept):
            for b in kept[i + 1:]:
                if a.sign == b.sign and not a.sources & b.sources:
                    self.found |= a.sources | b.sources
        return kept

    def _apart(self, parts: list[list[_Term]]) -> list[_Term]:
        """What comes of numbers that are not added: a product, a ratio, the larger of two. Each is a sum of its own."""
        together = frozenset(s for p in parts for t in self._sum(p) for s in t.sources)
        return [_Term(1, together)] if together else []

    def _terms(self, node: exp.Expression, column) -> list[_Term]:
        node = node.unnest()

        def of(child: exp.Expression) -> list[_Term]:
            return self._terms(child, column)

        if isinstance(node, exp.Column):
            return column(node)
        if isinstance(node, exp.Add):
            return of(node.this) + of(node.expression)
        if isinstance(node, (exp.Sub, exp.Neg)):
            taken = [_Term(-t.sign, t.sources) for t in of(node.this if isinstance(node, exp.Neg) else node.expression)]
            return taken if isinstance(node, exp.Neg) else of(node.this) + taken
        if isinstance(node, (exp.Alias, exp.Cast, exp.Round, exp.Sum, exp.Avg, exp.Max, exp.Min, exp.AnyValue, exp.Window,
                             exp.Filter, exp.Distinct, exp.Count)):
            inner = node.expressions if isinstance(node, exp.Distinct) else [node.this]
            return [t for i in inner if isinstance(i, exp.Expression) for t in of(i)]
        if isinstance(node, exp.Mul) and (_is_fixed(node.this) or _is_fixed(node.expression)):
            side, by = (node.expression, node.this) if _is_fixed(node.this) else (node.this, node.expression)
            sign = -1 if isinstance(by.unnest(), exp.Neg) else 1
            return [_Term(t.sign * sign, t.sources) for t in of(side)]
        if isinstance(node, exp.Div) and _is_fixed(node.expression):
            return of(node.this)
        if isinstance(node, exp.Coalesce):
            # Row by row one of them, and the rows are added.
            return [t for i in (node.this, *node.expressions) for t in of(i)]
        if isinstance(node, (exp.Case, exp.If)):
            ways = [i.args["true"] for i in node.args.get("ifs") or []] if isinstance(node, exp.Case) else [node.args.get("true")]
            other = node.args.get("default") if isinstance(node, exp.Case) else node.args.get("false")
            return [t for i in (*ways, other) if i is not None for t in of(i)]
        return self._apart([of(i) for i in node.iter_expressions()])

    def _column(self, relation: str, column: str) -> list[_Term]:
        if relation in self.known.source_of:
            source = self.known.source_of[relation]
            return [] if self.known.planned(source) else [_Term(1, frozenset({source}))]
        key = (relation, column)
        if key not in self._done:
            self._done[key] = []
            try:
                self._done[key] = self._output(self._scope(relation), column)
            except (sqlglot.errors.SqlglotError, LookupError):
                sources = {s for s in self.known.of_column(relation, column) if not self.known.planned(s)}
                if len(sources) > 1:
                    self.found |= sources
                self._done[key] = [_Term(1, frozenset(sources))]
        return self._done[key]

    def _scope(self, relation: str):
        schema: dict[str, dict[str, dict[str, str]]] = {}
        for r in self.known._reads(relation):
            space, _, table = r.partition(".")
            schema.setdefault(space, {})[table] = {c: "UNKNOWN" for c in self.known._outputs(r)}
        tree = qualify(sqlglot.parse_one(self.known.queries[relation], read="duckdb"), schema=schema, dialect="duckdb",
                       validate_qualify_columns=False)
        scope = build_scope(tree)
        if scope is None:
            raise LookupError(relation)
        return scope

    def _output(self, scope, column: str) -> list[_Term]:
        tree = scope.expression
        if isinstance(tree, exp.SetOperation):
            left, right = scope.union_scopes
            if not isinstance(tree, exp.Union):
                return self._output(left, column)
            names = [n.lower() for n in left.expression.named_selects]
            at = names.index(column) if column in names else -1
            if at < 0:
                raise LookupError(column)
            others = [n.lower() for n in right.expression.named_selects]
            other = column if tree.args.get("by_name") else others[at]
            return self._output(left, column) + (self._output(right, other) if other in others else [])
        for select in tree.selects:
            if select.alias_or_name.lower() == column:
                return self._terms(select, lambda c: self._from(scope, c))
        raise LookupError(column)

    def _from(self, scope, column: exp.Column) -> list[_Term]:
        source = scope.sources.get(column.table)
        if source is None:
            raise LookupError(column.sql())
        if isinstance(source, exp.Table):
            return self._column(f"{source.db}.{source.name}".lower(), column.name.lower())
        return self._output(source, column.name.lower())


def source_map(project_dir: Path, models: list, columns: dict[str, set[str]]) -> SourceMap:
    """Read from the project's models and the connections the wizard made. ``columns`` is what the warehouse holds."""
    from havn.engine.ingest_sources import project_sources

    names: dict[str, dict] = {}
    owner: dict[str, str] = {}
    for key, entry in project_sources(project_dir).items():
        src = library.source(entry.get("connector") or "")
        given = entry.get("label")
        names[key] = {"nb": given, "en": given} if given else dict(src.label) if src else dict.fromkeys(("nb", "en"), plain_name(key))
        owner.update({f"landing.{t}".lower(): key for t in entry.get("tables") or []})
    by_name = {m.full_name.lower(): m for m in models}

    def root(relation: str, seen: frozenset) -> str:
        if relation in owner:
            return owner[relation]
        m = by_name.get(relation)
        below = {root(d.lower(), seen | {relation}) for d in m.depends_on if d.lower() not in seen} if m else set()
        # A bronze table over several sources, or over none that is known, stands for itself.
        return below.pop() if len(below) == 1 else relation

    out = SourceMap(columns=columns)
    for relation in columns:
        if relation.split(".")[0] in SOURCE_SCHEMAS:
            key = root(relation, frozenset())
            out.source_of[relation] = key
            bare = key.split(".", 1)[-1]
            out.names[key] = names.get(key) or {"nb": bare, "en": bare}
    out.queries = {n: m.query for n, m in by_name.items()
                   if n.split(".")[0] not in SOURCE_SCHEMAS and not getattr(m, "is_python", False)}
    return out


def sources_now(conn, project_dir: Path, config: Any = None) -> SourceMap:
    """:func:`source_map` of the project as it stands, for the warehouse ``conn`` reads."""
    from havn.engine.transform.discovery import discover_all_models

    return source_map(project_dir, discover_all_models(project_dir, config), warehouse.source_columns(conn))

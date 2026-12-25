"""What a number is put together from: the sums in its formula, and the sources behind each.

A number over two sources cannot be recomputed from either of them alone. A
control then checks one part of it (``of``, such as ``SUM(revenue)``), and
the formula over the checked parts has to give the number shown. This
module reads the SQL only; :mod:`reconcile` runs the queries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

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
        from havn.engine.wizard.plan import model_name, sql_body

        own = {model_name(str(f.get("path") or "")): sql_body(str(f.get("content") or ""))
               for f in plan.get("files") or [] if isinstance(f, dict)}
        own.pop(None, None)
        return SourceMap(self.source_of, self.names, {**self.queries, **own}, self.columns)

    def _outputs(self, relation: str) -> list[str]:
        from havn.engine.wizard.plan import _selected_names

        if relation in self.columns:
            return sorted(self.columns[relation])
        return _selected_names(self.queries.get(relation, ""))

    def _reads(self, relation: str) -> set[str]:
        from havn.engine.wizard.plan import table_refs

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
        from havn.engine.sql_analysis import extract_column_lineage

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

    def of_expression(self, relation: str, tree: exp.Expression) -> set[str]:
        """The sources behind an aggregate. A count of rows rests on everything the model reads."""
        found = {s for c in columns_in(tree) for s in self.of_column(relation, c)}
        return found or self.of_relation(relation)

    def joins_sources(self, relation: str) -> set[str]:
        """The sources a model joins with each other; empty when it does not."""
        try:
            tree = sqlglot.parse_one(self.queries.get(relation, ""), read="duckdb")
        except sqlglot.errors.SqlglotError:
            return set()
        sides = [frozenset(self.of_relation(r)) for r in self._reads(relation)]
        together = {s for side in sides for s in side}
        # A cross join of two totals pairs no rows, so there is nothing to miss.
        paired = (any(j.args.get("on") or j.args.get("using") for j in tree.find_all(exp.Join))
                  or any(i.args.get("query") for i in tree.find_all(exp.In)) or tree.find(exp.Exists) is not None)
        return together if paired and len(set(sides)) > 1 and len(together) > 1 else set()

    def planned(self, source: str) -> bool:
        """Whether a source holds a budget or a forecast, by the name it was given."""
        names = [source, *(self.names.get(source) or {}).values()]
        return any(_PLANNED.search(str(n)) for n in names)

    def name(self, source: str, locale: str) -> str:
        from havn.engine.wizard.copy import pick

        return str(pick(self.names.get(source), locale) or source)


#: Names of files and tables with planned amounts, in Norwegian and English.
_PLANNED = re.compile(r"bud(sj|g)ett?|prognose|forecast", re.IGNORECASE)


def combined(plan: dict, sources: SourceMap) -> dict[str, list[str]]:
    """The sources the answer's first metric takes amounts from, each with the columns it adds up.

    Empty when there is only one. Whether one source's amounts are part of the
    other's cannot be read from names, and it decides what the number is.
    """
    from havn.engine.wizard.plan import first_metric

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
    return out if len(out) > 1 else {}


def source_map(project_dir: Path, models: list, columns: dict[str, set[str]]) -> SourceMap:
    """Read from the project's models and the connections the wizard made. ``columns`` is what the warehouse holds."""
    from havn.engine.wizard import library
    from havn.engine.wizard.flows.new_source import connections

    names: dict[str, dict] = {}
    owner: dict[str, str] = {}
    for key, entry in connections(project_dir).items():
        src = library.source(entry.get("connector") or "")
        given = entry.get("label")
        names[key] = {"nb": given, "en": given} if given else dict(src.label) if src else {"nb": key, "en": key}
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

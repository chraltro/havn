"""How many persons are behind each row of a query, followed through the models it reads.

A table of pay per department has no persons in it, and the payslips it was
added up from have. So the SQL of the models is followed down to the tables
about persons, and each row takes with it whom it is made of. Only how many
they are comes out.

What cannot be followed raises :class:`Unknown`. It is for the caller to take
that as too few.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from havn.engine.utils import quote_identifier


class Unknown(Exception):
    """It cannot be told who is behind a number."""


@dataclass
class Behind:
    """What is known about the relations an answer rests on, each as ``schema.table``."""

    #: The column that says who a row is about, for each table about persons.
    who: dict[str, str] = field(default_factory=dict)
    #: How a table or view that is made of one of them is made.
    made: dict[str, str] = field(default_factory=dict)
    #: Those that may hold persons, and that nothing says more about.
    unknown: set[str] = field(default_factory=set)

    @property
    def names(self) -> list[str]:
        """What a row's persons are called in the query, one for each table: the same person is known by another column in the next."""
        return [f"_persons_{i}" for i in range(len(self.who))]


def behind(conn, project_dir: Path | None, snapshot: Any, relations: set[tuple[str, str]]) -> Behind:
    """:class:`Behind` for ``relations`` and all they are made from. ``snapshot`` is :func:`hidden.page_snapshot`'s."""
    from havn.engine.ai.gate import person_column
    from havn.engine.governance.catalog import _project_models

    out, models = Behind(), _project_models(project_dir)
    for key in sorted(relations):
        name = ".".join(key)
        if key in snapshot.about_people and (column := person_column(conn, *key)):
            out.who[name] = column
            continue
        view, model = snapshot.catalog.views.get(key), models.get(name)
        sql = view.query if view else model.query if model and not model.is_python else None
        leads = bool(snapshot.behind(key) & snapshot.about_people)
        if sql and leads:
            out.made[name] = sql
        elif leads or (not sql and key[0] not in ("landing", "bronze") and key not in snapshot.about_people and not _loaded(snapshot, key)):
            out.unknown.add(name)
    return out


def _loaded(snapshot: Any, key: tuple[str, str]) -> bool:
    """Whether what a table was made from is on record, so that no persons behind it means that there are none."""
    return bool((snapshot.lineage.get(key) or {}).get("traced"))


def followed(sql: str, known: Behind) -> tuple[Any, bool]:
    """``sql`` with the persons of each row in columns of their own, and whether there are any."""
    import sqlglot
    from sqlglot import exp

    tree = sqlglot.parse_one(sql, read="duckdb")
    if not isinstance(tree, exp.Query):
        raise Unknown("not a query")
    return tree, bool(_follow(tree, known, {}, frozenset()))


def count(known: Behind, table: str, *, over: bool = False) -> str:
    """The SQL for how many persons are in the columns of ``table``, by the table about them that tells the fewest apart, and 0 for none.

    A share of a total has everybody behind the total too, so the fewest is the number to go by. With ``over`` it is of
    all the rows together. Rows that do not say who they are about are of one person at most.
    """
    each = [f"{quote_identifier(table)}.{quote_identifier(c)}" for c in known.names]
    each = [f"list_distinct({f'flatten(list(coalesce({c}, [])))' if over else f'coalesce({c}, [])'})" for c in each]
    many = [f"nullif(greatest(len({c}) - CAST(list_contains({c}, '') AS INTEGER), least(len({c}), 1)), 0)" for c in each]
    return f"coalesce(least({', '.join([*many, 'NULL'])}), 0)" if many else "0"


def _follow(node: Any, known: Behind, ctes: dict[str, set[str]], seen: frozenset) -> set[str]:
    """Adds the columns to ``node``, and says which tables about persons they are from."""
    from sqlglot import exp

    but = "except_" if "except_" in exp.Star.arg_types else "except"
    if isinstance(node, exp.Subquery):
        return _follow(node.this, known, ctes, seen)
    if with_ := node.args.get("with_") or node.args.get("with"):
        if with_.args.get("recursive"):
            raise Unknown("a query that reads itself")
        ctes = dict(ctes)
        for cte in with_.expressions:
            ctes[cte.alias.lower()] = _follow(cte.this, known, ctes, seen)
    if isinstance(node, exp.Union):
        return _follow(node.left, known, ctes, seen) | _follow(node.right, known, ctes, seen)
    if not isinstance(node, exp.Select) or node.args.get("pivots"):
        raise Unknown(type(node).__name__)

    found: dict[str, list] = {}
    from_ = node.args.get("from_") or node.args.get("from")
    joins = node.args.get("joins") or []
    if any(j.method == "NATURAL" for j in joins):
        raise Unknown("a join on whatever is alike")
    sources = [*([from_.this] if from_ else []), *(j.this for j in joins if j.kind not in ("SEMI", "ANTI"))]
    # What only decides which rows there are, and what is read inside a column.
    chosen_by = [j.this for j in joins if j.kind in ("SEMI", "ANTI")] + [x for x in (node.args.get("where"), node.args.get("qualify")) if x is not None]
    chosen_by = [x for x in chosen_by if _persons_in(x, known, ctes)]
    of_all: set[str] = set()
    for x in (*node.expressions, node.args.get("having"), *(j.args.get("on") for j in joins)):
        inside = [q for q in x.find_all(exp.Subquery) if _persons_in(q, known, ctes)] if x is not None else []
        if not all(_of_everybody(q.this) for q in inside) or (not inside and x is not None and _persons_in(x, known, ctes)):
            raise Unknown("persons in a query inside a column")
        of_all |= {_relation(q.this.find(exp.Table)) for q in inside}
    read = {}
    for source in sources:
        name = source.alias_or_name
        persons = _source(source, known, ctes, seen)
        if persons is None:
            if _persons_in(source, known, ctes):
                raise Unknown("persons in something else than a table")
            continue
        read[name.lower()] = name
        for table in persons:
            found.setdefault(table, []).append(name)

    keys = []
    if chosen_by and not found:
        for i, (value, listed) in enumerate(_chosen_from(node, known, ctes)):
            name, key = f"_chosen_{i}", f"_key_{i}"
            for table in (persons := _join_chosen(node, value, listed, name, key, known, ctes, seen)):
                found.setdefault(table, []).append(name)
            if persons:
                keys.append(key)
        if not found:
            raise Unknown("persons only in what the rows are chosen by")
    if of_all and not found:
        raise Unknown("persons only in a query inside a column")
    if any(len(names) > 4 for names in found.values()):
        raise Unknown("the same persons in too many places")

    for star in [e for e in node.expressions if e.is_star]:
        whole = star.this if isinstance(star, exp.Column) else star
        if not isinstance(whole, exp.Star) or (isinstance(star, exp.Column) and star.table.lower() not in read) or not (read or keys):
            continue
        whole.set(but, [*(whole.args.get(but) or []), *(exp.column(c) for c in (*known.names, *(keys if not isinstance(star, exp.Column) else [])))])

    if distinct := node.args.get("distinct"):
        if distinct.args.get("on") or node.args.get("group"):
            raise Unknown("one of several rows")
        node.set("distinct", None)
        node.set("group", exp.Group(all=True))
    adds_up = bool(node.args.get("group")) or any(
        a.find_ancestor(exp.Window, exp.Select) is node for part in (*node.expressions, node.args.get("having")) if part is not None
        for a in part.find_all(exp.AggFunc))
    for table, column in zip(known.who, known.names):
        lists = [f'coalesce("{name}"."{column}", [])' for name in found.get(table, [])]
        persons = _fewest(lists) if lists else "CAST(NULL AS VARCHAR[])"
        if adds_up and lists:
            persons = f"list_distinct(flatten(list({persons})))"
        node.append("expressions", _alias(persons, column))
    return set(found)


def _of_everybody(query: Any) -> bool:
    """Whether ``query`` is one figure over every row of one table, such as its newest date: that is about nobody more than another."""
    from sqlglot import exp

    if not isinstance(query, exp.Select) or len(query.expressions) != 1 or not query.expressions[0].find(exp.AggFunc):
        return False
    said = {k for k, v in query.args.items() if v}
    return said <= {"expressions", "from_", "from", "kind"} and len(list(query.find_all(exp.Table))) == 1 and isinstance(
        (query.args.get("from_") or query.args.get("from")).this, exp.Table) and not query.find(exp.Filter)


def _chosen_from(node: Any, known: Behind, ctes: dict[str, set[str]]) -> list[tuple[Any, Any]]:
    """``(value, query)`` for each ``value IN (query)`` about persons that every row of ``node`` has to pass."""
    from sqlglot import exp

    where = node.args.get("where")
    if where is None:
        return []
    every = where.this.flatten() if isinstance(where.this, exp.And) else [where.this]
    asked = [(one.this, one.args.get("query")) for one in (e.unnest() for e in every) if isinstance(one, exp.In)]
    return [(value, query.unnest()) for value, query in asked
            if query is not None and isinstance(query.unnest(), exp.Select) and len(query.unnest().expressions) == 1
            and not query.unnest().is_star and _persons_in(query, known, ctes)]


def _join_chosen(node: Any, value: Any, listed: Any, name: str, key: str, known: Behind, ctes: dict[str, set[str]], seen: frozenset) -> set[str]:
    """Joins to ``node`` whom each value in the list stands for, with one row for each value. Says which tables they are from."""
    from sqlglot import exp

    inner = listed.copy()
    inner.set("expressions", [exp.alias_(inner.expressions[0].unalias(), key)])
    inner.set("order", None)
    persons = _follow(inner, known, ctes, seen)
    if persons:
        columns = [f"list_distinct(flatten(list(coalesce({c}, [])))) AS {c}" for c in known.names]
        one_each = exp.select(key, *columns, dialect="duckdb").from_(inner.subquery("_listed")).group_by(key)
        node.join(one_each.subquery(name), on=exp.EQ(this=value.copy(), expression=exp.column(key, table=name)), copy=False)
    return persons


def _fewest(lists: list[str]) -> str:
    """The shortest of ``lists`` that has somebody in it: beside a row, a total of everybody says nothing more of whom it is about."""
    first, *rest = lists
    if not rest:
        return first
    other = _fewest(rest)
    return f"CASE WHEN len({first}) = 0 OR (len({other}) > 0 AND len({other}) < len({first})) THEN {other} ELSE {first} END"


def _persons_in(node: Any, known: Behind, ctes: dict[str, set[str]]) -> bool:
    """Whether a table that persons can be behind is read anywhere in ``node``."""
    from sqlglot import exp

    # An empty set stands for a query already followed to nobody.
    return any(bool(ctes[t.name.lower()]) if not t.db and t.name.lower() in ctes else _relation(t) in (known.who.keys() | known.made.keys() | known.unknown)
               for t in node.find_all(exp.Table))


def _relation(table: Any) -> str:
    return f"{table.db or 'main'}.{table.name}".lower()


def _source(source: Any, known: Behind, ctes: dict[str, set[str]], seen: frozenset) -> set[str] | None:
    """The persons a query gets from one of the things it reads, which is changed to bring them. None for one that has no such columns."""
    import sqlglot
    from sqlglot import exp

    if isinstance(source, exp.Subquery):
        if not isinstance(source.this, exp.Query) or source.args.get("pivots"):
            raise Unknown("a join in parentheses")
        return _follow(source.this, known, ctes, seen)
    if not isinstance(source, exp.Table) or not isinstance(source.this, exp.Identifier):
        return None
    if not source.db and source.name.lower() in ctes:
        return ctes[source.name.lower()]
    relation = _relation(source)
    if source.args.get("pivots") and (relation in known.who or relation in known.made):
        raise Unknown("a pivot")
    if relation in known.unknown or relation in seen:
        raise Unknown(relation)
    if relation in known.who:
        whose = exp.column(known.who[relation], quoted=True).sql(dialect="duckdb")
        columns = [f"[coalesce(CAST({whose} AS VARCHAR), '')] AS {c}" if table == relation else f"CAST(NULL AS VARCHAR[]) AS {c}"
                   for table, c in zip(known.who, known.names)]
        inner, persons = sqlglot.parse_one(f"SELECT *, {', '.join(columns)} FROM {exp.table_(source.name, db=source.db, quoted=True).sql(dialect='duckdb')}",
                                           read="duckdb"), {relation}
    elif relation in known.made:
        inner = sqlglot.parse_one(known.made[relation], read="duckdb")
        persons = _follow(inner, known, {}, seen | {relation})
    else:
        return None
    source.replace(inner.subquery(source.alias_or_name))
    return persons


def _alias(sql: str, name: str) -> Any:
    import sqlglot
    from sqlglot import exp

    return exp.alias_(sqlglot.parse_one(sql, read="duckdb"), name)

"""The one line of SQL a number comes from, such as ``LENGTH(city)``. It is shown and never run from here."""

from __future__ import annotations

#: How many tables down a column is followed while they only hand it on.
FOLLOWED = 12


def _projection(tree, column: str):
    """``(expression, table)``: what ``column`` is in ``tree``, and the one table it reads when that is only another column."""
    from sqlglot import exp

    if not isinstance(tree, exp.Select):
        return None, None
    source = tree.args.get("from_") or tree.args.get("from")
    tables = {t.alias_or_name.lower(): t for t in [source.this if source else None, *(j.this for j in tree.args.get("joins") or [])] if isinstance(t, exp.Table)}
    found = next((e.unalias() for e in tree.expressions if e.alias_or_name.lower() == column.lower()), None)
    if found is None and len(tables) == 1 and any(isinstance(e, exp.Star) for e in tree.expressions):
        found = exp.column(column)
    if not isinstance(found, exp.Column):
        return found, None
    table = tables.get(found.table.lower()) if found.table else next(iter(tables.values())) if len(tables) == 1 else None
    return found, table


def line(measure: str, model: str, known: list) -> str:
    """How the number is worked out, in one line: ``measure`` itself, or what its column is where a table worked it out first."""
    import sqlglot
    from sqlglot import exp

    try:
        asked = sqlglot.parse_one(measure, read="duckdb")
        inner = asked.this if isinstance(asked, exp.AggFunc) else asked
        if isinstance(inner, exp.Column):
            by_name = {m.full_name.lower(): m for m in known}
            column, name = inner.name, model.lower()
            for _ in range(FOLLOWED):
                m = by_name.get(name)
                if m is None or getattr(m, "python", None) is not None:
                    break
                tree = sqlglot.parse_one(m.query, read="duckdb")
                within = {c.alias.lower(): c.this for c in tree.find_all(exp.CTE)}
                found, table = _projection(tree, column)
                while table is not None and not table.db and table.name.lower() in within:
                    found, table = _projection(within[table.name.lower()], found.name)
                if found is None:
                    break
                if not isinstance(found, exp.Column):
                    asked = found.copy()
                    break
                if table is None:
                    break
                column, name = found.name, f"{table.db}.{table.name}".lower()
        # One table's short name before each column says nothing outside its query.
        for c in asked.find_all(exp.Column):
            c.set("table", None)
        return asked.sql(dialect="duckdb", comments=False)
    except sqlglot.errors.SqlglotError:
        return " ".join(measure.split())

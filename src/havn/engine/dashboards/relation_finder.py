"""Relations havn suggests: from the joins in the models, from what their columns are made of, and from keys and names.

Each one is tried on the data before it is suggested, as the person who asks: nothing is turned on here.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any

from havn.engine.dashboards.relations import Relations, origin, split
from havn.engine.utils import quote_identifier, quote_relation

logger = logging.getLogger("havn.engine.dashboards.relation_finder")

#: Names of columns that say which row is meant.
_KEY = re.compile(r"(^|_)(id|no|nr|num|number|nummer|code|kode|key|guid|uuid|sku|ean)$|(nummer|kode|number|_id)$", re.IGNORECASE)
_TEXT = re.compile(r"VARCHAR|CHAR|TEXT|UUID", re.IGNORECASE)
_COUNTED = re.compile(r"VARCHAR|CHAR|TEXT|UUID|INT", re.IGNORECASE)
#: So many of the values have to be there on the one side.
ENOUGH = 0.9
MOST_TABLES = 300
_LAYERS = ("gold", "silver", "bronze")


def _quoted(column: str) -> tuple[str, str]:
    table, name = split(column)
    return quote_relation(table), quote_identifier(name)


class Finder:
    """``read`` runs a query for whoever asks and gives its first row, or None when it may not be read."""

    def __init__(self, columns: dict[str, dict[str, str]], queries: dict[str, str], read: Callable[[str], tuple | None]) -> None:
        #: ``{table: {column: type}}`` in lower case, and the SQL of the models.
        self.columns, self.queries, self.read = columns, queries, read
        self._from: dict[str, tuple[str, str] | None] = {}
        self._stats: dict[str, tuple[int, int, int] | None] = {}
        self.catalog = {t: list(c) for t, c in columns.items()}

    def before(self, column: str) -> list[str]:
        """What ``column`` is a copy of, the nearest first."""
        out: list[str] = []
        at = column
        while at not in out:
            if at != column:
                out.append(at)
            if at not in self._from:
                table, name = split(at)
                self._from[at] = origin(self.queries[table], name, self.catalog) if table in self.queries else None
            found = self._from[at]
            if found is None or len(out) > 12:
                break
            at = ".".join(found)
        return out

    def stats(self, column: str) -> tuple[int, int, int] | None:
        """``(rows, rows with a value, different values)``."""
        if column not in self._stats:
            table, name = _quoted(column)
            got = self.read(f"SELECT count(*), count({name}), count(DISTINCT {name}) FROM {table}")
            self._stats[column] = tuple(int(v) for v in got) if got else None
        return self._stats[column]

    def unique(self, column: str) -> bool:
        got = self.stats(column)
        return got is not None and got[0] > 1 and got[0] == got[1] == got[2]

    def joined(self) -> set[frozenset[str]]:
        """The pairs of columns the models join tables by."""
        import sqlglot
        from sqlglot import exp

        out: set[frozenset[str]] = set()
        for query in self.queries.values():
            try:
                tree = sqlglot.parse_one(query, read="duckdb")
            except sqlglot.errors.SqlglotError:
                continue
            for select in tree.find_all(exp.Select):
                here = [select.args.get("from_") or select.args.get("from"), *(select.args.get("joins") or [])]
                names = {(n.this.alias or n.this.name).lower(): f"{n.this.db}.{n.this.name}".lower()
                         for n in here if n is not None and isinstance(n.this, exp.Table) and n.this.db}

                def full(c: Any) -> str | None:
                    if not isinstance(c, exp.Column):
                        return None
                    if c.table:
                        return f"{names[c.table.lower()]}.{c.name.lower()}" if c.table.lower() in names else None
                    having = [t for t in names.values() if c.name.lower() in self.columns.get(t, {})]
                    return f"{having[0]}.{c.name.lower()}" if len(having) == 1 else None

                for join in select.args.get("joins") or []:
                    for eq in join.args["on"].find_all(exp.EQ) if join.args.get("on") else []:
                        a, b = full(eq.this), full(eq.expression)
                        if a and b and split(a)[0] != split(b)[0]:
                            out.add(frozenset((a, b)))
                    for shared in join.args.get("using") or []:
                        having = [f"{t}.{shared.name.lower()}" for t in names.values() if shared.name.lower() in self.columns.get(t, {})]
                        out |= {frozenset((a, b)) for a in having for b in having if a < b}
        return out

    def find(self, known: Relations) -> dict[str, list[dict]]:
        """``{"relations": [{many, one, why, rows, filled, values, missing, columns}], "columns": [{column, of}]}`` that are not in ``known``."""
        tables = [t for t in sorted(self.columns, key=lambda t: (_LAYERS.index(t.split(".")[0]) if t.split(".")[0] in _LAYERS else len(_LAYERS), t))
                  if not t.startswith(("landing.", "_", "information_schema.", "pg_catalog."))][:MOST_TABLES]
        joined = self.joined()
        by_join: dict[str, set[str]] = {}
        for pair in joined:
            a, b = pair
            by_join.setdefault(a, set()).add(b)
            by_join.setdefault(b, set()).add(a)
        keyed = [f"{t}.{c}" for t in tables for c, kind in self.columns[t].items()
                 if _COUNTED.search(kind) and (_KEY.search(c) or f"{t}.{c}" in by_join)]
        copies = {c: [c, *self.before(c)] for c in keyed}
        ones = [c for c in keyed if self.unique(c)]
        have = {(r.many.lower(), r.one.lower()) for r in known.relations}
        found: list[dict] = []
        for many in keyed:
            table, name = split(many)
            if (self.stats(many) or (0, 0, 0))[2] < 1:
                continue
            tried: list[tuple[tuple, dict]] = []
            for one in ones:
                other, key = split(one)
                if other == table:
                    continue
                if one in copies[many] or many in copies[one]:
                    why = "made" if one in copies[many] and not self.unique(many) else None
                elif any(b in by_join.get(a, ()) for a in copies[many] for b in copies[one]):
                    why = "join"
                elif (key == name and name != "id") or (_KEY.search(name) and key in ("id", "key") and name == f"{_single(other)}_{key}"):
                    why = "name"
                else:
                    why = None
                if why is None or (self.unique(many) and why != "join"):
                    continue
                if missing := self._missing(many, one):
                    values, gone = missing
                    if values and gone <= values * (1 - ENOUGH):
                        order = (("join", "made", "name").index(why), gone, -len(self.columns[other]))
                        tried.append((order, {"many": many, "one": one, "why": why, "values": values, "missing": gone,
                                              "rows": self.stats(many)[0], "filled": self.stats(many)[1]}))
            if tried and (best := min(tried, key=lambda x: x[0])[1]) and (best["many"], best["one"]) not in have:
                found.append(best)
        # An order has both an id and a number: one of them is enough, and two ways to the same table are one too many.
        best_of: dict[tuple[str, str], dict] = {}
        for f in sorted(found, key=lambda f: (("join", "made", "name").index(f["why"]), f["missing"])):
            best_of.setdefault((split(f["many"])[0], split(f["one"])[0]), f)
        held = {(split(m)[0], split(o)[0]): split(o)[1] for m, o in have}
        found = [f for f in found if split(f["one"])[1] == held.get(
            (pair := (split(f["many"])[0], split(f["one"])[0])), split(best_of[pair]["one"])[1])]
        # The one side first: two tables with one row each for a customer are not each other's many side.
        pairs = {(f["many"], f["one"]) for f in found} | have
        found = [f for f in found if (f["one"], f["many"]) not in pairs or f["many"] > f["one"]]
        same = self._same_columns(tables, [*pairs], known)
        for f in found:
            f["columns"] = {a: b for a, b in same.items() if split(a)[0] == split(f["many"])[0] and split(b)[0] == split(f["one"])[0]}
        taken = {a for f in found for a in f["columns"]}
        return {"relations": found, "columns": [{"column": a, "of": b} for a, b in same.items() if a not in taken]}

    def _missing(self, many: str, one: str) -> tuple[int, int] | None:
        """``(different values on the many side, how many of them the one side has not got)``."""
        (table, name), (other, key) = _quoted(many), _quoted(one)
        if ("INT" in self._type(many).upper()) != ("INT" in self._type(one).upper()):
            return None
        got = self.read(f"SELECT count(*), count(*) FILTER (WHERE v NOT IN (SELECT {key} FROM {other} WHERE {key} IS NOT NULL)) "
                        f"FROM (SELECT DISTINCT {name} AS v FROM {table} WHERE {name} IS NOT NULL)")
        return (int(got[0]), int(got[1])) if got else None

    def _type(self, column: str) -> str:
        table, name = split(column)
        return self.columns.get(table, {}).get(name, "")

    def _same_columns(self, tables: list[str], pairs: list[tuple[str, str]], known: Relations) -> dict[str, str]:
        """The columns of words that are copies of a column on a one side."""
        one_sides = {split(one)[0] for _, one in pairs}
        keys = {c for pair in pairs for c in pair}
        have = {a.lower() for a in known.columns}
        out: dict[str, str] = {}
        for table in tables:
            for name, kind in self.columns[table].items():
                column = f"{table}.{name}"
                if column in keys or column in have or not _TEXT.search(kind) or table in one_sides:
                    continue
                if of := next((b for b in self.before(column) if split(b)[0] in one_sides and b not in keys), None):
                    out[column] = of
        return out


def _single(table: str) -> str:
    """``customer`` for ``bronze.acc_customers``."""
    last = table.rsplit(".", 1)[-1].rsplit("_", 1)[-1]
    return last[:-3] + "y" if last.endswith("ies") else last[:-1] if last.endswith("s") and not last.endswith("ss") else last


def suggest(conn, project_dir, identity, known: Relations, config=None) -> dict[str, list[dict]]:
    """What :meth:`Finder.find` gives for the project, read as ``identity``."""
    from havn.config import load_project
    from havn.engine.governed_query import GovernedQueryError, run_governed_query
    from havn.engine.transform import discover_all_models

    columns: dict[str, dict[str, str]] = {}
    for table, name, kind in conn.execute(
        "SELECT lower(table_schema || '.' || table_name), lower(column_name), data_type FROM information_schema.columns "
        "WHERE table_catalog = current_database() ORDER BY table_schema, table_name, ordinal_position"
    ).fetchall():
        columns.setdefault(table, {})[name] = kind
    queries = {m.full_name.lower(): m.query for m in discover_all_models(project_dir, config or load_project(project_dir)) if m.query}

    def read(sql: str) -> tuple | None:
        try:
            got = run_governed_query(conn, sql, identity, timeout_s=10, row_cap=1, task_label="relations")
        except GovernedQueryError as e:
            logger.debug("Not looked at for a relation: %s", e)
            return None
        return None if got.get("masked") or not got["rows"] else tuple(got["rows"][0])

    return Finder(columns, queries, read).find(known)

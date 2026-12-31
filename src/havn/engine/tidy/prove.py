"""Whether a merge changes anything: every model it touches is built both ways, and the rows are held against each other.

Both are built from what bronze holds at the same moment, so a table that was last built yesterday does not look like
a difference. The tables are temporary, and nothing of the warehouse is written to.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from typing import Any

import duckdb

from havn.engine.sql_rewrite import rewrite_table_refs
from havn.engine.transform import build_dag, resolve_query
from havn.engine.used_by import downstream_of
from havn.engine.utils import quote_identifier

SECONDS = 180.0
_LOOSE = ("DOUBLE", "FLOAT")


class CannotBuild(Exception):
    """A model does not build. ``message`` is the database's own words, for whoever wrote the model."""

    def __init__(self, model: str, message: str) -> None:
        super().__init__(f"{model}: {message}")
        self.model, self.message = model, message


@contextmanager
def time_limit(conn: Any, seconds: float):
    timer = threading.Timer(seconds, conn.interrupt)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()


class Built:
    """Some models of a project, each built as a temporary table."""

    def __init__(self, conn: Any, models: Iterable[Any], names: set[str]) -> None:
        self.conn, self._tag = conn, uuid.uuid4().hex[:6]
        self.at: dict[str, str] = {}
        ordered = build_dag(list(models))
        known = {m.full_name: m for m in ordered}
        for i, m in enumerate(ordered):
            if m.full_name.lower() not in names or m.materialized == "ephemeral":
                continue
            query = resolve_query(m, known, self.reading).replace("{this}", m.full_name)
            self._make(m.full_name, f"_tidy_{self._tag}_{i}", query)

    def reading(self, sql: str) -> str:
        """The query with the tables that were built here in place of the ones in the warehouse."""
        return rewrite_table_refs(sql, self.at) if self.at else sql

    def _make(self, name: str, table: str, query: str) -> None:
        try:
            self.conn.execute(f"CREATE TEMP TABLE {table} AS\n{query}")
        except duckdb.Error as e:
            raise CannotBuild(name, str(e)) from e
        self.at[name.lower()] = f"temp.main.{table}"

    def ask(self, name: str, sql: str) -> None:
        """Keep what ``sql`` returns as if it were the model ``name``."""
        self._make(name, f"_tidy_{self._tag}_q{len(self.at)}", self.reading(sql))

    def drop(self) -> None:
        for table in self.at.values():
            self.conn.execute(f"DROP TABLE IF EXISTS {table}")


def _columns(conn: Any, table: str) -> dict[str, str]:
    return {str(r[0]).lower(): str(r[1]) for r in conn.execute(f"DESCRIBE {table}").fetchall()}


def _list(columns: dict[str, str]) -> str:
    """The columns by name. A sum of decimals in binary depends on the order it was added up in."""
    return ", ".join(
        f"round({quote_identifier(c)}, 6)" if t in _LOOSE else quote_identifier(c) for c, t in sorted(columns.items())
    )


def difference(conn: Any, was: str, now: str) -> dict[str, Any] | None:
    """How the rows of ``now`` differ from those of ``was``, or None when they are the same. Never what they hold."""
    a, b = _columns(conn, was), _columns(conn, now)
    if a != b:
        return {
            "missing_columns": sorted(set(a) - set(b)),
            "new_columns": sorted(set(b) - set(a)),
            "other_types": {c: [a[c], b[c]] for c in sorted(set(a) & set(b)) if a[c] != b[c]},
        }
    gone, new = (
        conn.execute(
            f"SELECT count(*) FROM (SELECT {_list(a)} FROM {x} EXCEPT ALL SELECT {_list(a)} FROM {y})"
        ).fetchone()[0]
        for x, y in ((was, now), (now, was))
    )
    if not gone and not new:
        return None
    return {
        "rows_before": _rows(conn, was),
        "rows_after": _rows(conn, now),
        "rows_not_there_after": gone,
        "rows_not_there_before": new,
        "columns_that_differ": _which(conn, was, now, a),
    }


def _rows(conn: Any, table: str) -> int:
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def _which(conn: Any, was: str, now: str, columns: dict[str, str]) -> list[str]:
    """The columns whose own values are not the same ones. None when only how they go together differs."""
    out = []
    for c, t in columns.items():
        one = _list({c: t})
        if conn.execute(
            f"SELECT 1 FROM (SELECT {one} FROM {was} EXCEPT ALL SELECT {one} FROM {now}) UNION ALL "
            f"SELECT 1 FROM (SELECT {one} FROM {now} EXCEPT ALL SELECT {one} FROM {was}) LIMIT 1"
        ).fetchone():
            out.append(c)
    return out


def held_against(
    conn: Any,
    before: list,
    after: list,
    changed: set[str],
    stands_for: dict[str, str],
    *,
    check: Callable[[], None] = lambda: None,
    seconds: float = SECONDS,
) -> dict[str, dict[str, Any] | None]:
    """``{model: difference}`` for every model of ``before`` that is ``changed``, or made from one that is.

    ``stands_for`` has a query on the models of ``after`` for each model that is not there any more.
    """
    until = time.monotonic() + seconds
    touched = changed | {n.lower() for n in downstream_of(before, changed)}
    new = {m.full_name.lower() for m in after} - {m.full_name.lower() for m in before}
    was = now = None
    try:
        with time_limit(conn, seconds):
            was = Built(conn, before, touched)
            check()
            now = Built(conn, after, touched | new)
            out: dict[str, dict[str, Any] | None] = {}
            for name in list(was.at):
                check()
                if name in stands_for:
                    now.ask(f"was {name}", stands_for[name])
                there = now.at.get(f"was {name}") or now.at.get(name)
                out[name] = difference(conn, was.at[name], there) if there else {"gone": True}
            return out
    except duckdb.InterruptException as e:
        raise TimeoutError(f"more than {round(time.monotonic() - until + seconds)} seconds") from e
    finally:
        for built in (was, now):
            if built is not None:
                built.drop()

"""What a source says its own totals are, held against the rows that were loaded from it.

Every other check compares an answer with rows that are here, and cannot see that some never came. An accounting
system also gives the change on each account, which it has added up itself. When the two agree, everything that is
posted has arrived.

A connector calls :func:`keep` in the end of a load, with the source's figures by period and key. What had been
loaded then is kept beside them. A load that did not compare leaves the last comparison standing, and it no longer
counts: :func:`standing` sees by the fingerprint that the rows are others.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import duckdb

from havn.clock import stamp
from havn.engine.database import ensure_meta_table, meta_column_exists
from havn.engine.utils import quote_identifier, quote_text

#: ``{(first day of the period, key): amount}``
Totals = dict[tuple[date, str], Decimal]


@dataclass(frozen=True)
class Added:
    """Which columns of a loaded table the source's totals are the sums of. A period is a month."""

    table: str
    day: str
    key: str
    amount: str


@dataclass(frozen=True)
class Difference:
    period: date
    key: str
    name: str | None
    stated: Decimal
    loaded: Decimal


@dataclass(frozen=True)
class Standing:
    """How a loaded table compares with its source. ``problem`` is set when nothing is known about the rows of today:
    ``changed`` when they were loaded without a comparison, or what the source answered."""

    table: str
    source: str
    first: date
    #: The day after the last one.
    end: date
    at: str | None
    problem: str | None
    keys: int
    #: The columns it was compared by.
    columns: tuple[str, ...]
    #: The largest one first.
    differences: list[Difference]

    @property
    def status(self) -> str:
        return "unknown" if self.problem else "differs" if self.differences else "agrees"


def _relation(table: str) -> str:
    return ".".join(quote_identifier(p) for p in table.split(".", 1))


def _fingerprint(conn: duckdb.DuckDBPyConnection, of: Added) -> str:
    """The same for the same rows in any order, as far as the totals go."""
    of_row = ", ".join(quote_identifier(c) for c in (of.day, of.key, of.amount))
    return "{}:{}".format(
        *conn.execute(f"SELECT COUNT(*), CAST(SUM(hash({of_row})) AS VARCHAR) FROM {_relation(of.table)}").fetchone()
    )


def loaded(conn: duckdb.DuckDBPyConnection, of: Added, first: date, end: date) -> Totals:
    """The sums of what is in the table, for the days from ``first`` up to, not including, ``end``."""
    day, key, amount = (quote_identifier(c) for c in (of.day, of.key, of.amount))
    rows = conn.execute(
        f"SELECT CAST(date_trunc('month', {day}) AS DATE), "
        f"CAST({key} AS VARCHAR), CAST(SUM({amount}) AS DECIMAL(24, 2)) "
        f"FROM {_relation(of.table)} WHERE {day} >= ? AND {day} < ? AND {key} IS NOT NULL GROUP BY 1, 2",
        [first, end],
    ).fetchall()
    return {(max(period, first), k): total or Decimal(0) for period, k, total in rows}


def apart(stated: Totals, here: Totals) -> Totals:
    """What the source has more than the table, by period and key. Nothing where the two agree."""
    zero = Decimal(0)
    found = {at: stated.get(at, zero) - here.get(at, zero) for at in stated.keys() | here.keys()}
    return {at: by for at, by in found.items() if abs(by) >= Decimal("0.005")}


def keep(conn: duckdb.DuckDBPyConnection, of: Added, source: str, first: date, end: date, stated: Totals | None,
         names: dict[str, str] | None = None, problem: str | None = None) -> None:
    """Write down how the table compares with ``stated``, or why the source was not compared with.

    ``names`` are what the keys are called.
    """
    ensure_meta_table(conn)
    table = of.table.lower()
    here = loaded(conn, of, first, end) if stated is not None else {}
    for kept in ("control_runs", "control_totals"):
        conn.execute(f"DELETE FROM _havn.{kept} WHERE table_name = ?", [table])
    conn.execute("INSERT INTO _havn.control_runs VALUES (?, ?, ?, ?, ?, ?, ?, now()::TIMESTAMP)",
                 [table, source, first, end, " ".join((of.day, of.key, of.amount)), _fingerprint(conn, of), problem])
    rows = [
        (
            table,
            period,
            key,
            (names or {}).get(key),
            (stated or {}).get((period, key), Decimal(0)),
            here.get((period, key), Decimal(0)),
        )
        for period, key in sorted((stated or {}).keys() | here.keys())
    ]
    for at in range(0, len(rows), 500):
        some = rows[at:at + 500]
        conn.execute(
            f"INSERT INTO _havn.control_totals VALUES {', '.join(['(?, ?, ?, ?, ?, ?)'] * len(some))}",
            [v for row in some for v in row],
        )


def standing(conn: duckdb.DuckDBPyConnection, table: str) -> Standing | None:
    """How ``table`` compares with its source, or None when nobody has compared it."""
    if not meta_column_exists(conn, "control_runs"):
        return None
    name = table.lower()
    run = conn.execute(
        "SELECT source, first_day, end_day, columns, fingerprint, problem, checked_at "
        "FROM _havn.control_runs WHERE table_name = ?",
        [name],
    ).fetchall()
    if not run:
        return None
    source, first, end, columns, fingerprint, problem, at = run[0]
    if not problem:
        try:
            same = _fingerprint(conn, Added(table, *columns.split(" "))) == fingerprint
        except duckdb.Error:  # a column it was compared by is gone
            same = False
        problem = None if same else "changed"
    differences = [] if problem else [Difference(*row) for row in conn.execute(
        "SELECT period, key, name, stated, loaded FROM _havn.control_totals WHERE table_name = ? AND stated <> loaded "
        "ORDER BY abs(stated - loaded) DESC, period, key", [name]).fetchall()]
    keys = conn.execute("SELECT COUNT(DISTINCT key) FROM _havn.control_totals WHERE table_name = ?", [name]).fetchone()[
        0
    ]
    return Standing(name, source, first, end, stamp(at), problem, keys, tuple(columns.split(" ")), differences)


def differences_sql(table: str) -> str:
    """What to run to see every period and key that differs."""
    return ("SELECT period, key, name, stated, loaded, stated - loaded AS missing\nFROM _havn.control_totals\n"
            f"WHERE table_name = {quote_text(table.lower())} AND stated <> loaded\nORDER BY abs(missing) DESC")


def compared(conn: duckdb.DuckDBPyConnection) -> list[str]:
    """The tables that have been held against their source, those that are still here."""
    if not meta_column_exists(conn, "control_runs"):
        return []
    return [
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM _havn.control_runs WHERE table_name IN "
            "(SELECT lower(table_schema || '.' || table_name) FROM information_schema.tables "
            "WHERE table_catalog = current_database()) ORDER BY 1"
        ).fetchall()
    ]


def copy_out(conn: duckdb.DuckDBPyConnection, to: str, tables: list[str]) -> None:
    """Put the comparisons of ``tables`` beside them in the attached database ``to``."""
    if not meta_column_exists(conn, "control_runs"):
        return
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {to}._havn")
    for kept in ("control_runs", "control_totals"):
        conn.execute(
            f"CREATE OR REPLACE TABLE {to}._havn.{kept} AS "
            f"SELECT * FROM _havn.{kept} WHERE list_contains(?, table_name)",
            [_names(tables)],
        )


def copy_in(conn: duckdb.DuckDBPyConnection, of: str, tables: list[str]) -> None:
    """The comparisons of ``tables`` that stand in the attached database ``of``, in the place of those here.

    A table that comes from a file of its own brings along how it compared when it was loaded there.
    """
    if not meta_column_exists(conn, "control_runs"):
        return
    there = {r[0] for r in conn.execute(
        "SELECT table_name FROM duckdb_tables() WHERE database_name = ? AND schema_name = '_havn'", [of]).fetchall()}
    for kept in ("control_runs", "control_totals"):
        conn.execute(f"DELETE FROM _havn.{kept} WHERE list_contains(?, table_name)", [_names(tables)])
        if kept in there:
            conn.execute(
                f"INSERT INTO _havn.{kept} BY NAME SELECT * FROM {of}._havn.{kept} WHERE list_contains(?, table_name)",
                [_names(tables)],
            )


def _names(tables: list[str]) -> list[str]:
    return [t.lower() for t in tables]


def known_differences(conn: duckdb.DuckDBPyConnection, table: str) -> Totals:
    """What differed the last time, which fetching the same months once more did not mend."""
    if not meta_column_exists(conn, "control_totals"):
        return {}
    return {
        (period, key): by
        for period, key, by in conn.execute(
            "SELECT period, key, stated - loaded FROM _havn.control_totals WHERE table_name = ? AND stated <> loaded",
            [table.lower()],
        ).fetchall()
    }

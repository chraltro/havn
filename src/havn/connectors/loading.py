"""What the ingest scripts written by connectors share: retrying, and rows into a table.

A script says where the data is. How it gets into the warehouse without losing
or doubling rows is here, once, so that a correction reaches every script that
is already in a project.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from havn.engine.csv_reader import csv_problem, csv_rows
from havn.engine.secrets import redact
from havn.engine.utils import engine_errors, quote_text

_NUMBERS = ("TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT", "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT",
            "UHUGEINT", "DECIMAL", "FLOAT", "DOUBLE")
_INCOMING = "havn_incoming_rows"
_FETCHED = "havn_fetched_rows"
#: A row can get its time before it can be read, so a load by key begins this long before the last one ended.
_LOOK_BACK_DAYS = 1
DATA_ENDINGS = {"csv": (".csv", ".tsv", ".txt"), "parquet": (".parquet", ".pq"), "json": (".json", ".jsonl", ".ndjson")}


def quoted(name: str, quote: str = '"') -> str:
    """``name`` as an SQL name, whatever is in it."""
    return quote + name.replace(quote, quote * 2) + quote


class _LeavingOut:
    """The warehouse as the script has it, and the columns the script never writes to it."""

    def __init__(self, db: Any, columns: Mapping[str, list[str]]) -> None:
        self._db = db
        self.havn_left_out = {table.lower(): {c.lower() for c in names} for table, names in columns.items()}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._db, name)


def leaving_out(db: Any, columns: Mapping[str, list[str]]) -> Any:
    """``db`` for a script that leaves columns out: ``{table: [column]}``. They are fetched, and never written."""
    return _LeavingOut(db, columns)


def left_out(db: Any, table: str) -> set[str]:
    """The columns of ``table`` the script leaves out, in lower case."""
    return set(getattr(db, "havn_left_out", {}).get(table.lower(), ()))


def _kept(db: Any, query: str, table: str, needed: tuple[str, ...]) -> str:
    """``query`` without the columns to leave out. One that tells the rows apart, or how far a load came, stays."""
    away = left_out(db, table) - {n.lower() for n in needed if n}
    if away:
        away = {name for name, *_ in db.execute(f"SELECT * FROM ({query}) LIMIT 0").description if name.lower() in away}
    return f"SELECT * EXCLUDE ({', '.join(quoted(n) for n in sorted(away))}) FROM ({query})" if away else query


def in_schema(name: str, schema: str, quote: str = '"') -> str:
    """The SQL name of a table that is called ``orders`` in ``schema``, and ``sales.orders`` elsewhere."""
    where, dot, table = name.partition(".")
    return f"{quoted(where if dot else schema, quote)}.{quoted(table if dot else name, quote)}"


def position_store() -> Any:
    """Where connectors keep how far they came."""
    try:
        from havn.engine import cdc
    except ImportError as e:
        raise PermissionError(
            "This connection fetches only new rows, and how far it came is kept where only people without "
            "masks or row policies can read. Let its schedule run it, or somebody without such rules."
        ) from e
    return cdc


def with_retries(work: Callable[[], Any], what: str = "Connection", retries: int = 3) -> Any:
    """``work()``, tried again after 1, 2 and 4 seconds when it fails."""
    for attempt in range(retries + 1):
        try:
            return work()
        except Exception as e:
            if attempt == retries:
                raise
            wait = 2 ** attempt
            print(f"  {what} failed ({redact(str(e))}), retrying in {wait}s... ({attempt + 1}/{retries})")
            time.sleep(wait)


@contextmanager
def attached(db: Any, kind: str, address: str) -> Iterator[str]:
    """Another database, open for reading while the block runs. Gives the name it has in SQL.

    The name is new each time. Everything in the server shares one list of open
    databases, so two scripts with the same name would stand in each other's way.
    """
    alias = f"src_{uuid4().hex[:12]}"
    db.execute(f"INSTALL {kind}; LOAD {kind};")
    with_retries(lambda: db.execute(f"ATTACH {quote_text(address)} AS {alias} (TYPE {kind.upper()}, READ_ONLY)"))
    try:
        yield alias
    finally:
        db.execute(f"DETACH {alias}")


def columns_of(db: Any, schema: str, table: str) -> dict[str, str]:
    """``{column: type}`` of a table in the warehouse, empty when there is no such table."""
    rows = db.execute(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_catalog = current_database() "
        f"AND lower(table_schema) = lower({quote_text(schema)}) AND lower(table_name) = lower({quote_text(table)}) "
        "ORDER BY ordinal_position"
    ).fetchall()
    return {name: kind for name, kind in rows}


@contextmanager
def transaction(db: Any) -> Iterator[None]:
    db.execute("BEGIN TRANSACTION")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


def _wide_enough(db: Any, have: str, comes: str) -> str:
    """The type that holds both, as DuckDB sees it."""
    if have == comes:
        return have
    try:
        both = db.execute(
            f"SELECT column_type FROM (DESCRIBE SELECT NULL::{have} AS x UNION ALL SELECT NULL::{comes})"
        ).fetchone()
        return both[0]
    except engine_errors():
        return "VARCHAR"


def _append(db: Any, query: str, schema: str, table: str, key: tuple[str, ...], *, only_changed: bool = False) -> int:
    target = f"{quoted(schema)}.{quoted(table)}"
    db.execute(f"CREATE OR REPLACE TEMP TABLE {_INCOMING} AS {query}")
    comes = {name: kind for name, kind, *_ in db.execute(f"DESCRIBE {_INCOMING}").fetchall()}
    have = {name.lower(): kind for name, kind in columns_of(db, schema, table).items()}
    for name, kind in comes.items():
        if name.lower() not in have:
            db.execute(f"ALTER TABLE {target} ADD COLUMN {quoted(name)} {kind}")
            continue
        wide = _wide_enough(db, have[name.lower()], kind)
        if wide != have[name.lower()]:
            db.execute(f"ALTER TABLE {target} ALTER COLUMN {quoted(name)} TYPE {wide}")
    if only_changed:
        names = ", ".join(quoted(name) for name in comes)
        db.execute(f"CREATE OR REPLACE TEMP TABLE {_INCOMING} AS "
                   f"SELECT {names} FROM {_INCOMING} EXCEPT SELECT {names} FROM {target}")
    if key and {k.lower() for k in key} <= have.keys() & {name.lower() for name in comes}:
        # As text, since one side may just have become a wider type than the other.
        names = ", ".join(f"{quoted(k)}::VARCHAR" for k in key)
        db.execute(f"DELETE FROM {target} WHERE ({names}) IN (SELECT ({names}) FROM {_INCOMING})")
    db.execute(f"INSERT INTO {target} BY NAME SELECT * FROM {_INCOMING}")
    rows = db.execute(f"SELECT COUNT(*) FROM {_INCOMING}").fetchone()[0]
    db.execute(f"DROP TABLE {_INCOMING}")
    return rows


def _write(db: Any, query: str, schema: str, table: str, *, append: bool, key: str = "", cdc_column: str = "") -> int:
    query = _kept(db, query, table, (key, cdc_column))
    if append and columns_of(db, schema, table):
        return _append(db, query, schema, table, (key,) if key else ())
    target = f"{quoted(schema)}.{quoted(table)}"
    db.execute(f"CREATE OR REPLACE TABLE {target} AS {query}")
    return db.execute(f"SELECT COUNT(*) FROM {target}").fetchone()[0]


def write_rows(
    db: Any, query: str, schema: str, table: str, *, append: bool = False, key: str = "",
    synced: tuple[str, str] | None = None, then: str = "",
) -> int:
    """The rows of ``query`` into a table: added to it, or in place of all it holds.

    Adding matches columns by name, gives the table the columns it lacks, and
    makes a column wider when a value would not fit. With a ``key``, a row that
    comes again replaces the one that is there. ``synced`` is the connector's
    name and how far it came, and ``then`` a last statement; both are kept only
    if the rows are. Returns how many rows came.
    """
    db.execute(f"CREATE SCHEMA IF NOT EXISTS {quoted(schema)}")
    with transaction(db):
        rows = _write(db, query, schema, table, append=append, key=key)
        if synced:
            position_store().update_watermark(db, synced[0], f"{schema}.{table}", "high_watermark", synced[1],
                                              rows_synced=rows)
        if then:
            db.execute(then)
    return rows


def file_rows(db: Any, path: str, kind: str = "csv", *, text: tuple[str, ...] = (), types: Mapping[str, str] | None = None) -> str:
    """The query for a file, or for all the files a pattern finds. Columns are matched by name.

    ``types`` are used in place of what the file seems to hold: ``{"zip_code": "VARCHAR"}`` keeps its zeros.
    """
    types = dict(types or {})
    if kind == "csv":
        text += tuple(name for name, wanted in types.items() if wanted.upper() == "VARCHAR")
        query = csv_rows(db, path, text=text, as_text=tuple(n for n, wanted in types.items() if wanted.upper() == "VARCHAR"))
    else:
        reader = {"parquet": "read_parquet({}, union_by_name=true)", "json": "read_json({}, auto_detect=true, union_by_name=true)"}[kind]
        query = f"SELECT * FROM {reader.format(quote_text(path))}"
    if not types:
        return query
    have = {name.lower(): name for name, *_ in db.execute(f"SELECT * FROM ({query}) LIMIT 0").description}
    missing = [name for name in types if name.lower() not in have]
    if missing:
        raise ValueError(f"The file has no column {', '.join(missing)}. It has {', '.join(have.values())}")
    casts = ", ".join(f"CAST({quoted(have[n.lower()])} AS {wanted}) AS {quoted(have[n.lower()])}" for n, wanted in types.items())
    return f"SELECT * REPLACE ({casts}) FROM ({query})"


def not_loaded(pattern: str, loaded: list[str]) -> None:
    """Name the files a pattern finds that are in no table, since somebody may be waiting for them."""
    folder, _, name = pattern.replace(os.sep, "/").rpartition("/")
    ends = tuple(f"{end}{packed}" for ends in DATA_ENDINGS.values() for end in ends for packed in ("", ".gz", ".zst"))
    new = sorted(f.name for f in Path(folder or "/").glob(name)
                 if f.is_file() and f.name.lower().endswith(ends) and not f.name.startswith(".") and f.name not in loaded)
    if new:
        print(f"Not loaded: {', '.join(new)}. Make the connection again with the same name to choose them.")


def write_csv(db: Any, path: str, schema: str, table: str, *, types: Mapping[str, str] | None = None, **how: Any) -> int:
    """:func:`write_rows` for a CSV file. Raises ValueError with what is wrong with the file.

    A column that is text in the table already stays text, since models may count on it.
    """
    text = tuple(name for name, kind in columns_of(db, schema, table).items() if kind == "VARCHAR")
    try:
        given = {name.lower() for name in types or ()}
        query = file_rows(db, path, text=tuple(name for name in text if name.lower() not in given), types=types)
        return write_rows(db, query, schema, table, **how)
    except engine_errors() as e:
        raise ValueError(csv_problem(e)) from e


def last_sync(db: Any, connector: str, schema: str, table: str) -> str | None:
    """How far the connector came with this table, or None when all of it must be fetched.

    That is also so when somebody dropped the table: only the new rows would come back.
    """
    positions = position_store()
    return positions.get_watermark(db, connector, f"{schema}.{table}") if columns_of(db, schema, table) else None


@contextmanager
def json_rows(records: list) -> Iterator[str]:
    """A query that gives ``records``, a column per field, its type decided by every record."""
    handle, path = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(records, f)
        yield f"SELECT * FROM read_json({quote_text(path)}, format='array', sample_size=-1, maximum_object_size=268435456)"
    finally:
        os.unlink(path)


def _newer_than(name: str, kind: str, mark: str, quote: str) -> str:
    return f" WHERE {quoted(name, quote)} > {_literal(kind, mark)}"


def _now() -> datetime:
    """This moment, in UTC and without a zone, as the warehouse keeps it."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _literal(kind: str, mark: str) -> str:
    return mark if kind.startswith(_NUMBERS) else quote_text(mark)


def _since(db: Any, name: str, kind: str, mark: str, quote: str) -> str:
    """The rows from the last value on, and for a time from a day before it. Those without a value always come."""
    if kind.startswith(("TIMESTAMP", "DATE")):
        earlier = f"({quote_text(mark)}::{kind} - INTERVAL {_LOOK_BACK_DAYS} DAY)::{kind}"
        # All of the result, since rows cannot be handed over while one is half read.
        mark = db.execute(f"SELECT {earlier}::VARCHAR").fetchall()[0][0]
    return f" WHERE ({quoted(name, quote)} >= {_literal(kind, mark)} OR {quoted(name, quote)} IS NULL)"


def _tells_apart(db: Any, query: str, key: tuple[str, ...]) -> None:
    """Refuse rows that ``key`` cannot tell apart, since one would take the place of another."""
    have = {name.lower() for name, *_ in db.execute(f"SELECT * FROM ({query}) LIMIT 0").description}
    missing = [k for k in key if k.lower() not in have]
    if missing:
        raise ValueError(f"it has no column {', '.join(missing)}")
    names, said = ", ".join(quoted(k) for k in key), " and ".join(key)
    empty = " OR ".join(f"{quoted(k)} IS NULL" for k in key)
    if db.execute(f"SELECT 1 FROM ({query}) WHERE {empty} LIMIT 1").fetchone():
        raise ValueError(f"it has rows without {said}, so {said} does not tell the rows apart")
    if db.execute(f"SELECT 1 FROM ({query}) GROUP BY {names} HAVING COUNT(*) > 1 LIMIT 1").fetchone():
        raise ValueError(f"it has several rows with the same {said}, so {said} does not tell the rows apart")


@contextmanager
def _as_query(db: Any, given: Any) -> Iterator[str]:
    """What a read gave, as a query."""
    if isinstance(given, str):
        yield given
        return
    db.register("havn_fetched", given)
    try:
        yield "SELECT * FROM havn_fetched"
    finally:
        db.unregister("havn_fetched")


@dataclass(frozen=True)
class _Sync:
    """How the tables of one connection are kept up to date."""

    connector: str
    cdc_column: str
    key: tuple[str, ...]
    compare_days: int
    quote: str

    def rows_wanted(self, db: Any, schema: str, table: str) -> str:
        """The WHERE clause for what is new, or nothing when all of the table is to be fetched."""
        mark = last_sync(db, self.connector, schema, table) if self.cdc_column else None
        # The name as the source writes it, which some of them insist on.
        found = [(n, k) for n, k in columns_of(db, schema, table).items() if n.lower() == self.cdc_column.lower()]
        if not (mark and found):
            return ""
        if not self.key:
            return _newer_than(*found[0], mark, self.quote)
        compared = position_store().compared_at(db, self.connector, f"{schema}.{table}")
        if compared is None or (self.compare_days and (_now().date() - compared.date()).days >= self.compare_days):
            return ""
        return _since(db, *found[0], mark, self.quote)

    def write(self, db: Any, query: str, schema: str, table: str, where: str) -> int:
        """The rows, and how far the connection came, in one transaction. Returns how many rows were written."""
        name = f"{schema}.{table}"
        compared = None
        if self.cdc_column and self.key:
            # Once, since the source may change between one read and the next.
            db.execute(f"CREATE OR REPLACE TEMP TABLE {_FETCHED} AS {query}")
            query = f"SELECT * FROM {_FETCHED}"
            _tells_apart(db, query, self.key)
            compared = position_store().compared_at(db, self.connector, name) if where else _now()
        with transaction(db):
            if where and self.key:
                kept = _kept(db, query, table, (*self.key, self.cdc_column))
                rows = _append(db, kept, schema, table, self.key, only_changed=True)
            else:
                rows = _write(db, query, schema, table, append=bool(where), cdc_column=self.cdc_column)
            if not self.cdc_column:
                return rows
            if self.cdc_column.lower() not in {n.lower() for n in columns_of(db, schema, table)}:
                raise ValueError(f"it has no column {self.cdc_column}")
            top = db.execute(
                f"SELECT MAX({quoted(self.cdc_column)})::VARCHAR FROM {quoted(schema)}.{quoted(table)}"
            ).fetchone()[0]
            if top is not None:
                position_store().update_watermark(db, self.connector, name, "high_watermark", top,
                                                  rows_synced=rows, compared_at=compared)
        db.execute(f"DROP TABLE IF EXISTS {_FETCHED}")
        return rows


def _sync_table(
    db: Any, source: str, schema: str, table: str, read: Callable[[str, str], Any], how: _Sync,
) -> str:
    where = how.rows_wanted(db, schema, table)
    given = read(source, where)
    said = "" if not where else "new or changed " if how.key else "new "
    if given is None:  # some drivers say this instead of an empty table
        if not where and columns_of(db, schema, table):
            db.execute(f"DELETE FROM {quoted(schema)}.{quoted(table)}")
        return f"0 {said}rows"
    with _as_query(db, given) as query:
        return f"{how.write(db, query, schema, table, where)} {said}rows"


def sync_tables(
    db: Any, tables: Mapping[str, str], schema: str, read: Callable[[str, str], Any], *,
    connector: str, cdc_column: str = "", key: tuple[str, ...] = (), compare_days: int = 7, quote: str = '"',
) -> None:
    """Load each of ``tables``, named ``{name here: name in the source}``.

    ``read(name, where)`` gives the rows as a query or an Arrow table; ``where``
    is empty or a whole WHERE clause. Without a ``cdc_column`` every table is
    replaced. With one, only rows with a higher value than last time are fetched
    and added.

    With a ``key`` too, a row that changed takes the place of the one that is
    here, and a load begins a day before the last one ended, for the rows that
    came late. Neither shows that a row was deleted, so every ``compare_days``
    days (0 for never) the whole table is fetched and put in place of this one.

    A table that fails does not stop the others; the run fails at the end.
    """
    db.execute(f"CREATE SCHEMA IF NOT EXISTS {quoted(schema)}")
    how, failed = _Sync(connector, cdc_column, key, compare_days, quote), []
    for table, source in tables.items():
        try:
            print(f"Loaded {_sync_table(db, source, schema, table, read, how)} into {schema}.{table}")
        except Exception as e:
            print(f"  ERROR loading {source}: {redact(str(e))}")
            failed.append(source)
    if failed:
        raise RuntimeError(f"{len(failed)} of {len(tables)} tables failed to load: {', '.join(failed)}")

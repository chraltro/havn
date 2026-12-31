"""The rows of a unit test: tables made from what the file says, and what came out held up against what should have.

The definitions are read in :mod:`havn.engine.unit_tests`, and the tests are run there.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

import duckdb

from havn.engine.diff import row_hash_expr
from havn.engine.utils import quote_identifier, quote_list

MOCK_PREFIX = "_havn_ut_mock_"
ACTUAL_TABLE = "_havn_ut_actual"
EXPECTED_TABLE = "_havn_ut_expected"
POS_COLUMN = "_havn_ut_pos"
_HASH_COLUMN = "_havn_ut_hash"
_RANK_COLUMN = "_havn_ut_rank"


class UnitTestError(ValueError):
    """A unit test definition is invalid."""


@dataclass
class MockTable:
    """Fixture rows standing in for one upstream table."""

    ref: str                                       # "bronze.customers"
    columns: dict[str, str] = field(default_factory=dict)   # declared name -> type
    rows: list[Any] = field(default_factory=list)  # each a list or a dict

    def to_dict(self) -> dict:
        return {"ref": self.ref, "columns": dict(self.columns), "row_count": len(self.rows)}


@dataclass
class ExpectedRows:
    """The rows a model should produce, and how strictly to compare them."""

    rows: list[Any] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)   # required for list-form rows
    ordered: bool = False
    all_columns: bool = False           # a column the test does not name fails it
    same_as_full_build: bool = False    # the table must hold what building it from nothing would give
    given: bool = True                  # False when only ``same_as_full_build`` is asked for


@dataclass
class Compared:
    """What came of holding the rows up against each other. The names are those of a test's result."""

    status: str
    message: str = ""
    columns: list[str] = field(default_factory=list)
    missing_count: int = 0
    unexpected_count: int = 0
    missing_rows: list[dict] = field(default_factory=list)
    unexpected_rows: list[dict] = field(default_factory=list)


# No leading zeros, no leading '+': those spellings are identifiers, not numbers.
_CSV_INT_RE = re.compile(r"-?(?:0|[1-9][0-9]*)")
_CSV_FLOAT_RE = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")


class CsvText(str):
    """A CSV fixture field, still text.

    Kept as text rather than converted at parse time: the column's type, when
    declared or known from the catalog, decides what it becomes (DuckDB casts
    it on insert), so ``01234`` in a VARCHAR column stays ``01234``. Only a
    column with no known type is inferred from these values (``_infer_type``).
    """

    __slots__ = ()


def _csv_column_type(values: list[str]) -> str:
    """Infer a column type from CSV text: BIGINT, DOUBLE or VARCHAR.

    An integer counts only in its own spelling: ``01234`` or ``+5`` is text
    (a zip code, an account number), since as a BIGINT it would come back as
    ``1234`` and a comparison against the original would never match.
    """
    kind = "BIGINT"
    for text in values:
        if _CSV_INT_RE.fullmatch(text):
            continue
        if not _CSV_FLOAT_RE.fullmatch(text):
            return "VARCHAR"
        kind = "DOUBLE"
    return kind


def create_mock_table(
    conn: duckdb.DuckDBPyConnection,
    table_name: str,
    mock: MockTable,
    catalog: dict[str, list[tuple[str, str]]],
    *,
    warn_narrow: bool = True,
    later: list[Any] = (),
    kind: str = "TEMP TABLE",
) -> list[str]:
    """Create one table for a mocked upstream. Returns warnings.

    ``later`` are rows that are put into it afterwards: they have a say in its columns and are not put in here.
    """
    warnings: list[str] = []
    every = [*mock.rows, *later]
    catalog_cols = catalog.get(mock.ref.lower(), [])
    catalog_types = {c.lower(): t for c, t in catalog_cols}

    if mock.columns:
        columns = list(mock.columns.items())
    elif catalog_cols:
        # No declared columns: take the real table's shape, restricted to the
        # columns the fixture actually supplies so the rows still line up.
        supplied = row_column_names(every)
        if supplied:
            columns = [
                (c, catalog_types.get(c.lower()) or infer_type(every, c))
                for c in supplied
            ]
        else:
            columns = list(catalog_cols)
    else:
        supplied = row_column_names(every)
        if not supplied:
            raise UnitTestError(
                f"mock for {mock.ref} has no columns: declare 'columns:' or use mapping rows"
            )
        columns = [(c, infer_type(every, c)) for c in supplied]

    if catalog_cols and warn_narrow:
        declared = {c.lower() for c, _ in columns}
        narrower = [c for c, _ in catalog_cols if c.lower() not in declared]
        if narrower:
            warnings.append(
                f"mock for {mock.ref} omits {len(narrower)} column(s) present in the warehouse "
                f"({', '.join(narrower[:5])}{'...' if len(narrower) > 5 else ''}); "
                "a SELECT * model is being tested against a narrower table"
            )

    ddl_cols = ", ".join(f'{quote_identifier(name)} {col_type}' for name, col_type in columns)
    conn.execute(f"CREATE {kind} {table_name} ({ddl_cols})")
    insert_mock_rows(conn, table_name, mock, [name for name, _ in columns])
    return warnings


def insert_mock_rows(conn: duckdb.DuckDBPyConnection, table_name: str, mock: MockTable, names: list[str]) -> None:
    """Put the rows of ``mock`` into its table, which has the columns ``names``."""
    values = [_row_values(row, names, mock.ref) for row in mock.rows]
    if values:
        placeholders = ", ".join("?" for _ in names)
        quoted = quote_list(names)
        try:
            conn.executemany(
                f"INSERT INTO {table_name} ({quoted}) VALUES ({placeholders})", values
            )
        except Exception as e:
            raise UnitTestError(f"mock for {mock.ref}: could not insert rows ({e})")


def row_column_names(rows: list[Any]) -> list[str]:
    """Union of mapping-row keys, in first-seen order."""
    names: list[str] = []
    for row in rows:
        if isinstance(row, dict):
            for key in row:
                if key not in names:
                    names.append(str(key))
    return names


def infer_type(rows: list[Any], column: str) -> str:
    """Infer a DuckDB type from the Python values in a column: that of the first, or DOUBLE when only some are whole."""
    csv_values = [
        row.get(column) for row in rows
        if isinstance(row, dict) and isinstance(row.get(column), CsvText)
    ]
    if csv_values:
        return _csv_column_type(csv_values)
    types = [_duckdb_type(v) for row in rows if isinstance(row, dict) and (v := row.get(column)) is not None]
    if set(types) == {"BIGINT", "DOUBLE"}:
        return "DOUBLE"
    return types[0] if types else "VARCHAR"


def _duckdb_type(value: Any) -> str:
    if isinstance(value, bool):
        return "BOOLEAN"
    if isinstance(value, int):
        return "BIGINT"
    if isinstance(value, float):
        return "DOUBLE"
    if isinstance(value, _dt.datetime):
        return "TIMESTAMP"
    if isinstance(value, _dt.date):
        return "DATE"
    return "VARCHAR"


def _row_values(row: Any, names: list[str], label: str) -> list[Any]:
    if isinstance(row, dict):
        unknown = [k for k in row if str(k) not in names]
        if unknown:
            raise UnitTestError(
                f"{label}: row has undeclared column(s) {', '.join(sorted(map(str, unknown)))}"
            )
        return [row.get(name) for name in names]
    if len(row) != len(names):
        raise UnitTestError(
            f"{label}: row has {len(row)} value(s) but the table has {len(names)} column(s)"
        )
    return list(row)


def table_columns(conn: duckdb.DuckDBPyConnection, table: str) -> list[tuple[str, str]]:
    rows = conn.execute(f"DESCRIBE {table}").fetchall()
    return [(r[0], r[1]) for r in rows]


def compare(conn: duckdb.DuckDBPyConnection, query: str, expect: ExpectedRows, sample_limit: int) -> Compared:
    """Run ``query`` and hold its rows up against the expected ones."""
    try:
        conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {ACTUAL_TABLE} AS "
            f"SELECT row_number() OVER () AS {POS_COLUMN}, * "
            f"FROM ({query}) AS _havn_ut_sub"
        )
    except duckdb.Error as e:
        return Compared("error", f"model SQL failed: {e}")

    actual_columns = [c for c in table_columns(conn, ACTUAL_TABLE) if c[0] != POS_COLUMN]
    columns = [c for c, _ in actual_columns]
    expected_columns = _expected_column_names(expect)
    mismatch = _column_mismatch(columns, expected_columns, every=expect.all_columns)
    if mismatch:
        return Compared("fail", mismatch, columns)
    if expected_columns:
        # The test is about the columns it names.
        named = {c.lower() for c in expected_columns}
        for column in columns:
            if column.lower() not in named:
                conn.execute(f"ALTER TABLE {ACTUAL_TABLE} DROP COLUMN {quote_identifier(column)}")
        actual_columns = [c for c in actual_columns if c[0].lower() in named]
        columns = [c for c, _ in actual_columns]

    try:
        lossy = _create_expected_table(conn, expect, actual_columns)
    except UnitTestError as e:
        return Compared("error", str(e), columns)
    except Exception as e:
        return Compared("error", f"could not build expected rows: {e}", columns)

    got = _held_up(conn, columns, sample_limit, ordered=expect.ordered)
    if got.missing_count or got.unexpected_count:
        got.status = "fail"
        got.message = f"{got.missing_count} expected row(s) missing, {got.unexpected_count} unexpected row(s)"
    if lossy:
        # Compared after the cast the rows may well match; the values the
        # test asked for still are not what the model can produce.
        shown = "; ".join(lossy[:5]) + ("; ..." if len(lossy) > 5 else "")
        got.status, got.message = "fail", f"expected value(s) changed by the output type: {shown}"
    return got


def compare_tables(conn: duckdb.DuckDBPyConnection, table: str, full: str, sample_limit: int) -> Compared:
    """Hold what several loads left in ``table`` up against ``full``, the same model built once: columns and rows."""
    left, right = table_columns(conn, table), table_columns(conn, full)
    names = [c for c, _ in left]
    mismatch = _column_mismatch(names, [c for c, _ in right], every=True)
    if mismatch:
        return Compared("fail", f"not the same as a full build: {mismatch}", names)
    built = {c.lower(): t for c, t in right}
    types = [f"{c} is {t} and {built[c.lower()]} in a full build" for c, t in left if t != built[c.lower()]]
    if types:
        return Compared("fail", f"not the same as a full build: {', '.join(types)}", names)
    for made, source in ((ACTUAL_TABLE, table), (EXPECTED_TABLE, full)):
        conn.execute(f"CREATE OR REPLACE TEMP TABLE {made} AS SELECT {quote_list(names)} FROM {source}")
    got = _held_up(conn, names, sample_limit)
    if got.missing_count or got.unexpected_count:
        got.status = "fail"
        got.message = (f"not the same as a full build: {got.missing_count} row(s) missing, "
                       f"{got.unexpected_count} that should not be there")
    return got


def _held_up(
    conn: duckdb.DuckDBPyConnection, columns: list[str], sample_limit: int, *, ordered: bool = False,
) -> Compared:
    missing, unexpected = (_compare_ordered if ordered else _compare_unordered)(conn, columns, sample_limit)
    return Compared("pass", "", columns, missing[0], unexpected[0], missing[1], unexpected[1])


def _expected_column_names(expect: ExpectedRows) -> list[str]:
    if expect.columns:
        return list(expect.columns)
    return row_column_names(expect.rows)


def _column_mismatch(actual: list[str], expected: list[str], *, every: bool) -> str:
    """Why the columns do not fit. One the test does not name counts only when it says ``all_columns: true``."""
    if not expected:
        return ""
    actual_set = {c.lower() for c in actual}
    expected_set = {c.lower() for c in expected}
    if actual_set == expected_set:
        return ""
    only_expected = sorted(expected_set - actual_set)
    only_actual = sorted(actual_set - expected_set) if every else []
    if not only_expected and not only_actual:
        return ""
    parts = []
    if only_expected:
        parts.append(f"expected but not produced: {', '.join(only_expected)}")
    if only_actual:
        parts.append(f"produced but not expected: {', '.join(only_actual)}")
    return "column mismatch (" + "; ".join(parts) + ")"


def _create_expected_table(
    conn: duckdb.DuckDBPyConnection,
    expect: ExpectedRows,
    actual_columns: list[tuple[str, str]],
) -> list[str]:
    """Materialize the expected rows using the actual output's column types.

    Returns the expected values the cast changed (see
    :func:`_lossy_expected_values`); the caller fails the test on any.

    Casting the fixture into the model's own types is what makes
    ``order_count: 1`` compare equal to a BIGINT and ``amount: 5.0`` equal to
    a DECIMAL: the row hash then sees the same string on both sides.
    """
    ddl_cols = ", ".join(f'{quote_identifier(name)} {col_type}' for name, col_type in actual_columns)
    conn.execute(
        f'CREATE OR REPLACE TEMP TABLE {EXPECTED_TABLE} ("{POS_COLUMN}" BIGINT, {ddl_cols})'
    )
    names = [name for name, _ in actual_columns]
    by_lower = {n.lower(): n for n in names}
    values: list[list[Any]] = []
    for position, row in enumerate(expect.rows, start=1):
        if isinstance(row, dict):
            normalized = {}
            for key, value in row.items():
                target = by_lower.get(str(key).lower())
                if target is None:
                    raise UnitTestError(f"expected row references unknown column {key!r}")
                normalized[target] = value
            values.append([position] + [normalized.get(n) for n in names])
        else:
            ordered_names = expect.columns or names
            if len(row) != len(ordered_names):
                raise UnitTestError(
                    f"expected row has {len(row)} value(s) but {len(ordered_names)} column(s)"
                )
            mapping = dict(zip([by_lower.get(c.lower(), c) for c in ordered_names], row))
            values.append([position] + [mapping.get(n) for n in names])

    if values:
        placeholders = ", ".join("?" for _ in range(len(names) + 1))
        try:
            conn.executemany(
                f"INSERT INTO {EXPECTED_TABLE} VALUES ({placeholders})", values
            )
        except Exception as e:
            raise UnitTestError(f"expected rows do not fit the model's output types: {e}")
    return _lossy_expected_values(conn, values, actual_columns)


# Output types an expected number is rounded into without complaint. Floats
# (REAL, DOUBLE) are left out: 0.1 into a REAL is inexact by nature, not a
# sign that the model is wrong.
_EXACT_NUMERIC_TYPES = frozenset({
    "TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT",
    "UTINYINT", "USMALLINT", "UINTEGER", "UBIGINT", "UHUGEINT",
})


def _lossy_expected_values(
    conn: duckdb.DuckDBPyConnection,
    values: list[list[Any]],
    actual_columns: list[tuple[str, str]],
) -> list[str]:
    """Expected numbers that changed when cast into the model's output type.

    The expected rows are cast into the output types so ``1`` equals a
    BIGINT and ``5.0`` a DECIMAL. The same cast also turned ``9.99`` into
    ``10`` for a model that wrongly CASTs to INTEGER, and the test passed.
    Any expected number that does not survive the cast is therefore reported:
    the model's output cannot hold the value the test expects.
    """
    checked = [
        i for i, (_, col_type) in enumerate(actual_columns)
        if col_type.upper() in _EXACT_NUMERIC_TYPES or col_type.upper().startswith("DECIMAL")
    ]
    if not checked or not values:
        return []
    names = [name for name, _ in actual_columns]
    select_cols = quote_list(names)
    stored = {
        row[0]: row[1:]
        for row in conn.execute(
            f'SELECT "{POS_COLUMN}", {select_cols} FROM {EXPECTED_TABLE}'
        ).fetchall()
    }
    notes: list[str] = []
    for row in values:
        position, raw_values = row[0], row[1:]
        got = stored.get(position)
        if got is None:
            continue
        for i in checked:
            raw, cast = raw_values[i], got[i]
            if raw is None or cast is None or isinstance(raw, bool):
                continue
            try:
                same = Decimal(str(raw).strip()) == Decimal(str(cast))
            except (InvalidOperation, ValueError):
                continue
            if not same:
                notes.append(
                    f"row {position}: {names[i]} expected {raw!r} but the model's "
                    f"{actual_columns[i][1]} output can only hold {cast!r}"
                )
    return notes


def _compare_unordered(
    conn: duckdb.DuckDBPyConnection,
    columns: list[str],
    sample_limit: int,
) -> tuple[tuple[int, list[dict]], tuple[int, list[dict]]]:
    """Multiset comparison: duplicates count, order does not."""
    hash_expr = row_hash_expr(columns)
    select_cols = quote_list(columns)
    for alias, source in (("_havn_ut_a", ACTUAL_TABLE), ("_havn_ut_e", EXPECTED_TABLE)):
        conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {alias} AS SELECT {select_cols}, "
            f"{hash_expr} AS {_HASH_COLUMN}, "
            f"row_number() OVER (PARTITION BY {hash_expr}) AS {_RANK_COLUMN} "
            f"FROM {source}"
        )

    def diff(left: str, right: str) -> tuple[int, list[dict]]:
        where = (
            f"NOT EXISTS (SELECT 1 FROM {right} r "
            f"WHERE r.{_HASH_COLUMN} = l.{_HASH_COLUMN} "
            f"AND r.{_RANK_COLUMN} = l.{_RANK_COLUMN})"
        )
        count = conn.execute(f"SELECT count(*) FROM {left} l WHERE {where}").fetchone()[0]
        rows = conn.execute(
            f"SELECT {select_cols} FROM {left} l WHERE {where} LIMIT {int(sample_limit)}"
        ).fetchall()
        return count, [dict(zip(columns, row)) for row in rows]

    missing = diff("_havn_ut_e", "_havn_ut_a")
    unexpected = diff("_havn_ut_a", "_havn_ut_e")
    return missing, unexpected


def _compare_ordered(
    conn: duckdb.DuckDBPyConnection,
    columns: list[str],
    sample_limit: int,
) -> tuple[tuple[int, list[dict]], tuple[int, list[dict]]]:
    """Positional comparison: row N of the output must equal row N of expect."""
    hash_expr = row_hash_expr(columns)
    select_cols = quote_list(columns)
    for alias, source in (("_havn_ut_a", ACTUAL_TABLE), ("_havn_ut_e", EXPECTED_TABLE)):
        conn.execute(
            f"CREATE OR REPLACE TEMP TABLE {alias} AS SELECT {POS_COLUMN}, {select_cols}, "
            f"{hash_expr} AS {_HASH_COLUMN} FROM {source}"
        )

    def diff(left: str, right: str) -> tuple[int, list[dict]]:
        where = (
            f"NOT EXISTS (SELECT 1 FROM {right} r "
            f"WHERE r.{POS_COLUMN} = l.{POS_COLUMN} "
            f"AND r.{_HASH_COLUMN} = l.{_HASH_COLUMN})"
        )
        count = conn.execute(f"SELECT count(*) FROM {left} l WHERE {where}").fetchone()[0]
        rows = conn.execute(
            f"SELECT {select_cols} FROM {left} l WHERE {where} "
            f"ORDER BY {POS_COLUMN} LIMIT {int(sample_limit)}"
        ).fetchall()
        return count, [dict(zip(columns, row)) for row in rows]

    missing = diff("_havn_ut_e", "_havn_ut_a")
    unexpected = diff("_havn_ut_a", "_havn_ut_e")
    return missing, unexpected

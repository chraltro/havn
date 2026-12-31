"""Unit tests of what a model does with what it already has: one load after another, on the build's own code.

.. code-block:: yaml

    tests:
      - name: a late change replaces the row
        given:                                  # what the tables hold at the first load
          bronze.orders:
            columns: {id: INTEGER, amount: INTEGER, changed: DATE}
            rows: [[1, 10, 2024-01-01], [2, 20, 2024-01-02]]
        then:                                   # one entry for each load after it
          - add:                                # rows that have come since
              bronze.orders:
                rows: [[1, 15, 2024-01-03]]
          -                                     # nothing new
        expect:                                 # after the last load
          rows: [{id: 1, amount: 15}, {id: 2, amount: 20}]

The tables have their real names here, in a database in memory that has nothing else in it. So the filter, ``{this}``
and the key work as they do in a build.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import duckdb

from havn.engine.unit_test_rows import (
    Compared,
    ExpectedRows,
    MockTable,
    compare,
    compare_tables,
    create_mock_table,
    infer_type,
    insert_mock_rows,
    row_column_names,
    table_columns,
)
from havn.engine.utils import quote_identifier

if TYPE_CHECKING:
    from havn.engine.transform import SQLModel
    from havn.engine.unit_tests import UnitTestCase

_FULL = "_havn_ut_full"


@dataclass
class Load:
    """One load after the first."""

    given: dict[str, MockTable] = field(default_factory=dict)   # tables that hold something else now
    add: dict[str, MockTable] = field(default_factory=dict)     # rows that have come since the load before
    expect: ExpectedRows | None = None                          # what the model holds after this load


def why_not(model: SQLModel) -> str:
    """Why ``model`` cannot be tested one load after another, or nothing."""
    if model.materialized not in ("incremental", "snapshot"):
        return f"'then' is for incremental models and snapshots, and {model.full_name} is a {model.materialized}"
    if model.live:
        return "a live model cannot be tested with 'then': it reads what the server has counted as new"
    if model.incremental_strategy == "microbatch" and model.materialized == "incremental":
        return "a microbatch model cannot be tested with 'then': which windows it loads depends on today's date"
    return ""


def run_loads(
    conn: duckdb.DuckDBPyConnection,
    case: UnitTestCase,
    model: SQLModel,
    catalog: dict[str, list[tuple[str, str]]],
    sample_limit: int,
    project_dir: Path,
    warnings: list[str],
    *,
    warn_narrow: bool,
) -> Compared:
    """Build ``model`` once for each load of ``case``, and hold up what it has where the test says what to expect."""
    if reason := why_not(model):
        return Compared("error", reason)
    asked = [case.expect, *(load.expect for load in case.then)]
    if model.materialized == "snapshot" and any(e and e.same_as_full_build for e in asked):
        return Compared(
            "error", "'same_as_full_build' is for incremental models: a snapshot holds more than its query gives")
    loads = [Load(given=case.given), *case.then]
    got = Compared("pass")
    for i, load in enumerate(loads):
        try:
            _fill(conn, loads, i, catalog, warnings, warn_narrow=warn_narrow)
            _build(conn, model, project_dir)
        except (duckdb.Error, ValueError, RuntimeError) as e:
            return Compared("error", f"load {i + 1} of {len(loads)} failed: {e}")
        for expect in filter(None, [load.expect, case.expect if load is loads[-1] else None]):
            got = _check(conn, model, expect, sample_limit, project_dir)
            if got.status != "pass":
                return replace(got, message=f"after load {i + 1} of {len(loads)}: {got.message}")
    return got


def _named(ref: str) -> str:
    return ".".join(quote_identifier(part) for part in ref.split("."))


def _fill(
    conn: duckdb.DuckDBPyConnection,
    loads: list[Load],
    i: int,
    catalog: dict[str, list[tuple[str, str]]],
    warnings: list[str],
    *,
    warn_narrow: bool,
) -> None:
    """Make the tables hold what they hold at load ``i``."""
    for ref, mock in loads[i].given.items():
        later: list[Any] = []
        for load in loads[i + 1:]:
            if ref in load.given:
                break
            later += load.add[ref].rows if ref in load.add else []
        if "." in ref:
            conn.execute(f"CREATE SCHEMA IF NOT EXISTS {_named(ref.split('.')[0])}")
        if i:
            mock = _typed_as_before(conn, mock, [*mock.rows, *later])
            conn.execute(f"DROP TABLE {_named(ref)}")
        said = create_mock_table(conn, _named(ref), mock, catalog, warn_narrow=warn_narrow, later=later, kind="TABLE")
        warnings.extend(w for w in said if w not in warnings)
    for ref, mock in loads[i].add.items():
        insert_mock_rows(conn, _named(ref), mock, [c for c, _ in table_columns(conn, _named(ref))])


def _typed_as_before(conn: duckdb.DuckDBPyConnection, mock: MockTable, rows: list[Any]) -> MockTable:
    """``mock`` with the types its columns had at the load before, where it does not say any itself."""
    if mock.columns:
        return mock
    had = {c.lower(): (c, t) for c, t in table_columns(conn, _named(mock.ref))}
    named = [had.get(c.lower()) or (c, infer_type(rows, c)) for c in row_column_names(rows)]
    return replace(mock, columns=dict(named or had.values()))


def _build(conn: duckdb.DuckDBPyConnection, model: SQLModel, project_dir: Path) -> None:
    # Building a model runs its unit tests first, so the two cannot both import the other at the top.
    from havn.engine import transform

    build = transform.execution
    staged = build.run_python_model(conn, model) if model.is_python else None
    source = build.staged_model(model, staged) if staged else model
    if model.materialized == "snapshot":
        build.execute_snapshot(conn, source, settings=transform.snapshot_settings_for(project_dir))
    else:
        build.execute_incremental(conn, source)
    if staged:
        build.drop_staged(conn, staged)


def _check(
    conn: duckdb.DuckDBPyConnection, model: SQLModel, expect: ExpectedRows, sample_limit: int, project_dir: Path,
) -> Compared:
    got = compare(conn, f"SELECT * FROM {model.full_name}", expect, sample_limit) if expect.given else Compared("pass")
    if got.status != "pass" or not expect.same_as_full_build:
        return got
    once = replace(model, name=_FULL, full_name=f"{model.schema}.{_FULL}")
    conn.execute(f"DROP TABLE IF EXISTS {once.full_name}")
    _build(conn, once, project_dir)
    return compare_tables(conn, model.full_name, once.full_name, sample_limit)

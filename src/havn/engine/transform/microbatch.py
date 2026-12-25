"""The microbatch incremental strategy: event-time windows, one transaction each."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

import duckdb

from havn.engine.perf.capture import run_build_statement
from havn.engine.utils import validate_identifier

from .build_helpers import (
    _begin_transaction,
    _drop_conflicting,
    _table_columns,
    _temp_columns,
    resolve_query,
)
from .models import SQLModel
from .schema_change import _apply_schema_plan, _plan_schema_change

logger = logging.getLogger("havn.transform")


# ---------------------------------------------------------------------------
# Microbatch incremental strategy
# ---------------------------------------------------------------------------


class MicrobatchError(ValueError):
    """A microbatch model cannot be turned into a sequence of windows.

    Raised before the first window runs, so a misconfigured model costs a run
    and never a half-processed target.
    """


BATCH_SIZES = ("hour", "day", "month", "year")

_TIMESTAMP_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
)


@dataclass(frozen=True)
class BatchRange:
    """An explicit event-time range to process, from the CLI or the API.

    Either end may be None: an open start falls back to the model's ``begin``
    and an open end to now, which is what ``--event-time-start`` alone means.
    """

    start: datetime | None = None
    end: datetime | None = None

    @property
    def is_set(self) -> bool:
        return self.start is not None or self.end is not None


def parse_event_time(value: str | datetime, label: str = "timestamp") -> datetime:
    """Parse a date or timestamp written in config or on the command line.

    Everything is UTC and naive: a microbatch window is a range on the event
    time column, and mixing an aware boundary with a naive column is a
    comparison DuckDB refuses rather than one it guesses at.
    """
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    text = str(value).strip().rstrip("Z")
    for fmt in _TIMESTAMP_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise MicrobatchError(
        f"Could not read {label} {value!r}. Write it as 2024-01-01 or "
        "2024-01-01 06:00:00 (UTC)."
    )


def utc_now() -> datetime:
    """The naive UTC wall clock every window boundary is measured against.

    One function so a test can move the clock, and so "now" means the same
    thing to the window computation, the resume cursor and the state writer
    within a single run.
    """
    return datetime.utcnow()


def truncate_to_batch(ts: datetime, batch_size: str) -> datetime:
    """Round ``ts`` down to the start of its window."""
    if batch_size == "hour":
        return ts.replace(minute=0, second=0, microsecond=0)
    if batch_size == "day":
        return ts.replace(hour=0, minute=0, second=0, microsecond=0)
    if batch_size == "month":
        return ts.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if batch_size == "year":
        return ts.replace(
            month=1, day=1, hour=0, minute=0, second=0, microsecond=0
        )
    raise MicrobatchError(
        f"Unknown batch_size '{batch_size}'. Supported: {', '.join(BATCH_SIZES)}."
    )


def shift_batch(ts: datetime, batch_size: str, count: int) -> datetime:
    """Move ``ts`` ``count`` whole windows forward, or back when negative.

    Month and year steps are done on the calendar rather than with a fixed
    number of days, which is the whole reason this is not a timedelta: a
    month window that started on 1 January has to land on 1 February, not on
    31 January.
    """
    if batch_size == "hour":
        return ts + timedelta(hours=count)
    if batch_size == "day":
        return ts + timedelta(days=count)
    if batch_size == "month":
        total = ts.year * 12 + (ts.month - 1) + count
        return ts.replace(year=total // 12, month=total % 12 + 1)
    if batch_size == "year":
        return ts.replace(year=ts.year + count)
    raise MicrobatchError(
        f"Unknown batch_size '{batch_size}'. Supported: {', '.join(BATCH_SIZES)}."
    )


def compute_batch_windows(
    begin: datetime,
    end: datetime,
    batch_size: str,
) -> list[tuple[datetime, datetime]]:
    """The half-open windows covering ``begin`` to ``end``, on UTC boundaries.

    ``begin`` is rounded down to its window, so a model that begins at
    2024-01-15 with ``batch_size=month`` starts at 2024-01-01 and the first
    window is a whole month. The window holding ``end`` is included even
    though it is not over yet, because the alternative is that data written
    in the last hour is never picked up until the hour turns.
    """
    windows: list[tuple[datetime, datetime]] = []
    cursor = truncate_to_batch(begin, batch_size)
    guard = 0
    while cursor < end:
        nxt = shift_batch(cursor, batch_size, 1)
        windows.append((cursor, nxt))
        cursor = nxt
        guard += 1
        if guard > 100_000:
            raise MicrobatchError(
                "Refusing to build more than 100,000 batch windows. Check "
                "begin= and batch_size=; a begin of 1970 with batch_size=hour "
                "is over 480,000 windows."
            )
    return windows


def substitute_batch_window(sql: str, start: datetime, end: datetime) -> str:
    """Replace ``{start}`` and ``{end}`` with typed timestamp literals.

    Typed rather than bare strings so the model can write
    ``WHERE event_at >= {start}`` without a cast and still bind.
    """
    return sql.replace(
        "{start}", f"TIMESTAMP '{start:%Y-%m-%d %H:%M:%S}'"
    ).replace("{end}", f"TIMESTAMP '{end:%Y-%m-%d %H:%M:%S}'")


def _microbatch_config(model: SQLModel) -> tuple[str, str, datetime, int]:
    """Validate and unpack the model's microbatch settings."""
    if not model.event_time:
        raise MicrobatchError(
            f"Model {model.full_name}: incremental_strategy=microbatch needs "
            "event_time=<column>, the column each window is cut on."
        )
    validate_identifier(model.event_time, "event_time column")
    if not model.batch_size:
        raise MicrobatchError(
            f"Model {model.full_name}: incremental_strategy=microbatch needs "
            f"batch_size=<{'|'.join(BATCH_SIZES)}>."
        )
    if model.batch_size not in BATCH_SIZES:
        raise MicrobatchError(
            f"Model {model.full_name}: Unknown batch_size "
            f"'{model.batch_size}'. Supported: {', '.join(BATCH_SIZES)}."
        )
    if not model.begin:
        raise MicrobatchError(
            f"Model {model.full_name}: incremental_strategy=microbatch needs "
            "begin=<date>, the first window to process. There is no safe "
            "default: guessing it wrong either misses history or scans years "
            "of empty windows."
        )
    begin = parse_event_time(model.begin, f"{model.full_name} begin=")
    if model.lookback < 0:
        raise MicrobatchError(
            f"Model {model.full_name}: lookback must be zero or more, not "
            f"{model.lookback}."
        )
    return model.event_time, model.batch_size, begin, model.lookback


def _batch_resume_start(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    begin: datetime,
    batch_size: str,
    lookback: int,
) -> datetime:
    """Where the next ordinary run starts.

    Only *closed* windows count: one whose end is still in the future has not
    finished happening, so however it was recorded it has to be processed
    again. Among those, the first that is not ``done`` if there is one (a
    window recorded ``open`` was processed before it closed, so it is not),
    otherwise the window after the last one recorded; then ``lookback``
    windows further back, so rows that arrived late for an already-processed
    window are picked up. Never earlier than ``begin``.

    Reading open windows as finished is what poisoned the cursor. A backfill
    with ``--event-time-end`` in the future recorded those windows as done
    with zero rows, ``max(window_start)`` then landed past today, and every
    ordinary run afterwards computed an empty window list and ingested
    nothing until the wall clock caught up. Runs no longer write a future
    window at all, and this filter also un-poisons a warehouse that already
    holds some.
    """
    from havn.engine.database import meta_column_exists

    # Looked up rather than caught, so a missing table cannot abort a
    # transaction the caller holds.
    if not meta_column_exists(conn, "batch_state"):
        return begin
    try:
        rows = conn.execute(
            "SELECT window_start, window_end, status FROM _havn.batch_state "
            "WHERE model_path = ?",
            [model.full_name],
        ).fetchall()
    except Exception as e:
        logger.debug("No batch_state for %s yet: %s", model.full_name, e)
        return begin
    now = utc_now()
    closed = [(r[0], r[2]) for r in rows if r[1] is not None and r[1] <= now]
    if not closed:
        return begin
    pending = [start for start, status in closed if status != "done"]
    if pending:
        resume = min(pending)
    else:
        resume = shift_batch(max(start for start, _ in closed), batch_size, 1)
    resume = shift_batch(truncate_to_batch(resume, batch_size), batch_size, -lookback)
    return max(resume, truncate_to_batch(begin, batch_size))


def _record_batch(
    conn: duckdb.DuckDBPyConnection,
    model_path: str,
    window: tuple[datetime, datetime],
    status: str,
    rows: int,
    run_id: str | None,
) -> None:
    """Replace this window's row in ``_havn.batch_state``.

    A window that has not started yet is never recorded. Writing one would
    put the resume cursor past today, and the model would then sit idle until
    the wall clock reached it.

    A window processed while still open is recorded as ``open`` rather than
    ``done``: rows can still arrive for it, so once it has closed the next run
    must process it again (``_batch_resume_start`` treats anything but
    ``done`` as pending). Recording it ``done`` lost those rows whenever
    ``lookback=0``.
    """
    now = utc_now()
    if window[0] > now:
        logger.debug(
            "%s: refusing to record batch window %s, which is in the future",
            model_path, window[0],
        )
        return
    if status == "done" and window[1] > now:
        status = "open"
    conn.execute(
        "DELETE FROM _havn.batch_state WHERE model_path = ? AND window_start = ?",
        [model_path, window[0]],
    )
    conn.execute(
        "INSERT INTO _havn.batch_state "
        '(model_path, window_start, window_end, status, "rows", run_id, finished_at) '
        "VALUES (?, ?, ?, ?, ?, ?, current_timestamp)",
        [model_path, window[0], window[1], status, rows, run_id],
    )


def _execute_microbatch(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    actions: list[str] | None = None,
    model_map: dict[str, SQLModel] | None = None,
    batch_range: BatchRange | None = None,
    force: bool = False,
    run_id: str | None = None,
    query_rewriter: Callable[[str], str] | None = None,
) -> tuple[int, int]:
    """Run a microbatch model one event-time window at a time.

    Each window is its own transaction: the query runs into a staging table,
    the window's existing rows are deleted from the target on ``event_time``,
    the staging rows are inserted, and the window is recorded as ``done``.
    A failure at window 17 of 30 therefore leaves windows 1 to 16 committed
    and recorded, and the next run resumes at 17 rather than starting over.

    The model does its own filtering on ``{start}`` and ``{end}``, exactly as
    in dbt. havn does not add a WHERE clause: an event-time predicate pushed
    into the wrong place in a query with a GROUP BY or a window function
    changes the answer, and only the model's author knows where it belongs.
    """
    event_time, batch_size, begin, lookback = _microbatch_config(model)
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {model.schema}")
    start_clock = time.perf_counter()

    _drop_conflicting(conn, model.schema, model.name, "incremental")
    exists = conn.execute(
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE table_catalog = current_database() "
        "AND table_schema = ? AND table_name = ? AND table_type = 'BASE TABLE'",
        [model.schema, model.name],
    ).fetchone()[0] > 0

    now = utc_now()
    if batch_range is not None and batch_range.is_set:
        window_start = batch_range.start or begin
        window_end = batch_range.end or now
    elif force or not exists:
        # --force reprocesses the model from `begin`. Recorded state is left
        # in place and overwritten window by window, so an interrupted force
        # still resumes sensibly.
        window_start, window_end = begin, now
    else:
        window_start = _batch_resume_start(conn, model, begin, batch_size, lookback)
        window_end = now

    # An end past now is clamped rather than refused: asking for "everything
    # up to next Friday" is a reasonable thing to type, and the windows after
    # now hold nothing anyway. Running them would record empty windows as
    # done and leave the resume cursor sitting in the future, so the model
    # would ingest nothing until the wall clock caught up.
    if window_end > now:
        logger.warning(
            "%s: event-time end %s is in the future; processing up to %s "
            "instead. Windows after now are not run and not recorded.",
            model.full_name, window_end, now,
        )
        window_end = now

    windows = compute_batch_windows(window_start, window_end, batch_size)
    if not windows:
        logger.info(
            "%s: no microbatch windows between %s and %s",
            model.full_name, window_start, window_end,
        )
        duration_ms = int((time.perf_counter() - start_clock) * 1000)
        row_count = 0
        if exists:
            row_count = conn.execute(
                f"SELECT count(*) FROM {model.full_name}"
            ).fetchone()[0]
        return duration_ms, row_count

    validate_identifier(model.name, "staging table name")
    staging = f"_havn_batch_{model.name}"
    base_query = resolve_query(model, model_map, query_rewriter)
    logger.info(
        "%s: %d microbatch window(s) of one %s, %s to %s",
        model.full_name, len(windows), batch_size, windows[0][0], windows[-1][1],
    )

    # One transaction per window is the whole contract: window 17 failing
    # leaves 1 to 16 committed and recorded, and the next run resumes at 17.
    # An outer transaction the caller already opened would silently take that
    # away, committing everything at once or nothing at all, while the
    # failure message still promised the earlier windows were safe. No caller
    # does this today; refusing keeps it that way.
    if not _begin_transaction(conn):
        raise MicrobatchError(
            f"Model {model.full_name}: a transaction is already open on this "
            "connection. A microbatch model gives each window its own "
            "transaction so a failure part way through keeps the windows "
            "before it, which an outer transaction would undo. Run it "
            "outside the transaction."
        )
    conn.execute("ROLLBACK")

    for index, window in enumerate(windows, start=1):
        w_start, w_end = window
        query = substitute_batch_window(base_query, w_start, w_end)
        owns_tx = _begin_transaction(conn)
        try:
            if not exists:
                run_build_statement(
                    conn, f"CREATE TABLE {model.full_name} AS\n{query}", full_refresh=True
                )
                exists = True
                written = conn.execute(
                    f"SELECT count(*) FROM {model.full_name}"
                ).fetchone()[0]
            else:
                run_build_statement(
                    conn, f"CREATE OR REPLACE TEMP TABLE {staging} AS\n{query}",
                    full_refresh=False,
                )
                plan = _plan_schema_change(
                    model,
                    _table_columns(conn, model.schema, model.name),
                    _temp_columns(conn, staging),
                    [],
                )
                _apply_schema_plan(conn, model, plan)
                if actions is not None and index == 1:
                    actions.extend(plan.describe())
                conn.execute(
                    f"DELETE FROM {model.full_name} "
                    f'WHERE "{event_time}" >= ? AND "{event_time}" < ?',
                    [w_start, w_end],
                )
                cols = ", ".join(f'"{c}"' for c in plan.columns)
                conn.execute(
                    f"INSERT INTO {model.full_name} ({cols}) "
                    f"SELECT {cols} FROM {staging}"
                )
                written = conn.execute(
                    f"SELECT count(*) FROM {staging}"
                ).fetchone()[0]
                conn.execute(f"DROP TABLE IF EXISTS {staging}")
            _record_batch(conn, model.full_name, window, "done", written, run_id)
            if owns_tx:
                conn.execute("COMMIT")
        except Exception as e:
            if owns_tx:
                try:
                    conn.execute("ROLLBACK")
                except Exception as rb_err:
                    logger.debug("Rollback of batch window failed: %s", rb_err)
            # Recorded outside the rolled-back transaction, so the next run
            # can see which window to come back to.
            try:
                _record_batch(conn, model.full_name, window, "failed", 0, run_id)
            except Exception as rec_err:
                logger.debug("Could not record failed batch window: %s", rec_err)
            raise MicrobatchError(
                f"Model {model.full_name}: microbatch window {index} of "
                f"{len(windows)} ({w_start} to {w_end}) failed: {e}. "
                f"{index - 1} earlier window(s) are committed and recorded; "
                "re-running the model resumes from this one."
            ) from e
        logger.info(
            "%s: window %d/%d %s to %s, %d row(s)",
            model.full_name, index, len(windows), w_start, w_end, written,
        )

    duration_ms = int((time.perf_counter() - start_clock) * 1000)
    row_count = conn.execute(f"SELECT count(*) FROM {model.full_name}").fetchone()[0]
    return duration_ms, row_count

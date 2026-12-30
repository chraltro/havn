"""Model execution: the incremental strategies and the runner of a single model."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

import duckdb

from havn.engine.database import ensure_meta_table, log_run, open_warehouse, try_log_run
from havn.engine.holds import held
from havn.engine.other_dialects import with_hint
from havn.engine.perf.capture import run_build_statement
from havn.engine.run_origin import interrupting
from havn.engine.sign_in_tables import mentions
from havn.engine.unbuilt import not_built_yet
from havn.engine.utils import quote_identifier, quote_list, validate_identifier

from .bind import with_file_line
from .build_helpers import (
    begin_unless_open,
    drop_conflicting,
    resolve_query,
    table_columns,
    temp_columns,
)
from .config_checks import check_config_values
from .discovery import (
    clear_block,
    compute_upstream_hash,
    invalidate_state,
    needs_build,
    update_state,
)
from .locks import model_lock
from .microbatch import (
    BATCH_SIZES as BATCH_SIZES,
)
from .microbatch import (
    BatchRange,
    execute_microbatch,
    substitute_batch_window,
)
from .microbatch import (
    MicrobatchError as MicrobatchError,
)
from .microbatch import (
    compute_batch_windows as compute_batch_windows,
)
from .microbatch import (
    parse_event_time as parse_event_time,
)
from .microbatch import (
    shift_batch as shift_batch,
)
from .microbatch import (
    truncate_to_batch as truncate_to_batch,
)
from .models import AssertionResult, ModelResult, ProfileResult, SQLModel
from .python_models import drop_staged, run_python_model, staged_model
from .quality import profile_model, run_assertions, save_assertions, save_profile, tested
from .schema_change import (
    SchemaChangeError as SchemaChangeError,
)
from .schema_change import (
    apply_schema_plan,
    plan_schema_change,
)
from .snapshot_model import (
    SNAPSHOT_META_ROLES as SNAPSHOT_META_ROLES,
)
from .snapshot_model import (
    SnapshotError as SnapshotError,
)
from .snapshot_model import (
    SnapshotSettings,
    execute_snapshot,
    snapshot_settings_for,
)
from .snapshot_model import (
    snapshot_settings_from_config as snapshot_settings_from_config,
)

logger = logging.getLogger("havn.transform")


def _substitute(sql: str | None, placeholders: dict[str, str] | None) -> str | None:
    """Replace each placeholder token in ``sql`` with its value."""
    if not sql or not placeholders:
        return sql
    for token, value in placeholders.items():
        sql = sql.replace(token, value)
    return sql


def execute_incremental(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    actions: list[str] | None = None,
    model_map: dict[str, SQLModel] | None = None,
    *,
    batch_range: BatchRange | None = None,
    force: bool = False,
    run_id: str | None = None,
    query_rewriter: Callable[[str], str] | None = None,
    placeholders: dict[str, str] | None = None,
) -> tuple[int, int]:
    """Execute an incremental model.

    ``placeholders`` maps literal tokens (a live model's ``{watermark}``) to
    the SQL text that replaces them in both the query and the
    incremental_filter; see :mod:`havn.engine.live.refresh`.

    Strategies:
        delete+insert (default): Delete matching rows by unique_key, insert new.
        append: Always append, no deduplication.
        merge: True upsert — update existing rows, insert new ones.

    If the target table doesn't exist yet, performs a full load regardless of strategy.
    Handles schema evolution: new columns in the source query are auto-added to the target.
    Supports incremental_filter for filtering the query on incremental runs.
    Supports partition_by for partition-based pruning (deletes affected partitions before insert).
    """
    if model.incremental_strategy == "microbatch":
        return execute_microbatch(
            conn, model, actions, model_map,
            batch_range=batch_range, force=force, run_id=run_id,
            query_rewriter=query_rewriter,
        )

    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {model.schema}")
    start = time.perf_counter()

    # A model switched from `view` to `incremental` leaves a VIEW behind at the
    # target name. Drop it first, then probe for a BASE TABLE specifically --
    # information_schema.tables counts views too, so without the type filter the
    # probe reported "exists" and every run failed with
    # "Binder Error: Can only delete from base table".
    drop_conflicting(conn, model.schema, model.name, "incremental")
    exists = conn.execute(
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE table_catalog = current_database() "
        "AND table_schema = ? AND table_name = ? AND table_type = 'BASE TABLE'",
        [model.schema, model.name],
    ).fetchone()[0] > 0

    # Build the query, applying incremental_filter if this is not the first run.
    # @watermark sugar: when watermark=col is set and incremental_filter is
    # absent, synthesize a ``WHERE col <cmp> (SELECT MAX(col) FROM {this})`` filter
    # so users don't have to write it by hand.
    #
    # The comparison operator depends on the strategy. With a unique_key
    # (delete+insert / merge), we use ``>=`` so rows that tie the current max
    # watermark — common with second-granularity timestamps or batch IDs that
    # arrive late within the same tick — are re-read and upserted rather than
    # silently lost forever; the dedup on unique_key absorbs the re-read. For
    # append-only loads there is no dedup, so we keep strict ``>`` to avoid
    # inserting duplicates of the boundary rows.
    query = _substitute(resolve_query(model, model_map, query_rewriter), placeholders)
    incremental_filter = _substitute(model.incremental_filter, placeholders)
    if model.watermark and not incremental_filter:
        wm = model.watermark.strip()
        validate_identifier(wm, "watermark column")
        dedups = bool(model.unique_key) and model.incremental_strategy != "append"
        cmp = ">=" if dedups else ">"
        # NULL-safe on an empty target (MAX is NULL -> load everything) and
        # type-agnostic — unlike a hardcoded '1900-01-01' sentinel, this works
        # for integer/bigint watermark columns as well as dates/timestamps.
        incremental_filter = (
            f"WHERE (SELECT MAX({wm}) FROM {{this}}) IS NULL "
            f"OR {wm} {cmp} (SELECT MAX({wm}) FROM {{this}})"
        )
    # A live build (placeholders given) keeps its filter on the first load as
    # well, unless it needs {this}: with {watermark} at 0 the filter is what
    # keeps out rows committed to landing but not yet stamped with a
    # _havn_seq. Reading those in the full load and again once stamped would
    # apply them twice.
    first_load_filter = (
        placeholders is not None
        and bool(incremental_filter)
        and "{this}" not in (model.incremental_filter or "")
        and not model.watermark
    )
    if (exists or first_load_filter) and incremental_filter:
        # Replace {this} with the target table name. Wrap the user query in
        # a subquery so trailing clauses (GROUP BY / ORDER BY / LIMIT / ;)
        # don't produce malformed SQL when the filter is appended.
        filter_clause = incremental_filter.replace("{this}", model.full_name)
        # {start}/{end} are microbatch's placeholders, but an explicit
        # --event-time-start/--event-time-end range makes them meaningful for
        # any incremental model, so the same substitution runs here. Without
        # a range they are left alone rather than guessed at.
        if batch_range is not None and batch_range.start and batch_range.end:
            filter_clause = substitute_batch_window(
                filter_clause, batch_range.start, batch_range.end
            )
        inner = query.rstrip().rstrip(";").rstrip()
        query = f"SELECT * FROM (\n{inner}\n) _havn_src\n{filter_clause}"

    strategy = model.incremental_strategy

    if model.cdc_op:
        # Change events, not rows: dedupe per key by sequence, skip stale and
        # duplicate events, apply deletes. See cdc_apply for the rules.
        from .cdc_apply import execute_cdc

        execute_cdc(conn, model, query, exists, actions)
    elif not exists:
        # First run — full load
        ddl = f"CREATE TABLE {model.full_name} AS\n{query}"
        run_build_statement(conn, ddl, full_refresh=True)
    elif strategy == "append" or not model.unique_key:
        # Append-only. It still goes through staging, because a bare
        # ``INSERT INTO target <query>`` matches columns by position: a
        # reordered projection wrote region into amount and amount into
        # region without a word, and a new or dropped column ignored
        # on_schema_change entirely. Staging gives the same schema diff and
        # the same policy as every other strategy, plus an explicit column
        # list so order stops mattering.
        validate_identifier(model.name, "staging table name")
        staging_name = f"_havn_staging_{model.name}"
        run_build_statement(
            conn, f"CREATE OR REPLACE TEMP TABLE {staging_name} AS\n{query}", full_refresh=False
        )
        plan = plan_schema_change(
            model,
            table_columns(conn, model.schema, model.name),
            temp_columns(conn, staging_name),
            [],
        )
        cols = quote_list(plan.columns)
        owns_tx = begin_unless_open(conn)
        try:
            apply_schema_plan(conn, model, plan)
            if actions is not None:
                actions.extend(plan.describe())
            conn.execute(
                f"INSERT INTO {model.full_name} ({cols}) "
                f"SELECT {cols} FROM {staging_name}"
            )
            conn.execute(f"DROP TABLE IF EXISTS {staging_name}")
            if owns_tx:
                conn.execute("COMMIT")
        except Exception:
            if owns_tx:
                try:
                    conn.execute("ROLLBACK")
                except duckdb.Error as rb_err:
                    logger.debug(
                        "Rollback after failed append insert failed: %s", rb_err
                    )
            raise
    else:
        # Strategies that need staging: delete+insert, merge
        keys = [k.strip() for k in model.unique_key.split(",") if k.strip()]
        if not keys:
            raise ValueError(
                f"Model {model.full_name}: incremental strategy '{strategy}' requires a non-empty unique_key"
            )
        for k in keys:
            validate_identifier(k, "unique_key column")
        validate_identifier(model.name, "staging table name")
        staging_name = f"_havn_staging_{model.name}"

        # Create staging table with new data
        run_build_statement(
            conn, f"CREATE OR REPLACE TEMP TABLE {staging_name} AS\n{query}", full_refresh=False
        )

        # Schema evolution: diff staging against target on name AND type, in
        # both directions, and resolve the difference with the model's
        # on_schema_change policy. The diff is computed here, before the
        # transaction below opens and before a single byte of the target is
        # touched, so a policy that refuses the change leaves the table with
        # exactly the rows it had.
        target_cols = [
            (r[0], r[1])
            for r in conn.execute(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_catalog = current_database() "
                "AND table_schema = ? AND table_name = ? "
                "ORDER BY ordinal_position",
                [model.schema, model.name],
            ).fetchall()
        ]
        staging_cols = conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            # table_catalog = 'temp' isolates the TEMP staging table so a
            # same-named non-temp table in another schema can't pollute the
            # column list (which drives ALTER ADD COLUMN and the INSERT list).
            "WHERE table_name = ? AND table_catalog = 'temp' "
            "ORDER BY ordinal_position",
            [staging_name],
        ).fetchall()

        plan = plan_schema_change(model, target_cols, staging_cols, keys)

        # The column list the INSERT/UPDATE writes. Under `ignore` this is the
        # intersection of staging and target; otherwise every staging column,
        # because the plan's ALTERs make the target match.
        staging_col_names = list(plan.columns)
        staging_select = quote_list(staging_col_names)
        # NULL-safe key comparison. Plain `=` (and `(a,b) IN (SELECT ...)`)
        # evaluates to NULL rather than TRUE when a key column is NULL, so rows
        # with a NULL key were never matched by the DELETE and duplicated on
        # every single run. IS NOT DISTINCT FROM treats NULL = NULL as a match.
        key_match = " AND ".join(
            f'target.{quote_identifier(k)} IS NOT DISTINCT FROM staging.{quote_identifier(k)}' for k in keys
        )

        # Everything from here on is a dependent write: the schema-evolution
        # ALTERs, the DELETE/UPDATE that clears the rows being replaced, and
        # the INSERT that puts them back. Run under one transaction so a
        # failure part-way through cannot leave the target mangled. Without
        # it, an INSERT that failed to bind (e.g. a column retyped to VARCHAR
        # holding non-numeric values) landed after an already-committed
        # DELETE and the model lost every row it was supposed to keep.
        owns_tx = begin_unless_open(conn)
        try:
            apply_schema_plan(conn, model, plan)
            if actions is not None:
                actions.extend(plan.describe())

            if strategy == "merge":
                # True upsert: UPDATE existing rows, INSERT new ones
                non_key_cols = [c for c in staging_col_names if c not in keys]
                if non_key_cols:
                    set_clause = ", ".join(
                        f"{quote_identifier(c)} = staging.{quote_identifier(c)}" for c in non_key_cols
                    )
                    conn.execute(
                        f"UPDATE {model.full_name} AS target SET {set_clause} "
                        f"FROM {staging_name} AS staging WHERE {key_match}"
                    )
                # Insert rows that don't already exist
                insert_cols = quote_list(staging_col_names)
                conn.execute(
                    f"INSERT INTO {model.full_name} ({insert_cols}) "
                    f"SELECT {staging_select} FROM {staging_name} AS staging "
                    f"WHERE NOT EXISTS (SELECT 1 FROM {model.full_name} AS target WHERE {key_match})"
                )
            elif model.partition_by:
                # Partition-based pruning: delete entire affected partitions, then insert
                part_col = model.partition_by.strip()
                # Validate partition column is a safe identifier
                validate_identifier(part_col, "partition_by column")
                part = quote_identifier(part_col)
                conn.execute(
                    f'DELETE FROM {model.full_name} '
                    f"WHERE {part} IN (SELECT DISTINCT {part} FROM {staging_name})"
                )
                insert_cols = quote_list(staging_col_names)
                conn.execute(
                    f"INSERT INTO {model.full_name} ({insert_cols}) SELECT {staging_select} FROM {staging_name}"
                )
            else:
                # delete+insert strategy: delete by key, insert new
                conn.execute(
                    f"DELETE FROM {model.full_name} AS target "
                    f"WHERE EXISTS (SELECT 1 FROM {staging_name} AS staging WHERE {key_match})"
                )
                insert_cols = quote_list(staging_col_names)
                conn.execute(
                    f"INSERT INTO {model.full_name} ({insert_cols}) SELECT {staging_select} FROM {staging_name}"
                )
            conn.execute(f"DROP TABLE IF EXISTS {staging_name}")
            if owns_tx:
                conn.execute("COMMIT")
        except Exception:
            if owns_tx:
                try:
                    conn.execute("ROLLBACK")
                except duckdb.Error as rb_err:
                    logger.debug(
                        "Rollback after failed incremental write failed: %s", rb_err
                    )
            raise

    duration_ms = int((time.perf_counter() - start) * 1000)
    result = conn.execute(f"SELECT count(*) FROM {model.full_name}").fetchone()
    row_count = result[0] if result else 0

    return duration_ms, row_count


def execute_model(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    actions: list[str] | None = None,
    model_map: dict[str, SQLModel] | None = None,
    *,
    snapshot_settings: SnapshotSettings | None = None,
    batch_range: BatchRange | None = None,
    force: bool = False,
    run_id: str | None = None,
    query_rewriter: Callable[[str], str] | None = None,
    python_output: list[str] | None = None,
    cancel: threading.Event | None = None,
) -> tuple[int, int]:
    """Execute a single model. Returns (duration_ms, row_count); the count is None for a view.

    ``python_output`` collects what a Python model's function printed, for
    the run log. SQL models print nothing and leave it alone.

    ``actions`` collects human-readable schema-evolution lines ("added column
    region VARCHAR") when the caller wants them for the run log. Passing None
    discards them.

    ``model_map`` is the full project, keyed by full name. It is what lets an
    ephemeral upstream be inlined into this model's query; without it the query
    is built as written.

    ``snapshot_settings`` names the meta columns a ``materialized=snapshot``
    model writes. Omitting it uses havn's default names, which is what every
    caller that has no project config in hand wants.

    ``query_rewriter`` is the deferred run's redirect table, passed down from
    ``run_transform``. Omitting it means "no defer", including while another
    run in this process is deferring.

    ``cancel`` breaks the build off: the statement in flight is rolled back
    and ``duckdb.InterruptException`` raised.
    """
    from havn.engine.observability import ROWS_PROCESSED, TRANSFORM_DURATION
    from havn.engine.resource_manager import get_resource_manager

    check_config_values(model)
    if not model.is_python and mentions(model.query):
        raise ValueError(f"{model.full_name} reads the tables people sign in with (_havn.users or _havn.tokens). A model may not.")

    if model.materialized == "ephemeral":
        # Nothing to build: consumers carry the query as a CTE. The only work
        # is clearing whatever an earlier materialization left behind.
        drop_conflicting(conn, model.schema, model.name, "ephemeral")
        return 0, 0

    manager = get_resource_manager()
    # One build per model at a time across batch runs, jobs and the live
    # runner (see transform/locks.py).
    with model_lock(model.full_name), manager.acquire_sync(
        "transform", f"model:{model.full_name}", conn=conn, cancel=cancel
    ), interrupting(conn, cancel):
        manager_task_register_cancel(manager, conn)

        if model.is_python:
            duration_ms, row_count = _execute_python(
                conn, model, actions, model_map,
                snapshot_settings=snapshot_settings,
                query_rewriter=query_rewriter,
                python_output=python_output,
                cancel=cancel,
            )
        elif model.materialized == "incremental" and model.live:
            # A live model consumes source watermarks. Every builder -- this
            # batch run, a job, the live runner -- goes through the same
            # bookkeeping, so whoever gets here first applies the pending
            # batch and the next finds nothing left (havn.engine.live.refresh).
            from havn.engine.live.refresh import build_live

            duration_ms, row_count = build_live(
                conn, model, model_map,
                lambda placeholders: execute_incremental(
                    conn, model, actions, model_map,
                    batch_range=batch_range, force=force, run_id=run_id,
                    query_rewriter=query_rewriter, placeholders=placeholders,
                ),
            )
        elif model.materialized == "incremental":
            duration_ms, row_count = execute_incremental(
                conn, model, actions, model_map,
                batch_range=batch_range, force=force, run_id=run_id,
                query_rewriter=query_rewriter,
            )
        elif model.materialized == "snapshot":
            duration_ms, row_count = execute_snapshot(
                conn, model, actions, model_map, snapshot_settings,
                query_rewriter=query_rewriter,
            )
        else:
            conn.execute(f"CREATE SCHEMA IF NOT EXISTS {model.schema}")
            start = time.perf_counter()
            query = resolve_query(model, model_map, query_rewriter)
            kind = model.materialized
            if kind == "view" and query_rewriter is not None and query != resolve_query(model, model_map):
                # A deferred view reads from the defer target's attach alias,
                # which exists only for the length of the run. Stored as a
                # view it would fail on every later query ("Catalog
                # havn_defer_... does not exist"), so a view that defer
                # redirected is materialized as a table instead: the rows it
                # would have shown, read while the target was attached.
                kind = "table"
                logger.info(
                    "defer: %s reads the defer target, so it is built as a table", model.full_name
                )
            drop_conflicting(conn, model.schema, model.name, kind)

            if kind == "view":
                ddl = f"CREATE OR REPLACE VIEW {model.full_name} AS\n{query}"
            elif kind == "table":
                ddl = f"CREATE OR REPLACE TABLE {model.full_name} AS\n{query}"
            else:
                raise ValueError(f"Unknown materialization: {model.materialized}")

            run_build_statement(conn, ddl, full_refresh=model.materialized == "table")
            duration_ms = int((time.perf_counter() - start) * 1000)

            # A view holds no rows of its own, and 0 would read as an empty table.
            row_count = None
            if kind == "table":
                result = conn.execute(f"SELECT count(*) FROM {model.full_name}").fetchone()
                row_count = result[0] if result else 0

        TRANSFORM_DURATION.labels(schema=model.schema, status="success").observe(
            duration_ms / 1000.0
        )
        ROWS_PROCESSED.labels(category="transform").inc(row_count or 0)
        return duration_ms, row_count


def _execute_python(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    actions: list[str] | None,
    model_map: dict[str, SQLModel] | None,
    *,
    snapshot_settings: SnapshotSettings | None,
    query_rewriter: Callable[[str], str] | None,
    python_output: list[str] | None,
    cancel: threading.Event | None = None,
) -> tuple[int, int]:
    """Build a Python model: run its function, then write the result as SQL.

    The function's result is staged into a TEMP table, and a SQL stand-in
    selecting from it goes through the very writers a SQL model uses, so a
    Python incremental gets the same strategies and on_schema_change rules.
    Ephemeral inlining and defer redirects apply inside ``ref()`` rather
    than to the stand-in, whose only input is the staged table.
    """
    start = time.perf_counter()
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {model.schema}")
    staged = run_python_model(
        conn, model, model_map=model_map, query_rewriter=query_rewriter,
        output=python_output, cancel=cancel,
    )
    try:
        stand_in = staged_model(model, staged)
        if model.materialized == "incremental":
            execute_incremental(conn, stand_in, actions)
        elif model.materialized == "snapshot":
            execute_snapshot(conn, stand_in, actions, None, snapshot_settings)
        else:
            drop_conflicting(conn, model.schema, model.name, "table")
            conn.execute(f"CREATE OR REPLACE TABLE {model.full_name} AS\n{stand_in.query}")
    finally:
        drop_staged(conn, staged)
    duration_ms = int((time.perf_counter() - start) * 1000)
    row = conn.execute(f"SELECT count(*) FROM {model.full_name}").fetchone()
    return duration_ms, (row[0] if row else 0)


def manager_task_register_cancel(manager, conn: duckdb.DuckDBPyConnection) -> None:
    """Wire the current resource-manager task to ``conn.interrupt()`` for cancel."""
    from havn.engine.resource_manager import current_task

    task = current_task()
    if task is None:
        return
    manager.register_cancel(task.task_id, conn.interrupt)


def raise_if_stopped(e: BaseException, cancel: threading.Event | None) -> bool:
    """Whether a build broke off because somebody stopped it, and not over a fault of its own."""
    if isinstance(e, duckdb.InterruptException) or isinstance(e.__cause__, duckdb.InterruptException):
        return True
    return cancel is not None and cancel.is_set() and "INTERRUPT Error" in str(e)


def checked_result(
    conn: duckdb.DuckDBPyConnection, model: SQLModel, cancel: threading.Event | None,
) -> list[AssertionResult]:
    """Run ``model``'s assertions. Stopped meanwhile, the model stays unchecked, so the next run builds it again."""
    if not (model.assertions or model.grain):
        return []
    with interrupting(conn, cancel):
        results = run_assertions(conn, model)
    if cancel is not None and cancel.is_set() and any("INTERRUPT Error" in (ar.detail or "") for ar in results):
        invalidate_state(conn, model)
        raise duckdb.InterruptException("Stopped before its checks had run")
    return tested(conn, model, results)


def profiled(
    conn: duckdb.DuckDBPyConnection, model: SQLModel, cancel: threading.Event | None,
) -> ProfileResult | None:
    """Profile ``model``, unless the run is stopped meanwhile: the table is good without a profile."""
    try:
        with interrupting(conn, cancel):
            profile = profile_model(conn, model)
    except duckdb.InterruptException:
        return None
    if cancel is not None and cancel.is_set():
        return None
    save_profile(conn, model, profile)
    return profile


#: What the run log says about a model that somebody stopped.
STOPPED = "Stopped before it was done. What was there before is kept."


def record_ephemeral(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    pipeline_run_id: str | None = None,
) -> ModelResult:
    """Settle an ephemeral model: drop any orphan, record it, report "inlined".

    The status is deliberately not "skipped". A skip means change detection
    found nothing to do and the table on disk is current; an ephemeral model
    has no table at all, and saying "skipped" would read as the former.

    A ``model_state`` row is written on every run, with ``materialized_as``
    "ephemeral" and a row count of zero. Without it ``has_changed`` would
    answer True for this model forever, and the row would also be the last
    thing a reader saw from when the model was still a table.
    """
    execute_model(conn, model)
    update_state(conn, model, 0, 0)
    try:
        log_run(
            conn, "transform", model.full_name, "inlined", 0, 0,
            pipeline_run_id=pipeline_run_id,
        )
    except Exception as e:
        logger.debug("Failed to log ephemeral model %s: %s", model.full_name, e)
    return ModelResult(status="inlined")


def log_build(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    duration_ms: int,
    row_count: int | None,
    schema_changes: list[str],
    assertion_results: list[AssertionResult],
    pipeline_run_id: str | None = None,
    output: str | None = None,
) -> None:
    """Record a finished build in the run log, after its assertions ran.

    ``output`` is what a Python model printed while it ran; it follows the
    schema-change lines in the run log's output column.

    A failed severity=error assertion logs the build as "error" (the model's
    descendants are blocked, so calling it a success would contradict the rest
    of the run). Warnings leave it a success. The build's duration and row
    count are kept either way.
    """
    failed = [
        ar for ar in assertion_results
        if not ar.passed and (ar.severity or "error") == "error"
    ]
    error = None
    if failed:
        error = "assertion failed: " + "; ".join(
            f"{ar.expression} ({ar.detail})" if ar.detail else ar.expression
            for ar in failed
        )
    log_run(
        conn, "transform", model.full_name, "error" if failed else "success",
        duration_ms, row_count,
        error=error,
        log_output=_join_output(schema_changes, output),
        pipeline_run_id=pipeline_run_id,
    )


def _join_output(schema_changes: list[str], output: str | None) -> str | None:
    """The run log's output text: schema changes, then printed output."""
    parts = ["; ".join(schema_changes)] if schema_changes else []
    if output and output.strip():
        parts.append(output.rstrip())
    return "\n".join(parts) or None


def execute_single_model(
    db_path: str,
    model: SQLModel,
    force: bool,
    model_map: dict[str, SQLModel],
    db_config: object | None = None,
    project_dir: object | None = None,
    pipeline_run_id: str | None = None,
    batch_range: BatchRange | None = None,
    query_rewriter: Callable[[str], str] | None = None,
    upstream_built: bool = False,
    cancel: threading.Event | None = None,
) -> tuple[str, ModelResult]:
    """Execute a single model in its own connection (for parallel execution).

    If ``db_config`` is provided, the connection is opened through the
    warehouse backend (supports DuckLake). Otherwise falls back to the
    plain ``db_path`` open for the DuckDB backend.

    ``query_rewriter`` is the deferred run's rewriter. Workers are threads
    inside one run, so it arrives as an argument rather than through any
    per-thread or process-wide state: a worker of a non-deferred run gets
    None even while another run is deferring.

    Returns (model_full_name, ModelResult).
    """
    if db_config is not None:
        conn = open_warehouse(db_config, project_dir)
    else:
        conn = duckdb.connect(db_path)
    py_output: list[str] = []
    try:
        if cancel is not None and cancel.is_set():
            return model.full_name, ModelResult(status="cancelled")
        ensure_meta_table(conn)
        # Before change detection: a model built before its typo was refused
        # would otherwise be skipped as unchanged.
        check_config_values(model)
        model.upstream_hash = compute_upstream_hash(model, model_map)

        if model.materialized == "ephemeral":
            return model.full_name, record_ephemeral(
                conn, model, pipeline_run_id
            )

        changed = force or upstream_built or needs_build(conn, model)

        kept = held(conn, model.full_name)
        if kept:
            log_run(conn, "transform", model.full_name, "skipped", log_output=kept, pipeline_run_id=pipeline_run_id)
            return model.full_name, ModelResult(status="skipped", error=kept)

        if not changed:
            try_log_run(conn, "transform", model.full_name, "skipped", pipeline_run_id=pipeline_run_id)
            return model.full_name, ModelResult(status="skipped")

        from havn.engine.instrumentation import instrument_build

        schema_changes: list[str] = []
        with instrument_build(
            conn, model, project_dir=project_dir, pipeline_run_id=pipeline_run_id,
        ) as probe:
            duration_ms, row_count = execute_model(
                conn, model, schema_changes, model_map,
                snapshot_settings=(
                    snapshot_settings_for(project_dir)
                    if model.materialized == "snapshot"
                    else None
                ),
                batch_range=batch_range,
                force=force,
                run_id=pipeline_run_id,
                query_rewriter=query_rewriter,
                python_output=py_output,
                cancel=cancel,
            )
            probe.done(duration_ms, row_count)
        update_state(conn, model, duration_ms, row_count)

        # Run assertions (and the synthesised @grain check, if any). A
        # severity=error failure must surface as "assertion_failed" so the
        # orchestrator blocks descendants — same contract as the sequential path.
        assertion_results = checked_result(conn, model, cancel)
        if assertion_results:
            save_assertions(conn, model, assertion_results)
        log_build(
            conn, model, duration_ms, row_count, schema_changes,
            assertion_results, pipeline_run_id, output="".join(py_output),
        )
        if assertion_results:
            failed_error = [
                ar for ar in assertion_results
                if not ar.passed and (ar.severity or "error") == "error"
            ]
            if failed_error:
                invalidate_state(conn, model)
                return model.full_name, ModelResult(
                    status="assertion_failed",
                    duration_ms=duration_ms,
                    row_count=row_count,
                    assertions=assertion_results,
                    schema_changes=schema_changes,
                    output="".join(py_output),
                )

        clear_block(conn, model)

        # Auto-profile
        profile: ProfileResult | None = None
        if model.materialized in ("table", "incremental", "snapshot"):
            profile = profiled(conn, model, cancel)

        return model.full_name, ModelResult(
            status="built",
            duration_ms=duration_ms,
            row_count=row_count,
            assertions=assertion_results,
            profile=profile,
            schema_changes=schema_changes,
            output="".join(py_output),
        )

    except Exception as e:
        printed = "".join(py_output)
        if raise_if_stopped(e, cancel):
            log_run(conn, "transform", model.full_name, "cancelled", error=STOPPED,
                    log_output=printed or None, pipeline_run_id=pipeline_run_id)
            return model.full_name, ModelResult(status="cancelled", error=STOPPED, output=printed)
        why = with_file_line(with_hint(not_built_yet(str(e), model.query, model.path), model.query), model.query)
        try:
            log_run(
                conn, "transform", model.full_name, "error", error=why,
                log_output=getattr(e, "output", None) or printed or None,
                pipeline_run_id=pipeline_run_id,
            )
        except Exception as e2:
            logger.debug("Failed to log run error: %s", e2)
        return model.full_name, ModelResult(status="error", error=why, output=printed)
    finally:
        conn.close()

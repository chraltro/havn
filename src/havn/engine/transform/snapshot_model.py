"""Snapshot (SCD2) materialization: a row history of a source, kept by key."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Callable

import duckdb

from havn.engine.diff import row_hash_expr
from havn.engine.perf.capture import run_build_statement
from havn.engine.utils import quote_identifier, quote_list, validate_identifier

from .build_helpers import begin_unless_open, drop_conflicting, resolve_query
from .models import SQLModel
from .schema_change import apply_schema_plan, plan_schema_change

logger = logging.getLogger("havn.transform")


# ---------------------------------------------------------------------------
# Snapshot (SCD2) materialization
# ---------------------------------------------------------------------------


class SnapshotError(ValueError):
    """A snapshot model cannot be merged into its history table.

    Always raised before the first write to the target, so the refusal costs
    the caller a run and never a row of history.
    """


# Only a literal-shaped expression is accepted as the ``valid_to`` sentinel.
# It comes out of project.yml and is spliced into DDL, so it is kept to the
# shape of ``'9999-12-31'::TIMESTAMP`` or ``TIMESTAMP '9999-12-31'``.
_SENTINEL_RE = re.compile(r"^[A-Za-z0-9_'\-:. ()]+$")

# The meta column roles a snapshot target carries, in the order they are
# appended to the user's own columns.
SNAPSHOT_META_ROLES = ("valid_from", "valid_to", "is_current", "row_hash", "is_deleted")


@dataclass(frozen=True)
class SnapshotSettings:
    """Names and shape of the meta columns a snapshot writes.

    Defaults are havn's own spelling. A project migrating from dbt renames
    them once in project.yml under ``snapshots.meta_columns`` rather than
    rewriting every downstream model.
    """

    valid_from: str = "valid_from"
    valid_to: str = "valid_to"
    is_current: str = "is_current"
    row_hash: str = "row_hash"
    is_deleted: str = "is_deleted"
    # SQL literal written into an open row's valid_to instead of NULL.
    valid_to_current: str | None = None

    def names(self, *, with_deleted: bool) -> list[str]:
        """The meta column names this snapshot's target actually has."""
        out = [self.valid_from, self.valid_to, self.is_current, self.row_hash]
        if with_deleted:
            out.append(self.is_deleted)
        return out

    def open_valid_to(self) -> str:
        """The SQL an open row's ``valid_to`` is set to."""
        if not self.valid_to_current:
            return "CAST(NULL AS TIMESTAMP)"
        return self.valid_to_current


def snapshot_settings_from_config(config: object | None) -> SnapshotSettings:
    """Read ``snapshots:`` off a loaded project config, or fall back to defaults."""
    block = getattr(config, "snapshots", None)
    if block is None:
        return SnapshotSettings()
    overrides = dict(getattr(block, "meta_columns", {}) or {})
    unknown = [k for k in overrides if k not in SNAPSHOT_META_ROLES]
    if unknown:
        raise SnapshotError(
            f"project.yml snapshots.meta_columns: unknown meta column "
            f"{', '.join(sorted(unknown))}. Known roles: "
            f"{', '.join(SNAPSHOT_META_ROLES)}."
        )
    for role, name in overrides.items():
        validate_identifier(str(name), f"snapshots.meta_columns.{role}")
    sentinel = getattr(block, "valid_to_current", None)
    if sentinel is not None and not _SENTINEL_RE.match(str(sentinel)):
        raise SnapshotError(
            "project.yml snapshots.valid_to_current must be a literal such as "
            "\"'9999-12-31'::TIMESTAMP\"; "
            f"{sentinel!r} is not."
        )
    return SnapshotSettings(
        valid_from=str(overrides.get("valid_from", "valid_from")),
        valid_to=str(overrides.get("valid_to", "valid_to")),
        is_current=str(overrides.get("is_current", "is_current")),
        row_hash=str(overrides.get("row_hash", "row_hash")),
        is_deleted=str(overrides.get("is_deleted", "is_deleted")),
        valid_to_current=str(sentinel) if sentinel is not None else None,
    )


def snapshot_settings_for(project_dir: object | None) -> SnapshotSettings:
    """Load snapshot settings from a project directory, defaults on any failure."""
    if project_dir is None:
        return SnapshotSettings()
    try:
        from havn.config import load_project

        return snapshot_settings_from_config(load_project(project_dir))
    except SnapshotError:
        raise
    except Exception as e:
        logger.debug("Could not read snapshots config from %s: %s", project_dir, e)
        return SnapshotSettings()


def _snapshot_hash_columns(
    model: SQLModel,
    source_cols: list[str],
    keys: list[str],
) -> list[str]:
    """Which source columns feed ``row_hash``.

    ``check_cols`` narrows it to a named subset; anything else hashes every
    non-key column. The hash is stored under both strategies, so a timestamp
    snapshot still records what the row looked like even though the change
    decision is made on ``updated_at``.
    """
    lower = {c.lower(): c for c in source_cols}
    spec = (model.check_cols or "all").strip()
    if model.strategy == "check" and spec.lower() not in ("", "all"):
        wanted = [c.strip() for c in spec.split(",") if c.strip()]
        missing = [c for c in wanted if c.lower() not in lower]
        if missing:
            raise SnapshotError(
                f"Model {model.full_name}: check_cols names column(s) "
                f"{', '.join(missing)}, which the model's query does not select. "
                f"Available columns: {', '.join(source_cols)}."
            )
        return [lower[c.lower()] for c in wanted]
    key_set = {k.lower() for k in keys}
    non_key = [c for c in source_cols if c.lower() not in key_set]
    # A snapshot whose every column is part of the key still needs a hash to
    # compare, and hashing the key is the only honest answer there.
    return non_key or list(source_cols)


def execute_snapshot(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    actions: list[str] | None = None,
    model_map: dict[str, SQLModel] | None = None,
    settings: SnapshotSettings | None = None,
    query_rewriter: Callable[[str], str] | None = None,
) -> tuple[int, int]:
    """Merge the model's current rows into an SCD2 history table.

    Four statements, all inside one transaction:

    1. close the current row of every key whose source row changed,
    2. close (and optionally tombstone) every key that left the source,
    3. insert a row for every key that is new or changed,
    4. record the run.

    The key comparison is ``IS NOT DISTINCT FROM`` throughout, for the same
    reason the incremental path uses it: a plain ``=`` is NULL rather than
    TRUE when a key column is NULL, so a NULL-keyed row would never match its
    own history and would be re-inserted on every run.

    ``--force`` reaches here exactly like an ordinary run. It re-merges; it
    never drops the table, because forcing a rebuild must not be a way to
    lose history by accident. Dropping the table is the reset.
    """
    st = settings or SnapshotSettings()
    conn.execute(f"CREATE SCHEMA IF NOT EXISTS {model.schema}")
    start = time.perf_counter()

    if not model.unique_key:
        raise SnapshotError(
            f"Model {model.full_name}: materialized=snapshot needs a unique_key "
            "so a source row can be matched against its own history."
        )
    keys = [k.strip() for k in model.unique_key.split(",") if k.strip()]
    for k in keys:
        validate_identifier(k, "unique_key column")
    if model.strategy not in ("check", "timestamp"):
        raise SnapshotError(
            f"Model {model.full_name}: unknown snapshot strategy "
            f"'{model.strategy}'. Supported: check, timestamp."
        )
    if model.strategy == "timestamp":
        if not model.updated_at:
            raise SnapshotError(
                f"Model {model.full_name}: strategy=timestamp needs "
                "updated_at=<column> so the engine knows which column is the "
                "source's change clock."
            )
        validate_identifier(model.updated_at, "updated_at column")
    if model.hard_deletes not in ("ignore", "invalidate", "new_record"):
        raise SnapshotError(
            f"Model {model.full_name}: unknown hard_deletes policy "
            f"'{model.hard_deletes}'. Supported: ignore, invalidate, new_record."
        )

    track_deleted = model.hard_deletes == "new_record"
    meta_names = st.names(with_deleted=track_deleted)
    validate_identifier(model.name, "staging table name")
    staging = f"_havn_snapshot_{model.name}"
    deleted_tmp = f"_havn_snapshot_deleted_{model.name}"

    drop_conflicting(conn, model.schema, model.name, "snapshot")
    exists = conn.execute(
        "SELECT COUNT(*) FROM information_schema.tables "
        "WHERE table_catalog = current_database() "
        "AND table_schema = ? AND table_name = ? AND table_type = 'BASE TABLE'",
        [model.schema, model.name],
    ).fetchone()[0] > 0

    query = resolve_query(model, model_map, query_rewriter)
    run_build_statement(
        conn, f"CREATE OR REPLACE TEMP TABLE {staging} AS\n{query}", full_refresh=False
    )
    staging_cols = conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_name = ? AND table_catalog = 'temp' "
        "ORDER BY ordinal_position",
        [staging],
    ).fetchall()
    source_cols = [str(r[0]) for r in staging_cols]

    clash = [c for c in source_cols if c.lower() in {m.lower() for m in meta_names}]
    if clash:
        raise SnapshotError(
            f"Model {model.full_name}: the query selects column(s) "
            f"{', '.join(clash)}, which collide with the snapshot's own meta "
            f"columns ({', '.join(meta_names)}). Rename the column in the "
            "query, or rename the meta column under snapshots.meta_columns "
            "in project.yml."
        )
    missing_keys = [k for k in keys if k.lower() not in {c.lower() for c in source_cols}]
    if missing_keys:
        raise SnapshotError(
            f"Model {model.full_name}: unique_key column(s) "
            f"{', '.join(missing_keys)} are not selected by the query."
        )
    if model.strategy == "timestamp" and model.updated_at.lower() not in {
        c.lower() for c in source_cols
    }:
        raise SnapshotError(
            f"Model {model.full_name}: updated_at column '{model.updated_at}' "
            "is not selected by the query."
        )

    hash_cols = _snapshot_hash_columns(model, source_cols, keys)
    conn.execute(
        f"CREATE OR REPLACE TEMP TABLE {staging}_h AS "
        f'SELECT *, {row_hash_expr(hash_cols)} AS {quote_identifier(st.row_hash)} FROM {staging}'
    )
    staged = f"{staging}_h"

    # Key uniqueness, checked before the target is touched at all. DuckDB's
    # UPDATE ... FROM picks an arbitrary row when the source matches a target
    # row more than once, so a duplicate key would write whichever version the
    # scan happened to reach first. Refusing is the only deterministic answer.
    key_list = quote_list(keys)
    dupes = conn.execute(
        f"SELECT {key_list}, COUNT(*) AS n FROM {staged} "
        f"GROUP BY {key_list} HAVING COUNT(*) > 1 ORDER BY n DESC LIMIT 3"
    ).fetchall()
    if dupes:
        sample = "; ".join(
            "(" + ", ".join(str(v) for v in row[:-1]) + f") x{row[-1]}"
            for row in dupes
        )
        raise SnapshotError(
            f"Model {model.full_name}: unique_key ({', '.join(keys)}) is not "
            f"unique in the query's output: {sample}. Nothing was written -- "
            "the history table still holds exactly the rows it held before. "
            "De-duplicate the query (a QUALIFY row_number() filter is the "
            "usual fix) or widen unique_key."
        )

    # The timestamp strategy compares updated_at against the stored version,
    # and a NULL compares as neither newer nor unchanged: nothing closed the
    # current row and the "new key" insert fired again, so every run added
    # another is_current row for the same key. Refuse it like a duplicate key,
    # before anything is written.
    if model.strategy == "timestamp":
        null_rows = conn.execute(
            f'SELECT COUNT(*) FROM {staged} WHERE {quote_identifier(model.updated_at)} IS NULL'
        ).fetchone()[0]
        if null_rows:
            raise SnapshotError(
                f"Model {model.full_name}: {null_rows:,} row(s) have a NULL "
                f"updated_at ('{model.updated_at}'), so the timestamp strategy "
                "cannot tell whether they changed. Nothing was written. Filter "
                "them out, COALESCE them to a timestamp, or use strategy=check."
            )

    run_ts = "current_timestamp::TIMESTAMP"
    # The timestamp strategy dates a version from the source's own clock, so
    # replaying an old extract lands the version where it belongs in history
    # rather than at the moment of the replay.
    open_ts = f's."{model.updated_at}"::TIMESTAMP' if model.strategy == "timestamp" else run_ts
    src_select = ", ".join(f's."{c}"' for c in source_cols)

    if not exists:
        meta_select = (
            f'{open_ts} AS "{st.valid_from}", '
            f'{st.open_valid_to()} AS "{st.valid_to}", '
            f'TRUE AS "{st.is_current}", '
            f's."{st.row_hash}" AS "{st.row_hash}"'
        )
        if track_deleted:
            meta_select += f', FALSE AS "{st.is_deleted}"'
        conn.execute(
            f"CREATE TABLE {model.full_name} AS "
            f"SELECT {src_select}, {meta_select} FROM {staged} AS s"
        )
        duration_ms = int((time.perf_counter() - start) * 1000)
        row_count = conn.execute(
            f"SELECT count(*) FROM {model.full_name}"
        ).fetchone()[0]
        conn.execute(f"DROP TABLE IF EXISTS {staged}")
        conn.execute(f"DROP TABLE IF EXISTS {staging}")
        return duration_ms, row_count

    # Schema evolution. The target's meta columns are not in the query, so
    # they are held out of the diff; what is left is the user's own columns,
    # compared under append_new_columns: a new column is appended (NULL for
    # every historical row, exactly as dbt does it), a removed or retyped one
    # is refused, because rewriting history in place is not something a
    # snapshot is allowed to do quietly.
    #
    # Every meta name is held out, not only the ones this run writes.
    # Otherwise switching hard_deletes away from new_record left is_deleted
    # looking like a user column the query had dropped, and the policy
    # refused the write for good.
    from dataclasses import replace

    target_cols = [
        (str(r[0]), str(r[1]))
        for r in conn.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_catalog = current_database() "
            "AND table_schema = ? AND table_name = ? ORDER BY ordinal_position",
            [model.schema, model.name],
        ).fetchall()
    ]
    meta_lower = {m.lower() for m in st.names(with_deleted=True)}
    user_target_cols = [(n, t) for n, t in target_cols if n.lower() not in meta_lower]
    target_lower = {n.lower() for n, _ in target_cols}
    # A target built under hard_deletes=ignore or invalidate has no
    # is_deleted column. Switching to new_record makes it required, and the
    # evolution plan above never sees a meta column, so without this the
    # tombstone INSERT failed to bind on every run from then on.
    add_is_deleted = track_deleted and st.is_deleted.lower() not in target_lower
    plan = plan_schema_change(
        replace(model, on_schema_change="append_new_columns"),
        user_target_cols,
        [(str(n), str(t)) for n, t in staging_cols],
        keys,
    )

    key_match = " AND ".join(
        f'h.{quote_identifier(k)} IS NOT DISTINCT FROM s.{quote_identifier(k)}' for k in keys
    )
    if model.strategy == "timestamp":
        changed_pred = f's."{model.updated_at}"::TIMESTAMP > h."{st.valid_from}"'
        unchanged_pred = f'h."{st.valid_from}" >= s."{model.updated_at}"::TIMESTAMP'
    else:
        changed_pred = f'h.{quote_identifier(st.row_hash)} IS DISTINCT FROM s.{quote_identifier(st.row_hash)}'
        unchanged_pred = f'h.{quote_identifier(st.row_hash)} IS NOT DISTINCT FROM s.{quote_identifier(st.row_hash)}'
    # A tombstone is never "unchanged": the key coming back has to close the
    # tombstone and open a live version again.
    if track_deleted:
        changed_pred = f'(h."{st.is_deleted}" OR ({changed_pred}))'
        live_current = f'h."{st.is_current}" AND NOT h."{st.is_deleted}"'
    else:
        live_current = f'h."{st.is_current}"'

    owns_tx = begin_unless_open(conn)
    try:
        apply_schema_plan(conn, model, plan)
        if actions is not None:
            actions.extend(plan.describe())

        if add_is_deleted:
            conn.execute(
                f'ALTER TABLE {model.full_name} ADD COLUMN {quote_identifier(st.is_deleted)} '
                "BOOLEAN DEFAULT FALSE"
            )
            # Explicit, rather than trusting the DEFAULT to reach rows that
            # are already there: every version written before the switch was
            # a live one, so none of them is a tombstone.
            conn.execute(
                f'UPDATE {model.full_name} SET {quote_identifier(st.is_deleted)} = FALSE '
                f'WHERE "{st.is_deleted}" IS NULL'
            )
            line = f"added column {st.is_deleted} BOOLEAN"
            logger.info("%s: %s", model.full_name, line)
            if actions is not None:
                actions.append(line)

        # 1. Close the current version of every key whose source row changed.
        conn.execute(
            f"UPDATE {model.full_name} AS h "
            f'SET "{st.valid_to}" = {open_ts if model.strategy == "timestamp" else run_ts}, '
            f'"{st.is_current}" = FALSE '
            f"FROM {staged} AS s "
            f'WHERE {key_match} AND h."{st.is_current}" AND {changed_pred}'
        )

        # 2. Keys that left the source.
        if model.hard_deletes != "ignore":
            absent = (
                f"NOT EXISTS (SELECT 1 FROM {staged} AS s WHERE {key_match})"
            )
            if track_deleted:
                # Capture before closing: once is_current flips there is no
                # way to tell this run's departures from an older run's.
                departed_select = ", ".join(f'h."{c}"' for c in plan.columns)
                conn.execute(
                    f"CREATE OR REPLACE TEMP TABLE {deleted_tmp} AS "
                    f'SELECT {departed_select}, h.{quote_identifier(st.row_hash)} AS {quote_identifier(st.row_hash)} '
                    f"FROM {model.full_name} AS h "
                    f"WHERE {live_current} AND {absent}"
                )
            conn.execute(
                f"UPDATE {model.full_name} AS h "
                f'SET "{st.valid_to}" = {run_ts}, "{st.is_current}" = FALSE '
                f"WHERE {live_current} AND {absent}"
            )
            if track_deleted:
                tomb_cols = quote_list(plan.columns)
                tomb_select = ", ".join(f'd."{c}"' for c in plan.columns)
                conn.execute(
                    f"INSERT INTO {model.full_name} "
                    f'({tomb_cols}, "{st.valid_from}", "{st.valid_to}", '
                    f'"{st.is_current}", "{st.row_hash}", "{st.is_deleted}") '
                    f"SELECT {tomb_select}, {run_ts}, {st.open_valid_to()}, "
                    f'TRUE, d.{quote_identifier(st.row_hash)}, TRUE FROM {deleted_tmp} AS d'
                )
                conn.execute(f"DROP TABLE IF EXISTS {deleted_tmp}")

        # 3. Insert a version for every key that is new or changed. A key
        #    whose current version still matches is skipped, which is what
        #    makes an identical replay a no-op.
        insert_cols = quote_list(plan.columns)
        insert_select = ", ".join(f's."{c}"' for c in plan.columns)
        meta_cols = f'"{st.valid_from}", "{st.valid_to}", "{st.is_current}", "{st.row_hash}"'
        meta_values = (
            f'{open_ts}, {st.open_valid_to()}, TRUE, s."{st.row_hash}"'
        )
        if track_deleted:
            meta_cols += f', "{st.is_deleted}"'
            meta_values += ", FALSE"
        conn.execute(
            f"INSERT INTO {model.full_name} ({insert_cols}, {meta_cols}) "
            f"SELECT {insert_select}, {meta_values} FROM {staged} AS s "
            f"WHERE NOT EXISTS (SELECT 1 FROM {model.full_name} AS h "
            f"WHERE {key_match} AND {live_current} AND {unchanged_pred})"
        )

        conn.execute(f"DROP TABLE IF EXISTS {staged}")
        conn.execute(f"DROP TABLE IF EXISTS {staging}")
        if owns_tx:
            conn.execute("COMMIT")
    except Exception:
        if owns_tx:
            try:
                conn.execute("ROLLBACK")
            except duckdb.Error as rb_err:
                logger.debug("Rollback after failed snapshot merge failed: %s", rb_err)
        raise

    duration_ms = int((time.perf_counter() - start) * 1000)
    row_count = conn.execute(f"SELECT count(*) FROM {model.full_name}").fetchone()[0]
    return duration_ms, row_count

"""Whether a run builds a model or leaves it as it is, and why."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

import duckdb

from havn.engine.database import meta_column_exists, try_log_run

from .discovery import is_blocked
from .inputs import remembered, row_count, versions
from .models import SQLModel

# Run types that load raw data into the warehouse outside the model DAG.
SOURCE_LOAD_RUN_TYPES = ("ingest", "import", "connector_sync", "seed")

_FORCED = "Everything was to be built again"
_NEW = "It had not been built"
_EVERY_RUN = "It takes in what is new on every run"
#: What nobody watching a run needs to be told. The run log has it.
GOES_WITHOUT_SAYING = frozenset({_FORCED, _NEW, _EVERY_RUN})


@dataclass
class Decision:
    """``why`` a model is built, or why it is not."""

    build: bool
    why: str
    #: What it reads as it was before the build. A table that changes meanwhile then differs at the next run.
    read: dict[str, str] = field(default_factory=dict)


def decide(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    model_map: Mapping[str, SQLModel] | None = None,
    results: Mapping[str, str] | None = None,
    *,
    force: bool = False,
    rewritten: bool = False,
) -> Decision:
    """Decide for one model, given how the ones before it in the run ended.

    ``rewritten`` is for a query that reads other tables than it names, which
    cannot be compared here.
    """
    own = _own_reason(conn, model, force)
    built = [dep for dep in model.depends_on if (results or {}).get(dep) == "built"]
    why = own or (f"New build of {', '.join(built)}" if built else _newer_input(conn, model))
    if not why:
        return Decision(False, "Nothing has changed since it was built")
    if model.materialized != "table" or rewritten or model_map is None:
        return Decision(True, why)
    read, unknown = versions(conn, model, dict(model_map))
    if own:
        return Decision(True, own, read)
    before = remembered(conn, model)
    if not read or not before:
        return Decision(True, f"{why}, and {unknown}" if unknown else why, read)
    changed = sorted(name for name in read.keys() | before.keys() if read.get(name) != before.get(name))
    if changed:
        return Decision(True, f"{', '.join(changed)} changed", read)
    return Decision(False, f"{why}, with the same rows as before", read)


def needs_build(conn: duckdb.DuckDBPyConnection, model: SQLModel) -> bool:
    """Whether a run of ``model`` alone has a reason to build it, before what it reads is compared.

    Wider than ``has_changed``, which only says whether the definition
    moved and backs "edited since build" in the UI and the
    ``state:modified`` selector.
    """
    return bool(_own_reason(conn, model, False) or _newer_input(conn, model))


def leave_as_it_is(
    conn: duckdb.DuckDBPyConnection, model: SQLModel, decision: Decision, pipeline_run_id: str | None = None,
    *, log: bool = True,
) -> None:
    """Record a model that is not built. A table that was compared is as fresh as if it had been."""
    if decision.read:
        conn.execute("UPDATE _havn.model_state SET last_run_at = current_timestamp WHERE model_path = ?",
                     [model.full_name])
    if log:
        try_log_run(conn, "transform", model.full_name, "skipped", pipeline_run_id=pipeline_run_id,
                    reason=decision.why)


def _own_reason(conn: duckdb.DuckDBPyConnection, model: SQLModel, force: bool) -> str | None:
    """What makes ``model`` one to build whatever its inputs hold."""
    if force:
        return _FORCED
    row = conn.execute(
        "SELECT content_hash, upstream_hash FROM _havn.model_state WHERE model_path = ?", [model.full_name],
    ).fetchone()
    if row is None:
        return _NEW
    if row[0] != model.content_hash:
        return "Its file changed"
    if row[1] != model.upstream_hash:
        return "The file of a model above it changed"
    # A model whose last build an error assertion rejected has an unchanged
    # definition but must still be rebuilt and re-checked, or a rerun would
    # wave it through.
    if is_blocked(conn, model):
        return "A check stopped its last build"
    if _is_gone(conn, model):
        return "Its table was gone"
    # Snapshot and incremental models (microbatch included) exist to pick up
    # new source data, and their SQL does not change between runs -- so
    # judging them by their definition skipped them forever: a scheduled run
    # recorded no new history and ingested no new windows. They are built to
    # be re-run cheaply, so they always run.
    if model.materialized == "snapshot" or (model.materialized == "incremental" and _rerun_safe(model)):
        return _EVERY_RUN
    return None


def _is_gone(conn: duckdb.DuckDBPyConnection, model: SQLModel) -> bool:
    """Whether what the model built has been dropped since."""
    if model.materialized == "ephemeral":
        return False
    return conn.execute(
        "SELECT 1 FROM information_schema.tables WHERE table_catalog = current_database() "
        "AND lower(table_schema) = lower(?) AND lower(table_name) = lower(?)", [model.schema, model.name],
    ).fetchone() is None


def _newer_input(conn: duckdb.DuckDBPyConnection, model: SQLModel) -> str | None:
    """What may have given a table model's inputs newer data than its last build.

    A table's SQL does not change when its inputs get new rows, so judged by
    its definition alone it stayed on old data until ``--force``:

    - an input model rebuilt in an earlier, narrower run (``havn transform
      silver.x`` refreshes silver.x but not the gold table reading it);
    - a raw source (``landing.*``) reloaded by an ingest, import, connector
      sync or seed.

    A dependency with a ``model_state`` row is an input model and counts when
    it was built after this one. Anything else is a raw source and counts
    when a successful load was logged after this model's build. The run log
    says *that* raw data arrived, not which table, so :func:`decide` compares
    what the model reads before it builds. What somebody wrote outside havn
    is in no log, and is seen when a table has another number of rows.

    Within one run, parents that were built are known from its results. Views
    read their inputs live and never need this, and a plain ``append``
    incremental would duplicate rows if re-run, so only tables are considered.
    """
    if model.materialized != "table" or not model.depends_on:
        return None
    if not (meta_column_exists(conn, "model_state") and meta_column_exists(conn, "run_log")):
        return None
    deps = sorted(model.depends_on)
    try:
        row = conn.execute(
            "SELECT last_run_at FROM _havn.model_state WHERE model_path = ?",
            [model.full_name],
        ).fetchone()
        if row is None or row[0] is None:
            return None  # never built, which is a reason of its own
        built_at = row[0]
        placeholders = ", ".join("?" for _ in deps)
        # Views and ephemerals hold no data of their own: a view reads its
        # inputs live and is only rebuilt when its SQL changes, an ephemeral
        # is recorded on every run without being built. Their timestamps say
        # nothing about their data, so they are treated like the raw sources
        # they read through to. (A table reached through a view that was
        # rebuilt in a narrower run is not seen this way; --force covers it.)
        dep_rows = conn.execute(
            f"SELECT model_path, last_run_at FROM _havn.model_state "
            f"WHERE model_path IN ({placeholders}) AND materialized_as NOT IN ('ephemeral', 'view')",
            deps,
        ).fetchall()
        newer = sorted(name for name, ts in dep_rows if ts is not None and ts > built_at)
        if newer:
            return f"New run of {', '.join(newer)}"
        types = ", ".join("?" for _ in SOURCE_LOAD_RUN_TYPES)
        # When every input is a built model, a load is not what brings news.
        hit = len(dep_rows) < len(deps) and conn.execute(
            f"""
            SELECT 1 FROM _havn.run_log
            WHERE status = 'success' AND run_type IN ({types})
              AND started_at + to_milliseconds(CAST(COALESCE(duration_ms, 0) AS BIGINT)) > ?
            LIMIT 1
            """,
            [*SOURCE_LOAD_RUN_TYPES, built_at],
        ).fetchone()
    except duckdb.CatalogException:
        return None
    return "New data was loaded" if hit else _another_count(conn, model)


def _another_count(conn: duckdb.DuckDBPyConnection, model: SQLModel) -> str | None:
    """A table ``model`` was built from that has more or fewer rows now, however they came."""
    for source, version in sorted(remembered(conn, model).items()):
        try:
            rows = row_count(conn, source)
        except ValueError:
            continue
        if not version.startswith(f"{rows}:"):
            return f"{source} changed"
    return None


def _rerun_safe(model: SQLModel) -> bool:
    """Whether running an incremental model again without new data is a no-op.

    merge and delete+insert replace by key, microbatch reprocesses only open
    windows, and a filtered append reads only rows newer than the target. A
    plain append with no filter re-inserts everything it selects, so running
    it every time would duplicate rows: it keeps the changed-or-blocked rule.
    """
    strategy = (model.incremental_strategy or "delete+insert").lower()
    if strategy == "microbatch" or model.cdc_op:
        return True
    if strategy == "append" or not model.unique_key:
        # Nothing to replace by, so only what bounds the read keeps a second run from adding again.
        return bool(model.incremental_filter or model.watermark)
    return True

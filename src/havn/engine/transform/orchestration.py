"""Pipeline orchestration: sequential and parallel transform runners."""

from __future__ import annotations

import logging
import threading
import uuid
from dataclasses import dataclass, field
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable

import duckdb
from havn.console import HavnConsole
from rich.markup import escape

from havn.engine.database import ensure_meta_table, log_run
from havn.engine.holds import held
from havn.engine.other_dialects import with_hint
from havn.engine.unbuilt import not_built_yet
from havn.engine.pipeline_alerts import send_assertion_alert
from havn.engine.run_origin import stop_asked

from .bind import with_file_line
from .config_checks import ConfigValueError, check_config_values
from .discovery import (
    _compute_upstream_hash,
    _clear_block,
    _invalidate_state,
    _needs_build,
    blocked_models,
    _update_state,
    build_dag,
    build_dag_tiers,
    discover_all_models,
    discover_models,
)
from .execution import (
    STOPPED,
    _checked,
    _execute_single_model,
    _log_build,
    _profiled,
    _record_ephemeral,
    _stopped,
    execute_model,
)
from .microbatch import BatchRange
from .snapshot_model import snapshot_settings_for
from .models import ModelResult, SQLModel
from .quality import _save_assertions

console = HavnConsole()
logger = logging.getLogger("havn.transform")

# The pipeline engine calls ``build_one_model`` from several worker threads,
# so snapshot captures take turns, and the engine takes the same lock around
# starting, finishing and garbage-collecting a Rewind run (GC must not delete
# what a capture is writing). Rewind's metadata connection itself is reached
# through per-call cursors (``snapshots._ensure_meta_db``).
_SNAPSHOT_CAPTURE_LOCK = threading.Lock()


def run_transform(
    conn: duckdb.DuckDBPyConnection,
    transform_dir: Path,
    targets: list[str] | None = None,
    force: bool = False,
    parallel: bool = False,
    max_workers: int = 4,
    db_path: str | None = None,
    project_dir: Path | None = None,
    rewind_config: object | None = None,
    run_id: str | None = None,
    pipeline_run_id: str | None = None,
    db_config: object | None = None,
    exclude: list[str] | None = None,
    batch_range: BatchRange | None = None,
    defer: object | None = None,
    assertion_alerts: bool = True,
    unit_tests: bool | None = None,
) -> dict[str, str]:
    """Run the full transformation pipeline.

    Args:
        conn: DuckDB connection
        transform_dir: Path to transform/ directory
        targets: Graph selectors picking what to run (None or ["all"] = every
            model). See :func:`havn.engine.selectors.select_models` for the
            grammar: ``+x``, ``x+``, ``@x``, ``gold.fct_*``, ``tag:daily``,
            ``state:modified`` and so on. Plain ``schema.name`` still means
            exactly that model.
        force: Force rebuild even if unchanged
        parallel: Enable parallel execution of independent models
        max_workers: Max number of parallel workers
        db_path: Explicit database path (required for parallel mode)
        project_dir: Project root, where project.yml is read (deny rules,
            alerts, snapshot settings). Default: the parent of ``transform_dir``.
        rewind_config: RewindConfig from project settings
        run_id: Pipeline run ID (for snapshot tagging)
        pipeline_run_id: Shared ID grouping all model executions in this pipeline run
        exclude: Selectors whose matches are subtracted from ``targets``.
        batch_range: An explicit event-time range for microbatch models, from
            ``--event-time-start`` / ``--event-time-end``. Microbatch models
            process exactly these windows instead of resuming from recorded
            state; every other model ignores it, except that an
            ``incremental_filter`` may use ``{start}`` and ``{end}``.
        defer: A ``havn.engine.defer.DeferSpec`` from
            ``havn.engine.defer.resolve_defer``, or None for an ordinary run.
            When given, the other environment's warehouse is attached
            read-only for the length of the run and every model reference
            this warehouse cannot satisfy is read from there instead. Writes
            are unaffected: they always land in this warehouse.
        assertion_alerts: Send ``alerts.on_assertion_failure`` when an
            assertion rejects a model. Off for builds that are a trial or
            are undone on failure (a PR, a branch warehouse, a deploy).
        unit_tests: Run the models' unit tests first and hold back a model
            whose test fails. None follows ``quality.unit_tests_before_build``.

    Returns:
        Dict of model_name -> status ("built", "skipped", "error")
    """
    # Generate a pipeline_run_id if not provided, so all models share the same group
    if pipeline_run_id is None:
        pipeline_run_id = str(uuid.uuid4())

    ensure_meta_table(conn)
    # The full project is always needed for change detection: upstream hashes
    # are computed over the whole DAG, even when only a subset is executed.
    # "The whole DAG" includes installed packages, so go through the project
    # root whenever transform_dir is a project's own -- a caller that handed
    # us some other directory meant that directory and nothing else.
    project_dir = Path(project_dir) if project_dir else transform_dir.parent
    if project_dir / "transform" == transform_dir:
        all_models = discover_all_models(project_dir)
    else:
        all_models = discover_models(transform_dir)

    if not all_models:
        console.print("[yellow]No SQL models found in transform/[/yellow]")
        return {}

    # Filter to the selection if one was given. `models` is the execution set;
    # the entries are the same objects as in `all_models`, so hashes computed
    # against the full map are visible here too.
    models = all_models
    if (targets and targets != ["all"]) or exclude:
        from havn.engine.selectors import select_models

        selection = select_models(
            targets,
            all_models,
            conn=conn,
            project_dir=project_dir,
            exclude=exclude,
        )
        chosen = set(selection.selected)
        models = [m for m in all_models if m.full_name in chosen]
        if not models:
            all_names = [m.full_name for m in all_models]
            asked = ", ".join(targets or ["all"])
            console.print(f"[yellow]No models matched targets: {asked}[/yellow]")
            for warning in selection.warnings:
                console.print(f"[yellow]{warning}[/yellow]")
            if all_names:
                console.print(f"[dim]Available models: {', '.join(all_names)}[/dim]")
            return {}

    # Defer: attach the other environment before the first model and detach in
    # the context manager's finally, so a crash mid-run still releases it.
    # Parallel workers open their own connections to this same file, which
    # DuckDB serves from one shared instance, so they inherit the attach.
    #
    # The rewriter the session yields belongs to this run alone and is passed
    # explicitly all the way down to ``resolve_query``. It is never stashed
    # anywhere another run could read it: two runs can be in flight in one
    # process (``POST /api/transform`` and the scheduler both run outside the
    # pipeline lock), and a run with ``defer=None`` must build exactly what it
    # would have built alone.
    from havn.engine.instrumentation import instrument_run, instrument_step

    # One run span and, at the end, regression checks over every build this
    # run recorded. A caller already instrumenting this pipeline_run_id
    # keeps its own run; this one then joins it.
    with instrument_run(
        conn, project_dir=project_dir, pipeline_run_id=pipeline_run_id, kind="transform",
        attributes={"havn.run.parallel": parallel, "havn.run.selected": len(models)},
    ), instrument_step(pipeline_run_id, "transform", "transform"), \
            _defer_context(conn, defer, models) as query_rewriter:
        if parallel:
            return _run_transform_parallel(
                conn, models, force, max_workers, db_path=db_path,
                project_dir=project_dir, rewind_config=rewind_config, run_id=run_id,
                pipeline_run_id=pipeline_run_id, db_config=db_config,
                all_models=all_models, batch_range=batch_range,
                query_rewriter=query_rewriter, assertion_alerts=assertion_alerts,
                unit_tests=unit_tests,
            )
        return _run_transform_sequential(
            conn, models, force,
            project_dir=project_dir, rewind_config=rewind_config, run_id=run_id,
            pipeline_run_id=pipeline_run_id, all_models=all_models,
            batch_range=batch_range, query_rewriter=query_rewriter,
            assertion_alerts=assertion_alerts, unit_tests=unit_tests,
        )


def _defer_context(
    conn: duckdb.DuckDBPyConnection,
    defer: object | None,
    models: list[SQLModel],
):
    """The defer session for this run, or a no-op context when not deferring.

    Either way the context yields what the run should use as its query
    rewriter: the deferred run's redirects, or None.
    """
    if defer is None:
        from contextlib import nullcontext

        return nullcontext(None)
    from havn.engine.defer import defer_session

    defer.local_models = {m.full_name for m in models}
    return defer_session(conn, defer, on_message=lambda msg: console.print(f"  [dim]{msg}[/dim]"))


def _hash_full_dag(
    models: list[SQLModel],
    all_models: list[SQLModel] | None,
) -> tuple[list[SQLModel], dict[str, SQLModel]]:
    """Set ``upstream_hash`` across the whole project, return what to execute.

    Change detection has to see the full DAG. Targeted runs used to filter the
    model list before the DAG was built, so ``_compute_upstream_hash`` found
    none of a model's upstreams in the map and stored ``sha256("")`` as its
    upstream hash. A later full run then read a different hash for the same
    unchanged model and rebuilt it.

    Hashing walks every model in topological order (dependencies must have
    their own ``upstream_hash`` set before it is read), while the returned
    list holds only the models that were selected for execution. Both lists
    reference the same ``SQLModel`` objects, so the hashes are visible to the
    caller either way.
    """
    full = all_models if all_models is not None else models
    full_ordered = build_dag(full)
    full_map = {m.full_name: m for m in full_ordered}
    for model in full_ordered:
        model.upstream_hash = _compute_upstream_hash(model, full_map)

    selected = {m.full_name for m in models}
    ordered = [m for m in full_ordered if m.full_name in selected]
    return ordered, full_map


def _evaluate_deny_rules(
    models: list[SQLModel],
    project_dir: Path | None,
) -> dict[str, str]:
    """Return a dict of ``{model_full_name: reason}`` for every model that
    violates a project-level deny rule.

    Loaded once per pipeline run. Failure to load the project config is
    treated as "no rules" rather than aborting — denial is opt-in via
    ``policies.deny`` and should never break a previously working build
    that didn't declare any.
    """
    if project_dir is None:
        return {}
    try:
        from havn.config import load_project
        cfg = load_project(project_dir)
    except Exception as e:
        logger.debug("Could not load project config for deny rules: %s", e)
        return {}
    deny_rules = list(cfg.policies.deny) if cfg.policies and cfg.policies.deny else []
    if not deny_rules:
        return {}

    from .deny import violated_rules

    out: dict[str, str] = {}
    for model in models:
        for rule in violated_rules(model, deny_rules)[:1]:
            reason = f" ({rule.reason})" if rule.reason else ""
            out[model.full_name] = f"column {rule.column!r} forbidden in schema {model.schema!r}{reason}"
    return out


def refused_models(
    conn: duckdb.DuckDBPyConnection,
    models: list[SQLModel],
    project_dir: Path | None,
    *,
    unit_tests: bool | None = None,
    ran: list | None = None,
) -> dict[str, tuple[str, str]]:
    """``{model: (status, reason)}`` for what must not be built in this run.

    A model a ``policies.deny`` rule forbids ("policy_denied"), and one whose
    unit tests fail ("error"). Asked before anything is built, so the tables
    of a model with a failing test stay as they were, and callers hold back
    what is below it like any other failure. ``unit_tests`` None follows
    ``quality.unit_tests_before_build``, and ``ran`` is given the result of each test.
    """
    out = {
        name: ("policy_denied", f"policy_denied: {reason}")
        for name, reason in _evaluate_deny_rules(models, project_dir).items()
    }
    if project_dir is None:
        return out
    if unit_tests is None:
        try:
            from havn.config import load_project

            unit_tests = load_project(project_dir).quality.unit_tests_before_build
        except Exception as e:
            logger.debug("Could not load project config for unit tests: %s", e)
            unit_tests = True
    if unit_tests:
        from havn.engine.unit_tests import failing_before_build

        for name, reason in failing_before_build(project_dir, models, conn, ran).items():
            out.setdefault(name, ("error", reason))
    return out


def _parent_built(model: SQLModel, results: dict[str, str]) -> bool:
    """Whether any of ``model``'s parents was built earlier in this run."""
    return any(results.get(dep) == "built" for dep in model.depends_on)


@dataclass
class ModelOutcome:
    """What building one model came to, for callers that report per model."""

    status: str  # a run_transform status: built, skipped, error, assertion_failed, ...
    duration_ms: int = 0
    row_count: int | None = 0
    error: str | None = None
    # The assertions evaluated on this build, passed or not. The live runner
    # rolls a refresh back when an error assertion fails, which also rolls
    # back their stored results, and saves them again from here.
    assertion_results: list = field(default_factory=list)

    def checks(self) -> dict | None:
        """How many of the model's checks held and how many did not. None when none ran."""
        if not self.assertion_results:
            return None
        passed = sum(1 for ar in self.assertion_results if ar.passed)
        return {"passed": passed, "failed": len(self.assertion_results) - passed}


def _source_freshness_gate(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    results: dict[str, str],
    blocked: set[str],
    pipeline_run_id: str | None,
    *,
    log_runs: bool = True,
    echo: bool = True,
) -> ModelOutcome | None:
    """The @source_freshness pre-check, shared by both runners.

    Returns a ``source_stale`` outcome (and records it in ``results`` and
    ``blocked``) when an error-severity source is stale; None when the model
    may build. Stale warning-severity sources are printed and do not stop it.
    """
    if not model.source_freshness:
        return None
    from .quality import _save_source_freshness, check_source_freshness

    sf_results = check_source_freshness(conn, model.source_freshness)
    _save_source_freshness(conn, model, sf_results)
    blocking = [
        r for r in sf_results
        if r["is_stale"] and r.get("severity", "error") == "error"
    ]
    for r in sf_results:
        if r["is_stale"] and echo:
            age = (
                f"{r['age_seconds']:.0f}s" if r.get("age_seconds") is not None else "n/a"
            )
            sev_color = "red" if r.get("severity", "error") == "error" else "yellow"
            console.print(
                f"         [{sev_color}]stale[/{sev_color}]  source: {r['table']} "
                f"(age={age}, max={r['max_age_seconds']}s)"
            )
    if not blocking:
        return None
    error = f"source stale: {', '.join(b['table'] for b in blocking)}"
    results[model.full_name] = "source_stale"
    blocked.add(model.full_name)
    if log_runs:
        try:
            log_run(
                conn, "transform", model.full_name, "skipped",
                0, 0, error=error, pipeline_run_id=pipeline_run_id,
            )
        except Exception:
            pass
    return ModelOutcome("source_stale", error=error)


def _silent(*_args, **_kwargs) -> None:
    return None


def build_one_model(
    conn: duckdb.DuckDBPyConnection,
    model: SQLModel,
    model_map: dict[str, SQLModel],
    results: dict[str, str],
    blocked: set[str],
    *,
    force: bool = False,
    project_dir: Path | None = None,
    rewind_config: object | None = None,
    run_id: str | None = None,
    pipeline_run_id: str | None = None,
    batch_range: BatchRange | None = None,
    query_rewriter: Callable[[str], str] | None = None,
    run_profiles: dict[str, object] | None = None,
    log_runs: bool = True,
    assertions: bool = True,
    profile: bool = True,
    echo: bool = True,
    assertion_alerts: bool = True,
    cancel: threading.Event | None = None,
) -> ModelOutcome:
    """Build one model the way ``havn transform`` does.

    Skips it when nothing changed (unless ``force`` or a parent was built in
    this run), skips it behind a blocked parent, runs its assertions and
    blocks it on a failed error assertion, profiles it, and records the run.
    ``results`` and ``blocked`` belong to the caller's run and are updated
    here; ``model_map`` must hold the whole project with upstream hashes set
    (see ``_hash_full_dag``). Profiles go into ``run_profiles`` for
    :func:`detect_run_anomalies` at the end of the run.

    Shared by the sequential runner, job runs and the live runner. The live
    runner refreshes a model every few seconds, so it turns down what would
    flood the warehouse: ``log_runs=False`` writes nothing to ``run_log``
    (it aggregates refreshes itself), ``assertions`` / ``profile`` are only
    on when its intervals say they are due, and ``echo=False`` keeps the
    console quiet. Everything else -- change detection, blocking, state --
    is the same code path.

    The web UI's runner calls this from several worker threads with shared
    ``results`` / ``blocked`` / ``run_profiles``, each on its own cursor.
    That is safe as long as a model is only built once its parents have
    finished: this function writes only its own model's entries and reads its
    parents', each with a single dict or set operation.

    ``cancel`` stops the build where it is; by default that of the operation
    this thread is part of (:func:`havn.engine.run_origin.stop_asked`). The
    statement in flight is rolled back, the outcome is ``"cancelled"``, and
    nothing below the model builds in this run.
    """
    say = console.print if echo else _silent
    cancel = cancel or stop_asked()
    if model.full_name in results:
        # Already handled (e.g. policy-denied before the run).
        return ModelOutcome(results[model.full_name])
    if cancel is not None and cancel.is_set():
        results[model.full_name] = "cancelled"
        return ModelOutcome("cancelled", error="Stopped before it started")
    # A parent rebuilt in this run (new data in an incremental or
    # snapshot, a block lifted) means this model's inputs moved even
    # though its SQL did not, so it is rebuilt too: that is how new data
    # reaches downstream tables.
    changed = force or _parent_built(model, results) or _needs_build(conn, model)
    label = f"[bold]{model.full_name}[/bold] ({model.materialized})"

    # If any upstream is blocked (error / failed-error-assertion / stale
    # source), skip this model with a clear reason.
    upstream_blocked = [d for d in model.depends_on if d in blocked]
    if upstream_blocked:
        say(
            f"  [yellow]skip[/yellow]  {label}: upstream blocked "
            f"({', '.join(upstream_blocked)})"
        )
        results[model.full_name] = "skipped_upstream_blocked"
        blocked.add(model.full_name)
        if log_runs:
            try:
                log_run(
                    conn, "transform", model.full_name, "skipped",
                    0, 0,
                    error=f"upstream blocked: {', '.join(upstream_blocked)}",
                    pipeline_run_id=pipeline_run_id,
                )
            except Exception:
                pass
        return ModelOutcome("skipped_upstream_blocked",
                            error=f"upstream blocked: {', '.join(upstream_blocked)}")

    py_output: list[str] = []

    def failed(e: Exception) -> ModelOutcome:
        if _stopped(e, cancel):
            if log_runs:
                log_run(conn, "transform", model.full_name, "cancelled", error=STOPPED,
                        log_output="".join(py_output) or None, pipeline_run_id=pipeline_run_id)
            say(f"  [yellow]stop[/yellow]  {label}: {STOPPED}")
            results[model.full_name] = "cancelled"
            blocked.add(model.full_name)
            return ModelOutcome("cancelled", error=STOPPED)
        why = with_file_line(with_hint(not_built_yet(str(e), model.query, model.path), model.query), model.query)
        if log_runs:
            log_run(
                conn, "transform", model.full_name, "error", error=why,
                log_output=getattr(e, "output", None) or "".join(py_output) or None,
                pipeline_run_id=pipeline_run_id,
            )
        say(f"  [red]fail[/red]  {label}: {escape(why)}")
        if echo:
            _print_python_output(py_output)
        results[model.full_name] = "error"
        blocked.add(model.full_name)
        return ModelOutcome("error", error=why)

    # Before change detection: a model built before its typo was refused
    # would otherwise be skipped as unchanged.
    try:
        check_config_values(model)
    except ConfigValueError as e:
        return failed(e)

    # Ephemeral models are never built: every consumer carries their query
    # as a CTE instead. Reported as "inlined" rather than "skipped", which
    # would read as "unchanged, the table on disk is current".
    if model.materialized == "ephemeral":
        say(f"  [dim]inline[/dim]  {label}")
        results[model.full_name] = _record_ephemeral(
            conn, model, pipeline_run_id
        ).status
        return ModelOutcome(results[model.full_name])

    kept = held(conn, model.full_name)
    if kept:
        say(f"  [yellow]hold[/yellow]  {label}: {escape(kept)}")
        results[model.full_name] = "skipped"
        if log_runs:
            log_run(conn, "transform", model.full_name, "skipped", log_output=kept, pipeline_run_id=pipeline_run_id)
        return ModelOutcome("skipped", error=kept)

    if not changed:
        say(f"  [dim]skip[/dim]  {label}")
        results[model.full_name] = "skipped"
        if log_runs:
            try:
                log_run(conn, "transform", model.full_name, "skipped", 0, 0, pipeline_run_id=pipeline_run_id)
            except Exception:
                pass
        return ModelOutcome("skipped")

    stale = _source_freshness_gate(
        conn, model, results, blocked, pipeline_run_id, log_runs=log_runs, echo=echo
    )
    if stale is not None:
        return stale

    try:
        from havn.engine.instrumentation import instrument_build

        schema_changes: list[str] = []
        # Perf capture, trace span and lineage events for this build; see
        # havn.engine.instrumentation. Never fails the build.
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
        _update_state(conn, model, duration_ms, row_count)

        suffix = f" ({row_count:,} rows, {duration_ms}ms)" if row_count else f" ({duration_ms}ms)"
        say(f"  [green]done[/green]  {label}{suffix}")
        for change in schema_changes:
            say(f"         [cyan]schema[/cyan]  {escape(change)}")
        if echo:
            _print_python_output(py_output)

        # Capture snapshot for Pipeline Rewind
        if project_dir and run_id:
            try:
                from havn.engine.snapshots import RewindConfig, capture_snapshot
                rw_cfg = None
                if rewind_config is not None:
                    rw_cfg = RewindConfig(
                        enabled=getattr(rewind_config, "enabled", True),
                        retention=getattr(rewind_config, "retention", "7d"),
                        max_storage=getattr(rewind_config, "max_storage", None),
                        dedup=getattr(rewind_config, "dedup", True),
                        exclude=getattr(rewind_config, "exclude", []),
                    )
                with _SNAPSHOT_CAPTURE_LOCK:
                    capture_snapshot(project_dir, conn, model.full_name, run_id, row_count, rw_cfg)
            except Exception as snap_err:
                logger.warning("Snapshot capture failed for %s: %s", model.full_name, snap_err)

        # Run data quality assertions (and the synthesised @grain check
        # if model.grain is set — both are evaluated by run_assertions).
        assertion_results = []
        if assertions and (model.assertions or model.grain):
            assertion_results = _checked(conn, model, cancel)
            _save_assertions(conn, model, assertion_results)
        if log_runs:
            _log_build(
                conn, model, duration_ms, row_count, schema_changes,
                assertion_results, pipeline_run_id, output="".join(py_output),
            )
        if assertion_results:
            _print_assertions(say, assertion_results)

            failed_error = [ar for ar in assertion_results if not ar.passed and (ar.severity or "error") == "error"]
            if failed_error:
                # Severity=error assertions halt this model AND its
                # descendants — keeping bad data from cascading downstream.
                results[model.full_name] = "assertion_failed"
                blocked.add(model.full_name)
                _invalidate_state(conn, model)
                if assertion_alerts:
                    send_assertion_alert(project_dir, model.full_name, failed_error, conn)
                return ModelOutcome(
                    "assertion_failed", duration_ms, row_count,
                    error="; ".join(f"assert {ar.expression}: {ar.detail}" for ar in failed_error),
                    assertion_results=assertion_results,
                )
        _clear_block(conn, model)

        # Auto-profile for tables
        if profile and model.materialized in ("table", "incremental", "snapshot"):
            prof = _profiled(conn, model, cancel)
            if prof is not None:
                if run_profiles is not None:
                    run_profiles[model.full_name] = prof
                _print_null_warning(say, prof)

        results[model.full_name] = "built"
        return ModelOutcome("built", duration_ms, row_count, assertion_results=assertion_results)

    except Exception as e:
        return failed(e)


def _print_refused(name: str, status: str, reason: str) -> None:
    word = "deny" if status == "policy_denied" else "fail"
    console.print(f"  [red]{word}[/red]  [bold]{escape(name)}[/bold]: {escape(reason.removeprefix('policy_denied: '))}")


def _print_assertions(say: Callable[..., None], assertion_results: list) -> None:
    """One line per evaluated assertion: pass, FAIL (error) or WARN (warn)."""
    for ar in assertion_results:
        if ar.passed:
            say(f"         [green]pass[/green]  assert: {escape(ar.expression)}")
        else:
            sev = ar.severity or "error"
            sev_color = "red" if sev == "error" else "yellow"
            sev_label = "FAIL" if sev == "error" else "WARN"
            say(
                f"         [{sev_color}]{sev_label}[/{sev_color}]  "
                f"assert: {escape(ar.expression)} ({escape(str(ar.detail))})"
            )


def _print_null_warning(say: Callable[..., None], prof: object) -> None:
    """Warn about the columns of a fresh profile that are more than half null."""
    null_pcts = getattr(prof, "null_percentages", None) or {}
    null_alerts = [col for col, pct in null_pcts.items() if pct > 50.0]
    if null_alerts:
        listed = ", ".join(f"{c}({null_pcts[c]}%)" for c in null_alerts)
        say(f"         [yellow]warn[/yellow]  high nulls: {escape(listed)}")


def _report_worker_result(model: SQLModel | None, model_name: str, result: object) -> None:
    """Print what a parallel worker's build came to, as ``build_one_model`` would.

    Workers run on their own threads and print nothing; the tier is reported
    here once every worker is done, with the lines the sequential runner
    prints: the build line, schema changes, what a Python model printed, every
    assertion (passed, warned or failed) and the high-null warning.
    """
    materialized = f" ({model.materialized})" if model is not None else ""
    label = f"[bold]{escape(model_name)}[/bold]{materialized}"
    status = result.status
    if status == "skipped":
        if result.error:
            console.print(f"  [yellow]hold[/yellow]  {label}: {escape(result.error)}")
        else:
            console.print(f"  [dim]skip[/dim]  {label}")
        return
    if status == "inlined":
        console.print(f"  [dim]inline[/dim]  {label}")
        return
    if status in ("built", "assertion_failed"):
        if result.row_count:
            suffix = f" ({result.row_count:,} rows, {result.duration_ms}ms)"
        else:
            suffix = f" ({result.duration_ms}ms)"
        console.print(f"  [green]done[/green]  {label}{suffix}")
        for change in result.schema_changes:
            console.print(f"         [cyan]schema[/cyan]  {escape(change)}")
        _print_python_output([result.output])
        if result.assertions:
            _print_assertions(console.print, result.assertions)
        if result.profile is not None:
            _print_null_warning(console.print, result.profile)
        return
    console.print(f"  [red]fail[/red]  {label}: {escape(str(result.error))}")
    _print_python_output([result.output])


def _blocked_walker(
    model_map: dict[str, SQLModel],
    failed_models: set[str],
) -> Callable[[str], str | None]:
    """Return ``is_blocked(name)``: an ancestor of ``name`` in ``failed_models``, or None.

    Every model's answer is memoised, so a whole run costs O(models + edges)
    however many diamonds the DAG has; the plain recursive walk it replaces
    followed every path, which is exponential in the depth of a layered DAG.

    The memo stays right while ``failed_models`` grows between tiers. A
    model's answer depends only on its strict ancestors, and it is first
    computed while some tier is being checked: every selected ancestor then
    sits in an earlier tier and is final, and an unselected one never changes
    during the run. What can still change is whether the model *itself*
    fails, which is why a dependency is looked up in ``failed_models``
    directly and not only through its memo.

    Iterative, so a long chain of unselected upstreams cannot hit the
    recursion limit.
    """
    memo: dict[str, str | None] = {}

    def is_blocked(name: str) -> str | None:
        if name in memo:
            return memo[name]
        entered: set[str] = set()
        stack = [name]
        while stack:
            current = stack[-1]
            if current in memo:
                stack.pop()
                continue
            model = model_map.get(current)
            deps = model.depends_on if model is not None else []
            if current not in entered:
                entered.add(current)
                pending = [
                    d for d in deps
                    if d not in failed_models and d in model_map
                    and d not in memo and d not in entered  # `entered`: cycle guard
                ]
                if pending:
                    stack.extend(pending)
                    continue
            found: str | None = None
            for dep in deps:
                if dep in failed_models:
                    found = dep
                    break
                if memo.get(dep) is not None:
                    found = memo[dep]
                    break
            memo[current] = found
            stack.pop()
        return memo[name]

    return is_blocked


_PRINTED_LINES_SHOWN = 20


def _print_python_output(chunks: list[str]) -> None:
    """Echo what a Python model printed, indented under its line.

    The run log keeps all of it; the console shows the last few lines, which
    is where the useful part of a long progress log is.
    """
    text = "".join(chunks).rstrip()
    if not text:
        return
    lines = text.splitlines()
    if len(lines) > _PRINTED_LINES_SHOWN:
        console.print(f"         [dim]... {len(lines) - _PRINTED_LINES_SHOWN} more line(s) in the run log[/dim]")
        lines = lines[-_PRINTED_LINES_SHOWN:]
    for line in lines:
        console.print(f"         [dim]|[/dim] {escape(line)}", highlight=False)


def detect_run_anomalies(
    conn: duckdb.DuckDBPyConnection,
    run_profiles: dict[str, object],
    project_dir: Path | None,
) -> None:
    """Compare this run's profiles with history; log and alert on anomalies."""
    if not run_profiles:
        return
    try:
        from havn.config import AnomalyDetectionConfig, load_project
        from havn.engine.anomaly import alert_anomalies, detect_all_anomalies, log_anomalies, without_figures

        cfg = load_project(project_dir) if project_dir and (project_dir / "project.yml").exists() else None
        watch = cfg.quality.anomaly_detection if cfg else AnomalyDetectionConfig()
        if not watch.enabled:
            return
        anomalies = detect_all_anomalies(conn, run_profiles, watch.lookback, watch.threshold)
        if anomalies:
            log_anomalies(conn, anomalies)
            anomalies = without_figures(conn, anomalies, project_dir)
            for a in anomalies:
                console.print(
                    ("         [red]lost values[/red]" if a.metric.startswith("empty(") else "         [yellow]anomaly[/yellow]")
                    + f"  {a.model}: {a.message}"
                    + (f" (z={a.z_score})" if a.z_score is not None else "")
                )
            # Send alerts if configured
            try:
                if cfg:
                    alerts = cfg.alerts.model_copy(update={"channels": watch.notify}) if watch.notify else cfg.alerts
                    alert_anomalies(anomalies, alerts, conn)
            except Exception as alert_err:
                logger.debug("Anomaly alerting skipped: %s", alert_err)
    except Exception as anom_err:
        logger.debug("Anomaly detection skipped: %s", anom_err)


def _run_transform_sequential(
    conn: duckdb.DuckDBPyConnection,
    models: list[SQLModel],
    force: bool,
    project_dir: Path | None = None,
    rewind_config: object | None = None,
    run_id: str | None = None,
    pipeline_run_id: str | None = None,
    all_models: list[SQLModel] | None = None,
    batch_range: BatchRange | None = None,
    query_rewriter: Callable[[str], str] | None = None,
    assertion_alerts: bool = True,
    unit_tests: bool | None = None,
) -> dict[str, str]:
    """Run models sequentially (original behavior + assertions + profiling).

    ``all_models`` is the full project; ``models`` is the subset to execute.
    Upstream hashes are computed over the former so a targeted run does not
    corrupt change detection.

    ``query_rewriter`` is this run's defer rewriter, or None.
    """
    ordered, model_map = _hash_full_dag(models, all_models)
    # Collect profiles for anomaly detection at end of run
    _run_profiles: dict[str, object] = {}

    results: dict[str, str] = {}
    # Track models that errored or had a severity=error assertion failure
    # so we can skip their descendants (matches the contract documented for
    # @severity).
    blocked: set[str] = set()
    # A parent rejected on an earlier run and not part of this selection
    # (`havn transform state:modified+` after editing only the child) still
    # blocks: building the child would read the rejected data.
    selected = {m.full_name for m in models}
    blocked |= blocked_models(conn) - selected

    # Apply project-level deny rules to seed the blocked set. Done here so
    # the same logic runs whether we're sequential or parallel — and so
    # forbidden models never get sent to a worker.
    for full_name, (status, reason) in refused_models(
        conn, ordered, project_dir, unit_tests=unit_tests,
    ).items():
        _print_refused(full_name, status, reason)
        results[full_name] = status
        blocked.add(full_name)
        try:
            log_run(
                conn, "transform", full_name, "error",
                0, 0,
                error=reason,
                pipeline_run_id=pipeline_run_id,
            )
        except Exception:
            pass

    for model in ordered:
        build_one_model(
            conn, model, model_map, results, blocked,
            force=force, project_dir=project_dir, rewind_config=rewind_config,
            run_id=run_id, pipeline_run_id=pipeline_run_id, batch_range=batch_range,
            query_rewriter=query_rewriter, run_profiles=_run_profiles,
            assertion_alerts=assertion_alerts,
        )

    detect_run_anomalies(conn, _run_profiles, project_dir)

    return results


def _run_transform_parallel(
    conn: duckdb.DuckDBPyConnection,
    models: list[SQLModel],
    force: bool,
    max_workers: int,
    db_path: str | None = None,
    project_dir: Path | None = None,
    rewind_config: object | None = None,
    run_id: str | None = None,
    pipeline_run_id: str | None = None,
    db_config: object | None = None,
    all_models: list[SQLModel] | None = None,
    batch_range: BatchRange | None = None,
    query_rewriter: Callable[[str], str] | None = None,
    assertion_alerts: bool = True,
    unit_tests: bool | None = None,
) -> dict[str, str]:
    """Run models in parallel by DAG tiers.

    Models within the same tier are independent and can execute concurrently.
    Each tier must complete before the next one starts.
    Assertion failures in a tier block the next tier.

    ``all_models`` is the full project; ``models`` is the subset to execute.
    Tiers hold only the subset but are ordered by the full DAG, as are hashes.

    ``query_rewriter`` is this run's defer rewriter, or None. Workers are
    threads within this run and receive it as an argument.
    """
    # ``model_map`` covers the whole project: workers re-derive each model's
    # upstream hash from it, so a targeted run must not hand them a map that
    # is missing the upstreams.
    _ordered, model_map = _hash_full_dag(models, all_models)
    # Ordered against the full DAG, so a dependency that runs through an
    # unselected model still separates the two selected ones into tiers.
    tiers = build_dag_tiers(models, all_models)

    # Pre-create every target schema on the main connection BEFORE any
    # parallel worker starts. Without this, two workers in the same tier
    # racing on the same schema both run `CREATE SCHEMA IF NOT EXISTS bronze`
    # and DuckDB raises "Catalog write-write conflict on create with bronze".
    # `IF NOT EXISTS` is not enough — the conflict is on the catalog write
    # itself, not on the existence check.
    schemas_to_create = {m.schema for m in models if m.schema}
    for schema in sorted(schemas_to_create):
        try:
            conn.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        except Exception as e:
            logger.debug("Pre-create schema %s failed: %s", schema, e)
    # Same race on _havn.model_lineage, which _update_state creates lazily:
    # save_model_lineage swallows the conflict, so a model lost its row.
    try:
        from havn.engine.governance.lineage import ensure_lineage_table

        ensure_lineage_table(conn)
    except Exception as e:
        logger.debug("Pre-create _havn.model_lineage failed: %s", e)

    # DuckLake with a local file catalog cannot be attached twice within the
    # same process — parallel workers would all try to attach the same file
    # and collide. Fall back to sequential execution for that case.
    if db_config is not None and getattr(db_config, "backend", None) == "ducklake":
        catalog = getattr(db_config, "catalog", "") or ""
        if not catalog.startswith("postgres:"):
            console.print("[dim]DuckLake file catalog: running transforms sequentially[/dim]")
            return _run_transform_sequential(
                conn, models, force,
                project_dir=project_dir, rewind_config=rewind_config, run_id=run_id,
                pipeline_run_id=pipeline_run_id, all_models=all_models,
                batch_range=batch_range, query_rewriter=query_rewriter,
                assertion_alerts=assertion_alerts, unit_tests=unit_tests,
            )

    # Resolve database path explicitly (only used when db_config is None).
    db_path_str = db_path
    if db_config is None and not db_path_str:
        # Fall back to extracting from connection
        try:
            result = conn.execute("SELECT current_setting('duckdb_database_file')").fetchone()
            db_path_str = result[0] if result and result[0] else None
        except Exception as e:
            logger.debug("Could not extract db path from connection: %s", e)
    if db_config is None and not db_path_str:
        console.print("[yellow]Cannot determine database path, falling back to sequential[/yellow]")
        return _run_transform_sequential(
            conn, models, force,
            project_dir=project_dir, rewind_config=rewind_config, run_id=run_id,
            pipeline_run_id=pipeline_run_id, all_models=all_models,
            batch_range=batch_range, query_rewriter=query_rewriter,
            assertion_alerts=assertion_alerts, unit_tests=unit_tests,
        )

    results: dict[str, str] = {}
    total_tiers = len(tiers)

    # Apply deny rules in the parallel path too. We pre-populate ``results``
    # with denied models so every tier-skip check below treats them as blocking.
    for full_name, (status, reason) in refused_models(
        conn, models, project_dir, unit_tests=unit_tests,
    ).items():
        _print_refused(full_name, status, reason)
        results[full_name] = status
        try:
            log_run(
                conn, "transform", full_name, "error",
                0, 0,
                error=reason,
                pipeline_run_id=pipeline_run_id,
            )
        except Exception:
            pass

    # Track which models have failed so we can block ONLY their actual
    # descendants, not unrelated siblings. Pre-seed with policy denials
    # since those were applied before any tier ran.
    failed_models: set[str] = {
        name for name, status in results.items()
        if status in ("error", "assertion_failed", "policy_denied")
    }
    # Same rule as the sequential path: a rejected parent outside this
    # selection still blocks its children.
    failed_models |= blocked_models(conn) - {m.full_name for m in models}

    is_blocked = _blocked_walker(model_map, failed_models)
    # Profiles of this run's builds, for anomaly detection at the end.
    run_profiles: dict[str, object] = {}

    for tier_idx, tier in enumerate(tiers, 1):
        # Only skip models whose actual upstreams failed.
        new_tier: list[SQLModel] = []
        for model in tier:
            if model.full_name in results:
                continue  # already marked
            blocker = is_blocked(model.full_name)
            if blocker is not None:
                console.print(
                    f"  [dim]skip[/dim]  [bold]{model.full_name}[/bold] "
                    f"(upstream failure: {blocker})"
                )
                results[model.full_name] = "skipped_upstream_blocked"
                failed_models.add(model.full_name)
                try:
                    log_run(
                        conn, "transform", model.full_name, "skipped",
                        0, 0,
                        error=f"upstream blocked: {blocker}",
                        pipeline_run_id=pipeline_run_id,
                    )
                except Exception:
                    pass
                continue
            new_tier.append(model)
        tier = new_tier
        if not tier:
            continue

        # Filter denied models out of the tier before any work or
        # parallel dispatch.
        tier = [m for m in tier if m.full_name not in results]
        if not tier:
            continue

        if len(tier) > 1:
            console.print(f"  [dim]tier {tier_idx}/{total_tiers}[/dim] ({len(tier)} models in parallel)")

        if len(tier) == 1:
            # Single model: run in the main connection, exactly as the
            # sequential runner does (source freshness, assertions, profile,
            # snapshot capture). ``failed_models`` is this run's blocked set.
            build_one_model(
                conn, tier[0], model_map, results, failed_models,
                force=force, project_dir=project_dir, rewind_config=rewind_config,
                run_id=run_id, pipeline_run_id=pipeline_run_id, batch_range=batch_range,
                query_rewriter=query_rewriter, run_profiles=run_profiles,
                assertion_alerts=assertion_alerts,
            )
            continue

        # @source_freshness is checked on the main connection before the
        # tier is dispatched, with the same gate as the sequential runner;
        # workers never saw it, so a stale source used to build anyway.
        dispatch: list[SQLModel] = []
        for model in tier:
            if model.source_freshness and model.materialized != "ephemeral" and (
                force or _parent_built(model, results) or _needs_build(conn, model)
            ):
                if _source_freshness_gate(
                    conn, model, results, failed_models, pipeline_run_id
                ) is not None:
                    console.print(f"  [yellow]skip[/yellow]  [bold]{model.full_name}[/bold]: source stale")
                    continue
            dispatch.append(model)
        tier = dispatch
        if not tier:
            continue

        # Multiple models — run in parallel with separate connections
        # Collect ALL results from all futures before reporting
        tier_results: list[tuple[str, ModelResult]] = []
        with ThreadPoolExecutor(max_workers=min(max_workers, len(tier))) as executor:
            futures = {
                executor.submit(
                    _execute_single_model,
                    db_path_str, model, force, model_map,
                    db_config, project_dir, pipeline_run_id,
                    batch_range, query_rewriter,
                    upstream_built=_parent_built(model, results),
                    cancel=stop_asked(),
                ): model
                for model in tier
            }
            for future in as_completed(futures):
                tier_results.append(future.result())

        # Report all results from this tier
        for model_name, model_result in tier_results:
            _report_worker_result(model_map.get(model_name), model_name, model_result)

            results[model_name] = model_result.status
            if model_result.status in ("error", "assertion_failed", "cancelled"):
                failed_models.add(model_name)
            if model_result.status == "assertion_failed" and assertion_alerts:
                send_assertion_alert(project_dir, model_name, model_result.assertions, conn)
            if model_result.status == "built" and model_result.profile is not None:
                run_profiles[model_name] = model_result.profile

            # Capture snapshot for Pipeline Rewind (parallel tier)
            if project_dir and run_id and model_result.status == "built":
                try:
                    from havn.engine.snapshots import RewindConfig as _RC, capture_snapshot as _cs
                    _rw = None
                    if rewind_config is not None:
                        _rw = _RC(
                            enabled=getattr(rewind_config, "enabled", True),
                            retention=getattr(rewind_config, "retention", "7d"),
                            max_storage=getattr(rewind_config, "max_storage", None),
                            dedup=getattr(rewind_config, "dedup", True),
                            exclude=getattr(rewind_config, "exclude", []),
                        )
                    _cs(project_dir, conn, model_name, run_id,
                        model_result.row_count, _rw)
                except Exception as snap_err:
                    logger.warning("Snapshot capture failed for %s: %s", model_name, snap_err)

    detect_run_anomalies(conn, run_profiles, project_dir)

    return results

"""Orchestration jobs engine: discover, resolve, execute YAML-defined jobs."""

from __future__ import annotations

from havn.textio import read_project_text

import datetime
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from graphlib import TopologicalSorter
from pathlib import Path

import yaml

logger = logging.getLogger("havn.orchestration")


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class Job:
    name: str
    target: str                          # legacy single-target (= targets[0])
    resolve: str = "upstream"            # "upstream" or "none"
    cron: str = ""                       # legacy single-schedule (= schedules[0])
    enabled: bool = True
    notify: list[str] = field(default_factory=list)
    retry: int = 0
    retry_delay: int = 10                # seconds
    timeout_minutes: int = 60
    description: str = ""
    file_path: Path = field(default_factory=lambda: Path())
    targets: list[str] = field(default_factory=list)      # preferred multi-target
    schedules: list[str] = field(default_factory=list)    # preferred multi-schedule
    tags: list[str] = field(default_factory=list)
    # Selectors subtracted from `targets`, e.g. targets: ["gold.*"] with
    # exclude: ["tag:expensive"].
    exclude: list[str] = field(default_factory=list)
    # Rebuild every model in the plan, changed or not (as `--force`). The
    # default: a job's models may read sources change detection cannot see
    # (read_csv, external tables), and jobs always rebuilt everything. Set
    # `full_refresh: false` to skip unchanged models.
    full_refresh: bool = True
    # Scheduler settings, as written in the job file (None = the project's
    # `scheduler:` default). Validated by engine.scheduler.check_schedules.
    overlap: object = None    # "skip" | "queue"
    catchup: object = None    # bool
    timezone: object = None   # IANA name, or "local"
    # What havn does once the job has ended, whatever its outcome, as
    # "<kind>:<id>". The kinds are the keys of AFTER_JOB.
    after: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        # Mirror target <-> targets for backward compatibility
        if not self.targets and self.target:
            self.targets = [self.target]
        if self.targets and not self.target:
            self.target = self.targets[0]
        # Mirror cron <-> schedules
        if not self.schedules and self.cron:
            self.schedules = [self.cron]
        if self.schedules and not self.cron:
            self.cron = self.schedules[0]


@dataclass
class ExecutionStep:
    step: int
    type: str          # "ingest", "transform", "export"
    target: str        # e.g. "ingest/orders.py" or "bronze.raw_orders"
    estimated_duration_ms: int = 0


@dataclass
class ExecutionPlan:
    steps: list[ExecutionStep] = field(default_factory=list)
    total_estimated_ms: int = 0


@dataclass
class JobResult:
    job_name: str
    status: str = "running"              # running/success/failure/timeout/cancelled
    steps_total: int = 0
    steps_completed: int = 0
    steps_failed: int = 0
    steps_skipped: int = 0
    duration_ms: int = 0
    step_details: list[dict] = field(default_factory=list)
    error: str | None = None
    run_id: str | None = None


# ---------------------------------------------------------------------------
# Table creation & maintenance
# ---------------------------------------------------------------------------


def ensure_job_runs_table(conn) -> None:
    """Kept for compatibility; the table is defined in :mod:`havn.engine.migrations`."""
    from havn.engine.database import ensure_meta_table

    ensure_meta_table(conn)


def mark_stale_runs_failed(conn) -> int:
    """Mark any lingering 'running' rows as failed.

    Called once at server startup to clean up jobs that were mid-execution when
    the process crashed. Only rows with `started_at` older than 1 hour are
    touched — this protects against racing with a CLI invocation that happens
    to run in parallel with the server.

    Returns the number of rows updated.
    """
    ensure_job_runs_table(conn)
    try:
        cursor = conn.execute(
            "UPDATE _havn.job_runs SET status = 'failure', "
            "error = 'Server restarted while job was running', "
            "finished_at = current_timestamp "
            "WHERE status = 'running' "
            "AND started_at < (current_timestamp - INTERVAL '1 hour')"
        )
        # DuckDB returns affected rows via rowcount on the cursor object
        count = getattr(cursor, "rowcount", 0) or 0
        if count > 0:
            logger.info("Marked %d stale job_runs row(s) as failed", count)
        return int(count)
    except Exception as e:
        logger.debug("mark_stale_runs_failed failed: %s", e)
        return 0


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def discover_jobs(
    project_dir: Path, problems: list[tuple[Path, str]] | None = None,
) -> list[Job]:
    """Glob orchestration/*.yml, parse each, return list of Job objects.

    A file that cannot become a job is left out. Without ``problems`` that is
    logged as a warning; with it, ``(file, reason)`` is appended instead, so a
    caller can show the user which file was skipped and why.

    Accepts either ``target: <str>`` (legacy single-target) or ``targets:
    [<str>, ...]`` (preferred multi-target). If both are present, ``targets``
    wins and ``target`` is set to the first element. ``exclude: [<str>, ...]``
    takes the same selector grammar and is subtracted from the selection.
    """
    orch_dir = project_dir / "orchestration"
    if not orch_dir.exists():
        return []
    jobs: list[Job] = []

    def _skip(yml_file: Path, reason: str) -> None:
        if problems is None:
            logger.warning("Skipping %s: %s", yml_file.name, reason)
        else:
            problems.append((yml_file, reason))

    for yml_file in sorted(orch_dir.glob("*.yml")):
        try:
            data = yaml.safe_load(read_project_text(yml_file))
            if not isinstance(data, dict):
                _skip(yml_file, "not a mapping of job settings")
                continue
            # Accept either `targets` (list) or `target` (single)
            raw_targets = data.get("targets")
            targets: list[str] = []
            if isinstance(raw_targets, list) and raw_targets:
                targets = [str(t) for t in raw_targets if t]
            elif "target" in data and data["target"]:
                targets = [str(data["target"])]
            if not targets:
                _skip(yml_file, "no target/targets defined")
                continue
            # Accept either `schedules` (list) or `cron` (single, legacy)
            raw_schedules = data.get("schedules")
            schedules: list[str] = []
            if isinstance(raw_schedules, list):
                schedules = [str(s).strip() for s in raw_schedules if s]
            elif data.get("cron"):
                schedules = [str(data["cron"]).strip()]
            # Validate each schedule — accept cron OR interval syntax.
            # Drop invalid entries individually so the rest of the job still
            # loads and the user can fix them in place.
            valid_schedules: list[str] = []
            for sched in schedules:
                if not sched:
                    continue
                if not is_valid_schedule(sched):
                    logger.warning(
                        "Invalid schedule in %s: %s (skipping)",
                        yml_file.name,
                        sched,
                    )
                    continue
                valid_schedules.append(sched)
            tags = data.get("tags", []) or []
            if not isinstance(tags, list):
                tags = [str(tags)]
            raw_exclude = data.get("exclude", []) or []
            if not isinstance(raw_exclude, list):
                raw_exclude = [raw_exclude]
            jobs.append(Job(
                name=data.get("name", yml_file.stem),
                target=targets[0],
                targets=targets,
                resolve=data.get("resolve", "upstream"),
                cron=valid_schedules[0] if valid_schedules else "",
                schedules=valid_schedules,
                tags=[str(t) for t in tags if t],
                exclude=[str(x) for x in raw_exclude if x],
                enabled=data.get("enabled", True),
                notify=data.get("notify", []) or [],
                retry=int(data.get("retry", 0) or 0),
                retry_delay=int(data.get("retry_delay", 10) or 10),
                timeout_minutes=int(data.get("timeout_minutes", 60) or 60),
                description=data.get("description", "") or "",
                file_path=yml_file,
                full_refresh=_as_bool(data.get("full_refresh", True)),
                overlap=data.get("overlap"),
                catchup=data.get("catchup"),
                timezone=data.get("timezone"),
                after=[str(x) for x in data.get("after") or [] if x] if isinstance(data.get("after"), list) else [],
            ))
        except yaml.YAMLError as e:
            mark = getattr(e, "problem_mark", None)
            where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
            problem = getattr(e, "problem", None) or str(e).splitlines()[0]
            _skip(yml_file, f"not valid YAML{where}: {problem}")
        except Exception as e:
            _skip(yml_file, f"cannot be parsed: {e}")
    return jobs


def _as_bool(value) -> bool:
    """YAML booleans, tolerating quoted "false"/"no"/"0"."""
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "no", "off", "0", "")
    return bool(value)


def match_job(jobs: list[Job], name: str) -> Job | None:
    """The job whose filename stem or ``name`` field is ``name``."""
    for job in jobs:
        if job.file_path.stem == name or job.name == name:
            return job
    return None


def _find_job(project_dir: Path, name: str) -> Job | None:
    """Find a job by name (slug match on filename or name field)."""
    return match_job(discover_jobs(project_dir), name)


# ---------------------------------------------------------------------------
# Plan resolution
# ---------------------------------------------------------------------------


def _collect_upstream(target_name: str, model_map: dict, visited: set) -> None:
    """Recursively collect all upstream model names.

    Thin wrapper over :func:`havn.engine.selectors.ancestors`, kept because
    the export-script scan below wants to accumulate into a shared set.
    """
    from havn.engine.selectors import ancestors

    if target_name not in model_map:
        return
    visited |= ancestors(target_name, list(model_map.values()))


def _validate_script_target(project_dir: Path, target: str) -> None:
    """Reject script targets that escape the project directory.

    Raises ValueError if the target resolves outside project_dir.
    """
    if ".." in target.split("/") or ".." in target.split("\\"):
        raise ValueError(f"Invalid target (contains '..'): {target}")
    try:
        resolved = (project_dir / target).resolve()
        project_resolved = project_dir.resolve()
        if not str(resolved).startswith(str(project_resolved)):
            raise ValueError(f"Target escapes project directory: {target}")
    except (OSError, RuntimeError) as e:
        raise ValueError(f"Invalid target path {target}: {e}") from e


def _collect_downstream(
    target_name: str, model_map: dict, visited: set
) -> None:
    """Collect all downstream model names for a given target.

    Thin wrapper over :func:`havn.engine.selectors.descendants` so the tree
    has exactly one downstream-closure implementation.
    """
    from havn.engine.selectors import descendants

    visited |= descendants(target_name, list(model_map.values()))


def _parse_selector(target: str) -> tuple[bool, bool, str]:
    """Parse a dbt-style selector into (include_upstream, include_downstream, bare_target).

    ``+foo`` -> (True, False, "foo")
    ``foo+`` -> (False, True, "foo")
    ``+foo+`` -> (True, True, "foo")
    ``foo`` -> (False, False, "foo")

    The legacy ``+downstream:`` prefix is still accepted for back-compat.
    Delegates to :func:`havn.engine.selectors.strip_graph_operators`, which
    also understands the ``n+`` depth and ``@`` forms.
    """
    from havn.engine.selectors import strip_graph_operators

    return strip_graph_operators(target)


def resolve_execution_plan(
    targets: str | list[str],
    dag: list,
    project_dir: Path,
    conn=None,
    resolve: str = "upstream",
    exclude: list[str] | None = None,
) -> ExecutionPlan:
    """Build an ordered execution plan for one or more targets.

    Accepts either a single target string (legacy) or a list of targets. All
    targets are unioned into a single plan with steps in dependency order.

    Each target string is a **dbt-style selector**:

    - ``schema.name`` — just this model, no upstream, no downstream
    - ``+schema.name`` — this model plus every upstream dependency
    - ``schema.name+`` — this model plus every downstream consumer
    - ``+schema.name+`` — upstream + this + downstream
    - ``schema.*`` / ``gold.fct_*`` / ``*.customers`` -- fnmatch wildcards
    - ``2+x`` / ``x+2`` -- bounded to N hops
    - ``@x`` -- x, its descendants, and every ancestor of those
    - ``tag:daily``, ``path:transform/gold/``,
      ``config.materialized:incremental``, ``state:modified`` -- selector
      methods; comma means intersection
    - ``ingest/script.py`` — run that ingest script
    - ``export/script.py`` — run that export script (and its referenced models
      when the selector includes ``+`` prefix)
    - ``ingest/script.py+`` — run ingest, then all models that eventually
      depend on tables it creates (handy for a fresh-data refresh)

    Model selection is delegated to :func:`havn.engine.selectors.select_models`;
    only the script-scheduling half lives here.

    Args:
        targets: One or more targets.
        dag: List of SQLModels from build_dag().
        project_dir: Project root.
        conn: Optional DB connection (used for duration estimates and by
            ``state:`` selectors).
        resolve: Legacy knob. When "upstream" (the old default), bare targets
            without ``+`` markers are treated as ``+target`` for backward
            compatibility with jobs saved before selectors existed. When set
            to "none", bare targets run literally with no expansion. New jobs
            should rely on the selector syntax and leave this at the default.
        exclude: Selectors whose matches are removed from the model selection.
    """
    if isinstance(targets, str):
        targets = [targets]
    # Deduplicate while preserving order
    seen: set[str] = set()
    targets = [t for t in targets if not (t in seen or seen.add(t))]

    model_map = {m.full_name: m for m in dag}
    needed_models: set[str] = set()
    explicit_ingest_scripts: list[str] = []
    explicit_export_scripts: list[str] = []
    model_selectors: list[str] = []

    for target in targets:
        up, down, inner = _parse_selector(target)
        # If no explicit selector markers, honour the legacy resolve mode
        # so existing jobs keep working
        if not up and not down and resolve == "upstream":
            up = True

        is_ingest_target = inner.startswith("ingest/")
        is_export_target = inner.startswith("export/")

        if is_ingest_target or is_export_target:
            _validate_script_target(project_dir, inner)

        if is_ingest_target:
            if inner not in explicit_ingest_scripts:
                explicit_ingest_scripts.append(inner)
            # +ingest/x.py doesn't make sense (no upstream); we silently
            # ignore the + prefix. ingest/x.py+ pulls in every model that
            # depends on tables this script creates.
            if down:
                # Scan the script source to discover landing tables it creates
                script_path = project_dir / inner
                try:
                    src = read_project_text(script_path) if script_path.exists() else ""
                except Exception:
                    src = ""
                # For each model whose depends_on matches something in the
                # ingest script's source, treat it as downstream origin
                for m_name, m in model_map.items():
                    for dep in m.depends_on or []:
                        if dep not in model_map and (dep in src or dep.split(".")[-1] in src):
                            needed_models.add(m_name)
                            downstream: set[str] = set()
                            _collect_downstream(m_name, model_map, downstream)
                            needed_models.update(downstream)
                            break
            continue

        if is_export_target:
            if inner not in explicit_export_scripts:
                explicit_export_scripts.append(inner)
            # +export/x.py pulls in the models it references + their upstream
            if up:
                script_path = project_dir / inner
                try:
                    src = read_project_text(script_path) if script_path.exists() else ""
                except Exception:
                    src = ""
                for m_name in model_map:
                    if m_name in src:
                        _collect_upstream(m_name, model_map, needed_models)
            # export+ doesn't make sense (exports are terminal); ignore down
            continue

        # Everything else is a model selector; the full grammar lives in
        # havn.engine.selectors so jobs, the CLI and the API share it.
        model_selectors.append(target)

    if model_selectors:
        from havn.engine.selectors import select_models

        selection = select_models(
            model_selectors,
            dag,
            conn=conn,
            project_dir=project_dir,
            resolve=resolve,
            exclude=exclude,
        )
        needed_models.update(selection.selected)
        for warning in selection.warnings:
            logger.warning("%s", warning)

    # Find ingest scripts that feed the selected models. Previously this only
    # considered ``landing.*`` deps, which silently dropped ingest steps for
    # projects using any other source schema (``raw.``, ``source.``, etc.).
    # Now we treat ANY dep not in the model_map as an external/source table
    # candidate and match it against ingest script sources.
    ingest_scripts: list[str] = list(explicit_ingest_scripts)
    external_deps: set[str] = set()
    if resolve != "none":
        for name in needed_models:
            if name in model_map:
                for dep in model_map[name].depends_on or []:
                    if dep not in model_map:
                        external_deps.add(dep)
        ingest_dir = project_dir / "ingest"
        if ingest_dir.exists() and external_deps:
            ingest_files = list(ingest_dir.glob("*.py")) + list(ingest_dir.glob("*.dpnb"))
            for script in sorted(ingest_files, key=lambda p: p.name):
                if script.name.startswith("_"):
                    continue
                try:
                    src = read_project_text(script)
                    for dep in external_deps:
                        # Match on the fully-qualified name first, then fall
                        # back to the bare table name so scripts that build
                        # the table via ``CREATE TABLE raw.orders AS`` or
                        # via a pandas ``to_sql('orders', schema='raw')``
                        # both get picked up.
                        if dep in src or dep.split(".")[-1] in src:
                            rel = f"ingest/{script.name}"
                            if rel not in ingest_scripts:
                                ingest_scripts.append(rel)
                            break
                except Exception:
                    pass

    # Topological sort the needed models
    sorter: TopologicalSorter[str] = TopologicalSorter()
    for name in needed_models:
        if name in model_map:
            known_deps = [
                d for d in (model_map[name].depends_on or []) if d in needed_models
            ]
            sorter.add(name, *known_deps)
    sorted_models = [
        n for n in sorter.static_order() if n in needed_models and n in model_map
    ]

    # Duration estimates from run_log
    estimates: dict[str, int] = {}
    if conn is not None:
        try:
            rows = conn.execute(
                "SELECT target, AVG(duration_ms)::INTEGER FROM _havn.run_log "
                "WHERE status = 'success' GROUP BY target"
            ).fetchall()
            estimates = {
                r[0]: r[1]
                for r in rows
                if r[0] is not None and r[1] is not None
            }
        except Exception:
            pass

    # Build ordered step list
    steps: list[ExecutionStep] = []
    step_num = 1
    for script in ingest_scripts:
        steps.append(
            ExecutionStep(
                step=step_num,
                type="ingest",
                target=script,
                estimated_duration_ms=estimates.get(script, 0),
            )
        )
        step_num += 1
    for model_name in sorted_models:
        steps.append(
            ExecutionStep(
                step=step_num,
                type="transform",
                target=model_name,
                estimated_duration_ms=estimates.get(model_name, 0),
            )
        )
        step_num += 1
    for export_script in explicit_export_scripts:
        steps.append(
            ExecutionStep(
                step=step_num,
                type="export",
                target=export_script,
                estimated_duration_ms=estimates.get(export_script, 0),
            )
        )
        step_num += 1

    total_est = sum(s.estimated_duration_ms for s in steps)
    return ExecutionPlan(steps=steps, total_estimated_ms=total_est)


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


# Module-level cancel flags for running jobs
_cancel_flags: dict[str, bool] = {}


def _interruptible_sleep(seconds: float, run_id: str, start: float, timeout_ms: int) -> str:
    """Sleep in small increments, returning early on cancel or timeout.

    Returns:
        "cancelled" if the cancel flag fires,
        "timeout" if the job timeout is reached,
        "ok" if the sleep completed normally.
    """
    end = time.perf_counter() + seconds
    while True:
        if _cancel_flags.get(run_id, False):
            return "cancelled"
        if int((time.perf_counter() - start) * 1000) > timeout_ms:
            return "timeout"
        remaining = end - time.perf_counter()
        if remaining <= 0:
            return "ok"
        time.sleep(min(0.5, remaining))


# build_one_model statuses as job step statuses. Skipped steps do not fail
# the job; a model blocked by a failed upstream is skipped, as it is when
# an earlier step errors.
_JOB_STEP_STATUS = {
    "built": "success",
    "inlined": "success",
    "skipped": "skipped",
    "skipped_upstream_blocked": "skipped",
    "source_stale": "skipped",
    "error": "error",
    "assertion_failed": "error",
    "policy_denied": "error",
}


def execute_job(
    job: Job,
    plan: ExecutionPlan,
    conn,
    project_dir: Path,
    trigger: str = "manual",
    emit: Callable | None = None,
    force: bool = False,
    run_as=None,
) -> JobResult:
    """Execute a job's plan step by step, logging to _havn.job_runs.

    ``run_as`` is the user who started the job from the UI or API: its
    script steps run governed for them if masking or row policies apply
    (see ``runner.run_script``). Scheduled runs pass None and run as the
    system.

    Transform steps are built by ``build_one_model``, as ``havn transform``
    builds them: every model is rebuilt when ``force`` or the job's
    ``full_refresh`` (the default) is set, otherwise an unchanged model is
    skipped unless a parent was rebuilt earlier in the job; assertions run and a failed error
    assertion blocks everything downstream, and tables are profiled for
    anomaly detection. Jobs used to call ``execute_model`` directly, so a
    scheduled job rebuilt every model and never ran a single ``@assert``.
    """
    from havn.engine.database import log_run
    from havn.engine.runner import run_script
    from havn.engine.transform.discovery import (
        _compute_upstream_hash,
        blocked_models,
        build_dag,
        discover_all_models,
    )
    from havn.engine.transform.orchestration import (
        _evaluate_deny_rules,
        build_one_model,
        console,
        detect_run_anomalies,
    )

    def _print_failure(target: str, error: str) -> None:
        # Scripts and models that fail while running print their own "fail"
        # line; these are the failures that never got to run.
        from rich.markup import escape

        console.print(f"  [red]fail[/red]  [bold]{escape(target)}[/bold]: {escape(error)}")

    ensure_job_runs_table(conn)
    force = force or job.full_refresh

    # Insert initial run row
    run_id = conn.execute("SELECT gen_random_uuid()::VARCHAR").fetchone()[0]
    try:
        rel_path = job.file_path.relative_to(project_dir).as_posix()
    except (ValueError, AttributeError):
        rel_path = str(job.file_path)
    conn.execute(
        "INSERT INTO _havn.job_runs (id, job_name, job_file, target, status, steps_total, trigger) "
        "VALUES (?, ?, ?, ?, 'running', ?, ?)",
        [run_id, job.name, rel_path, job.target, len(plan.steps), trigger],
    )

    result = JobResult(job_name=job.name, steps_total=len(plan.steps), run_id=run_id)
    _cancel_flags[run_id] = False
    start = time.perf_counter()
    timeout_ms = job.timeout_minutes * 60 * 1000
    failed_targets: set[str] = set()

    def _remaining_s() -> float:
        # A script step gets what is left of the job budget as its own
        # timeout; the job timeout used to be checked only between steps,
        # so one hung script ran for run_script's 2-hour default.
        return max(1.0, (timeout_ms - (time.perf_counter() - start) * 1000) / 1000)

    def _emit(event_type: str, data: dict) -> None:
        if emit is not None:
            try:
                emit(event_type, data)
            except Exception:
                pass

    _emit("start", {
        "operation": "job",
        "label": f"Job: {job.name}",
        "total": len(plan.steps),
        "pipeline_run_id": run_id,
    })

    # Run span, per-step spans and the end-of-run perf checks (regressions,
    # retention). Entered by hand so the long body below keeps its shape;
    # closed in the finally with whatever exception is in flight.
    import contextlib
    import sys

    from havn.engine.instrumentation import instrument_run, instrument_step

    instr = contextlib.ExitStack()
    instr.enter_context(instrument_run(
        conn, project_dir=project_dir, pipeline_run_id=run_id, kind="job", name=job.name,
        attributes={"havn.job.trigger": trigger, "havn.job.steps": len(plan.steps)},
    ))

    try:
        # Build model map for transform steps
        models = discover_all_models(project_dir)
        dag_sorted = build_dag(models)
        model_map = {m.full_name: m for m in dag_sorted}
        # Compute upstream hashes
        for m in dag_sorted:
            m.upstream_hash = _compute_upstream_hash(m, model_map)

        # Transform bookkeeping shared across steps, as in a transform run:
        # statuses so far, models whose descendants must not build, and the
        # profiles anomaly detection compares at the end.
        transform_targets = [s.target for s in plan.steps if s.type == "transform"]
        model_results: dict[str, str] = {}
        blocked: set[str] = blocked_models(conn) - set(transform_targets)
        run_profiles: dict[str, object] = {}
        for full_name, reason in _evaluate_deny_rules(
            [model_map[t] for t in transform_targets if t in model_map], project_dir,
        ).items():
            model_results[full_name] = "policy_denied"
            blocked.add(full_name)
            log_run(conn, "transform", full_name, "error", error=f"policy_denied: {reason}",
                    pipeline_run_id=run_id)

        def _build(model) -> dict:
            outcome = build_one_model(
                conn, model, model_map, model_results, blocked,
                force=force, project_dir=project_dir, pipeline_run_id=run_id,
                run_profiles=run_profiles,
            )
            status = _JOB_STEP_STATUS.get(outcome.status, "error")
            if outcome.status == "policy_denied":
                outcome.error = "Denied by a project policy"
            out = {
                "status": status,
                "duration_ms": outcome.duration_ms,
                "rows_affected": outcome.row_count,
            }
            if outcome.error:
                out["error"] = outcome.error
            if status == "success" and outcome.status == "built":
                out["log_output"] = (
                    f"Built {model.full_name} — {outcome.row_count:,} rows ({outcome.duration_ms}ms)"
                )
            elif status == "skipped" and not outcome.error:
                out["log_output"] = f"Unchanged: {model.full_name}"
            else:
                out["log_output"] = outcome.error or outcome.status
            return out

        for step in plan.steps:
            # Check cancellation
            if _cancel_flags.get(run_id, False):
                result.status = "cancelled"
                break

            # Check timeout
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            if elapsed_ms > timeout_ms:
                result.status = "timeout"
                result.error = f"Job exceeded timeout of {job.timeout_minutes} minutes"
                break

            # Skip if upstream failed (for transform steps)
            if step.type == "transform" and step.target in model_map:
                model = model_map[step.target]
                upstream_failed = any(d in failed_targets for d in model.depends_on)
                if upstream_failed:
                    result.step_details.append({
                        "step": step.step,
                        "type": step.type,
                        "target": step.target,
                        "status": "skipped",
                        "duration_ms": 0,
                        "rows_affected": 0,
                        "error": "Upstream dependency failed",
                        "log_output": "Skipped: upstream dependency failed",
                    })
                    result.steps_skipped += 1
                    failed_targets.add(step.target)  # propagate to further downstream
                    continue

            step_start = time.perf_counter()
            step_result: dict = {"step": step.step, "type": step.type, "target": step.target}
            step_span = instrument_step(run_id, step.target, step.type, {"havn.step.number": step.step})
            step_outcome = step_span.__enter__()

            # Capture previous row count for delta display
            prev_rows = None
            if step.type == "transform" and step.target in model_map:
                try:
                    pr = conn.execute(
                        "SELECT row_count FROM _havn.model_state WHERE model_path = ?",
                        [step.target],
                    ).fetchone()
                    if pr and pr[0] is not None:
                        prev_rows = pr[0]
                except Exception:
                    pass

            _emit("model_start", {
                "name": step.target,
                "action": step.type,
                "num": step.step,
            })

            try:
                if step.type in ("ingest", "export"):
                    script_path = project_dir / step.target
                    r = run_script(
                        conn,
                        script_path,
                        step.type,
                        timeout=_remaining_s(),
                        use_circuit_breaker=False,
                        pipeline_run_id=run_id,
                        run_as=run_as,
                    )
                    if r.get("orphaned"):
                        step_result["orphaned"] = True
                    if r.get("timeout_reason") == "timeout":
                        step_result["budget_exhausted"] = True
                    step_result["status"] = r.get("status", "error")
                    step_result["duration_ms"] = r.get("duration_ms", 0)
                    step_result["rows_affected"] = r.get("rows_affected", 0)
                    step_result["log_output"] = r.get("log_output", "")
                    if r.get("error"):
                        step_result["error"] = r["error"]
                elif step.type == "transform":
                    model = model_map.get(step.target)
                    if model is None:
                        step_result["status"] = "error"
                        step_result["error"] = f"Model not found: {step.target}"
                        _print_failure(step.target, step_result["error"])
                        step_result["log_output"] = f"Model not found: {step.target}"
                        step_result["duration_ms"] = int((time.perf_counter() - step_start) * 1000)
                        log_run(
                            conn, "transform", step.target, "error",
                            error=step_result["error"], pipeline_run_id=run_id,
                        )
                    else:
                        step_result.update(_build(model))
                        if prev_rows is not None and step_result["status"] == "success":
                            step_result["previous_row_count"] = prev_rows
            except Exception as e:
                step_result["status"] = "error"
                step_result["error"] = str(e)
                step_result["log_output"] = str(e)
                _print_failure(step.target, str(e))
                step_result["duration_ms"] = int((time.perf_counter() - step_start) * 1000)
                if step.type == "transform":
                    try:
                        log_run(
                            conn, "transform", step.target, "error",
                            error=str(e), pipeline_run_id=run_id,
                        )
                    except Exception:
                        pass

            # Handle retries for failed steps. A model that built but failed
            # an assertion (or was denied by policy) is not retried: the
            # same inputs give the same result.
            retryable = step.type != "transform" or model_results.get(step.target) == "error"
            # A script still running after its timeout holds the connection:
            # retrying (or any later step) would race it.
            if step_result.get("orphaned"):
                retryable = False
            if step_result.get("status") == "error" and job.retry > 0 and retryable:
                for _attempt in range(job.retry):
                    sleep_outcome = _interruptible_sleep(
                        job.retry_delay, run_id, start, timeout_ms
                    )
                    if sleep_outcome != "ok":
                        # Cancellation or timeout during retry wait — stop retrying
                        break
                    try:
                        if step.type in ("ingest", "export"):
                            r = run_script(
                                conn,
                                project_dir / step.target,
                                step.type,
                                timeout=_remaining_s(),
                                use_circuit_breaker=False,
                                pipeline_run_id=run_id,
                                run_as=run_as,
                            )
                            if r.get("orphaned"):
                                step_result["orphaned"] = True
                                break
                            if r.get("timeout_reason") == "timeout":
                                step_result["budget_exhausted"] = True
                                break
                            if r.get("status") == "success":
                                step_result["status"] = "success"
                                step_result["duration_ms"] = r.get("duration_ms", 0)
                                step_result["rows_affected"] = r.get("rows_affected", 0)
                                step_result["log_output"] = r.get("log_output", "")
                                step_result.pop("error", None)
                                break
                        elif step.type == "transform" and step.target in model_map:
                            # A retry is a fresh attempt: forget the failure
                            # so build_one_model does not report it again.
                            model_results.pop(step.target, None)
                            blocked.discard(step.target)
                            retried = _build(model_map[step.target])
                            if retried["status"] == "success":
                                step_result.pop("error", None)
                                step_result.update(retried)
                                break
                    except Exception:
                        pass

            result.step_details.append(step_result)
            if step_result.get("status") == "error":
                step_outcome["error"] = str(step_result.get("error") or "step failed")
            step_outcome["attributes"] = {
                "havn.step.status": step_result.get("status"),
                "havn.step.rows": step_result.get("rows_affected"),
            }
            step_span.__exit__(None, None, None)

            _emit("model_end", {
                "name": step.target,
                "action": step.type,
                "status": step_result.get("status", "error"),
                "duration_ms": step_result.get("duration_ms", 0),
                "row_count": step_result.get("rows_affected", 0),
                "error": step_result.get("error"),
                "num": step.step,
            })

            if step_result.get("orphaned"):
                # The orphaned script still uses `conn`; write the job's own
                # bookkeeping through a cursor (a separate connection to the
                # same database) so it does not race it.
                conn = conn.cursor()

            status = step_result.get("status")
            if status == "success":
                result.steps_completed += 1
            elif status == "error":
                result.steps_failed += 1
                failed_targets.add(step.target)
            elif status == "skipped":
                result.steps_skipped += 1
            else:
                # Unknown status — treat as a failure so totals stay consistent
                result.steps_failed += 1
                failed_targets.add(step.target)

            # Update progress in DB
            try:
                conn.execute(
                    "UPDATE _havn.job_runs SET steps_completed = ?, steps_failed = ?, "
                    "steps_skipped = ?, step_details = ? WHERE id = ?",
                    [
                        result.steps_completed,
                        result.steps_failed,
                        result.steps_skipped,
                        json.dumps(result.step_details),
                        run_id,
                    ],
                )
            except Exception as e:
                logger.debug("Progress update failed: %s", e)

            # Out of budget, or a script that cannot be stopped still owns
            # the connection: no later step may start.
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            if step_result.get("status") == "error" and (
                step_result.get("orphaned")
                or step_result.get("budget_exhausted")
                or elapsed_ms > timeout_ms
            ):
                result.status = "timeout"
                result.error = f"Job exceeded timeout of {job.timeout_minutes} minutes"
                if step_result.get("orphaned"):
                    result.error = (
                        f"{step.target} timed out and is still running; "
                        "the remaining steps were not started"
                    )
                break

        detect_run_anomalies(conn, run_profiles, project_dir)

        # Final status
        if result.status == "running":
            result.status = "failure" if result.steps_failed > 0 else "success"
        run_after_job(job, result, conn, project_dir)
        result.duration_ms = int((time.perf_counter() - start) * 1000)

        # Update final run row.
        # WHERE clause ensures we don't overwrite a row that was cancelled out-of-band
        # by cancel_job_run_endpoint between the cancel flag set and this write.
        try:
            conn.execute(
                "UPDATE _havn.job_runs SET status = ?, finished_at = current_timestamp, "
                "duration_ms = ?, error = ?, step_details = ?, "
                "steps_completed = ?, steps_failed = ?, steps_skipped = ? "
                "WHERE id = ? AND status != 'cancelled'",
                [
                    result.status,
                    result.duration_ms,
                    result.error,
                    json.dumps(result.step_details),
                    result.steps_completed,
                    result.steps_failed,
                    result.steps_skipped,
                    run_id,
                ],
            )
        except Exception as e:
            logger.debug("Final run update failed: %s", e)

        _alert_job_result(job, result, conn, project_dir)

        _emit("complete", {
            "stream": f"job:{job.name}",
            "status": result.status,
            "duration_seconds": round(result.duration_ms / 1000, 1),
            "pipeline_run_id": run_id,
        })
    finally:
        _cancel_flags.pop(run_id, None)
        try:
            instr.__exit__(*sys.exc_info())
        except Exception as e:
            logger.debug("Job instrumentation failed to close: %s", e)

    return result


#: What an ``after:`` entry of a job file can start, by the part before the
#: colon: ``module:function``, called as ``(conn, project_dir, id, result)``.
#: Job files name entries of this table and never code of their own.
AFTER_JOB = {
    "meeting_report": "havn.engine.wizard.meeting_schedule:after_job",
}


def run_after_job(job: Job, result: JobResult, conn, project_dir: Path) -> None:
    """Run the job's ``after:`` entries. One that fails makes the job a failure, and the others still run."""
    from importlib import import_module

    for entry in job.after:
        kind, _, arg = entry.partition(":")
        try:
            module, _, name = AFTER_JOB[kind].partition(":")
            getattr(import_module(module), name)(conn, project_dir, arg, result)
        except Exception as e:  # noqa: BLE001 - recorded on the run
            logger.warning("After job %s: %s failed", job.name, entry, exc_info=True)
            why = "not something havn can do" if isinstance(e, KeyError) and kind not in AFTER_JOB else str(e)
            if result.status == "success":
                result.status = "failure"
            result.error = "; ".join(x for x in (result.error, f"after: {entry}: {why}") if x)


def _alert_job_result(job: Job, result: JobResult, conn, project_dir: Path) -> None:
    """Send the project's pipeline success/failure alert for a finished job.

    Every job run (scheduled, CLI, web UI) ends in ``execute_job``, so this
    is the one place they all alert from. ``alerts.on_failure`` covers
    ``failure`` and ``timeout``; a cancelled run was stopped by a person and
    sends nothing. Never raises.
    """
    if result.status == "cancelled":
        return
    try:
        from havn.config import load_project
        from havn.engine.pipeline_alerts import send_pipeline_alert

        alerts = load_project(project_dir).alerts
        ok = result.status == "success"
        error = result.error
        if not ok and not error:
            failed = [d.get("target") for d in result.step_details if d.get("status") == "error"]
            error = f"{result.steps_failed} step(s) failed" + (f": {', '.join(failed[:5])}" if failed else "")
        send_pipeline_alert(
            alerts, f"job:{job.name}", ok=ok,
            duration_s=round(result.duration_ms / 1000, 1), conn=conn, error=error,
            models_built=sum(
                1 for d in result.step_details
                if d.get("type") == "transform" and d.get("status") == "success"
            ),
        )
    except Exception as exc:
        logger.warning("Job alert for %s could not be sent: %s", job.name, exc)


def cancel_job_run(run_id: str) -> bool:
    """Signal a running job to cancel."""
    if run_id in _cancel_flags:
        _cancel_flags[run_id] = True
        return True
    return False


# ---------------------------------------------------------------------------
# Preview & helpers
# ---------------------------------------------------------------------------


def preview_plan(
    targets: str | list[str],
    dag: list,
    project_dir: Path,
    conn=None,
    resolve: str = "upstream",
    exclude: list[str] | None = None,
) -> dict:
    """Return a JSON-serializable plan preview without executing."""
    plan = resolve_execution_plan(
        targets, dag, project_dir, conn=conn, resolve=resolve, exclude=exclude
    )
    return {
        "steps": [
            {
                "step": s.step,
                "type": s.type,
                "target": s.target,
                "estimated_duration_ms": s.estimated_duration_ms,
            }
            for s in plan.steps
        ],
        "total_steps": len(plan.steps),
        "total_estimated_ms": plan.total_estimated_ms,
        "ingest_count": sum(1 for s in plan.steps if s.type == "ingest"),
        "transform_count": sum(1 for s in plan.steps if s.type == "transform"),
        "export_count": sum(1 for s in plan.steps if s.type == "export"),
    }


# ---------------------------------------------------------------------------
# Interval schedules (alongside standard cron)
# ---------------------------------------------------------------------------
#
# 5-field cron cannot express "every 2 weeks" or "every 3 days from now" —
# these require state (when was the last run). We accept a second schedule
# format: human strings like ``every 2 weeks`` or ``every 3 days`` that the
# scheduler evaluates as "elapsed since last fire >= interval". The two
# formats coexist in the same ``schedules`` list.
#
# Supported units: minute(s), hour(s), day(s), week(s), month(s), year(s).
# Month = 30 days, year = 365 days (approximations; exact calendar
# arithmetic isn't needed for scheduling pipelines).

_INTERVAL_RE = re.compile(
    r"^\s*every\s+(\d+)\s+(minute|hour|day|week|month|year)s?\s*$",
    re.IGNORECASE,
)

_UNIT_SECONDS = {
    "minute": 60,
    "hour": 3600,
    "day": 86400,
    "week": 86400 * 7,
    "month": 86400 * 30,
    "year": 86400 * 365,
}


def is_interval_schedule(expr: str) -> bool:
    return bool(_INTERVAL_RE.match(expr or ""))


def parse_interval(expr: str) -> datetime.timedelta | None:
    """Parse an ``every N unit`` interval string into a ``timedelta``."""
    m = _INTERVAL_RE.match(expr or "")
    if not m:
        return None
    n = int(m.group(1))
    if n <= 0:
        return None
    unit = m.group(2).lower()
    return datetime.timedelta(seconds=n * _UNIT_SECONDS[unit])


def is_valid_schedule(expr: str) -> bool:
    """Accepts either 5-field cron or an ``every N unit`` interval string."""
    if not expr or not expr.strip():
        return False
    if is_interval_schedule(expr):
        return parse_interval(expr) is not None
    from havn.engine.cron import is_valid_cron

    # Parse every field: "99 * * * *" or "a b c d e" used to pass because
    # only the token count was checked, then never fired.
    return is_valid_cron(expr)


def describe_interval(expr: str) -> str | None:
    m = _INTERVAL_RE.match(expr or "")
    if not m:
        return None
    n = int(m.group(1))
    unit = m.group(2).lower()
    return f"Every {n} {unit}{'s' if n != 1 else ''}"


def get_next_run(cron_expr: str, last_fire_iso: str | None = None) -> str | None:
    """Calculate the next run time for a cron or interval expression.

    For cron: the next matching minute, searched up to five years ahead.
    For interval: returns ``last_fire + interval``, or ``now`` if there is
    no prior fire.

    Returns an ISO 8601 string or ``None`` for invalid expressions.
    """
    if not cron_expr or not cron_expr.strip():
        return None
    # Interval path
    if is_interval_schedule(cron_expr):
        delta = parse_interval(cron_expr)
        if delta is None:
            return None
        if last_fire_iso:
            try:
                base = datetime.datetime.fromisoformat(last_fire_iso.replace("Z", "+00:00"))
                if base.tzinfo is not None:
                    base = base.replace(tzinfo=None)
            except Exception:
                base = datetime.datetime.now()
        else:
            base = datetime.datetime.now()
        return (base + delta).isoformat()
    # Cron path: the shared parser walks days, so a weekly or monthly
    # schedule gets its next run (a 48-hour minute scan returned None).
    from havn.engine.cron import next_cron_fire

    nxt = next_cron_fire(cron_expr)
    return nxt.isoformat() if nxt is not None else None


def get_earliest_next_run(
    schedules: list[str],
    last_fire_iso: str | None = None,
) -> str | None:
    """Return the earliest upcoming run across a list of schedules.

    For interval schedules, ``last_fire_iso`` is used as the base timestamp
    (the last successful fire of the job). If omitted, intervals are
    computed from "now" (i.e. the job would fire one interval from now).
    """
    if not schedules:
        return None
    candidates: list[str] = []
    for sched in schedules:
        result = get_next_run(sched, last_fire_iso=last_fire_iso)
        if result:
            candidates.append(result)
    if not candidates:
        return None
    return min(candidates)


def _matches_cron(parts: list[str], dt: datetime.datetime) -> bool:
    """Check if a datetime matches a 5-field cron expression (split into parts).

    Thin wrapper over ``engine.cron``; POSIX weekdays (0=Sunday), Vixie cron
    semantics. Invalid expressions never match.
    """
    from havn.engine.cron import cron_matches

    return cron_matches(" ".join(parts), dt)


# ---------------------------------------------------------------------------
# Save / delete
# ---------------------------------------------------------------------------


def save_job(project_dir: Path, job_data: dict) -> Path:
    """Write a job YAML file to ``orchestration/``.

    Accepts either legacy single-value fields (``target``, ``cron``) or the
    preferred list fields (``targets``, ``schedules``). Both are validated.
    When both are present, the list fields win and the single-value fields
    are normalized to the first element for backward compatibility.
    """
    orch_dir = project_dir / "orchestration"
    orch_dir.mkdir(exist_ok=True)
    raw_name = str(job_data.get("name", "job")).lower()
    slug = re.sub(r"[^a-z0-9]+", "-", raw_name).strip("-") or "job"

    # Normalize targets
    raw_targets = job_data.get("targets")
    targets: list[str] = []
    if isinstance(raw_targets, list) and raw_targets:
        targets = [str(t) for t in raw_targets if t]
    elif job_data.get("target"):
        targets = [str(job_data["target"])]
    if not targets:
        raise ValueError("Job must have at least one target")

    for t in targets:
        if ".." in t:
            raise ValueError(f"Invalid target (contains '..'): {t}")
        if t.startswith(("ingest/", "export/")):
            _validate_script_target(project_dir, t)
        if t.startswith("+downstream:"):
            inner = t[len("+downstream:") :]
            if ".." in inner:
                raise ValueError(f"Invalid target (contains '..'): {t}")

    # Normalize schedules: list form is canonical; fall back to legacy cron
    raw_schedules = job_data.get("schedules")
    schedules: list[str] = []
    if isinstance(raw_schedules, list):
        schedules = [str(s).strip() for s in raw_schedules if s]
    elif job_data.get("cron"):
        schedules = [str(job_data["cron"]).strip()]
    for sched in schedules:
        if not is_valid_schedule(sched):
            raise ValueError(
                f"Invalid schedule (expected cron 5-field or 'every N unit'): {sched!r}"
            )

    # Normalize tags
    tags = job_data.get("tags") or []
    if not isinstance(tags, list):
        tags = [str(tags)]
    tags = [str(t).strip() for t in tags if t]

    # Normalize exclude selectors, held to the same traversal rules as targets
    raw_exclude = job_data.get("exclude") or []
    if not isinstance(raw_exclude, list):
        raw_exclude = [raw_exclude]
    exclusions = [str(x).strip() for x in raw_exclude if x]
    for x in exclusions:
        if ".." in x:
            raise ValueError(f"Invalid exclude selector (contains '..'): {x}")

    out_data = dict(job_data)
    out_data["targets"] = targets
    out_data["target"] = targets[0]
    if schedules:
        out_data["schedules"] = schedules
        out_data["cron"] = schedules[0]
    else:
        out_data.pop("schedules", None)
        out_data["cron"] = ""
    out_data["tags"] = tags
    if exclusions:
        out_data["exclude"] = exclusions
    else:
        out_data.pop("exclude", None)
    # Written only when off, so files stay as they were for the default.
    if "full_refresh" in out_data and _as_bool(out_data["full_refresh"]):
        out_data.pop("full_refresh")
    elif "full_refresh" in out_data:
        out_data["full_refresh"] = False

    path = orch_dir / f"{slug}.yml"
    # The file ends up holding exactly ``out_data``. When it already exists
    # it is edited in place rather than regenerated, so comments on keys that
    # stay survive; the write is atomic.
    from havn import yamlio

    with yamlio.edit_yaml(path, create=dict) as doc:
        yamlio.sync_mapping(doc, out_data)
    return path


def delete_job(project_dir: Path, name: str) -> bool:
    """Delete a job YAML file."""
    job = _find_job(project_dir, name)
    if job and job.file_path.exists():
        job.file_path.unlink()
        return True
    return False

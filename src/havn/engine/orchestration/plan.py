"""From a job's targets to the ordered steps it runs."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from graphlib import TopologicalSorter
from pathlib import Path

from havn.textio import read_project_text

logger = logging.getLogger("havn.orchestration")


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
    #: Targets the project does not have. The other steps run, and the run is a failure.
    problems: list[str] = field(default_factory=list)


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
    problems: list[str] = []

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
            if not (project_dir / inner).is_file():
                problems.append(f"there is no file {inner}")
                continue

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
        from havn.engine.selectors import select_models, unknown_names

        selection = select_models(
            model_selectors,
            dag,
            conn=conn,
            project_dir=project_dir,
            resolve=resolve,
            exclude=exclude,
        )
        unknown = unknown_names(selection)
        if unknown:
            problems.append(f"no model is named {', '.join(unknown)}")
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
    return ExecutionPlan(steps=steps, total_estimated_ms=total_est, problems=problems)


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
        "problems": plan.problems,
        "total_steps": len(plan.steps),
        "total_estimated_ms": plan.total_estimated_ms,
        "ingest_count": sum(1 for s in plan.steps if s.type == "ingest"),
        "transform_count": sum(1 for s in plan.steps if s.type == "transform"),
        "export_count": sum(1 for s in plan.steps if s.type == "export"),
    }

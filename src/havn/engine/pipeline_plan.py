"""What a pipeline run is made of: the run spec, its steps, and the phases they become."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger("havn.pipeline")


STEP_ACTIONS = ("seed", "ingest", "transform", "export")


class RunSpecError(ValueError):
    """The run cannot be planned as described (an unknown step action)."""


@dataclass
class Step:
    """One step of a run: an action and its targets (``["all"]`` = everything).

    Targets name scripts by file stem, seeds by file stem or ``seeds.<name>``,
    and models by graph selector (see :func:`havn.engine.selectors.select_models`).
    """

    action: str
    targets: list[str] = field(default_factory=lambda: ["all"])


@dataclass
class RunSpec:
    """What one run does, and how it reports itself."""

    operation: str                      # "stream", "pipeline" or "transform"
    label: str
    steps: list[Step] = field(default_factory=list)
    name: str = ""                      # the stream's name ("pipeline" for a selective one)
    ordered: bool = True                # steps run in listed order (False: one DAG)
    force: bool = False
    user: dict | None = None            # scripts run governed for this user
    retries: int = 0                    # per failed node
    retry_delay: float = 0.0
    gate: bool = True                   # the pre-build validation gate
    unit_tests: bool | None = None      # before a model is built; None: the project's setting
    job: tuple[str, str, str] | None = None   # a job_runs row: (job_name, job_file, target)
    job_trigger: str = "manual"
    audit_resource: str | None = None
    audit_detail: str = ""
    rewind_trigger: str = "manual"
    webhook_url: str | None = None
    # The project's pipeline alert: None sends nothing; "always" alerts on
    # every finished run (a stream); "when_built" alerts on failure, and on
    # success only when a model was built (`havn transform`).
    alert: str | None = None
    alert_target: str = ""
    echo: bool = False                  # model builds print their CLI lines


def stream_spec(
    name: str,
    stream_config: Any,
    *,
    force: bool = False,
    user: dict | None = None,
    trigger: str = "manual",
    echo: bool = False,
) -> RunSpec:
    """The RunSpec of stream ``name``: its steps in order, retries, webhook.

    ``trigger`` is ``"manual"`` (CLI), ``"scheduled"`` or ``"ui"``. It labels
    the Rewind run (``stream:<name>``, or ``scheduled:<name>``) and the
    ``job_runs`` row.
    """
    steps = [Step(s.action, list(s.targets or ["all"])) for s in stream_config.steps]
    return RunSpec(
        operation="stream",
        label=f"Pipeline {name}",
        steps=steps,
        name=name,
        ordered=True,
        force=force,
        user=user,
        unit_tests=getattr(stream_config, "unit_tests", None),
        retries=max(0, int(stream_config.retries or 0)),
        retry_delay=float(stream_config.retry_delay or 0),
        job=(f"stream ({name})", "stream", name),
        job_trigger="pipeline" if trigger == "ui" else trigger,
        rewind_trigger=f"scheduled:{name}" if trigger == "scheduled" else f"stream:{name}",
        webhook_url=stream_config.webhook_url,
        alert="always",
        alert_target=name,
        echo=echo,
    )


# --- planning ---------------------------------------------------------------


@dataclass
class _Node:
    id: str
    kind: str                           # "seed", "ingest", "transform", "export"
    name: str
    path: Path | None = None
    model: Any = None

    @property
    def label(self) -> str:
        """How a failure of this node is named in a skipped node's reason."""
        return f"{self.kind}/{self.name}" if self.kind in ("ingest", "export") else self.name


@dataclass
class _Phase:
    index: int
    action: str | None                  # the step's action (None: a merged DAG)
    targets: list[str]
    nodes: dict[str, _Node]
    deps: dict[str, set[str]]
    models: list                        # the selected models, in DAG order
    model_map: dict                     # the whole project, upstream hashes set
    sequential: bool = False            # one node at a time


def _scripts(directory: Path, targets: list[str] | None) -> list[Path]:
    """Scripts in ``directory`` a step with ``targets`` runs, by name.

    ``.py`` and ``.dpnb`` files, ``_``-prefixed ones skipped, targets
    matched on the stem.
    """
    if targets is None or not directory.is_dir():
        return []
    scripts = [
        s for s in [*directory.glob("*.py"), *directory.glob("*.dpnb")]
        if not s.name.startswith("_")
    ]
    if targets and "all" not in targets:
        wanted = {t.removesuffix(".py").removesuffix(".dpnb") for t in targets}
        scripts = [s for s in scripts if s.stem in wanted]
    return sorted(scripts, key=lambda p: p.name)


def _seeds(project_dir: Path, targets: list[str] | None) -> list[dict]:
    if targets is None:
        return []
    from havn.engine.seeds import discover_seeds

    seeds = discover_seeds(project_dir / "seeds")
    if targets and "all" not in targets:
        wanted = {t.removesuffix(".csv") for t in targets}
        seeds = [s for s in seeds if s["name"] in wanted or s["full_name"] in wanted]
    return seeds


def _select(selectors: list[str], all_models: list, conn: Any, project_dir: Path) -> set[str]:
    if not selectors or "all" in selectors:
        return {m.full_name for m in all_models}
    from havn.engine.selectors import select_models

    selection = select_models(selectors, all_models, conn=conn, project_dir=project_dir)
    for warning in selection.warnings:
        logger.info("Pipeline selection: %s", warning)
    return set(selection.selected)


def unknown_targets(step: Step, project_dir: Path, models: list) -> list[str]:
    """The targets of ``step`` that name something the project does not have.

    A run used to leave them out and report success, so a renamed script or a
    misspelt model stopped being loaded without anybody hearing of it.
    """
    targets = list(step.targets or ["all"])
    if "all" in targets:
        return []
    if step.action == "seed":
        found = {n for s in _seeds(project_dir, targets) for n in (s["name"], s["full_name"])}
        return [t for t in targets if t.removesuffix(".csv") not in found]
    if step.action in ("ingest", "export"):
        found = {s.stem for s in _scripts(project_dir / step.action, targets)}
        return [t for t in targets if t.removesuffix(".py").removesuffix(".dpnb") not in found]
    if step.action == "transform":
        from havn.engine.selectors import select_models, unknown_names

        # Only names are looked at here; what state: matches needs no answer.
        return unknown_names(select_models(targets, models, conn=None, project_dir=project_dir))
    return []


def _nearest_selected(model_map: dict, selected: set[str]) -> Callable[[str], set[str]]:
    """``nearest(name)``: the selected models closest above ``name``."""
    memo: dict[str, set[str]] = {}

    def nearest(name: str) -> set[str]:
        if name in memo:
            return memo[name]
        memo[name] = set()  # cycle guard; build_dag rejects real cycles
        found: set[str] = set()
        for dep in getattr(model_map.get(name), "depends_on", ()):
            if dep in selected:
                found.add(dep)
            elif dep in model_map:
                found |= nearest(dep)
        memo[name] = found
        return found

    return nearest


def _plan_phase(
    index: int,
    action: str | None,
    kinds: dict[str, list[str]],
    project_dir: Path,
    config: Any,
    conn: Any,
    discovered: dict,
    *,
    ordered: bool,
) -> _Phase:
    """One DAG over the nodes ``kinds`` selects (``{"ingest": ["all"], ...}``)."""
    from havn.engine.transform.orchestration import _hash_full_dag

    prefix = f"{index}:"
    nodes: dict[str, _Node] = {}
    deps: dict[str, set[str]] = {}

    seed_ids: set[str] = set()
    for seed in _seeds(project_dir, kinds.get("seed")):
        nid = f"{prefix}seed:{seed['full_name']}"
        nodes[nid] = _Node(nid, "seed", seed["full_name"], path=seed["path"])
        deps[nid] = set()
        seed_ids.add(nid)

    ingest_ids: list[str] = []
    landing_to_ingest: dict[str, str] = {}
    for script in _scripts(project_dir / "ingest", kinds.get("ingest")):
        nid = f"{prefix}ingest:{script.name}"
        nodes[nid] = _Node(nid, "ingest", script.name, path=script)
        # In a stream step a failed ingest script stops the ones after it,
        # as `havn stream` always did.
        deps[nid] = {ingest_ids[-1]} if (ordered and ingest_ids) else set()
        ingest_ids.append(nid)
        # A model reading landing.<stem> waits for that script alone.
        landing_to_ingest[f"landing.{script.stem}"] = nid

    models: list = []
    model_map: dict = {}
    if kinds.get("transform") is not None:
        if "models" not in discovered:
            from havn.engine.transform.discovery import discover_all_models

            discovered["models"] = discover_all_models(project_dir, config)
        all_models = discovered["models"]
        if all_models:
            chosen = _select(kinds["transform"], all_models, conn, project_dir)
            models, model_map = _hash_full_dag(
                [m for m in all_models if m.full_name in chosen], all_models,
            )

    selected = {m.full_name for m in models}
    nearest = _nearest_selected(model_map, selected)
    seed_by_name = {nodes[n].name: n for n in seed_ids}
    for model in models:
        nid = f"{prefix}transform:{model.full_name}"
        nodes[nid] = _Node(nid, "transform", model.full_name, model=model)
        wait: set[str] = set()
        for dep in model.depends_on:
            if dep in selected:
                wait.add(f"{prefix}transform:{dep}")
            elif dep in model_map:
                # An unselected model in between still orders two selected
                # ones; a model reading only other models is covered by them.
                wait.update(f"{prefix}transform:{d}" for d in nearest(dep))
            elif dep in seed_by_name:
                wait.add(seed_by_name[dep])
            elif dep in landing_to_ingest:
                wait.add(landing_to_ingest[dep])
            else:
                # A table no single loader in this run is known to write
                # (raw.events, a landing table named after no script, a
                # file): any of them may write it, so any failed load holds
                # this model back.
                wait.update(ingest_ids)
        deps[nid] = wait

    # Exports read what the run built and what it loaded, so they wait on
    # every model and every loader: a failed load or model stops them.
    transform_ids = {f"{prefix}transform:{m.full_name}" for m in models}
    export_wait = transform_ids | set(ingest_ids) | seed_ids
    for script in _scripts(project_dir / "export", kinds.get("export")):
        nid = f"{prefix}export:{script.name}"
        nodes[nid] = _Node(nid, "export", script.name, path=script)
        deps[nid] = set(export_wait)

    targets = [t for ts in kinds.values() for t in ts]
    return _Phase(
        index, action, targets, nodes, deps, models, model_map,
        # Scripts and seeds of one stream step take turns: two of them
        # replacing landing tables at once conflict in DuckDB.
        sequential=ordered and action != "transform",
    )


def _plan_run(spec: RunSpec, project_dir: Path, config: Any, conn: Any) -> list[_Phase]:
    for step in spec.steps:
        if step.action not in STEP_ACTIONS:
            raise RunSpecError(
                f"{spec.operation} {spec.name or spec.label!r}: unknown step action "
                f"{step.action!r} (expected seed, ingest, transform or export)"
            )
    discovered: dict = {}
    for step in spec.steps:
        if step.action == "transform" and "all" not in (step.targets or ["all"]):
            from havn.engine.transform.discovery import discover_all_models

            discovered.setdefault("models", discover_all_models(project_dir, config))
        unknown = unknown_targets(step, project_dir, discovered.get("models", []))
        if unknown:
            raise RunSpecError(f"There is no {step.action} target named {', '.join(unknown)}")
    if spec.ordered:
        return [
            _plan_phase(i, step.action, {step.action: list(step.targets or ["all"])},
                        project_dir, config, conn, discovered, ordered=True)
            for i, step in enumerate(spec.steps)
        ]
    chosen: dict[str, list[str]] = {}
    for step in spec.steps:
        chosen.setdefault(step.action, []).extend(step.targets or ["all"])
    for action, targets in chosen.items():
        if "all" in targets:
            chosen[action] = ["all"]
    return [_plan_phase(0, None, chosen, project_dir, config, conn, discovered, ordered=False)]


def default_workers(config: Any) -> int:
    """Worker threads for a run: ``database.threads`` (default 4), 1 on DuckLake.

    DuckLake's catalog cannot tolerate concurrent in-process writes: several
    cursors creating tables against one attached catalog corrupt its
    metadata. Transforms there still get full memory and threads through
    per-query settings.
    """
    db = getattr(config, "database", None)
    if getattr(db, "backend", "duckdb") == "ducklake":
        return 1
    return getattr(db, "threads", None) or 4

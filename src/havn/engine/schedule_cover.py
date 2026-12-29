"""Which tables are refreshed without a person, and which stand still until somebody builds them.

A table is refreshed when an enabled schedule builds it, or when it is a live
model. A view always shows the newest rows, so what counts there is what it
reads. A load that no schedule runs leaves everything after it standing still.
A file somebody uploaded, a seed and a table that is made from nothing are not
expected to change and are not named.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any

logger = logging.getLogger("havn.starts")

_VIEWS = {"view", "ephemeral"}


def _scheduled(project_dir: Path, config, conn, models: list) -> tuple[set[str], set[str]]:
    """``(models, ingest scripts)`` that the schedules of the project run."""
    from havn.engine.orchestration import discover_jobs, resolve_execution_plan
    from havn.engine.scheduler import collect_schedules
    from havn.engine.selectors import select_models

    jobs = discover_jobs(project_dir, problems=[])
    specs, _, _ = collect_schedules(project_dir, config, jobs=jobs)
    on = {spec.key for spec in specs}
    built: set[str] = set()
    loaded: set[str] = set()
    for job in jobs:
        if f"job:{job.name}" not in on:
            continue
        try:
            plan = resolve_execution_plan(job.targets or [job.target], models, project_dir, conn=conn,
                                          resolve=job.resolve, exclude=job.exclude or None)
        except Exception as e:  # noqa: BLE001 - a job that cannot be planned builds nothing
            logger.debug("Job %s could not be planned: %s", job.name, e)
            continue
        built |= {s.target for s in plan.steps if s.type == "transform"}
        loaded |= {s.target for s in plan.steps if s.type == "ingest"}
    scripts = {p.relative_to(project_dir).as_posix() for p in (project_dir / "ingest").glob("*") if p.is_file()}
    for name, stream in config.streams.items():
        if f"stream:{name}" not in on:
            continue
        for step in stream.steps:
            wanted = list(step.targets or ["all"])
            if step.action == "transform":
                chosen = select_models(None if "all" in wanted else wanted, models, conn=conn, project_dir=project_dir)
                built |= set(chosen.selected)
            elif step.action == "ingest":
                stems = {Path(w).stem for w in wanted}
                loaded |= {s for s in scripts if "all" in wanted or Path(s).stem in stems}
    return built, loaded


def standing_still(project_dir: Path, config, conn, tables: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """What nothing refreshes by itself, among ``tables`` and everything they are made of; of all models when None.

    ``[{"name": "gold.sales", "script": None}, {"name": "landing.orders", "script": "ingest/orders.py"}]``, a load
    with the script that would have to run.
    """
    from havn.engine.ingest_sources import script_tables
    from havn.engine.transform.discovery import build_dag, discover_all_models

    models = build_dag(discover_all_models(project_dir, config))
    known = {m.full_name.lower(): m for m in models}
    built, loaded = _scheduled(project_dir, config, conn, models)
    loads: dict[str, list[str]] = {}
    for script, made in script_tables(project_dir).items():
        for table in made:
            loads.setdefault(table, []).append(script)

    found: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()
    todo = [t.lower() for t in tables] if tables is not None else sorted(known)
    while todo:
        name = todo.pop(0)
        if name in seen:
            continue
        seen.add(name)
        model = known.get(name)
        if model is None:
            scripts = loads.get(name, [])
            if scripts and not loaded & set(scripts):
                found[name] = {"name": name, "script": scripts[0]}
            continue
        made_of_something = model.depends_on or "read_" in (model.sql or "").lower()
        if model.materialized not in _VIEWS and not model.live and model.full_name not in built and made_of_something:
            found[name] = {"name": model.full_name, "script": None}
        todo.extend(d.lower() for d in model.depends_on or [])
    return list(found.values())

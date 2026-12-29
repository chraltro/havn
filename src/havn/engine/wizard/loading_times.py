"""When each source is loaded by itself: every morning from the moment it is connected, until somebody picks another time.

The time belongs to a job in ``orchestration/``. A source gets one of its own
when it is connected. The first answer that reads it joins that job, so that
nothing is loaded twice in a night.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


def _loads(job: Any, script: str) -> bool:
    return any(Path(str(t)).name == Path(script).name for t in job.targets or [job.target])


def _jobs(project_dir: Path, script: str) -> list:
    """The jobs that load ``script`` to keep numbers up to date. A meeting report's and an export's have a time of their own."""
    from havn.engine.orchestration import discover_jobs

    return [j for j in discover_jobs(project_dir, problems=[])
            if script and _loads(j, script) and not j.after and not any(str(t).startswith("export/") for t in j.targets)]


def start(project_dir: Path, config: Any, name: str) -> None:
    """Load the source ``name`` every morning, unless something loads it already or it is a file somebody uploads."""
    from havn.engine.ingest_sources import project_sources
    from havn.engine.orchestration import save_job
    from havn.engine.wizard.flows.new_question import DEFAULT_TIMEZONE, SCHEDULES, workspace_timezone
    from havn.engine.wizard.flows.spreadsheet import CONNECTOR

    entry = project_sources(project_dir).get(name) or {}
    script = str(entry.get("script") or "")
    if not script or entry.get("connector") == CONNECTOR or _jobs(project_dir, script):
        return
    job = {"name": f"simple-{name}", "targets": [script], "resolve": "upstream", "schedules": [SCHEDULES[0][2]]}
    if workspace_timezone(config) is None:
        job["timezone"] = DEFAULT_TIMEZONE
    save_job(project_dir, job)


def of_sources(project_dir: Path) -> dict[str, dict]:
    """``{source: {"selected", "next", "with"}}`` of the connected sources that something may load.

    ``selected`` is one of the times a person can pick, or None for one set
    some other way. ``next`` is when it is loaded next, and ``with`` the other
    sources that are loaded together with it.
    """
    from havn.engine.ingest_sources import project_sources
    from havn.engine.scheduler import collect_schedules
    from havn.engine.starts import job_next_run
    from havn.engine.wizard.flows.new_question import SCHEDULES
    from havn.engine.wizard.flows.spreadsheet import CONNECTOR

    sources = {n: e for n, e in project_sources(project_dir).items() if e.get("connector") and not e.get("outside") and e.get("connector") != CONNECTOR}
    jobs = {n: _jobs(project_dir, str(e.get("script") or "")) for n, e in sources.items()}
    specs = {s.name: s for s in collect_schedules(project_dir)[0]} if any(jobs.values()) else {}
    out = {}
    for name, found in jobs.items():
        on = [j for j in found if j.enabled and (j.schedules or j.cron)]
        times = {tuple(j.schedules or [j.cron]) for j in on}
        cron = next(iter(times)) if len(times) == 1 else ()
        nexts: list[datetime] = [at for j in on if (spec := specs.get(j.name)) and (at := job_next_run(spec, None))]
        out[name] = {
            "selected": "manual" if not on else next((sid for sid, _, c in SCHEDULES if (c,) == cron), None),
            "next": min(nexts).astimezone().isoformat(timespec="minutes") if nexts else None,
            "with": sorted(n for n, others in jobs.items() if n != name and {j.name for j in others} & {j.name for j in found}),
        }
    return out


def _opened(project_dir: Path) -> Path:
    return Path(project_dir) / ".havn" / "wizard" / "opened.json"


def on_opening(project_dir: Path, sources: list[str], today: str) -> list[str]:
    """The jobs that load those of ``sources`` that are loaded by themselves and have not been loaded because somebody opened the front page ``today``."""
    from havn.engine.ingest_sources import project_sources

    known, tried = project_sources(project_dir), _tried(project_dir)
    return list(dict.fromkeys(j.name for name in sources if tried.get(name) != today
                              for j in _jobs(project_dir, str((known.get(name) or {}).get("script") or "")) if j.enabled and (j.schedules or j.cron)))


def _tried(project_dir: Path) -> dict[str, str]:
    try:
        found = json.loads(_opened(project_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def was_opened(project_dir: Path, sources: list[str], today: str) -> None:
    """Remember that ``sources`` were loaded because the front page was opened, so that it happens once a day."""
    from havn.engine.wizard.sessions import private_dir

    private_dir(_opened(project_dir).parent)
    _opened(project_dir).write_text(json.dumps({**_tried(project_dir), **dict.fromkeys(sources, today)}), encoding="utf-8")


def change(project_dir: Path, config: Any, name: str, selected: str) -> None:
    """Load the source at another of the times. Raises KeyError for one there is not, and ValueError when an engineer's job loads it."""
    import yaml

    from havn.engine.ingest_sources import project_sources
    from havn.engine.orchestration import save_job
    from havn.engine.wizard.flows.new_question import SCHEDULES

    cron = {sid: c for sid, _, c in SCHEDULES}[selected]
    script = str(project_sources(project_dir)[name].get("script") or "")
    if not _jobs(project_dir, script):
        start(project_dir, config, name)
    jobs = _jobs(project_dir, script)
    if not jobs or any(not j.name.startswith("simple-") for j in jobs):
        raise ValueError(name)
    for job in jobs:
        raw = yaml.safe_load(job.file_path.read_text(encoding="utf-8")) or {}
        save_job(project_dir, {**{k: v for k, v in raw.items() if k not in ("target", "cron")}, "schedules": [cron] if cron else []})

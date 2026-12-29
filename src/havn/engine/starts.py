"""Everything in a project that starts by itself, in one list.

Four things start work without a person: the scheduler (streams in
``project.yml``, jobs in ``orchestration/`` and reports), the nightly backup,
the live models and DuckLake's own housekeeping. Each keeps its settings where
they are; this is the one place that names them all, with when and in which
time zone.
"""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any

from havn.clock import stamp


def zone_text(timezone: str | None) -> str:
    from havn.engine.schedule_time import local_zone_name

    if timezone and timezone.lower() != "local":
        return timezone
    name = local_zone_name()
    return f"server time, {name}" if name.startswith("UTC") else name


def job_next_run(spec, last_run: datetime.datetime | None = None) -> datetime.datetime | None:
    """The next fire of ``spec`` by the clock, its intervals counted from ``last_run``."""
    from havn.engine.orchestration import parse_interval
    from havn.engine.scheduler import next_run

    now = datetime.datetime.now(datetime.timezone.utc)
    times = [t for t in [next_run(spec, now)] if t]
    for expr in spec.interval_expressions:
        gap = parse_interval(expr)
        if gap is not None:
            times.append(max(last_run + gap, now) if last_run else now)
    return min(times) if times else None


def _last_runs(conn) -> dict[str, dict[str, Any]]:
    """The newest run of every stream, job and report, whoever started it."""
    import duckdb

    from havn.engine.schedule_history import from_utc_naive
    from havn.engine.schedule_time import as_instant

    found: dict[str, dict[str, Any]] = {}

    def keep(key: str, status: str, at: datetime.datetime | None) -> None:
        if at is not None and (key not in found or at > found[key]["at"]):
            found[key] = {"status": status, "at": at}

    try:
        for kind, name, status, at in conn.execute(
            "SELECT schedule_kind, schedule_name, arg_max(status, started_at), max(started_at) "
            "FROM _havn.schedule_history WHERE started_at IS NOT NULL GROUP BY 1, 2"
        ).fetchall():
            keep(f"{kind}:{name}", status, from_utc_naive(at))
        for name, file, status, at in conn.execute(
            "SELECT job_name, job_file, arg_max(status, started_at), max(started_at) FROM _havn.job_runs GROUP BY 1, 2"
        ).fetchall():
            # A stream's row is named "stream (<name>)"; the times are the server's.
            key = f"stream:{name[8:-1]}" if file == "stream" else f"job:{name}"
            keep(key, {"failure": "failed"}.get(status, status), as_instant(at) if at is not None else None)
    except duckdb.CatalogException:
        pass
    return found


def scheduler_seen(conn) -> bool:
    """Whether a scheduler has been heard from in the last minutes."""
    from havn.engine.wizard.meeting_schedule import scheduler_runs

    return conn is not None and scheduler_runs(conn)


def everything_that_starts(
    project_dir: Path, config, conn, *, reports: bool = True, backup: dict | None = None, live: list[str] | None = None,
    live_running: bool = False, always_next: bool = False,
) -> dict[str, Any]:
    """``{"starts": [...], "scheduler_runs": bool, "last_runs": {"job:nightly": {"status", "at"}}}``.

    ``backup`` is the nightly backup's status and ``live`` the names of the
    live models, which only the server knows. ``reports`` is whether the
    person asking may see scheduled reports. ``always_next`` says when a schedule
    is next due also when no scheduler runs. A paused job and a schedule that
    cannot work are in the list too, since they are what somebody looks for.
    """
    from havn.engine.orchestration import after_which, discover_jobs
    from havn.engine.scheduler import collect_schedules, report_schedules

    jobs = discover_jobs(project_dir, problems=[])
    specs, errors, warnings = collect_schedules(project_dir, config, jobs=jobs)
    if reports and conn is not None:
        specs = specs + report_schedules(conn, config)
    last = _last_runs(conn) if conn is not None else {}
    running = scheduler_seen(conn)

    out: list[dict[str, Any]] = []

    def add(kind: str, name: str, when: list[str], **more: Any) -> None:
        run = last.get(f"{kind}:{name}")
        out.append({
            "kind": kind, "name": name, "when": when, "description": "", "timezone": None, "next_run": None,
            "on": True, "problem": None, "overlap": None, "catchup": False,
            "last_status": run["status"] if run else None, "last_run": stamp(run["at"]) if run else None, **more,
        })

    for spec in specs:
        run = last.get(spec.key)
        nxt = job_next_run(spec, run["at"] if run else None) if running or always_next else None
        by_clock = [e for e in spec.expressions if not after_which(e)]
        add(spec.kind, spec.name, list(spec.expressions), description=spec.description, on=running,
            timezone=zone_text(spec.timezone) if by_clock else None, next_run=stamp(nxt),
            overlap=spec.overlap, catchup=spec.catchup)

    listed = {(e["kind"], e["name"]) for e in out}
    said = errors + warnings
    for name, stream in config.streams.items():
        if stream.schedule and ("stream", name) not in listed:
            add("stream", name, [str(stream.schedule)], description=stream.description, on=False,
                problem=_said_of(f"streams.{name}", said) or "Its settings cannot be used")
    for job in jobs:
        schedules = job.schedules or ([job.cron] if job.cron else [])
        if schedules and ("job", job.name) not in listed:
            add("job", job.name, schedules, description=job.description, on=False,
                problem=None if not job.enabled else
                _said_of(f"orchestration/{job.file_path.name}", said) or "Its settings cannot be used",
                paused=not job.enabled)
    for entry in out:
        # One of a job's schedules can be wrong while the others work.
        if entry["kind"] == "job" and entry["problem"] is None:
            job = next((j for j in jobs if j.name == entry["name"]), None)
            if job is not None and job.enabled:
                entry["problem"] = _said_of(f"orchestration/{job.file_path.name}", said)
                entry["when"] = job.schedules or [job.cron]

    if backup is not None and backup["supported"] and backup["nightly"]:
        add("backup", "Nightly backup", [f"every night at {backup['at']}"], on=backup["running"],
            timezone=zone_text(config.scheduler.timezone), next_run=backup["next"], problem=backup["problem"],
            description="A copy of the warehouse", last_run=backup.get("last"),
            last_status="success" if backup.get("last") else None)
    if live:
        add("live", "Live models", ["when new rows arrive"], on=live_running, description=", ".join(live))
    if config.database.backend == "ducklake":
        care = config.streaming.maintenance
        add("care", "DuckLake housekeeping",
            [f"every {_gap(care.flush_interval)}, {_gap(care.merge_interval)} and {_gap(care.checkpoint_interval)}"],
            description="Writes out waiting rows, joins small files, removes old snapshots")
    order = {"stream": 0, "job": 0, "report": 1}
    out.sort(key=lambda e: (order.get(e["kind"], 2), e["next_run"] or "~", e["name"]))
    return {"starts": out, "scheduler_runs": running, "last_runs": last}


def _gap(seconds: int) -> str:
    for size, word in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size and seconds % size == 0:
            n = seconds // size
            return f"{n} {word}{'s' if n != 1 else ''}"
    return f"{seconds} seconds"


def _said_of(where: str, said: list[str]) -> str | None:
    """What is wrong with ``where``, without its name in front."""
    for text in said:
        if text.startswith((f"{where}:", f"{where}.")):
            why = text.split(": ", 1)[-1]
            return why[:1].upper() + why[1:]
    return None

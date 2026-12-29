"""Job files: the data classes, discovering, saving and deleting them, and the runs table."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from havn.textio import read_project_text

from .plan import _validate_script_target
from .schedules import after_problem, after_which, is_valid_schedule, schedule_problem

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
    # None: not said. A load that fails with nobody watching is then tried again, see `tries_again`.
    retry: int | None = None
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
    # Unit tests before a model is built. None = the project's
    # `quality.unit_tests_before_build`, which is on unless turned off.
    unit_tests: bool | None = None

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


#: What a job that does not say ``retry`` does when a load fails at night: this many more tries, this many
#: seconds apart. A source that is away for a minute must not leave yesterday's numbers in the morning.
LOAD_RETRY, LOAD_RETRY_DELAY = 2, 60


def tries_again(job: Job, step_type: str, trigger: str) -> tuple[int, int]:
    """How many more times a failed step is tried, and the seconds between."""
    if job.retry is not None:
        return job.retry, job.retry_delay
    if step_type == "ingest" and trigger != "manual":
        return LOAD_RETRY, LOAD_RETRY_DELAY
    return 0, 0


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
            name = data.get("name", yml_file.stem)
            # YAML reads `off` and `yes` as true or false; the file is called what was meant.
            name = yml_file.stem if isinstance(name, bool) or name is None else str(name)
            if (taken := next((j.file_path.name for j in jobs if j.name == name), None)) is not None:
                # Runs, schedules and history go by name, so this one would never run.
                _skip(yml_file, f"the job name '{name}' is taken by orchestration/{taken}")
                continue
            jobs.append(Job(
                name=name,
                target=targets[0],
                targets=targets,
                resolve=data.get("resolve", "upstream"),
                cron=valid_schedules[0] if valid_schedules else "",
                schedules=valid_schedules,
                tags=[str(t) for t in tags if t],
                exclude=[str(x) for x in raw_exclude if x],
                enabled=data.get("enabled", True),
                notify=data.get("notify", []) or [],
                retry=None if data.get("retry") is None else int(data["retry"] or 0),
                retry_delay=int(data.get("retry_delay", 10) or 10),
                timeout_minutes=int(data.get("timeout_minutes", 60) or 60),
                description=data.get("description", "") or "",
                file_path=yml_file,
                full_refresh=_as_bool(data.get("full_refresh", True)),
                overlap=data.get("overlap"),
                catchup=data.get("catchup"),
                timezone=data.get("timezone"),
                unit_tests=None if data.get("unit_tests") is None else _as_bool(data["unit_tests"]),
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
# Save / delete
# ---------------------------------------------------------------------------


def setting_problem(data: dict) -> str | None:
    """What is wrong with the time zone or the channels in ``data``, or None."""
    from havn.engine.pipeline_alerts import CHANNELS
    from havn.engine.schedule_time import ScheduleTimezoneError, load_zone

    try:
        load_zone(data.get("timezone"))
    except ScheduleTimezoneError as e:
        return str(e)
    unknown = [str(n) for n in data.get("notify") or [] if str(n) not in (*CHANNELS, "none")]
    return f"there is no alert channel {unknown[0]!r}, only {', '.join(CHANNELS)} and none" if unknown else None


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
            raise ValueError(f"The schedule {sched!r} cannot be used: {schedule_problem(sched)}")
    now = discover_jobs(project_dir, problems=[])
    name = str(job_data.get("name", "job"))
    problem = after_problem(name, schedules, now)
    # One that was there already does not stand in the way of another change.
    if problem and not any(j.name == name and j.schedules == schedules for j in now):
        raise ValueError(f"The job cannot be saved: {problem}")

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

    out_data = {**job_data, "targets": targets, "schedules": schedules, "tags": tags, "exclude": exclusions}
    # Written only when off, so files stay as they were for the default.
    if "full_refresh" in out_data and _as_bool(out_data["full_refresh"]):
        out_data.pop("full_refresh")
    elif "full_refresh" in out_data:
        out_data["full_refresh"] = False

    if "unit_tests" in out_data and out_data["unit_tests"] is None:
        out_data.pop("unit_tests")

    path = orch_dir / f"{slug}.yml"
    # The file ends up holding exactly ``out_data``. When it already exists
    # it is edited in place rather than regenerated, so comments on keys that
    # stay survive; the write is atomic.
    from havn import yamlio

    with yamlio.edit_yaml(path, create=dict) as doc:
        leave_out_defaults(doc, out_data)
        one_key_each(out_data)
        yamlio.sync_mapping(doc, out_data)
    return path


#: What a job is without these keys.
_DEFAULTS = {"enabled": True, "retry_delay": 10, "timeout_minutes": 60, "full_refresh": True}


def leave_out_defaults(doc: dict, data: dict, **more: object) -> None:
    """Take out of ``data`` what holds without being said, unless the file ``doc`` says it already."""
    for key, value in {**_DEFAULTS, **more}.items():
        if key not in doc and key in data and data[key] == value:
            del data[key]


def one_key_each(data: dict) -> None:
    """Every fact once, and nothing empty: ``targets`` and ``schedules`` stand for ``target`` and ``cron``."""
    from havn import yamlio

    twice = [one for many, one in (("targets", "target"), ("schedules", "cron")) if many in data and one in data]
    empty = [key for key in ("schedules", "cron", "tags", "exclude", "notify", "description") if key in data and not data[key]]
    for key in dict.fromkeys(twice + empty):
        yamlio.delete_key(data, key)


def point_after_at(project_dir: Path, old: str, new: str) -> None:
    """Let the jobs that start after job ``old`` start after ``new``, which has taken its place."""
    from havn import yamlio

    for job in discover_jobs(project_dir, problems=[]):
        moved = [f"after {new}" if after_which(s) == old else s for s in job.schedules]
        if moved == job.schedules or job.name == new:
            continue
        with yamlio.edit_yaml(job.file_path) as doc:
            yamlio.set_value(doc, "schedules", list(dict.fromkeys(moved)))
            one_key_each(doc)


def delete_job(project_dir: Path, name: str) -> bool:
    """Delete a job YAML file."""
    job = _find_job(project_dir, name)
    if job and job.file_path.exists():
        job.file_path.unlink()
        return True
    return False

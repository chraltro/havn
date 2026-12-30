"""Meeting reports that are drafted by a job.

A schedule is an ordinary job in ``orchestration/``: it loads the sources,
builds the answers' models, and names the schedule under ``after:``. When the
job has ended, however it ended, :func:`after_job` makes a draft for the
period that has just closed, with texts drafted by the language model when
there is one. The job file holds ids and times only; what the
report contains is in ``_havn.meeting_schedules``.
"""

from __future__ import annotations

import datetime as _dt
import logging
from pathlib import Path

from havn.engine import meeting_store as store
from havn.engine.wizard import answers, meeting, periods, report_layout, report_tiles

logger = logging.getLogger("havn.wizard.meeting")

#: The kind of an ``after:`` entry (see ``orchestration.AFTER_JOB``).
AFTER = "meeting_report"
#: The scheduler writes its heartbeat about every minute.
SILENT_AFTER = _dt.timedelta(minutes=5)


def cron(period_kind: str, day: int, hour: int) -> str:
    months = "1,4,7,10" if period_kind == "quarter" else "*"
    return f"0 {hour} {day} {months} *"


def create(conn, project_dir: Path, config, *, title: str, company: str, period_kind: str, chosen: list[str], day: int,
           hour: int, user: str, locale: str | None = None) -> dict:
    """Write the job and the schedule it belongs to. Raises ValueError when there is nothing to build."""
    from havn.engine.orchestration import delete_job, save_job
    from havn.engine.wizard.flows.new_question import DEFAULT_TIMEZONE, workspace_timezone

    targets = _targets(project_dir, chosen, conn)
    if not targets:
        raise ValueError("none of the answers has a model to build")
    sid = store.new_schedule_id()
    name = f"simple-report-{sid}"
    job = {"name": name, "description": "Loads the sources of a meeting report in the simple view and drafts it",
           "targets": targets, "resolve": "upstream", "schedules": [cron(period_kind, day, hour)],
           "after": [f"{AFTER}:{sid}"]}
    if workspace_timezone(config) is None:
        job["timezone"] = DEFAULT_TIMEZONE
    save_job(project_dir, job)
    try:
        return store.create_schedule(conn, sid, title=title, company=company, period_kind=period_kind, answers=chosen,
                                     day=day, hour=hour, job=name, created_by=user, locale=locale)
    except Exception:
        delete_job(project_dir, name)
        raise


def _targets(project_dir: Path, chosen: list[str], conn=None) -> list[str]:
    """The scripts that load the answers' sources, then the models the answers read."""
    from havn.engine.ingest_sources import project_sources

    scripts: list[str] = []
    models: list[str] = []
    for slug in chosen:
        if report_tiles.is_tile(slug):
            models += [m for m in report_tiles.relations(conn, project_dir, slug) if m.startswith("gold.")] if conn else []
            continue
        try:
            a = answers.load_answer(project_dir, slug)
        except KeyError:
            continue
        sources = {str(s).lower() for s in a.get("sources") or []}
        scripts += [str(e["script"]) for _, e in sorted(project_sources(project_dir).items())
                    if any(f"landing.{t}".lower() in sources for t in e.get("tables") or [])]
        models += [m for m in a.get("models") or [] if m.startswith("gold.")]
    return list(dict.fromkeys(scripts + models))


def delete(conn, project_dir: Path, schedule: dict) -> None:
    """Stop drafting. The reports already made stay."""
    from havn.engine.orchestration import delete_job

    delete_job(project_dir, schedule["job"])
    store.delete_schedule(conn, schedule["id"])


def next_run(project_dir: Path, config, schedule: dict) -> str | None:
    """When the next draft is made; None when its job is gone or turned off."""
    from havn.engine.orchestration import _find_job, after_which
    from havn.engine.schedule_time import ScheduleTimezoneError, load_zone, next_fire
    from havn.engine.wizard.flows.new_question import workspace_timezone

    job = _find_job(project_dir, schedule["job"])
    if job is None or not job.enabled or not job.schedules:
        return None
    try:
        zone = load_zone(job.timezone or workspace_timezone(config))
    except ScheduleTimezoneError:
        return None
    fires = [f for f in (next_fire(s, _dt.datetime.now(_dt.timezone.utc), zone) for s in job.schedules if not after_which(s)) if f]
    return min(fires).isoformat(timespec="seconds") if fires else None


def scheduler_runs(conn) -> bool:
    """Whether a scheduler has been heard from lately. ``havn serve`` starts one only with ``--schedule``."""
    from havn.engine.schedule_history import last_heartbeat

    seen = last_heartbeat(conn)
    return seen is not None and _dt.datetime.now(_dt.timezone.utc) - seen < SILENT_AFTER


def after_job(conn, project_dir: Path, schedule_id: str, result) -> None:
    """Make the draft, or say on the one already made how the load went."""
    from havn.config import load_project
    from havn.engine.semantic import load_metrics

    schedule = store.get_schedule(conn, schedule_id)
    if schedule is None:
        logger.warning("Job %s drafts a report for a schedule that is gone", result.job_name)
        return
    config = load_project(project_dir)
    p = periods.last_closed(schedule["period_kind"], meeting.workspace_today(config))
    metrics, _ = load_metrics(project_dir)
    for slug in (s for s in schedule["answers"] if not report_tiles.is_tile(s)):
        try:
            meeting.current_checks(conn, project_dir, answers.load_answer(project_dir, slug), metrics)
        except Exception:  # noqa: BLE001 - the draft shows which answers cannot be read
            logger.warning("Answer %s was not checked for the report", slug, exc_info=True)
    made = store.find_scheduled(conn, schedule_id, p.kind, p.start)
    if made is None or made["period_end"] != p.end:
        made = store.create_report(conn, title=schedule["title"], company=schedule["company"], period_kind=p.kind,
                            period_start=p.start, period_end=p.end, answers=schedule["answers"],
                            created_by=schedule["created_by"], schedule_id=schedule_id, refresh_status=result.status,
                            choices=report_layout.lasting(store.newest_choices(conn, schedule_id)))
    elif made["prepared_at"] is None:
        store.set_refresh(conn, made["id"], result.status)
    else:
        return
    # After a load that failed the figures are not the ones the report is to have.
    if result.status == "success":
        _draft_texts(conn, project_dir, config, store.get_report(conn, made["id"]), schedule, metrics)


def _draft_texts(conn, project_dir: Path, config, report: dict, schedule: dict, metrics: dict) -> None:
    """Have the texts drafted as whoever made the schedule sees the figures. The report stands without them."""
    from contextlib import nullcontext
    from types import SimpleNamespace

    from havn.engine.wizard import meeting_text
    from havn.engine.wizard.config import load_wizard_config, provider_for

    user = account(conn, schedule["created_by"])
    if user is None or not meeting_text.available(config):
        return
    locale = schedule["locale"] or load_wizard_config(config).locale
    try:
        meeting_text.write(report, metrics, user, config=config, project_dir=project_dir, locale=locale,
                           read=lambda: nullcontext(conn), write_to=lambda: nullcontext(conn),
                           provider=lambda tier: provider_for(tier, config),
                           session=SimpleNamespace(user=user["username"], id=None, locale=locale))
    except Exception as e:  # noqa: BLE001
        # The type only: a message can quote a value.
        logger.warning("No texts were drafted for the report: %s", type(e).__name__)


def account(conn, username: str) -> dict | None:
    """The account a schedule reads as; None when it is gone, or may not write any more."""
    from havn.engine.auth import has_any_users, has_permission, list_users

    if not has_any_users(conn):
        return {"username": username, "role": "admin"}
    found = next((u for u in list_users(conn) if u["username"] == username), None)
    return found if found and has_permission(found["role"], "write") else None

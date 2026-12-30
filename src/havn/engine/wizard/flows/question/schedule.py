"""When an answer is worked out again: its jobs, and the loads it waits for."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

import yaml

from havn.engine.orchestration import delete_job, discover_jobs, point_after_at, preview_plan, save_job
from havn.engine.schedule_time import ScheduleTimezoneError, load_zone, zone_label
from havn.engine.wizard.flows import Answer, Ctx, Go, WizardProblem
from havn.engine.wizard.flows.new_source import source_label
from havn.engine.wizard.flows.question.files import commit_answer, job_slug, note_uncommitted
from havn.engine.wizard.flows.question.shared import SCHEDULES, joined_with_and, models_here
from havn.engine.wizard.flows.spreadsheet import CONNECTOR
from havn.engine.wizard.plans import plan as plans
from havn.engine.wizard.saved import answers
from havn.engine.wizard.steps import action, make_step

logger = logging.getLogger("havn.wizard")

#: The zone the simple view schedules in when the workspace names none. The
#: scheduler's own default is server local time, which on a hosted server is
#: usually UTC: a "06:00" refresh would run at 07:00 or 08:00 in Norway.
DEFAULT_TIMEZONE = "Europe/Oslo"


def workspace_timezone(config) -> str | None:
    """``scheduler.timezone`` from project.yml as written, or None when unset."""
    zone = getattr(getattr(config, "scheduler", None), "timezone", None)
    if zone is None:
        return None
    return str(zone).strip() or None


def schedule_timezone(config) -> str:
    """The zone wizard schedules run in, as shown to the user.

    ``local`` shows the server's zone abbreviation. A name the scheduler cannot
    load is shown as written: ``havn validate`` reports it, and the scheduler
    refuses to start until it is fixed.
    """
    zone = workspace_timezone(config) or DEFAULT_TIMEZONE
    try:
        tz = load_zone(zone)
    except ScheduleTimezoneError:
        return zone
    if tz is None:
        return datetime.now().astimezone().tzname() or "local"
    return zone_label(tz)


def after_confirm(ctx: Ctx) -> str:
    """Join the schedule the sources have. A source without one is loaded every morning, and the page that says so can change it."""
    files, others = _files_among(ctx)
    often = "manual" if files and not others else "daily"
    try:
        _put_on_schedule(ctx, next(c for sid, _, c in SCHEDULES if sid == often), keep=True)
    except WizardProblem:
        logger.warning("No job for answer %s", ctx.data["answer_slug"], exc_info=True)
        commit_answer(ctx, "Answer")
        return "schedule"
    commit_answer(ctx, "Answer")
    return "question_done"


def _put_on_schedule(ctx: Ctx, cron: str | None, *, keep: bool) -> None:
    names = save_jobs(ctx, cron, keep=keep)
    answers.update_answer(ctx.rt.project_dir, ctx.data["answer_slug"], job=names[0] if len(names) == 1 else names)
    ctx.data["jobs"] = names


def _jobs_there(ctx: Ctx) -> dict[str, dict]:
    """The answer's jobs by name, as they are saved; empty for one that is not there yet."""
    out = {}
    for name in _job_targets(ctx):
        path = ctx.rt.project_dir / "orchestration" / f"{job_slug(name)}.yml"
        out[name] = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}) if path.is_file() else {}
    return out


def cron_now(ctx: Ctx) -> tuple[str | None, str | None]:
    """``(id, cron)`` of the schedule the answer's jobs have in common. No id for one set some other way."""
    crons = {tuple(j.get("schedules") or ([j["cron"]] if j.get("cron") else [])) for j in _jobs_there(ctx).values() if j}
    if len(crons) != 1:
        return None, None
    cron = next(iter(crons))
    known = next((sid for sid, _, c in SCHEDULES if (c,) == cron or (c is None and not cron)), None)
    return known, cron[0] if cron else None


def names_of_sources(ctx: Ctx) -> str:
    """The names of the sources the answer's job loads, also for the other answers in it, with the ones an engineer set up."""
    from havn.engine.wizard.flows.new_source import connections, source_label

    known = connections(ctx.rt.project_dir)
    scripts = {t for job in _jobs_there(ctx).values() for t in job.get("targets") or []}
    names = {n for n, entry in known.items() if str(entry.get("script")) in scripts} | set(_feeding(ctx))
    return joined_with_and(ctx, [*(source_label(n, known[n], ctx.locale) for n in sorted(names)),
                      *(Path(s).stem.removeprefix("connector_").replace("_", " ") for s in _unknown_scripts(ctx))])


def _unknown_scripts(ctx: Ctx) -> list[str]:
    """The ingest scripts a job for the answer's models runs that no source of the simple view owns."""
    from havn.engine.transform.discovery import build_dag
    from havn.engine.wizard.flows.new_source import connections

    own = {str(e.get("script")) for e in connections(ctx.rt.project_dir).values()}
    steps = preview_plan(plans.gold_models(ctx.data["plan"]), build_dag(models_here(ctx)), ctx.rt.project_dir, resolve="upstream")["steps"]
    return [str(s["target"]) for s in steps if s["type"] == "ingest" and str(s["target"]) not in own]


def _files_among(ctx: Ctx) -> tuple[list[str], bool]:
    """The names of the sources that are files somebody uploaded, and whether there are others too."""
    feeding = _feeding(ctx)
    files = [source_label(n, e, ctx.locale) for n, e in feeding.items() if e.get("connector") == CONNECTOR]
    return files, len(files) < len(feeding) or bool(_unknown_scripts(ctx))


def _schedule_concerns(ctx: Ctx) -> str | None:
    """What stands under the question: which sources it is about, and that a file changes only when somebody uploads a new one."""
    files, others = _files_among(ctx)
    if files and not others:
        return ctx.t("schedule.from_file", files=joined_with_and(ctx, files))
    fed_by = names_of_sources(ctx)
    lines = [ctx.t("schedule.concerns", sources=fed_by)] if fed_by else []
    if files:
        lines.append(ctx.t("schedule.also_file", files=joined_with_and(ctx, files)))
    return " ".join(lines) or None


def schedule_step(ctx: Ctx) -> dict:
    from havn.engine.wizard.meetings.meeting_schedule import scheduler_runs

    zone = schedule_timezone(ctx.rt.config())
    options = [{"id": sid, "label": ctx.t(key)} for sid, key, _ in SCHEDULES]
    files, others = _files_among(ctx)
    selected = "manual" if files and not others else "daily"
    if ctx.data.get("reschedule"):
        selected = cron_now(ctx)[0] or "as_is"
        if selected == "as_is":
            options.append({"id": "as_is", "label": ctx.t("schedule.as_is")})
    with ctx.rt.read_cursor() as cur:
        runs = scheduler_runs(cur)
    fed_by = names_of_sources(ctx)
    return make_step(
        "schedule", "schedule", ctx.t("schedule.title_of", sources=fed_by) if fed_by else ctx.t("schedule.title"),
        body=_schedule_concerns(ctx),
        props={"options": options, "selected": selected, "timezone": zone, "scheduler_runs": runs},
        actions=[action("save", ctx.t("schedule.save"), "primary")],
    )


def schedule_handle(ctx: Ctx, answer: Answer) -> Go:
    cron = next((c for sid, _, c in SCHEDULES if sid == answer.values["selected"]), None)
    note_uncommitted(ctx)
    # One of two sources may have a schedule already. Only the user changes that, by asking to.
    _put_on_schedule(ctx, cron, keep=not ctx.data.get("reschedule") or answer.values["selected"] == "as_is")
    commit_answer(ctx, "When it is loaded")
    return Go("question_done")


def _feeding(ctx: Ctx) -> dict[str, dict]:
    """The connections whose tables the answer is calculated from."""
    from havn.engine.wizard.flows.new_source import connections

    sources = {s.lower() for s in ctx.data.get("sources") or []}
    return {name: entry for name, entry in sorted(connections(ctx.rt.project_dir).items())
            if any(f"landing.{t}".lower() in sources for t in entry.get("tables") or [])}


def _own_jobs(ctx: Ctx) -> list:
    """The jobs that keep answers up to date. A meeting report's and an export's job have a time and a purpose of their own."""
    return [j for j in discover_jobs(ctx.rt.project_dir, problems=[])
            if j.name.startswith("simple-") and not j.after and not any(t.startswith("export/") for t in j.targets)]


def _builds(ctx: Ctx, targets: list[str], dag: list) -> set[str]:
    """Everything a job with these targets loads and builds."""
    return {s["target"] for s in preview_plan(targets, dag, ctx.rt.project_dir, resolve="upstream")["steps"]}


def _job_targets(ctx: Ctx) -> dict[str, list[str]]:
    """The one job that keeps the answer up to date, and what it loads first.

    The job the answer has, or the one that builds most of what the answer
    stands on already, so that no table is built twice in a night. Only an
    answer that shares nothing with the others gets a job of its own.
    """
    from havn.engine.transform.discovery import build_dag

    scripts = [str(entry["script"]) for entry in _feeding(ctx).values()]
    there = {j.name: j for j in _own_jobs(ctx)}
    given = ctx.data.get("jobs") or ctx.data.get("job") or []
    for name in [given] if isinstance(given, str) else given:
        if name in there:
            return {name: scripts}
    dag = build_dag(models_here(ctx))
    needs = _builds(ctx, scripts + plans.gold_models(ctx.data["plan"]), dag)
    shared = {name: len(needs & _builds(ctx, job.targets, dag)) for name, job in there.items()}
    # Before one that only loads a source: that one keeps its own time.
    best = max(shared, key=lambda name: (shared[name], any(not t.startswith("ingest/") for t in there[name].targets), name), default=None)
    if best is not None and shared[best]:
        return {best: scripts}
    feeding = next(iter(_feeding(ctx)), None)
    return {f"simple-{feeding or ctx.data['answer_slug']}": scripts}


def _gather(ctx: Ctx, home: str, gold: list[str]) -> None:
    """Take out of the other jobs what ``home`` builds now.

    A job that loads one of the same sources and is run in the same way goes
    into ``home`` whole. One with a time of its own stays, without this answer.
    """
    project_dir = ctx.rt.project_dir

    def read(job) -> dict:
        return yaml.safe_load(job.file_path.read_text(encoding="utf-8")) or {}

    def how(raw: dict) -> dict:
        return {k: v for k, v in raw.items() if k not in ("name", "target", "targets", "cron")}

    jobs = {j.name: j for j in _own_jobs(ctx)}
    mine = read(jobs[home])
    targets = list(mine["targets"])
    for name, job in jobs.items():
        if name == home:
            continue
        raw = read(job)
        loads = {t for t in job.targets if t.startswith("ingest/")}
        if loads & set(targets) and how(raw) == how(mine):
            targets += [t for t in job.targets if t not in targets]
            targets.sort(key=lambda t: not t.startswith("ingest/"))
            save_job(project_dir, {**mine, "targets": targets})
            delete_job(project_dir, name)
            point_after_at(project_dir, name, home)
            for a in answers.list_answers(project_dir):
                has = a.get("job")
                if name in (has if isinstance(has, list) else [has]):
                    answers.update_answer(project_dir, a["slug"], job=home)
        elif set(job.targets) & set(gold) and mine.get("schedules"):
            save_job(project_dir, {**raw, "targets": [t for t in job.targets if t not in gold] or job.targets})


def save_jobs(ctx: Ctx, cron: str | None, *, keep: bool = False) -> list[str]:
    """Put the answer's gold models in the job that builds what they stand on.

    An existing job keeps its targets and gains the new ones; the schedule picked last wins, or with ``keep`` the one it has. ``preview_plan`` must put the
    ingest script before the models, or nothing is saved.
    """
    from havn.engine.transform.discovery import build_dag

    rt = ctx.rt
    gold = plans.gold_models(ctx.data["plan"])
    dag = build_dag(models_here(ctx))
    workspace = workspace_timezone(rt.config())
    there = _jobs_there(ctx)
    written: list[str] = []
    for job_name, targets in _job_targets(ctx).items():
        existing = there[job_name]
        for t in list(existing.get("targets") or []) + gold:
            if t not in targets:
                targets.append(t)
        # What is loaded comes before what is built from it.
        targets.sort(key=lambda t: not t.startswith("ingest/"))
        preview = preview_plan(targets, dag, rt.project_dir, resolve="upstream")
        kinds = [s["type"] for s in preview["steps"]]
        if "ingest" in targets[0] and ("ingest" not in kinds or "transform" not in kinds
                                       or kinds.index("ingest") > kinds.index("transform")):
            raise WizardProblem(ctx.t("problem.run_failed", message="the job would not load the data first"))
        job = {k: v for k, v in existing.items() if k not in ("target", "cron", "schedules")}
        has = list(existing.get("schedules") or ([existing["cron"]] if existing.get("cron") else []))
        job.update({"name": job_name, "targets": targets, "resolve": "upstream",
                    "schedules": has if keep and existing else [cron] if cron else []})
        # A job inherits scheduler.timezone when the workspace sets one; a zone
        # already on the job (an engineer's choice) is kept.
        if workspace is None and not job.get("timezone"):
            job["timezone"] = DEFAULT_TIMEZONE
        save_job(rt.project_dir, job)
        _gather(ctx, job_name, gold)
        written.append(job_name)
    return written

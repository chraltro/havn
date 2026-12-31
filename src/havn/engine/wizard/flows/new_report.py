"""Flow ``new_report``: the meeting report someone describes in a sentence.

describe → proposing (→ clarify → planning) → setup → building → report_done.
One model call chooses the period, the title and the numbers from what the
user wrote. A number there is no answer for gets a plan the way
``new_dashboard`` does it. The user sees all of it in the form a report is
otherwise made with, changes what they like, and only then is anything built.
Then the missing answers are made, the report is created, and its texts are
drafted when there is a model that may have the figures. A number that cannot
be had is named with the reason.
"""

from __future__ import annotations

import datetime as _dt
import logging
from typing import Any

from havn.engine import meeting_store as store
from havn.engine.ai.spec import spec_of
from havn.engine.utils import error_place
from havn.engine.wizard import jobs, prompts
from havn.engine.wizard.dashboards import dashboard_sets
from havn.engine.wizard.flows import Answer, Ctx, Flow, Go, State, WizardProblem, new_dashboard, register_flow
from havn.engine.wizard.flows.draft_report import draft
from havn.engine.wizard.flows.new_dashboard import SAVED
from havn.engine.wizard.flows.question import asking, files, planning, shared
from havn.engine.wizard.llm import CapReached
from havn.engine.wizard.meetings import meeting, meeting_text
from havn.engine.wizard.meetings.meeting_text import period_words
from havn.engine.wizard.numbers import periods
from havn.engine.wizard.steps import action, make_step

logger = logging.getLogger("havn.wizard")


def _describe_step(ctx: Ctx) -> dict:
    if not shared.columns_by_relation(ctx) and not planning.model_columns(ctx, ""):
        return make_step(
            "describe", "message", ctx.t("report.describe"), props={"tone": "info", "text": ctx.t("report.nothing")},
            actions=[action("connect", ctx.t("goal.connect"), "primary"),
                     action("home", ctx.t("action.home"), "quiet", href="/simple")])
    return make_step(
        "describe", "choice", ctx.t("report.describe"),
        props={"options": [], "multiple": False, "selected": [], "text": ctx.data.get("typed")},
        actions=[action("by_hand", ctx.t("report.by_hand"), "secondary", href="/simple/reports/new"),
                 action("continue", ctx.t("report.propose"), "primary")],
        free_text={"enabled": True, "placeholder": ctx.t("report.describe_placeholder")},
        error=ctx.data.pop("notice", None),
    )


def _describe_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    if answer.action == "connect":
        return Go("@session", session=flows.create(ctx.rt, "new_source", ctx.user, ctx.locale))
    ctx.data.clear()
    ctx.data["typed"] = answer.text
    return Go("proposing")


# ---------------------------------------------------------------------------
# proposing
# ---------------------------------------------------------------------------


def _offered(ctx: Ctx) -> dict[str, dict]:
    """The items of :func:`new_dashboard.offered_tiles`, without the shapes a dashboard shows them in."""
    return new_dashboard.offered_tiles(ctx)


def _progress_step(state: str):
    return lambda ctx: make_step(state, "progress", ctx.t("report.proposing"), props={"tasks": []})


def _proposing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    handle.task("propose_report", "running")
    offered, columns = new_dashboard.reusable(ctx, _offered(ctx),
                                              str(ctx.data.get("typed") or "")), shared.columns_by_relation(ctx)
    known = shared.sources_behind(ctx, columns)
    today = meeting.workspace_today(ctx.rt.config())
    choices = {p.id: p for p in periods.period_choices(today)}
    payload = {
        "text": ctx.data.get("typed") or "",
        "locale": ctx.locale,
        "today": today.isoformat(),
        "periods": [{"id": k, "is": meeting_text.period_words(p, ctx.locale)} for k, p in choices.items()],
        "tables": [{"table": t, "source": known.name(known.source_of[t], ctx.locale), "columns": sorted(columns[t])}
                   for t in sorted(columns)] + planning.model_columns(ctx, str(ctx.data.get("typed") or "")),
        "items": [{"id": k, "title": v["title"], "description": v["description"], "unit": v["unit"], "per": next(iter(v["steps"]), None)}
                  for k, v in offered.items()],
    }
    try:
        raw = shared.call_model(ctx, "plan_report", prompts.PLAN_REPORT, payload, prompts.PLAN_REPORT_SCHEMA,
                                      "builder")
    except WizardProblem as e:
        ctx.data["notice"] = ctx.t("report.cap" if isinstance(e, CapReached) else "report.no_model")
        return "describe"
    handle.task("propose_report", "done")
    wanted = [i for i in raw.get("items") or [] if isinstance(i, dict)]
    if raw.get("period") in choices:
        # The report is about one period, and an answer that has none of it says nothing in it.
        about = choices[raw["period"]]
        wanted = [{**i, "from": about.start, "to": about.end - _dt.timedelta(days=1)} for i in wanted]
    got = dashboard_sets.clean_proposal({"title": raw.get("title"), "tiles": wanted}, offered, prompts.MAX_NEW_TILES)
    if not got["items"]:
        ctx.data["notice"] = ctx.t("report.no_match")
        return "describe"
    period, asked = raw.get("period"), " ".join(str(raw.get("other_period") or "").split())
    ctx.data.update({
        "title": got["title"] or ctx.t("report.title"), "items": got["items"], "no_room": got["suggestions"],
        "period": period if period in choices else periods.last_closed("month", today).id,
        # Said on the form: a period the user did not choose must not pass for theirs.
        "period_note": None if period in choices else ("other_period" if asked else "no_period"),
        "period_asked": asked,
    })
    return _plan_new(ctx, handle)


def _plan_new(ctx: Ctx, handle: jobs.JobHandle) -> str:
    new_dashboard.write_plans(ctx, handle, shared.columns_by_relation(ctx))
    if asked := next((i["ask"] for i in ctx.data["items"] if i.get("ask")), None):
        ctx.data["pending_question"] = asked
        return "clarify"
    if all(i.get("why") for i in ctx.data["items"]):
        ctx.data["notice"] = " ".join([ctx.t("report.cannot"),
                                       *(new_dashboard.named_tile(i) for i in ctx.data["items"])])
        return "describe"
    return "setup"


# ---------------------------------------------------------------------------
# setup
# ---------------------------------------------------------------------------


def _setup_step(ctx: Ctx) -> dict:
    offered = _offered(ctx)
    with ctx.rt.read_cursor() as cur:
        saved = {SAVED + a["slug"]: a for a in meeting.offered_answers(ctx.rt.project_dir, ctx.locale, cur)}
    rows: list[dict] = []
    for i in ctx.data["items"]:
        if i["id"] in saved:
            a = saved[i["id"]]
            rows.append({**a, "slug": i["id"], "selected": not a["failed"]})
        elif i.get("plan"):
            timed = bool(spec_of(i["plan"]["answer"]).grain)
            rows.append(_row(i["id"], i["title"], timed,
                             new_dashboard.how_measured(ctx, i)))
        elif i["id"] in offered:
            o = offered[i["id"]]
            rows.append(_row(i["id"], o["title"], bool(o["steps"]), o["description"]))
    chosen = {r["slug"] for r in rows}
    rows += [{**a, "slug": k, "selected": False} for k, a in saved.items() if k not in chosen]
    choices = periods.period_choices(meeting.workspace_today(ctx.rt.config()))
    return make_step(
        "setup", "report_setup", ctx.t("report.setup"),
        props={
            "title": ctx.data["title"], "company": _company(ctx), "period": ctx.data["period"],
            "periods": [p.to_dict() for p in choices], "answers": rows, "asked": ctx.data.get("typed"),
            "period_note": _period_note(ctx),
            "notes": [ctx.t("report.no_room", question=q) for q in ctx.data.get("no_room") or []],
            "cannot": [{"title": i["title"], "why": shared.as_sentence(i["why"])}
                       for i in ctx.data["items"] if i.get("why")],
        },
        actions=[action("create", ctx.t("report.make"), "primary"),
                 {**action("change", ctx.t("dashboard.rewrite"), "secondary"), "skip_values": True}],
    )


def _row(item: str, title: str, timed: bool, how: str) -> dict:
    return {"slug": item, "title": title, "kind": "period" if timed else "as_of", "split": False, "failed": False,
            "selected": True, "how": how}


def _period_note(ctx: Ctx) -> str | None:
    if not ctx.data.get("period_note"):
        return None
    period = period_words(periods.parse_period(ctx.data["period"]), ctx.locale)
    return ctx.t(f"report.{ctx.data['period_note']}", asked=ctx.data.get("period_asked"), period=period)


def report_company(project_dir, fallback: str) -> str:
    """Whose report it is: the company the connected books belong to when they all name one, else ``fallback``."""
    from havn.engine.wizard.flows.new_source import connections

    names = {" ".join(str((entry.get("company") or {}).get("name") or "").split()) for entry in connections(project_dir).values()}
    names.discard("")
    return names.pop() if len(names) == 1 else fallback


def _company(ctx: Ctx) -> str:
    return report_company(ctx.rt.project_dir, getattr(ctx.rt.config(), "name", None) or ctx.rt.project_dir.name)


def _setup_handle(ctx: Ctx, answer: Answer) -> Go:
    if answer.action == "change":
        return Go("describe")
    v = answer.values
    if len(v["answers"]) > meeting.MAX_ANSWERS:
        return Go("setup", error=ctx.t("field.choose_max", max=meeting.MAX_ANSWERS))
    known = {i["id"]: i for i in ctx.data["items"]}
    ctx.data.update({
        "title": v["title"] or ctx.t("report.title"), "company": v["company"] or _company(ctx), "period": v["period"],
        "period_note": None, "items": [known.get(k) or {"id": k} for k in v["answers"]],
    })
    return Go("building")


# ---------------------------------------------------------------------------
# building
# ---------------------------------------------------------------------------


def _building_step(ctx: Ctx) -> dict:
    return make_step("building", "progress", ctx.data["title"], props={"tasks": []})


def _building_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    """Build what is missing, create the report with everything that stands, and have its texts drafted."""
    drafting = meeting_text.available(ctx.rt.config())
    items, failed = new_dashboard.build_missing(
        ctx, handle, {"report": "task.report", **({"draft": "task.draft"} if drafting else {})})
    if asked := next((i["ask"] for i in ctx.data["items"] if i.get("ask")), None):
        # A plan had to be repaired, and only the user can say how. What was made is an answer by now.
        ctx.data["pending_question"] = asked
        return "clarify"
    if not items:
        raise WizardProblem(ctx.t("dashboard.none_built") + "".join(f" {new_dashboard.named_tile(f)}" for f in failed))
    handle.task("report", "running")
    if not ctx.data.get("report"):  # there is one when the server restarted while the texts were being drafted
        p = periods.parse_period(ctx.data["period"])
        with ctx.rt.write_cursor() as cur:
            made = store.create_report(
                cur, title=ctx.data["title"], company=ctx.data["company"], period_kind=p.kind, period_start=p.start,
                period_end=p.end, answers=[i["id"].removeprefix(SAVED) for i in items], created_by=shared.user_of(ctx))
            # What the texts are to be about, now and when they are written again.
            store.change_drafts(cur, made["id"], lambda d: {**d, "asked": ctx.data.get("typed") or ""})
        ctx.data.update({"report": made["id"], "failed": failed})
        handle.checkpoint(report=made["id"], failed=failed, items=ctx.data["items"])
    handle.task("report", "done")
    if drafting:
        _draft(ctx, handle, ctx.data["report"])
    return "report_done"


def _draft(ctx: Ctx, handle: jobs.JobHandle, report_id: str) -> None:
    """The report stands without its texts, so nothing that goes wrong with them is a problem of the report."""
    handle.task("draft", "running")
    try:
        written = draft(ctx, report_id, None, handle.check)
    except jobs.JobCancelled:
        raise
    except Exception as e:  # noqa: BLE001
        why = e.message if isinstance(e, WizardProblem) else ctx.t("draft.none")
        logger.warning("No texts were drafted for the report: %s", error_place(e))
        handle.task("draft", "failed", why)
    else:
        handle.task("draft", "done" if written else "failed", None if written else ctx.t("draft.none"))


def _done_step(ctx: Ctx) -> dict:
    failed, href = ctx.data.get("failed") or [], f"/simple/reports/{ctx.data['report']}"
    props: dict[str, Any] = {"tone": "success", "text": ctx.t("draft.done"), "forward": href}
    if failed:
        props = {"tone": "problem", "text": ctx.t("report.done_without"),
                 "details": "\n".join(map(new_dashboard.named_tile, failed))}
    return make_step("report_done", "message", ctx.data["title"], props=props,
                     actions=[action("home", ctx.t("action.home"), "quiet", href="/simple"),
                              action("open", ctx.t("report.open"), "primary", href=href)])


def _planning_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    return _plan_new(ctx, handle)


FLOW = register_flow(Flow(
    kind="new_report",
    start="describe",
    total=3,
    permissions=("write", "execute"),
    forbidden_key="needs_editor",
    identifiers=shared.known_identifiers,
    abandon=files.undo_build,
    states={
        "describe": State("describe", _describe_step, _describe_handle, index=1),
        "proposing": State("proposing", _progress_step("proposing"), job=_proposing_job,
                           tasks=lambda ctx: [("propose_report", "task.propose_report")], index=2),
        "clarify": State("clarify", asking.clarify_step, new_dashboard.clarify_handle, index=2),
        "planning": State("planning", _progress_step("planning"), job=_planning_job, index=2),
        "setup": State("setup", _setup_step, _setup_handle, index=2),
        "building": State("building", _building_step, job=_building_job, index=3),
        "report_done": State("report_done", _done_step, terminal=True),
    },
))

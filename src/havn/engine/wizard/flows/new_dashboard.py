"""Flow ``new_dashboard``: a dashboard from a ready set or from one sentence.

pick (→ proposing → proposal) → building → dashboard_done, with problem. A
ready set never calls a model. A sentence is one model call that sees the
names, titles and descriptions of the ready questions and the saved answers,
and returns which of them to use; plain code holds that against what was
offered and the user approves it. The answers a dashboard is missing are then
built one after another by the code ``new_question`` builds a ready question
with, each with its own checks. One that fails is taken back and named, and
the rest carry on.
"""

from __future__ import annotations

import logging
from typing import Any

from havn.engine.dashboards import forms, store
from havn.engine.wizard import dashboard_sets, jobs
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows import (
    Answer,
    Ctx,
    Flow,
    Go,
    State,
    WizardProblem,
    new_question,
    register_flow,
)
from havn.engine.wizard.runtime import GateBusyError
from havn.engine.wizard.steps import action, make_step

logger = logging.getLogger("havn.wizard")

READY, SAVED = "ready:", "answer:"
MAX_OFFERED = 60


# ---------------------------------------------------------------------------
# What there is to choose from
# ---------------------------------------------------------------------------


def _saved_by_question(ctx: Ctx) -> dict[str, dict]:
    """The answer each ready question already has here, by the question's id."""
    from havn.engine.wizard import answers

    out: dict[str, dict] = {}
    for a in answers.list_answers(ctx.rt.project_dir):
        kind, _, question = str(a.get("origin") or "").partition(":")
        if kind == "playbook":
            out[question] = a
    return out


def _offered(ctx: Ctx) -> dict[str, dict]:
    """Everything a dashboard can hold, by id: saved answers, and ready questions without an answer yet."""
    from havn.engine.wizard import answers

    out: dict[str, dict] = {}
    for a in answers.list_answers(ctx.rt.project_dir):
        if not isinstance(a.get("spec"), dict):
            continue
        out[SAVED + a["slug"]] = {"title": pick(a.get("title"), ctx.locale) or a["slug"],
                                  "description": pick(a.get("summary"), ctx.locale) or "",
                                  "forms": forms.forms_for(a), "form": forms.default_form(a)}
    saved = _saved_by_question(ctx)
    for pb in new_question._eligible(ctx, new_question._workspace(ctx)):
        if pb.id not in saved:
            shape = pb.plan["answer"]
            out[READY + pb.id] = {"title": pick(pb.plan.get("title"), ctx.locale),
                                  "description": pick(pb.plan.get("summary"), ctx.locale) or "",
                                  "forms": forms.forms_for(shape), "form": forms.default_form(shape)}
    return dict(list(out.items())[:MAX_OFFERED])


def _set_items(ctx: Ctx, offered: dict[str, dict]) -> list[tuple[dashboard_sets.ReadySet, list[dict]]]:
    """The ready sets this workspace has the data for, as items of ``offered``."""
    where = {k.removeprefix(READY): k for k in offered if k.startswith(READY)}
    for question, a in _saved_by_question(ctx).items():
        if SAVED + a["slug"] in offered:
            where[question] = SAVED + a["slug"]
    return [(s, [{"id": where[q], "form": form, "size": size} for q, form, size in items])
            for s, items in dashboard_sets.offered_sets(set(where))]


# ---------------------------------------------------------------------------
# pick
# ---------------------------------------------------------------------------


def _pick_step(ctx: Ctx) -> dict:
    offered = _offered(ctx)
    if not offered:
        return make_step(
            "pick", "message", ctx.t("dashboard.title"),
            props={"tone": "info", "text": ctx.t("dashboard.nothing")},
            actions=[action("ask", ctx.t("question_done.another"), "primary"),
                     action("home", ctx.t("action.home"), "quiet", href="/simple")],
        )
    options = []
    for s, items in _set_items(ctx, offered):
        titles = [offered[i["id"]]["title"] for i in items]
        options.append({"id": s.id, "label": pick(s.title, ctx.locale),
                        "description": ctx.t("dashboard.set_holds", titles=", ".join(titles))})
    return make_step(
        "pick", "choice", ctx.t("dashboard.title"),
        props={"options": options, "multiple": False, "selected": [], "text": ctx.data.get("typed")},
        actions=[action("continue", ctx.t("dashboard.propose"), "primary")],
        free_text={"enabled": True, "placeholder": ctx.t("dashboard.placeholder")},
        error=ctx.data.pop("notice", None),
    )


def _pick_handle(ctx: Ctx, answer: Answer) -> Go:
    from havn.engine.wizard import flows

    if answer.action == "ask":
        return Go("@session", session=flows.create(ctx.rt, "new_question", ctx.user, ctx.locale))
    build = ctx.data.get("build")
    ctx.data.clear()
    ctx.data.update({"build": build, "typed": answer.text})
    selected = answer.values.get("selected") or []
    if not selected:
        return Go("proposing")
    for s, items in _set_items(ctx, _offered(ctx)):
        if s.id == selected[0]:
            ctx.data.update({"title": pick(s.title, ctx.locale), "items": items, "suggestions": []})
            return Go("building")
    return Go("pick")


# ---------------------------------------------------------------------------
# proposing and proposal
# ---------------------------------------------------------------------------


def _proposing_step(ctx: Ctx) -> dict:
    return make_step("proposing", "progress", ctx.t("dashboard.proposing"), props={"tasks": []})


def _proposing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    """The one model call. Without a usable answer the user is back at the ready sets, told why."""
    from havn.engine.wizard import prompts
    from havn.engine.wizard.llm import CapReached

    handle.task("propose", "running")
    offered = _offered(ctx)
    payload = {
        "text": ctx.data.get("typed") or "",
        "items": [{"id": k, "title": v["title"], "description": v["description"], "forms": v["forms"]}
                  for k, v in offered.items()],
    }
    try:
        raw = new_question._call(ctx, "plan_dashboard", prompts.PLAN_DASHBOARD, payload,
                                 prompts.PLAN_DASHBOARD_SCHEMA, "router")
    except WizardProblem as e:
        ctx.data["notice"] = ctx.t("dashboard.cap" if isinstance(e, CapReached) else "dashboard.no_model")
        return "pick"
    handle.task("propose", "done")
    got = dashboard_sets.clean_proposal(raw, offered)
    if not got["items"]:
        ctx.data["notice"] = ctx.t("dashboard.no_match")
        return "pick"
    ctx.data.update({"title": got["title"] or ctx.t("dashboard.untitled"), "suggestions": got["suggestions"],
                     "items": [{**i, "size": forms.default_size(i["form"])} for i in got["items"]]})
    return "proposal"


def _proposal_step(ctx: Ctx) -> dict:
    offered = _offered(ctx)
    rows, missing = [], 0
    for i in ctx.data["items"]:
        known = offered.get(i["id"])
        if known is None:
            continue
        new = i["id"].startswith(READY)
        missing += new
        rows.append([known["title"], ctx.t(f"form.{i['form']}"), ctx.t("dashboard.is_new" if new else "dashboard.is_saved")])
    children: list[dict] = [
        {"kind": "text", "value": ctx.t("dashboard.will_build" if missing else "dashboard.all_saved")},
        {"kind": "table", "columns": [ctx.t("dashboard.col_answer"), ctx.t("dashboard.col_form"),
                                      ctx.t("dashboard.col_state")], "rows": rows},
    ]
    if ctx.data.get("suggestions"):
        children.append({"kind": "text", "value": ctx.t("dashboard.suggested")})
        children += [{"kind": "note", "tone": "info", "value": s} for s in ctx.data["suggestions"]]
    return make_step(
        "proposal", "compose", ctx.data["title"], props={"children": children},
        actions=[action("create", ctx.t("dashboard.create"), "primary"),
                 {**action("change", ctx.t("dashboard.rewrite"), "secondary"), "skip_values": True}],
    )


def _proposal_handle(ctx: Ctx, answer: Answer) -> Go:
    return Go("pick" if answer.action == "change" else "building")


# ---------------------------------------------------------------------------
# building
# ---------------------------------------------------------------------------


class _OneAnswer(jobs.JobHandle):
    """The job's handle for one answer: the steps of its build show as the detail of one line."""

    def __init__(self, handle: jobs.JobHandle, ctx: Ctx, line: str) -> None:
        super().__init__(handle.project_dir, handle.session_id, handle.job_id)
        self._ctx, self._line = ctx, line

    def task(self, task_id: str, status: str, detail: str | None = None, *, label: str | None = None) -> None:
        if detail or status == "running":
            super().task(self._line, "running", detail or self._ctx.t(f"task.{task_id}"))


def _building_step(ctx: Ctx) -> dict:
    return make_step("building", "progress", ctx.data["title"], props={"tasks": []})


def _building_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    """Build what is missing, then write the dashboard with everything that stands."""
    from havn.engine.wizard import answers

    new_question.undo_build(ctx)
    offered = _offered(ctx)
    # What was built before the server restarted, or before a retry, is an answer by now.
    saved = {READY + q: a["slug"] for q, a in _saved_by_question(ctx).items()}
    items = [i for i in ctx.data["items"] if i["id"] in offered or i["id"] in saved]
    todo = [i["id"] for i in items if i["id"].startswith(READY) and i["id"] not in saved]
    for item in todo:
        handle.task(item, "waiting", label=offered[item]["title"])
    handle.task("arrange", "waiting", label=ctx.t("task.arrange"))

    failed: list[dict] = []
    for item in todo:
        handle.check()
        handle.task(item, "running")
        try:
            saved[item] = _build_one(ctx, _OneAnswer(handle, ctx, item), item.removeprefix(READY))
        except jobs.JobCancelled:
            raise
        except Exception as e:  # noqa: BLE001 - this answer is left out, the rest carry on
            why = _why(ctx, e)
            failed.append({"title": offered[item]["title"], "why": why})
            handle.task(item, "failed", why)
            new_question.undo_build(ctx)
        else:
            handle.task(item, "done")

    handle.check()
    handle.task("arrange", "running")
    tiles = []
    for i in items:
        slug = saved.get(i["id"]) or i["id"].removeprefix(SAVED)
        try:
            tiles.append(store.answer_widget(answers.load_answer(ctx.rt.project_dir, slug), i["form"], i["size"]))
        except KeyError:
            continue
    if not tiles:
        raise WizardProblem(ctx.t("dashboard.none_built") + "".join(f" {f['title']}: {f['why']}" for f in failed))
    settings = {"simple": True, "suggestions": ctx.data.get("suggestions") or []}
    with ctx.rt.write_cursor() as cur:
        made = store.create_from_answers(cur, ctx.data["title"], tiles, user=new_question._username(ctx), settings=settings)
    handle.task("arrange", "done")
    ctx.data.update({"dashboard": made, "failed": failed})
    return "dashboard_done"


def _build_one(ctx: Ctx, handle: jobs.JobHandle, question: str) -> str:
    """Build, check and save one ready question; returns the answer's slug."""
    ctx.data.update({"playbook_id": question, "plan_source": "playbook", "plan": None})
    columns = new_question._workspace(ctx)
    new_question._remember_names(ctx, columns, None)
    plan = new_question._playbook_plan(ctx, columns)
    new_question._remember_names(ctx, columns, plan)
    ctx.data["plan"] = plan
    result = new_question._attempt(ctx, handle, plan)
    if not result["ok"]:
        raise WizardProblem(new_question._fail_message(ctx, "problem.build_failed", result["failures"]))
    ctx.data["checks"] = result["checks"]
    new_question._confirm(ctx)
    slug = str(ctx.data["answer_slug"])
    try:
        # Every morning, unless the source already has a schedule someone chose.
        new_question.save_jobs(ctx, new_question.SCHEDULES[0][2], keep=True)
    except Exception:  # noqa: BLE001 - the answer stands; it is updated by hand until it has a job
        logger.warning("No job for answer %s", slug, exc_info=True)
    return slug


def _why(ctx: Ctx, e: Exception) -> str:
    if isinstance(e, WizardProblem):
        return e.message
    if isinstance(e, GateBusyError):
        return ctx.t("problem.gate_timeout")
    logger.error("An answer for a dashboard could not be built", exc_info=e)
    return new_question._scrub(ctx, f"{type(e).__name__}: {e}") or ctx.t("problem.unexpected")


# ---------------------------------------------------------------------------
# dashboard_done
# ---------------------------------------------------------------------------


def _done_step(ctx: Ctx) -> dict:
    failed = ctx.data.get("failed") or []
    href = f"/simple/d/{ctx.data['dashboard']}"
    props: dict[str, Any] = {"tone": "success", "text": ctx.t("dashboard.done")}
    if failed:
        props = {"tone": "problem", "text": ctx.t("dashboard.done_without"),
                 "details": "\n".join(f"{f['title']}: {f['why']}" for f in failed)}
    else:
        # Nothing to read here: the client goes on to the dashboard.
        props["forward"] = href
    return make_step("dashboard_done", "message", ctx.data["title"], props=props,
                     actions=[action("home", ctx.t("action.home"), "quiet", href="/simple"),
                              action("open", ctx.t("dashboard.open"), "primary", href=href)])


FLOW = register_flow(Flow(
    kind="new_dashboard",
    start="pick",
    total=3,
    permissions=("write", "execute"),
    forbidden_key="needs_editor",
    identifiers=new_question._identifiers,
    abandon=new_question.undo_build,
    states={
        "pick": State("pick", _pick_step, _pick_handle, index=1),
        "proposing": State("proposing", _proposing_step, job=_proposing_job,
                           tasks=lambda ctx: [("propose", "task.propose")], index=2),
        "proposal": State("proposal", _proposal_step, _proposal_handle, index=2),
        "building": State("building", _building_step, job=_building_job, index=3),
        "dashboard_done": State("dashboard_done", _done_step, terminal=True),
    },
))

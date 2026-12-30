"""Flow ``ask_about``: what somebody writes under a saved answer.

asking → telling → told. The answer's page starts it and says what was written. A question or
an objection gets a reply in words, which the page shows over the answer. For an order to work
it out in another way the last step says ``change``, and the page starts that as any other
change. The answer and its figures are not touched here.
"""

from __future__ import annotations

from havn.engine.semantic import load_metrics
from havn.engine.wizard import jobs
from havn.engine.wizard.flows import Answer, Ctx, Flow, Go, State, register_flow
from havn.engine.wizard.numbers import shown_period, small_groups
from havn.engine.wizard.saved import answers
from havn.engine.wizard.steps import action, make_step
from havn.engine.wizard.texts import replies


def _begin(ctx: Ctx, slug: str) -> str:
    ctx.data["slug"] = answers.load_answer(ctx.rt.project_dir, slug)["slug"]
    return "asking"


def _asking_step(ctx: Ctx) -> dict:
    return make_step("asking", "form", ctx.t("follow_up.title"), props={"fields": []}, actions=[action("continue", ctx.t("action.continue"), "primary")],
                     free_text={"enabled": True, "placeholder": ctx.t("follow_up.placeholder")})


def _asking_handle(ctx: Ctx, answer: Answer) -> Go:
    if not (said := " ".join(str(answer.text or "").split())):
        return Go("asking", error=ctx.t("result.needs_text"))
    time = answer.values.get("time")
    ctx.data.update(said=said, time=time if time in shown_period.WINDOWS else None)
    return Go("telling")


def _telling_step(ctx: Ctx) -> dict:
    return make_step("telling", "progress", ctx.t("telling.title"), props={"tasks": []})


def _over(ctx: Ctx, conn) -> tuple[dict, dict]:
    """The answer over the time the page shows it for, and the metrics."""
    from havn.engine.dashboards.windows import workspace_today

    metrics, _ = load_metrics(ctx.rt.project_dir)
    answer = small_groups.guard(conn, ctx.rt.project_dir, answers.load_answer(ctx.rt.project_dir, ctx.data["slug"]), ctx.user)
    return shown_period.put_on(conn, answer, metrics, ctx.user, ctx.locale, today=workspace_today(ctx.rt.config()),
                               chosen=ctx.data.get("time")), metrics


def _telling_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    handle.task("tell", "running")
    with ctx.rt.read_cursor() as cur:
        answer, metrics = _over(ctx, cur)
    ctx.data["change"] = replies.wants_a_change(ctx, handle, answer, ctx.data["said"])
    ctx.data["told"] = None if ctx.data["change"] else replies.words(ctx, handle, answer, metrics, ctx.data["said"])
    handle.task("tell", "done")
    return "told"


def _told_step(ctx: Ctx) -> dict:
    home = [action("home", ctx.t("action.home"), "primary", href="/simple")]
    if ctx.data.get("change"):
        return make_step("told", "message", ctx.t("telling.title"), props={"tone": "info", "text": ctx.t("telling.change"), "reply": None, "change": True}, actions=home)
    with ctx.rt.read_cursor() as cur:
        answer, metrics = _over(ctx, cur)
        rows = answers.read_answer(cur, answer, metrics, ctx.user, ctx.locale)["rows"]
    reply = replies.for_reader(ctx.data["told"], [v for r in rows for v in r if isinstance(v, str)], ctx.locale)
    return make_step("told", "message", ctx.t("telling.title"), props={"tone": "info", "text": " ".join(reply["lines"]), "reply": reply, "change": False}, actions=home)


FLOW = register_flow(Flow(
    kind="ask_about",
    start="asking",
    total=1,
    begin=_begin,
    states={
        "asking": State("asking", _asking_step, _asking_handle),
        "telling": State("telling", _telling_step, job=_telling_job, tasks=lambda ctx: [("tell", "task.tell")]),
        "told": State("told", _told_step, terminal=True),
    },
))

"""Flow ``explain_answer``: write the text about a saved answer again, in the background.

writing → written. The answer's page starts it and reads the answer when it
has ended; nobody is shown its steps. :func:`text` also writes the first one,
once the number of a new question is shown (:mod:`.question.afterwards`).
"""

from __future__ import annotations

import logging

from havn.engine.ai.config import AIConfigError
from havn.engine.semantic import load_metrics
from havn.engine.utils import error_place
from havn.engine.wizard import jobs
from havn.engine.wizard.config import load_wizard_config, model_name
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows import Ctx, Flow, State, WizardProblem, register_flow
from havn.engine.wizard.plans.plan import caveat, scope
from havn.engine.wizard.saved import answers
from havn.engine.wizard.steps import action, make_step
from havn.engine.wizard.texts import explain

logger = logging.getLogger("havn.wizard.explain")


def possible(ctx: Ctx) -> bool:
    """Whether a language model may write about results here. Without one nothing is read, and no call is recorded."""
    if not load_wizard_config(ctx.rt.config()).share_results:
        return False
    try:
        ctx.rt.provider(explain.TIER)
    except (AIConfigError, ValueError):
        return False
    return True


def text(ctx: Ctx, handle: jobs.JobHandle, answer: dict, question: str) -> dict | None:
    """The language model's text about ``answer``, or None. A number stands without one, so nothing here is a failure."""
    from havn.engine.dashboards.windows import workspace_today
    if not possible(ctx):
        return None
    wizard = load_wizard_config(ctx.rt.config())
    try:
        metrics, _ = load_metrics(ctx.rt.project_dir)
        about = {"title": pick(answer.get("title"), ctx.locale), "summary": pick(answer.get("summary"), ctx.locale),
                 "scope": scope(answer, ctx.locale), "leaves_out": caveat(answer, ctx.locale),
                 "assumptions": pick(answer.get("assumptions"), ctx.locale)}
        with ctx.rt.read_cursor() as cur:
            draft = explain.prepare(cur, answer, metrics, ctx.user, question=question or str(about["title"] or ""),
                                    about=about, locale=ctx.locale, project_dir=ctx.rt.project_dir, today=workspace_today(ctx.rt.config()))
        if draft is None:
            return None
        handle.check()
        with ctx.rt.write_cursor() as cur:
            made = draft.write(*explain.callers(ctx.session, cur, ctx.rt.provider, wizard.monthly_token_cap,
                                                ctx.rt.project_dir))
        return {**made, "by": model_name(ctx.rt.config())} if made else None
    except jobs.JobCancelled:
        raise
    except WizardProblem as e:  # no provider, the cap, or an answer that did not fit
        logger.info("No text about the answer: %s", e.message)
    except Exception as e:  # noqa: BLE001
        # The type only: a message can quote a value.
        logger.warning("No text about the answer: %s", error_place(e))
    return None


def _begin(ctx: Ctx, slug: str) -> str:
    ctx.data["slug"] = answers.load_answer(ctx.rt.project_dir, slug)["slug"]
    return "writing"


def _writing_step(ctx: Ctx) -> dict:
    return make_step("writing", "progress", ctx.t("explain.title"), props={"tasks": []})


def _writing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    slug = ctx.data["slug"]
    answer = answers.load_answer(ctx.rt.project_dir, slug)
    handle.task("explain", "running")
    made = text(ctx, handle, answer, str(answer.get("question") or ""))
    handle.task("explain", "done" if made else "failed")
    if made:
        answers.save_explanation(ctx.rt.project_dir, slug, made)
    ctx.data["made"] = bool(made)
    return "written"


def _written_step(ctx: Ctx) -> dict:
    made = ctx.data.get("made")
    return make_step("written", "message", ctx.t("explain.title"),
                     props={"tone": "success" if made else "info", "text": ctx.t("explain.done" if made else "explain.none")},
                     actions=[action("home", ctx.t("action.home"), "primary", href="/simple")])


FLOW = register_flow(Flow(
    kind="explain_answer",
    start="writing",
    total=1,
    begin=_begin,
    states={
        "writing": State("writing", _writing_step, job=_writing_job, tasks=lambda ctx: [("explain", "task.explain")]),
        "written": State("written", _written_step, terminal=True),
    },
))

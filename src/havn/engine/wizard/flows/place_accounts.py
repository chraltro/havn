"""Flow ``place_accounts``: accounts that came into use after the answer was saved get their line.

accounts → placing → placed. The list of accounts is a model of the project, and only that file is changed. What is
built on it is built again, and every answer that reads it is held against the ledger again.
"""

from __future__ import annotations

from havn.engine.changesets import ChangeSetError, apply_change_set, create_change_set, discard_change_set
from havn.engine.semantic import load_metrics
from havn.engine.transform.discovery import discover_all_models
from havn.engine.used_by import downstream_of
from havn.engine.wizard import jobs
from havn.engine.wizard.copy import pick
from havn.engine.wizard.flows import Answer, Ctx, Flow, Go, State, WizardProblem, register_flow
from havn.engine.wizard.flows.question import accounts
from havn.engine.wizard.flows.question.shared import files_lock, user_of
from havn.engine.wizard.numbers import statement
from havn.engine.wizard.plans import changes, parts
from havn.engine.wizard.plans.placing import again
from havn.engine.wizard.saved import answers
from havn.engine.wizard.steps import action, make_step


def _plan(ctx: Ctx) -> dict:
    plan = changes.saved_plan(ctx.rt.project_dir, answers.load_answer(ctx.rt.project_dir, ctx.data["slug"]))
    if plan is None:
        raise WizardProblem(ctx.t("accounts.elsewhere"), final=True)
    return plan


def _begin(ctx: Ctx, slug: str) -> str:
    answer = answers.load_answer(ctx.rt.project_dir, slug)
    ctx.data.update(slug=answer["slug"], title=pick(answer.get("title"), ctx.locale) or slug)
    ctx.data["accounts"] = accounts.not_placed(ctx, _plan(ctx))
    return "accounts" if ctx.data["accounts"] else "placed"


def _back(ctx: Ctx, kind: str) -> dict:
    return action("home", ctx.t("accounts.back"), kind, href=f"/simple/a/{ctx.data['slug']}")


def _accounts_handle(ctx: Ctx, answer: Answer) -> Go:
    if (lines := accounts.chosen(ctx, answer)) is None:
        return Go("accounts", error=ctx.t("accounts.missing"))
    ctx.data["lines"] = [[first, last, line] for (first, last), line in lines.items()]
    return Go("placing")


def _write_lines(ctx: Ctx) -> str:
    """Put the accounts on the lines somebody chose, and return the model that holds the list."""
    rt = ctx.rt
    with files_lock:
        before = _plan(ctx)
        plan = statement.place(before, {(a, b): line for a, b, line in ctx.data["lines"]})
        old = {f["path"]: f["content"] for f in before["files"]}
        files = [{"path": f["path"], "content": f["content"]} for f in plan["files"] if f["content"] != old[f["path"]]]
        if files:
            cs = create_change_set(
                rt.project_dir, files, source="wizard", title=ctx.t("accounts.change", title=ctx.data["title"])
            )
            if not (rt.verify(cs.id, str(ctx.user.get("role") or "viewer")).report or {}).get("ok"):
                discard_change_set(rt.project_dir, cs.id)
                raise WizardProblem(ctx.t("accounts.failed"))
            try:
                apply_change_set(rt.project_dir, cs.id, user=user_of(ctx))
            except ChangeSetError:
                raise WizardProblem(ctx.t("accounts.failed")) from None
        name = str(plan["answer"]["statement"]["list"])
        for a in answers.list_answers(rt.project_dir):
            if (a.get("statement") or {}).get("list") == name:
                answers.update_answer(
                    rt.project_dir, a["slug"], controls=statement.controls({**plan, "controls": a.get("controls")})
                )
    rt.invalidate()
    return name


def _placing_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    rt = ctx.rt
    handle.task("write", "running")
    name = _write_lines(ctx)
    handle.task("write", "done")
    handle.task("build", "running")
    models = discover_all_models(rt.project_dir, rt.config())
    targets = [name, *downstream_of(models, [name])]
    run = handle.wait_for_gate(lambda: rt.run_transform(targets), ctx.t("progress.waiting_gate"), "build")
    if run.get("status") != "success":
        raise WizardProblem(ctx.t("accounts.failed"))
    handle.task("build", "done")
    handle.task("reconcile", "running")
    metrics, _ = load_metrics(rt.project_dir)
    built = {t.lower() for t in targets}
    with rt.read_cursor() as cur:
        known = parts.sources_now(cur, rt.project_dir, rt.config())
        for a in answers.list_answers(rt.project_dir):
            if built & {str(m).lower() for m in a.get("models") or []}:
                again(cur, rt.project_dir, a, metrics, known)
    handle.task("reconcile", "done")
    return "placed"


FLOW = register_flow(
    Flow(
        kind="place_accounts",
        start="accounts",
        total=1,
        begin=_begin,
        states={
            "accounts": State(
                "accounts",
                lambda ctx: accounts.step(ctx, "accounts", _plan(ctx), [_back(ctx, "quiet")]),
                _accounts_handle,
            ),
            "placing": State(
                "placing",
                lambda ctx: make_step("placing", "progress", ctx.t("accounts.placing"), props={"tasks": []}),
                job=_placing_job,
                tasks=lambda ctx: [("write", "task.write"), ("build", "task.build"), ("reconcile", "task.reconcile")],
            ),
            "placed": State(
                "placed",
                lambda ctx: make_step(
                    "placed",
                    "message",
                    ctx.t("accounts.placed"),
                    props={
                        "tone": "success",
                        "text": ctx.t("accounts.placed_text"),
                        "forward": f"/simple/a/{ctx.data['slug']}",
                    },
                    actions=[_back(ctx, "primary")],
                ),
                terminal=True,
            ),
        },
    )
)

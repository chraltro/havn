"""Flow ``look_through``: have the language model look into the rows that wait to be judged, in the background.

looking → looked. It is started for the model that lists them. The page with the list starts it, and reads the list
again when it has ended. Nobody is shown its steps.
"""

from __future__ import annotations

from havn.engine.transform.discovery import discover_all_models
from havn.engine.wizard import jobs, row_advice
from havn.engine.wizard.flows import Ctx, Flow, State, register_flow
from havn.engine.wizard.steps import action, make_step


def _begin(ctx: Ctx, model: str) -> str:
    ctx.data["model"] = model
    return "looking"


def _looking_step(ctx: Ctx) -> dict:
    return make_step("looking", "progress", ctx.t("look.title"), props={"tasks": []})


def _looking_job(ctx: Ctx, handle: jobs.JobHandle) -> str:
    handle.task("rows", "running")
    models = discover_all_models(ctx.rt.project_dir, ctx.rt.config())
    model = next(m for m in models if m.full_name == ctx.data["model"])
    ctx.data["said"] = row_advice.look(ctx, model)
    # What was looked up is not kept: the texts have the queries they rest on.
    ctx.data.pop("lookups", None)
    handle.task("rows", "done" if ctx.data["said"] else "failed")
    return "looked"


def _looked_step(ctx: Ctx) -> dict:
    said = ctx.data.get("said")
    return make_step("looked", "message", ctx.t("look.title"),
                     props={"tone": "success" if said else "info", "text": ctx.t("look.done" if said else "look.none")},
                     actions=[action("open", ctx.t("action.home"), "primary", href="/simple")])


FLOW = register_flow(Flow(
    kind="look_through",
    start="looking",
    total=1,
    permissions=("write",),
    begin=_begin,
    states={
        "looking": State("looking", _looking_step, job=_looking_job, tasks=lambda ctx: [("rows", "task.rows")]),
        "looked": State("looked", _looked_step, terminal=True),
    },
))
